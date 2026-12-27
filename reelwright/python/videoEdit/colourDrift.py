"""Drift: a clip whose colour, brightness or contrast slides away over its length, as generated clips do that start on
their style and leave it. One measure of a whole shot cannot mend that; a correction that changes along the clip can.

What is measured. Every frame of the clip is 16 by 9 tiles of mean colour (clipMeasures.py). The clip's start is the
mean of its first startFrames frames that the shot shows. On every frame each channel's straight line a * x + b that
takes the frame's tiles to the start's tiles is fitted, every tile against itself, with the tiles that do not agree
given ever less weight (Tukey's biweight, scale from the median distance): a figure that enters, a light in one part
of the picture or an arm that moves changes some tiles, and these are left out of the line; a drift of the picture
changes all. **A frame most of whose tiles agree on no line says nothing of a drift**: where fewer than agreeingShare
of them lie within agreeingLevels of the line, the picture itself has changed (a light that floods it, a camera that
has travelled on), the frame is left out, and the result names it.

The correction follows time robustly too. The lines' values at a dark and at a bright level are fitted, over the
shot's frames, by a curve of straight stretches between a few knots (one about every knotFrames frames, 2 to
mostKnots), again with the frames that do not agree given less weight, so that a flash of some frames bends nothing.
Being straight between a few knots, it cannot pulse. It is 0 change at the
start, and beyond the last frame that says something it stays as it was there.

What it is held against. The clip's own start, or, on top of that, a still or another shot: the start is then brought
to that picture by one line of its own, from the brightness alone (tone) or per channel (meanAndSpread), as
matchColour does, and that line is applied after the drift's on every knot.

What is written. A line a * x + b on a channel is the wheels' lift and gain: gain * (x + lift * (1 - x)) with gain = a
+ b and lift = b / (a + b), levels from 0 to 1. So a correction is keyframes of lift.red to gain.blue on the knots'
frames, linear between them, in the shot's own settings, to be read and changed like any."""
import math
import os
import tempfile
from fractions import Fraction

import cv2
import numpy

from videoEdit import clipMeasures, colourReview, shotColour
from videoEdit.colourFormulas import brightnessShares, channels, wheeled
from videoEdit.cutLayers import Layers, runsOf
from videoEdit.cutRender import CutRenderer, Graph, Profile, renderSize
from videoEdit.cutReview import checkerboard, frameLabel, ownPictures
from videoEdit.keyframes import Keyframe, valueAt
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder, unfinished
from videoEdit.sourceFrames import Tile, writePicture
from videoEdit.timelineEdits import changesBetween
from videoEdit.timelineModel import loadTimeline, neutralWheels

startFrames = 4
knotFrames = 24
mostKnots = 9
fewestFrames = 12
fewestTiles = 12
# The levels, 0 to 1, at which a line is held while it is followed over time.
heldLevels = numpy.array([0.15, 0.7])
steepest = 4.0
keptDigits = 10000
# How much a knot is drawn to the one before it, against what its frames say.
stiffness = 0.02
methods = ("tone", "meanAndSpread")
shownTiles = 5
agreeingShare, agreeingLevels = 0.5, 8 / 255
chartHeight = 360


def agreeing(apart):
  """Tukey's biweight of distances: 1 where one is small, 0 beyond 4.685 of their usual size."""
  usual = max(1.4826 * float(numpy.median(numpy.abs(apart))), 1e-4)
  return numpy.clip(1 - (apart / (4.685 * usual)) ** 2, 0, None) ** 2


def lineBetween(taken, wanted):
  """(a, b) of the line a * x + b that takes one row of levels to another, by those that agree on one."""
  weights = numpy.ones(len(taken))
  slope, offset = 1.0, float(numpy.median(wanted - taken))
  for _ in range(20):
    weights = agreeing(wanted - slope * taken - offset) + 1e-9
    total = weights.sum()
    middle, target = (weights * taken).sum() / total, (weights * wanted).sum() / total
    spread = (weights * (taken - middle) ** 2).sum() / total
    # Where the tiles hold next to one level they say nothing of a slope: it is drawn towards 1.
    slope = ((weights * (taken - middle) * (wanted - target)).sum() / total + 1e-4) / (spread + 1e-4)
    slope = min(max(slope, 1 / steepest), steepest)
    offset = target - slope * middle
  return slope, offset


