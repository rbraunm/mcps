"""Vector drawing through the engine: shapes as straight segments, in the order they are laid on one another, drawn by its
kernel `vector`. Nothing here knows a timeline or a title; a program that draws hands its shapes over the same way.

A Geometry is what a shape is in units of its own, kept as long as it stays the same: a filled outline or a line of varying
width. An outline is one or more closed rings, filled by the non-zero rule or the even-odd one, and covers of every pixel
exactly the share it lies over. A line is one or more open or closed runs of points with half a width at each, round at its ends
and joints, thinner than a pixel drawn fainter. A Shape lays a geometry into the picture, moved, turned and scaled, with a
colour; a frame costs what its shapes state and not what their outlines hold. clip names, by its place in the list, a shape
inside which alone another shows; a shape of no opacity can be there for that alone."""
import dataclasses
import math

import numpy

filled, evenOdd, line = 0, 1, 2
tapers = {"none": 0, "start": 1, "end": 2, "both": 3}
factsOf, segmentNumbers, mostBands = 9, 8, 64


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


class Geometry:
  """runs: arrays [point, (x, y) or (x, y, half a width)]. segments are [segment, 8]: x, y, half a width and how far along its
  run, 0 to 1, at either end; bands say which of them, their width left aside, lie in each strip
  of its height."""

  def __init__(self, kind, runs):
    self.kind, parts = kind, []
    for run in runs:
      run = numpy.asarray(run, dtype=numpy.float64)
      if len(run) == 0:
        continue
      if run.shape[1] == 2:
        run = numpy.concatenate([run, numpy.zeros((len(run), 1))], axis=1)
      steps = numpy.concatenate([[0], numpy.cumsum(numpy.hypot(*numpy.diff(run[:, :2], axis=0).T))])
      run = numpy.concatenate([run, (steps / max(steps[-1], 1e-12))[:, None]], axis=1)
      following = numpy.roll(run, -1, axis=0) if kind != line else run[1:] if len(run) > 1 else run
      parts.append(numpy.concatenate([run if kind != line else run[:len(following)], following], axis=1))
    found = numpy.concatenate(parts) if parts else numpy.zeros((0, segmentNumbers))
    self.segments = found if kind == line else found[found[:, 1] != found[:, 5]]
    self.lists, self.bands, self.top, self.step, self.box, self.widest = numpy.zeros(0, dtype=int), 0, 0.0, 1.0, (0, 0, 0, 0), 0.0
    if len(self.segments):
      self.sort()

  def sort(self):
    own = self.segments
    low, high = numpy.minimum(own[:, 1], own[:, 5]), numpy.maximum(own[:, 1], own[:, 5])
    self.box, self.widest = (numpy.minimum(own[:, 0], own[:, 4]).min(), low.min(), numpy.maximum(own[:, 0], own[:, 4]).max(), high.max()), own[:,
      [2, 6]].max()
    self.top, self.bands = self.box[1], int(numpy.clip(len(own) // 4, 1, mostBands))
    self.step = max((self.box[3] - self.box[1]) / self.bands, 1e-9)
    first, last = (numpy.clip(numpy.floor((edge - self.top) / self.step), 0, self.bands - 1).astype(int) for edge in (low, high))
    spans = last - first + 1
    numbers = numpy.repeat(numpy.arange(len(own)), spans)
    band = numpy.repeat(first, spans) + numpy.arange(spans.sum()) - numpy.repeat(numpy.cumsum(spans) - spans, spans)
    counts = numpy.bincount(band, minlength=self.bands)
    self.starts, self.counts, self.lists = numpy.cumsum(counts) - counts, counts, numbers[numpy.argsort(band, kind="stable")]


@dataclasses.dataclass
class Shape:
  """scale, turn (radians, clockwise) and at lay the geometry into the picture, in its pixels. A line's half widths are
  multiplied by thick and then made wide wider, both in the geometry's units; from and to are the share of every run that is
  drawn, and taper lets that run out. colours are red, green, blue and alpha from 0 to 1, not multiplied; second and along give
  a gradient: along (x0, y0, x1, y1), in pixels of the picture, from the one colour to the other, or about (x0, y0) as far as
  (x1, y1) with isRound."""
  geometry: Geometry
  colour: tuple
  opacity: float = 1.0
  scale: float = 1.0
  turn: float = 0.0
  at: tuple = (0.0, 0.0)
  thick: float = 1.0
  wide: float = 0.0
  start: float = 0.0
  end: float = 1.0
  taper: str = "none"
  second: tuple | None = None
  along: tuple | None = None
  isRound: bool = False
  clip: int | None = None

  @property
  def reach(self):
    """How much further than its geometry's box a shape shows, in the geometry's units."""
    return self.geometry.widest * self.thick + self.wide if self.geometry.kind == line else 0.0

  def boxIn(self):
    """(left, top, right, bottom) of what it covers of the picture, or None for nothing."""
    if not len(self.geometry.segments):
      return None
    left, top, right, bottom = self.geometry.box
    corners = numpy.array([[left - self.reach, top - self.reach], [right + self.reach, top - self.reach], [left - self.reach, bottom + self.reach],
      [right + self.reach, bottom + self.reach]])
    c, s = self.scale * math.cos(self.turn), self.scale * math.sin(self.turn)
    laid = corners @ numpy.array([[c, s], [-s, c]]) + self.at
    return (*laid.min(axis=0), *laid.max(axis=0))


def factsAbout(shape, bandsAt):
  """The numbers of a shape as the kernel takes them, and their row where nothing of it is to be drawn."""
  own, scale = shape.geometry, max(shape.scale, 1e-9)
  isEmpty = not len(own.segments) or shape.scale <= 0
  gradient = 0 if shape.second is None else 2 if shape.isRound else 1
  return [own.kind, bandsAt, 0 if isEmpty else own.bands, shape.opacity, *own.box,
    math.cos(shape.turn) / scale, math.sin(shape.turn) / scale, *shape.at,
    own.top, own.step, -1 if shape.clip is None else shape.clip, gradient,
    *shape.colour, *(shape.second or shape.colour), *(shape.along or (0, 0, 0, 0)),
    1 / scale, shape.thick, shape.wide, tapers[shape.taper], shape.start, shape.end, shape.reach, 0]


def boxOf(shapes, size):
  """[left, top, right, bottom] in whole pixels of a picture of a size that hold every shape that shows."""
  boxes = [box for shape in shapes if shape.opacity > 0 and shape.scale > 0 and (box := shape.boxIn()) is not None]
  if not boxes:
    return [0, 0, 0, 0]
  left, top, right, bottom = (choose(box[edge] for box in boxes) for edge, choose in enumerate((min, min, max, max)))
  return [min(max(math.floor(left) - 1, 0), size[0]), min(max(math.floor(top) - 1, 0), size[1]), min(max(math.ceil(right) + 1, 0), size[0]),
    min(max(math.ceil(bottom) + 1, 0), size[1])]


def drawn(scene, frames, size):
  """Adds the pass that draws shapes into a transparent picture of a size; frames is a list of shapes for each frame of the
  scene, or one for all of them."""
  geometries = {id(shape.geometry): shape.geometry for shapes in frames for shape in shapes}
  bandsAt, listed, before, lists, segments = {}, 0, 0, [], []
  for name, own in geometries.items():
    bandsAt[name] = listed
    if not len(own.segments):
      continue
    lists += [numpy.stack([listed + 2 * own.bands + own.starts, own.counts], axis=1).ravel(), before + segmentNumbers * own.lists]
    listed += 2 * own.bands + len(own.lists)
    segments.append(own.segments.ravel())
    before += own.segments.size
  if before >= 1 << 24:
    raise ValueError(f"a drawing holds {before // segmentNumbers} segments, more than the engine numbers in one picture")
  most = max(1, max(len(shapes) for shapes in frames))
  facts = numpy.zeros((len(frames), most, 4 * factsOf), dtype=numpy.float32)
  for frame, shapes in enumerate(frames):
    if shapes:
      facts[frame, :len(shapes)] = [factsAbout(shape, bandsAt[id(shape.geometry)]) for shape in shapes]
  return scene.run("vector", size, {"a": scene.changing(list(facts)), "table": scene.held((numpy.concatenate(segments) if segments else
    numpy.zeros(1)).astype(numpy.float32)), "lists": scene.held((numpy.concatenate(lists) if lists else numpy.zeros(1)).astype(numpy.uint32))},
    size=size, shapes=numpy.array([[len(shapes), 0] for shapes in frames]) if len(frames) > 1 else [len(frames[0]), 0],
    box=numpy.array([boxOf(shapes, size) for shapes in frames]) if len(frames) > 1 else boxOf(frames[0], size))
