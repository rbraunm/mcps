"""Cuts as a viewer meets them, and the moments of a picture that an ear would want something at.

Of every change of picture: where the eye was likely to be and where it has to go, which way things went before and go
after and how fast, how far light and colour jump, whether both sides show one thing from nearly one place (a jump cut),
and, with two people on both sides, whether they have changed sides. Movement is taken over sideFrames frames on each
side, never from one."""
import math

import cv2
import numpy
from scipy import signal

from videoEdit.eyeFindings import directionOf, runs, smooth, surrounding
from videoEdit.eyeMeasures import alikeness, eyeSide, gridColumns, gridRows, thumbnailSize
from videoEdit.eyeThings import drawnTo, pullOf
from videoEdit.modelRunner import runner
from videoEdit.perceivedMedia import draftWidth, grey

sideFrames = 8
# Two pictures are of one thing from nearly one place where at least leastSame corners of one are found in the other by
# one similarity that changes the size by less than nearSize and the place by less than nearPlace percent of the width.
leastSame, nearSize, nearPlace = 25, 1.3, 25.0
# And as a whole the two look alike by this much: one place seen with another person before it is another shot.
nearLook = 0.65
# A movement slower than this, in percent of the width a second, has no way the eye would follow over a cut.
leastWay = 3.0


def movementOver(part, first, end):
  """(x, y) in percent of the width a frame of the way things go over some frames of measures, the camera's move in
  it, weighed towards what moves most."""
  if end <= first:
    return 0.0, 0.0
  there = part["believedGrid"][first:end] > 0.06
  # The mean over the frames first, held ones too: a figure drawn on every third frame goes a third as fast as its steps.
  x = ((part["moveXGrid"][first:end] + part["panX"][first:end, None, None]) * there).mean(0) * 100
  y = ((part["moveYGrid"][first:end] + part["panY"][first:end, None, None]) * there).mean(0) * 100
  weight = numpy.hypot(x, y) ** 2
  total = float(weight.sum())
  return (float((x * weight).sum() / total), float((y * weight).sum() / total)) if total > 1e-9 else (0.0, 0.0)


def movingOver(part, first, end):
  """[rows, columns] of how far each cell goes a frame, in percent of the width, over some frames."""
  if end <= first:
    return None
  return numpy.hypot(part["moveXGrid"][first:end], part["moveYGrid"][first:end]).mean(0) * 100


def sameFrom(one, other, width):
  """Whether two pictures show one thing from nearly one place: (corners found in both, the change of size, the
  change of place in percent of the width), or None where nothing is found in both."""
  finder = cv2.SIFT_create(1200)
  placesOne, signsOne = finder.detectAndCompute(one, None)
  placesOther, signsOther = finder.detectAndCompute(other, None)
  if signsOne is None or signsOther is None or min(len(signsOne), len(signsOther)) < leastSame:
    return None
  pairs = cv2.BFMatcher().knnMatch(signsOne, signsOther, k=2)
  good = [pair[0] for pair in pairs if len(pair) == 2 and pair[0].distance < 0.72 * pair[1].distance]
  if len(good) < leastSame:
    return None
  here = numpy.array([placesOne[match.queryIdx].pt for match in good])
  there = numpy.array([placesOther[match.trainIdx].pt for match in good])
  cv2.setRNGSeed(1)
  matrix, inside = cv2.estimateAffinePartial2D(here, there, method=cv2.RANSAC, ransacReprojThreshold=3.0)
  if matrix is None or int(inside.sum()) < leastSame:
    return None
  middle = numpy.array([one.shape[1] / 2, one.shape[0] / 2])
  moved = matrix[:, :2] @ middle + matrix[:, 2] - middle
  return int(inside.sum()), float(math.hypot(matrix[0, 0], matrix[1, 0])), 100 * float(numpy.hypot(*moved)) / width


def cutFrames(before, after):
  """The frames a cut is judged on: two before it and two after, inside their shots, clear of any mix."""
  return max(before.clearFirst, before.clearEnd - 3), min(after.clearEnd - 1, after.clearFirst + 2)


