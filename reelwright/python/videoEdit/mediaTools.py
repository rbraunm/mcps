"""ffmpeg and ffprobe from the folder this machine names, the font that labels review pictures, and this machine's
media cache. A run fails when the program exits with an error, when it reports anything at error level (ffmpeg
exits 0 after decoding a damaged file), and when it stops making progress.

Two kinds of error line are not failures, and both are a decoder's only. What a decoder says while a source
file is being opened is about the look ffmpeg takes at a file's first packets to find out what its streams are: a
stream that starts between two keyframes makes it complain there, and the decode proper reads every packet again
and answers for itself. And what a decoder says during a decode whose caller proves every frame it uses against
the checksum the frame had when its clip was logged: a seek that lands on a keyframe whose first pictures lean on
the group before it makes the decoder complain about pictures nobody asked for. A run that reads a file this
server rendered gets neither: nothing in such a file may make a decoder complain, and where its packets are
joined or counted no decode follows that would answer for them."""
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
# decoding time does not follow the one before, which ffmpeg then writes with another time than it was given; and
# so is a packet its container marks as damaged, and a frame its decoder marks so, which ffmpeg passes on.
reportedError = re.compile(r"^((?:\[[^\]\n]*\] )*)(?:\[(error|fatal|panic)\] .*"
  r"|\[warning\] could not seek to position .*|\[warning\] Non-monotonic DTS.*|\[warning\] Packet corrupt .*"
  r"|\[warning\] corrupt input packet .*|\[warning\] corrupt decoded frame.*)$")
# The lines with which ffmpeg and ffprobe describe an input once it is open, and the line after which ffmpeg starts
# to decode.
describedInput = re.compile(r"^\[info\] Input #[0-9]+, (\S+), from ")
describedOutput = re.compile(r"^\[info\] Output #[0-9]+, ")
describedStream = re.compile(r"^\[info\] +Stream #[0-9]+:[0-9]+[^:\n]*: (?:Video|Audio): ([A-Za-z0-9_]+)")
decodingStarts = "[info] Stream mapping:"
writtenBy = re.compile(r"\A\[([A-Za-z0-9_]+) @ [0-9a-fA-F]+\] \Z")
# What a run reads, which decides what its decoders may say without failing it.
ownRender, sourceFile, provenFrames = "ownRender", "sourceFile", "provenFrames"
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
    banner, _ = self.run(self.ffmpeg, ["-version"], ownRender)
    self.version = provenVersion(banner.decode("utf-8", errors="replace"), self.ffmpeg)

  def runFFmpeg(self, arguments, reads=sourceFile):
    """Returns (what ffmpeg wrote to its standard output, its report: the lines it wrote at information level and
    above, those of showinfo and ashowinfo among them). reads: sourceFile, where what a decoder says while the
    file is opened is not a failure; provenFrames, where the caller proves every frame it uses by its logged
    checksum, so nothing a decoder says is; ownRender for a file this server made, where everything is."""
    return self.run(self.ffmpeg, ["-nostdin", "-nostats", *arguments], reads)

  def runFFprobe(self, arguments, reads=sourceFile):
    return self.run(self.ffprobe, arguments, reads)

  def started(self, program, arguments, errorPipe):
    return subprocess.Popen([program, "-hide_banner", "-loglevel", "level+info", *arguments],
      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errorPipe, creationflags=subprocess.CREATE_NO_WINDOW)

  def requireSound(self, program, process, watch, report, reads):
    """Raises unless the run made progress to its end, exited 0 and reported no failure."""
    name = os.path.basename(program)
    if watch.stalled:
      raise MediaError(f"{name} was stopped: for {self.stallLimit} seconds it read nothing, wrote nothing and used "
        "no processor time, as when the drive or share its file is on stops answering")
    if process.returncode != 0:
      lastLines = [line for line in report.strip().splitlines() if "[info] " not in line][-shownErrorLines:]
      raise MediaError(f"{name} exited with {process.returncode}: " + "\n".join(lastLines))
    failures, _ = judgedErrors(report, reads)
    if failures:
      raise MediaError(f"{name} reported {len(failures)} errors, so what it read cannot be trusted; the first: "
        + "\n".join(failures[:shownErrorLines]))

  def run(self, program, arguments, reads):
    """Returns (stdout bytes, stderr text)."""
    process = self.started(program, arguments, subprocess.PIPE)
    with StallWatch(process, self.stallLimit) as watch:
      output, errorBytes = process.communicate()
    report = errorBytes.decode("utf-8", errors="replace").replace("\r", "")
    self.requireSound(program, process, watch, report, reads)
    return output, report

  def countFFmpegOutput(self, arguments):
    """The number of bytes ffmpeg writes to its standard output, read without keeping them."""
    with tempfile.TemporaryFile() as errorFile:
      process = self.started(self.ffmpeg, ["-nostdin", "-nostats", *arguments], errorFile)
      with StallWatch(process, self.stallLimit) as watch:
        byteCount = 0
        while block := process.stdout.read(1 << 20):
          byteCount += len(block)
        process.stdout.close()
        process.wait()
      errorFile.seek(0)
      self.requireSound(self.ffmpeg, process, watch,
        errorFile.read().decode("utf-8", errors="replace").replace("\r", ""), sourceFile)
    return byteCount

  @functools.cached_property
  def pixelFormats(self):
    """{pixel format: (bits of its deepest component, whether it holds RGB, as such or through a palette, whether
    it holds alpha)}."""
    # ffprobe lists its pixel formats only alongside an input, so it is given a generated one.
    output, _ = self.runFFprobe(["-show_pixel_formats", "-of", "json", "-f", "lavfi", "-i",
      "color=size=16x16:duration=0.04"])
    return {pixelFormat["name"]: (max(component["bit_depth"] for component in pixelFormat["components"]),
      bool(pixelFormat["flags"]["rgb"] or pixelFormat["flags"]["palette"]), bool(pixelFormat["flags"]["alpha"]))
      for pixelFormat in json.loads(output)["pixel_formats"]
      if pixelFormat.get("components")}

  def pixelFormat(self, name):
    if name not in self.pixelFormats:
      raise MediaError(f"ffprobe does not know the pixel format {name}")
    return self.pixelFormats[name]


