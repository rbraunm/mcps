"""Joins: a cut between two clips of which one was made to start on the picture the other ends on, as generated clips
are. The picture they share then plays twice, and the motion that dies down at the end of the one and starts up
again in the other hitches.

Alike. Two frames are the same picture when the mean distance of their brightness, comparedWidth pixels wide, is no
more than alikeLevels levels, each clip having been encoded apart, and no more than half of what the picture moves
by from frame to frame on the livelier side of the cut: on a picture that hardly moves, a small distance says
nothing. doubledAt counts how many of the later shot's first frames repeat the earlier shot's last picture so.

Dropping. The later shot starts on the first frame that is not doubled. The cut keeps its length (hold) with the
shot's frames where they were: it shows its clip from that frame on, and where the clip has nothing left for the
shot's end its speed is lowered by the little that lets it end on the frame it ended on. Or the shot loses the doubled
frames and everything after it on its track moves up (ripple), and the cut is that much shorter.

Easing. The motion of a clip is measured from each of its frames to the next: the mean length of the optical flow
(OpenCV's DIS), in pixels of the timeline's frame. Over the easing's frames either side of the cut the speed of each
shot is set frame by frame, as ordinary keyframes: the way the clip goes over those frames is the same, and it is
shared out so that the motion on screen comes from what it is outside them over their first third, stays at one
level, and goes over their last third to one amount at the cut, the mean of the two sides' levels. The step across
the cut, from the picture the earlier shot ends on to the later shot's first, is one of the later shot's, so where a
doubled frame was dropped the shot's start moves on by what that step needs. The earlier shot keeps its first and
last frames and the later one its last eased frame and all after it, so no clip runs out and the cut's length stays.
What a clip lost by slowing down is made up over the eased frames, so the longer they are the less the motion dips.
Where a clip stands still nothing can be made to move: an eighth of its mean motion is added to every step, which
holds the speeds within reason. A speed other than 1 repeats and skips a clip's frames, which would be a worse hitch
than the one mended: so easing has the frames between two of the clip's generated (inBetweens, motion unless told
otherwise)."""
import collections
import dataclasses
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import cv2
import numpy

from videoEdit import cutRender, keyframes
from videoEdit.cutLayers import Layers
from videoEdit.cutReview import cutTiles
from videoEdit.keyframes import Keyframe
from videoEdit.mediaTools import MediaError, ownRender
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder
from videoEdit.sourceFrames import clipOf, fittedSize, provenPixels, writePicture
from videoEdit.timelineEdits import trimShot

comparedWidth = 320
alikeLevels = 2.5
mostDoubled = 3
usualEase = 12
mostEased = 96
standingShare = 0.12
# A source time an easing sets is a whole number of this many parts of a second.
timeSteps = 100000
# From how many frames beyond the easing the motion outside it is taken.
outsideFrames = 4
shownEitherSide = 4
leastTile = 160
lengthKinds = ("hold", "ripple")


# A frame of a clip whose content is known never changes: the last few read in a server's life are kept.
keptFrames = collections.OrderedDict()
keptAtMost = 4096
keptLock = threading.Lock()


def greyFrames(context, name, frames):
  """{frame: its brightness, comparedWidth pixels wide} of proven frames of a logged clip."""
  content = context.source(name).measured.identity.sha256
  with keptLock:
    found = {frame: keptFrames[content, frame] for frame in frames if (content, frame) in keptFrames}
  missing = sorted(set(frames) - set(found))
  if missing:
    clip = clipOf(context.tools, context.roots, context.folder, name)
    for frame, pixels in provenPixels(context.tools, clip, missing, fittedSize(clip.video, min(comparedWidth, clip.video.width))):
      found[frame] = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
  with keptLock:
    for frame in missing:
      keptFrames[content, frame] = found[frame]
    while len(keptFrames) > keptAtMost:
      keptFrames.popitem(last=False)
  return found


def greyFrame(context, name, frame):
  return greyFrames(context, name, [frame])[frame]