def cutsOf(subject, measures, shots, things=None, texts=None):
  """What each change from one shot to the next asks of a viewer. things: {frame: [Thing]}, which holds the frames of
  cutFrames; texts: [TextRun]."""
  size, found, rate = subject.scaled(eyeSide), [], float(subject.frameRate)
  pairs = list(zip(shots, shots[1:]))
  pictures = subject.pictures([frame for pair in pairs for frame in cutFrames(*pair)], size) if pairs else {}
  for before, after in pairs:
    last, first = cutFrames(before, after)
    out, into = measures.over(before.clearFirst, before.clearEnd), measures.over(after.clearFirst, after.clearEnd)
    ends = (max(1, len(out) - sideFrames), len(out)), (1, min(len(into), 1 + sideFrames))
    lines = lambda frame: [run.box for run in texts or () if run.first <= frame < run.end]
    pulls = [pullOf(pictures[frame], movingOver(part, *span), (things or {}).get(frame, ()), lines(frame))
      for frame, part, span in ((last, out, ends[0]), (first, into, ends[1]))]
    here, there = drawnTo(pulls[0])[:2], drawnTo(pulls[1])[:2]
    ways = movementOver(out, *ends[0]), movementOver(into, *ends[1])
    speeds = [math.hypot(*way) * rate for way in ways]
    colours = [numpy.array([part[name][place] for name in ("lightness", "green", "yellow")]) for part, place in ((out, -1), (into, 0))]
    same = sameFrom(grey(pictures[last]), grey(pictures[first]), size[0])
    whole = alikeness(*(cv2.resize(grey(pictures[frame]), thumbnailSize, interpolation=cv2.INTER_AREA).astype(numpy.float32) for frame in (last, first)))
    turn = None
    if min(speeds) > leastWay:
      along = sum(one * other for one, other in zip(*ways)) / (math.hypot(*ways[0]) * math.hypot(*ways[1]))
      turn = math.degrees(math.acos(max(-1.0, min(1.0, along))))
    found.append({"frame": after.first, "how": after.enters, "eyeFrom": here, "eyeTo": there, "ways": ways, "speeds": speeds, "turn": turn,
      "eyeGoes": math.hypot(there[0] - here[0], (there[1] - here[1]) * subject.size[1] / subject.size[0]),
      "lightJump": float(colours[1][0] - colours[0][0]), "colourJump": float(numpy.linalg.norm(colours[1] - colours[0])), "same": same,
      "jumpCut": same is not None and whole > nearLook and after.enters == "cut" and 1 / nearSize < same[1] < nearSize and same[2] < nearPlace,
      "looked": (last, first), "swapped": None if things is None else swappedSides(subject, last, first, things)})
  return found


def swappedSides(subject, last, first, things):
  """With two people on either side of a cut who can be told apart, (whether they have changed sides, by how much the
  one pairing is more alike than the other); None where that cannot be told."""
  pairs = []
  for frame in (last, first):
    people = sorted((one for one in things.get(frame, ()) if one.name == "person" and one.height > 20), key=lambda one: -one.height)[:2]
    if len(people) < 2 or abs(people[0].middle[0] - people[1].middle[0]) < 15:
      return None
    pairs.append(sorted(people, key=lambda one: one.middle[0]))
  size = subject.scaled(draftWidth)
  pictures, crops = subject.pictures([last, first], size), []
  for frame, people in zip((last, first), pairs):
    for one in people:
      left, top, right, bottom = (int(side * size[place % 2] / 100) for place, side in enumerate(one.box))
      crops.append(cv2.resize(pictures[frame][top:max(top + 2, bottom), left:max(left + 2, right)], (224, 336), interpolation=cv2.INTER_AREA))
  signs, _ = runner.run(subject.tools, "liken", pictures=crops, cells=False)
  straight = float(signs[0] @ signs[2] + signs[1] @ signs[3]) / 2
  crossed = float(signs[0] @ signs[3] + signs[1] @ signs[2]) / 2
  return None if abs(crossed - straight) < 0.08 else (crossed > straight, abs(crossed - straight))


