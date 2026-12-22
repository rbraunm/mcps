"""The compiler from a timeline to ffmpeg, and the renders it makes.

A stretch of the cut is rendered as pieces: each piece is the frames over which one shot (or nothing) is what shows,
made by one ffmpeg command and kept in the project's cache under a key that is the hash of everything that decides
its pixels: the source's content hash, where in the source it starts, speed, frame count, rate, size, encoding,
anything burned in, this compiler's version and ffmpeg's version. A piece whose key is in the cache is not rendered
again; an edit changes the keys of the pieces it touches and no others. The cut is the pieces joined without
re-encoding, with the song laid under them.

Which source frame shows on each frame of a piece is checked on every render: ffmpeg reports a checksum of every
frame it decodes and of every frame it puts out, and each frame put out must carry the checksum of the source frame
the timeline's rule names (the frame on screen at in + k * speed / frameRate)."""
import dataclasses
import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from videoEdit import sourceProbe
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, derivedFolder
from videoEdit.sourceFrames import displaySize
from videoEdit.sourceLibrary import requireAsLogged

compilerVersion = 1
parallelRenders = 4
finalEncoding = ("-c:v", "libx264", "-preset", "medium", "-crf", "16")
draftEncoding = ("-c:v", "libx264", "-preset", "veryfast", "-crf", "24")
soundEncoding = ("-c:a", "aac", "-b:a", "256k")
shownFrame = re.compile(r"\[Parsed_showinfo_(\d+) @ [^\]]+\] n:\s*(\d+) pts:\s*(-?\d+) .*? checksum:([0-9A-F]+) ")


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
  pieces = []
  for start, stop in zip(edges, edges[1:]):
    showing = None
    for track in reversed(timeline.tracks):
      covering = [entry for entry in track.entries if entry.start <= start < entry.end]
      if covering:
        showing = covering[0]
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


