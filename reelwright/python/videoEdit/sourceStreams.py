"""The frames of a clip on their way into a render: which of them a stretch of a shot shows, the ffmpeg chain that
puts them on the stretch's frames, and the proof that each is the frame asked for.

A stream is described before it is made. Its key says what decides its frames (the clip's content, the source time on
every frame, how pictures between frames are generated, how the clip is cleaned or steadied), so that a piece can be
known without its media being touched. Its chain is written only for a run. ffmpeg reports a checksum of every frame of
the clip before anything is done to it, and each must be the checksum that frame had when the clip was logged; and it
reports one of every frame as it leaves, which the engine's own checksum of what arrives is held to (engine.py)."""
import bisect
import dataclasses
import math
import os
from fractions import Fraction
from types import SimpleNamespace

from videoEdit import compositor, keyframes, shotCleaning, shotStabilizing, shotTime, sourceColour, sourceProbe
from videoEdit.cutLayers import rounded, runsOf
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, decoderComplaints, pictureInput, provenFrames
from videoEdit.projectFiles import ProjectError

# Goes into the key of every stream, and up with anything here that changes a frame handed on.
streamRule = 1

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


def tableOver(variable, rows):
  """An expression that picks a value by where a variable lies: rows are (from, value) in rising order of from, a
  row's value holding from its own from up to the next row's, and the first row's below that too."""
  def among(low, high):
    if high - low == 1:
      return rows[low][1]
    middle = (low + high) // 2
    return f"if(lt({variable},{rows[middle][0]}),{among(low, middle)},{among(middle, high)})"
  return among(0, len(rows))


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


@dataclasses.dataclass(frozen=True)
class Proof:
  """What proves the frames one showinfo filter of a graph reports: the shot they belong to, the frame times of
  the source they are of, the source frame each reported frame has to be (None for a picture generated between two
  source frames, which no checksum of a source frame proves), the cut's frame on which the stretch starts, and what
  the frames are: those the shot shows frame by frame (shown), those handed to the generator of its pictures
  between frames (handed), or the pattern of the wipe the shot comes in by (pattern). A stabilized shot has two: the
  clip's frames handed to the stabilizer, each proven by its checksum (steadied), and the frames picked from what
  it puts out, which are moved pictures that no checksum proves and are held to their timestamps (steady). So has a
  shot whose clip is cleaned: the frames handed over (dirty), and those picked from the cleaned ones (cleaned); and
  a shot with generated pictures in a timeline that is shown at another speed: those picked from its own (generated)."""
  entry: object
  frameTimes: object
  wanted: list
  first: int
  role: str


def checkShownFrames(report, proofs):
  """Raises unless each frame every proven chain put out carries the checksum that the source frame which belongs
  there had when its clip was logged. The chains' showinfo filters stand in the graph in the order of the proofs. A
  picture generated between two source frames has no checksum to hold; it is only required to be there. Of the
  frames handed to a generator, those it took are proven."""
  put, stamped = {}, {}
  for number, count, timestamp, checksum in sourceProbe.shownFrames(report):
    put.setdefault(number, {})[count] = checksum
    stamped.setdefault(number, {})[count] = timestamp
  if len(put) < len(proofs):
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
        "generated": f"shot {proof.entry.shot} should pick from its frames with those generated between"}[proof.role]
      if k not in shown:
        # The generator is ended once the piece's last picture is made, and may not have taken the last frames
        # that were there for it.
        if proof.role == "handed" and k > 0:
          break
        raise MediaError(f"{what} a frame, and ffmpeg put out none there" + decoderComplaints(report))
      if proof.role in ("steady", "cleaned", "generated"):
        if stamps[k] != index:
          raise MediaError(f"{what} the frame stamped {index}, and ffmpeg picked the one stamped {stamps[k]}")
      elif index is not None and proof.frameTimes is not None and shown[k] != proof.frameTimes.checksums[index]:
        raise MediaError(f"{what} source frame {index}, and ffmpeg put out another picture there"
          + decoderComplaints(report))


def generatedFilters(layers, entry, frameTimes, first, end):
  """(the filters that turn a shot's source into the pictures it shows on the timeline's frames first to end - 1
  where pictures between source frames are generated, the source frames handed to the generator in the order
  they are handed, the source frame each frame of the piece has to be, None for a generated one). The source
  frames are given the place among the piece's frames at which the shot's time reaches them, a frame of the piece
  counting as one second, and the generator puts a picture out for every whole second: a copy of a source frame
  where one lies there, to the tick, and a picture made from the frames either side anywhere else."""
  rate, frames = layers.timeline.frameRate, end - first
  reached = layers.span(entry)
  times = layers.times(entry, reached[0], reached[1] + 1)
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


