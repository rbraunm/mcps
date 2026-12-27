"""Sources the tests generate with real ffmpeg. Every video frame carries its clip's number and its own frame number
as six colour bands (three bits a band, each channel low or high), which survive encoding and scaling, so a test
can read back exactly which frame of which clip a picture shows."""
import array
import atexit
import base64
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import wave
import zlib

from videoEdit import projectFiles, projectHistories, sourceLibrary
from videoEdit.mediaCache import MediaCache
from videoEdit.mediaRoots import MediaRoots
from videoEdit.projectContext import ProjectContext
from videoEdit.mediaTools import MediaTools, toolsFromEnvironment

machineFolder = tempfile.TemporaryDirectory()
atexit.register(machineFolder.cleanup)


def newCache():
  """A machine's media cache of its own, empty, in the tests' temporary folder."""
  with tempfile.NamedTemporaryFile(suffix=".sqlite3", dir=machineFolder.name, delete=False) as file:
    return MediaCache(file.name)


tools = toolsFromEnvironment(os.environ, newCache())


def newTools(**settings):
  """Tools as on another machine: the same programs with a media cache of their own, empty."""
  return MediaTools(os.path.dirname(tools.ffmpeg), os.path.dirname(tools.labelFont), newCache(), **settings)


def watchedTools(seen, after=None, reports=None):
  """The tests' tools, noting in seen the program and arguments of every run they start, and in reports, when
  given, what each run reported; after(program, arguments) is called when a run has ended, standing in for what
  another program does to a file meanwhile."""
  class Watched(MediaTools):
    def run(self, program, arguments, reads):
      seen.append((os.path.basename(program), arguments))
      result = super().run(program, arguments, reads)
      if reports is not None:
        reports.append(result[1])
      if after is not None:
        after(os.path.basename(program), arguments)
      return result

    def countFFmpegOutput(self, arguments):
      seen.append((os.path.basename(self.ffmpeg), arguments))
      return super().countFFmpegOutput(arguments)
  watched = Watched.__new__(Watched)
  watched.__dict__.update(tools.__dict__)
  return watched


def newRoots(**folders):
  """A machine's media roots file of its own, in the tests' temporary folder, mapping the given names."""
  with tempfile.NamedTemporaryFile("w", suffix=".json", dir=machineFolder.name, delete=False, encoding="utf-8") as file:
    json.dump(folders, file)
  return MediaRoots(file.name)


