"""Outlines written as text, and the characters an edge can have: torn as cloud, broken as rock, lobed as crowns."""
import math
import re

import numpy
from scipy import ndimage

from artwork.curves import DrawingError, lineThrough, parseKnot


plainPlace = r"-?[0-9]+(?:\.[0-9]+)?,-?[0-9]+(?:\.[0-9]+)?!?"
plainKnot = re.compile(plainPlace)
plainOutline = re.compile(rf"{plainPlace}(?: {plainPlace})+")


def checkOutline(text):
  """That a text is an outline. A landscape holds hundreds of thousands of places, nearly all of them plain numbers."""
  if not plainOutline.fullmatch(text):
    parsedOutline(text)


def parsedOutline(text):
  """Places "x,y x,y! x,y" as knots, ! after a corner."""
  knots = [parseKnot(word) for word in text.split()]
  if len(knots) < 2:
    raise DrawingError(f"an outline has at least two places, got {text!r}")
  if any(knot.place.point is not None or knot.place.line is not None for knot in knots):
    raise DrawingError(f"the places of an outline are numbers, \"x,y x,y\", got {text!r}")
  return knots


def curvedThrough(text, closed, smooth, step=6.0):
  """An outline as close points: straight from place to place, or the curve a path has that breaks at the corners."""
  knots = parsedOutline(text)
  places = numpy.array([knot.place.offset for knot in knots], float)
  if not smooth or len(places) < 3:
    return evenly(places, step, closed)
  points = lineThrough(knots, places, closed, 0.12).points
  return evenly(points[:-1] if closed and numpy.hypot(*(points[0] - points[-1])) < 1e-6 else points, step, closed)


def evenly(points, step, closed):
  """Points at steps along a line, its corners among them."""
  points = numpy.asarray(points)
  begins = points if closed else points[:-1]
  ways = (numpy.roll(points, -1, axis=0) if closed else points[1:]) - begins
  counts = numpy.maximum(1, numpy.round(numpy.hypot(*ways.T) / step)).astype(int)
  within = numpy.arange(counts.sum()) - numpy.repeat(numpy.cumsum(counts) - counts, counts)
  made = numpy.repeat(begins, counts, axis=0) + numpy.repeat(ways, counts, axis=0) * (within / numpy.repeat(counts, counts))[:, None]
  return made if closed else numpy.concatenate([made, points[-1:]])


def outwards(points, closed=True):
  """The directions square to a line, away from what it holds."""
  along = numpy.roll(points, -1, axis=0) - numpy.roll(points, 1, axis=0)
  if not closed:
    along[0], along[-1] = points[1] - points[0], points[-1] - points[-2]
  along /= numpy.maximum(numpy.hypot(*along.T), 1e-9)[:, None]
  return numpy.stack([along[:, 1], -along[:, 0]], axis=1) * (1 if areaOf(points) > 0 else -1)


def areaOf(points):
  after = numpy.roll(points, -1, axis=0)
  return float((points[:, 0] * after[:, 1] - after[:, 0] * points[:, 1]).sum() / 2)


def wander(random, count, spread, closed=True):
  """Smooth unevenness along a line, about -1 to 1, over that many points."""
  noise = random.standard_normal(count)
  # On a short line a wide spread would leave nothing but its mean, and that made as large as any unevenness.
  smooth = ndimage.gaussian_filter1d(noise, min(max(spread, 0.3), count / 8), mode="wrap" if closed else "nearest")
  smooth -= smooth.mean()
  return (smooth / max(smooth.std(), 1e-9) / 1.6).clip(-1.6, 1.6)


def torn(points, random, size, turn, closed=True):
  """An edge torn along the way the wind drew it: tongues that point one way and hollows between them."""
  count = len(points)
  way = numpy.array([math.cos(math.radians(turn)), math.sin(math.radians(turn))])
  made = points.copy()
  step = float(numpy.hypot(*(points[1:] - points[:-1]).T).mean())
  for share, long in ((0.75, 5.0), (0.5, 2.0), (0.28, 0.8)):
    phase = numpy.cumsum(numpy.maximum(0.2, 1 + 0.6 * wander(random, count, 3, closed))) * step / (long * size)
    tooth = phase % 1
    height = 0.45 + 0.55 * random.random(int(phase[-1]) + 2)[phase.astype(int)]
    made += way * (numpy.where(tooth < 0.72, tooth / 0.72, (1 - tooth) / 0.28) * 2 - 1)[:, None] * height[:, None] * size * share
  return made + outwards(points, closed) * wander(random, count, size / step * 0.8, closed)[:, None] * size * 0.35


def broken(points, random, size, closed=True):
  """An edge as rock breaks: straight pieces of uneven length with small steps between."""
  count = len(points)
  step = float(numpy.hypot(*(points[1:] - points[:-1]).T).mean())
  keep, at = [], 0.0
  while at < count:
    keep.append(int(at))
    at += max(1.0, random.gamma(2.2, 1.1) * size / step)
  if not closed and keep[-1] != count - 1:
    keep.append(count - 1)
  shift = numpy.clip(random.standard_normal((len(keep), 2)), -1.6, 1.6) * size * 0.22
  if not closed:
    shift[[0, -1]] = 0
  return points[keep] + shift


def brushed(points, random, size, closed=True):
  """An edge as a loaded brush leaves it: almost where it was meant."""
  step = float(numpy.hypot(*(points[1:] - points[:-1]).T).mean())
  shift = wander(random, len(points), size * 3 / step, closed) * 0.7 + wander(random, len(points), size / step, closed) * 0.4
  return points + outwards(points, closed) * (shift * size)[:, None]


def stepFor(edge, plain):
  return plain if edge is None else max(1.5, min(5, edge.size / 4))


def edged(points, edge, random):
  if edge is None:
    return points
  if edge.rule == "torn":
    return torn(points, random, edge.size, edge.turn)
  return (broken if edge.rule == "broken" else brushed)(points, random, edge.size)
