"""Vector drawing through the engine: shapes as straight segments, in the order they are laid on one another, drawn by its
kernel `vector`. Nothing here knows a timeline or a title; a program that draws hands its shapes over the same way.

A Shape is a filled outline or a line of varying width. An outline is one or more closed rings, filled by the non-zero rule
or the even-odd one, and covers of every pixel exactly the share it lies over. A line is one or more open or closed runs of
points with half a width at each, round at its ends and joints, thinner than a pixel drawn fainter. clip names, by its
place in the list, a shape inside which alone another shows; a shape of no opacity can be there for that alone."""
import dataclasses
import math

import numpy

filled, evenOdd, line = 0, 1, 2
factsOf, bandRows = 24, 8


@dataclasses.dataclass
class Shape:
  """runs: a list of arrays [point, (x, y) or (x, y, half a width)], in pixels of the picture drawn. colours are red, green,
  blue and alpha from 0 to 1, not multiplied; second and along give a gradient: along (x0, y0, x1, y1) from the one colour
  to the other, or about (x0, y0) as far as (x1, y1) with isRound."""
  kind: int
  runs: list
  colour: tuple
  opacity: float = 1.0
  second: tuple | None = None
  along: tuple | None = None
  isRound: bool = False
  clip: int | None = None


def curve(first, second, third, last, within=0.2):
  """A cubic curve as points, its first left out, nowhere further from it than about within pixels."""
  first, second, third, last = (numpy.asarray(point, dtype=float) for point in (first, second, third, last))
  bend = max(numpy.hypot(*(first - 2 * second + third)[:2]), numpy.hypot(*(second - 2 * third + last)[:2]))
  steps = max(1, min(64, math.ceil(math.sqrt(0.75 * bend / within))))
  t = numpy.arange(1, steps + 1)[:, None] / steps
  return (1 - t) ** 3 * first + 3 * (1 - t) ** 2 * t * second + 3 * (1 - t) * t * t * third + t ** 3 * last


def through(points, closed, steps=10):
  """The smooth curve through points (Catmull and Rom's), each [x, y, ...], as more points."""
  points = numpy.asarray(points, dtype=float)
  count = len(points)
  if count < 3:
    return points
  at = (lambda place: points[place % count]) if closed else (lambda place: points[min(max(place, 0), count - 1)])
  t = numpy.arange(steps)[:, None] / steps
  spans = []
  for place in range(count if closed else count - 1):
    a, b, c, d = (at(place + step) for step in (-1, 0, 1, 2))
    spans.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
  return numpy.concatenate(spans if closed else [*spans, points[-1:]])


def segmentsOf(shape):
  """[segment, 6]: x, y and half a width at either end."""
  parts = []
  for run in shape.runs:
    run = numpy.asarray(run, dtype=numpy.float64)
    if len(run) == 0:
      continue
    if run.shape[1] == 2:
      run = numpy.concatenate([run, numpy.zeros((len(run), 1))], axis=1)
    following = numpy.roll(run, -1, axis=0) if shape.kind != line else run[1:] if len(run) > 1 else run
    parts.append(numpy.concatenate([run if shape.kind != line else run[:len(following)], following], axis=1))
  found = numpy.concatenate(parts) if parts else numpy.zeros((0, 6))
  return found if shape.kind == line else found[found[:, 1] != found[:, 4]]


def laid(shapes, size):
  """(the table and the lists of the kernel for shapes in a picture of a size)."""
  facts, segments, lists, before = numpy.zeros((len(shapes), factsOf)), [], [], factsOf * len(shapes)
  listed = 0
  for place, shape in enumerate(shapes):
    own = segmentsOf(shape)
    facts[place, [0, 8, 9]] = shape.kind, -1 if shape.clip is None else shape.clip, shape.opacity
    facts[place, 12:16] = facts[place, 16:20] = shape.colour
    if shape.second is not None:
      facts[place, 10], facts[place, 16:20], facts[place, 20:24] = 2 if shape.isRound else 1, shape.second, shape.along
    reach = numpy.maximum(own[:, 2], own[:, 5]) + 1 if shape.kind == line else numpy.zeros(len(own))
    low = numpy.minimum(own[:, 1], own[:, 4]) - reach
    high = numpy.maximum(own[:, 1], own[:, 4]) + reach
    seen = (high > 0) & (low < size[1])
    if not seen.any():
      facts[place, 9], facts[place, 4:8] = 0 if shape.clip is None else shape.opacity, (1, 1, 0, 0)
      facts[place, 1] = listed
      continue
    own, low, high, reach = own[seen], low[seen], high[seen], reach[seen]
    facts[place, 4:8] = ((numpy.minimum(own[:, 0], own[:, 3]) - reach).min(), low.min(), (numpy.maximum(own[:, 0], own[:, 3]) + reach).max(),
      high.max())
    firstBand, lastBand = (numpy.clip(numpy.floor(edge / bandRows), 0, (size[1] - 1) // bandRows).astype(int) for edge in (low, high))
    top, bands = int(firstBand.min()), int(lastBand.max()) - int(firstBand.min()) + 1
    spans = lastBand - firstBand + 1
    numbers = numpy.repeat(numpy.arange(len(own)), spans)
    band = numpy.repeat(firstBand - top, spans) + numpy.arange(spans.sum()) - numpy.repeat(numpy.cumsum(spans) - spans, spans)
    order = numpy.argsort(band, kind="stable")
    counts = numpy.bincount(band, minlength=bands)
    starts = listed + 2 * bands + numpy.cumsum(counts) - counts
    facts[place, 1:4] = listed, top, bands
    lists += [numpy.stack([starts, counts], axis=1).ravel(), before + 6 * numbers[order]]
    listed += 2 * bands + len(numbers)
    segments.append(own.ravel())
    before += own.size
  table = numpy.concatenate([facts.ravel(), *segments]).astype(numpy.float32)
  if before >= 1 << 24:
    raise ValueError(f"a drawing holds {before // 6} segments, more than the engine numbers in one picture")
  return table, (numpy.concatenate(lists) if lists else numpy.zeros(1)).astype(numpy.uint32)


def drawn(scene, frames, size):
  """Adds the pass that draws shapes into a transparent picture of a size; frames is a list of shapes for each frame of the
  scene, or one for all of them."""
  made = [laid(shapes, size) for shapes in frames]
  tables, lists = ([found[part] for found in made] for part in (0, 1))
  counts = [len(shapes) for shapes in frames]
  evened = lambda parts: [numpy.concatenate([part, numpy.zeros(max(len(other) for other in parts) - len(part), part.dtype)]) for part in parts]
  return scene.run("vector", size, {"table": scene.changing(evened(tables)), "lists": scene.changing(evened(lists))}, size=size,
    shapes=numpy.array([[count, 0] for count in counts]) if len(set(counts)) > 1 else [counts[0], 0])
