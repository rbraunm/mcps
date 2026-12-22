"""ffmpeg and ffprobe from the folder this machine names, the font that labels review pictures, and this machine's
media cache. A run fails when the program exits with an error, when it reports anything at error level (ffmpeg
exits 0 after decoding a damaged file), and when it stops making progress."""
import ctypes
import functools
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes

ffmpegFolderVariable = "ffmpegFolder"
machineFolderName = "reelwright"
# The ffmpeg whose behaviour the tests prove. Filters differ between versions in ways that move frames (where a
# frame counter starts, how timestamps round), so another version is refused until the tests have been run on it.
provenFFmpegVersion = "9.1"
versionBanner = re.compile(r"\Affmpeg version (\S+)")
labelFontName = "consola.ttf"
# With -loglevel level+..., every line carries its level after the name of the part that wrote it. A seek that
# fails is only a warning to ffmpeg, which then reads on from wherever the file was left; so is a packet whose
# decoding time does not follow the one before, which ffmpeg then writes with another time than it was given.
reportedError = re.compile(r"^(?:\[[^\]\n]*\] )*(?:\[(?:error|fatal|panic)\] .*"
  r"|\[warning\] could not seek to position .*|\[warning\] Non-monotonic DTS.*)$", re.MULTILINE)
shownErrorLines = 6
stallSeconds = 120
queryLimitedInformation = 0x1000


class SettingError(Exception):
  pass


class MediaError(Exception):
  pass


class IOCounters(ctypes.Structure):
  _fields_ = [(name, ctypes.c_ulonglong) for name in ("readOperations", "writeOperations", "otherOperations",
    "readBytes", "writeBytes", "otherBytes")]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.GetProcessIoCounters.argtypes = [wintypes.HANDLE, ctypes.POINTER(IOCounters)]
kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


class StallWatch:
  """Stops a process that has stalled: one that for a whole limit has not read or written a byte and has used no
  processor time, as when the share its input is on stops answering. Work of any length goes on, because working
  moves one of those; only standing still ends it."""

  def __init__(self, process, limit):
    self.process = process
    self.limit = limit
    self.stalled = False
    self.finished = threading.Event()
    self.thread = threading.Thread(target=self.watch, daemon=True)

  def __enter__(self):
    self.handle = kernel.OpenProcess(queryLimitedInformation, False, self.process.pid)
    if not self.handle:
      raise ctypes.WinError(ctypes.get_last_error())
    self.thread.start()
    return self

  def __exit__(self, *raised):
    self.finished.set()
    self.thread.join()
    kernel.CloseHandle(self.handle)

  def activity(self):
    counters = IOCounters()
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel.GetProcessIoCounters(self.handle, ctypes.byref(counters)) or not kernel.GetProcessTimes(
        self.handle, *(ctypes.byref(moment) for moment in times)):
      raise ctypes.WinError(ctypes.get_last_error())
    return (counters.readBytes, counters.writeBytes, counters.otherBytes,
      *((moment.dwHighDateTime, moment.dwLowDateTime) for moment in times[2:]))

  def watch(self):
    seen, since = self.activity(), time.monotonic()
    while not self.finished.wait(min(1, self.limit / 4)):
      now = self.activity()
      if now != seen:
        seen, since = now, time.monotonic()
      elif time.monotonic() - since >= self.limit:
        self.stalled = True
        self.process.kill()
        return


