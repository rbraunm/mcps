"""What the eye measures of a stretch come to, in things a viewer would name: where the picture is cut and how, what
the camera does and how evenly, on which frames there is a new drawing, what moves inside the picture and where, what
changes that no movement explains, and what the light does.

Every function takes EyeMeasures (eyeMeasures.measured) and returns plain values with frames of the subject. Moves are in
percent of the picture's width, sizes in percent, turns in degrees, speeds a second. The limits are stated here once,
with what they were set on: drawn pictures moved by known amounts, and generated and drawn clips."""
import dataclasses
import math

import cv2
import numpy
from scipy import ndimage

from videoEdit.eyeMeasures import alikeness, gridColumns, gridRows

# A cut: the picture's layout is another (its small copy correlates less than cutAlike with the frame before) and what
# is new is not to be had from the frame before by any movement.
cutAlike, cutUnexplained, cutOverSurrounding = 0.62, 2.5, 4.0
# A dissolve: every frame between two unlike pictures is a mix of them, to within this share of their difference.
dissolveLengths, dissolveMisfit = (6, 9, 12, 18, 24, 36, 48), 0.2
dipFrames = 8
smoothFrames = 3.0
# The least a camera does to be said to move: percent of the width a second, percent of size a second, degrees a second.
leastPan, leastZoom, leastRoll = 0.6, 0.5, 0.35
# And in all over the stretch it does it.
leastTravel, leastGrowth, leastTurn = 0.8, 0.8, 0.5
# A shake the eye notices: root mean square distance from the smooth path, in percent of the width (0.05 is a pixel of
# a frame 1920 wide), or in degrees.
leastShake, leastTremble = 0.08, 0.06
holdRatio = 3.0
evenShare = 0.75
evenHolds = 0.85
evenDrawings = 5
# A hitch is a break in a motion that is even over this many frames either side and at least this fast, in shares of the
# width a frame.
hitchReach, leastHitched = 5, 0.0008
moverReach = 6
# The least a region goes in all, in percent of the width added up over its cells: 8 cells that each go 2 percent.
leastWeight = 16.0
leastMove = 0.35
uncoveredLevels = 40.0


@dataclasses.dataclass
class Shot:
  """Frames first to end - 1 without a change of picture; enters is how it comes in: start, cut, dissolve, or a fade or
  dip through black or white; leaves is a fade it goes out by, or nothing. clearFirst to clearEnd - 1 are the frames on
  which it stands alone, no dissolve mixing another picture into it; name is the number answers call it by."""
  first: int
  end: int
  enters: str
  changeFrames: int = 0
  leaves: str = ""
  clearFirst: int = -1
  clearEnd: int = -1
  name: str = ""

  @property
  def frames(self):
    return self.end - self.first


def surrounding(values, reach, middle=0.5):
  """For every value, a quantile of the values within reach places of it, itself left out."""
  count = len(values)
  padded = numpy.concatenate([numpy.full(reach, numpy.nan), values, numpy.full(reach, numpy.nan)])
  windows = numpy.lib.stride_tricks.sliding_window_view(padded, 2 * reach + 1).copy()
  windows[:, reach] = numpy.nan
  found = numpy.zeros(count)
  filled = ~numpy.isnan(windows).all(1)
  found[filled] = numpy.nanquantile(windows[filled], middle, axis=1)
  return found


def dissolves(measures, cuts):
  """[(first mixed frame, frame after the last)] of the changes in which one picture goes over into another by every
  frame between being a mix of the two. The two pictures are taken as they stand at its ends."""
  small, first = measures["small"], measures.first
  count, found = len(small), []
  barrier = {cut - first for cut in cuts}
  for length in dissolveLengths:
    for start in range(0, count - length):
      if any(start < cut <= start + length for cut in barrier):
        continue
      one, other = small[start], small[start + length]
      apart = other - one
      size = float((apart ** 2).sum())
      if size < 30.0 * apart.size or (alikeness(one, other) > 0.75 and one.std() > 3 and other.std() > 3):
        continue
      between = small[start + 1:start + length] - one
      share = (between * apart).sum((1, 2)) / size
      left = numpy.sqrt(((between - share[:, None, None] * apart) ** 2).sum((1, 2)) / size)
      steps = numpy.diff(numpy.concatenate([[0.0], share, [1.0]]))
      # Even steps all the way: a mix that moves on by about as much every frame, and neither end standing still.
      if left.max() < dissolveMisfit and steps.min() > 0.25 / length and steps.max() < 3.0 / length:
        found.append((float(left.max()) / length, start + first, start + length + first))
  chosen = []
  for _, start, stop in sorted(found, key=lambda one: (-(one[2] - one[1]), one[0])):
    if all(stop <= taken[0] or start >= taken[1] for taken in chosen):
      chosen.append((start, stop))
  return sorted(chosen)


