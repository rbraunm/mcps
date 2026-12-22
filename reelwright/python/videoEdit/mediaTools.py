"""ffmpeg and ffprobe from the folder this machine names, and the font that labels review pictures."""
import functools
import json
import os
import re
import subprocess
import tempfile

ffmpegFolderVariable = "ffmpegFolder"
# The ffmpeg whose behaviour the tests prove. Filters differ between versions in ways that move frames (where a
# frame counter starts, how timestamps round), so another version is refused until the tests have been run on it.
provenFFmpegVersion = "9.1"
versionBanner = re.compile(r"^ffmpeg version (\S+)")
labelFontName = "consola.ttf"


class SettingError(Exception):
  pass


class MediaError(Exception):
  pass


def failure(program, exitCode, errors):
  lastLines = "\n".join(errors.strip().splitlines()[-6:])
  return MediaError(f"{os.path.basename(program)} exited with {exitCode}: {lastLines}")


class MediaTools:
  def __init__(self, ffmpegFolder, fontFolder):
    self.ffmpeg = os.path.join(ffmpegFolder, "ffmpeg.exe")
    self.ffprobe = os.path.join(ffmpegFolder, "ffprobe.exe")
    self.labelFont = os.path.join(fontFolder, labelFontName)
    for program in (self.ffmpeg, self.ffprobe):
      if not os.path.isfile(program):
        raise SettingError(f"{ffmpegFolderVariable} must name the folder holding ffmpeg.exe and ffprobe.exe; "
          f"{program} does not exist")
    if not os.path.isfile(self.labelFont):
      raise SettingError(f"the label font {self.labelFont} does not exist")
    banner, _ = self.run(self.ffmpeg, ["-version"])
    self.version = provenVersion(banner.decode("utf-8", errors="replace"), self.ffmpeg)

  def runFFmpeg(self, arguments):
    return self.run(self.ffmpeg, ["-nostdin", *arguments])

  def runFFprobe(self, arguments):
    return self.run(self.ffprobe, arguments)

  def run(self, program, arguments):
    """Returns (stdout bytes, stderr text); a non-zero exit raises with the program's last lines."""
    result = subprocess.run([program, "-hide_banner", *arguments], stdin=subprocess.DEVNULL, capture_output=True,
      creationflags=subprocess.CREATE_NO_WINDOW)
    errors = result.stderr.decode("utf-8", errors="replace")
    if result.returncode != 0:
      raise failure(program, result.returncode, errors)
    return result.stdout, errors

  @functools.cached_property
  def bitDepths(self):
    # ffprobe lists its pixel formats only alongside an input, so it is given a generated one.
    output, _ = self.runFFprobe(["-v", "error", "-show_pixel_formats", "-show_entries",
      "pixel_format=name:component=bit_depth", "-of", "json", "-f", "lavfi", "-i", "color=size=16x16:duration=0.04"])
    return {pixelFormat["name"]: max(component["bit_depth"] for component in pixelFormat["components"])
      for pixelFormat in json.loads(output)["pixel_formats"] if pixelFormat.get("components")}

  def bitDepthOf(self, pixelFormat):
    if pixelFormat not in self.bitDepths:
      raise MediaError(f"ffprobe does not know the pixel format {pixelFormat}")
    return self.bitDepths[pixelFormat]

  def countFFmpegOutput(self, arguments):
    """The number of bytes ffmpeg writes to its standard output, read without keeping them."""
    with tempfile.TemporaryFile() as errorFile:
      process = subprocess.Popen([self.ffmpeg, "-hide_banner", "-nostdin", *arguments], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=errorFile, creationflags=subprocess.CREATE_NO_WINDOW)
      byteCount = 0
      while block := process.stdout.read(1 << 20):
        byteCount += len(block)
      process.stdout.close()
      if process.wait() != 0:
        errorFile.seek(0)
        raise failure(self.ffmpeg, process.returncode, errorFile.read().decode("utf-8", errors="replace"))
    return byteCount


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


def toolsFromEnvironment(environment):
  folder = environment.get(ffmpegFolderVariable)
  if not folder:
    raise SettingError(f"the {ffmpegFolderVariable} environment variable must name the folder holding ffmpeg.exe "
      "and ffprobe.exe")
  windowsFolder = environment.get("WINDIR")
  if not windowsFolder:
    raise SettingError("WINDIR is not set, so the label font cannot be found")
  return MediaTools(folder, os.path.join(windowsFolder, "Fonts"))