def timesKey(times):
  """Source times as a key holds them: the first, and how far each goes on from the one before."""
  return {"start": formatTime(times[0]), "steps": [[formatTime(step), end - first] for first, end, step in
    runsOf([later - earlier for earlier, later in zip(times, times[1:])], 0)]}


class SourceStream:
  """The frames of a shot's clip on the timeline's frames of a list, or its one frame for a still, or the still that is
  the pattern of a wipe: the format and colour they are handed on in, what decides them (key), and the run that makes
  them."""

  def __init__(self, renderer, entry, at, pattern=None):
    self.context, self.layers, self.entry, self.at = renderer.context, renderer.layers, entry, at
    self.name, self.isPattern = pattern or entry.activeTake.source, pattern is not None
    source = self.context.source(self.name)
    self.video, tools = source.measured.video, self.context.tools
    self.isStill = self.isPattern or source.kind == "still"
    self.cleans = [] if self.isPattern else shotCleaning.cleansOf(self.layers.looks(entry))
    self.isCleaned = shotCleaning.changesFrames(self.cleans)
    self.stored = shotCleaning.handedOn(tools, self.video) if self.isCleaned else (self.video.pixelFormat,
      sourceColour.colourOf(tools, self.video))
    self.pixelFormat = compositor.handedAs(tools, self.stored[0])
    # A format brought to R'G'B' is that at full range from then on.
    self.colour = ("gbr", "pc") if compositor.takenAsStored[self.pixelFormat][0] in (1, 3) else self.stored[1]
    self.frames = 1 if self.isStill else len(at)

  def times(self):
    return compositor.over(lambda first, end: self.layers.times(self.entry, first, end), self.at)

  @property
  def key(self):
    entry, layers = self.entry, self.layers
    described = {"rule": streamRule, "source": self.context.source(self.name).measured.identity.sha256,
      "stream": self.video.stream, "ffmpeg": self.context.tools.version, "handed": [self.pixelFormat, *self.colour]}
    if not self.isStill:
      described.update(rate=formatTime(layers.timeline.frameRate), times=timesKey(self.times()))
      if entry.inBetweens != "none":
        # The generator is handed the clip's frames by the shot's times and speeds over all it is shown on, so its
        # pictures follow from more than the times of these frames.
        reached = layers.span(entry)
        described.update(inBetweens=[generators[entry.inBetweens], generatorMargin, generatorSteps], generatedFrom={
          "place": min(self.at) - reached[0], "times": timesKey(layers.times(entry, reached[0], reached[1] + 1)),
          "speeds": [formatTime(keyframes.valueAt(entry.speed, frame - entry.start)) for frame in (reached[0], reached[1] - 1)]})
      if entry.stabilize is not None:
        described.update(stabilize=shotStabilizing.described(entry.stabilize))
    if self.isCleaned:
      described.update(cleaned=[shotCleaning.cleanRule, [clean.model_dump(mode="json", exclude={"deflicker"}) for clean in self.cleans]])
    return described

  def handing(self):
    """The filters that bring the frames to the format they are handed on in. The first holds everything before it to the
    format the clip is stored in: ffmpeg would else convert where it likes, before the frames are proven."""
    stored = [f"format={self.stored[0]}"]
    if self.pixelFormat == self.stored[0]:
      return stored
    return [*stored, sourceColour.stated(self.stored[1]), "scale=flags=accurate_rnd+full_chroma_int", f"format={self.pixelFormat}"]

  def chain(self):
    """(the clip's path, the time to seek to, the filters that put its frames on the list's, proven, before they are
    handed on, the proofs of the chain's showinfo filters)."""
    entry, layers, first = self.entry, self.layers, self.at[0]
    path, frameTimes = self.context.verifiedSource(self.name)
    source, rate = self.context.source(self.name), layers.timeline.frameRate
    cleaning = shotCleaning.cleaning(self.context.tools, self.video, self.cleans, "clean")[0] if self.isCleaned else []
    reach = shotCleaning.reachOf(self.cleans)
    # The clip's frames as the clip has them, from as many before a run as the cleaning looks back to as many after.
    around = lambda low, high: list(range(max(0, low - reach), min(frameTimes.count - 1, high + reach) + 1))
    if self.isStill:
      return path, None, ["showinfo", *cleaning], [Proof(entry, frameTimes, [0], first, "pattern" if self.isPattern else "shown")]
    decoded = [frameTimes.indexAt(time) for time in self.times()]
    ticks = Ticks.of(frameTimes, rate)
    if entry.stabilize is not None:
      # The clip's frames from the run's first on are handed to the stabilizer in the clip's order, each proven
      # before it is moved; the frames shown are picked from what comes out, by their timestamps.
      handed, shown = list(range(entry.stabilize.firstFrame, max(decoded) + 1)), sorted(set(decoded))
      placing, picked = slotFilters(ticks, decoded, rate), ticks.picked(handed, False)
      steadying = shotStabilizing.steadying(self.context, source, path, frameTimes, entry.stabilize)
      proofs = [Proof(entry, frameTimes, handed, first, "steadied"), Proof(entry, None, [ticks.timestamps[frame] for frame in shown],
        first, "steady")]
      placed = [*placing[:len(picked)], "showinfo", *placing[len(picked):]]
      filters, decoded = [*picked, "showinfo", *steadying, *placed], handed
      if self.isCleaned:
        dirty = around(handed[0], handed[-1])
        filters = [*ticks.picked(dirty, False), "showinfo", *cleaning, *picked, *steadying, *placed]
        proofs[0], decoded = Proof(entry, frameTimes, dirty, first, "dirty"), dirty
    elif entry.inBetweens == "none":
      placing = slotFilters(ticks, decoded, rate)
      proofs, filters = [Proof(entry, frameTimes, decoded, first, "shown")], [*placing, "showinfo"]
      if self.isCleaned:
        dirty, shown = around(min(decoded), max(decoded)), sorted(set(decoded))
        picked = ticks.picked(dirty, False)
        proofs = [Proof(entry, frameTimes, dirty, first, "dirty"), Proof(entry, None, [ticks.timestamps[frame] for frame in shown],
          first, "cleaned")]
        filters, decoded = [*picked, "showinfo", *cleaning, *placing[:len(picked)], "showinfo", *placing[len(picked):]], dirty
    else:
      low, end = min(self.at), max(self.at) + 1
      generating, decoded, wanted = generatedFilters(layers, entry, frameTimes, low, end)
      proofs = [Proof(entry, frameTimes, decoded, first, "handed"), Proof(entry, frameTimes, wanted, low, "shown")]
      filters = [*generating, "showinfo"]
      if list(self.at) != list(range(low, end)):
        # The timeline the shot is on is itself shown at another speed: its frames are picked from those of the run.
        ticks, places = Ticks.of(SimpleNamespace(timeBase=1 / rate, timestamps=range(end - low)), rate), [frame - low for frame in self.at]
        picked, placing = ticks.picked(sorted(set(places)), False), slotFilters(ticks, places, rate)
        filters += [f"trim=end_frame={end - low}", f"settb=expr={rate.denominator}/{rate.numerator}", "setpts=N",
          *placing[:len(picked)], "showinfo", *placing[len(picked):]]
        proofs.append(Proof(entry, None, [ticks.timestamps[place] for place in sorted(set(places))], first, "generated"))
      if self.isCleaned:
        # The generator then works on cleaned frames, which no checksum proves: they are proven before the cleaning.
        dirty = around(min(decoded), max(decoded))
        filters = [*Ticks.of(frameTimes, max(rate, generatorSteps)).picked(dirty, False), "showinfo", *cleaning, *filters]
        proofs = [Proof(entry, frameTimes, dirty, first, "dirty"), *(dataclasses.replace(proof, frameTimes=None) for proof in proofs)]
        decoded = dirty
    if min(decoded) < 0 or max(decoded) >= frameTimes.count:
      raise ProjectError(f"shot {entry.shot} would show frames {min(decoded)} to {max(decoded)} of its clip on frames "
        f"{first} to {self.at[-1]} of the cut, and the clip has frames 0 to {frameTimes.count - 1}")
    return path, frameTimes.seekPoint(min(decoded)), filters, proofs

  def made(self, folder, place):
    """(the arguments of the ffmpeg run up to where its raw frames go, how its report is judged, what proves it from
    that report). The chain is written into a file of the folder: one that picks many frames is longer than Windows
    allows a command line."""
    path, seek, filters, proofs = self.chain()
    written = os.path.join(folder, f"stream{place}.txt")
    with open(written, "w", encoding="utf-8", newline="\n") as graph:
      graph.write(f"[0:{self.video.stream}]" + ",".join([*filters, *self.handing(), "showinfo"]) + "[frames]")
    return (["-copyts", *pictureInput(path, seek), "-/filter_complex", written, "-map", "[frames]", "-an", "-frames:v",
      str(self.frames), "-fps_mode", "passthrough"], provenFrames, lambda report: checkShownFrames(report, proofs))