def followed(values, knots, says):
  """Values [frame, what] along time as straight stretches between knots, by the frames that say something (says) and
  agree: [knot, what]. The first knot is held to no change."""
  frames = numpy.arange(len(values))
  shares = numpy.stack([numpy.interp(frames, knots, numpy.eye(len(knots))[place]) for place in range(1, len(knots))], axis=1)
  found = numpy.zeros((len(knots), values.shape[1]))
  # What keeps a knot whose frames all disagree near its neighbours: a little of the difference from the one before.
  steps = numpy.eye(len(knots) - 1) - numpy.eye(len(knots) - 1, k=-1)
  held = steps * math.sqrt(stiffness * len(values) / len(knots))
  for what in range(values.shape[1]):
    column, solved = values[:, what], numpy.zeros(len(knots) - 1)
    for step in range(30):
      apart = column - shares @ solved
      weights = says * (agreeing(apart) + 1e-6 if step else 1.0)
      rows = numpy.concatenate([shares * numpy.sqrt(weights)[:, None], held])
      solved = numpy.linalg.lstsq(rows, numpy.concatenate([column * numpy.sqrt(weights), numpy.zeros(len(held))]), rcond=None)[0]
    found[1:, what] = solved
  return found


def tilesIn(tiles, region, box):
  """Which of the tiles lie, by their middle, in a region of the timeline's frame; all for None. box is where the
  clip's fitted picture lies in the frame."""
  if region is None:
    return numpy.ones(tiles.shape[1:3], dtype=bool)
  width, height, left, top = box
  across = left + (numpy.arange(tiles.shape[2]) + 0.5) * width / tiles.shape[2]
  down = top + (numpy.arange(tiles.shape[1]) + 0.5) * height / tiles.shape[1]
  held = ((down >= region[1]) & (down < region[1] + region[3]))[:, None] & ((across >= region[0]) & (across < region[0] + region[2]))
  if held.sum() < fewestTiles:
    raise ProjectError(f"the region holds the middles of {int(held.sum())} of the picture's {tiles.shape[2]} by "
      f"{tiles.shape[1]} tiles, and a drift is measured on {fewestTiles} or more; name a larger one")
  return held


def driftOf(tiles, held):
  """(per frame of tiles [frame, row, column, 3] how far each channel at the two heldLevels has to be moved to be as at
  the start, [frame, channel * 2], whether each frame says something of a drift, the frames of the knots, that
  movement at each knot, the same shape)."""
  seen = tiles[:, held] / 255
  start = seen[:startFrames].mean(axis=0)
  needed, says = numpy.zeros((len(seen), 6)), numpy.zeros(len(seen), dtype=bool)
  for frame, levels in enumerate(seen):
    agree = numpy.ones(len(start), dtype=bool)
    for channel in range(3):
      slope, offset = lineBetween(levels[:, channel], start[:, channel])
      agree &= numpy.abs(slope * levels[:, channel] + offset - start[:, channel]) < agreeingLevels
      needed[frame, 2 * channel:2 * channel + 2] = slope * heldLevels + offset - heldLevels
    says[frame] = agree.mean() >= agreeingShare
  count = min(mostKnots, max(2, round((len(seen) - 1) / knotFrames) + 1))
  knots = numpy.round(numpy.linspace(0, len(seen) - 1, count)).astype(int)
  return needed, says, knots, followed(needed, knots, says)


def linesOf(movement):
  """[(a, b) for red, green and blue] of the movement at a knot."""
  lines = []
  for channel in range(3):
    low, high = heldLevels + movement[2 * channel:2 * channel + 2]
    slope = min(max((high - low) / (heldLevels[1] - heldLevels[0]), 1 / steepest), steepest)
    lines.append((slope, low - slope * heldLevels[0]))
  return lines


def amountOf(movement):
  """How far a clip has drifted at its worst, in levels: the largest movement of any knot, meaned over the channels and
  the two levels."""
  return 255 * float(numpy.abs(movement).mean(axis=1).max())


def driftAmount(tiles):
  """How far a whole clip drifts, in levels; 0 for one too short to say, or whose picture turns into another."""
  if len(tiles) < fewestFrames:
    return 0.0
  _, says, _, movement = driftOf(tiles, tilesIn(tiles, None, None))
  return amountOf(movement) if says[startFrames:].mean() >= agreeingShare else 0.0


def referenceLines(context, renderer, entry, frame, reference, toShot, region, toRegion, method):
  """[(a, b) for red, green and blue], levels 0 to 1, that take the shot's picture on its first frame to a logged
  still's or to another shot's."""
  target = colourReview.measured(context, renderer, entry, [frame], region, False)
  if toShot is not None:
    other = renderer.timeline.located(toShot)[1]
    colourReview.requirePicture(other)
    wanted = colourReview.measured(context, renderer, other, colourReview.spread(other, 5), toRegion, True)
  else:
    wanted = colourReview.stillLevels(context, reference, toRegion)
  if method == "tone":
    grey = lambda levels, weights: (numpy.repeat(levels @ brightnessShares, 3).reshape(-1, 3), weights)
    target, wanted = grey(*target), grey(*wanted)
  (means, spreads), (toMeans, toSpreads) = shotColour.statistics(*target), shotColour.statistics(*wanted)
  slopes = numpy.clip(numpy.where(spreads > 0, toSpreads / numpy.maximum(spreads, 1e-9), 1.0), 1 / steepest, steepest)
  return [(float(slope), float(to - slope * mean) / 255) for slope, mean, to in zip(slopes, means, toMeans)]


