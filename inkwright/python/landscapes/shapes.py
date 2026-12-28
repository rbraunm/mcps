"""The shapes a landscape comes to: polygons with their paint, what they are rooted in and how far away they lie, and
where the wind and the camera put them."""
import dataclasses
import math

import numba
import numpy

# Fields that hold one value for each polygon, with what they are when a rule does not say.
eachShape = {"colours": (4, 1.0), "sheens": (3, 0.0), "sheenShare": (0, 0.0), "washes": (0, -1), "washMix": (0, 1.0),
  "paperTone": (0, 0.0), "brushTone": (0, 0.0), "brushTurns": (0, 0.0), "brushSizes": (0, 1.0), "clips": (0, -1),
  "groups": (0, 0), "planesOfDepth": (3, 0.0), "roots": (2, 0.0), "swings": (0, 0.0), "lags": (0, 0.0), "leafRoots": (2, 0.0),
  "leafSwings": (0, 0.0), "phases": (0, 0.0), "steps": (0, 1), "drifts": (2, 0.0), "wheels": (4, 0.0),
  "blinks": (0, 0.0), "flickers": (0, 0.0), "stirs": (0, 0.0), "marks": (0, 0)}
# How far away one depth is, in the units of the nearest ground.
groundUnits = 1900
wholeNumbers = ("washes", "clips", "groups", "steps", "marks")


@dataclasses.dataclass
class Group:
  """Consecutive shapes painted as one: spread softly as a whole, laid over what is there or added to it as light."""
  soft: float = 0.0
  light: bool = False
  opacity: float = 1.0
  clip: int = -1
  part: str = ""
  magnified: tuple | None = None


class ShapeList:
  def __init__(self):
    self.points, self.lifts, self.leafLifts, self.counts = [], [], [], []
    self.fields = {name: [] for name in eachShape}
    self.groups, self.markNames, self.shownBy = [Group()], [], []
    self.standing, self.grade = {}, None

  def setting(self, **values):
    """What the shapes added from here on have unless they say otherwise."""
    self.standing = values

  def add(self, points, colours, lifts=None, leafLifts=None, **values):
    """Adds shapes of one number of corners: points [shape, corner, 2], colours a row for each shape or one for all."""
    points = numpy.asarray(points, float)
    count, corners = points.shape[:2]
    if not count:
      return
    self.points.append(points.reshape(-1, 2))
    self.counts.append(numpy.full(count, corners))
    for held, lift in ((self.lifts, lifts), (self.leafLifts, leafLifts)):
      held.append(numpy.zeros(count * corners) if lift is None else numpy.broadcast_to(lift, (count, corners)).reshape(-1))
    colours = numpy.array(numpy.atleast_2d(colours), float)
    if colours.shape[1] == 3:
      colours = numpy.concatenate([colours, numpy.ones((len(colours), 1))], axis=1)
    if self.grade is not None:
      colours[:, :3] = graded(colours[:, :3], self.grade)
    given = {**self.standing, **values, "colours": colours, "groups": len(self.groups) - 1}
    if set(given) - set(eachShape):
      raise ValueError(f"shapes have no {sorted(set(given) - set(eachShape))}")
    for name, (width, usual) in eachShape.items():
      value = numpy.asarray(given.get(name, usual), float)
      self.fields[name].append(numpy.broadcast_to(value, (count, width) if width else (count,)).copy())

  def finished(self):
    return Shapes(self)


def graded(colours, grade):
  grey = colours @ [0.3, 0.59, 0.11]
  return ((grey[..., None] + (colours - grey[..., None]) * grade.colourful) * grade.times + grade.plus).clip(0, 1)


class Shapes:
  """All shapes at rest, each field one array."""

  def __init__(self, made):
    self.points = numpy.concatenate(made.points)
    self.lifts, self.leafLifts = numpy.concatenate(made.lifts), numpy.concatenate(made.leafLifts)
    self.starts = numpy.concatenate([[0], numpy.cumsum(numpy.concatenate(made.counts))]).astype(numpy.int64)
    for name in eachShape:
      field = numpy.concatenate(made.fields[name])
      setattr(self, name, field.astype(numpy.int32) if name in wholeNumbers else field.astype(numpy.float64))
    self.groupList, self.markNames, self.shownBy = made.groups, made.markNames, made.shownBy

  def __len__(self):
    return len(self.starts) - 1


@dataclasses.dataclass(frozen=True)
class Camera:
  """Where the camera stands: moved aside, up and forward from where the painting was made, in the units of the nearest
  ground; and what of the picture it then takes in: x, y the middle of it, zoom and turn."""
  aside: float = 0.0
  rise: float = 0.0
  forward: float = 0.0
  x: float | None = None
  y: float | None = None
  zoom: float = 1.0
  turn: float = 0.0


@dataclasses.dataclass(frozen=True)
class Shining:
  """A light as it stands on one frame."""
  of: tuple
  colour: numpy.ndarray
  at: tuple | None = None
  reach: float = 0.0
  soft: float = 0.6
  flat: float = 1.0
  depth: float | None = None
  steps: int = 0
  name: str | None = None