class CutRenderer:
  def __init__(self, context, timeline):
    self.context = context
    self.timeline = timeline
    self.tools = context.tools
    self.cache = derivedFolder(context.folder, "cache", "pieces")
    self.checkedSources = {}

  def sourceOf(self, piece, fullHash):
    """(library entry, path, source time on the piece's first frame) of a piece's active take; the clip is checked
    against its log entry once per render, by its whole content when fullHash is set."""
    entry = piece.entry
    take = entry.activeTake
    source = self.context.source(take.source)
    path = self.context.sourcePath(take.source)
    start = self.context.requireFits(self.timeline, entry, take)
    if take.source not in self.checkedSources:
      requireAsLogged(path, source.measured.identity, take.source)
      if fullHash and sourceProbe.hashOf(path) != source.measured.identity.sha256:
        raise ProjectError(f"{path} is not the file logged as {take.source}: its content has changed; log it again "
          "with replace")
      self.checkedSources[take.source] = True
    return source, path, start + (piece.first - entry.start) * entry.speed / self.timeline.frameRate

  def pieceFile(self, piece, profile, fullHash):
    """(cache file, command to make it or None when it is there, check of the command's report)."""
    timeline, size = self.timeline, renderSize(self.timeline, profile)
    described = {"frames": piece.frames, "rate": formatTime(timeline.frameRate), "size": size,
      "encoding": profile.encoding,
      "burnIn": {"shot": piece.entry.shot if piece.entry else None, "firstFrame": piece.first} if profile.burnIn else None}
    burnIn = burnInFilters(self.tools, timeline, size, piece.entry.shot if piece.entry else None, piece.first) \
      if profile.burnIn else []
    if piece.entry is None:
      described["kind"] = "black"
      inputs = ["-f", "lavfi", "-i", f"color=c=black:s={size[0]}x{size[1]}:r={timeline.frameRate}"]
      graph = "[0:v]" + ",".join(["format=yuv420p", *burnIn]) + "[v]"
      check = None
    else:
      source, path, start = self.sourceOf(piece, fullHash)
      speed = piece.entry.speed
      described.update(kind="shot", source=source.measured.identity.sha256, start=formatTime(start),
        speed=formatTime(speed))
      frameTimes = sourceProbe.frameTimesOf(self.tools, path)
      wanted = [frameTimes.indexAt(start + k * speed / timeline.frameRate) for k in range(piece.frames)]
      seek = frameTimes.seekPoint(wanted[0])
      inputs = ["-copyts", *([] if seek is None else ["-ss", f"{float(seek):.6f}"]), "-i", path, "-an"]
      width, height, left, top = fittedBox(source.measured.video, size)
      # tpad holds the clip's last frame for as long as the piece runs on at its end.
      graph = "[0:v]" + ",".join(["showinfo", f"setpts='{slotExpression(frameTimes, start, speed, timeline.frameRate)}'",
        "tpad=stop=-1:stop_mode=clone", f"fps={timeline.frameRate}:start_time=0", "showinfo",
        f"scale={width}:{height}", "setsar=1", f"pad={size[0]}:{size[1]}:{left}:{top}:black", "format=yuv420p",
        *burnIn]) + "[v]"
      check = lambda report: checkShownFrames(report, frameTimes, wanted, piece)
    key = hashlib.sha256(json.dumps({"compiler": compilerVersion, "ffmpeg": self.tools.version, "piece": described},
      sort_keys=True).encode("ascii")).hexdigest()[:40]
    target = os.path.join(self.cache, f"{key}.mp4")
    if os.path.exists(target):
      return target, None, None
    partial = os.path.join(self.cache, f"{key}.partial.mp4")
    command = ["-v", "info", "-nostats", *inputs, "-filter_complex", graph,
      *outputArguments(timeline, profile, piece.frames, partial)]
    return target, command, check

  def stretchPieces(self, first, end):
    if not 0 <= first < end:
      raise ProjectError(f"a stretch of the cut runs from a frame to a later one, got {first} to {end}")
    return visiblePieces(self.timeline, first, end)

  def rendered(self, pieces, profile, fullHash=False):
    """([(piece, file)], how many pieces had to be rendered): the pieces' files, those the cache lacks made now,
    several at a time."""
    planned = [self.pieceFile(piece, profile, fullHash) for piece in pieces]
    missing = {target: (command, check) for target, command, check in planned if command is not None}

    def make(target):
      command, check = missing[target]
      _, report = self.tools.runFFmpeg(command)
      if check is not None:
        check(report)
      os.replace(command[-1], target)

    with ThreadPoolExecutor(max_workers=parallelRenders) as pool:
      list(pool.map(make, missing))
    return [(piece, target) for piece, (target, _, _) in zip(pieces, planned)], len(missing)

  def soundFilter(self, first, end, song, sampleRate):
    """An audio filter chain giving exactly the song's sound for the stretch, silent where the song does not reach."""
    frameRate = self.timeline.frameRate
    wanted = int((end - first) * sampleRate / frameRate)
    start = int(self.timeline.songTimeOf(first) * sampleRate)
    songSamples = int(song.duration * sampleRate)
    taken = (max(start, 0), min(start + wanted, songSamples))
    if taken[0] >= taken[1]:
      return None, wanted
    return (f"atrim=start_sample={taken[0]}:end_sample={taken[1]},asetpts=N/SR/TB,"
      f"adelay=delays={max(-start, 0)}S:all=1,apad=whole_len={wanted},atrim=end_sample={wanted}"), wanted

  def joined(self, rendered, output, withSound):
    """Joins rendered pieces into one file without re-encoding them, the song under them when asked."""
    listing = f"{output}.pieces.txt"
    with open(listing, "w", encoding="utf-8", newline="\n") as listFile:
      for _, pieceFile in rendered:
        listFile.write(f"file '{pieceFile.replace(chr(92), '/')}'\n")
    first, end = rendered[0][0].first, rendered[-1][0].end
    arguments = ["-v", "error", "-f", "concat", "-safe", "0", "-i", listing]
    song = self.context.song() if withSound else None
    if song is None:
      arguments += ["-c", "copy"]
    else:
      songPath = self.context.roots.resolve(self.context.folder, song.file)
      requireAsLogged(songPath, song.measured.identity, "the song")
      sampleRate = song.measured.audio.sampleRate
      chain, wanted = self.soundFilter(first, end, song, sampleRate)
      if chain is None:
        arguments += ["-f", "lavfi", "-i", f"anullsrc=sample_rate={sampleRate}:channel_layout=stereo",
          "-filter_complex", f"[1:a]atrim=end_sample={wanted}[a]"]
      else:
        arguments += ["-i", songPath, "-filter_complex", f"[1:a:0]{chain}[a]"]
      arguments += ["-map", "0:v", "-map", "[a]", "-c:v", "copy", *soundEncoding]
    partial = f"{output}.partial.mp4"
    self.tools.runFFmpeg([*arguments, "-y", partial])
    os.remove(listing)
    frames = len(sourceProbe.frameTimesOf(self.tools, partial).timestamps)
    if frames != end - first:
      raise MediaError(f"the joined cut has {frames} frames where {end - first} were rendered")
    os.replace(partial, output)
    return output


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
