"""Sources the tests generate with real ffmpeg. Every video frame carries its clip's number and its own frame number
as six colour bands (three bits a band, each channel low or high), which survive encoding and scaling, so a test
can read back exactly which frame of which clip a picture shows."""
import atexit
import math
import os
import shutil
import struct
import subprocess
import tempfile
import wave
import zlib

from videoEdit.mediaTools import toolsFromEnvironment

tools = toolsFromEnvironment(os.environ)
frameWidth, frameHeight = 192, 108
bandCount = 6
lowLevel, highLevel = 32, 224


def bandColour(digit):
  return bytes(highLevel if digit >> bit & 1 else lowLevel for bit in (2, 1, 0))


def frameDigits(clipNumber, frameNumber):
  return [clipNumber >> 3 & 7, clipNumber & 7] + [frameNumber >> shift & 7 for shift in (9, 6, 3, 0)]


def frameBytes(clipNumber, frameNumber, width=frameWidth, height=frameHeight):
  row = b"".join(bandColour(digit) * (width // bandCount) for digit in frameDigits(clipNumber, frameNumber))
  return row * height


def runFFmpeg(arguments, standardInput=None):
  result = subprocess.run([tools.ffmpeg, "-v", "error", "-y", *arguments], input=standardInput, capture_output=True)
  if result.returncode != 0:
    raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
  return result.stdout


def makeVideo(path, clipNumber, frameCount, frameRate, encoding, width=frameWidth, height=frameHeight,
    audioSeconds=None):
  """Encodes frameCount identified frames; with audioSeconds, a 440 Hz tone of that length goes in beside them."""
  frames = b"".join(frameBytes(clipNumber, frameNumber, width, height) for frameNumber in range(frameCount))
  arguments = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", frameRate, "-i", "-"]
  if audioSeconds is not None:
    arguments += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={audioSeconds}"]
  runFFmpeg([*arguments, *encoding, path], frames)
  return path


h264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "30", "-bf", "2"]
standardFolder = None


def standardSources():
  """A folder of sources made once per test run: name -> what the tests know about each is in the tests."""
  global standardFolder
  if standardFolder is None:
    holder = tempfile.TemporaryDirectory()
    atexit.register(holder.cleanup)
    folder = holder.name
    makeVideo(os.path.join(folder, "plain.mp4"), 1, 90, "30", [*h264, "-c:a", "aac"], audioSeconds=3)
    makeVideo(os.path.join(folder, "ntsc.mp4"), 2, 90, "30000/1001", h264)
    makeVideo(os.path.join(folder, "late.mkv"), 3, 90, "24", [*h264, "-output_ts_offset", "7.5"])
    # Frame n is shown at (n + n // 10) / 30 seconds: every tenth frame is held for two frame times.
    makeVideo(os.path.join(folder, "jitter.mp4"), 4, 60, "30",
      ["-vf", "setpts='(N+floor(N/10))/30/TB'", "-fps_mode", "vfr", *h264])
    runFFmpeg(["-display_rotation", "90", "-i", os.path.join(folder, "plain.mp4"), "-c", "copy", "-an",
      os.path.join(folder, "turned.mp4")])
    makeVideo(os.path.join(folder, "wide.mp4"), 6, 30, "25", ["-vf", "setsar=2/1", *h264], width=96)
    makeVideo(os.path.join(folder, "still.png"), 7, 1, "25", [])
    runFFmpeg(["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2", "-c:a", "pcm_s16le",
      os.path.join(folder, "tone.wav")])
    frames = b"".join(frameBytes(5, frameNumber) for frameNumber in range(30))
    runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{frameWidth}x{frameHeight}", "-r", "30", "-i", "-",
      "-itsoffset", "0.5", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1", *h264, "-c:a",
      "pcm_s16le", os.path.join(folder, "lateSound.mkv")], frames)
    runFFmpeg(["-i", os.path.join(folder, "plain.mp4"), "-i", os.path.join(folder, "ntsc.mp4"), "-map", "0:v", "-map",
      "1:v", "-c", "copy", os.path.join(folder, "twoPictures.mkv")])
    standardFolder = folder
  return standardFolder


def projectWith(*fileNames):
  """A new project folder holding copies of the named standard sources in its media folder."""
  project = tempfile.TemporaryDirectory()
  os.makedirs(os.path.join(project.name, "media"))
  for fileName in fileNames:
    shutil.copyfile(os.path.join(standardSources(), fileName), os.path.join(project.name, "media", fileName))
  return project


