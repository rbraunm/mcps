"""The compiler from a timeline to ffmpeg, and the renders it makes.

A stretch of the cut is rendered as pieces: each piece is the frames over which one shot (or nothing) is what shows,
made by one ffmpeg command and kept in the project's cache under a key that is the hash of everything that decides
its pixels: the source's content hash, where in the source it starts, speed, frame count, rate, size, colour,
encoding, anything burned in and the font it is drawn with, this compiler's version and ffmpeg's version. A piece
whose key is in the cache is not rendered again; an edit changes the keys of the pieces it touches and no others.
The cut is the pieces joined without re-encoding, with the song laid under them.

Which source frame shows on each frame of a piece is checked on every render: ffmpeg reports a checksum of every
frame it puts out, before anything is done to its pixels, and each must be the checksum the source frame the
timeline's rule names (the frame on screen at in + k * speed / frameRate) had when its clip was logged.

A file of the cache carries its own proof in its name: its key, its size and the start of its SHA-256. A file that
no longer has the size its name states, or for a final render the content, is thrown away and made again.

Joining costs ffmpeg a look into every file it joins, which for a piece at full size is the decoding of a frame. So
a cut of many pieces is joined in two steps: its pieces into groups of about sixteen, kept in the cache like the
pieces, and the groups into the cut. An edit then joins the group it touched again and no other."""
import contextlib
import dataclasses
import functools
import hashlib
import json
import math
import os
import re
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from videoEdit import mediaCache, songMap, sourceColour, sourceProbe
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, decoderComplaints, ownRender, provenFrames
from videoEdit.projectFiles import ProjectError, cacheFolderName, derivedFolder, partialMark, unfinished, whileHeldOpen
from videoEdit.sourceFrames import displaySize
from videoEdit.sourceLibrary import logAgain, requireAsLogged
from videoEdit.timelineModel import loadTimeline, timelineNames

compilerVersion = 4
# Pieces rendered at once: the encoder of a piece at final quality keeps every core busy by itself, and a draft's
# does not.
encodings = {"final": (("-c:v", "libx264", "-preset", "medium", "-crf", "16"), 4),
  "draft": (("-c:v", "libx264", "-preset", "veryfast", "-crf", "24"), 8)}
soundEncoding = ("-c:a", "aac", "-b:a", "256k")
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

  @property
  def folderName(self):
    """The folder of the cache that holds this profile's pieces; the profile can be read back from it. A piece
    made while its source was read whole is kept apart from one made on this machine's memory of the file, so a
    final render never takes a piece from a look that trusted a size and a modified time."""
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


@dataclasses.dataclass(frozen=True, eq=False)
class Piece:
  """Frames first to end - 1 of the timeline, over which entry (None for nothing) is what shows."""
  first: int
  end: int
  entry: object

  @property
  def frames(self):
    return self.end - self.first

  @property
  def shot(self):
    return self.entry.shot if self.entry else None


def visiblePieces(timeline, first, end):
  """The stretch cut into pieces. Where tracks overlap, the entry on the later track of the list shows."""
  edges = sorted({first, end} | {edge for entry in timeline.entries for edge in (entry.start, entry.end)
    if first < edge < end})
  # Per track from the top, its entries and how many of them end at or before the edge the walk has reached.
  layers = [[track.entries, 0] for track in reversed(timeline.tracks)]
  pieces = []
  for start, stop in zip(edges, edges[1:]):
    showing = None
    for layer in layers:
      entries = layer[0]
      while layer[1] < len(entries) and entries[layer[1]].end <= start:
        layer[1] += 1
      if layer[1] < len(entries) and entries[layer[1]].start <= start:
        showing = entries[layer[1]]
        break
    if pieces and pieces[-1].entry is showing:
      pieces[-1] = Piece(pieces[-1].first, stop, showing)
    else:
      pieces.append(Piece(start, stop, showing))
  return pieces


def isRenderWidth(timeline, width):
  return smallestRenderWidth <= width <= timeline.width and width % 2 == 0