def apart(first, second):
  """The mean distance of two pictures' brightness; pictures of other shapes are not alike."""
  return float(numpy.abs(first.astype(numpy.float32) - second).mean()) if first.shape == second.shape else 255.0


def cutBetween(timeline, shot):
  """(track, the shot that ends where a shot starts, the shot): a plain cut between two shots of clips."""
  track, entry = timeline.located(shot)
  earlier = next((other for other in track.entries if other.end == entry.start), None)
  if earlier is None or timeline.isSoundTrack(track):
    raise ProjectError(f"no shot of a picture track ends where shot {shot} starts, so there is no join there")
  return track, timeline.mine(track, earlier), entry


def isJoin(context, earlier, later):
  """Whether two shots that touch are both of clips, forwards, and cut together plainly."""
  clips = [entry.activeTake.source is not None and context.source(entry.activeTake.source).kind == "video"
    for entry in (earlier, later)]
  return all(clips) and later.transition is None and all(level > 0 for entry in (earlier, later)
    for level in keyframes.levelsOf(entry.speed))


def doubledAt(context, layers, earlier, later):
  """(how many of the later shot's first source frames repeat the earlier shot's last picture, how far, in levels,
  the first of them is from it, how far the picture moves from frame to frame on the livelier side)."""
  ending = layers.framesShown(earlier, max(earlier.start, earlier.end - 2), earlier.end)
  starting = list(dict.fromkeys(layers.framesShown(later, later.start, min(later.end, later.start + mostDoubled + 1))))
  names = (earlier.activeTake.source, later.activeTake.source)
  grey = lambda side, frame: greyFrame(context, names[side], frame)
  last = grey(0, ending[-1])
  usual = max(apart(grey(0, ending[0]), last), apart(grey(1, starting[0]), grey(1, starting[min(1, len(starting) - 1)])))
  limit, count = min(alikeLevels, usual / 2), 0
  distance = apart(last, grey(1, starting[0]))
  while count < len(starting) - 1 and count < mostDoubled and apart(last, grey(1, starting[count])) <= limit:
    count += 1
  return count, distance, usual


def doubledJoins(context, layers, timeline, first, end):
  """The cuts among frames first to end - 1 at which a picture plays twice, for a check: the shots, how many of the
  later shot's frames repeat the earlier one's last picture, and how alike they are."""
  joins = [(earlier, later) for track in timeline.tracks for earlier, later in zip(track.entries, track.entries[1:])
    if earlier.end == later.start and first <= later.start < end and layers.facts(earlier).problem is None
    and layers.facts(later).problem is None and isJoin(context, earlier, later)]
  def compared(join):
    try:
      return doubledAt(context, layers, *join)
    except (ProjectError, MediaError):
      # A clip that cannot be read is named under mediaProblems.
      return 0, 0.0, 0.0
  with ThreadPoolExecutor(max_workers=6) as pool:
    found = list(pool.map(compared, joins))
  return [{"cutFrame": later.start, "from": earlier.shot, "to": later.shot, "doubledFrames": count,
    "difference": round(distance, 2), "usualDifference": round(usual, 2)}
    for (earlier, later), (count, distance, usual) in zip(joins, found) if count]


def flowBetween(first, second):
  if first.shape != second.shape:
    raise ProjectError("two clips of different shapes have no motion from one to the other")
  flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM).calc(first, second, None)
  return float(numpy.hypot(flow[..., 0], flow[..., 1]).mean())


def onScreen(context, tiles, scale):
  """The motion into each rendered frame that tiles show, but the first, from the one before it, in pixels of the
  timeline's frame: what a viewer is shown, repeated, skipped and generated frames as they are."""
  clip, (width, height) = tiles[0].clip, tiles[0].size
  first = tiles[0].index
  if [tile.index for tile in tiles] != list(range(first, first + len(tiles))):
    raise ProjectError("the frames of a join's picture do not follow one another in what was rendered")
  output, _ = context.tools.runFFmpeg(["-i", clip.path, "-vf", f"trim=start_frame={first}:end_frame={first + len(tiles)}",
    "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"], reads=ownRender)
  grey = numpy.frombuffer(output, dtype=numpy.uint8).reshape(len(tiles), height, width)
  return [flowBetween(earlier, later) * scale for earlier, later in zip(grey, grey[1:])]