def cutWords(cut):
  """A cut in a line of words."""
  parts = []
  if cut["eyeGoes"] >= 12:
    way = directionOf(cut["eyeTo"][0] - cut["eyeFrom"][0], cut["eyeTo"][1] - cut["eyeFrom"][1])
    parts.append(f"the eye likely has to go {cut['eyeGoes']:.0f}% of the width {way}")
  else:
    parts.append("the eye can stay about where it is")
  names = [f"{directionOf(*way)} at {speed:.0f}%/s" if speed > leastWay else "hardly" for way, speed in zip(cut["ways"], cut["speeds"])]
  turned = "" if cut["turn"] is None else " (turned round)" if cut["turn"] > 120 else " (the same way)" if cut["turn"] < 40 else ""
  parts.append(f"things go {names[0]} before and {names[1]} after{turned}")
  if abs(cut["lightJump"]) >= 8:
    parts.append(f"{'brighter' if cut['lightJump'] > 0 else 'darker'} by {abs(cut['lightJump']):.0f} of 100")
  if cut["colourJump"] >= 25 and abs(cut["lightJump"]) < 0.7 * cut["colourJump"]:
    parts.append(f"the colour jumps ({cut['colourJump']:.0f})")
  if cut["jumpCut"]:
    parts.append("both sides show one thing from nearly one place: a jump cut")
  if cut["swapped"] and cut["swapped"][0]:
    parts.append("the two people seem to have changed sides")
  return ", ".join(parts)


def activityOf(measures, shots):
  """How much goes on, frame by frame, in percent of the width a frame as the mean over the picture: the camera's move
  and what moves in it; 0 on the first frame of a shot, whose step is the cut."""
  own = numpy.hypot(measures["moveXGrid"] + measures["panX"][:, None, None], measures["moveYGrid"] + measures["panY"][:, None, None])
  rows, columns = numpy.mgrid[0:gridRows, 0:gridColumns]
  spread = float(numpy.hypot((columns + 0.5) / gridColumns - 0.5, ((rows + 0.5) / gridRows - 0.5) * 9 / 16).mean())
  activity = own.mean((1, 2)) + numpy.abs(measures["zoom"]) * spread + numpy.abs(numpy.radians(measures["roll"])) * spread
  for shot in shots:
    activity[shot.first - measures.first] = 0
  return activity * 100


def eventsOf(measures, shots, rate, texts=(), sudden=()):
  """[(frame, what, strength from 0 to 1)] of the moments of the picture that stand out: cuts, movement that comes to a
  head or stops short, sudden changes, flashes, text coming in; in order of time."""
  events = [(shot.first, "cut", 1.0) for shot in shots[1:]]
  activity = activityOf(measures, shots) * rate
  for shot in shots:
    inside = activity[shot.clearFirst - measures.first:shot.clearEnd - measures.first]
    if len(inside) < 10:
      continue
    # Over a few frames together, so that a figure drawn on every third frame is one movement.
    level = smooth(inside, 1.6)
    top = float(level.max())
    if top < 1.5:
      continue
    peaks, facts = signal.find_peaks(level, prominence=max(0.8, 0.35 * top), distance=max(4, int(rate / 4)))
    events += [(shot.clearFirst + int(place), "movement comes to a head", min(1.0, float(rise) / 15))
      for place, rise in zip(peaks, facts["prominences"])]
    padded = numpy.pad(level, 5, mode="edge")
    before = numpy.array([padded[place:place + 5].mean() for place in range(len(level))])
    after = numpy.array([padded[place + 6:place + 11].mean() for place in range(len(level))])
    drop = before - after
    stops = (before > max(2.0, 0.4 * top)) & (after < 0.3 * before) & (drop >= surrounding(drop, 5, 1.0))
    events += [(shot.clearFirst + int(place), "movement stops short", min(1.0, float(before[place]) / 15)) for place in numpy.flatnonzero(stops)]
  steps = numpy.diff(measures["lightness"], prepend=measures["lightness"][0])
  starts = {shot.first for shot in shots}
  for start, end in runs(numpy.abs(steps) > 9, bridge=6):
    top = start + int(numpy.abs(steps[start:end]).argmax())
    if measures.first + top not in starts:
      events.append((measures.first + top, "flash", min(1.0, float(numpy.abs(steps[start:end]).sum()) / 40)))
  events += [(change["frame"], "sudden change", min(1.0, change["strength"] / 30)) for change in sudden]
  events += [(run.first, "text comes in", 0.5) for run in texts if run.first > measures.first]
  return sorted(events)