@numba.njit(cache=True, nogil=True, fastmath=True)
def windAt(field, x, away, time, speed, gustLength):
  """How hard it blows at a place of the ground, from 0 to about 1: gusts that travel, a broad and a narrow one."""
  side = field.shape[0]
  total = 0.0
  for length, share, slower in ((gustLength, 0.7, 1.0), (gustLength * 0.4, 0.3, 0.8)):
    column, row = (x - time * speed * slower) / (length * 0.35), away * groundUnits / (length * 0.7)
    i, j = math.floor(column), math.floor(row)
    across, down = column - i, row - j
    across, down = across * across * (3 - 2 * across), down * down * (3 - 2 * down)
    corner = [field[int(j + b) * 7 & (side - 1), int(i + a) * 5 & (side - 1)] for b in (0, 1) for a in (0, 1)]
    total += share * ((corner[0] * (1 - across) + corner[1] * across) * (1 - down) + (corner[2] * (1 - across) + corner[3]
      * across) * down)
  return min(max(0.38 + total * 0.95, 0.0), 1.4)


@numba.njit(cache=True, nogil=True, fastmath=True)
def seenFrom(x, y, near, eye, aside, rise, forward, lookX, lookY, zoom):
  size = 1 / (1 - forward * near)
  return ((x - eye[0] - aside * near) * size + eye[0] - lookX) * zoom, ((y - eye[1] - rise * near) * size + eye[1]
    - lookY) * zoom


# Nothing is seen that is nearer to the camera than this share of how far it lay from it in the painting.
nearest = 0.02


@numba.njit(cache=True, nogil=True, fastmath=True)
def cutBefore(points, near, most):
  """Slides the corners of a polygon that lie nearer than most along its edges to where these pass that nearness; near is
  that of each corner. A corner between two seen ones needs a double of itself to be cut to both. False when none is seen."""
  count = len(points)
  hidden = near > most
  if hidden.all():
    return False
  places = points.copy()
  for corner in range(count):
    if not hidden[corner]:
      continue
    other, seen = corner, (corner - 1) % count
    # Within a run of hidden ones it goes to where the run ends.
    if hidden[seen]:
      seen = (corner + 1) % count
      while hidden[seen]:
        other, seen = seen, (seen + 1) % count
    share = (most - near[seen]) / (near[other] - near[seen])
    points[corner] = places[seen] + (places[other] - places[seen]) * share
  return True