def judgedErrors(report, reads):
  """(the error lines of a report that are failures, those of a decoder that are not, by what the run reads). A
  decoder's lines are told from a demuxer's by name: the codec of a stream of an input, as the program describes
  the input, where no input's format has that name (a bare H.264 stream is read by a demuxer named as its decoder
  is, and gets no allowance). ffprobe never reaches the line after which decoding starts: nothing here has it
  decode."""
  lines = report.splitlines()
  formats, codecs, inInput = set(), set(), False
  for line in lines:
    if opened := describedInput.match(line):
      formats.update(opened.group(1).split(","))
      inInput = True
    elif describedOutput.match(line) or line == decodingStarts:
      inInput = False
    elif inInput and (stream := describedStream.match(line)):
      codecs.add(stream.group(1))
  decoders = codecs - formats
  failures, allowed, decoding = [], [], False
  for line in lines:
    if line == decodingStarts:
      decoding = True
    elif found := reportedError.match(line):
      writer = writtenBy.match(found.group(1))
      if writer and writer.group(1) in decoders and found.group(2) and (reads == provenFrames
          or reads == sourceFile and not decoding):
        allowed.append(line)
      else:
        failures.append(line)
  return failures, allowed


def decoderComplaints(report):
  """What decoders said in the report of a run whose frames the caller proves, for the reason of a failed proof."""
  _, allowed = judgedErrors(report, provenFrames)
  return ("; the decoder reported: " + "; ".join(dict.fromkeys(line.split("] ", 2)[-1] for line in allowed))) \
    if allowed else ""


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