def readPicture(path):
  """(width, height, RGB bytes) of an 8-bit RGB PNG, decoded here so a test reads exactly what a tool wrote."""
  with open(path, "rb") as pictureFile:
    content = pictureFile.read()
  if content[:8] != b"\x89PNG\r\n\x1a\n":
    raise ValueError(f"{path} is not a PNG")
  position, packed = 8, b""
  while position < len(content):
    length, kind = struct.unpack(">I4s", content[position:position + 8])
    body = content[position + 8:position + 8 + length]
    if kind == b"IHDR":
      width, height, depth, colourType, _, _, interlace = struct.unpack(">IIBBBBB", body)
      if (depth, colourType, interlace) != (8, 2, 0):
        raise ValueError(f"{path} is not a plain 8-bit RGB PNG")
    elif kind == b"IDAT":
      packed += body
    position += 12 + length
  lines = zlib.decompress(packed)
  stride = width * 3
  pixels = bytearray()
  previous = bytes(stride)
  for row in range(height):
    start = row * (stride + 1)
    filterType, line = lines[start], bytearray(lines[start + 1:start + 1 + stride])
    if filterType == 1:
      for index in range(3, stride):
        line[index] = (line[index] + line[index - 3]) & 255
    elif filterType == 2:
      line = bytearray((value + above) & 255 for value, above in zip(line, previous))
    elif filterType == 3:
      for index in range(stride):
        left = line[index - 3] if index >= 3 else 0
        line[index] = (line[index] + (left + previous[index]) // 2) & 255
    elif filterType == 4:
      for index in range(stride):
        above = previous[index]
        left, aboveLeft = (line[index - 3], previous[index - 3]) if index >= 3 else (0, 0)
        toLeft, toAbove, toAboveLeft = abs(above - aboveLeft), abs(left - aboveLeft), abs(left + above - 2 * aboveLeft)
        nearest = left if toLeft <= toAbove and toLeft <= toAboveLeft else above if toAbove <= toAboveLeft else aboveLeft
        line[index] = (line[index] + nearest) & 255
    elif filterType != 0:
      raise ValueError(f"{path} has a row with filter {filterType}")
    pixels += line
    previous = bytes(line)
  return width, height, bytes(pixels)


def pixelAt(picture, x, y):
  width, _, pixels = picture
  return tuple(pixels[(y * width + x) * 3:(y * width + x) * 3 + 3])


def identityIn(picture, left, top, width, height, vertical=False, reverse=False):
  """(clip number, frame number) read from the bands inside a region of a picture; vertical when the bands are
  stacked top to bottom, as in a picture rotated by a quarter turn."""
  digits = []
  for band in range(bandCount):
    position = (band + 0.5) / bandCount
    if reverse:
      position = 1 - position
    x = left + int(width * (0.5 if vertical else position))
    y = top + int(height * (position if vertical else 0.5))
    digits.append(sum(1 << bit for bit, level in zip((2, 1, 0), pixelAt(picture, x, y)) if level > 128))
  return digits[0] << 3 | digits[1], digits[2] << 9 | digits[3] << 6 | digits[4] << 3 | digits[5]


def identityOfPicture(path):
  picture = readPicture(path)
  return identityIn(picture, 0, 0, picture[0], picture[1])


def makeClickTrack(path, sampleRate, seconds, beatTimes, accentedBeats):
  """A mono 16-bit WAV: silence with a short click at each beat time, and a low thump under the accented beats."""
  samples = [0.0] * round(sampleRate * seconds)
  for beat, time in enumerate(beatTimes):
    start = round(time * sampleRate)
    for offset in range(min(round(0.03 * sampleRate), len(samples) - start)):
      decay = math.exp(-offset / (0.004 * sampleRate))
      samples[start + offset] += 0.5 * decay * math.sin(2 * math.pi * 2000 * offset / sampleRate)
    if beat in accentedBeats:
      for offset in range(min(round(0.15 * sampleRate), len(samples) - start)):
        decay = math.exp(-offset / (0.04 * sampleRate))
        samples[start + offset] += 0.45 * decay * math.sin(2 * math.pi * 60 * offset / sampleRate)
  with wave.open(path, "wb") as track:
    track.setnchannels(1)
    track.setsampwidth(2)
    track.setframerate(sampleRate)
    track.writeframes(struct.pack(f"<{len(samples)}h", *(round(max(-1.0, min(1.0, sample)) * 32767) for sample in samples)))
  return path
