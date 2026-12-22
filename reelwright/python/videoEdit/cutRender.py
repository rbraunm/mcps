"""The compiler from a timeline to ffmpeg, and the renders it makes.

A stretch of the cut is rendered as pieces: each piece is the frames over which one shot (or nothing) is what shows,
made by one ffmpeg command and kept in the project's cache under a key that is the hash of everything that decides
its pixels: the source's content hash and whether the source was read whole for it, where in the source it starts,
speed, frame count, rate, size, colour, encoding, anything burned in and the font it is drawn with, this compiler's
version and ffmpeg's version. A piece whose key is in the cache is not rendered again; an edit changes the keys of
the pieces it touches and no others. The cut is the pieces joined without re-encoding, with the song laid under
them.

Which source frame shows on each frame of a piece is checked on every render: ffmpeg reports a checksum of every
frame it decodes and of every frame it puts out, and each frame put out must carry the checksum of the source frame
the timeline's rule names (the frame on screen at in + k * speed / frameRate)."""
import dataclasses
import functools
import hashlib
import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from videoEdit import mediaCache, songMap, sourceColour, sourceProbe
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, derivedFolder, unfinished
from videoEdit.sourceFrames import displaySize
from videoEdit.sourceLibrary import logAgain, requireAsLogged

compilerVersion = 3
# Pieces rendered at once: the encoder of a piece at final quality keeps every core busy by itself, and a draft's
# does not.
parallelRenders = 4
parallelDraftRenders = 8
finalEncoding = ("-c:v", "libx264", "-preset", "medium", "-crf", "16")
draftEncoding = ("-c:v", "libx264", "-preset", "veryfast", "-crf", "24")
soundEncoding = ("-c:a", "aac", "-b:a", "256k")
# How many frames later than on screen x264, as set here, may put a frame into the file.
reorderedFrames = 2
shownFrame = re.compile(
  r"\[Parsed_showinfo_([0-9]+) @ [^\]]+\] \[info\] n:\s*([0-9]+) pts:\s*(-?[0-9]+) .*? checksum:([0-9A-F]+) ")


@dataclasses.dataclass(frozen=True)
class Profile:
  """How a render is made: its width (None for the timeline's own size), whether shot numbers and timecode are
  burned in, and the video encoding."""
  width: int | None
  burnIn: bool
  encoding: tuple


@dataclasses.dataclass(frozen=True, eq=False)
class Piece:
  """Frames first to end - 1 of the timeline, over which entry (None for nothing) is what shows."""
  first: int
  end: int
  entry: object

  @property
  def frames(self):
    return self.end - self.first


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


def renderSize(timeline, profile):
  if profile.width is None:
    return timeline.width, timeline.height
  if not 64 <= profile.width <= timeline.width or profile.width % 2:
    raise ProjectError(f"a render's width is even, from 64 to the timeline's {timeline.width}, got {profile.width}")
  return profile.width, 2 * round(Fraction(timeline.height * profile.width, 2 * timeline.width))


def fittedBox(video, size):
  """(width, height, left, top) of a source's picture scaled to fit inside a frame, keeping its shape, centred, on
  even numbers so that it sits on the colour grid of the frame."""
  displayWidth, displayHeight = displaySize(video)
  scale = min(Fraction(size[0], displayWidth), Fraction(size[1], displayHeight))
  width, height = (min(limit, max(2, 2 * round(length * scale / 2))) for length, limit in
    ((displayWidth, size[0]), (displayHeight, size[1])))
  return width, height, (size[0] - width) // 4 * 2, (size[1] - height) // 4 * 2


def slotExpression(frameTimes, start, speed, frameRate):
  """A setpts expression that gives each source frame the timeline slot where it first shows, counted from the
  piece's first frame, in the stream's own time base. It works in whole numbers, so nothing rides on how a float
  rounds: a frame of a constant-rate clip is found from its timestamp and placed by its number."""
  base, first = frameTimes.timeBase, frameTimes.timestamps[0]
  if frameTimes.isConstant:
    perTick = frameTimes.frameRate * base
    position = f"round((PTS-{first})*{perTick.numerator}/{perTick.denominator})"
    scale = frameRate / (frameTimes.frameRate * speed)
  else:
    position = f"(PTS-{first})"
    scale = base * frameRate / speed
  offset = start * frameRate / speed
  shared = scale.denominator * offset.denominator
  slot = (f"max(0,ceil(({position}*{scale.numerator * offset.denominator}-{offset.numerator * scale.denominator})"
    f"/{shared}))")
  ticksPerSlot = 1 / (frameRate * base)
  return f"round({slot}*{ticksPerSlot.numerator}/{ticksPerSlot.denominator})"


