"""The compiler from a timeline to ffmpeg, and the renders it makes.

A stretch of the cut is rendered as pieces: each piece is the frames over which the same layers reach the screen
(cutLayers.py), made by one ffmpeg command and kept in the project's cache under a key that is the hash of
everything that decides its pixels: per layer the source's content hash, where in the source it starts, speed,
blend mode, and its opacity level and the values of its transform on every frame of the piece; and frame count,
rate, size, colour, encoding, anything burned in and the font it is drawn with, this compiler's version and ffmpeg's
version. A piece whose key is in the cache is not rendered again; an edit changes the keys of the pieces it touches
and no others. The cut is the pieces joined without re-encoding, with its sound, the mix (cutSound.py), laid under
them: encoded once and kept under the hash of everything that decides its samples.

A piece is composited in planar R'G'B' at full range, 8 bits, with alpha: each layer's source is converted to that
from the matrix and range the colour rule gives it, the layers are laid onto opaque black from the bottom, and the
result is converted once to the render's matrix at limited range. A value that changes over a piece (an opacity
level, what a transition mixes by, what crop leaves) is handed to ffmpeg as the numbers it has on the piece's
frames, picked by each frame's time. A transform's map is the one exception: the filter that resamples by it,
perspective, knows no time, and picks by its own count of frames, on a stream that holds exactly the piece's.

Which source frame shows on each frame of each layer is checked on every render: ffmpeg reports a checksum of every
frame a layer's chain puts out, before anything is done to its pixels, and each must be the checksum the source
frame the timeline's rule names (the frame on screen at the source time the shot's speed has brought it to; a
still's one frame) had when its clip was logged. Where a shot shows generated pictures between its source frames,
the frames handed to the generator are proven so, and of what it puts out the frames that are source frames.

A shot that shows another timeline of the project is compiled into the same graph: the pieces of that timeline
that hold the frames the shot shows are composited as its own renderer composites them, at the size the shot needs,
put end to end, and the frames picked from that stream as a clip's are. So such a shot is made of proven source
frames like any other, with nothing encoded in between, and its key holds what decides those pieces' pixels.

A file of the cache carries its own proof in its name: its key, its size and the start of its SHA-256. A file that
no longer has the size its name states, or for a final render the content, is thrown away and made again.

Joining costs ffmpeg a look into every file it joins, which for a piece at full size is the decoding of a frame. So
a cut of many pieces is joined in two steps: its pieces into groups of about sixteen, kept in the cache like the
pieces, and the groups into the cut. An edit then joins the group it touched again and no other.

A render of one of a timeline's outputs (cutOutputs.py) is made of the same pieces: each is composited as for the
timeline's own render but without its titles, the output's frame is then taken out of the composite, by the framing
of each of the piece's frames, and the titles, laid out in the output's own frame, are laid on that, before it is
encoded as the output states. What decides that goes into the piece's key, so the cache keeps the pieces of every
output, and of the timeline itself, apart."""
import bisect
import contextlib
import dataclasses
import functools
import hashlib
import json
import math
import os
import re
import tempfile
import threading

import numpy
import uuid
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from videoEdit import (cutOutputs, cutSound, keyframes, mediaCache, shotCleaning, shotColour, shotLooks, shotMasks, shotStabilizing,
  shotTime, shotTitles, songMap, sourceColour, sourceProbe)
from videoEdit.blendModes import blendModes, normal
from videoEdit.cutLayers import (Change, Layers, Piece, coversFrame, dipColours, opaque, rounded, runsOf, softnessSteps,
  wipeSteps)
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, decoderComplaints, ownRender, pictureInput, provenFrames
from videoEdit.projectFiles import ProjectError, cacheFolderName, derivedFolder, partialMark, unfinished, whileHeldOpen
from videoEdit.sourceLibrary import logAgain, requireAsLogged
from videoEdit.timelineModel import loadTimeline, timelineNames

compilerVersion = 18
# Pieces rendered at once: the encoder of a piece at final quality keeps every core busy by itself, and a draft's
# does not.
encodings = {"final": (("-c:v", "libx264", "-preset", "medium", "-crf", "16"), 4),
  "draft": (("-c:v", "libx264", "-preset", "veryfast", "-crf", "24"), 8)}
# How many frames later than on screen x264, as set here, may put a frame into the file.
reorderedFrames = 2
smallestRenderWidth = 64
burnInLeft, burnInTop, burnInBorder = 8, 8, 4
# Consolas gives every character the same width, this share of the font size; no glyph of the burn-in is taller
# than three quarters of the font size. Measured on drawtext's boxes from 10 to 180 pixels.
burnInAdvance = Fraction(1126, 2048)
burnInGlyphHeight = Fraction(3, 4)
proofDigits = 16
cacheKinds = ("pieces", "groups", "sound")
proofsAtOnce = 8
# A cut of fewer pieces is joined straight from them. In a longer one a group ends after a piece whose key is one
# of every sixteenth, and at the latest after sixty-four pieces.
smallestGroupedCut = 32
groupEvery = 16
largestGroup = 64
composited = (sourceColour.rgbMatrix, "pc")
# The scaler is told to work each pixel's colour out from that pixel's own samples and to round, not to cut off.
conversion = "flags=bicubic+accurate_rnd+full_chroma_int"
levelPlaneSide = 16
# How many pixels of its source, either side, the scaler reaches for one pixel it puts out when it enlarges: two
# for the brightness, and as many of a colour plane stored at a quarter of the width, which are four apiece.
scalerReach = 8
# The colour planes of a stream may be stored at a quarter of its size, so a part of a picture starts and ends on
# every fourth pixel.
chromaGrid = 4
# A piece that resamples a plane of more pixels than this is rendered while no other such piece is: ffmpeg holds a
# plane several times over, at four bytes a pixel, and four pieces of the largest plane at once would take more
# memory than a workstation has. (A plane of this size is four frames of 3840 by 2160.)
largePlane = 4 * 3840 * 2160
largePlaneGate = threading.Lock()
keptFile = re.compile(r"\A([0-9a-f]{40})-([0-9]+)-([0-9a-f]{16})\.[a-z0-9]+\Z")
profileFolder = re.compile(r"\A(whole|seen)-(full|[0-9]+)-(burned|plain)-(final|draft)\Z")


@dataclasses.dataclass(frozen=True)
class Profile:
  """How a render is made: its width (None for the timeline's own size), whether shot numbers and timecode are
  burned in, the name of its video encoding, and whether every source and the song are read whole and hashed for
  it, whatever this machine remembers of the files."""
  width: int | None
  burnIn: bool
  encoding: str
  readWhole: bool
  output: str | None = None

  @property
  def folderName(self):
    """The folder of the cache that holds this profile's pieces; the profile can be read back from it, but for
    the output it renders, whose pieces differ by their keys. A piece made while its source was read whole is kept
    apart from one made on this machine's memory of the file, so a final render never takes a piece from a look
    that trusted a size and a modified time."""
    return "-".join(["whole" if self.readWhole else "seen", "full" if self.width is None else str(self.width),
      "burned" if self.burnIn else "plain", self.encoding])

  @classmethod
  def ofFolder(cls, name):
    """The profile a folder of the cache was named by, or None for another folder."""
    found = profileFolder.match(name)
    if not found:
      return None
    profile = cls(None if found.group(2) == "full" else int(found.group(2)), found.group(3) == "burned",
      found.group(4), found.group(1) == "whole")
    return profile if profile.folderName == name else None


def frameOf(timeline, output):
  """(width, height) of the frame a render shows at full size: the timeline's own, or that of one of its outputs,
  named."""
  if output is None:
    return timeline.width, timeline.height
  return timeline.output(output).width, timeline.output(output).height


def isRenderWidth(timeline, width, output=None):
  return smallestRenderWidth <= width <= frameOf(timeline, output)[0] and width % 2 == 0


def renderSize(timeline, profile):
  frame = frameOf(timeline, profile.output)
  if profile.width is None:
    return frame
  if not isRenderWidth(timeline, profile.width, profile.output):
    raise ProjectError(f"a render's width is even, from {smallestRenderWidth} to the "
      + ("timeline's" if profile.output is None else f"output {profile.output}'s") + f" {frame[0]}, got {profile.width}")
  return profile.width, 2 * round(Fraction(frame[1] * profile.width, 2 * frame[0]))


def literal(value):
  """A number as ffmpeg reads it, to the last bit of the double it is nearest to."""
  return str(value) if isinstance(value, int) else repr(float(value))


def tableOver(variable, rows):
  """An expression that picks a value by where a variable lies: rows are (from, value) in rising order of from, a
  row's value holding from its own from up to the next row's, and the first row's below that too."""
  def among(low, high):
    if high - low == 1:
      return rows[low][1]
    middle = (low + high) // 2
    return f"if(lt({variable},{rows[middle][0]}),{among(low, middle)},{among(middle, high)})"
  return among(0, len(rows))


def onTime(values, frameRate):
  """An expression of a frame's time T that is values[k] on frame k of a piece: the numbers a value has on the
  piece's frames, picked by time halfway between two frames' times, never by a count of frames."""
  return tableOver("T", [(literal((first - Fraction(1, 2)) / frameRate), literal(value))
    for first, _, value in runsOf(values, 0)])


def onCounter(values):
  """An expression that is values[k] on frame k of a piece for ffmpeg's perspective filter, which counts the frames
  it has put out in `on` and has 1 there on its first frame: the numbers a value has on the piece's frames, picked
  by that count halfway between two frames'. The filter knows no time; it stands on a stream that holds exactly
  the piece's frames, so its count is the frame's number in the piece, plus 1."""
  return tableOver("on", [(literal(first + Fraction(1, 2)), literal(value)) for first, _, value in runsOf(values, 0)])


def perFrame(name, options, frameRate, fixed=()):
  """The filters that run one filter whose options change over a piece: options is {option: what it is on each of
  the piece's frames}, a number or the text of an expression, and fixed the options that stay. The filter is
  written with what the options are on the first frame, under a name of its own (as gblur@look3), and where they
  change a sendcmd filter before it gives it those of each later frame, at a time halfway between that frame's and
  the one before it. ffmpeg's filters take such a command before they are handed the frame that follows it."""
  written = lambda value: value if isinstance(value, str) else literal(value)
  frames = list(zip(*options.values()))
  first = ":".join([*fixed, *(f"{option}={written(value)}" for option, value in zip(options, frames[0]))])
  later = [(start, values) for start, _, values in runsOf(frames, 0)][1:]
  if not later:
    return [f"{name}={first}"]
  commands = ";".join(f"{literal((start - Fraction(1, 2)) / frameRate)} "
    + ",".join(f"{name} {option} {written(value)}" for option, value in zip(options, values)) for start, values in later)
  return [f"sendcmd=c='{commands}'", f"{name}={first}"]


def cornerOptions(layout, placements, plane, offset):
  """The options with which perspective resamples a plane of a size so that pixel (X, Y) of what it puts out takes
  the plane at the place the shot's transform maps the pixel's centre back to, on each frame of a piece; the
  shot's picture lies in the plane at an offset. perspective takes the map as the places in the plane that go to
  the four corners of what it puts out, counted in whole pixels with the far corners at the plane's width and
  height, and means the four pixels around a place by weights of 256ths."""
  rowPerColumn, rowPerRow = layout.downFactors
  corners = []
  for values in placements:
    perColumn, perRow, column, row = layout.sampling(values)[:4]
    downColumn, downRow = rowPerColumn * perRow, rowPerRow * perColumn
    left, top = column + offset[0], row + offset[1]
    corners.append((left, top, left + perColumn * plane[0], top + downColumn * plane[0], left + perRow * plane[1],
      top + downRow * plane[1], left + perColumn * plane[0] + perRow * plane[1],
      top + downColumn * plane[0] + downRow * plane[1]))
  named = ":".join(f"{name}='{onCounter([frame[place] for frame in corners])}'"
    for place, name in enumerate(("x0", "y0", "x1", "y1", "x2", "y2", "x3", "y3")))
  return f"{named}:interpolation=linear:sense=source:eval={'init' if len(set(corners)) == 1 else 'frame'}"