def speedKeyframes(values):
  """The keyframes of a speed that has the given value on each of a shot's frames: one where a run of one value
  starts and one where it ends."""
  if len(set(values)) == 1:
    return values[0]
  return [Keyframe(frame=frame, value=value, interpolation="linear", bezier=None) for frame, value in enumerate(values)
    if frame in (0, len(values) - 1) or values[frame - 1] != value or values[frame + 1] != value]


def shapes(steps, cutIsLast, hasOutside):
  """How much each of a side's steps takes of the motion outside the easing, of the side's own level and of the
  motion at the cut, [step, 3]: over the third next to the outside it comes from the first, over the third next to
  the cut it goes to the last."""
  place = (numpy.arange(steps) + 0.5) / steps
  place = place if cutIsLast else place[::-1]
  outside = numpy.clip(1 - 3 * place, 0, 1) if hasOutside else numpy.zeros(steps)
  atCut = numpy.clip(3 * place - 2, 0, 1)
  return numpy.stack([outside, 1 - outside - atCut, atCut], axis=1)


@dataclasses.dataclass
class Side:
  """One shot of a join as its easing sees it: its speeds, the shot's frames first to last the easing lies between, the
  source times it starts and ends on, how far the clip has moved by each of a row of source times, in how many steps
  the way between is gone, and the motion a step outside it, None where the easing reaches the shot's end."""
  entry: object
  speeds: list
  first: int
  last: int
  start: Fraction
  end: Fraction
  clock: object
  travelled: object
  steps: int
  outside: float | None

  @property
  def whole(self):
    return float(self.moved(float(self.end)) - self.moved(float(self.start)))

  def moved(self, time):
    return numpy.interp(time, self.clock, self.travelled)


def sideOf(context, layers, entry, frames, isEarlier, doubled):
  """The Side of a shot of a join. doubled is the later shot's source frame that shows the picture the earlier shot
  ends on: its easing starts from there, one step before the shot's own first frame, so that the step across the cut
  is one of those made even; None where no frame of it does, and it starts on the shot's first frame."""
  rate, length = layers.timeline.frameRate, entry.length
  first, last = (length - 1 - frames, length - 1) if isEarlier else (0, frames)
  frameTimes = context.verifiedSource(entry.activeTake.source)[1]
  low, high = max(0, first - outsideFrames if isEarlier else 0), min(length - 1, last if isEarlier else last + outsideFrames)
  times = dict(zip(range(low, high + 1), layers.times(entry, entry.start + low, entry.start + high + 1)))
  passed = [frameTimes.indexAt(times[low]), frameTimes.indexAt(times[high])]
  passed[0] = passed[0] if doubled is None else min(doubled, passed[0])
  if passed[0] == passed[1]:
    raise ProjectError(f"shot {entry.shot} shows one frame of its clip over the frames to be eased, so there is no motion "
      "to make even")
  grey = greyFrames(context, entry.activeTake.source, range(passed[0], passed[1] + 1))
  scale = layers.timeline.width / grey[passed[0]].shape[1]
  moves = numpy.array([flowBetween(grey[frame - 1], grey[frame]) * scale for frame in range(passed[0] + 1, passed[1] + 1)])
  travelled = numpy.concatenate([[0], numpy.cumsum(moves + standingShare * max(float(moves.mean()), 1e-3))])
  clock = numpy.array([float(frameTimes.timeOf(frame)) for frame in range(passed[0], passed[1] + 1)])
  # A shot's time lies between the starts of two frames; past the last frame looked at the clip goes on as it did.
  clock = numpy.append(clock, 2 * clock[-1] - clock[-2])
  travelled = numpy.append(travelled, 2 * travelled[-1] - travelled[-2])
  start = times[first] if doubled is None or isEarlier else frameTimes.timeOf(doubled)
  side = Side(entry, keyframes.valuesOver(entry.speed, 0, length), first, last, start, times[last], clock, travelled,
    last - first + (not isEarlier and doubled is not None), None)
  beyond = (low, first) if isEarlier else (last, high)
  if beyond[1] > beyond[0]:
    side.outside = float(side.moved(float(times[beyond[1]])) - side.moved(float(times[beyond[0]]))) / (beyond[1] - beyond[0])
  return side