def wheelsOf(knots, movement, after):
  """The wheels whose keyframes carry out the lines at each knot and then the line `after` of each channel."""
  wheels, kept = neutralWheels(), lambda value: Fraction(round(value * keptDigits), keptDigits)
  for channel, name in enumerate(channels):
    lift, gain = [], []
    for knot, moved in zip(knots, movement):
      slope, offset = linesOf(moved)[channel]
      slope, offset = after[channel][0] * slope, after[channel][0] * offset + after[channel][1]
      whole = max(slope + offset, 1e-3)
      for keys, value in ((lift, min(max(offset / whole, -1), 1)), (gain, min(whole, 8))):
        keys.append(Keyframe(frame=int(knot), value=kept(value), interpolation="linear", bezier=None))
    for wheel, keys in (("lift", lift), ("gain", gain)):
      setattr(getattr(wheels, wheel), name, keys if len({key.value for key in keys}) > 1 else keys[0].value)
  return wheels


def measuredDrift(context, timeline, layers, shot, region):
  """(the shot, the tiles of the frames it shows, and what driftOf gives of them) of a shot of a clip."""
  track, entry = timeline.located(shot)
  if timeline.isSoundTrack(track) or entry.activeTake.source is None or context.source(entry.activeTake.source).kind != "video":
    raise ProjectError(f"shot {shot} shows no logged clip, so nothing in it can drift")
  if entry.length < fewestFrames:
    raise ProjectError(f"shot {shot} is {entry.length} frames long, and a drift is followed over {fewestFrames} or more")
  if region is not None and layers.isTransformed(entry):
    raise ProjectError(f"shot {shot} has a transform, so a region of the frame is not one part of its clip; measure it "
      "without a region")
  tiles = clipMeasures.tilesOf(context, entry.activeTake.source)[layers.framesShown(entry, entry.start, entry.end)]
  held = tilesIn(tiles, None if region is None else [float(number) for number in region], layers.shown(entry).box)
  return entry, tiles[:, held], *driftOf(tiles, held)


def corrected(levels, wheels, frame):
  """Levels [count, 3] through a correction's wheels on a frame of the shot."""
  numbers = [[float(valueAt(getattr(getattr(wheels, wheel), name), frame)) for name in channels] for wheel in ("lift", "gamma", "gain")]
  return numpy.clip(wheeled(levels / 255, *numbers), 0, 1) * 255