def sourcePart(stored, scaled, part):
  """((left, top, width, height) of a part of a stream's stored picture, the size that part is scaled to, where in
  it the wanted part of the scaled picture lies), for a part (left, top, width, height) of a picture scaled from
  the stored size to another; or None where the whole picture has to be scaled. Scaling the part alone gives the
  very pixels that scaling the whole gives, and costs what the part costs. That holds only where the scaler's
  steps are exact: it steps through its source by a whole number of 65536ths of a pixel for each pixel it puts
  out, of the brightness and of colour planes stored at half or a quarter of the size. So the size must grow or
  shrink by a ratio whose numerator is a power of two (twice, four times, 8/3, a half), the stored size be a
  multiple of four, and the part start and end on source pixels that are whole pixels of the scaled picture and
  of every colour plane, and reach far enough around what is wanted for the scaler's reach."""
  found = []
  for length, scaledLength, first, count in zip(stored, scaled, part[:2], part[2:]):
    ratio = Fraction(scaledLength, length)
    if ratio.numerator & (ratio.numerator - 1) or length % chromaGrid:
      return None
    grid = chromaGrid * ratio.denominator
    reach = scalerReach * math.ceil(max(1, 1 / ratio))
    low = max(0, (math.floor(first / ratio) - reach) // grid * grid)
    high = min(length, -(-(math.ceil((first + count) / ratio) + reach) // grid) * grid)
    found.append((low, high - low, int((high - low) * ratio), first - int(low * ratio)))
  if all(low == 0 and length == whole for (low, length, _, _), whole in zip(found, stored)):
    return None
  across, down = found
  return (across[0], down[0], across[1], down[1]), (across[2], down[2]), (across[3], down[3])


@dataclasses.dataclass(frozen=True)
class Ticks:
  """The ticks a layer's chain counts time in, and where each frame of its source lies on them. A stream may count
  time in ticks longer than a frame of the timeline (every AVI counts in frames of its own rate), and two frames of
  the timeline would then fall on one tick; so the chain counts in finer ticks, a whole number of which make up one
  of the stream's own and at least `finest` of which pass in a second. Every timestamp stays a whole number, so
  nothing rides on how a float rounds."""
  aSecond: int
  timestamps: tuple

  @classmethod
  def of(cls, frameTimes, finest):
    base = frameTimes.timeBase
    aSecond = base.denominator * math.ceil(finest / base.denominator)
    perTick = base * aSecond
    return cls(aSecond, tuple(timestamp * perTick.numerator for timestamp in frameTimes.timestamps))

  def picked(self, frames, backwards):
    """Filters after which a stream holds exactly the given frames of its source, which are in rising order: on
    the chain's ticks, ended after the last of them, the others dropped, and for a layer that goes backwards the
    frames in the opposite order. ffmpeg's reverse hands the frames' timestamps on in rising order while it turns
    the pictures round, so frame j of the stream then has the timestamp of frames[j] and the picture of the frame
    that many from the end."""
    rows, run = [(None, "0")], [frames[0], frames[0]]
    for frame in [*frames[1:], None]:
      if frame == run[1] + 1:
        run[1] = frame
      else:
        rows += [(self.timestamps[run[0]], "1"), (self.timestamps[run[1]] + 1, "0")]
        run = [frame, frame]
    return [f"settb=expr=1/{self.aSecond}", f"trim=end_pts={self.timestamps[frames[-1]] + 1}",
      f"select='{tableOver('pts', rows)}'", *(["reverse"] if backwards else [])]

  def stamped(self, frames, values):
    """A filter that gives frame j of a stream of the given source frames, as picked leaves them, the timestamp
    values[j]."""
    return "setpts='" + tableOver("PTS", [(self.timestamps[frame], str(value)) for frame, value in zip(frames, values)]) + "'"


def slotFilters(ticks, wanted, frameRate):
  """Filters that put source frames on the frames of a piece: wanted[k] is the source frame that frame k of the
  piece shows, and the frames go through the source one way, forwards or backwards. Each source frame is given the
  time of the frame of the piece on which it first shows, and is held from there until the next one's."""
  backwards = shotTime.direction(wanted) < 0
  frames = sorted(set(wanted))
  inOrder = frames[::-1] if backwards else frames
  firstSlot = {}
  for slot, frame in enumerate(wanted):
    firstSlot.setdefault(frame, slot)
  perSlot = ticks.aSecond / frameRate
  return [*ticks.picked(frames, backwards), ticks.stamped(frames, [rounded(firstSlot[frame] * perSlot) for frame in inOrder]),
    *heldOnFrames(frameRate)]


def heldOnFrames(frameRate):
  """Filters that hold each frame of a stream until the next one's time, on the frames of the timeline's rate, and
  the last frame for as long as the piece runs on."""
  return ["tpad=stop=-1:stop_mode=clone", f"fps={frameRate}:start_time=0"]


# The pictures ffmpeg's minterpolate generates between two frames: blend is the mix of the two by how far between
# them the time lies; motion follows what moves from one to the other (searched by hexagons, which looks at the two
# frames alone: the default search carries what it found from one pair of frames to the next, so that a picture
# would depend on where its piece starts), and repeats the nearer frame where the two differ too much to be one
# scene.
generators = {"blend": "mi_mode=blend:scd=none",
  "motion": "mi_mode=mci:mc_mode=obmc:me_mode=bilat:me=hexbs:vsbmc=0:scd=fdiff:scd_threshold=10"}
# The generator is handed this many source frames before the first and after the last it needs, and two copies of
# the last one handed to it: it puts a picture out only once it has the frame after next.
generatorMargin = 2
# The generator places a picture between two frames in 1024ths of the way.
generatorSteps = 1024


def positionsOf(times, first, speedBefore, speedAfter, frameRate, wantedTimes):
  """Where source times lie among the frames of a shot: times[j] is the source time on frame first + j of the shot,
  rising or falling all the way, and the answer for a time is the frame, with its fraction, on which a shot that
  went evenly from each frame to the next would show it. Beyond the times given the shot is taken to go on at the
  speed given for that end."""
  rising = speedBefore > 0
  ordered = times if rising else times[::-1]
  found = []
  for time in wantedTimes:
    if time == times[0]:
      found.append(Fraction(first))
    elif (time < times[0]) == rising:
      found.append(first + (time - times[0]) * frameRate / speedBefore)
    elif time == times[-1]:
      found.append(Fraction(first + len(times) - 1))
    elif (time > times[-1]) == rising:
      found.append(first + len(times) - 1 + (time - times[-1]) * frameRate / speedAfter)
    else:
      place = bisect.bisect_right(ordered, time) - 1
      place = place if rising else len(times) - 2 - place
      found.append(first + place + (time - times[place]) / (times[place + 1] - times[place]))
  return found


def clockExpression(timeline, firstFrame):
  """The drawtext text that writes a frame's number and its time as m:ss.mmm, the time worked out from the frame
  number in whole milliseconds."""
  rate = timeline.frameRate
  frame = f"(n+{firstFrame})"
  milliseconds = f"floor({frame}*{rate.denominator * 1000}/{rate.numerator})"
  return (f"f%{{eif:{frame}:d}} %{{eif:floor({milliseconds}/60000):d}}:%{{eif:mod(floor({milliseconds}/1000),60):d:2}}"
    f".%{{eif:mod({milliseconds},1000):d:3}}")


def clockText(timeline, frame):
  """What clockExpression writes on a frame."""
  milliseconds = frame * timeline.frameRate.denominator * 1000 // timeline.frameRate.numerator
  return f"f{frame} {milliseconds // 60000}:{milliseconds // 1000 % 60:02d}.{milliseconds % 1000:03d}"


def shotText(names):
  """What is burned in for the layers a frame shows, from the bottom up, each by its name (a shot's number, or
  3>4 for a transition); a dash for none."""
  return "+".join(names) or "-"


def burnedShots(size, names):
  """The shot numbers as a frame of a size carries them: all of them where they fit across it, else the lowest
  layer's whole and how many lie on it, as 22 (+3)."""
  whole = shotText(names)
  fits = burnInLeft + math.ceil(len(whole) * burnInSizes(size)[0] * burnInAdvance) + burnInBorder <= size[0]
  return whole if fits or len(names) < 2 else f"{names[0]} (+{len(names) - 1})"


def burnInFilters(tools, timeline, size, shots, firstFrame):
  """Filters that write the shot numbers large and, under them, the timeline frame and its time."""
  large, small = burnInSizes(size)
  return [burnInLine(tools, burnedShots(size, shots), burnInTop, large),
    burnInLine(tools, clockExpression(timeline, firstFrame), 2 * burnInTop + large, small)]


def burnInSizes(size):
  """(font size of the shot number, font size of the frame and time line) for a frame size."""
  return max(16, size[1] // 6), max(10, size[1] // 14)


def burnInLine(tools, text, top, fontSize):
  # Inside the quotes a colon still ends the option for ffmpeg, so each one is escaped.
  escaped = text.replace(":", chr(92) + ":")
  fontFile = tools.labelFont.replace("\\", "/").replace(":", "\\:")
  return (f"drawtext=fontfile='{fontFile}':fontcolor=white:box=1:boxcolor=black:boxborderw={burnInBorder}:"
    f"text='{escaped}':x={burnInLeft}:y={top}:fontsize={fontSize}")


def burnInExtent(size, shots, clock):
  """(width, height) of the frame's top left corner that the burn-in's two boxes reach into."""
  large, small = burnInSizes(size)
  widest = max(math.ceil(len(text) * fontSize * burnInAdvance) for text, fontSize in ((shots, large), (clock, small)))
  return (burnInLeft + widest + burnInBorder,
    2 * burnInTop + large + math.ceil(small * burnInGlyphHeight) + burnInBorder)


def requireBurnInFits(timeline, profile, pieces):
  """Stops a preview too small to carry what is burned into it: a shot number or a clock that runs out of the
  frame would be a preview nobody can give notes against."""
  layered = list(dict.fromkeys(tuple(piece.names) for piece in pieces))
  clock = clockText(timeline, pieces[-1].end - 1)
  sizeAt = lambda width: renderSize(timeline, dataclasses.replace(profile, width=width))
  longest = lambda size: max((burnedShots(size, names) for names in layered), key=len)
  fits = lambda width: all(needed <= side for needed, side in zip(
    burnInExtent(sizeAt(width), longest(sizeAt(width)), clock), sizeAt(width)))
  if fits(profile.width):
    return
  wide = [width for width in range(smallestRenderWidth, frameOf(timeline, profile.output)[0] + 1, 2) if fits(width)]
  shots = longest(renderSize(timeline, profile))
  needed = burnInExtent(renderSize(timeline, profile), shots, clock)
  raise ProjectError(f"a preview {profile.width} wide is too small for what is burned into it: the shot number "
    f"\"{shots}\" and the line \"{clock}\" reach {needed[0]} pixels across and {needed[1]} down a frame of "
    f"{' by '.join(str(side) for side in renderSize(timeline, profile))}; "
    + (f"the smallest width that carries them is {wide[0]}" if wide else
    f"no preview of this {'timeline' if profile.output is None else 'output'}, which is "
    f"{frameOf(timeline, profile.output)[0]} wide, carries them"))


def timescale(frameRate):
  return frameRate.numerator * (1 if frameRate.numerator >= 1000 else 1000)


def outputArguments(timeline, encoding, pixelFormat, frames, target):
  rate = timeline.frameRate
  return ["-map", "[v]", "-an", "-frames:v", str(frames), *encoding, "-pix_fmt", pixelFormat, "-g",
    str(max(1, round(2 * rate))), "-video_track_timescale", str(timescale(rate)), "-y", target]


def listedPiece(path, frames, frameRate):
  """The lines of a concat list for one piece: its file and its length. The length is stated because ffmpeg would
  otherwise take it from the file's header, which may hold it rounded to the millisecond, and every later frame
  would sit that much off its time. For a quote in the name the quoting is closed, the quote escaped, and the
  quoting opened again."""
  microseconds = round(frames * 1000000 / frameRate)
  return ("file '" + path.replace("\\", "/").replace("'", "'\\''") + "'\n"
    + f"duration {microseconds // 1000000}.{microseconds % 1000000:06d}\n")


def groupsOf(keys):
  """The pieces of a cut in groups, each a list of places in the cut. Where a group ends is decided by the pieces'
  own keys, not by their places, so a piece that comes, goes or changes moves the bounds of its own group and of
  no other."""
  groups = [[]]
  for place, key in enumerate(keys):
    groups[-1].append(place)
    if int(key[:8], 16) % groupEvery == 0 or len(groups[-1]) == largestGroup:
      groups.append([])
  return [group for group in groups if group]


def keyOf(described, tools):
  return hashlib.sha256(json.dumps({"compiler": compilerVersion, "ffmpeg": tools.version, **described},
    sort_keys=True).encode("ascii")).hexdigest()[:40]


def keptIn(folder):
  """{key: [path]} of the files a folder of the cache holds under names that carry their proof."""
  kept = {}
  for fileName in sorted(os.listdir(folder)):
    if found := keptFile.match(fileName):
      kept.setdefault(found.group(1), []).append(os.path.join(folder, fileName))
  return kept


def holdsItsProof(path, readWhole):
  """Whether a file of the cache has the size its name states and, read whole, the content."""
  _, size, digest = keptFile.match(os.path.basename(path)).groups()
  try:
    return os.path.getsize(path) == int(size) and (not readWhole or mediaCache.hashOf(path)[:proofDigits] == digest)
  except FileNotFoundError:
    return False


def keep(folder, key, extension, make):
  """Makes a file of the cache: make(path) writes it under a name of its own, and it then gets the name that
  carries its proof. Returns its path."""
  partial = os.path.join(folder, f"{uuid.uuid4().hex}{partialMark}{key}{extension}")
  try:
    make(partial)
    target = os.path.join(folder,
      f"{key}-{os.path.getsize(partial)}-{mediaCache.hashOf(partial)[:proofDigits]}{extension}")
    whileHeldOpen(lambda: os.replace(partial, target), target)
    return target
  finally:
    with contextlib.suppress(FileNotFoundError):
      os.remove(partial)


def kept(folder, wanted, readWhole, make):
  """({key: path} of the wanted files of a folder of the cache, the keys made now, the keys whose kept file failed
  its proof and was thrown away). make(keys) -> {key: path} makes the files the cache lacks. The files are proven
  several at a time: reading a whole cut's worth of them is what an unchanged final render mostly waits for."""
  found = keptIn(folder)
  candidates = [(key, path) for key in wanted for path in found.get(key, ())]
  with ThreadPoolExecutor(max_workers=proofsAtOnce) as pool:
    proven = list(pool.map(lambda candidate: holdsItsProof(candidate[1], readWhole), candidates))
  held, failed = {}, set()
  for (key, path), holds in zip(candidates, proven):
    if holds:
      held.setdefault(key, path)
    else:
      with contextlib.suppress(FileNotFoundError):
        os.remove(path)
      failed.add(key)
  made = make([key for key in wanted if key not in held])
  return {**held, **made}, set(made), failed - set(held)


@dataclasses.dataclass(frozen=True)
class Proof:
  """What proves the frames one showinfo filter of a graph reports: the shot they belong to, the frame times of
  the source they are of, the source frame each reported frame has to be (None for a picture generated between two
  source frames, which no checksum of a source frame proves), the cut's frame on which the piece starts, and what
  the frames are: those the shot shows frame by frame (shown), those handed to the generator of its pictures
  between frames (handed), or the pattern of the wipe the shot comes in by (pattern). For the frames picked out of
  a timeline a shot shows (nested) there are no checksums: frameTimes is None and wanted holds the timestamp each
  picked frame has to carry, which is its number among the frames composited. A stabilized shot has two: the
  clip's frames handed to the stabilizer, each proven by its checksum (steadied), and the frames picked from what
  it puts out, which are moved pictures that no checksum proves and are held to their timestamps (steady). So has a
  shot whose clip is cleaned: the frames handed over (dirty), and those picked from the cleaned ones (cleaned)."""
  entry: object
  frameTimes: object
  wanted: list
  first: int
  role: str


@dataclasses.dataclass(frozen=True, eq=False)
class Plane:
  """Levels worked out here and handed to ffmpeg as an input, 8 bits each: grey as [frame, row, column], or red,
  green and blue, with or without alpha, as [frame, row, column, 3 or 4]."""
  levels: object


class Graph:
  """The filter graph of one ffmpeg run while it is put together: its input arguments, its chains, and what proves
  the frames each of its showinfo filters reports, in the order the filters stand in the graph. An input may be a
  plane of levels worked out here, which is a file only for as long as the run takes."""

  def __init__(self):
    self.inputs, self.chains, self.proofs, self.opened, self.labels = ["-copyts"], [], [], 0, 0
    self.largestPlane = 0

  def input(self, arguments):
    """The number of a new input."""
    self.inputs += arguments
    self.opened += 1
    return self.opened - 1

  def planeInput(self, levels, frameRate):
    """The number of a new input that is frames of levels worked out here, at a frame rate: grey as [frame, row,
    column], colours as [frame, row, column, 3], or colours with alpha as [frame, row, column, 4]."""
    height, width = levels.shape[1:3]
    return self.input(["-f", "rawvideo", "-pixel_format", "gray" if levels.ndim == 3 else {3: "rgb24", 4: "rgba"}[
      levels.shape[3]], "-video_size",
      f"{width}x{height}", "-framerate", str(frameRate), "-i", Plane(numpy.ascontiguousarray(levels, dtype=numpy.uint8))])

  @contextlib.contextmanager
  def onDisk(self):
    """The graph's input arguments for a run, its planes written to files that last as long as the run."""
    with tempfile.TemporaryDirectory() as folder:
      arguments = []
      for place, argument in enumerate(self.inputs):
        if isinstance(argument, Plane):
          argument.levels.tofile(os.path.join(folder, f"{place}.gray"))
          argument = os.path.join(folder, f"{place}.gray")
        arguments.append(argument)
      yield arguments

  def label(self, stem):
    """A label no other chain of the graph has."""
    self.labels += 1
    return f"{stem}{self.labels}"

  def check(self, report):
    checkShownFrames(report, self.proofs)


@dataclasses.dataclass(frozen=True)
class Compiled:
  """A piece as ffmpeg makes it: its frame size, the graph up to the composite, which carries the label composite
  in planar R'G'B', and the filters that turn the composite into the piece's picture."""
  piece: Piece
  size: tuple
  graph: Graph
  ending: list

  @property
  def chains(self):
    return self.graph.chains

  def written(self):
    return ";\n".join([*self.chains, "[composite]" + ",".join(self.ending) + "[v]"])

  def check(self, report):
    self.graph.check(report)


def checkShownFrames(report, proofs):
  """Raises unless each frame every proven chain put out carries the checksum that the source frame which belongs
  there had when its clip was logged. The chains' showinfo filters stand in the graph in the order of the proofs. A
  picture generated between two source frames has no checksum to hold; it is only required to be there. Of the
  frames handed to a generator, those it took are proven."""
  put, stamped = {}, {}
  for number, count, timestamp, checksum in sourceProbe.shownFrames(report):
    put.setdefault(number, {})[count] = checksum
    stamped.setdefault(number, {})[count] = timestamp
  if len(put) != len(proofs):
    raise MediaError(f"ffmpeg reported the frames of {len(put)} chains where {len(proofs)} were to be shown"
      + decoderComplaints(report))
  for (number, shown), proof in zip(sorted(put.items()), proofs):
    stamps = stamped[number]
    for k, index in enumerate(proof.wanted):
      what = {"shown": f"frame {proof.first + k} of the cut (shot {proof.entry.shot}) should show",
        "handed": f"the generator of shot {proof.entry.shot}'s pictures between frames should be handed",
        "pattern": f"the wipe into shot {proof.entry.shot} should take its pattern from",
        "steadied": f"the stabilizer of shot {proof.entry.shot} should be handed",
        "steady": f"shot {proof.entry.shot} should pick from its stabilized frames",
        "dirty": f"the cleaning of shot {proof.entry.shot}'s clip should be handed",
        "cleaned": f"shot {proof.entry.shot} should pick from its cleaned frames",
        "nested": f"shot {proof.entry.shot} should pick from the timeline it shows"}[proof.role]
      if k not in shown:
        # The generator is ended once the piece's last picture is made, and may not have taken the last frames
        # that were there for it.
        if proof.role == "handed" and k > 0:
          break
        raise MediaError(f"{what} a frame, and ffmpeg put out none there" + decoderComplaints(report))
      if proof.role in ("nested", "steady", "cleaned"):
        if stamps[k] != index:
          raise MediaError(f"{what} the frame stamped {index}, and ffmpeg picked the one stamped {stamps[k]}")
      elif index is not None and proof.frameTimes is not None and shown[k] != proof.frameTimes.checksums[index]:
        raise MediaError(f"{what} source frame {index}, and ffmpeg put out another picture there"
          + decoderComplaints(report))


class CutRenderer:
  def __init__(self, context, timeline, pathsReadWhole=None):
    self.context = context
    self.timeline = timeline
    self.tools = context.tools
    self.layers = Layers(context, timeline)
    self.pathsReadWhole = set() if pathsReadWhole is None else pathsReadWhole
    self.inners = {}
    self.texts = {}
    self.cubes = {}
    self.titlesDrawn = {}
    self.measuresFailed = 0
    self.mix = cutSound.Mix(context, timeline)

  def inner(self, entry):
    """The renderer of the timeline a shot shows; what it reads whole counts for this render."""
    if entry.shot not in self.inners:
      self.inners[entry.shot] = CutRenderer(self.context, self.layers.shown(entry).inner, self.pathsReadWhole)
    return self.inners[entry.shot]

  def text(self, output):
    """The renderer of an output's titles: of the timeline of the output's frame that holds them as they are laid
    out there (cutOutputs.textTimeline)."""
    if output.name not in self.texts:
      self.texts[output.name] = CutRenderer(self.context, cutOutputs.textTimeline(self.context, self.timeline, output),
        self.pathsReadWhole)
    return self.texts[output.name]

  @contextlib.contextmanager
  def showing(self, entry):
    """Says of which shot's timeline a problem is, where the timeline a shot shows cannot be rendered."""
    try:
      yield
    except ProjectError as error:
      raise ProjectError(f"shot {entry.shot} shows the timeline {entry.activeTake.timeline}, which cannot be rendered "
        f"as it stands: {error}") from error

  def innerPieces(self, entry, first, end, scaled):
    """(the frames of the timeline a shot shows that it shows on the timeline's frames first to end - 1, the
    pieces of that timeline from the lowest of them to the highest, the size they are composited at): the
    timeline's own size, or for a picture that is needed smaller, as in a draft, the smallest render of it that is
    at least as wide."""
    inner = self.layers.shown(entry).inner
    frames = self.layers.framesShown(entry, first, end)
    width = min(inner.width, max(smallestRenderWidth, scaled[0] + scaled[0] % 2))
    size = renderSize(inner, Profile(None if width == inner.width else width, False, "final", False))
    return frames, self.inner(entry).stretchPieces(min(frames), max(frames) + 1), size

  @functools.cached_property
  def labelFontContent(self):
    return self.tools.cache.contentOf(self.tools.labelFont)[0]

  def timeKey(self, entry, first, end):
    """The source times a shot shows on the timeline's frames first to end - 1, as its key holds them: the first,
    and how far each goes on from the one before."""
    times = self.layers.times(entry, first, end)
    return {"start": formatTime(times[0]), "steps": [[formatTime(step), runEnd - runFirst] for runFirst, runEnd, step
      in runsOf([later - earlier for earlier, later in zip(times, times[1:])], 0)]}

  def layerKey(self, entry, first, end, size):
    """What decides the pixels a layer adds to the timeline's frames first to end - 1. A still has no place in its
    source to state: whichever of its frames a shot is, a still shows its one frame."""
    facts = self.layers.shown(entry)
    levels = self.layers.levels(entry, first, end)
    described = {"blend": self.layers.blend(entry), "levels": None if all(level == opaque for level in levels) else levels}
    stages = self.colourStages(entry, first, end, False)
    if stages:
      described.update(colour=[{"numbers": [[runEnd - runFirst, values] for runFirst, runEnd, values in runsOf(numbers, 0)],
        "names": colour.valueNames, "curves": None if colour.curves is None else colour.curves.model_dump(mode="json"),
        "ranges": [{name: value for name, value in own.model_dump(mode="json").items() if name != "change"} for own in colour.ranges],
        "lut": None if colour.lut is None else colour.lut.sha256} for colour, numbers, _ in stages],
        rule=[shotColour.latticeSide, shotColour.colourRule])
    if facts.isAdjustment:
      described.update(adjustment=True)
    elif facts.fill is not None:
      described.update(fill=facts.fill)
    elif facts.title is not None:
      described.update(title=self.titleKey(entry, first, end))
    elif facts.inner is not None:
      with self.showing(entry):
        _, pieces, size = self.innerPieces(entry, first, end, self.scaledTo(entry, size))
        described.update(timeline=[self.inner(entry).pictureKey(piece, size) for piece in pieces])
    else:
      described.update(source=facts.source.measured.identity.sha256, stream=facts.source.measured.video.stream)
    if not facts.isStill and not facts.isAdjustment and facts.title is None and facts.fill is None:
      described.update(time=self.timeKey(entry, first, end))
    if entry.inBetweens != "none":
      # The generator is handed the source frames by the shot's times and speeds over all it is shown on, so a
      # piece's pictures follow from more than the times of its own frames.
      reached = self.layers.span(entry)
      described.update(inBetweens=[generators[entry.inBetweens], generatorMargin, generatorSteps],
        generatedFrom={"place": first - reached[0], "times": self.timeKey(entry, reached[0], reached[1] + 1),
          "speeds": [formatTime(keyframes.valueAt(entry.speed, frame - entry.start)) for frame in (reached[0], reached[1] - 1)]})
    if entry.stabilize is not None:
      described.update(stabilize=shotStabilizing.described(entry.stabilize))
    if self.layers.isTransformed(entry):
      described.update(largestScale=formatTime(self.layers.largestScale(entry)), transform=[
        [formatTime(value) for value in values] for values in self.layers.placements(entry, first, end)])
    if entry.masks:
      described.update(masks=[self.maskKey(entry, mask, first, end, size) for mask in entry.masks])
    looks = self.lookStages(entry)
    if looks:
      # A grain is another on every frame of the timeline, so a piece with one is the piece of its own frames.
      described.update(look=[shotLooks.described(look, first - base, end - base) for look, base in looks],
        grainFrom=first if any(look.grain is not None for look, _ in looks) else None)
    return described

  def lookStages(self, entry):
    """The looks that change a shot's picture, in their order, each with the frame its keyframes count from."""
    return [(look, base) for look, base in self.layers.looks(entry) if not shotLooks.isNeutral(look)]

  def titleKey(self, entry, first, end):
    """What decides the picture of the title a shot shows on the timeline's frames first to end - 1."""
    title = self.layers.shown(entry).title
    numbers = shotTitles.numbersOver(title, first - entry.start, end - entry.start)
    return {"rule": shotTitles.drawingRule, "text": title.text, "font": self.context.titleFont(title.font)[1],
      "colours": [title.colour, title.outlineColour, title.shadowColour, title.boxColour],
      "place": [formatTime(title.x), formatTime(title.y), title.align, title.verticalAlign],
      "numbers": [[runEnd - runFirst, [formatTime(number) for number in state]] for runFirst, runEnd, state
        in runsOf(numbers, 0)]}

  def titleFace(self, entry, readWhole):
    """The font face of the title a shot shows, its file checked; read whole, by its whole content."""
    face, sha256 = self.context.titleFont(self.layers.shown(entry).title.font)
    if readWhole:
      self.requireWhole(face.path, SimpleNamespace(sha256=sha256), "a title's font",
        "set the font again (setTitle) or put the file back")
    return face

  def titleChain(self, graph, entry, first, end, scaled, readWhole, part):
    """The chain of a title's picture on the timeline's frames first to end - 1: a part (left, top, width, height)
    of the picture of the timeline's frame at a size, drawn here and handed to the graph, one picture held where
    the title's numbers stay the same."""
    title, rate = self.layers.shown(entry).title, self.timeline.frameRate
    face = self.titleFace(entry, readWhole)
    numbers = shotTitles.numbersOver(title, first - entry.start, end - entry.start)
    states = list(dict.fromkeys(numbers))
    left, top, wide, high = part
    if len(states) * wide * high * 4 > shotTitles.mostTitleBytes:
      raise ProjectError(f"shot {entry.shot}'s title changes its own numbers on {len(states)} of the frames {first} to "
        f"{end - 1} and is drawn anew for each: {len(states)} pictures of {wide} by {high}, more than the "
        f"{shotTitles.mostTitleBytes >> 20} MB a piece's title may take; keyframe the shot's scale and opacity in "
        "place of the title's size, or scale it less")
    frame = (self.timeline.width, self.timeline.height)
    for state in states:
      if (entry.shot, state, scaled) not in self.titlesDrawn:
        self.titlesDrawn[(entry.shot, state, scaled)] = shotTitles.picture(self.tools, face, title, state, frame, scaled)
    drawn = [self.titlesDrawn[(entry.shot, state, scaled)][top:top + high, left:left + wide]
      for state in (states if len(states) == 1 else numbers)]
    place = graph.planeInput(numpy.stack(drawn), rate)
    held = "tpad=stop=-1:stop_mode=clone," if len(drawn) == 1 else ""
    return f"[{place}:0]{held}fps={rate}:start_time=0,format=gbrap,setsar=1"

  def maskKey(self, entry, mask, first, end, size):
    """What decides the levels of one of a shot's masks on the timeline's frames first to end - 1."""
    described = {"shape": mask.shape, "combine": mask.combine, "inverted": mask.inverted}
    if mask.shape == "matte":
      matte = self.layers.matteOf(mask, first, end)
      shown = None if matte is None else {name: value for name, value in self.layerKey(matte, first, end, size).items()
        if name not in ("blend", "levels")}
      return {**described, "channel": mask.matteChannel, "matte": shown}
    values = [keyframes.valuesOver(mask.value(name), first - entry.start, end - entry.start) for name in mask.valueNames]
    return {**described, "space": mask.space, "curved": mask.curved, "steps": shotMasks.curveSteps,
      "values": [[runEnd - runFirst, [formatTime(level) for level in levels]] for runFirst, runEnd, levels
        in runsOf(list(zip(*values)), 0)]}

  def pieceKey(self, piece, profile):
    """The name a piece is kept under: the hash of everything that decides its pixels. It is worked out from the
    project's files alone; no media is touched."""
    size = renderSize(self.timeline, profile)
    # Every piece states the one whole colour description all of a render carries: pieces that stated another,
    # or left a part of it to their source, could not be joined into one stream.
    output = self.outputOf(profile)
    picture = self.pictureKey(piece, size) if output is None else self.framedKey(piece, output, size)
    described = {**picture, "colour": sourceColour.statedWhole(sourceColour.outputColour(*size)),
      "encoding": self.encodingOf(profile), "burnIn": {"shots": piece.names, "firstFrame": piece.first,
        "font": self.labelFontContent} if profile.burnIn else None}
    return keyOf({"piece": described}, self.tools)

  def outputOf(self, profile):
    """The output a profile renders, or None for the timeline as itself."""
    return None if profile.output is None else self.timeline.output(profile.output)

  def encodingOf(self, profile):
    """(the arguments that encode a render's picture, its pixel format): a draft's are the same for every output;
    a final render of an output is encoded as the output states."""
    output = self.outputOf(profile)
    if output is None or profile.encoding != "final":
      return encodings[profile.encoding][0], "yuv420p"
    rate = ("-crf", formatTime(output.quality)) if output.quality is not None else ("-b:v", f"{output.bitrate}k")
    return ("-c:v", "libx264", "-preset", output.preset, *rate), output.pixelFormat

  def framing(self, piece, output, size):
    """(the layout of the timeline's frame in an output's render of a size, its placement on each frame of a
    piece, the size the timeline is composited at for it): its own size, or where the output takes fewer pixels of
    it than that, the smallest render of it that is at least as wide as it lies in the output."""
    timeline = self.timeline
    layout, placements = cutOutputs.layoutOf(timeline, output, size,
      cutOutputs.framingOver(timeline, output, piece.first, piece.end))
    width = min(timeline.width, max(smallestRenderWidth, layout.picture[0] + layout.picture[0] % 2))
    return layout, placements, renderSize(timeline, Profile(None if width == timeline.width else width, False, "final", False))

  def framedKey(self, piece, output, size):
    """What decides the pixels of a piece of an output's render at a size, before it is encoded."""
    layout, placements, inner = self.framing(piece, output, size)
    picture, text = cutOutputs.parted(piece, self.text(output).timeline, output)
    return {**self.pictureKey(picture, inner), "output": {"frame": [output.width, output.height], "render": size,
      "picture": layout.picture, "scaler": output.scaler, "placements": [[runEnd - runFirst, [formatTime(value)
        for value in values[:3]]] for runFirst, runEnd, values in runsOf(placements, 0)]},
      "text": self.text(output).pictureKey(text, size)["layers"]}

  def framed(self, graph, stack, layout, placements, inner, output):
    """Adds the chains that take an output's frame out of a piece's composite, which is of the size inner:
    the composite scaled to the size it has in the output at the piece's largest zoom, and the frame cut out of
    that, on whole pixels where the framing stays over the piece and resampled where it moves; black where the
    frame reaches beyond the picture. Returns the label of the output's frame, in planar R'G'B'."""
    (width, height), picture, label = layout.size, layout.picture, graph.label("framed")
    scaled = [] if tuple(picture) == tuple(inner) else [
      f"scale={picture[0]}:{picture[1]}:flags={output.scaler}+accurate_rnd+full_chroma_int", "setsar=1"]
    if len(set(placements)) > 1:
      taken = layout.taken(placements)
      graph.chains.append(f"[{stack}]" + ",".join([*scaled, f"crop={taken[2]}:{taken[3]}:{taken[0]}:{taken[1]}",
        "format=gbrap"]) + f"[{label}picture]")
      graph.chains.append(f"{self.resampled(graph, f'{label}picture', [], layout, placements, taken)}[{label}placed]")
      return self.laidOn(graph, self.black(graph, layout.size), f"{label}placed", normal)
    sampled = layout.sampling(placements[0])
    left, top = rounded(sampled[2]), rounded(sampled[3])
    low = (max(0, left), max(0, top))
    high = (min(picture[0], left + width), min(picture[1], top + height))
    if low[0] >= high[0] or low[1] >= high[1]:
      graph.chains.append(f"[{stack}]nullsink")
      return self.black(graph, layout.size)
    cut = [] if (low, high) == ((0, 0), tuple(picture)) else [f"crop={high[0] - low[0]}:{high[1] - low[1]}:{low[0]}:{low[1]}"]
    bars = [] if (high[0] - low[0], high[1] - low[1]) == (width, height) else [
      f"pad={width}:{height}:{low[0] - left}:{low[1] - top}:color=black"]
    graph.chains.append(f"[{stack}]" + ",".join([*scaled, *cut, *bars, "format=gbrp"]) + f"[{label}]")
    return label

  def pictureKey(self, piece, size):
    """What decides the pixels of a piece's picture at a size, before it is encoded. The timeline's own frame is
    part of it: at a smaller size, what is placed, masked and blurred in the frame's pixels follows from it."""
    return {"frames": piece.frames, "rate": formatTime(self.timeline.frameRate), "size": size,
      "frame": [self.timeline.width, self.timeline.height],
      "layers": [self.changeKey(layer, piece.first, piece.end, size) if isinstance(layer, Change)
        else self.layerKey(layer, piece.first, piece.end, size) for layer in piece.layers]}

  def changeKey(self, change, first, end, size):
    """What decides the pixels a transition adds to the timeline's frames first to end - 1: its two shots there,
    and what it mixes them by on each frame."""
    transition = change.transition
    pattern = None if transition.pattern is None else self.context.source(transition.pattern).measured
    return {"transition": transition.kind, "weights": self.layers.weights(change, first, end),
      "softness": None if transition.softness is None else rounded(transition.softness * softnessSteps),
      "pattern": None if pattern is None else [pattern.identity.sha256, pattern.video.stream],
      "outgoing": self.layerKey(change.outgoing, first, end, size),
      "incoming": self.layerKey(change.incoming, first, end, size)}

  def requireWhole(self, path, identity, what, remedy):
    """Reads a file whole, once per render, and stops unless it holds the content that was logged, whatever this
    machine remembers of the file."""
    if path in self.pathsReadWhole:
      return
    stamp = mediaCache.stampOf(path)
    sha256 = mediaCache.hashOf(path)
    if sha256 != identity.sha256:
      raise ProjectError(f"{path} does not hold what was logged as {what}: that had the SHA-256 {identity.sha256}, and "
        f"the file read whole for this render has {sha256}; {remedy}")
    if mediaCache.stampOf(path) != stamp:
      raise MediaError(f"{path} changed while it was being read")
    self.pathsReadWhole.add(path)

  def checkedSource(self, entry, readWhole):
    """(library entry, path, frame times) of the clip a layer shows, checked against its log entry once per
    render; read whole, by its whole content."""
    self.layers.shown(entry)
    return self.checkedNamed(entry.activeTake.source, readWhole)

  def checkedNamed(self, name, readWhole):
    source = self.context.source(name)
    path, frameTimes = self.context.verifiedSource(name)
    if readWhole:
      self.requireWhole(path, source.measured.identity, name, logAgain)
    return source, path, frameTimes

  def checkedPiece(self, piece, readWhole):
    """Checks every source a piece shows, those of the timelines its shots show among them, and the pattern of
    every wipe in it."""
    for entry in self.layers.drawnWith(piece.entries, piece.first, piece.end):
      self.colourStages(entry, piece.first, piece.end, readWhole)
      if self.layers.shown(entry).isAdjustment or self.layers.shown(entry).fill is not None:
        continue
      if self.layers.shown(entry).title is not None:
        self.titleFace(entry, readWhole)
        continue
      if self.layers.shown(entry).inner is not None:
        with self.showing(entry):
          for shown in self.innerPieces(entry, piece.first, piece.end, (self.timeline.width, self.timeline.height))[1]:
            self.inner(entry).checkedPiece(shown, readWhole)
      else:
        self.checkedSource(entry, readWhole)
    for layer in piece.layers:
      if isinstance(layer, Change) and layer.transition.pattern is not None:
        self.checkedNamed(layer.transition.pattern, readWhole)

  def generatedFilters(self, entry, frameTimes, first, end):
    """(the filters that turn a shot's source into the pictures it shows on the timeline's frames first to end - 1
    where pictures between source frames are generated, the source frames handed to the generator in the order
    they are handed, the source frame each frame of the piece has to be, None for a generated one). The source
    frames are given the place among the piece's frames at which the shot's time reaches them, a frame of the piece
    counting as one second, and the generator puts a picture out for every whole second: a copy of a source frame
    where one lies there, to the tick, and a picture made from the frames either side anywhere else."""
    rate, frames = self.timeline.frameRate, end - first
    reached = self.layers.span(entry)
    times = self.layers.times(entry, reached[0], reached[1] + 1)
    speeds = [keyframes.valueAt(entry.speed, frame - entry.start) for frame in (reached[0], reached[1] - 1)]
    own = times[first - reached[0]:end - reached[0]]
    low, high = frameTimes.indexAt(min(own)), frameTimes.indexAt(max(own))
    if frameTimes.timeOf(high) < max(own):
      high += 1
    handed = list(range(max(0, low - generatorMargin), min(frameTimes.count - 1, high + generatorMargin) + 1))
    inOrder = handed[::-1] if speeds[0] < 0 else handed
    ticks = Ticks.of(frameTimes, max(rate, generatorSteps))
    stamps = [rounded((position - first) * ticks.aSecond) for position in positionsOf(times, reached[0], *speeds, rate,
      [frameTimes.timeOf(frame) for frame in inOrder])]
    if any(later <= earlier for earlier, later in zip(stamps, stamps[1:])):
      raise ProjectError(f"shot {entry.shot} goes through more than {ticks.aSecond} source frames a frame, which is "
        "too fast to generate pictures between them")
    # The generator makes a picture for every whole second from its first frame on. The frames handed to it before
    # the one the piece's first picture is made from are there to be looked at, not to be gone through: they are
    # put a tick apart just before that one, so that no picture is made on the way to it.
    reached = max((place for place, stamp in enumerate(stamps) if stamp <= 0), default=0)
    stamps = [stamps[reached] - (reached - place) if place < reached else stamp for place, stamp in enumerate(stamps)]
    # The two copies of the last frame handed over lie after every frame of the piece; they are told from the
    # frames by their count, having no timestamps of their own that could be known here.
    after = max(frames, math.ceil(Fraction(stamps[-1], ticks.aSecond)) + 1) * ticks.aSecond
    stamped = ticks.stamped(handed, stamps)[len("setpts='"):-1]
    filters = [*ticks.picked(handed, speeds[0] < 0), "showinfo", "tpad=stop=2:stop_mode=clone",
      f"setpts='if(lt(N,{len(handed)}),{stamped},{after}+(N-{len(handed)})*{ticks.aSecond})'",
      f"minterpolate=fps=1:{generators[entry.inBetweens]}", f"trim=end_pts={frames}", "select='gte(pts,0)'",
      f"settb=expr=1/{ticks.aSecond}", f"setpts='round(PTS*{rate.denominator}/{rate.numerator})'", *heldOnFrames(rate)]
    asLogged = lambda time: frameTimes.indexAt(time) if frameTimes.timeOf(frameTimes.indexAt(time)) == time else None
    return filters, inOrder, [asLogged(time) for time in own]

  def scaledTo(self, entry, size):
    """The size a shot's source is scaled to for a render of a size: its fitted picture, or for a resampled shot
    that picture at the shot's largest scale."""
    layout = self.layers.layout(entry, size)
    return layout.picture if self.layers.isTransformed(entry) else layout.placed[:2]

  def nestedChain(self, graph, entry, first, end, scaled, readWhole):
    """The chain of a shot that shows another timeline, as sourceChain gives it for a clip: that timeline's pieces
    for the frames the shot shows are added to the graph, each ended after its frames, put end to end, and stamped
    with their number among the frames composited; the frames the shot shows are picked from that by their stamps
    and put on the piece's frames."""
    rate, inner = self.timeline.frameRate, self.layers.shown(entry).inner
    ended = []
    with self.showing(entry):
      frames, pieces, size = self.innerPieces(entry, first, end, scaled)
      for piece in pieces:
        ended.append(graph.label("shown"))
        graph.chains.append(f"[{self.inner(entry).stacked(graph, piece, size, readWhole)}]trim=end_frame={piece.frames}"
          f"[{ended[-1]}]")
    low, count = min(frames), max(frames) - min(frames) + 1
    ticks = Ticks.of(SimpleNamespace(timeBase=1 / inner.frameRate, timestamps=range(count)), rate)
    wanted = [frame - low for frame in frames]
    picked, placing = ticks.picked(sorted(set(wanted)), shotTime.direction(wanted) < 0), slotFilters(ticks, wanted, rate)
    graph.proofs.append(Proof(entry, None, [ticks.timestamps[frame] for frame in sorted(set(wanted))], first, "nested"))
    joined = "".join(f"[{label}]" for label in ended) + (f"concat=n={len(ended)}:v=1:a=0," if len(ended) > 1 else "")
    return joined + ",".join([f"settb=expr={inner.frameRate.denominator}/{inner.frameRate.numerator}", "setpts=N",
      *picked[:3], "showinfo", *placing[3:], sourceColour.stated(composited),
      f"scale={scaled[0]}:{scaled[1]}:out_range=pc:{conversion}", "format=gbrap", "setsar=1"])

  def sourceChain(self, graph, entry, first, end, scaled, readWhole):
    """The chain that turns a shot's source into the pictures it shows on the timeline's frames first to end - 1,
    scaled to a size in planar R'G'B' with alpha. Its input and what proves its frames are added to the graph, and
    the chain is to be added to it next."""
    chain, held = self.sourceParts(graph, entry, first, end, scaled, readWhole, (0, 0, *scaled))
    return ",".join([chain, *held])

  def scaling(self, video, scaled, part, held=None):
    """The filters that turn a stream's frames into a part (left, top, width, height) of its upright picture
    scaled to a size, in planar R'G'B' with alpha. Where scaling a part of the stored picture gives the same
    pixels, that part alone is scaled; the picture is turned as its source was logged once it is scaled. held is the
    colour the frames are in where a cleaning has made it another than the stream's."""
    stored, turn = sourceProbe.upright(video, scaled)
    colour = sourceColour.stated(sourceColour.colourOf(self.tools, video) if held is None else held)
    whole = [colour, f"scale={stored[0]}:{stored[1]}:out_range=pc:{conversion}", "format=gbrap", *turn]
    cut = f"crop={part[2]}:{part[3]}:{part[0]}:{part[1]}"
    if part == (0, 0, *scaled):
      return [*whole, "setsar=1"]
    lesser = None if turn else sourcePart((video.width, video.height), scaled, part)
    if lesser is None:
      return [*whole, cut, "setsar=1"]
    (left, top, width, height), size, (partLeft, partTop) = lesser
    return [f"crop={width}:{height}:{left}:{top}", colour, f"scale={size[0]}:{size[1]}:out_range=pc:{conversion}",
      "format=gbrap", f"crop={part[2]}:{part[3]}:{partLeft}:{partTop}", "setsar=1"]

  def sourceParts(self, graph, entry, first, end, scaled, readWhole, part):
    """sourceChain in two parts, for a part (left, top, width, height) of the scaled picture: (the chain up to
    that part, the filters that then put it on the piece's frames). A clip's pictures are on the piece's frames
    before they are scaled, so nothing is left to do; a still's one picture is scaled once and then held, and
    what is done to it in between is done once."""
    rate, facts = self.timeline.frameRate, self.layers.shown(entry)
    if facts.fill is not None:
      # The colour's own levels, handed over as they are: no filter's idea of a colour's name comes between.
      levels = numpy.full((1, part[3], part[2], 3), shotTitles.levelsOf(facts.fill), dtype=numpy.uint8)
      return (f"[{graph.planeInput(levels, rate)}:0]tpad=stop=-1:stop_mode=clone,fps={rate}:start_time=0,format=gbrap,"
        "setsar=1"), []
    if facts.title is not None:
      return self.titleChain(graph, entry, first, end, tuple(scaled), readWhole, part), []
    if facts.inner is not None:
      cut = [] if part == (0, 0, *scaled) else [f"crop={part[2]}:{part[3]}:{part[0]}:{part[1]}"]
      return ",".join([self.nestedChain(graph, entry, first, end, scaled, readWhole), *cut]), []
    source, path, frameTimes = self.checkedSource(entry, readWhole)
    video = source.measured.video
    cleans = shotCleaning.cleansOf(self.layers.looks(entry))
    cleaned = shotCleaning.changesFrames(cleans)
    cleaning, held = shotCleaning.cleaning(self.tools, video, cleans, graph.label("clean")) if cleaned else ([], None)
    reach, scaling = shotCleaning.reachOf(cleans), self.scaling(video, scaled, part, held)
    # The clip's frames as the clip has them, from as many before a run as the cleaning looks back to as many after.
    around = lambda low, high: list(range(max(0, low - reach), min(frameTimes.count - 1, high + reach) + 1))
    if facts.isStill:
      # A still's one frame is proven and scaled once and then held; a clip's frames are each proven where they show.
      decoded, proofs, held = [0], [Proof(entry, frameTimes, [0], first, "shown")], slotFilters(Ticks.of(frameTimes, rate),
        [0], rate)
      filters = ["showinfo", *cleaning, *scaling]
    elif entry.stabilize is not None:
      # The clip's frames from the run's first on are handed to the stabilizer in the clip's order, each proven
      # before it is moved; the frames the piece shows are picked from what comes out, by their timestamps.
      decoded = [frameTimes.indexAt(time) for time in self.layers.times(entry, first, end)]
      handed, shown, ticks = list(range(entry.stabilize.firstFrame, max(decoded) + 1)), sorted(set(decoded)), Ticks.of(frameTimes, rate)
      placing, picked = slotFilters(ticks, decoded, rate), ticks.picked(handed, False)
      proofs, held = [Proof(entry, frameTimes, handed, first, "steadied"),
        Proof(entry, None, [ticks.timestamps[frame] for frame in shown], first, "steady")], []
      steadying = shotStabilizing.steadying(self.context, source, path, frameTimes, entry.stabilize)
      placed = [*placing[:len(picked)], "showinfo", *placing[len(picked):], *scaling]
      if cleaned:
        dirty = around(handed[0], handed[-1])
        filters = [*ticks.picked(dirty, False), "showinfo", *cleaning, *picked, *steadying, *placed]
        proofs[0], decoded = Proof(entry, frameTimes, dirty, first, "dirty"), dirty
      else:
        filters, decoded = [*picked, "showinfo", *steadying, *placed], handed
    elif entry.inBetweens == "none":
      decoded = [frameTimes.indexAt(time) for time in self.layers.times(entry, first, end)]
      ticks, held = Ticks.of(frameTimes, rate), []
      placing = slotFilters(ticks, decoded, rate)
      if cleaned:
        dirty, shown = around(min(decoded), max(decoded)), sorted(set(decoded))
        picked = ticks.picked(dirty, False)
        proofs = [Proof(entry, frameTimes, dirty, first, "dirty"),
          Proof(entry, None, [ticks.timestamps[frame] for frame in shown], first, "cleaned")]
        filters, decoded = [*picked, "showinfo", *cleaning, *placing[:len(picked)], "showinfo", *placing[len(picked):],
          *scaling], dirty
      else:
        proofs, filters = [Proof(entry, frameTimes, decoded, first, "shown")], [*placing, "showinfo", *scaling]
    else:
      held = []
      generating, decoded, wanted = self.generatedFilters(entry, frameTimes, first, end)
      proofs = [Proof(entry, frameTimes, decoded, first, "handed"), Proof(entry, frameTimes, wanted, first, "shown")]
      filters = [*generating, "showinfo", *scaling]
      if cleaned:
        # The generator then works on cleaned frames, which no checksum proves: they are proven before the cleaning.
        dirty = around(min(decoded), max(decoded))
        filters = [*Ticks.of(frameTimes, max(rate, generatorSteps)).picked(dirty, False), "showinfo", *cleaning, *filters]
        proofs = [Proof(entry, frameTimes, dirty, first, "dirty"), *(dataclasses.replace(proof, frameTimes=None)
          for proof in proofs)]
        decoded = dirty
    if min(decoded) < 0 or max(decoded) >= frameTimes.count:
      raise ProjectError(f"shot {entry.shot} would show frames {min(decoded)} to {max(decoded)} of its clip on frames "
        f"{first} to {end - 1} of the cut, and the clip has frames 0 to {frameTimes.count - 1}")
    seek = frameTimes.seekPoint(min(decoded))
    place = graph.input(pictureInput(path, seek))
    graph.proofs += proofs
    return f"[{place}:{video.stream}]" + ",".join(filters), held

  def layer(self, graph, entry, first, end, size, readWhole):
    """Adds the chains of a layer as it lies in the frame on each of the timeline's frames first to end - 1, with
    its own alpha times its opacity, and returns the label they end in."""
    return self.finished(graph, self.placed(graph, entry, first, end, size, readWhole), entry, first, end, size, readWhole)

  def finished(self, graph, label, entry, first, end, size, readWhole):
    """Adds the chains that give a layer's placed picture its key, its colour settings, its looks, its masks and
    its opacity; returns the label of the layer as it is laid on."""
    label = self.keyed(graph, label, entry, first, end, size)
    label = self.coloured(graph, label, entry, first, end, readWhole)
    label = self.looked(graph, label, entry, first, end, size)
    if entry.masks:
      label = self.fadedBy(graph, label, self.maskPlane(graph, entry, first, end, size, readWhole))
    levels = self.layers.levels(entry, first, end)
    return self.levelled(graph, label, levels, size) if any(level != opaque for level in levels) else label

  def keyPlane(self, graph, label, key, start, stop, size):
    """Adds the chain that turns a layer's picture into the grey plane its key leaves of it on the frames start to
    stop - 1 that the key's keyframes count (shotLooks.py states the rule); returns the plane's label. On the
    pixels of the frame's edge ffmpeg's chromakey gives levels that follow from no neighbours the frame has
    (measured on ffmpeg 9.1), so the picture is given a border of its own edge pixels first, and the rule's
    "beyond the edge the edge pixel goes on" holds."""
    rate, plane = self.timeline.frameRate, graph.label("key")
    brightness, blue, red = shotLooks.keyColour(key.colour)
    numbers = {name: shotLooks.over(key, name, start, stop) for name in ("tolerance", "softness")}
    seen = [sourceColour.stated(composited), f"scale={sourceColour.converting(('bt709', 'pc'))}:{conversion}",
      "format=yuva444p"]
    if key.kind == "chroma":
      seen += [f"pad={size[0] + 2}:{size[1] + 2}:1:1", "fillborders=left=1:right=1:top=1:bottom=1:mode=smear",
        *perFrame(f"chromakey@{plane}", {"similarity": numbers["tolerance"], "blend": numbers["softness"]}, rate,
          (f"color=0x{brightness:02X}{blue:02X}{red:02X}", "yuv=1")), f"crop={size[0]}:{size[1]}:1:1"]
    else:
      seen += perFrame(f"lumakey@{plane}", numbers, rate, (f"threshold={literal(brightness / 255)}",))
    graph.chains.append(f"[{label}]{','.join(seen)},alphaextract,setsar=1[{plane}]")
    return plane

  def keyed(self, graph, label, entry, first, end, size):
    """Adds the chains that take away of a layer's placed picture what its shot's key and its track's key take
    away, on the timeline's frames first to end - 1, and take the key's colour out of what stays; returns the
    label of the layer so keyed, or the label given for a layer without a key."""
    if not self.layers.isKeyed(entry):
      return label
    rate = self.timeline.frameRate
    for look, base in self.layers.looks(entry):
      key = look.key
      if key is None:
        continue
      name = graph.label("keyed")
      graph.chains.append(f"[{label}]split[{name}colour][{name}seen]")
      plane = self.keyPlane(graph, f"{name}seen", key, first - base, end - base, size)
      colour, despill = f"{name}colour", shotLooks.over(key, "despill", first - base, end - base)
      if any(despill):
        channel = shotLooks.spilling(key.colour)
        other = "blue" if channel == "green" else "green"
        taken = perFrame(f"despill@{name}", {channel: [-level for level in despill]}, rate,
          (f"type={channel}", "mix=0.5", "expand=0", "red=0", f"{other}=0", "brightness=0", "alpha=0"))
        graph.chains.append(f"[{colour}]format=rgba,{','.join(taken)},format=gbrap[{name}clean]")
        colour = f"{name}clean"
      label = self.fadedBy(graph, colour, plane)
    return label

  def fillsFrame(self, entry):
    """Whether a layer's picture, as its looks are handed it, is opaque on every pixel of the frame: an
    adjustment's always is."""
    facts = self.layers.shown(entry)
    return facts.isAdjustment or (not facts.hasAlpha and not self.layers.isTransformed(entry)
      and not self.layers.isKeyed(entry) and facts.box == (self.timeline.width, self.timeline.height, 0, 0))

  def blended(self, graph, label, plane, mode):
    """Adds the chains that blend a grey plane into each colour channel of a layer by one of ffmpeg's blend modes,
    the layer's alpha staying; returns the label of the result."""
    result = graph.label("looked")
    graph.chains += [f"[{plane}]format=gbrap[{result}plane]",
      f"[{label}][{result}plane]blend=c0_mode={mode}:c1_mode={mode}:c2_mode={mode}:c3_mode=normal[{result}]"]
    return result

  def looked(self, graph, label, entry, first, end, size):
    """Adds the chains that put a layer's picture through its looks on the timeline's frames first to end - 1, its
    shot's and then its track's (shotLooks.py states what each does); returns the label of the result, or the
    label given where no look changes the picture."""
    rate, across = self.timeline.frameRate, size[0] / self.timeline.width
    colours = lambda mode: f"c0_mode={mode}:c1_mode={mode}:c2_mode={mode}:c3_mode=normal"
    for look, base in self.lookStages(entry):
      over = lambda part, name: shotLooks.over(part, name, first - base, end - base)
      blur = [level * across for level in over(look, "blur")]
      if any(blur):
        name = graph.label("blurred")
        blurring = perFrame(f"gblur@{name}", {"sigma": blur, "sigmaV": blur}, rate, (f"steps={shotLooks.blurSteps}",))
        if not self.fillsFrame(entry):
          blurring = ["premultiply=inplace=1", *blurring, "unpremultiply=inplace=1"]
        graph.chains.append(f"[{label}]{','.join(blurring)}[{name}]")
        label = name
      sharpen = over(look, "sharpen")
      if any(sharpen):
        name = graph.label("sharpened")
        more = [f"128.5+{literal(amount)}*(val-128)" for amount in sharpen]
        sigma = literal(float(shotLooks.sharpenRadius * self.timeline.height) * across)
        graph.chains += [f"[{label}]split=3[{name}whole][{name}soft][{name}kept]",
          f"[{name}soft]gblur=sigma={sigma}:steps={shotLooks.blurSteps}:planes=7[{name}blurred]",
          f"[{name}whole][{name}blurred]blend={colours('grainextract')},"
          + ",".join(perFrame(f"lutrgb@{name}", {"r": more, "g": more, "b": more}, rate)) + f"[{name}detail]",
          f"[{name}kept][{name}detail]blend={colours('grainmerge')}[{name}]"]
        label = name
      if look.glow is not None and any(over(look.glow, "strength")):
        name = graph.label("glow")
        bright = [f"0.5+{literal(strength / (1 - threshold))}*(val-{literal(255 * threshold)})"
          for strength, threshold in zip(over(look.glow, "strength"), over(look.glow, "threshold"))]
        sigma = [level * across for level in over(look.glow, "radius")]
        spread = [*perFrame(f"lutrgb@{name}", {"r": bright, "g": bright, "b": bright}, rate),
          *perFrame(f"gblur@{name}", {"sigma": sigma, "sigmaV": sigma}, rate, (f"steps={shotLooks.blurSteps}", "planes=7"))]
        graph.chains += [f"[{label}]split[{name}under][{name}bright]", f"[{name}bright]{','.join(spread)}[{name}spread]",
          f"[{name}under][{name}spread]blend={colours(blendModes[look.glow.blend][0])}[{name}]"]
        label = name
      if look.vignette is not None and any(over(look.vignette, "amount")):
        states = list(zip(*(over(look.vignette, name) for name in ("amount", "radius", "softness"))))
        made = {state: shotLooks.vignettePlane(*state, size) for state in dict.fromkeys(states)}
        planes = numpy.stack([made[state] for state in (states[:1] if len(made) == 1 else states)])
        label = self.blended(graph, label, self.handedPlane(graph, planes), "multiply")
      if look.grain is not None and any(over(look.grain, "amount")):
        planes = shotLooks.grainPlanes(look.grain, over(look.grain, "amount"), range(first, end), size,
          (self.timeline.width, self.timeline.height))
        label = self.blended(graph, label, self.handedPlane(graph, planes), "grainmerge")
    return label

  def cubeOf(self, table, readWhole):
    """The table of a colour's .cube file, the file checked to hold what it held when it was set."""
    if table.sha256 not in self.cubes:
      self.cubes[table.sha256] = shotColour.checkedCube(self.tools, self.context.roots, self.context.folder, table)
    path, cube = self.cubes[table.sha256]
    if readWhole:
      self.requireWhole(path, table, "a colour table", "set the file again (setColour with lut) or put the file back")
    return cube

  def colourStages(self, entry, first, end, readWhole, colours=None):
    """The colour settings that change a shot's picture on the timeline's frames first to end - 1, in the order
    they apply: each (the settings, their numbers on every frame, the table of their .cube file or None).
    The shot's own and then its track's, each after its grade, unless others are given, each with the frame its keyframes count from."""
    return [(colour, [shotColour.numbersOn(colour, frame - base) for frame in range(first, end)],
      None if colour.lut is None else self.cubeOf(colour.lut, readWhole))
      for colour, base in (self.layers.colours(entry) if colours is None else colours) if not shotColour.isNeutral(colour)]

  def coloured(self, graph, label, entry, first, end, readWhole, colours=None):
    """Adds the chains that put a layer's picture through its colour settings on the timeline's frames first to
    end - 1: one Hald table for the settings worked out through one another, a table a frame where their numbers
    change, taken tetrahedrally. Returns the label of the picture so coloured, or the label given where nothing
    changes it."""
    # haldclut takes a planar picture's channels in another order than a packed one's (measured on ffmpeg 9.1:
    # red comes out as green was), so the picture goes through it packed.
    stages = self.colourStages(entry, first, end, readWhole, colours)
    if not stages:
      return label
    frames = [tuple(numbers[frame] for _, numbers, _ in stages) for frame in range(end - first)]
    made = {values: shotColour.haldOf([(colour, own, cube) for (colour, _, cube), own in zip(stages, values)])
      for values in dict.fromkeys(frames)}
    tables = numpy.stack([made[values] for values in (frames[:1] if len(made) == 1 else frames)])
    rate, result = self.timeline.frameRate, graph.label("coloured")
    place = graph.planeInput(tables, rate)
    held = "tpad=stop=-1:stop_mode=clone," if len(tables) == 1 else ""
    graph.chains += [f"[{place}:0]{held}fps={rate}:start_time=0,setsar=1[{result}table]",
      f"[{label}]format=rgba[{result}packed]",
      f"[{result}packed][{result}table]haldclut=interp=tetrahedral,format=gbrap[{result}]"]
    return result

  def adjusted(self, graph, stack, entry, first, end, size, readWhole):
    """Adds the chains of an adjustment on the timeline's frames first to end - 1: the stack below it, put through
    its colour settings, is laid back on that stack by its masks, its opacity and its blend mode. Returns the
    label of the result."""
    under, own = graph.label("under"), graph.label("adjusted")
    graph.chains += [f"[{stack}]split[{under}][{own}whole]", f"[{own}whole]format=gbrap[{own}]"]
    return self.laidOn(graph, under, self.finished(graph, own, entry, first, end, size, readWhole), self.layers.blend(entry))

  def handedPlane(self, graph, levels):
    """Adds the chain of a grey plane worked out here, [frame, row, column], on the frames of a piece: a frame of
    it for each, or its one frame held. Returns its label."""
    rate, label = self.timeline.frameRate, graph.label("plane")
    place = graph.planeInput(levels, rate)
    held = "tpad=stop=-1:stop_mode=clone," if len(levels) == 1 else ""
    graph.chains.append(f"[{place}:0]{held}fps={rate}:start_time=0,format=gray,setsar=1[{label}]")
    return label

  def mattePlane(self, graph, mask, first, end, size, readWhole):
    """Adds the chains of a matte's grey plane on the timeline's frames first to end - 1: the alpha of the shot it
    names as that shot's transform places it in the frame, or its brightness times that alpha; black where the
    shot does not lie. Returns its label."""
    matte, label = self.layers.matteOf(mask, first, end), graph.label("matte")
    if matte is None:
      graph.chains.append(f"color=c=black:s={size[0]}x{size[1]}:r={self.timeline.frameRate},format=gray[{label}]")
      return label
    placed = self.placed(graph, matte, first, end, size, readWhole)
    if mask.matteChannel == "alpha":
      graph.chains.append(f"[{placed}]alphaextract[{label}]")
      return label
    graph.chains += [f"[{placed}]split[{label}colour][{label}own]", f"[{label}own]alphaextract[{label}alpha]",
      f"[{label}colour]format=gbrp,geq=r='floor((54*r(X,Y)+183*g(X,Y)+19*b(X,Y)+128)/256)':g='0':b='0',"
      f"extractplanes=r[{label}bright]", f"[{label}bright][{label}alpha]blend=all_mode=multiply[{label}]"]
    return label

  def maskPlane(self, graph, entry, first, end, size, readWhole):
    """Adds the chains of the grey plane that a shot's masks leave of its picture on the timeline's frames first to
    end - 1, combined in their order, and returns its label. Drawn shapes are worked out here; with a matte among
    them, each mask is a plane of its own and ffmpeg combines them, max as lighten and min as darken."""
    drawn = lambda mask: self.layers.maskDrawn(entry, mask, first, end, size)[0]
    if not entry.matteShots:
      left = None
      for mask in entry.masks:
        left = shotMasks.combined(left, mask, drawn(mask))
      return self.handedPlane(graph, left)
    left = None
    for mask in entry.masks:
      if mask.shape == "matte":
        own = self.mattePlane(graph, mask, first, end, size, readWhole)
        if mask.inverted != (mask.combine == "subtract"):
          graph.chains.append(f"[{own}]negate[{own}less]")
          own = f"{own}less"
      else:
        own = self.handedPlane(graph, shotMasks.combined(None, mask, drawn(mask)))
      if left is not None:
        graph.chains.append(f"[{left}][{own}]blend=all_mode={'lighten' if mask.combine == 'add' else 'darken'}"
          f"[{own}left]")
        own = f"{own}left"
      left = own
    return left

  def fadedBy(self, graph, label, plane):
    """Adds the chains that multiply a layer's alpha by a grey plane, a 255th of the product rounded down. Returns
    the label of the layer so faded."""
    faded = graph.label("faded")
    graph.chains += [f"[{label}]split[{faded}colour][{faded}own]", f"[{faded}own]alphaextract[{faded}alpha]",
      f"[{faded}alpha][{plane}]blend=all_mode=multiply[{faded}level]", f"[{faded}colour][{faded}level]alphamerge[{faded}]"]
    return faded

  def placed(self, graph, entry, first, end, size, readWhole):
    """Adds the chains of a shot's picture as its transform places it in the frame on each of the timeline's frames
    first to end - 1, its clip cleaned (shotCleaning.py), with its own alpha and before its opacity, and returns its
    label."""
    label = self.placedPicture(graph, entry, first, end, size, readWhole)
    if self.layers.shown(entry).source is None or self.layers.shown(entry).isStill:
      return label
    gains = shotCleaning.gains(self.context, entry.activeTake.source, self.layers.framesShown(entry, first, end),
      shotCleaning.cleansOf(self.layers.looks(entry)))
    if gains is None:
      return label
    name, levels = graph.label("steadyLight"), [f"0.5+val*{literal(gain)}" for gain in gains]
    graph.chains.append(f"[{label}]" + ",".join(perFrame(f"lutrgb@{name}", {"r": levels, "g": levels, "b": levels},
      self.timeline.frameRate)) + f"[{name}]")
    return name

  def placedPicture(self, graph, entry, first, end, size, readWhole):
    """Adds the chain of a shot's picture as its transform places it in the frame."""
    if self.layers.shown(entry).isAdjustment:
      raise ProjectError(f"shot {entry.shot} is an adjustment, which has no picture of its own to place")
    layout, label = self.layers.layout(entry, size), graph.label("layer")
    if not self.layers.isTransformed(entry):
      width, height, left, top = layout.placed
      chain = self.sourceChain(graph, entry, first, end, (width, height), readWhole)
      graph.chains.append(f"{chain},pad={size[0]}:{size[1]}:{left}:{top}:color=black@0[{label}]")
      return label
    placements = self.layers.placements(entry, first, end)
    taken = layout.taken(placements)
    chain, held = self.sourceParts(graph, entry, first, end, layout.picture, readWhole, taken)
    graph.chains.append(f"{chain}[{label}picture]")
    resampled = self.resampled(graph, f"{label}picture", held, layout, placements, taken)
    graph.chains.append(f"{resampled}[{label}]")
    return label

  def cropMask(self, graph, size, kept, across):
    """Adds the chain of a grey plane of a size, that of the part of a shot's scaled picture a piece takes pixels
    from, that holds, on each frame, how much of each pixel crop leaves, across or down: 255 for a pixel whose
    centre lies inside what crop leaves, falling to 0 over one pixel beyond it, rounded. kept is (first, last) of
    what crop leaves on each frame, in pixels of that part. Returns its label."""
    (width, height), rate, label = size, self.timeline.frameRate, graph.label("crop")
    along, plane = ("X", f"{width}x2") if across else ("Y", f"2x{height}")
    numbers = ";".join(f"st({place + 1},{onTime([frame[place] for frame in kept], rate)})" for place in (0, 1))
    graph.chains.append(f"color=c=black:s={plane}:r={rate},format=gray,geq=lum='ifnot(eq(ld(0),T+1),{numbers};st(0,T+1));"
      f"floor(255*clip({along}-ld(1)+1,0,1)*clip(ld(2)-{along}+1,0,1)+0.5)',scale={width}:{height}:flags=neighbor[{label}]")
    return label

  def resampled(self, graph, picture, held, layout, placements, taken):
    """Adds the chains that turn a part of a shot's scaled picture into the frame as its transform places it on
    each frame of a piece, and returns the last of them, to be given its label. taken is that part (left, top,
    width, height), which holds every pixel the piece's frames take; held are the filters that put a still's one
    picture on the piece's frames. The part is set into a plane at least as large as the frame, with a border
    around it where the frame may take from beyond the picture: the border's alpha is 0 and its colour the
    picture's edge going on, so that the mean of four pixels across the edge lets the alpha fall to 0 over one
    pixel and keeps the colour. (Where the part ends inside the picture, no frame takes from its border.) What
    crop takes off is taken off the picture's alpha, frame by frame. perspective then resamples the plane by the
    frame's map, and the frame is cut out of what it puts out."""
    (width, height), (partLeft, partTop, wide, high) = layout.size, taken
    sampled = [layout.sampling(values) for values in placements]
    holding = "".join(f"{step}," for step in held)
    graph.largestPlane = max(graph.largestPlane, (wide + 2) * (high + 2))
    if all(coversFrame(layout, values) for values in placements):
      plane = (max(wide, width), max(height, high))
      padded = "" if plane == (wide, high) else f"pad={plane[0]}:{plane[1]}:0:0:color=black@0,"
      corners = cornerOptions(layout, placements, plane, (-partLeft, -partTop))
      return f"[{picture}]{holding}{padded}perspective={corners},crop={width}:{height}:0:0"
    plane = (max(wide + 2, width), max(high + 2, height))
    left, top = (plane[0] - wide) // 2, (plane[1] - high) // 2
    around = f"pad={plane[0]}:{plane[1]}:{left}:{top}"
    cropped = any(any(values[6:]) for values in placements)
    # A still's border is made once, before the still is held on the piece's frames; what crop takes off changes
    # from frame to frame, and so does a clip.
    graph.chains.append(f"[{picture}]{holding if cropped else ''}split[{picture}colour][{picture}own]")
    alpha = f"[{picture}own]alphaextract"
    if cropped:
      masks = [self.cropMask(graph, (wide, high), [tuple(bound - offset for bound in frame[4 + 2 * place:6 + 2 * place])
        for frame in sampled], place == 0) for place, offset in enumerate((partLeft, partTop))]
      graph.chains += [f"{alpha}[{picture}whole]", f"[{picture}whole][{masks[0]}]blend=all_mode=multiply[{picture}part]"]
      alpha = f"[{picture}part][{masks[1]}]blend=all_mode=multiply"
    graph.chains += [f"{alpha},{around}:color=black[{picture}around]",
      f"[{picture}colour]{around}:color=black@0,fillborders=left={left}:right={plane[0] - wide - left}:top={top}:"
      f"bottom={plane[1] - high - top}:mode=smear[{picture}smeared]"]
    corners = cornerOptions(layout, placements, plane, (left - partLeft, top - partTop))
    return (f"[{picture}smeared][{picture}around]alphamerge,{'' if cropped else holding}perspective={corners},"
      f"crop={width}:{height}:0:0")

  def levelPlane(self, graph, levels, size):
    """Adds the chain of a grey plane of the frame's size that holds, on each frame, that frame's level of the
    levels given, picked by time; returns its label."""
    label = graph.label("level")
    graph.chains.append(f"color=c=black:s={levelPlaneSide}x{levelPlaneSide}:r={self.timeline.frameRate},format=gray,"
      f"geq=lum='{onTime(levels, self.timeline.frameRate)}',scale={size[0]}:{size[1]}:flags=neighbor[{label}]")
    return label

  def levelled(self, graph, label, levels, size):
    """Adds the chains that give a layer its opacity on each frame: its own alpha times the frame's level, a 255th
    of the product rounded down. Returns the label of the layer so faded."""
    return self.fadedBy(graph, label, self.levelPlane(graph, levels, size))

  def laidOn(self, graph, stack, label, blend):
    """Adds the chains that lay a layer on the stack below it; returns the label of the stack with it."""
    merge, result = "overlay=format=gbrp:alpha=straight", graph.label("stack")
    if blend == normal:
      graph.chains.append(f"[{stack}][{label}]{merge}[{result}]")
      return result
    mode, layerFirst = blendModes[blend]
    below, above = f"[{stack}below]", f"[{label}rgb]"
    graph.chains += [f"[{stack}]split[{stack}below][{stack}under]", f"[{label}]split[{label}mixed][{label}kept]",
      f"[{label}mixed]format=gbrp[{label}rgb]",
      f"{above + below if layerFirst else below + above}blend=all_mode={mode}[{label}blended]",
      f"[{label}kept]alphaextract[{label}mask]", f"[{label}blended][{label}mask]alphamerge[{label}laid]",
      f"[{stack}under][{label}laid]{merge}[{result}]"]
    return result

  def layerChains(self, graph, piece, size, readWhole):
    """Adds the chains of the shots of a piece's layers, each as it is laid on the stack, and returns their
    labels."""
    labels = []
    for place, layer in enumerate(piece.layers):
      if not isinstance(layer, Change) and self.layers.shown(layer).isAdjustment:
        # An adjustment alone is what it makes of the frame below it.
        below = self.stacked(graph, Piece(piece.first, piece.end, piece.layers[:place + 1]), size, readWhole)
        graph.chains.append(f"[{below}]format=gbrap[{below}shown]")
        labels.append(f"{below}shown")
      else:
        labels += [self.layer(graph, entry, piece.first, piece.end, size, readWhole) for entry in
          (layer.entries if isinstance(layer, Change) else (layer,))]
    return labels

  def mixedBy(self, graph, lower, upper, plane):
    """Adds the chains that mix one picture into another by a grey plane: level 0 leaves the lower one, 255 puts
    the upper one in its place, and any other gives each channel of a pixel round((lower * (255 - level) + upper *
    level) / 255). Returns the label of the result."""
    mixed, result = graph.label("mixed"), graph.label("stack")
    graph.chains += [f"[{upper}][{plane}]alphamerge[{mixed}]",
      f"[{lower}][{mixed}]overlay=format=gbrp:alpha=straight[{result}]"]
    return result

  def wipePlane(self, graph, change, progress, size, readWhole, first):
    """Adds the chain of a wipe's grey plane, the incoming shot's level on every pixel of every frame, and returns
    its label. A pixel has a place g in the order in which the pixels switch, from 0 to 1: across or down the
    frame for a wipe that travels, pixel centres counted (column x of w lies at (2x + 1) / 2w for a wipe to the
    right), or the level of the pattern there over 255. With p the frame's progress in 65536ths and s the softness
    in 1024ths, the level is 255 * (p * (1 + s) - g) / s, held between 0 and 255 and rounded; with no softness,
    255 where g is below p and 0 elsewhere. All of it is worked out in whole numbers."""
    transition, (width, height), rate = change.transition, size, self.timeline.frameRate
    soft = rounded(transition.softness * softnessSteps)
    label = graph.label("wipe")
    if transition.kind == "lumaWipe":
      source, path, frameTimes = self.checkedNamed(transition.pattern, readWhole)
      video = source.measured.video
      place = graph.input(pictureInput(path))
      graph.proofs.append(Proof(change.incoming, frameTimes, [0], first, "pattern"))
      order, steps = "p(X,Y)", opaque
      stored, turn = sourceProbe.upright(video, size)
      plane = (f"[{place}:{video.stream}]" + ",".join(["showinfo",
        sourceColour.stated(sourceColour.colourOf(self.tools, video)),
        f"scale={stored[0]}:{stored[1]}:out_range=pc:{conversion}", "format=gbrp", *turn, "extractplanes=g", "setsar=1",
        *slotFilters(Ticks.of(frameTimes, rate), [0], rate)]), "")
    else:
      across = transition.kind in ("wipeRight", "wipeLeft")
      along, steps = ("X", 2 * width) if across else ("Y", 2 * height)
      order = f"(2*{along}+1)" if transition.kind in ("wipeRight", "wipeDown") else f"({steps - 1}-2*{along})"
      plane = (f"color=c=black:s={width if across else 2}x{2 if across else height}:r={rate},format=gray",
        f",scale={width}:{height}:flags=neighbor")
    if soft:
      reached, span = [share * (softnessSteps + soft) * steps for share in progress], wipeSteps * soft * steps
      level = f"clip(floor((510*(ld(1)-{order}*{wipeSteps * softnessSteps})+{span})/{2 * span}),0,255)"
    else:
      reached, level = [share * steps for share in progress], f"255*lt({order}*{wipeSteps},ld(1))"
    graph.chains.append(f"{plane[0]},geq=lum='ifnot(eq(ld(0),T+1),st(1,{onTime(reached, rate)});st(0,T+1));{level}'"
      f"{plane[1]}[{label}]")
    return label

  def changed(self, graph, stack, change, first, end, size, readWhole):
    """Adds the chains of a transition on the timeline's frames first to end - 1: the stack with the outgoing shot
    laid on it and the stack with the incoming shot laid on it, mixed by the transition's weights. Returns the
    label of the result."""
    kind, weights = change.transition.kind, self.layers.weights(change, first, end)
    under = [graph.label("under"), graph.label("under")]
    graph.chains.append(f"[{stack}]split[{under[0]}][{under[1]}]")
    outgoing, incoming = [self.laidOn(graph, below, self.layer(graph, entry, first, end, size, readWhole),
      self.layers.blend(entry)) for below, entry in zip(under, change.entries)]
    if kind == "crossfade":
      return self.mixedBy(graph, outgoing, incoming, self.levelPlane(graph, weights, size))
    if kind in dipColours:
      colour = graph.label("dip")
      graph.chains.append(f"color=c={dipColours[kind]}:s={size[0]}x{size[1]}:r={self.timeline.frameRate},format=gbrp"
        f"[{colour}]")
      dipped = self.mixedBy(graph, outgoing, colour, self.levelPlane(graph, [level for level, _ in weights], size))
      return self.mixedBy(graph, dipped, incoming, self.levelPlane(graph, [level for _, level in weights], size))
    return self.mixedBy(graph, outgoing, incoming, self.wipePlane(graph, change, weights, size, readWhole, first))

  def stacked(self, graph, piece, size, readWhole, stack=None):
    """Adds the chains of a piece's picture, its layers laid from the bottom onto black, or onto a stack that is
    given, and returns the label of the result, in planar R'G'B'."""
    stack = self.black(graph, size) if stack is None else stack
    for layer in piece.layers:
      if isinstance(layer, Change):
        stack = self.changed(graph, stack, layer, piece.first, piece.end, size, readWhole)
      elif self.layers.shown(layer).isAdjustment:
        stack = self.adjusted(graph, stack, layer, piece.first, piece.end, size, readWhole)
      else:
        stack = self.laidOn(graph, stack, self.layer(graph, layer, piece.first, piece.end, size, readWhole),
          self.layers.blend(layer))
    return stack

  def black(self, graph, size):
    """Adds the chain of the opaque black a stack starts from; returns its label."""
    label = graph.label("stack")
    graph.chains.append(f"color=c=black:s={size[0]}x{size[1]}:r={self.timeline.frameRate},format=gbrp[{label}]")
    return label

  def compiled(self, piece, profile):
    """A piece as ffmpeg makes it: every layer's source checked, every chain written; nothing is run."""
    timeline, size = self.timeline, renderSize(self.timeline, profile)
    colour = sourceColour.outputColour(*size)
    graph, output = Graph(), self.outputOf(profile)
    if output is None:
      picture = self.stacked(graph, piece, size, profile.readWhole)
    else:
      layout, placements, inner = self.framing(piece, output, size)
      shown, text = cutOutputs.parted(piece, self.text(output).timeline, output)
      picture = self.framed(graph, self.stacked(graph, shown, inner, profile.readWhole), layout, placements, inner, output)
      picture = self.text(output).stacked(graph, text, size, profile.readWhole, picture)
    graph.chains.append(f"[{picture}]null[composite]")
    burnIn = burnInFilters(self.tools, timeline, size, piece.names, piece.first) if profile.burnIn else []
    ending = [sourceColour.stated(composited), f"scale={sourceColour.converting(colour)}:{conversion}",
      f"format={self.encodingOf(profile)[1]}", sourceColour.statedWhole(colour), *burnIn]
    return Compiled(piece, size, graph, ending)

  def makePiece(self, compiled, profile, partial):
    """Runs the command that makes a piece into a file and proves the frames of its layers."""
    graph = f"{partial}.txt"
    try:
      # The graph of a piece whose values change on every frame is longer than Windows allows a command line.
      with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
        graphFile.write(compiled.written())
      # What a decoder says on the way to frames that are each proven by their logged checksum is no failure.
      with compiled.graph.onDisk() as inputs:
        _, report = self.tools.runFFmpeg([*inputs, "-/filter_complex", graph,
          *outputArguments(self.timeline, *self.encodingOf(profile), compiled.piece.frames, partial)], reads=provenFrames)
    finally:
      with contextlib.suppress(FileNotFoundError):
        os.remove(graph)
    compiled.check(report)

  def stretchPieces(self, first, end, output=None):
    """The pieces of a stretch of the cut; for an output, named, cut again where its framing moves."""
    if not 0 <= first < end:
      raise ProjectError(f"a stretch of the cut runs from a frame to a later one, got {first} to {end}")
    pieces = self.layers.pieces(first, end)
    if output is None:
      return pieces
    whole = []
    for piece in pieces:
      framings = cutOutputs.framingOver(self.timeline, self.timeline.output(output), piece.first, piece.end)
      moves = len({framing[:3] for framing in framings}) > 1
      bounds = [piece.first, *(cutOutputs.movedCuts(piece.first, piece.end) if moves else ()), piece.end]
      whole += [Piece(start, stop, piece.layers) for start, stop in zip(bounds, bounds[1:])]
    return whole

  def rendered(self, pieces, profile):
    """([(piece, file)], how many of the pieces were made now, how many of those because the file the cache held
    for them failed its proof): the pieces' files, those the cache lacks made now, several at a time. Pieces with
    the same pixels are one file, made once. Every source is checked before the first piece is made."""
    keys = [self.pieceKey(piece, profile) for piece in pieces]
    for piece in pieces:
      self.checkedPiece(piece, profile.readWhole)
    keyed = dict(zip(keys, pieces))
    folder = derivedFolder(self.context.folder, cacheFolderName, "pieces", profile.folderName)

    def makeOne(key):
      compiled = self.compiled(keyed[key], profile)
      with largePlaneGate if compiled.graph.largestPlane > largePlane else contextlib.nullcontext():
        return keep(folder, key, ".mp4", lambda partial: self.makePiece(compiled, profile, partial))

    def make(missing):
      with ThreadPoolExecutor(max_workers=encodings[profile.encoding][1]) as pool:
        return dict(zip(missing, pool.map(makeOne, missing)))
    files, made, failed = kept(folder, list(dict.fromkeys(keys)), profile.readWhole, make)
    return ([(piece, files[key]) for piece, key in zip(pieces, keys)], sum(key in made for key in keys),
      sum(key in failed for key in keys))

  def groupKeys(self, pieces, profile):
    """(the groups a cut of these pieces is joined through, each a list of places among the pieces, the key each
    group's file is kept under): a group is its pieces' keys and lengths in order."""
    keys = [self.pieceKey(piece, profile) for piece in pieces]
    groups = groupsOf(keys)
    return groups, [keyOf({"group": [(keys[place], pieces[place].frames) for place in group],
      "rate": formatTime(self.timeline.frameRate)}, self.tools) for group in groups]

  def cut(self, pieces, profile, output):
    """Renders a stretch of the cut into a file: its pieces made or taken from the cache, joined, and laid over
    the song where the project has one. Returns what was done: how many pieces were made now, how many groups the
    cut was joined through and how many of those were joined now, how many files of the cache failed their proof
    and were made again, and whether the cut has sound. The song's file and every source are checked before
    anything is made, and a shot that cannot be shown stops the render before any file is read."""
    for piece in pieces:
      self.pieceKey(piece, profile)
    song = self.checkedSong(profile.readWhole)
    self.soundKey(pieces[0].first, pieces[-1].end, profile.output)
    self.mix.checkedSources(self.requireWhole if profile.readWhole else None)
    for piece in pieces:
      self.checkedPiece(piece, profile.readWhole)
    sound, soundFailed = self.soundFile(pieces[0].first, pieces[-1].end, song, profile.readWhole, profile.output) \
      if self.mix.hasSound else (None, False)
    done = lambda made, groups, joinedNow, failed: {"piecesRendered": made, "groups": groups, "groupsJoined": joinedNow,
      "cacheFilesThatFailedTheirProof": failed + soundFailed + self.measuresFailed, "hasSound": self.mix.hasSound}
    if len(pieces) < smallestGroupedCut:
      rendered, made, failed = self.rendered(pieces, profile)
      self.joined(rendered, output, sound)
      return done(made, 0, 0, failed)
    groups, groupKeys = self.groupKeys(pieces, profile)
    folder = derivedFolder(self.context.folder, cacheFolderName, "groups", profile.folderName)
    madeOfPieces = [0, 0]

    def make(missing):
      members = {key: group for group, key in zip(groups, groupKeys) if key in missing}
      places = [place for group in members.values() for place in group]
      rendered, madeOfPieces[0], madeOfPieces[1] = self.rendered([pieces[place] for place in places], profile)
      fileAt = dict(zip(places, (pieceFile for _, pieceFile in rendered)))
      return {key: keep(folder, key, ".mp4", lambda partial, group=group: self.joinInto(
        [(pieces[place], fileAt[place]) for place in group], partial, None)) for key, group in members.items()}
    files, joinedNow, failed = kept(folder, list(dict.fromkeys(groupKeys)), profile.readWhole, make)
    self.joined([(Piece(pieces[group[0]].first, pieces[group[-1]].end, ()), files[key])
      for group, key in zip(groups, groupKeys)], output, sound)
    return done(madeOfPieces[0], len(groups), sum(key in joinedNow for key in groupKeys), madeOfPieces[1] + len(failed))

  def checkedSong(self, readWhole):
    """(the project's song, its file's path), or None for a project without a song. The file is checked to be
    there and to hold what the song was set from, before anything is rendered that it would be laid under."""
    song = self.context.song()
    if song is None:
      return None
    path = self.context.roots.resolve(self.context.folder, song.file)
    requireAsLogged(self.tools, path, song.measured.identity, "the song", songMap.putBack)
    if readWhole:
      self.requireWhole(path, song.measured.identity, "the song", songMap.putBack)
    return song, path

  def loudnessOf(self, output=None):
    """The loudness the mix is brought to in a render: an output's own target, named, or the timeline's."""
    stated = None if output is None else self.timeline.output(output).loudness
    return self.timeline.loudness if stated is None else stated

  def soundEncoding(self, output=None):
    """The arguments that encode a render's sound: AAC, at the timeline's own bitrate or at an output's, named."""
    return cutSound.soundEncoding(cutOutputs.usualSoundBitrate if output is None
      else self.timeline.output(output).soundBitrate)

  def soundKey(self, first, end, output=None):
    """The name the sound of a stretch is kept under: the hash of everything that decides its samples, worked out
    from the project's files alone. With a loudness target that is the whole cut's mix too, which the gain is
    measured from."""
    loudness = self.loudnessOf(output)
    return keyOf({"sound": {"mix": self.mix.described(first, end), "rule": cutSound.mixRule,
      "encoding": self.soundEncoding(output), "loudness": None if loudness is None else
        {**loudness.model_dump(mode="json"), "of": self.mix.described(0, self.timeline.length)}}}, self.tools)

  def measuredKey(self, loudness):
    return keyOf({"measured": {"mix": self.mix.described(0, self.timeline.length), "rule": cutSound.mixRule,
      "loudness": loudness.model_dump(mode="json")}}, self.tools)

  def soundFolder(self, readWhole):
    return derivedFolder(self.context.folder, cacheFolderName, "sound", "whole" if readWhole else "seen")

  def measuredMix(self, songPath, readWhole, loudness):
    """What ffmpeg's ebur128 measured of the whole cut's mix, and what brings it to a loudness target: measured
    once and kept in the cache, since every stretch of the cut is rendered with the whole cut's gain."""
    key, folder = self.measuredKey(loudness), self.soundFolder(readWhole)

    def measure(partial):
      whole = self.mix.mixed(0, self.timeline.length, songPath, self.requireWhole if readWhole else None)
      integrated, truePeak = self.mix.loudnessOf(whole.total)
      with open(partial, "w", encoding="utf-8") as measured:
        json.dump({"integratedLoudness": integrated, "truePeak": truePeak,
          "normalising": self.mix.normalising(integrated, truePeak, loudness)}, measured)
    files, _, failed = kept(folder, [key], readWhole, lambda missing: {key: keep(folder, key, ".json", measure) for key in missing})
    self.measuresFailed += len(failed)
    with open(files[key], encoding="utf-8") as measured:
      return json.load(measured)

  def loudnessGain(self, songPath, readWhole, loudness):
    """The decibels every sample of the mix is changed by to bring the whole cut to a loudness target; none
    without a target."""
    return 0.0 if loudness is None else self.measuredMix(songPath, readWhole, loudness)["normalising"]["gain"]

  def soundFile(self, first, end, checkedSong, readWhole, output=None):
    """(the mix of a stretch as a file of the cache, whether the file the cache held failed its proof and was made
    again). The sound is encoded once: its name is the hash of everything that decides its samples. Encoding the
    sound of a whole song takes longer than joining the picture, and no edit of the pictures changes it."""
    songPath = None if checkedSong is None else checkedSong[1]
    key = self.soundKey(first, end, output)

    def encode(partial):
      mixed = self.mix.mixed(first, end, songPath, self.requireWhole if readWhole else None)
      samples = mixed.total * 10 ** (self.loudnessGain(songPath, readWhole, self.loudnessOf(output)) / 20)
      with tempfile.TemporaryDirectory() as folder:
        raw = os.path.join(folder, "mix.f32")
        samples.astype(numpy.float32).tofile(raw)
        self.tools.runFFmpeg(["-f", "f32le", "-ar", str(self.mix.rate), "-ac", str(cutSound.channels), "-i", raw,
          *self.soundEncoding(output), "-y", partial], reads=ownRender)
    folder = self.soundFolder(readWhole)
    files, _, failed = kept(folder, [key], readWhole, lambda missing: {key: keep(folder, key, ".m4a", encode)
      for key in missing})
    return files[key], key in failed

  def joined(self, rendered, output, sound):
    """Joins rendered pieces, or groups of them, into one file without re-encoding them, over a file of sound when
    one is given, and returns the file's frame times: as many frames as the pieces hold, each at its own time of
    the timeline's rate. The file appears under its name only once that is proven."""
    with unfinished(output) as partial:
      return self.joinInto(rendered, partial, sound)

  def joinInto(self, rendered, partial, sound):
    frames = sum(piece.frames for piece, _ in rendered)
    with tempfile.TemporaryDirectory() as listFolder:
      listing = os.path.join(listFolder, "pieces.txt")
      with open(listing, "w", encoding="utf-8", newline="\n") as listFile:
        for piece, pieceFile in rendered:
          listFile.write(listedPiece(pieceFile, piece.frames, self.timeline.frameRate))
      # The list gives each piece its place to the microsecond; setts then puts every frame on its exact tick. Each
      # piece counts its decoding times from its own start, and a piece too short for reordered frames starts them
      # later than one that has them, so across a join they would not rise; they are counted anew through the
      # whole cut, as an encoder of the whole cut would.
      ticks = timescale(self.timeline.frameRate) / self.timeline.frameRate
      arguments = ["-f", "concat", "-safe", "0", "-i", listing]
      if sound is not None:
        arguments += ["-i", sound, "-map", "0:v", "-map", "1:a"]
      self.tools.runFFmpeg([*arguments, "-c", "copy", "-bsf:v",
        f"setts=pts=round(PTS/{ticks})*{ticks}:dts=(N-{reorderedFrames})*{ticks}", "-y", partial], reads=ownRender)
      frameTimes, packets = sourceProbe.renderedFrameTimes(self.tools, partial)
      if frameTimes.count != frames:
        raise MediaError(f"the joined pieces hold {frameTimes.count} frames where {frames} were rendered")
      frameTime = 1 / (self.timeline.frameRate * frameTimes.timeBase)
      if frameTime.denominator != 1:
        raise MediaError(f"the joined pieces count time in ticks of {formatTime(frameTimes.timeBase)} seconds, which a "
          f"frame at {formatTime(self.timeline.frameRate)} a second is no whole number of")
      # In whole ticks from here: a cut of ten minutes holds tens of thousands of packets.
      ticksAFrame, firstDecoded, firstShown = frameTime.numerator, packets[0][1], frameTimes.timestamps[0]
      for number, (shown, decoded) in enumerate(packets):
        if decoded != firstDecoded + number * ticksAFrame or decoded > shown:
          raise MediaError(f"packet {number} of the joined pieces is to be decoded at tick {decoded} and shown at "
            f"{shown}, where decoding times rise by {ticksAFrame} from {firstDecoded} and none is after its frame's time")
      for number, timestamp in enumerate(frameTimes.timestamps):
        if timestamp != firstShown + number * ticksAFrame:
          raise MediaError(f"frame {number} of the joined pieces is at "
            f"{formatTime((timestamp - firstShown) * frameTimes.timeBase)} seconds where "
            f"{formatTime(number / self.timeline.frameRate)} is its time at {formatTime(self.timeline.frameRate)} frames "
            "a second")
    return frameTimes


def usedByTimelines(context):
  """({folder of the cache: the keys of its files that a render of a whole timeline of the project, as the
  timelines stand, is joined from}, for every folder the cache has; what could not be named). A folder's name says
  how its files were made. A shot that cannot be rendered as it stands (a broken take, a colour table or a font
  that is not there) has no piece, and a cut that holds one no groups: each such reason is told once, with its
  timeline, so that a prune which takes their files says why."""
  folders = {}
  for kind in cacheKinds:
    holder = derivedFolder(context.folder, cacheFolderName, kind)
    folders[kind] = [(os.path.join(holder, name), Profile.ofFolder(name)) for name in sorted(os.listdir(holder))
      if os.path.isdir(os.path.join(holder, name))]
  used = {folder: set() for found in folders.values() for folder, _ in found}
  notNamed = {}

  @contextlib.contextmanager
  def named(timeline):
    try:
      yield
    except ProjectError as error:
      notNamed.setdefault((timeline, str(error)), None)
  for name in timelineNames(context.folder):
    timeline = loadTimeline(context.folder, name)
    if timeline.length == 0:
      continue
    renderer = CutRenderer(context, timeline)
    # The timeline as itself, and each of its outputs.
    for output in (None, *(output.name for output in timeline.outputs)):
      pieces = renderer.stretchPieces(0, timeline.length, output)
      fits = lambda profile: profile is not None and (profile.width is None
        or isRenderWidth(timeline, profile.width, output))
      for folder, profile in folders["pieces"]:
        for piece in pieces if fits(profile) else ():
          with named(name):
            used[folder].add(renderer.pieceKey(piece, dataclasses.replace(profile, output=output)))
      for folder, profile in folders["groups"]:
        if fits(profile) and len(pieces) >= smallestGroupedCut:
          with named(name):
            used[folder].update(renderer.groupKeys(pieces, dataclasses.replace(profile, output=output))[1])
      for folder, _ in folders["sound"] if renderer.mix.hasSound else ():
        with named(name):
          used[folder].add(renderer.soundKey(0, timeline.length, output))
          if renderer.loudnessOf(output) is not None:
            used[folder].add(renderer.measuredKey(renderer.loudnessOf(output)))
  return used, [{"timeline": timeline, "problem": problem} for timeline, problem in notNamed]


def pruneCache(context):
  """Removes from the project's render cache every file that no render of a whole timeline, as the timelines
  stand, is joined from, and returns what went and what stayed, and under notNamed what of the timelines cannot
  be rendered as it stands, whose files therefore went. The caller holds the derived lock alone."""
  kinds = {"removed": [0, 0], "kept": [0, 0]}
  used, notNamed = usedByTimelines(context)
  # A file that lies beside the folders, as an older layout of the cache kept its pieces, is used by nothing.
  holders = {os.path.join(context.folder, cacheFolderName, kind): set() for kind in cacheKinds}
  for folder, keys in {**used, **holders}.items():
    for fileName in os.listdir(folder):
      path = os.path.join(folder, fileName)
      if os.path.isdir(path):
        continue
      found = keptFile.match(fileName)
      count = kinds["kept" if found and found.group(1) in keys else "removed"]
      count[0] += 1
      count[1] += os.path.getsize(path)
      if count is kinds["removed"]:
        os.remove(path)
    if folder not in holders and not os.listdir(folder):
      os.rmdir(folder)
  return {**{f"{kind}{what}": count for kind, counts in kinds.items() for what, count in zip(("Files", "Bytes"), counts)},
    "notNamed": notNamed}