def renderSize(timeline, profile):
  if profile.width is None:
    return timeline.width, timeline.height
  if not isRenderWidth(timeline, profile.width):
    raise ProjectError(f"a render's width is even, from {smallestRenderWidth} to the timeline's {timeline.width}, got "
      f"{profile.width}")
  return profile.width, 2 * round(Fraction(timeline.height * profile.width, 2 * timeline.width))


def fittedBox(video, size):
  """(width, height, left, top) of a source's picture scaled to fit inside a frame, keeping its shape, centred, on
  even numbers so that it sits on the colour grid of the frame."""
  displayWidth, displayHeight = displaySize(video)
  scale = min(Fraction(size[0], displayWidth), Fraction(size[1], displayHeight))
  width, height = (min(limit, max(2, 2 * round(length * scale / 2))) for length, limit in
    ((displayWidth, size[0]), (displayHeight, size[1])))
  return width, height, (size[0] - width) // 4 * 2, (size[1] - height) // 4 * 2


def slotFilters(frameTimes, start, speed, frameRate):
  """Filters that give each source frame the timeline slot where it first shows, counted from the piece's first
  frame. A stream may count time in ticks longer than a frame of the timeline (every AVI counts in frames of its
  own rate), and two slots would then fall on one tick; so the frames are first put on finer ticks, a whole number
  of which make up one of the stream's own and at least one of which starts in every frame of the timeline. The
  slot is then worked out in whole numbers, so nothing rides on how a float rounds: a frame of a constant-rate clip
  is found from its timestamp and placed by its number."""
  base = frameTimes.timeBase
  ticksPerSecond = base.denominator * math.ceil(frameRate / base.denominator)
  finer = base * ticksPerSecond
  first = frameTimes.timestamps[0] * finer
  if frameTimes.isConstant:
    perTick = frameTimes.frameRate / ticksPerSecond
    position = f"round((PTS-{first})*{perTick.numerator}/{perTick.denominator})"
    scale = frameRate / (frameTimes.frameRate * speed)
  else:
    position = f"(PTS-{first})"
    scale = frameRate / (ticksPerSecond * speed)
  offset = start * frameRate / speed
  shared = scale.denominator * offset.denominator
  slot = (f"max(0,ceil(({position}*{scale.numerator * offset.denominator}-{offset.numerator * scale.denominator})"
    f"/{shared}))")
  ticksPerSlot = ticksPerSecond / frameRate
  return [f"settb=expr=1/{ticksPerSecond}", f"setpts='round({slot}*{ticksPerSlot.numerator}/{ticksPerSlot.denominator})'"]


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