def chart(rows, size):
  """A picture of colours over time: rows are (label, levels [frame, 3]), one above the other."""
  width, height = size
  picture = numpy.full((height, width, 3), 24, dtype=numpy.uint8)
  high = height // len(rows)
  every = numpy.concatenate([levels for _, levels in rows])
  low, top = float(every.min()) - 2, float(every.max()) + 2
  for place, (label, levels) in enumerate(rows):
    at = lambda level: int(round((place + 1) * high - 6 - (level - low) / (top - low) * (high - 30)))
    for mark in range(int(math.ceil(low / 20)) * 20, int(top) + 1, 20):
      cv2.line(picture, (0, at(mark)), (width - 1, at(mark)), (60, 60, 60), 1)
      cv2.putText(picture, str(mark), (2, at(mark) - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (150, 150, 150), 1, cv2.LINE_AA)
    across = numpy.linspace(0, width - 1, len(levels))
    for channel, colour in enumerate(((240, 80, 80), (80, 220, 90), (100, 140, 255))):
      points = numpy.stack([across, [at(level) for level in levels[:, channel]]], axis=1).round().astype(numpy.int32)
      cv2.polylines(picture, [points], False, colour, 1, cv2.LINE_AA)
    cv2.putText(picture, f"{label}: the middle tile's red, green and blue on frames 0 to {len(levels) - 1} of the shot", (30, place * high + 16),
      cv2.FONT_HERSHEY_SIMPLEX, 0.45, (235, 235, 235), 1, cv2.LINE_AA)
  return picture


def driftPicture(context, name, before, after, shot, seen, wheels, reference, tileWidth):
  """The clip's colour over time before and after the correction as a chart, beside the picture it was held against
  where that is a still, over frames from along the shot without and with it."""
  _, entry = before.located(shot)
  size = renderSize(before, Profile(tileWidth, False, "draft", False))
  frames = [entry.start + round(place * (entry.length - 1) / (shownTiles - 1)) for place in range(shownTiles)]
  levels = numpy.median(seen, axis=1)
  mended = numpy.stack([numpy.median(corrected(tiles, wheels, frame), axis=0) for frame, tiles in enumerate(seen)])
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"drift{shot:04d}w{tileWidth}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph, labels, said, cells = Graph(), [], [], []
    for row, (what, cut) in enumerate((("as it was", before), ("corrected", after))):
      renderer = CutRenderer(context, cut)
      for column, frame in enumerate(frames):
        labels.append(f"seen{row}and{column}")
        label = colourReview.layerChain(renderer, graph, cut.located(shot)[1], frame, size, True)
        graph.chains += [checkerboard(renderer, size, f"{labels[-1]}under"),
          f"[{labels[-1]}under][{label}]overlay=format=gbrp:alpha=straight[{labels[-1]}]"]
        said.append((what, frameLabel(cut, frame)))
        cells.append((column, row))
    clip, tilesFile = ownPictures(context, graph, labels, folder), os.path.join(folder, "tiles.png")
    writePicture(context.tools, [Tile(clip, place, size, words) for place, words in enumerate(said)], cells, tilesFile)
    shown = cv2.imread(tilesFile)[..., ::-1]
    beside = numpy.zeros((chartHeight, 0, 3), dtype=numpy.uint8)
    if reference is not None:
      width = min(shown.shape[1] // 2, round(reference.shape[1] * chartHeight / reference.shape[0]))
      beside = cv2.resize(reference, (width, chartHeight), interpolation=cv2.INTER_AREA)
    drawn = chart([("as the clip has it", levels), ("corrected", mended)], (shown.shape[1] - beside.shape[1], chartHeight))
    whole = numpy.concatenate([numpy.concatenate([drawn, beside], axis=1), shown])
    with unfinished(picture) as partial, open(partial, "wb") as written:
      written.write(cv2.imencode(".png", whole[..., ::-1])[1].tobytes())
  return picture


def setWheels(timeline, shot, wheels):
  """Writes a correction into a shot's own settings, in place of the wheels they held."""
  entry = timeline.located(shot)[1]
  entry.colour = entry.colour.model_copy(update={"wheels": wheels})
  return timeline



def correctDrift(context, name, shot, still, toShot, region, toRegion, method, measure, tileWidth):
  """Measures a shot's drift and writes its correction into the shot, or with measure writes nothing; returns what was
  measured and the picture."""
  if method not in methods or (still is not None and toShot is not None) or (toRegion is not None and still is None
      and toShot is None) or toShot == shot:
    raise ProjectError(f"a drift is held against the clip's start, and on top of it against a still or another shot, one of "
      f"the two, by the method {' or '.join(methods)}; toRegion is a part of that picture")
  for given in (region, toRegion):
    if given is not None:
      colourReview.requireRegion(given)
  before = loadTimeline(context.folder, name)
  layers = Layers(context, before)
  entry, seen, _, says, knots, movement = measuredDrift(context, before, layers, shot, region)
  if says[startFrames:].mean() < agreeingShare:
    raise ProjectError(f"on {int((~says).sum())} of shot {shot}'s {len(says)} frames the picture holds other things than at its "
      "start (most of its parts agree on no one change of colour), so what of it is drift cannot be told; name a region "
      "that shows the same thing throughout, or match the shot as a whole (matchColour)")
  after = [(1.0, 0.0)] * 3
  with makingDerived(context.folder):
    if still is not None or toShot is not None:
      after = referenceLines(context, CutRenderer(context, before), entry, entry.start, still, toShot, region, toRegion, method)
  wheels = wheelsOf(knots, movement, after)
  if measure:
    changed = (before, setWheels(before.model_copy(deep=True), shot, wheels))
  else:
    changed = context.editTimeline(name, lambda cut: setWheels(cut, shot, wheels))
  # What is left once the correction is on, measured the same way: without the line that brings the start elsewhere.
  own = wheelsOf(knots, movement, [(1.0, 0.0)] * 3)
  mended = numpy.stack([corrected(tiles, own, frame) for frame, tiles in enumerate(seen)])
  left = driftOf(mended[:, None], numpy.ones((1, mended.shape[1]), dtype=bool))[3]
  start, end = (numpy.median(seen[part], axis=(0, 1)) for part in (slice(0, startFrames), slice(-startFrames, None)))
  reference = None if still is None else colourReview.sourcePicture(context, still)
  return {"timeline": name, "written": not measure, "shot": shot, "drift": {"before": round(amountOf(movement), 2),
    "after": round(amountOf(left), 2)}, "middleTile": {"atTheStart": [round(float(level), 1) for level in start],
      "atTheEnd": [round(float(level), 1) for level in end]}, "knots": [int(knot) for knot in knots],
    "framesThatShowOtherThings": [[first, last - 1] for first, last, silent in runsOf([not said for said in says], 0) if silent],
    "picture": driftPicture(context, name, changed[0], changed[1], shot, seen, wheels, reference, tileWidth),
    **({} if measure else changesBetween(*changed))}