def shotsOf(measures):
  """The shots of a stretch, by its pictures alone."""
  alike, unexplained, raw = measures["layoutAlike"], measures["unexplained"], measures["rawChange"]
  around = surrounding(unexplained, 6)
  # A likeness of nothing at all is that of an empty picture to another: a fade's last step, unless it is a leap.
  leaps = (alike != 0) | (raw > 3 * surrounding(raw, 6))
  isCut = (alike < cutAlike) & leaps & ((unexplained > cutUnexplained) & (unexplained > cutOverSurrounding * around)
    | (alike < 0.3) & (raw > 4.0) & (measures["believed"] < 0.1))
  isCut[0] = False
  cuts = [int(place) + measures.first for place in numpy.flatnonzero(isCut)]
  changes = [(cut, cut, "cut") for cut in cuts]
  for start, stop in dissolves(measures, cuts):
    ends = [float(measures["small"][min(len(measures) - 1, place - measures.first)].std()) for place in (start, stop)]
    levels = [float(measures["lightness"][min(len(measures) - 1, place - measures.first)]) for place in (start, stop)]
    if min(ends) < 3:
      empty = "white" if levels[ends.index(min(ends))] > 60 else "black"
      kind = f"fade {'from' if ends[0] < ends[1] else 'to'} {empty}"
    else:
      kind = "dissolve"
    changes.append((start, stop, kind))
  fades = [change for change in changes if change[2].startswith("fade")]
  shots, begin, enters, length = [], measures.first, "start", 0
  for start, stop, kind in sorted(change for change in changes if change not in fades):
    middle = (start + stop) // 2
    if middle > begin:
      shots.append(Shot(begin, middle, enters, length))
      begin, enters, length = middle, kind, stop - start
  shots.append(Shot(begin, measures.end, enters, length))
  for start, stop, kind in fades:
    shot = next(shot for shot in shots if shot.first <= (start + stop) // 2 < shot.end)
    if kind.startswith("fade from"):
      shot.enters, shot.changeFrames = kind if shot.enters == "start" else f"{shot.enters}, then a {kind}", stop - start
    else:
      shot.leaves = f"{kind} over {stop - start} frames"
  shots = withoutDips(shots, measures)
  for shot, following in zip(shots, [*shots[1:], None]):
    mixed = lambda one: one.changeFrames // 2 + 1 if one is not None and one.enters.startswith(("dissolve", "dip")) else 0
    shot.clearFirst = min(shot.end - 1, shot.first + mixed(shot))
    shot.clearEnd = max(shot.clearFirst + 1, shot.end - mixed(following))
  return shots


def withoutDips(shots, measures):
  """The shots with every one of a few frames of nearly white or black between two others made the change it is."""
  level, kept, dip = measures["lightness"], [], None
  for shot in shots:
    here = float(level[shot.first - measures.first:shot.end - measures.first].mean())
    if kept and shot.frames <= dipFrames and shot is not shots[-1] and (here > 85 or here < 6):
      dip = dip or (shot.first, f"dip through {'white' if here > 50 else 'black'}")
      continue
    if dip:
      begun, kind = dip
      kept[-1].end = (begun + shot.first) // 2
      shot.first, shot.enters, shot.changeFrames, dip = kept[-1].end, kind, 2 * dipFrames, None
    kept.append(shot)
  return kept


def smooth(values, frames=smoothFrames):
  return ndimage.gaussian_filter1d(values, frames, axis=0, mode="nearest") if len(values) > 2 else values


def runs(flags, first=0, leastLength=1, bridge=0):
  """[(first, end)] of the runs of true flags, gaps of up to bridge places between two joined."""
  places = numpy.flatnonzero(flags)
  found = []
  for place in places:
    if found and place - found[-1][1] <= bridge:
      found[-1][1] = place + 1
    else:
      found.append([place, place + 1])
  return [(int(start) + first, int(stop) + first) for start, stop in found if stop - start >= leastLength]


def easingOf(speeds):
  """How a move goes by the speed on its frames: steady, or slow at one end or both."""
  if len(speeds) < 6:
    return "short"
  third = max(2, len(speeds) // 4)
  top = float(numpy.max(smooth(speeds, max(1.0, len(speeds) / 12))))
  begin, end = float(numpy.mean(speeds[:third])), float(numpy.mean(speeds[-third:]))
  slowStart, slowEnd = begin < 0.6 * top, end < 0.6 * top
  return {(False, False): "steady", (True, False): "speeding up", (False, True): "slowing down",
    (True, True): "easing in and out"}[(slowStart, slowEnd)]


def directionOf(x, y):
  """The way a move goes in words, y downwards."""
  if max(abs(x), abs(y)) == 0:
    return "nowhere"
  angle = math.degrees(math.atan2(y, x)) % 360
  return ("right", "down and right", "down", "down and left", "left", "up and left", "up", "up and right")[
    int((angle + 22.5) // 45) % 8]


def cameraOf(measures, shot, rate, hitches=()):
  """What the camera does over a shot: {"known": the share of what could be followed that agreed, "moves": [...],
  "shake": ..., "reversals": frames}. Each move has its kind (pan, zoom or roll), frames, how far, the speed, how it
  goes; total is the way the picture's content went, which is the other way than the camera's. hitches are the frames
  that hitchesOf found, which are left out of the shake."""
  part = measures.over(shot.clearFirst, shot.clearEnd)
  # The first frame's step is the change into the shot.
  count = len(part) - 1
  if count < 3:
    return {"known": None, "moves": [], "shake": None, "reversals": []}
  share, reach = part["cameraShare"][1:], part["cameraReach"][1:]
  known = share > 0.35
  if known.mean() < 0.5:
    return {"known": None, "moves": [], "shake": None, "reversals": []}
  hitched = [frame - shot.clearFirst - 1 for frame in hitches]
  steps = numpy.stack([part["panX"][1:] * 100, part["panY"][1:] * 100, part["zoom"][1:] * 100, part["roll"][1:]], 1)
  places = numpy.arange(count)
  for column in range(4):
    steps[~known, column] = numpy.interp(places[~known], places[known], steps[known, column])
  gentle = smooth(steps)
  moves, reversals = [], []

  def told(kind, speeds, leastSpeed, leastTotal, signed):
    """The moves of one kind: the runs on which it goes at least leastSpeed a second and adds up to leastTotal."""
    top = float(speeds.max(initial=0))
    going = runs(speeds > max(leastSpeed / rate, 0.12 * top), leastLength=4, bridge=4)
    for start, stop in [part for run in going for part in partedWhereItTurns(gentle[:, signed], *run)]:
      total = steps[start:stop, signed].sum(0)
      size = float(numpy.hypot(*total)) if kind == "pan" else float(abs(total))
      if size < leastTotal:
        continue
      way = speeds[start:stop]
      along = steps[start:stop, signed] * numpy.sign(total) if kind != "pan" else steps[start:stop, 0:2] @ (total / max(size, 1e-9))
      goes, uneven = steppedMove(along, size, shot.clearFirst + 1 + start)
      moves.append({"kind": kind, "first": shot.clearFirst + 1 + start, "last": shot.clearFirst + stop, "total": total, "size": size,
        "speed": size * rate / (stop - start), "topSpeed": float(way.max()) * rate, "goes": goes or easingOf(way), "uneven": uneven})
  pans = numpy.hypot(gentle[:, 0], gentle[:, 1])
  # A move that turns round is two: it is cut where its smoothed speed passes through nothing.
  told("pan", pans, leastPan, leastTravel, [0, 1])
  told("zoom", numpy.abs(gentle[:, 2]), leastZoom, leastGrowth, 2)
  told("roll", numpy.abs(gentle[:, 3]), leastRoll, leastTurn, 3)
  for earlier in moves:
    for later in moves:
      if earlier["kind"] == later["kind"] and earlier["last"] < later["first"] <= earlier["last"] + rate / 2:
        if float(numpy.dot(earlier["total"], later["total"])) < 0:
          reversals.append(later["first"])
  # A frame shown twice or left out is a hitch (hitchesOf), not a shake: the path is judged without it.
  even = steps.copy()
  for place in hitched:
    if 0 <= place < count:
      even[place] = numpy.median(steps[max(0, place - 5):place + 6], 0)
  lead = numpy.repeat(even[:3].mean(0)[None], 14, 0), numpy.repeat(even[-3:].mean(0)[None], 14, 0)
  path = numpy.cumsum(numpy.concatenate([lead[0], even, lead[1]]), 0)
  apart = (path - smooth(path, 4.0))[14:-14]
  # Where a move starts, stops or turns round the smooth path cuts the corner: that is no shake.
  corners = [edge - shot.clearFirst - 1 for move in moves for edge in (move["first"], move["last"])]
  apart = apart[[all(abs(place - corner) > 7 or corner <= 3 or corner >= count - 4 for corner in corners) for place in range(count)]]
  shake = None
  if len(apart) >= 12:
    sideways, turning = float(numpy.sqrt((apart[:, :2] ** 2).sum(1).mean())), float(numpy.sqrt((apart[:, 3] ** 2).mean()))
    if sideways > leastShake or turning > leastTremble:
      crossings = numpy.count_nonzero(numpy.diff(numpy.sign(apart[:, int(numpy.argmax(apart[:, :2].std(0)))])))
      shake = {"size": sideways, "turn": turning, "rate": crossings * rate / (2 * len(apart))}
  return {"known": float(numpy.median(share[known])), "reach": float(numpy.median(reach[known])), "moves": moves, "shake": shake,
    "reversals": sorted(set(reversals))}


def partedWhereItTurns(speeds, start, stop):
  """A run of a move cut where it turns round: where its speed along the way it mostly goes changes sign for good."""
  along = speeds[start:stop]
  if along.ndim == 2:
    _, _, axes = numpy.linalg.svd(along, full_matrices=False)
    along = along @ axes[0]
  way = numpy.sign(along)
  edges = [0, *(place for place in range(1, len(way)) if way[place] != way[place - 1]), len(way)]
  parts = []
  for begin, end in zip(edges, edges[1:]):
    if parts and (end - begin < 4 or way[begin] == way[parts[-1][0]]):
      parts[-1][1] = end
    else:
      parts.append([begin, end])
  return [(start + begin, start + end) for begin, end in parts]


def steppedMove(along, size, first):
  """(how a move that is drawn goes, None for one that glides; its unevenness). A move that is made on some frames alone,
  as on twos, is judged by its own steps; one that comes nearly all in one step is a snap, and one that then comes
  back a little went past its end."""
  busy = numpy.flatnonzero(numpy.abs(along) > 0.08 * numpy.abs(along).max())
  top = int(along.argmax())
  if along[top] >= 0.6 * size and len(busy) <= 6:
    back = -sum(float(along[place]) for place in busy if place > top and along[place] < 0)
    return f"a snap at frame {first + top}" + (f" that goes {back:.1f} too far and comes back" if back > 0.1 * along[top] else ""), 0.0
  return None, unevenness(along[busy] if len(busy) < 0.7 * len(along) else along)


def betweenDrawings(measures, shot, cadence, change):
  """For how many frames a sudden change stands before the same place changes as much again, None where it lasts: a drawing
  between two others, stretched, smeared or drawn back, that is on for two or three frames."""
  drawings = [*cadence.get("drawings", ()), shot.clearEnd]
  if change["frame"] not in drawings[:-1]:
    return None
  following = drawings[drawings.index(change["frame"]) + 1]
  if not 2 <= following - change["frame"] <= 3 or following >= shot.clearEnd:
    return None
  left, top, right, bottom = change["box"]
  place = numpy.s_[int(top * gridRows / 100):int(numpy.ceil(bottom * gridRows / 100)), int(left * gridColumns / 100):int(numpy.ceil(right * gridColumns / 100))]
  once, again = (float(measures["rawGrid"][frame - measures.first][place].mean()) for frame in (change["frame"], following))
  return following - change["frame"] if again >= 0.5 * once else None


def unevenness(steps):
  """How far a move's steps from frame to frame lie from even ones: the root mean square of what a smooth speed does not
  explain, as a share of the mean speed. An eye takes under 0.1 for smooth."""
  mean = float(numpy.abs(steps).mean())
  if len(steps) < 6 or mean < 1e-6:
    return 0.0
  return float(numpy.sqrt(numpy.mean((steps - smooth(steps, 2.0)) ** 2)) / mean)


def otsu(values):
  """The value that parts a list in two groups best, and how well it does: 1 for two groups without spread."""
  ordered = numpy.sort(values)
  total, count = ordered.sum(), len(ordered)
  below, best, at = 0.0, -1.0, 0
  for place in range(1, count):
    below += ordered[place - 1]
    low, high = below / place, (total - below) / (count - place)
    between = place * (count - place) * (high - low) ** 2
    if between > best:
      best, at = between, place
  spread = ((ordered - ordered.mean()) ** 2).sum() * count
  return (ordered[at - 1] + ordered[at]) / 2, float(best / spread) if spread > 0 else 0.0


def cadenceOf(measures, shot, laid=()):
  """On which frames of a shot there is a new picture. {"kind": "still" where nothing changes from first to last,
  "everyFrame", "steps" where new pictures and repeats of the one before are two kinds of frame, "changes" where a shot goes
  from one such cadence to another ("stretches"), or "uneven" where even pictures were spread over frames they do not fit, "varied" where each stands as long as it does, "every": how many
  frames a picture usually stands, "share": of how many steps that is so, "drawings": the frames with a new picture}.
  What is judged is what the camera's move leaves (a figure on threes over a background that pans on every frame),
  in the cells of the picture that change most; `whole` says the same of the whole picture, the camera's move and all.
  laid are (first, end, box in percent) of what changes there and is no new drawing: lettering, a draft's seams."""
  part = measures.over(shot.clearFirst, shot.clearEnd)
  if len(part) < 7:
    return {"kind": "tooShort", "whole": "tooShort"}
  grid = part["changeGrid"][1:].copy()
  rows, columns = grid.shape[1:]
  for first, end, box in laid:
    begin, stop = max(first, shot.clearFirst + 1), min(end, shot.clearEnd)
    if begin < stop:
      grid[begin - shot.clearFirst - 1:stop - shot.clearFirst - 1, max(0, int(box[1] * rows / 100) - 1):int(numpy.ceil(box[3] * rows / 100)) + 1,
        max(0, int(box[0] * columns / 100) - 1):int(numpy.ceil(box[2] * columns / 100)) + 1] = 0
  inside = grid.reshape(len(part) - 1, -1)
  busy = numpy.argsort(-inside.mean(0))[:max(12, inside.shape[1] // 12)]
  within = inside[:, busy].mean(1)
  whole = part["rawGrid"][1:].reshape(len(part) - 1, -1).mean(1)
  # Grain changes every cell alike: where the busiest cells change little more than the usual one, nothing is new.
  grain = float(numpy.median(inside.mean(0)))
  if within.mean() < 1.5 * grain and grain < 4 and float(numpy.quantile(within, 0.95)) < 2 * grain + 0.35:
    within = numpy.maximum(0, within - 2 * grain)
  return {**steppingOf(within, shot.clearFirst + 1), "whole": steppingOf(whole, shot.clearFirst + 1)}


def steppingOf(change, first):
  if float(numpy.quantile(change, 0.9)) < 0.35:
    return {"kind": "still", "every": None, "share": 1.0, "drawings": []}
  level = numpy.log(numpy.maximum(change, 0.02))
  parting, clear = otsu(level)
  new = level > parting
  high, low = float(numpy.median(change[new])), float(numpy.median(change[~new])) if (~new).any() else high
  held = (~new) & (change < high / holdRatio)
  if clear < 0.6 or high < holdRatio * max(low, 0.05) or held.sum() < 1:
    return {"kind": "everyFrame", "every": 1, "share": 1.0, "drawings": []}
  drawings = numpy.flatnonzero(~held)
  gaps = numpy.diff(drawings)
  if not len(gaps):
    return {"kind": "everyFrame", "every": 1, "share": 1.0, "drawings": []}
  every = int(numpy.bincount(gaps).argmax())
  share = float((gaps == every).mean())
  told = {"every": every, "share": share, "drawings": [int(place) + first for place in drawings], "gaps": numpy.bincount(gaps).tolist()}
  stretches = evenStretches(gaps, drawings, first)
  if len(stretches) > 1 and sum(one["frames"] for one in stretches) > evenShare * gaps.sum():
    return {**told, "kind": "changes", "stretches": stretches}
  if share >= evenShare or float((gaps != 1).mean()) <= 1 - evenShare:
    return {**told, "kind": "steps" if every > 1 else "everyFrame"}
  # Drawings that all stand a multiple of two frames, or of three, are drawn on twos or threes, some of them held.
  for count in sorted((2, 3), key=lambda one: -int((gaps == one).sum())):
    if (gaps % count == 0).mean() >= evenHolds:
      return {**told, "kind": "steps", "every": count, "share": float((gaps % count == 0).mean()), "holds": sorted({int(gap) for gap in gaps if gap > count and gap % count == 0})}
  if layers := layered(drawings):
    return {**told, "kind": "varied", "layers": layers}
  if period := resampled(drawings):
    return {**told, "kind": "uneven", "period": period}
  return {**told, "kind": "varied"}


def layered(drawings):
  """The two counts of frames on which the layers of a picture are drawn, such as twos and threes, None where there are no
  such two: every new picture then falls on the frames of the one or of the other."""
  for one, other in ((2, 3), (3, 4)):
    fits = max(float(((drawings % one == first) | (drawings % other == second)).mean()) for first in range(one) for second in range(other))
    if fits >= 0.92 and len(drawings) >= 12:
      return [one, other]
  return None


def resampled(drawings):
  """The frames between two pictures where they were even once and the clip was played at another speed since: new pictures
  then come after one count of frames and after one more, in turns that keep a rate no whole number of frames has. None
  where they do so for less than half of the time: what is drawn by hand stands as long as the drawing needs."""
  span, held = 8, numpy.zeros(len(drawings), dtype=bool)
  periods = []
  for start in range(len(drawings) - span + 1):
    part = drawings[start:start + span]
    gaps = numpy.diff(part)
    period, begin = numpy.polyfit(numpy.arange(span), part, 1)
    if gaps.max() - gaps.min() == 1 and abs(period - round(period)) > 0.12 and numpy.abs(part - begin - period * numpy.arange(span)).max() < 0.6:
      held[start:start + span] = True
      periods.append(float(period))
  return float(numpy.median(periods)) if held.mean() >= 0.5 else None


def evenStretches(gaps, drawings, first):
  """The stretches of a shot in each of which a picture stands one number of frames, but for one in five: [{"every",
  "first", "frames"}], of evenDrawings pictures at least, two that follow one another with the same number as one."""
  usual = ndimage.median_filter(gaps, size=evenDrawings, mode="nearest")
  edges = [0, *(int(place) + 1 for place in numpy.flatnonzero(numpy.diff(usual))), len(gaps)]
  found = []
  for start, stop in zip(edges, edges[1:]):
    here = gaps[start:stop]
    every = int(usual[start])
    if len(here) >= evenDrawings and (here == every).mean() >= 0.8:
      if found and found[-1]["every"] == every:
        found[-1]["frames"] += int(here.sum())
      else:
        found.append({"every": every, "first": int(drawings[start]) + first, "frames": int(here.sum())})
  return found


def hitchesOf(measures, shot, cadence):
  """Frames that break an even motion: {"doubled": frames that repeat the one before while everything round them moves,
  "missing": frames into which the motion goes twice as far as into those round them, "late": pairs of the one with
  the other}. Told only of a shot with a new picture on every frame, and only where the motion on the hitchReach frames
  either side is even: a figure that starts and stops, and drawings that are held, break nothing."""
  none = {"late": [], "doubled": [], "missing": []}
  part = measures.over(shot.clearFirst, shot.clearEnd)
  whole = cadence["whole"]
  if len(part) < 2 * hitchReach + 2 or whole == "tooShort" or whole["kind"] != "everyFrame" or whole["share"] < 0.9:
    return none
  cellwise = part["rawGrid"][1:].reshape(len(part) - 1, -1)
  raw = cellwise[:, numpy.argsort(-cellwise.mean(0))[:cellwise.shape[1] // 12]].mean(1)
  camera = numpy.hypot(part["panX"][1:], part["panY"][1:]) + numpy.abs(part["zoom"][1:]) * 0.3 + numpy.abs(numpy.radians(part["roll"][1:])) * 0.3
  moves = numpy.hypot(part["moveXGrid"][1:], part["moveYGrid"][1:]).reshape(len(raw), -1)
  inside = numpy.sort(moves, 1)[:, -max(6, moves.shape[1] // 40):].mean(1)
  isCamera = numpy.median(camera) > 0.5 * numpy.median(inside)
  # The grain over a still picture is no motion that could hitch.
  if cadence["kind"] == "still" and not isCamera:
    return none
  speed = camera if isCamera else inside
  doubled, leaps = set(), set()
  for place in range(len(speed)):
    near = [other for other in range(place - hitchReach, place + hitchReach + 1) if 0 <= other < len(speed) and other not in (place - 1, place, place + 1)]
    round_ = speed[near]
    usual = float(numpy.median(round_))
    if usual < leastHitched or float(((round_ > 0.65 * usual) & (round_ < 1.5 * usual)).mean()) < 0.85:
      continue
    if speed[place] < 0.15 * usual and raw[place] < 0.45 * numpy.median(raw[near]):
      doubled.add(place)
    elif 1.65 * usual < speed[place] < 2.6 * usual:
      leaps.add(place)
  late = {place for place in doubled if place + 1 in leaps}
  missing = {place for place in leaps if place - 1 not in doubled}
  name = lambda places: [place + shot.clearFirst + 1 for place in sorted(places)]
  return {"late": name(late), "doubled": name(doubled - late), "missing": name(missing)}


def cellBox(mask):
  """(left, top, right, bottom) in percent of the picture of the cells that are set."""
  rows, columns = numpy.flatnonzero(mask.any(1)), numpy.flatnonzero(mask.any(0))
  return (100 * columns[0] / gridColumns, 100 * rows[0] / gridRows, 100 * (columns[-1] + 1) / gridColumns, 100 * (rows[-1] + 1) / gridRows)


def placeOf(box):
  """A place in the picture in words, by the middle of a box in percent."""
  x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
  if box[2] - box[0] > 75 and box[3] - box[1] > 75:
    return "nearly all of the picture"
  across = "left" if x < 37 else "right" if x > 63 else "middle"
  down = "top" if y < 34 else "bottom" if y > 66 else "middle"
  return {("middle", "middle"): "the middle"}.get((down, across), f"the {down} {across}" if down != "middle" else f"the {across}")


def moversOf(measures, shot, rate, most=6):
  """What moves inside the picture, the camera's move taken off: regions of the grid that go somewhere together, the
  largest first, each with its frames, where it starts and ends, the way and distance what is in it went, and speed.
  Movement is added up over moverReach frames, so a figure drawn in steps is one movement and not many."""
  part = measures.over(shot.clearFirst, shot.clearEnd)
  if len(part) < 4:
    return []
  moveX, moveY = part["moveXGrid"].copy() * 100, part["moveYGrid"].copy() * 100
  moveX[0], moveY[0] = 0, 0
  doubtful = part["believedGrid"] < 0.06
  moveX[doubtful], moveY[doubtful] = 0, 0
  reach = numpy.ones(moverReach)
  gathered = [ndimage.convolve1d(plane, reach, axis=0, mode="constant") for plane in (moveX, moveY)]
  going = numpy.hypot(*gathered) > leastMove
  labels, count = ndimage.label(going, structure=numpy.ones((3, 3, 3)))
  found = []
  for number, place in enumerate(ndimage.find_objects(labels), 1):
    volume = labels[place] == number
    if volume.sum() < 12:
      continue
    if numpy.hypot(moveX[place], moveY[place])[volume].sum() < leastWeight:
      continue
    x, y = moveX[place] * volume, moveY[place] * volume
    area = volume.sum((1, 2))
    present = numpy.flatnonzero(area)
    # Weighed by how far each cell goes: the cells at its rim hold as much of the still ground as of the thing.
    size = numpy.hypot(x, y)
    perFrame = lambda plane: (plane * size).sum((1, 2)) / numpy.maximum(size.sum((1, 2)), 1e-9)
    wayX, wayY = perFrame(x), perFrame(y)
    first = place[0].start
    whole = lambda frame: numpy.pad(volume[frame], ((place[1].start, gridRows - place[1].stop), (place[2].start, gridColumns - place[2].stop)))
    path = numpy.hypot(wayX, wayY)
    speeds = smooth(path, 2.5) * rate
    net = float(numpy.hypot(wayX.sum(), wayY.sum()))
    # What stands still in the frame while the camera moves is laid over the picture, as a title is.
    camera = numpy.stack([part["panX"], part["panY"]], 1)[place[0]] * 100
    laidOver = float(numpy.hypot(*(camera[area > 0].sum(0) + [wayX.sum(), wayY.sum()]))) < 0.2 * net and net > 1
    found.append({"first": shot.clearFirst + first + int(present[0]), "last": shot.clearFirst + first + int(present[-1]),
      "weight": float((numpy.hypot(x, y)).sum()), "area": 100 * float(area[present].mean()) / (gridRows * gridColumns),
      "startsAt": cellBox(whole(present[0])), "endsAt": cellBox(whole(present[-1])), "over": cellBox(numpy.pad(volume.any(0),
        ((place[1].start, gridRows - place[1].stop), (place[2].start, gridColumns - place[2].stop)))),
      "toX": float(wayX.sum()), "toY": float(wayY.sum()), "net": net, "path": float(path.sum()), "topSpeed": float(speeds.max()),
      "topFrame": shot.clearFirst + first + int(speeds.argmax()), "goes": easingOf(speeds), "laidOver": laidOver})
  return sorted(found, key=lambda one: -one["weight"])[:most]


def suddenChanges(measures, shot, most=8):
  """Places where, from one frame to the next, something is there (or gone, or another) that no movement explains, the
  strongest first: {"frame", "box" of the largest place, "others": the boxes of more on that frame, "strength": levels
  times percent of the picture, "times": how many times what is usual round it}. Judged a cell at a time against the same cell within ten frames, so water, fire and grass that
  change all the time do not count and a thing that pops up does."""
  part = measures.over(shot.clearFirst, shot.clearEnd)
  if len(part) < 5:
    return []
  grid = part["unexplainedGrid"].copy()
  grid[0] = 0
  count = len(grid)
  usual = ndimage.percentile_filter(grid, 80, size=(21, 1, 1), mode="nearest")
  near = ndimage.maximum_filter(usual, size=(1, 3, 3), mode="nearest")
  # What a thing in motion uncovers was not to be seen before and is no change: a strip as wide as the step it took,
  # and the picture behind differs from the thing by uncoveredLevels at most, as a rule.
  steps = numpy.hypot(part["moveXGrid"], part["moveYGrid"]) + numpy.hypot(part["panX"], part["panY"])[:, None, None]
  uncovered = uncoveredLevels * numpy.minimum(1, 1.5 * ndimage.maximum_filter(steps, size=(1, 5, 5), mode="nearest") * gridColumns)
  beyond = numpy.maximum(0, grid - 2.5 * near - 1.5 - uncovered)
  strength = beyond.sum((1, 2)) * 100 / (gridRows * gridColumns)
  found, used = [], numpy.zeros(count, dtype=bool)
  for frame in numpy.argsort(-strength):
    if strength[frame] < 1.0 or len(found) == most:
      break
    if used[frame]:
      continue
    used[max(0, frame - 2):frame + 3] = True
    labels, number = ndimage.label(beyond[frame] > max(1.0, 0.15 * beyond[frame].max()), structure=numpy.ones((3, 3)))
    sizes = ndimage.sum_labels(beyond[frame], labels, range(1, number + 1)) * 100 / (gridRows * gridColumns)
    if sizes.max() < 1.0:
      continue
    piece = labels == int(sizes.argmax()) + 1
    others = [cellBox(labels == place + 1) for place in numpy.argsort(-sizes)[1:4] if sizes[place] > max(1.0, 0.25 * sizes.max())]
    found.append({"frame": shot.clearFirst + int(frame), "box": cellBox(piece), "others": others, "strength": float(strength[frame]),
      "times": float(grid[frame][piece].mean() / max(0.2, near[frame][piece].mean()))})
  return found


def lightOf(measures, shot, rate):
  """What the light and the colour do over a shot: from where to where, steps within one frame, and a pulse with its
  rate where the brightness goes up and down evenly."""
  part = measures.over(shot.clearFirst, shot.clearEnd)
  level, green, yellow = part["lightness"], part["green"], part["yellow"]
  edge = max(1, min(6, len(level) // 4))
  ends = [[float(values[:edge].mean()), float(values[-edge:].mean())] for values in (level, green, yellow)]
  steps = numpy.diff(level)
  usual = surrounding(numpy.abs(steps), 6, 0.8) if len(steps) > 3 else numpy.zeros(len(steps))
  jumps = [shot.clearFirst + 1 + int(place) for place in numpy.flatnonzero((numpy.abs(steps) > 5) & (numpy.abs(steps) > 3 * usual))]
  return {"lightness": ends[0], "green": ends[1], "yellow": ends[2], "jumps": jumps, "pulse": pulseIn(level, rate),
    "colourPulse": max((pulseIn(values, rate) for values in (green, yellow)), key=lambda one: one["size"] if one else 0),
    "least": float(level.min()), "most": float(level.max())}


def pulseIn(values, rate):
  """An even going up and down of a series: its rate a second and its size (half of top to bottom), None where there is
  none. The trend is taken off; the pulse has to hold most of what is left."""
  count = len(values)
  if count < 16:
    return None
  left = values - smooth(values, max(4.0, rate / 3))
  left = left[2:-2] - left[2:-2].mean()
  power = numpy.abs(numpy.fft.rfft(left * numpy.hanning(len(left)), 4 * len(left))) ** 2
  rates = numpy.fft.rfftfreq(4 * len(left), 1 / rate)
  among = rates >= max(1.0, 3 * rate / count)
  if power[among].sum() <= 0:
    return None
  top = int(numpy.argmax(numpy.where(among, power, 0)))
  near = numpy.abs(rates - rates[top]) <= 2.2 * rate / len(left)
  share = float(power[near & among].sum() / power[among].sum())
  size = float(numpy.sqrt(2) * left.std())
  halves = sorted(float(half.std()) for half in numpy.array_split(left, 2))
  if halves[0] < 0.4 * halves[1]:
    return None
  return {"rate": float(rates[top]), "size": size, "share": share} if share > 0.6 and size > 0.5 else None


def flashesOf(measures, shots, rate):
  """Stretches in which the light goes up and down fast enough to harm (as the guideline for the web counts it: more
  than three flashes a second, a flash being two opposite changes of a tenth of full light or more, the darker below
  0.8, over a quarter of the picture): [(first, last, flashes in the worst second)]. Judged on the mean light of each
  of the grid's cells, so a pattern finer than a cell is not seen."""
  light = ((measures["lightnessGrid"] + 16) / 116) ** 3
  count = len(light)
  flashing = numpy.zeros(count)
  base, way = light[0].copy(), numpy.zeros(light.shape[1:], dtype=int)
  for frame in range(1, count):
    rise = light[frame] - base
    turned = (numpy.abs(rise) >= 0.1) & (numpy.minimum(light[frame], base) < 0.8)
    up = numpy.sign(rise).astype(int)
    opposite = turned & (up != way)
    flashing[frame] = float(opposite.mean())
    way = numpy.where(turned, up, way)
    further = (up == way) | turned
    base = numpy.where(further, light[frame], base)
  turns = flashing >= 0.25
  window = int(round(rate))
  counts = numpy.convolve(turns, numpy.ones(window), "full")[:count] / 2
  return [(start, stop - 1, float(counts[start - measures.first:stop - measures.first].max()))
    for start, stop in runs(counts > 3, measures.first, bridge=window)]


def wobbleOf(measures, shot):
  """How much what should lie still swims: the median over the cells of the picture that stay in their place of the
  root mean square step they take from frame to frame, in percent of the width."""
  part = measures.over(shot.clearFirst, shot.clearEnd)
  if len(part) < 8:
    return None
  moveX, moveY, believed = part["moveXGrid"][1:] * 100, part["moveYGrid"][1:] * 100, part["believedGrid"][1:]
  held = (believed > 0.2).mean(0) > 0.8
  net = numpy.hypot(moveX.sum(0), moveY.sum(0))
  usual = numpy.sqrt((moveX ** 2 + moveY ** 2).mean(0))
  calm = held & (net < 1.0)
  return None if calm.sum() < 20 else {"size": float(numpy.median(usual[calm])), "cells": float(calm.mean()),
    "worst": cellBox(calm & (usual >= numpy.quantile(usual[calm], 0.9)))}
