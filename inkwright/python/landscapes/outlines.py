"""Outlines written as text, and the characters an edge can have: torn as cloud, broken as rock, lobed as crowns."""
import math

import numpy
from scipy import ndimage

from artwork.curves import DrawingError


def parsedOutline(text):
  """Places "x,y x,y! x,y" as an array, and which of them are corners, marked with !."""
  places, corners = [], []
  for word in text.split():
    try:
      x, y = word.removesuffix("!").split(",")
      places.append((float(x), float(y)))
    except ValueError:
      raise DrawingError(f"an outline is places \"x,y x,y\", a corner with ! after it, got {word!r}") from None
    corners.append(word.endswith("!"))
  if len(places) < 2:
    raise DrawingError(f"an outline has at least two places, got {text!r}")
  return numpy.array(places), numpy.array(corners)


def writtenOutline(points):
  return " ".join(f"{x:g},{y:g}" for x, y in numpy.round(points).astype(int))


def curvedThrough(text, closed, smooth, step=6.0):
  """An outline as close points: straight from place to place, or a curve through them that breaks at the corners."""
  places, corners = parsedOutline(text)
  if not smooth:
    return evenly(places, step, closed)
  count = len(places)
  made = []
  for index in range(count if closed else count - 1):
    one, two = places[index], places[(index + 1) % count]
    before = places[index - 1] if closed or index else one
    after = places[(index + 2) % count] if closed or index + 2 < count else two
    length = numpy.hypot(*(two - one))
    leaving = (two - before) / 2 if not corners[index] else (two - one)
    coming = (after - one) / 2 if not corners[(index + 1) % count] else (two - one)
    leaving, coming = (way * min(1, length / max(numpy.hypot(*way), 1e-9)) for way in (leaving, coming))
    share = numpy.linspace(0, 1, max(2, math.ceil(length / step) + 1))[:-1, None]
    made.append((2 * share ** 3 - 3 * share ** 2 + 1) * one + (share ** 3 - 2 * share ** 2 + share) * leaving
      + (3 * share ** 2 - 2 * share ** 3) * two + (share ** 3 - share ** 2) * coming)
  if not closed:
    made.append(places[-1:])
  return numpy.concatenate(made)


def evenly(points, step, closed):
  """Points at steps along a line, its corners among them."""
  following = numpy.roll(points, -1, axis=0) if closed else points[1:]
  made = []
  for one, two in zip(points, following):
    count = max(1, round(numpy.hypot(*(two - one)) / step))
    made.append(one + (two - one) * (numpy.arange(count) / count)[:, None])
  if not closed:
    made.append(points[-1:])
  return numpy.concatenate(made)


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
  smooth = ndimage.gaussian_filter1d(noise, max(spread, 0.3), mode="wrap" if closed else "nearest")
  return smooth / max(smooth.std(), 1e-9) / 1.6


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