class MediaTools:
  def __init__(self, ffmpegFolder, fontFolder, cache, stallLimit=stallSeconds):
    self.ffmpeg = os.path.join(ffmpegFolder, "ffmpeg.exe")
    self.ffprobe = os.path.join(ffmpegFolder, "ffprobe.exe")
    self.labelFont = os.path.join(fontFolder, labelFontName)
    self.cache = cache
    self.stallLimit = stallLimit
    for program in (self.ffmpeg, self.ffprobe):
      if not os.path.isfile(program):
        raise SettingError(f"{ffmpegFolderVariable} must name the folder holding ffmpeg.exe and ffprobe.exe; "
          f"{program} does not exist")
    if not os.path.isfile(self.labelFont):
      raise SettingError(f"the label font {self.labelFont} does not exist")
    banner, _ = self.run(self.ffmpeg, ["-version"], False)
    self.version = provenVersion(banner.decode("utf-8", errors="replace"), self.ffmpeg)

  def runFFmpeg(self, arguments, withReport=False):
    """withReport: ffmpeg also writes what it does at information level (the lines of showinfo and ashowinfo)."""
    return self.run(self.ffmpeg, ["-nostdin", "-nostats", *arguments], withReport)

  def runFFprobe(self, arguments):
    return self.run(self.ffprobe, arguments, False)

  def started(self, program, arguments, withReport, errorPipe):
    return subprocess.Popen([program, "-hide_banner", "-loglevel", f"level+{'info' if withReport else 'warning'}",
      *arguments], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errorPipe,
      creationflags=subprocess.CREATE_NO_WINDOW)

  def requireSound(self, program, process, watch, errors):
    """Raises unless the run made progress to its end, exited 0 and reported nothing at error level."""
    name = os.path.basename(program)
    if watch.stalled:
      raise MediaError(f"{name} was stopped: for {self.stallLimit} seconds it read nothing, wrote nothing and used "
        "no processor time, as when the drive or share its file is on stops answering")
    if process.returncode != 0:
      lastLines = "\n".join(errors.strip().splitlines()[-shownErrorLines:])
      raise MediaError(f"{name} exited with {process.returncode}: {lastLines}")
    reported = [found.group(0) for found in reportedError.finditer(errors.replace("\r", ""))]
    if reported:
      raise MediaError(f"{name} reported {len(reported)} errors, so what it read cannot be trusted; the first: "
        + "\n".join(reported[:shownErrorLines]))

  def run(self, program, arguments, withReport):
    """Returns (stdout bytes, stderr text)."""
    process = self.started(program, arguments, withReport, subprocess.PIPE)
    with StallWatch(process, self.stallLimit) as watch:
      output, errorBytes = process.communicate()
    errors = errorBytes.decode("utf-8", errors="replace")
    self.requireSound(program, process, watch, errors)
    return output, errors

  def countFFmpegOutput(self, arguments):
    """The number of bytes ffmpeg writes to its standard output, read without keeping them."""
    with tempfile.TemporaryFile() as errorFile:
      process = self.started(self.ffmpeg, ["-nostdin", "-nostats", *arguments], False, errorFile)
      with StallWatch(process, self.stallLimit) as watch:
        byteCount = 0
        while block := process.stdout.read(1 << 20):
          byteCount += len(block)
        process.stdout.close()
        process.wait()
      errorFile.seek(0)
      self.requireSound(self.ffmpeg, process, watch, errorFile.read().decode("utf-8", errors="replace"))
    return byteCount

  @functools.cached_property
  def pixelFormats(self):
    """{pixel format: (bits of its deepest component, whether it holds RGB, as such or through a palette)}."""
    # ffprobe lists its pixel formats only alongside an input, so it is given a generated one.
    output, _ = self.runFFprobe(["-show_pixel_formats", "-of", "json", "-f", "lavfi", "-i",
      "color=size=16x16:duration=0.04"])
    return {pixelFormat["name"]: (max(component["bit_depth"] for component in pixelFormat["components"]),
      bool(pixelFormat["flags"]["rgb"] or pixelFormat["flags"]["palette"]))
      for pixelFormat in json.loads(output)["pixel_formats"]
      if pixelFormat.get("components")}

  def pixelFormat(self, name):
    if name not in self.pixelFormats:
      raise MediaError(f"ffprobe does not know the pixel format {name}")
    return self.pixelFormats[name]


def provenVersion(banner, program):
  """The version an ffmpeg -version banner states, refused unless it is the proven one."""
  stated = versionBanner.match(banner)
  if not stated:
    raise SettingError(f"{program} does not state its version")
  version = stated.group(1)
  if version != provenFFmpegVersion and not version.startswith(f"{provenFFmpegVersion}-"):
    raise SettingError(f"{program} is ffmpeg {version}; this server is proven on ffmpeg {provenFFmpegVersion} and "
      "refuses another until its tests have passed on it")
  return version


def machineFolder(environment):
  """This machine's own folder for the server: its log and its media cache."""
  localData = environment.get("LOCALAPPDATA")
  if not localData or not os.path.isabs(localData):
    raise SettingError("LOCALAPPDATA is not set, so the folder for this machine's log and media cache cannot be found")
  return os.path.join(localData, machineFolderName)


def toolsFromEnvironment(environment, cache):
  folder = environment.get(ffmpegFolderVariable)
  if not folder:
    raise SettingError(f"the {ffmpegFolderVariable} environment variable must name the folder holding ffmpeg.exe "
      "and ffprobe.exe")
  windowsFolder = environment.get("WINDIR")
  if not windowsFolder:
    raise SettingError("WINDIR is not set, so the label font cannot be found")
  return MediaTools(folder, os.path.join(windowsFolder, "Fonts"), cache)
