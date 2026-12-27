"""Where a thing in the picture turns into another without a cut: a rope where a ribbon of light was, a face that melts
into another, a cliff that becomes a cloud. The fault generated footage has most, and what a mean difference between
frames does not see.

Frames remakeStep seconds apart are described place by place (a grid of patches of 14 pixels) by a model that says what
a thing is and how it is made up, little moved by light or by where it lies. The earlier description is carried along
the movement between the two (optical flow) and each patch of the later frame is held against the patch it came from
and those round it. What is left, 1 less the likeness, is small wherever a thing only moved, turned or was lit
otherwise, and large where it became something else. A thing uncovered by another that moves away is new as well and
shows here too. On drawn clips the usual patch differs by 0.01, and nine in ten by under 0.11."""
import cv2
import numpy
from scipy import ndimage

from videoEdit.eyeFindings import runs
from videoEdit.eyeMeasures import Follower
from videoEdit.modelRunner import models, runner
from videoEdit.perceivedMedia import grey

remakeRule = 1
remakeStep = 0.25
patchSide = 14
longSide = 518
# A patch counts by what it differs beyond three times its own usual difference and this.
leastRemade = 0.2
# The sum over a frame's patches from which a remake is told: clean drawn clips stayed under 0.5 on 45 of 48 steps.
tellFrom = 1.5


def lookedAt(subject):
  """The size the model sees a subject at: its longer side near longSide, both a whole number of patches."""
  shrink = longSide / max(subject.size)
  return tuple(max(5, round(side * shrink / patchSide)) * patchSide for side in subject.size)


def differences(subject, kept, shot):
  """(frames, [step, row, column] of how far each patch of a frame differs from what it was one step before)."""
  step = max(1, round(float(subject.frameRate) * remakeStep))
  frames = list(range(shot.clearFirst, shot.clearEnd, step))
  if len(frames) < 3:
    return frames, None
  size = lookedAt(subject)

  def make():
    pictures = subject.pictures(frames, size)
    _, places = runner.run(subject.tools, "liken", pictures=[pictures[frame] for frame in frames], cells=True)
    follower, found = Follower(size), []
    rows, columns = numpy.mgrid[0:places.shape[1], 0:places.shape[2]]
    for earlier, later, before, now in zip(frames, frames[1:], places, places[1:]):
      back, _ = follower.between(grey(pictures[earlier]), grey(pictures[later]))
      moved = cv2.resize(back, (places.shape[2], places.shape[1]), interpolation=cv2.INTER_AREA) / patchSide
      before, now = before.astype(numpy.float32), now.astype(numpy.float32)
      best = numpy.full(rows.shape, -1.0, numpy.float32)
      for down in (-1, 0, 1):
        for aside in (-1, 0, 1):
          fromRow = numpy.clip(numpy.round(rows + moved[..., 1] + down), 0, rows.shape[0] - 1).astype(int)
          fromColumn = numpy.clip(numpy.round(columns + moved[..., 0] + aside), 0, rows.shape[1] - 1).astype(int)
          best = numpy.maximum(best, (before[fromRow, fromColumn] * now).sum(-1))
      found.append(1 - best)
    return {"differences": numpy.array(found, dtype=numpy.float16)}, {}
  arrays, _ = kept.get("remakes", {"rule": remakeRule, "model": models["liken"]["revision"], "step": step, "from": frames[0] - shot.clearFirst,
    "size": list(size), **subject.keyOf(shot.clearFirst, frames[-1] + 1)}, make)
  return frames, arrays["differences"].astype(numpy.float32)


def remakesOf(subject, kept, shot, most=6):
  """What in a shot becomes something else, the strongest first: {"frame" and "before", the two frames between which it
  does, "until", the last frame of a remake that goes on, "box" in percent, "strength"}."""
  frames, apart = differences(subject, kept, shot)
  if apart is None:
    return []
  usual = numpy.median(apart, 0)
  beyond = numpy.maximum(0, apart - 3 * usual - leastRemade)
  strength = beyond.sum((1, 2))
  found = []
  for start, stop in runs(strength > tellFrom):
    top = start + int(strength[start:stop].argmax())
    labels, count = ndimage.label(beyond[top] > 0.05, structure=numpy.ones((3, 3)))
    sizes = ndimage.sum_labels(beyond[top], labels, range(1, count + 1))
    piece = labels == int(numpy.argmax(sizes)) + 1
    rows, columns = numpy.flatnonzero(piece.any(1)), numpy.flatnonzero(piece.any(0))
    found.append({"before": frames[start], "frame": frames[top + 1], "until": frames[stop], "strength": float(strength[start:stop].sum()),
      "box": (100 * columns[0] / piece.shape[1], 100 * rows[0] / piece.shape[0], 100 * (columns[-1] + 1) / piece.shape[1],
        100 * (rows[-1] + 1) / piece.shape[0])})
  return sorted(found, key=lambda one: -one["strength"])[:most]