def burnInFilters(tools, timeline, size, shot, firstFrame):
  """Filters that write the shot number large and, under it, the timeline frame and its time."""
  large, small = burnInSizes(size)
  return [burnInLine(tools, "-" if shot is None else str(shot), burnInTop, large),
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


def burnInExtent(size, shotText, clock):
  """(width, height) of the frame's top left corner that the burn-in's two boxes reach into."""
  large, small = burnInSizes(size)
  widest = max(math.ceil(len(text) * fontSize * burnInAdvance) for text, fontSize in ((shotText, large), (clock, small)))
  return (burnInLeft + widest + burnInBorder,
    2 * burnInTop + large + math.ceil(small * burnInGlyphHeight) + burnInBorder)


def requireBurnInFits(timeline, profile, pieces):
  """Stops a preview too small to carry what is burned into it: a shot number or a clock that runs out of the
  frame would be a preview nobody can give notes against."""
  shotText = max(("-" if piece.shot is None else str(piece.shot) for piece in pieces), key=len)
  clock = clockText(timeline, pieces[-1].end - 1)
  fits = lambda width: all(needed <= side for needed, side in zip(
    burnInExtent(renderSize(timeline, dataclasses.replace(profile, width=width)), shotText, clock),
    renderSize(timeline, dataclasses.replace(profile, width=width))))
  if fits(profile.width):
    return
  wide = [width for width in range(smallestRenderWidth, timeline.width + 1, 2) if fits(width)]
  needed = burnInExtent(renderSize(timeline, profile), shotText, clock)
  raise ProjectError(f"a preview {profile.width} wide is too small for what is burned into it: the shot number "
    f"\"{shotText}\" and the line \"{clock}\" reach {needed[0]} pixels across and {needed[1]} down a frame of "
    f"{' by '.join(str(side) for side in renderSize(timeline, profile))}; "
    + (f"the smallest width that carries them is {wide[0]}" if wide else
    f"no preview of this timeline, which is {timeline.width} wide, carries them"))


def timescale(frameRate):
  return frameRate.numerator * (1 if frameRate.numerator >= 1000 else 1000)


def outputArguments(timeline, profile, frames, target):
  rate = timeline.frameRate
  return ["-map", "[v]", "-frames:v", str(frames), *encodings[profile.encoding][0], "-pix_fmt", "yuv420p", "-g",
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
  def __init__(self, context, timeline):
    self.context = context
    self.timeline = timeline
    self.tools = context.tools
    self.pathsReadWhole = set()

  @functools.cached_property
  def labelFontContent(self):
    return self.tools.cache.contentOf(self.tools.labelFont)[0]

  def start(self, piece):
    """The source time a piece's first frame shows."""
    entry = piece.entry
    return (self.context.requireFits(self.timeline, entry, entry.activeTake)
      + (piece.first - entry.start) * entry.speed / self.timeline.frameRate)

  def pieceKey(self, piece, profile):
    """The name a piece is kept under: the hash of everything that decides its pixels. It is worked out from the
    project's files alone; no media is touched."""
    timeline, size = self.timeline, renderSize(self.timeline, profile)
    # Every piece states the one whole colour description all of a render carries: pieces that stated another,
    # or left a part of it to their source, could not be joined into one stream.
    described = {"frames": piece.frames, "rate": formatTime(timeline.frameRate), "size": size,
      "colour": sourceColour.statedWhole(sourceColour.outputColour(*size)),
      "encoding": encodings[profile.encoding][0], "burnIn": {"shot": piece.shot, "firstFrame": piece.first,
        "font": self.labelFontContent} if profile.burnIn else None}
    if piece.entry is None:
      described["kind"] = "black"
    else:
      source = self.context.source(piece.entry.activeTake.source)
      described.update(kind="shot", source=source.measured.identity.sha256, stream=source.measured.video.stream,
        start=formatTime(self.start(piece)), speed=formatTime(piece.entry.speed))
    return keyOf({"piece": described}, self.tools)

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

  def checkedSource(self, piece, profile):
    """(library entry, path, frame times) of the clip a piece shows, checked against its log entry once per
    render; for a profile that reads whole, by its whole content."""
    name = piece.entry.activeTake.source
    source = self.context.source(name)
    path, frameTimes = self.context.verifiedSource(name)
    if profile.readWhole:
      self.requireWhole(path, source.measured.identity, name, logAgain)
    return source, path, frameTimes

  def pieceCommand(self, piece, profile):
    """(the ffmpeg arguments that make a piece in a given file, the check of that run's report)."""
    timeline, size = self.timeline, renderSize(self.timeline, profile)
    colour = sourceColour.outputColour(*size)
    burnIn = burnInFilters(self.tools, timeline, size, piece.shot, piece.first) if profile.burnIn else []
    ending = ["format=yuv420p", sourceColour.statedWhole(colour), *burnIn]
    if piece.entry is None:
      inputs = ["-f", "lavfi", "-i", f"color=c=black:s={size[0]}x{size[1]}:r={timeline.frameRate}"]
      graph = "[0:v]" + ",".join(ending) + "[v]"
      check = lambda report: None
    else:
      speed, start = piece.entry.speed, self.start(piece)
      source, path, frameTimes = self.checkedSource(piece, profile)
      video = source.measured.video
      wanted = [frameTimes.indexAt(start + k * speed / timeline.frameRate) for k in range(piece.frames)]
      seek = frameTimes.seekPoint(wanted[0])
      inputs = ["-copyts", *([] if seek is None else ["-ss", f"{float(seek):.6f}"]), "-i", path, "-an"]
      width, height, left, top = fittedBox(video, size)
      # tpad holds the clip's last frame for as long as the piece runs on at its end.
      graph = f"[0:{video.stream}]" + ",".join([*slotFilters(frameTimes, start, speed, timeline.frameRate),
        "tpad=stop=-1:stop_mode=clone", f"fps={timeline.frameRate}:start_time=0", "showinfo",
        sourceColour.stated(sourceColour.colourOf(self.tools, video)),
        f"scale={width}:{height}:{sourceColour.converting(colour)}", "setsar=1",
        f"pad={size[0]}:{size[1]}:{left}:{top}:black", *ending]) + "[v]"
      check = lambda report: checkShownFrames(report, frameTimes, wanted, piece)
    return (lambda partial: [*inputs, "-filter_complex", graph, *outputArguments(timeline, profile, piece.frames,
      partial)]), check

  def stretchPieces(self, first, end):
    if not 0 <= first < end:
      raise ProjectError(f"a stretch of the cut runs from a frame to a later one, got {first} to {end}")
    return visiblePieces(self.timeline, first, end)

  def rendered(self, pieces, profile):
    """([(piece, file)], how many of the pieces were made now, how many of those because the file the cache held
    for them failed its proof): the pieces' files, those the cache lacks made now, several at a time. Pieces with
    the same pixels are one file, made once. Every source is checked before the first piece is made."""
    keys = [self.pieceKey(piece, profile) for piece in pieces]
    commands = {key: self.pieceCommand(piece, profile) for key, piece in zip(keys, pieces)}
    folder = derivedFolder(self.context.folder, cacheFolderName, "pieces", profile.folderName)

    def makeOne(key):
      command, check = commands[key]

      def run(partial):
        # What a decoder says on the way to frames that are each proven by their logged checksum is no failure.
        _, report = self.tools.runFFmpeg(command(partial), reads=provenFrames)
        check(report)
      return keep(folder, key, ".mp4", run)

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
    for piece in pieces:
      if piece.entry is not None:
        self.checkedSource(piece, profile)
    sound, soundFailed = (None, False) if song is None else self.soundFile(pieces[0].first, pieces[-1].end, song,
      profile.readWhole)
    done = lambda made, groups, joinedNow, failed: {"piecesRendered": made, "groups": groups, "groupsJoined": joinedNow,
      "cacheFilesThatFailedTheirProof": failed + soundFailed, "hasSound": song is not None}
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
    self.joined([(Piece(pieces[group[0]].first, pieces[group[-1]].end, None), files[key])
      for group, key in zip(groups, groupKeys)], output, sound)
    return done(madeOfPieces[0], len(groups), sum(key in joinedNow for key in groupKeys), madeOfPieces[1] + len(failed))

  def songSample(self, frame, sampleRate):
    """The sample of the song, counted from its first, that plays as a frame of the timeline starts."""
    samples = self.timeline.songTimeOf(frame) * sampleRate
    return samples.numerator // samples.denominator

  def soundFilter(self, first, end, song):
    """An audio filter chain giving the song's sound for the stretch, silent where the song does not reach. Each
    frame starts on a whole sample of the song, rounded down, so a stretch rendered alone carries the samples the
    whole cut carries there."""
    sampleRate = song.measured.audio.sampleRate
    start, stop = (self.songSample(frame, sampleRate) for frame in (first, end))
    taken = (max(start, 0), min(stop, int(song.duration * sampleRate)))
    if taken[0] >= taken[1]:
      # Nothing of the song plays here; one sample of it, silenced, gives the silence the song's rate and channels.
      return f"asetpts=N/SR/TB,atrim=end_sample=1,volume=0,apad=whole_len={stop - start}"
    # Samples are numbered from the first one decoded, which is the song's time 0 whatever its start in the file.
    return (f"asetpts=N/SR/TB,atrim=start_sample={taken[0]}:end_sample={taken[1]},asetpts=N/SR/TB,"
      f"adelay=delays={max(-start, 0)}S:all=1,apad=whole_len={stop - start}")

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

  def soundKey(self, first, end, song):
    return keyOf({"sound": {"song": song.measured.identity.sha256, "stream": song.measured.audio.stream,
      "chain": self.soundFilter(first, end, song), "encoding": soundEncoding}}, self.tools)

  def soundFile(self, first, end, checkedSong, readWhole):
    """(the song's sound for a stretch as a file of the cache, whether the file the cache held failed its proof and
    was made again). The sound is encoded once: its name is the hash of everything that decides its samples.
    Encoding the sound of a whole song takes longer than joining the picture, and no edit of the shots changes
    it."""
    song, songPath = checkedSong
    stream, chain = song.measured.audio.stream, self.soundFilter(first, end, song)
    key = self.soundKey(first, end, song)
    folder = derivedFolder(self.context.folder, cacheFolderName, "sound", "whole" if readWhole else "seen")
    encode = lambda partial: self.tools.runFFmpeg(["-i", songPath, "-filter_complex", f"[0:{stream}]{chain}[a]",
      "-map", "[a]", *soundEncoding, "-y", partial])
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


def checkShownFrames(report, frameTimes, wanted, piece):
  """Raises unless each frame ffmpeg put out carries the checksum that the source frame which belongs there had
  when its clip was logged."""
  put = {count: checksum for _, count, _, checksum in sourceProbe.shownFrames(report)}
  if not put:
    raise MediaError(f"ffmpeg reported no frames for shot {piece.entry.shot}" + decoderComplaints(report))
  for k, index in enumerate(wanted):
    if put.get(k) != frameTimes.checksums[index]:
      raise MediaError(f"frame {piece.first + k} of the cut (shot {piece.entry.shot}) should show source frame "
        f"{index}, and ffmpeg put out another picture there" + decoderComplaints(report))


def usedByTimelines(context):
  """{folder of the cache: the keys of its files that a render of a whole timeline of the project, as the
  timelines stand, is joined from}, for every folder the cache has; a folder's name says how its files were
  made. A shot that cannot be rendered as it stands has no piece, and a cut that holds one no groups."""
  folders = {}
  for kind in cacheKinds:
    holder = derivedFolder(context.folder, cacheFolderName, kind)
    folders[kind] = [(os.path.join(holder, name), Profile.ofFolder(name)) for name in sorted(os.listdir(holder))
      if os.path.isdir(os.path.join(holder, name))]
  used = {folder: set() for found in folders.values() for folder, _ in found}
  song = context.song()
  for name in timelineNames(context.folder):
    timeline = loadTimeline(context.folder, name)
    if timeline.length == 0:
      continue
    renderer = CutRenderer(context, timeline)
    pieces = renderer.stretchPieces(0, timeline.length)
    fits = lambda profile: profile is not None and (profile.width is None or isRenderWidth(timeline, profile.width))
    for folder, profile in folders["pieces"]:
      for piece in pieces if fits(profile) else ():
        with contextlib.suppress(ProjectError):
          used[folder].add(renderer.pieceKey(piece, profile))
    for folder, profile in folders["groups"]:
      if fits(profile) and len(pieces) >= smallestGroupedCut:
        with contextlib.suppress(ProjectError):
          used[folder].update(renderer.groupKeys(pieces, profile)[1])
    for folder, _ in folders["sound"] if song is not None else ():
      used[folder].add(renderer.soundKey(0, timeline.length, song))
  return used


def pruneCache(context):
  """Removes from the project's render cache every file that no render of a whole timeline, as the timelines
  stand, is joined from, and returns what went and what stayed. The caller holds the derived lock alone."""
  kinds = {"removed": [0, 0], "kept": [0, 0]}
  # A file that lies beside the folders, as an older layout of the cache kept its pieces, is used by nothing.
  holders = {os.path.join(context.folder, cacheFolderName, kind): set() for kind in cacheKinds}
  for folder, keys in {**usedByTimelines(context), **holders}.items():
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
  return {f"{kind}{what}": count for kind, counts in kinds.items() for what, count in zip(("Files", "Bytes"), counts)}