def burnInFilters(tools, timeline, size, shot, firstFrame):
  """Filters that write the shot number large and, under it, the timeline frame and its time as m:ss.mmm. The time
  is worked out from the frame number in whole milliseconds."""
  rate = timeline.frameRate
  frame = f"(n+{firstFrame})"
  milliseconds = f"floor({frame}*{rate.denominator * 1000}/{rate.numerator})"
  clock = (f"f%{{eif:{frame}:d}} %{{eif:floor({milliseconds}/60000):d}}:%{{eif:mod(floor({milliseconds}/1000),60):d:2}}"
    f".%{{eif:mod({milliseconds},1000):d:3}}")
  large, small = burnInSizes(size)
  return [burnInLine(tools, "-" if shot is None else str(shot), 8, large), burnInLine(tools, clock, 16 + large, small)]


def burnInSizes(size):
  """(font size of the shot number, font size of the frame and time line) for a frame size."""
  return max(16, size[1] // 6), max(10, size[1] // 14)


def burnInLine(tools, text, top, fontSize):
  # Inside the quotes a colon still ends the option for ffmpeg, so each one is escaped.
  escaped = text.replace(":", chr(92) + ":")
  fontFile = tools.labelFont.replace("\\", "/").replace(":", "\\:")
  return (f"drawtext=fontfile='{fontFile}':fontcolor=white:box=1:boxcolor=black:boxborderw=4:text='{escaped}':x=8:"
    f"y={top}:fontsize={fontSize}")


def timescale(frameRate):
  return frameRate.numerator * (1 if frameRate.numerator >= 1000 else 1000)


def outputArguments(timeline, profile, frames, target):
  rate = timeline.frameRate
  return ["-map", "[v]", "-frames:v", str(frames), *profile.encoding, "-pix_fmt", "yuv420p", "-g",
    str(max(1, round(2 * rate))), "-video_track_timescale", str(timescale(rate)), "-y", target]


def listedPiece(path, frames, frameRate):
  """The lines of a concat list for one piece: its file and its length. The length is stated because ffmpeg would
  otherwise take it from the file's header, which may hold it rounded to the millisecond, and every later frame
  would sit that much off its time. For a quote in the name the quoting is closed, the quote escaped, and the
  quoting opened again."""
  microseconds = round(frames * 1000000 / frameRate)
  return ("file '" + path.replace("\\", "/").replace("'", "'\\''") + "'\n"
    + f"duration {microseconds // 1000000}.{microseconds % 1000000:06d}\n")


class CutRenderer:
  def __init__(self, context, timeline):
    self.context = context
    self.timeline = timeline
    self.tools = context.tools
    self.cache = derivedFolder(context.folder, "cache", "pieces")
    self.readWhole = set()

  @functools.cached_property
  def labelFontContent(self):
    return self.tools.cache.contentOf(self.tools.labelFont)[0]

  def sourceOf(self, piece, fullHash):
    """(library entry, path, frame times, source time on the piece's first frame) of a piece's active take. The
    clip is checked against its log entry once per render; with fullHash its whole content is read and hashed for
    that, whatever this machine remembers of the file."""
    entry = piece.entry
    take = entry.activeTake
    source = self.context.source(take.source)
    start = self.context.requireFits(self.timeline, entry, take)
    path, frameTimes = self.context.verifiedSource(take.source)
    if fullHash:
      self.requireWhole(path, source.measured.identity, take.source, logAgain)
    return source, path, frameTimes, start + (piece.first - entry.start) * entry.speed / self.timeline.frameRate

  def requireWhole(self, path, identity, what, remedy):
    """Reads a file whole, once per render, and stops unless it holds the content that was logged, whatever this
    machine remembers of the file."""
    if path in self.readWhole:
      return
    stamp = mediaCache.stampOf(path)
    sha256 = mediaCache.hashOf(path)
    if sha256 != identity.sha256:
      raise ProjectError(f"{path} does not hold what was logged as {what}: that had the SHA-256 {identity.sha256}, and "
        f"the file read whole for this render has {sha256}; {remedy}")
    if mediaCache.stampOf(path) != stamp:
      raise MediaError(f"{path} changed while it was being read")
    self.readWhole.add(path)

  def pieceFile(self, piece, profile, fullHash):
    """(cache file, the command that makes it in a given file or None when it is there, check of the command's
    report)."""
    timeline, size = self.timeline, renderSize(self.timeline, profile)
    # Every piece ends by stating the one matrix and range all of a render is in: pieces that named them
    # differently, or left them to ffmpeg, could not be joined into one stream.
    colour = sourceColour.outputColour(*size)
    described = {"frames": piece.frames, "rate": formatTime(timeline.frameRate), "size": size, "colour": colour,
      "encoding": profile.encoding,
      "burnIn": {"shot": piece.entry.shot if piece.entry else None, "firstFrame": piece.first,
        "font": self.labelFontContent} if profile.burnIn else None}
    burnIn = burnInFilters(self.tools, timeline, size, piece.entry.shot if piece.entry else None, piece.first) \
      if profile.burnIn else []
    if piece.entry is None:
      described["kind"] = "black"
      inputs = ["-f", "lavfi", "-i", f"color=c=black:s={size[0]}x{size[1]}:r={timeline.frameRate}"]
      graph = "[0:v]" + ",".join(["format=yuv420p", sourceColour.stated(colour), *burnIn]) + "[v]"
      check = None
    else:
      source, path, frameTimes, start = self.sourceOf(piece, fullHash)
      video, speed = source.measured.video, piece.entry.speed
      # A piece made while its source was read whole is kept apart from one made on this machine's memory of the
      # file, so a final render never takes a piece from a look that trusted a size and a modified time.
      described.update(kind="shot", source=source.measured.identity.sha256, readWhole=fullHash, stream=video.stream,
        start=formatTime(start), speed=formatTime(speed))
      wanted = [frameTimes.indexAt(start + k * speed / timeline.frameRate) for k in range(piece.frames)]
      seek = frameTimes.seekPoint(wanted[0])
      inputs = ["-copyts", *([] if seek is None else ["-ss", f"{float(seek):.6f}"]), "-i", path, "-an"]
      width, height, left, top = fittedBox(video, size)
      # tpad holds the clip's last frame for as long as the piece runs on at its end.
      graph = f"[0:{video.stream}]" + ",".join(["showinfo",
        f"setpts='{slotExpression(frameTimes, start, speed, timeline.frameRate)}'", "tpad=stop=-1:stop_mode=clone",
        f"fps={timeline.frameRate}:start_time=0", "showinfo",
        sourceColour.stated(sourceColour.colourOf(self.tools, video)),
        f"scale={width}:{height}:{sourceColour.converting(colour)}", "setsar=1",
        f"pad={size[0]}:{size[1]}:{left}:{top}:black", "format=yuv420p", sourceColour.stated(colour), *burnIn]) + "[v]"
      check = lambda report: checkShownFrames(report, frameTimes, wanted, piece)
    key = hashlib.sha256(json.dumps({"compiler": compilerVersion, "ffmpeg": self.tools.version, "piece": described},
      sort_keys=True).encode("ascii")).hexdigest()[:40]
    target = os.path.join(self.cache, f"{key}.mp4")
    if os.path.exists(target):
      return target, None, None
    command = lambda partial: [*inputs, "-filter_complex", graph,
      *outputArguments(timeline, profile, piece.frames, partial)]
    return target, command, check

  def stretchPieces(self, first, end):
    if not 0 <= first < end:
      raise ProjectError(f"a stretch of the cut runs from a frame to a later one, got {first} to {end}")
    return visiblePieces(self.timeline, first, end)

  def rendered(self, pieces, profile, fullHash=False):
    """([(piece, file)], how many of the pieces the cache lacked): the pieces' files, those the cache lacks made
    now, several at a time. Pieces with the same pixels are one file, made once."""
    planned = [self.pieceFile(piece, profile, fullHash) for piece in pieces]
    missing = {target: (command, check) for target, command, check in planned if command is not None}

    def make(target):
      command, check = missing[target]
      with unfinished(target) as partial:
        _, report = self.tools.runFFmpeg(command(partial), withReport=True)
        if check is not None:
          check(report)

    workers = parallelDraftRenders if profile.encoding == draftEncoding else parallelRenders
    with ThreadPoolExecutor(max_workers=workers) as pool:
      list(pool.map(make, missing))
    return ([(piece, target) for piece, (target, _, _) in zip(pieces, planned)],
      sum(command is not None for _, command, _ in planned))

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

  def soundFile(self, first, end, song, fullHash):
    """The song's sound for a stretch as a file of the cache, encoded once: its name is the hash of everything that
    decides its samples. Encoding the sound of a whole song takes longer than joining the picture, and no edit of
    the shots changes it."""
    songPath = self.context.roots.resolve(self.context.folder, song.file)
    requireAsLogged(self.tools, songPath, song.measured.identity, "the song", songMap.putBack)
    if fullHash:
      self.requireWhole(songPath, song.measured.identity, "the song", songMap.putBack)
    stream, chain = song.measured.audio.stream, self.soundFilter(first, end, song)
    key = hashlib.sha256(json.dumps({"compiler": compilerVersion, "ffmpeg": self.tools.version, "sound": {
      "song": song.measured.identity.sha256, "readWhole": fullHash, "stream": stream, "chain": chain,
      "encoding": soundEncoding}}, sort_keys=True).encode("ascii")).hexdigest()[:40]
    target = os.path.join(derivedFolder(self.context.folder, "cache", "sound"), f"{key}.m4a")
    if not os.path.exists(target):
      with unfinished(target) as partial:
        self.tools.runFFmpeg(["-i", songPath, "-filter_complex", f"[0:{stream}]{chain}[a]", "-map", "[a]",
          *soundEncoding, "-y", partial])
    return target

  def joined(self, rendered, output, withSound, fullHash=False):
    """Joins rendered pieces into one file without re-encoding them, the song under them when asked, and returns
    the file's frame times: as many frames as the pieces hold, each at its own time of the timeline's rate."""
    frames = sum(piece.frames for piece, _ in rendered)
    with tempfile.TemporaryDirectory() as listFolder, unfinished(output) as partial:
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
      song = self.context.song() if withSound else None
      if song is not None:
        arguments += ["-i", self.soundFile(rendered[0][0].first, rendered[-1][0].end, song, fullHash), "-map", "0:v",
          "-map", "1:a"]
      self.tools.runFFmpeg([*arguments, "-c", "copy", "-bsf:v",
        f"setts=pts=round(PTS/{ticks})*{ticks}:dts=(N-{reorderedFrames})*{ticks}", "-y", partial])
      frameTimes, packets = sourceProbe.renderedFrameTimes(self.tools, partial)
      if frameTimes.count != frames:
        raise MediaError(f"the joined pieces hold {frameTimes.count} frames where {frames} were rendered")
      frameTime = 1 / (self.timeline.frameRate * frameTimes.timeBase)
      for number, (shown, decoded) in enumerate(packets):
        if decoded != packets[0][1] + number * frameTime or decoded > shown:
          raise MediaError(f"packet {number} of the joined pieces is to be decoded at tick {decoded} and shown at "
            f"{shown}, where decoding times rise by {frameTime} from {packets[0][1]} and none is after its frame's time")
      for number, timestamp in enumerate(frameTimes.timestamps):
        time = (timestamp - frameTimes.timestamps[0]) * frameTimes.timeBase
        if time != number / self.timeline.frameRate:
          raise MediaError(f"frame {number} of the joined pieces is at {formatTime(time)} seconds where "
            f"{formatTime(number / self.timeline.frameRate)} is its time at {formatTime(self.timeline.frameRate)} frames "
            "a second")
    return frameTimes


def checkShownFrames(report, frameTimes, wanted, piece):
  """Raises unless each frame ffmpeg put out carries the checksum of the source frame that belongs there."""
  shown = [(int(number), int(count), int(timestamp), checksum)
    for number, count, timestamp, checksum in shownFrame.findall(report)]
  if not shown:
    raise MediaError(f"ffmpeg reported no frames for shot {piece.entry.shot}")
  sourceFilter, outputFilter = min(row[0] for row in shown), max(row[0] for row in shown)
  decoded = {timestamp: checksum for number, _, timestamp, checksum in shown if number == sourceFilter}
  put = {count: checksum for number, count, _, checksum in shown if number == outputFilter}
  for k, index in enumerate(wanted):
    timestamp = frameTimes.timestamps[index]
    if timestamp not in decoded or put.get(k) != decoded[timestamp]:
      raise MediaError(f"frame {piece.first + k} of the cut (shot {piece.entry.shot}) should show source frame "
        f"{index}, and ffmpeg put out another picture there")