def easedTimes(side, level, atCut, cutIsLast):
  """The source times after each of a side's steps but the last, which ends where it ended."""
  shares = shapes(side.steps, cutIsLast, side.outside is not None)
  wanted = numpy.maximum(shares @ [side.outside or 0.0, level, atCut], side.whole / side.steps / 20)
  reached = side.moved(float(side.start)) + numpy.cumsum(wanted) * side.whole / wanted.sum()
  return numpy.interp(reached[:-1], side.travelled, side.clock)


def ease(context, timeline, shot, frames, doubled):
  """Sets the speeds of the two shots of a join over a number of frames either side of the cut."""
  _, earlier, later = cutBetween(timeline, shot)
  if not 3 <= frames <= mostEased or frames >= min(earlier.length, later.length):
    raise ProjectError(f"a join is eased over 3 to {mostEased} frames either side, fewer than its shots have (shot "
      f"{earlier.shot} has {earlier.length}, shot {later.shot} {later.length}), got {frames}")
  layers, rate = Layers(context, timeline), timeline.frameRate
  sides = [sideOf(context, layers, earlier, frames, True, None), sideOf(context, layers, later, frames, False, doubled)]
  # Each side's own level follows from the way it has to go once the motion at the cut is known, which is the mean of
  # the two levels.
  atCut = sum(side.whole / side.steps for side in sides) / 2
  for _ in range(50):
    levels = []
    for side, cutIsLast in zip(sides, (True, False)):
      outside, own, cut = shapes(side.steps, cutIsLast, side.outside is not None).sum(axis=0)
      levels.append(max(0.0, (side.whole - (side.outside or 0.0) * outside - atCut * cut) / own))
    atCut = sum(levels) / 2
  for side, level, cutIsLast in zip(sides, levels, (True, False)):
    exact = lambda time: Fraction(round(time * timeSteps), timeSteps)
    between = [exact(time) for time in easedTimes(side, level, atCut, cutIsLast)]
    own = side.last - side.first
    times = [side.start, *between, side.end] if side.steps == own else [*between, side.end]
    if any(following <= time for time, following in zip(times, times[1:])):
      raise ProjectError(f"the clip of shot {side.entry.shot} hardly moves over the frames to be eased, so no speed makes its "
        "motion even; ease over other frames, or none")
    eased = [(following - time) * rate for time, following in zip(times, times[1:])]
    side.entry.activeTake.sourceIn += times[0] - layers.times(side.entry, side.entry.start + side.first,
      side.entry.start + side.first + 1)[0]
    side.entry.speed = speedKeyframes([*side.speeds[:side.first], *eased, *side.speeds[side.last:]])
  return timeline


def dropped(context, timeline, shot, count, length):
  """Starts the later shot of a join count source frames later: with the cut's length held, or with the shot that much
  shorter and what follows on its track moved up."""
  track, _, entry = cutBetween(timeline, shot)
  if entry.activeTake.synced:
    raise ProjectError(f"shot {shot} follows the song: which of its frames shows is decided by the song's place, so none "
      "can be dropped; roll the cut instead (trimShot)")
  layers = Layers(context, timeline)
  take, frameTimes = entry.activeTake, context.verifiedSource(entry.activeTake.source)[1]
  shown = layers.framesShown(entry, entry.start, entry.end)
  if length == "ripple":
    frames = sum(frame < shown[0] + count for frame in shown)
    return trimShot(timeline, shot, "start", frames, "ripple", "track")
  later = frameTimes.timeOf(shown[0] + count) - frameTimes.timeOf(shown[0])
  last = layers.times(entry, entry.end - 1, entry.end)[0]
  take.sourceIn += later
  if last + later >= frameTimes.duration:
    if keyframes.isKeyed(entry.speed) or entry.length < 2:
      raise ProjectError(f"shot {shot} shows its clip to the end at speeds of its own, so it has no frame to give for the "
        "one dropped; drop it with length ripple")
    entry.speed -= later * timeline.frameRate / (entry.length - 1)
  return timeline