roots = newRoots()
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
# Every thirtieth frame is a keyframe that does not close its group: the B-frames shown just before it are stored
# after it and lean on the group before, as in broadcast streams, Blu-ray and AVCHD.
openGroups = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "30", "-bf", "3", "-x264opts",
  "open_gop=1:scenecut=0:b-adapt=0"]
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
    makeVideo(os.path.join(folder, "interlaced.mp4"), 8, 30, "25",
      ["-vf", "setfield=tff", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-flags", "+ilme+ildct", "-x264opts", "tff=1"])
    # Two fields of different moments in every frame, in a file that has no place to say so: 48 frames a second woven
    # into 24, a bar of one line's height moving under them.
    runFFmpeg(["-f", "lavfi", "-i", "testsrc2=s=192x108:r=48:d=1.5", "-vf", "tinterlace=interleave_top,setfield=prog",
      "-c:v", "ffv1", "-pix_fmt", "yuv420p", os.path.join(folder, "combed.avi")])
    makeVideo(os.path.join(folder, "tenBit.mov"), 9, 10, "25", ["-c:v", "prores_ks", "-profile:v", "0"])
    # The stream's own colour tags, as numbers of the H.264 standard: 9 and 16 are BT.2020 and the PQ curve, 1 is BT.709.
    makeVideo(os.path.join(folder, "brightRange.mp4"), 10, 10, "25", [*h264, "-bsf:v",
      "h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9"])
    makeVideo(os.path.join(folder, "tagged.mp4"), 11, 10, "25", [*h264, "-color_range", "tv", "-bsf:v",
      "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1"])
    # The last 45 frames of plain.mp4 by stream copy: the file holds the 60 packets from the keyframe before, and
    # an edit list that says the picture starts 15 frames in.
    runFFmpeg(["-ss", "1.5", "-i", os.path.join(folder, "plain.mp4"), "-c", "copy", os.path.join(folder, "trimmed.mp4")])
    # A transport stream without its first ten packets, so that it starts between keyframes.
    makeVideo(os.path.join(folder, "whole.ts"), 12, 60, "30", h264)
    runFFmpeg(["-i", os.path.join(folder, "whole.ts"), "-c", "copy", "-bsf:v", "noise=drop=lt(n\\,10)",
      os.path.join(folder, "midGroup.ts")])
    runFFmpeg(["-display_rotation", "45", "-i", os.path.join(folder, "plain.mp4"), "-c", "copy", "-an",
      os.path.join(folder, "tilted.mp4")])
    makeVideo(os.path.join(folder, "openGroups.ts"), 13, 150, "30", openGroups)
    makeVideo(os.path.join(folder, "openGroups.mp4"), 14, 150, "30", openGroups)
    # The same stream without its first forty packets: it starts between keyframes, and its first keyframe is one
    # that leans on pictures the file no longer holds.
    runFFmpeg(["-i", os.path.join(folder, "openGroups.ts"), "-c", "copy", "-bsf:v", "noise=drop=lt(n\\,40)",
      os.path.join(folder, "openMidGroup.ts")])
    # Streams that count time in ticks of a whole frame: every AVI, and a MOV written with its rate as time scale.
    makeVideo(os.path.join(folder, "coarse.avi"), 15, 75, "25", [*h264, "-bf", "0"])
    makeVideo(os.path.join(folder, "coarseNTSC.avi"), 16, 60, "30000/1001", ["-c:v", "mjpeg", "-q:v", "3"])
    makeVideo(os.path.join(folder, "coarse.mov"), 17, 90, "30", [*h264, "-video_track_timescale", "30"])
    # One picture and two sounds, as a game capture has: the game at 48 kHz and a microphone at 44.1 kHz.
    runFFmpeg(["-i", os.path.join(folder, "plain.mp4"), "-f", "lavfi", "-i",
      "sine=frequency=880:sample_rate=44100:duration=2", "-map", "0:v", "-map", "0:a", "-map", "1:a", "-c:v", "copy",
      "-c:a", "aac", "-metadata:s:a:0", "title=game", "-metadata:s:a:1", "title=microphone",
      os.path.join(folder, "twoSounds.mkv")])
    damage(os.path.join(folder, "plain.mp4"), os.path.join(folder, "damaged.mp4"))
    standardFolder = folder
  return standardFolder


def damage(source, target):
  """Copies an MP4 with 600 bytes a third of the way into its media data overwritten."""
  with open(source, "rb") as intact:
    content = bytearray(intact.read())
  mediaData = content.find(b"mdat")
  first = mediaData + int.from_bytes(content[mediaData - 4:mediaData], "big") // 3
  for offset in range(first, first + 600):
    content[offset] = (content[offset] * 7 + 13) & 255
  with open(target, "wb") as damaged:
    damaged.write(content)


class ProjectFolder(tempfile.TemporaryDirectory):
  """A temporary folder that is a project: its history is let go of before the folder goes."""

  def cleanup(self):
    projectHistories.close(self.name)
    super().cleanup()


def projectWith(*fileNames):
  """A new project folder holding copies of the named standard sources in its media folder."""
  project = ProjectFolder()
  projectFiles.createProject(project.name)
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


def identityThroughFFmpeg(path):
  """identityOfPicture for a picture of the standard frame size, with ffmpeg reading the PNG: for tests that look at
  hundreds of pictures, which readPicture's own decoder, kept simple to be trusted, is too slow for."""
  pixels = runFFmpeg(["-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
  if len(pixels) != frameWidth * frameHeight * 3:
    raise ValueError(f"{path} is not {frameWidth} by {frameHeight}")
  return identityIn((frameWidth, frameHeight, pixels), 0, 0, frameWidth, frameHeight)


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


faultyFrameCount = 120


def faultyFrame(frameNumber):
  """One frame of the clip with planted faults: a striped picture with a white square that moves four pixels a
  frame. Frames 20 to 27 are black; 40 to 47 repeat frame 40; frame 60 alone is the picture inverted; from frame 80
  the stripes run the other way in other colours; from frame 100 the left quarter is 40 levels brighter."""
  if 20 <= frameNumber <= 27:
    return bytes(frameWidth * frameHeight * 3)
  moving = 40 if 40 <= frameNumber <= 47 else frameNumber
  squareLeft = (4 * moving) % (frameWidth - 16)
  rows = []
  for y in range(frameHeight):
    row = bytearray()
    for x in range(frameWidth):
      if frameNumber < 80:
        colour = (90, 60, 40) if (x // 24) % 2 == 0 else (60, 90, 120)
      else:
        colour = (200, 180, 90) if (y // 18) % 2 == 0 else (20, 30, 140)
      if frameNumber >= 100 and x < frameWidth // 4:
        colour = tuple(level + 40 for level in colour)
      if squareLeft <= x < squareLeft + 16 and 46 <= y < 62:
        colour = (235, 235, 235)
      if frameNumber == 60:
        colour = tuple(255 - level for level in colour)
      row += bytes(colour)
    rows.append(bytes(row))
  return b"".join(rows)


def makeFaultyClip(path):
  frames = b"".join(faultyFrame(frameNumber) for frameNumber in range(faultyFrameCount))
  runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{frameWidth}x{frameHeight}", "-r", "30", "-i", "-", "-c:v",
    "libx264", "-qp", "0", "-pix_fmt", "yuv444p", "-g", "30", path], frames)
  return path


def identitiesOfVideo(path, scaled=False):
  """(clip number, frame number) of every frame of a 192 by 108 video, in order; a black frame reads as (0, 0).
  scaled: the video is of another size and of the same shape, and is read scaled down to that size."""
  pixels = runFFmpeg(["-i", path, *(["-vf", f"scale={frameWidth}:{frameHeight}:flags=neighbor"] if scaled else []),
    "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
  size = frameWidth * frameHeight * 3
  if len(pixels) % size:
    raise ValueError(f"{path} is not {frameWidth} by {frameHeight}")
  return [identityIn((frameWidth, frameHeight, pixels[offset:offset + size]), 0, 0, frameWidth, frameHeight)
    for offset in range(0, len(pixels), size)]


def soundOf(path, sampleRate=48000):
  """The sound of a file as mono 16-bit samples."""
  return array.array("h", runFFmpeg(["-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(sampleRate), "-f", "s16le", "-"]))


def writeWave(path, sampleRate, samples):
  """A mono 16-bit WAV of samples from -1 to 1."""
  with wave.open(path, "wb") as track:
    track.setnchannels(1)
    track.setsampwidth(2)
    track.setframerate(sampleRate)
    track.writeframes(struct.pack(f"<{len(samples)}h", *(round(max(-1.0, min(1.0, sample)) * 32767) for sample in samples)))
  return path


loggedTemplates = {}


def loggedProject(roots, **sources):
  """A new project whose library holds the named standard sources, logged under the given names; returns
  (the project's temporary folder, its ProjectContext). The sources are measured once per test run and the project
  that holds them copied for each call: a project names its own media by path under itself, so a copy is whole."""
  wanted = tuple(sorted(sources.items()))
  if wanted not in loggedTemplates:
    template = projectWith(*set(sources.values()))
    atexit.register(template.cleanup)
    for name, fileName in sources.items():
      sourceLibrary.logSource(tools, roots, template.name, os.path.join(template.name, "media", fileName), name, False)
    projectHistories.close(template.name)
    loggedTemplates[wanted] = template
  holder = ProjectFolder()
  shutil.copytree(loggedTemplates[wanted].name, holder.name, dirs_exist_ok=True)
  return holder, ProjectContext(tools, roots, holder.name)


def noise(seed, sampleCount):
  """Samples from -0.5 to 0.5 that repeat nowhere, the same for a seed on every run: a sound whose every stretch
  is like no other stretch of it."""
  state, samples = seed, []
  for _ in range(sampleCount):
    state = (state * 1103515245 + 12345) & 0x7fffffff
    samples.append(state / 0x7fffffff - 0.5)
  return samples


def makeSoundVideo(path, clipNumber, frameCount, frameRate, samples, sampleRate=48000, soundDelay=None):
  """Identified frames with a mono sound of the given samples, kept as they are (16-bit PCM in Matroska); with
  soundDelay the sound starts that many seconds after the first frame."""
  wavePath = path + ".wav"
  writeWave(wavePath, sampleRate, samples)
  frames = b"".join(frameBytes(clipNumber, frameNumber) for frameNumber in range(frameCount))
  runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{frameWidth}x{frameHeight}", "-r", frameRate, "-i", "-",
    *([] if soundDelay is None else ["-itsoffset", soundDelay]), "-i", wavePath, *h264, "-c:a", "pcm_s16le", path], frames)
  os.remove(wavePath)
  return path


def makeStill(path, width, height, pixel):
  """A PNG whose pixel (x, y) is pixel(x, y): three levels, or four with alpha."""
  values = [pixel(x, y) for y in range(height) for x in range(width)]
  runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24" if len(values[0]) == 3 else "rgba", "-s", f"{width}x{height}", "-i",
    "-", "-frames:v", "1", path], bytes(level for value in values for level in value))
  return path


layerSide = 64
layerFolder = None


def layerSources():
  """A folder of sources for the layer tests, made once per test run. across.png and down.png, 256 by 256, hold
  every level across and down, so one laid on the other holds every pair of levels. The others are 64 by 64 unless
  said: ramp.png holds its own coordinates, red 4 * x and green 4 * y, without blue, so the place a pixel was taken
  from can be read off its colour; blue.png is pure blue, so that under a layer without blue the result's blue is
  255 less the layer's alpha; white.png; window.png is the ramp with alpha 255 in its left half and 4 * y in its
  right; narrow.png is orange, 32 by 64; mark.png is a soft white mark on black about column 40 and row 28, whose
  place can be measured to a fraction of a pixel; alpha.mov is 192 by 108, 30 identified frames a second whose upper half
  is opaque and whose lower half is transparent."""
  global layerFolder
  if layerFolder is None:
    holder = tempfile.TemporaryDirectory()
    atexit.register(holder.cleanup)
    folder = holder.name
    makeStill(os.path.join(folder, "across.png"), 256, 256, lambda x, y: (x, x, x))
    makeStill(os.path.join(folder, "down.png"), 256, 256, lambda x, y: (y, y, y))
    makeStill(os.path.join(folder, "ramp.png"), layerSide, layerSide, lambda x, y: (4 * x, 4 * y, 0))
    makeStill(os.path.join(folder, "blue.png"), layerSide, layerSide, lambda x, y: (0, 0, 255))
    makeStill(os.path.join(folder, "white.png"), layerSide, layerSide, lambda x, y: (255, 255, 255))
    makeStill(os.path.join(folder, "window.png"), layerSide, layerSide,
      lambda x, y: (4 * x, 4 * y, 0, 255 if x < layerSide // 2 else 4 * y))
    makeStill(os.path.join(folder, "narrow.png"), layerSide // 2, layerSide, lambda x, y: (255, 128, 0))
    makeStill(os.path.join(folder, "mark.png"), layerSide, layerSide,
      lambda x, y: (round(255 * math.exp(-((x - 40) ** 2 + (y - 28) ** 2) / 18)),) * 3)
    runFFmpeg(["-i", os.path.join(folder, "ramp.png"), "-q:v", "2", os.path.join(folder, "ramp.jpg")])
    frames = b"".join(bytes(level for row in range(frameHeight) for offset in range(0, frameWidth * 3, 3)
      for level in (*picture[offset:offset + 3], 255 if row < frameHeight // 2 else 0))
      for picture in (frameBytes(18, frameNumber, frameWidth, 1) for frameNumber in range(30)))
    runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{frameWidth}x{frameHeight}", "-r", "30", "-i", "-", "-c:v",
      "png", os.path.join(folder, "alpha.mov")], frames)
    layerFolder = folder
  return layerFolder


def layerProject(roots, **sources):
  """loggedProject for sources of layerSources(), standardSources() and sourceKinds() alike."""
  wanted = ("layers", *sorted(sources.items()))
  if wanted not in loggedTemplates:
    template = ProjectFolder()
    atexit.register(template.cleanup)
    projectFiles.createProject(template.name)
    os.makedirs(os.path.join(template.name, "media"))
    for name, fileName in sources.items():
      found = [folder for folder in (layerSources(), standardSources(), sourceKinds())
        if os.path.exists(os.path.join(folder, fileName))]
      path = shutil.copyfile(os.path.join(found[0], fileName), os.path.join(template.name, "media", fileName))
      sourceLibrary.logSource(tools, roots, template.name, path, name, False)
    projectHistories.close(template.name)
    loggedTemplates[wanted] = template
  holder = ProjectFolder()
  shutil.copytree(loggedTemplates[wanted].name, holder.name, dirs_exist_ok=True)
  return holder, ProjectContext(tools, roots, holder.name)


quadrantColours = ((224, 32, 32), (32, 224, 32), (32, 32, 224), (224, 224, 224))
quadrantSize = (96, 64)
# For each EXIF orientation, 1 to 8, the quadrant of the stored picture (0 top left, 1 top right, 2 bottom left, 3
# bottom right) that is shown top left, top right, bottom left and bottom right, as the EXIF standard defines the
# orientations: 2 mirrors left to right, 3 turns half round, 4 mirrors top to bottom, 5 swaps rows and columns, 6
# turns a quarter clockwise, 7 swaps them the other way, 8 turns a quarter counter-clockwise.
shownQuadrants = {1: (0, 1, 2, 3), 2: (1, 0, 3, 2), 3: (3, 2, 1, 0), 4: (2, 3, 0, 1), 5: (0, 2, 1, 3), 6: (2, 0, 3, 1),
  7: (3, 1, 2, 0), 8: (1, 3, 0, 2)}
animationTimes = (0, 10, 30, 35, 75, 85)
# Pictures of 32 by 16 saved by Pillow 13, of kinds ffmpeg does not write: the four quadrant colours as a
# progressive JPEG (quality 90, no chroma subsampling) and as a CMYK JPEG, and the grey level 8 * x as a grey JPEG
# (quality 95).
progressiveJPEG = (
  "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQgFBQQEBQoHBwYIDAoMDAsKCwsNDhIQDQ4RDgsLEBYQERMU"
  "FRUVDA8XGBYUGBIUFRT/2wBDAQMEBAUEBQkFBQkUDQsNFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU"
  "FBQUFBQUFBT/wgARCAAQACADAREAAhEBAxEB/8QAFwABAQEBAAAAAAAAAAAAAAAAAAcGCP/EABgBAQEBAQEAAAAAAAAAAAAAAAAI"
  "BgUH/9oADAMBAAIQAxAAAAHF5SgBSspCgg1reqjuOf8ArD//xAAUEAEAAAAAAAAAAAAAAAAAAAAw/9oACAEBAAEFAg//xAAUEQEA"
  "AAAAAAAAAAAAAAAAAAAw/9oACAEDAQE/AQ//xAAUEQEAAAAAAAAAAAAAAAAAAAAw/9oACAECAQE/AQ//xAAUEAEAAAAAAAAAAAAA"
  "AAAAAAAw/9oACAEBAAY/Ag//xAAUEAEAAAAAAAAAAAAAAAAAAAAw/9oACAEBAAE/IQ//2gAMAwEAAgADAAAAEEv7QP/EABQRAQAA"
  "AAAAAAAAAAAAAAAAADD/2gAIAQMBAT8QD//EABQRAQAAAAAAAAAAAAAAAAAAADD/2gAIAQIBAT8QD//EABQQAQAAAAAAAAAAAAAA"
  "AAAAADD/2gAIAQEAAT8QD//Z")
cmykJPEG = (
  "/9j/7gAOQWRvYmUAZAAAAAAA/9sAQwANCQoLCggNCwoLDg4NDxMgFRMSEhMnHB4XIC4pMTAuKS0sMzpKPjM2RjcsLUBXQUZMTlJT"
  "UjI+WmFaUGBKUVJP/8AAFAgAEAAgBEMRAE0RAFkRAEsRAP/EAB8AAAEFAQEBAQEBAAAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIB"
  "AwMCBAMFBQQEAAABfQECAwAEEQUSITFBBhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZH"
  "SElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfIycrS09TV"
  "1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/aAA4EQwBNAFkASwAAPwDu64SuEr06iiiivCa92ooooooorwmvdqKKKKK92r3aiiii"
  "iiv/2Q==")
greyJPEG = (
  "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAIBAQEBAQIBAQECAgICAgQDAgICAgUEBAMEBgUGBgYFBgYGBwkIBgcJBwYGCAsICQoK"
  "CgoKBggLDAsKDAkKCgr/wAALCAAQACABAREA/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF"
  "BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
  "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi"
  "4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/APxv/Zt/5d/wr9AP2bf+Xf8ACv0A/Zt/5d/wr9AP2bf+Xf8ACv4//wBm3/l3/Cv0"
  "A/Zt/wCXf8K/QD9m3/l3/Cv0A/Zt/wCXf8K//9k=")


def quadrantOf(x, y, size):
  return (x >= size[0] // 2) + 2 * (y >= size[1] // 2)


def withOrientation(jpeg, orientation):
  """The bytes of a JPEG with an EXIF segment stating an orientation, 1 to 8, put after its start marker."""
  exif = (b"Exif\x00\x00II*\x00\x08\x00\x00\x00" + struct.pack("<H", 1)
    + struct.pack("<HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack("<I", 0))
  return jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + jpeg[2:]


def writePalettePNG(path, width, height, palette, index, alphas=None):
  """A PNG of palette colours whose pixel (x, y) has the palette's colour number index(x, y); alphas gives the
  palette's colours their alpha, in order, and is left out for a palette without any."""
  rows = b"".join(b"\x00" + bytes(index(x, y) for x in range(width)) for y in range(height))
  chunk = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
  content = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0))
  content += chunk(b"PLTE", bytes(level for colour in palette for level in colour))
  if alphas is not None:
    content += chunk(b"tRNS", bytes(alphas))
  with open(path, "wb") as picture:
    picture.write(content + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
  return path


def writeTIFF(path, width, height, pages, inks=False):
  """An uncompressed TIFF of one page per pixel function: pixel(x, y) gives three levels, or with inks the four of
  cyan, magenta, yellow and black."""
  samples = 4 if inks else 3
  content = bytearray(b"II*\x00" + bytes(4))
  link = 4
  for pixel in pages:
    strip = len(content)
    content += bytes(level for y in range(height) for x in range(width) for level in pixel(x, y))
    bits = len(content)
    content += struct.pack(f"<{samples}H", *[8] * samples)
    tags = [(256, 3, 1, width), (257, 3, 1, height), (258, 3, samples, bits), (259, 3, 1, 1), (262, 3, 1, 5 if inks else 2),
      (273, 4, 1, strip), (277, 3, 1, samples), (278, 3, 1, height), (279, 4, 1, width * height * samples)]
    struct.pack_into("<I", content, link, len(content))
    content += struct.pack("<H", len(tags))
    for tag, kind, count, value in tags:
      content += struct.pack("<HHI", tag, kind, count) + (struct.pack("<HH", value, 0) if kind == 3 and count == 1
        else struct.pack("<I", value))
    link = len(content)
    content += bytes(4)
  with open(path, "wb") as picture:
    picture.write(content)
  return path


kindFolder = None


def sourceKinds():
  """A folder of pictures of many kinds, made once per test run. quadrants.png, 96 by 64, holds one of
  quadrantColours in each quarter, and exif1.jpg to exif8.jpg are that picture as a JPEG stating each EXIF
  orientation; mirrored.mp4 is plain.mp4 with a display matrix that mirrors it. grey.png holds the level 4 * x,
  greyClear.png the same with the alpha 4 * y, and grey.mkv ten frames of the level 30 and ten of the level 4 * x,
  stored without colour. palette.png holds the quadrant colours as a palette, paletteClear.png the same with the
  bottom right colour's alpha 0. progressive.jpg, cmyk.jpg and grey.jpg are the embedded pictures of 32 by 16. clear.tif and clear.webp, 64 by 64, hold
  red 4 * x and green 4 * y with the alpha 4 * x. moving.gif, moving.png and moving.webp hold five identified
  frames at the times animationTimes, in hundredths of a second, the last of which is where the last frame ends.
  pages.tif holds three pages and inks.tif one page of printing inks."""
  global kindFolder
  if kindFolder is None:
    holder = tempfile.TemporaryDirectory()
    atexit.register(holder.cleanup)
    folder = holder.name
    made = lambda name: os.path.join(folder, name)
    quadrant = lambda x, y: quadrantColours[quadrantOf(x, y, quadrantSize)]
    makeStill(made("quadrants.png"), *quadrantSize, quadrant)
    runFFmpeg(["-i", made("quadrants.png"), "-pix_fmt", "yuvj444p", "-q:v", "2", made("quadrants.jpg")])
    with open(made("quadrants.jpg"), "rb") as picture:
      jpeg = picture.read()
    for orientation in shownQuadrants:
      with open(made(f"exif{orientation}.jpg"), "wb") as picture:
        picture.write(withOrientation(jpeg, orientation))
    plain = os.path.join(standardSources(), "plain.mp4")
    runFFmpeg(["-display_hflip", "-i", plain, "-c", "copy", "-an", made("mirrored.mp4")])
    ramp = bytes(4 * x for y in range(layerSide) for x in range(layerSide))
    grey = ["-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{layerSide}x{layerSide}"]
    runFFmpeg([*grey, "-i", "-", "-frames:v", "1", made("grey.png")], ramp)
    runFFmpeg([*grey, "-r", "10", "-i", "-", "-c:v", "ffv1", made("grey.mkv")],
      bytes([30]) * (layerSide * layerSide * 10) + ramp * 10)
    runFFmpeg(["-f", "rawvideo", "-pix_fmt", "ya8", "-s", f"{layerSide}x{layerSide}", "-i", "-", "-frames:v", "1",
      made("greyClear.png")], bytes(level for y in range(layerSide) for x in range(layerSide) for level in (4 * x, 4 * y)))
    index = lambda x, y: quadrantOf(x, y, quadrantSize)
    writePalettePNG(made("palette.png"), *quadrantSize, quadrantColours, index)
    writePalettePNG(made("paletteClear.png"), *quadrantSize, quadrantColours, index, (255, 255, 255, 0))
    for name, content in (("progressive.jpg", progressiveJPEG), ("cmyk.jpg", cmykJPEG), ("grey.jpg", greyJPEG)):
      with open(made(name), "wb") as picture:
        picture.write(base64.b64decode(content))
    clear = bytes(level for y in range(layerSide) for x in range(layerSide) for level in (4 * x, 4 * y, 0, 4 * x))
    rgba = ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{layerSide}x{layerSide}", "-i", "-", "-frames:v", "1"]
    runFFmpeg([*rgba, made("clear.tif")], clear)
    runFFmpeg([*rgba, "-c:v", "libwebp", "-lossless", "1", made("clear.webp")], clear)
    frames = b"".join(frameBytes(19, frameNumber) for frameNumber in range(len(animationTimes) - 1))
    timed = ("settb=1/100,setpts='" + "+".join(f"{time}*eq(N,{number})" for number, time in enumerate(animationTimes[:-1]))
      + "'")
    moving = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{frameWidth}x{frameHeight}", "-r", "100", "-i", "-", "-vf",
      timed, "-fps_mode", "passthrough"]
    last = str(animationTimes[-1] - animationTimes[-2])
    runFFmpeg([*moving, "-final_delay", last, made("moving.gif")], frames)
    runFFmpeg([*moving, "-f", "apng", "-plays", "1", "-final_delay", f"{last}/100", made("moving.png")], frames)
    runFFmpeg([*moving, "-c:v", "libwebp_anim", "-lossless", "1", made("moving.webp")], frames)
    page = lambda number: lambda x, y: quadrantColours[(quadrantOf(x, y, (32, 16)) + number) % 4]
    writeTIFF(made("pages.tif"), 32, 16, [page(0), page(1), page(2)])
    writeTIFF(made("inks.tif"), 32, 16, [lambda x, y: (4 * x, 8 * y, 0, 32)], inks=True)
    kindFolder = folder
  return kindFolder
