"""The renders of a timeline and the cache they are made from.

A stretch of the cut is rendered as pieces: each piece is the frames over which the same layers reach the screen
(cutLayers.py), made in one run and kept in the project's cache under a key that is the hash of everything that decides
its pixels. A piece whose key is in the cache is not rendered again; an edit changes the keys of the pieces it touches
and no others. The cut is the pieces joined without re-encoding, with its sound, the mix (cutSound.py), laid under
them: encoded once and kept under the hash of everything that decides its samples.

A piece that shows one clip's own frames filling the frame, or nothing, is plain: ffmpeg alone makes it. Every other is
a scene of the compositing engine (compositor.py, engine.py), which ffmpeg runs feed with the clips' frames and one
encodes. Its key is the scene's own: every pass, every number on every frame, and what each clip's frames and each picture
drawn here follow from, so nothing that decides a pixel has to be listed by hand.

Which source frame shows on each frame of each layer is checked on every render (sourceStreams.py): ffmpeg reports a
checksum of every frame it picks, before anything is done to its pixels, and each must be the checksum the source frame
the timeline's rule names had when its clip was logged.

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
import contextlib
import dataclasses
import functools
import hashlib
import json
import math
import os
import re
import tempfile

import numpy
import uuid
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from videoEdit import cutOutputs, cutSound, mediaCache, shotColour, shotLooks, songMap, sourceColour, sourceProbe
from videoEdit.compositor import Compositor, over
from videoEdit.cutLayers import Change, Layers, Piece
from videoEdit.engine import Scene, builtEngine
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, ownRender, pictureInput, provenFrames
from videoEdit.projectFiles import ProjectError, cacheFolderName, derivedFolder, partialMark, unfinished, whileHeldOpen
from videoEdit.sourceLibrary import logAgain, requireAsLogged
from videoEdit.sourceStreams import SourceStream, Ticks, checkShownFrames, slotFilters
from videoEdit.timelineModel import loadTimeline, timelineNames

compilerVersion = 19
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
# How many frames of the same shots are made for pictures in one run of the engine, and how many such runs are put together at once.
picturesTogether, runsAtOnce = 24, 6
# A cut of fewer pieces is joined straight from them. In a longer one a group ends after a piece whose key is one
# of every sixteenth, and at the latest after sixty-four pieces.
smallestGroupedCut = 32
groupEvery = 16
largestGroup = 64
# The scaler is told to work each pixel's colour out from that pixel's own samples and to round, not to cut off.
conversion = "flags=bicubic+accurate_rnd+full_chroma_int"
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
  return ["-an", "-frames:v", str(frames), *encoding, "-pix_fmt", pixelFormat, "-g",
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
    self.compositor = Compositor(self)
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

  @functools.cached_property
  def labelFontContent(self):
    return self.tools.cache.contentOf(self.tools.labelFont)[0]

  def innerSize(self, entry, scaled):
    """The size the timeline a shot shows is composited at for a picture of a size: its own, or for a picture that is
    needed smaller, as in a draft, the smallest render of it that is at least as wide."""
    inner = self.layers.shown(entry).inner
    width = min(inner.width, max(smallestRenderWidth, scaled[0] + scaled[0] % 2))
    return renderSize(inner, Profile(None if width == inner.width else width, False, "final", False))

  def sourceStream(self, entry, at):
    return SourceStream(self, entry, at)

  def patternStream(self, change, at):
    return SourceStream(self, change.incoming, at, change.transition.pattern)

  def titleFace(self, entry, readWhole):
    """The font face of the title a shot shows, its file checked; read whole, by its whole content."""
    face, sha256 = self.context.titleFont(self.layers.shown(entry).title.font)
    if readWhole:
      self.requireWhole(face.path, SimpleNamespace(sha256=sha256), "a title's font",
        "set the font again (changeTitle) or put the file back")
    return face

  def isPlain(self, piece, profile):
    """Whether a piece is a clip's own frames filling the frame, with nothing done to them but a scaling and the cleaning
    of the clip, or nothing at all: ffmpeg alone makes such a piece, and every other is composited by the engine."""
    if profile.output is not None or len(piece.layers) > 1:
      return False
    if not piece.layers:
      return True
    entry = piece.layers[0]
    if isinstance(entry, Change):
      return False
    facts, layers = self.layers.shown(entry), self.layers
    # The scaler takes grey levels over as they are, whatever range it is to put out.
    return (facts.source is not None and self.sourceStream(entry, [piece.first]).stored[1][0] != sourceColour.greyLevels
      and facts.box == (self.timeline.width, self.timeline.height, 0, 0)
      and all(layers.covering(entry, piece.first, piece.end)) and not layers.isTransformed(entry) and not layers.effects(entry)
      and all(shotColour.isNeutral(colour) for colour, _ in layers.colours(entry))
      and all(shotLooks.isNeutral(look.model_copy(update={"clean": None})) and not (look.clean is not None and look.clean.deflicker)
        for look, _ in layers.looks(entry)))

  def scene(self, piece, profile):
    """(the scene of the engine that makes a piece's frames, the bytes it puts out)."""
    scene = Scene(builtEngine(), piece.frames)
    picture = self.compositor.picture(scene, piece, renderSize(self.timeline, profile), self.outputOf(profile))
    return scene, self.compositor.stored(scene, picture, self.encodingOf(profile)[1])

  def pictures(self, frames, size, output=None):
    """{frame: (its picture, levels [row, column, 4] of red, green, blue and alpha, the piece it lies in)} of frames of the
    cut, or of an output's: what a render has there before it is encoded, made for these frames alone, every source frame
    proven. Frames that show the same shots are made together."""
    runs = []
    for frame in sorted(set(frames)):
      piece, = self.stretchPieces(frame, frame + 1, None if output is None else output.name)
      isAlone = output is not None or any(self.layers.shown(entry).inner is not None for entry in piece.entries)
      if runs and not isAlone and len(runs[-1][0].layers) == len(piece.layers) and len(runs[-1][1]) < picturesTogether and all(was is now for was, now
          in zip(runs[-1][0].layers, piece.layers)):
        runs[-1][1].append(frame)
      else:
        runs.append((piece, [frame]))

    def made(run):
      piece, at = run
      self.checkedPiece(piece, False)
      scene = Scene(builtEngine(), len(at))
      image = self.compositor.picture(scene, piece, size, output, at)
      levels = numpy.frombuffer(scene.carriedOut(self.tools, scene.pack(image, 1)), dtype=numpy.uint8)
      return {frame: (own, piece) for frame, own in zip(at, levels.reshape(len(at), size[1], size[0], 4))}
    with ThreadPoolExecutor(max_workers=runsAtOnce) as pool:
      return {frame: found for part in pool.map(made, runs) for frame, found in part.items()}

  def pieceKey(self, piece, profile):
    """The name a piece is kept under: the hash of everything that decides its pixels, which is the scene that makes it,
    or for a plain one its clip's stream. It is worked out from the project's files alone; no media is touched."""
    size = renderSize(self.timeline, profile)
    if not self.isPlain(piece, profile):
      scene, output = self.scene(piece, profile)
      picture = scene.key(output)
    else:
      picture = {"frames": piece.frames, "size": size, "plain": None if not piece.layers else self.sourceStream(piece.layers[0],
        range(piece.first, piece.end)).key}
    # Every piece states the one whole colour description all of a render carries: pieces that stated another,
    # or left a part of it to their source, could not be joined into one stream.
    return keyOf({"piece": {"picture": picture, "rate": formatTime(self.timeline.frameRate),
      "colour": sourceColour.statedWhole(sourceColour.outputColour(*size)), "encoding": self.encodingOf(profile),
      "burnIn": {"shots": piece.names, "firstFrame": piece.first, "font": self.labelFontContent} if profile.burnIn else None}},
      self.tools)

  def makePiece(self, piece, profile, partial):
    """Makes a piece into a file and proves the frames of its layers."""
    size, (encoding, pixelFormat), rate = renderSize(self.timeline, profile), self.encodingOf(profile), self.timeline.frameRate
    colour = sourceColour.outputColour(*size)
    # Every piece states square pixels too, or the joined stream would have two parameter sets.
    ending = ["setsar=1", f"format={pixelFormat}", sourceColour.statedWhole(colour), *(burnInFilters(self.tools, self.timeline, size,
      piece.names, piece.first) if profile.burnIn else [])]
    into = f"{sourceColour.converting(colour)}:{conversion}"
    written = outputArguments(self.timeline, encoding, pixelFormat, piece.frames, partial)
    if not self.isPlain(piece, profile):
      scene, output = self.scene(piece, profile)
      scene.carriedOut(self.tools, output, (["-f", "rawvideo", "-pix_fmt", pixelFormat, "-video_size", f"{size[0]}x{size[1]}",
        "-framerate", str(rate), "-i", "-", "-vf", ",".join(ending), *written], ownRender))
      return
    if not piece.layers:
      self.tools.runFFmpeg(["-f", "lavfi", "-i", f"color=c=black:s={size[0]}x{size[1]}:r={rate},format=gbrp", "-vf",
        ",".join([f"scale={into}", *ending]), *written], reads=ownRender)
      return
    entry = piece.layers[0]
    stream = self.sourceStream(entry, range(piece.first, piece.end))
    path, seek, filters, proofs = stream.chain()
    stored, turn = sourceProbe.upright(stream.video, size)
    held = slotFilters(Ticks.of(self.context.verifiedSource(stream.name)[1], rate), [0], rate) if stream.isStill else []
    # Through R'G'B' at the size of the frame, as the engine takes a clip: what that costs its fine colour is then lost on
    # every frame of the clip, and none stands out where a fade or a title begins and the engine takes over.
    converted = [sourceColour.stated(stream.stored[1]), f"scale={stored[0]}:{stored[1]}:out_range=pc:{conversion}", "format=gbrp16le",
      *turn, f"scale={into}"]
    graph = f"{partial}.txt"
    try:
      # A chain that picks many frames is longer than Windows allows a command line.
      with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
        graphFile.write(f"[0:{stream.video.stream}]" + ",".join([*filters, *held, *converted, *ending]) + "[v]")
      # What a decoder says on the way to frames that are each proven by their logged checksum is no failure.
      _, report = self.tools.runFFmpeg(["-copyts", *pictureInput(path, seek), "-/filter_complex", graph, "-map", "[v]", *written],
        reads=provenFrames)
    finally:
      with contextlib.suppress(FileNotFoundError):
        os.remove(graph)
    checkShownFrames(report, proofs)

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

  def framing(self, at, output, size):
    """(the layout of the timeline's frame in an output's render of a size, its placement on each of the
    timeline's frames at, the size the timeline is composited at for it): its own size, or where the output takes fewer pixels of
    it than that, the smallest render of it that is at least as wide as it lies in the output."""
    timeline = self.timeline
    layout, placements = cutOutputs.layoutOf(timeline, output, size,
      over(lambda first, end: cutOutputs.framingOver(timeline, output, first, end), at))
    width = min(timeline.width, max(smallestRenderWidth, layout.picture[0] + layout.picture[0] % 2))
    return layout, placements, renderSize(timeline, Profile(None if width == timeline.width else width, False, "final", False))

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
      for colour, _ in self.layers.colours(entry):
        if colour.lut is not None:
          self.cubeOf(colour.lut, readWhole)
      if self.layers.shown(entry).isAdjustment or self.layers.shown(entry).fill is not None or (
          self.layers.shown(entry).drawing is not None):
        continue
      if self.layers.shown(entry).title is not None:
        self.titleFace(entry, readWhole)
        continue
      if self.layers.shown(entry).inner is not None:
        frames = self.layers.framesShown(entry, piece.first, piece.end)
        with self.showing(entry):
          for shown in self.inner(entry).stretchPieces(min(frames), max(frames) + 1):
            self.inner(entry).checkedPiece(shown, readWhole)
      else:
        self.checkedSource(entry, readWhole)
    for layer in piece.layers:
      if isinstance(layer, Change) and layer.transition.pattern is not None:
        self.checkedNamed(layer.transition.pattern, readWhole)

  def cubeOf(self, table, readWhole):
    """The table of a colour's .cube file, the file checked to hold what it held when it was set."""
    if table.sha256 not in self.cubes:
      self.cubes[table.sha256] = shotColour.checkedCube(self.tools, self.context.roots, self.context.folder, table)
    path, cube = self.cubes[table.sha256]
    if readWhole:
      self.requireWhole(path, table, "a colour table", "set the file again (setColour with lut) or put the file back")
    return cube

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
      return keep(folder, key, ".mp4", lambda partial: self.makePiece(keyed[key], profile, partial))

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

  def finalMix(self, songPath, readWhole, loudness):
    """(the whole cut's mix at its loudness target, what was measured of it and what brought it there)."""
    key = {"rule": cutSound.mixRule, "measured": self.mix.described(0, self.timeline.length), "loudness": loudness.model_dump(mode="json"), "readWhole": readWhole}
    return cutSound.worked.of(key, lambda: self.mix.brought(self.mix.total(0, self.timeline.length, songPath,
      self.requireWhole if readWhole else None), loudness))

  def measuredMix(self, songPath, readWhole, loudness):
    """What was measured of the whole cut's mix and what brings it to a loudness target, kept in the cache."""
    key, folder = self.measuredKey(loudness), self.soundFolder(readWhole)

    def measure(partial):
      with open(partial, "w", encoding="utf-8") as measured:
        json.dump(self.finalMix(songPath, readWhole, loudness)[1], measured)
    files, _, failed = kept(folder, [key], readWhole, lambda missing: {key: keep(folder, key, ".json", measure) for key in missing})
    self.measuresFailed += len(failed)
    with open(files[key], encoding="utf-8") as measured:
      return json.load(measured)

  def finalSound(self, first, end, songPath, readWhole, output=None):
    """The mix of a stretch as it is encoded, a held sound: the part of the whole cut's at its loudness, where it has a target."""
    loudness = self.loudnessOf(output)
    if loudness is None:
      return self.mix.total(first, end, songPath, self.requireWhole if readWhole else None)
    start = self.mix.sample(0)
    return self.finalMix(songPath, readWhole, loudness)[0].part(self.mix.sample(first) - start, self.mix.sample(end) - start)

  def soundFile(self, first, end, checkedSong, readWhole, output=None):
    """(the mix of a stretch as a file of the cache, whether the file the cache held failed its proof and was made
    again). The sound is encoded once: its name is the hash of everything that decides its samples. Encoding the
    sound of a whole song takes longer than joining the picture, and no edit of the pictures changes it."""
    songPath = None if checkedSong is None else checkedSong[1]
    key = self.soundKey(first, end, output)

    def encode(partial):
      sound = self.finalSound(first, end, songPath, readWhole, output)
      with tempfile.TemporaryDirectory() as folder:
        raw = os.path.join(folder, "mix.f32")
        sound.writeTo(raw)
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