def joined(context, timeline, shot, drop, length, easing, between="motion"):
  """The timeline with a join mended: the doubled frames dropped (drop: how many, None for as many as are found) and
  the speed eased over easing frames either side, none for 0, with the frames that then fall between two of the clip's
  shown as between says (inBetweens). Returns (the timeline, how many were dropped)."""
  if length not in lengthKinds:
    raise ProjectError(f"length says what happens to the cut's length and is one of {list(lengthKinds)}, got {length!r:.60}")
  _, earlier, later = cutBetween(timeline, shot)
  if not isJoin(context, earlier, later):
    raise ProjectError(f"the cut from shot {earlier.shot} to shot {later.shot} is no join: both show a clip, forwards, and "
      "meet in a plain cut, without a transition")
  if drop is not None and not 0 <= drop <= mostDoubled:
    raise ProjectError(f"drop is how many frames are dropped, 0 to {mostDoubled}, got {drop}")
  count = doubledAt(context, Layers(context, timeline), earlier, later)[0] if drop is None else drop
  if count:
    timeline = dropped(context, timeline, shot, count, length)
  if easing:
    doubled = Layers(context, timeline).framesShown(later, later.start, later.start + 1)[0] - 1 if count else None
    timeline = ease(context, timeline, shot, easing, doubled)
    for entry in cutBetween(timeline, shot)[1:]:
      entry.inBetweens = between
  return timeline, count


def leastShare(motion):
  """The least motion three frames in a row have between them, as a share of the mean of all: near 0 where the picture
  comes to a stand at the join, near 1 where the motion runs on."""
  together = numpy.convolve(motion, numpy.ones(3) / 3, mode="valid")
  return round(float(together.min() / numpy.mean(motion)), 3) if sum(motion) else 0.0


def joinPicture(context, name, before, after, shot, tileWidth):
  """The frames either side of a join, before and after it was mended, a row each, every frame labelled with how far
  the picture moves into it; and those motions over a longer stretch, with the least of them as a share of their mean."""
  if tileWidth < leastTile:
    raise ProjectError(f"a join's motion is measured on its tiles, which are {leastTile} pixels wide or more, got {tileWidth}")
  sides, tiles, cells = {}, [], []
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    for row, (what, timeline) in enumerate((("before", before), ("after", after))):
      _, earlier, later = cutBetween(timeline, shot)
      cut = later.start
      reach = min(usualEase, earlier.length - 1, later.length - 1)
      frames = list(range(cut - reach, cut + reach + 1))
      holder = os.path.join(folder, what)
      os.makedirs(holder)
      # The frame before the first is rendered too, for the motion into the first.
      rendered, _ = cutTiles(cutRender.CutRenderer(context, timeline), [frames[0] - 1, *frames] if frames[0] else frames,
        tileWidth, holder)
      frames = frames if frames[0] else frames[1:]
      moves = dict(zip(frames, onScreen(context, rendered, timeline.width / tileWidth)))
      sides[what] = {"cutFrame": cut, "firstFrame": frames[0], "motion": [round(moves[frame], 2) for frame in frames],
        "motionAtTheCut": round(moves[cut], 2), "leastMotionShare": leastShare(list(moves.values()))}
      shown = [frame for frame in frames if cut - shownEitherSide <= frame < cut + shownEitherSide]
      tiles += [dataclasses.replace(tile, labels=(*tile.labels, f"{what} moves {moves[frame]:.2f}")) for frame, tile in
        zip(frames, rendered[-len(frames):]) if frame in shown]
      cells += [(place, row) for place in range(len(shown))]
    picture = os.path.join(reviewFolder(context.folder, "cut", name), f"join{shot:04d}w{tileWidth}.png")
    writePicture(context.tools, tiles, cells, picture)
  return {"file": picture, **sides}