@numba.njit(cache=True, nogil=True, fastmath=True)
def placed(points, starts, lifts, leafLifts, roots, swings, lags, leafRoots, leafSwings, phases, steps, drifts, wheels, blinks, flickers, stirs, planes, colours, sheens,
    sheenShare, middle, eye, camera, frame, rate, wind, field, first, last, made, madeColours, boxes, backs, scale, offset):
  """The shapes from first to last as the wind and the camera leave them on a frame, in pixels. offset is where the middle
  of what the camera sees lies."""
  aside, rise, forward, lookX, lookY, zoom, turn = camera
  strength, speed, gustLength = wind
  cosine, sine = math.cos(turn), math.sin(turn)
  most = (1 - nearest) / forward if forward > 0 else 1e30
  for shape in range(first, last):
    a, b, c = planes[shape]
    begin, end = starts[shape], starts[shape + 1]
    for channel in range(4):
      madeColours[shape, channel] = colours[shape, channel]
    held = frame // steps[shape] * steps[shape] / rate
    if blinks[shape] > 0:
      shown = 0.5 + 0.8 * math.sin(6.2832 * (held * (0.35 + 0.5 * phases[shape]) + phases[shape] * 13))
      madeColours[shape, 3] *= 1 - blinks[shape] * (1 - min(max(shown, 0.0), 1.0))
    if flickers[shape] > 0:
      madeColours[shape, 3] *= 1 + flickers[shape] * 0.5 * (math.sin(held * 21 + phases[shape] * 6) * 0.5 + math.sin(held * 34 + 1.7) * 0.5 - 0.4)
    sway, flutter, gust = 0.0, 0.0, 0.0
    if strength > 0 and (swings[shape] != 0 or leafSwings[shape] != 0 or stirs[shape] != 0):
      near = max(a + b * roots[shape, 0] + c * roots[shape, 1], 1e-4)
      time = held
      ground = (roots[shape, 0] - middle[0]) / near
      blowing = windAt(field, ground, 1 / near, time - lags[shape], speed, gustLength)
      gust = strength * blowing
      beat = math.sin(6.2832 * (time * 1.7 + phases[shape]) - ground / gustLength * 9)
      sway = swings[shape] * (1 - math.exp(-1.3 * gust)) + 0.09 * gust * beat * min(abs(swings[shape]) * 2, 1)
      flutter = leafSwings[shape] * gust * (0.45 + 0.75 * math.sin(6.2832 * (time * 2.3 + phases[shape] * 7)))
      if sheenShare[shape] > 0:
        shown = min(max((blowing - 0.62) * 2.6, 0.0), 1.0) * sheenShare[shape]
        for channel in range(3):
          madeColours[shape, channel] += (sheens[shape, channel] - colours[shape, channel]) * shown
    slidX, slidY = drifts[shape, 0] * frame / rate, drifts[shape, 1] * frame / rate
    wheeled = wheels[shape, 2] * held
    left, top, right, bottom = 1e30, 1e30, -1e30, -1e30
    closest = -1e30
    for corner in range(begin, end):
      x, y = points[corner]
      if flutter != 0 and leafLifts[corner] != 0:
        angle = flutter * leafLifts[corner]
        across, down = x - leafRoots[shape, 0], y - leafRoots[shape, 1]
        x = leafRoots[shape, 0] + across * math.cos(angle) - down * math.sin(angle)
        y = leafRoots[shape, 1] + across * math.sin(angle) + down * math.cos(angle)
      if stirs[shape] > 0:
        # What is near one another stirs alike, whatever shape it belongs to, so that shapes laid on one another hold together.
        here = max(a + b * x + c * y, 1e-4)
        play = stirs[shape] * here * strength * windAt(field, (x - middle[0]) / here, 1 / here, held, speed, gustLength)
        x, y = x + play * math.sin(x * 0.071 + y * 0.043 - held * 9.0) * math.cos(y * 0.09 - held * 4.1), y + 0.45 * play * math.sin(
          x * 0.052 - y * 0.083 + held * 7.3)
      if sway != 0 and lifts[corner] != 0:
        angle = sway * lifts[corner]
        across, down = x - roots[shape, 0], y - roots[shape, 1]
        x = roots[shape, 0] + across * math.cos(angle) - down * math.sin(angle)
        y = roots[shape, 1] + across * math.sin(angle) + down * math.cos(angle)
      made[corner, 0], made[corner, 1] = x, y
      closest = max(closest, a + b * x + c * y)
    # The way back is that of the plane of the middle of the shape, good to a pixel or so for a plane that leans.
    middleX, middleY = (points[begin, 0] + points[(begin + end) // 2, 0]) / 2, (points[begin, 1] + points[(begin + end) // 2, 1]) / 2
    if closest > most:
      corners = made[begin:end]
      if not cutBefore(corners, a + b * corners[:, 0] + c * corners[:, 1], most):
        made[begin:end] = -1e6
        boxes[shape] = -1e6
        backs[shape] = 0
        continue
      middleX, middleY = corners[:, 0].mean(), corners[:, 1].mean()
    for corner in range(begin, end):
      x, y = made[corner]
      if wheeled != 0:
        across, down = x - wheels[shape, 0], (y - wheels[shape, 1]) / wheels[shape, 3]
        x = wheels[shape, 0] + across * math.cos(wheeled) - down * math.sin(wheeled)
        y = wheels[shape, 1] + (across * math.sin(wheeled) + down * math.cos(wheeled)) * wheels[shape, 3]
      near = a + b * x + c * y
      x, y = seenFrom(x + slidX, y + slidY, near, eye, aside, rise, forward, lookX, lookY, zoom)
      x, y = (cosine * x - sine * y) * scale + offset[0], (sine * x + cosine * y) * scale + offset[1]
      made[corner, 0], made[corner, 1] = x, y
      left, top, right, bottom = min(left, x), min(top, y), max(right, x), max(bottom, y)
    boxes[shape, 0], boxes[shape, 1], boxes[shape, 2], boxes[shape, 3] = left, top, right, bottom
    seen = numpy.empty((3, 2))
    for place in range(3):
      x, y = middleX + (50.0 if place == 1 else 0.0), middleY + (50.0 if place == 2 else 0.0)
      near = a + b * x + c * y
      x, y = seenFrom(x + slidX, y + slidY, near, eye, aside, rise, forward, lookX, lookY, zoom)
      seen[place, 0], seen[place, 1] = (cosine * x - sine * y) * scale + offset[0], (sine * x + cosine * y) * scale + offset[1]
    m00, m10 = (seen[1, 0] - seen[0, 0]) / 50, (seen[1, 1] - seen[0, 1]) / 50
    m01, m11 = (seen[2, 0] - seen[0, 0]) / 50, (seen[2, 1] - seen[0, 1]) / 50
    whole = m00 * m11 - m01 * m10
    backs[shape, 0], backs[shape, 1] = m11 / whole, -m01 / whole
    backs[shape, 3], backs[shape, 4] = -m10 / whole, m00 / whole
    backs[shape, 2] = middleX - backs[shape, 0] * seen[0, 0] - backs[shape, 1] * seen[0, 1]
    backs[shape, 5] = middleY - backs[shape, 3] * seen[0, 0] - backs[shape, 4] * seen[0, 1]


@numba.njit(cache=True, nogil=True)
def gathered(points, starts, order, starting, made):
  for place, shape in enumerate(order):
    made[starting[place]:starting[place + 1]] = points[starts[shape]:starts[shape + 1]]
