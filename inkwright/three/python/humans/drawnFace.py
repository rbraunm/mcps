import functools
import numpy
from common import workFolders
from . import eyes, faceMoves, landmarks, makehuman
from .shape import Shape, smoothStep
from .sliders import FaceFrame
from .skinDecal import Skin

neckFade = (-6.0, -4.3)
neckBones = ("neck01", "neck02", "neck03")
lidLift = 0.012
sameSpot = 1e-3
farAway = 10.0
curveSteps = 8
axisDepth = -1.2
mirrored = numpy.array([-1.0, 1.0, 1.0])
outward = numpy.array([1.0, -1.0, 1.0])


rows = ("eyeUpper", "eyeLower", "mouthLine", "browUpper", "browLower")


@functools.cache
def readHead(name):
  """The plain drawn head every person starts from: its landmarks and rows of points in half distances between the eyes (across, forward, up), the build of the head they lie on, the eyeball, and what is drawn on it."""
  data = workFolders.readData("people", f"drawnHead.{name}")
  known = {*landmarks.names, *rows}
  if set(data["points"]) != known:
    raise KeyError(f"the drawn head {name} has the points {sorted(data['points'])}; it needs {sorted(known)}")
  return {**data, "points": {point: numpy.array(place, dtype=float) for point, place in data["points"].items()}}


class Head:
  """A head's landmarks, lid margin and eyeball in its own frame: across, forward, up from the point between the eyes, in half eye distances."""

  def __init__(self, coordinates, groups, polygons, base):
    self.shape = Shape(coordinates, groups, polygons)
    self.frame = FaceFrame(self.shape)
    self.anchors = base.anchors
    self.margin = self.inFrame(coordinates[base.margin])
    self.rim = self.inFrame(coordinates[base.rim])
    self.places = self.inFrame(base.anchors.places(coordinates))

  def inFrame(self, coordinates):
    return (coordinates - self.frame.origin) / self.frame.unit * outward

  def outOfFrame(self, places):
    return self.frame.origin + places * outward * self.frame.unit


class SharedHead:
  """What the drawn faces need of the shared mesh: the anchors on its reference head and the edge of the left eye's opening."""

  def __init__(self, baseCoordinates, groups, polygons, topology):
    self.baseCoordinates = baseCoordinates
    self.groups = groups
    self.polygons = polygons
    self.margin = topology.lidMargin("L")
    self.rim = topology.mouthRim()
    self.sockets = [socketInside(topology, side) for side in ("L", "R")]
    self.skinPolygons = topology.polygons
    reference = self.macroHead(landmarks.referenceBase, landmarks.referenceRace)
    self.anchors = landmarks.Anchors(reference, self.skinPolygons, FaceFrame(Shape(reference, groups, polygons)))

  def macroHead(self, base, race):
    coordinates = self.baseCoordinates.copy()
    makehuman.addTargets(coordinates, makehuman.macroTargets(base, race))
    return coordinates

  def head(self, coordinates):
    return Head(coordinates, self.groups, self.polygons, self)

  def shifts(self, drawn, values):
    """How far the drawn head with these slider values has moved the anchors, the lid margin and the mouth of the undrawn head it was laid on."""
    head = self.head(self.macroHead(drawn["base"], drawn["race"]))
    points = {name: places * drawn["unit"] for name, places in faceMoves.moved(drawn["points"], values).items()}
    places = head.places.copy()
    for index, recipe in enumerate(self.anchors.recipes):
      if recipe:
        places[index] = sum(points[landmark] * share for landmark, share in recipe)
    ball, radius = eyeball(drawn)
    margin = drawnMargin(head.margin, curved(points["eyeUpper"]), curved(points["eyeLower"]), ball, radius)
    return places - head.places, margin - head.margin, closedMouth(head.rim, points["mouthLine"]) - head.rim


def eyeball(drawn):
  return numpy.array(drawn["eyeball"]["place"]) * drawn["unit"], drawn["eyeball"]["radius"] * drawn["unit"]


def socketInside(topology, side):
  margin = topology.lidMargin(side)
  return numpy.setdiff1d(topology.polygons[topology.enclosed(margin)], margin)


class DrawnHead:
  """A finished head as something to draw on, in the drawing's own units."""

  def __init__(self, coordinates, shared, drawn):
    joints = [coordinates[shared.groups[f"joint-{letter}-eye"]].mean(axis=0) for letter in ("l", "r")]
    ball = numpy.array(drawn["eyeball"]["place"])
    self.unit = (joints[0][0] - joints[1][0]) / 2.0 / ball[0]
    self.origin = (joints[0] + joints[1]) / 2.0 - ball * (0.0, 1.0, 1.0) * outward * self.unit
    self.coordinates = coordinates
    self.skin = Skin(coordinates, shared.skinPolygons)
    self.places = (coordinates - self.origin) / self.unit * outward
    self.balls = [ball * (side, 1.0, 1.0) for side in (1.0, -1.0)]
    self.ballRadius = drawn["eyeball"]["radius"]

  def onSkin(self, place):
    """Where a place of the drawing lies on the head, and the way out of it: a place in the front view (across, up) as seen from there, a place in space (across, forward, up) on the nearest skin."""
    if len(place) == 2:
      return self.fromFront(*place)
    return self.skin.nearest(self.origin + place * outward * self.unit)

  def asPlaced(self, place):
    return self.origin + place * outward * self.unit, numpy.array([1.0, 0.0, 0.0])

  def onBall(self, place):
    """A place of the front view on the eyeball behind it, a little above the white."""
    ball = self.balls[0 if place[0] > 0.0 else 1]
    away = numpy.array([place[0] - ball[0], 0.0, place[1] - ball[2]]) / self.ballRadius
    away[1] = numpy.sqrt(max(0.0, 1.0 - away @ away))
    return self.origin + (ball + away * (self.ballRadius + eyes.shadowLift / self.unit)) * outward * self.unit, away * outward

  def fromSide(self, place):
    """The skin seen from the side the place is on, at its (forward, up)."""
    origin = self.origin + place * outward * self.unit + numpy.array([numpy.sign(place[0]) * farAway * self.unit, 0.0, 0.0])
    return self.skin.project(origin, (-numpy.sign(place[0]), 0.0, 0.0))

  def fromAround(self, place):
    """The skin at a place's own height, looked at level from outside toward the middle of the head: what goes round from the front to the side keeps its height so."""
    toward = numpy.array([0.0, axisDepth, place[2]]) - place
    origin = place - toward / numpy.linalg.norm(toward) * farAway
    return self.skin.project(self.origin + origin * outward * self.unit, toward * outward)

  def fromFront(self, across, up):
    """The nearest skin or eyeball seen from the front at a place of the drawing, and the way out of it."""
    origin = self.origin + numpy.array([across, -farAway, up]) * self.unit
    point, normal = self.skin.project(origin, (0.0, 1.0, 0.0))
    for ball in self.balls:
      away = (across - ball[0]) ** 2 + (up - ball[2]) ** 2
      if away < self.ballRadius ** 2:
        forward = ball[1] + numpy.sqrt(self.ballRadius ** 2 - away)
        onBall = self.origin + numpy.array([across, -forward, up]) * self.unit
        if onBall[1] < point[1]:
          point = onBall
          normal = (numpy.array([across, forward, up]) - ball) * outward / self.ballRadius
    return point, normal


def drawnMargin(margin, upper, lower, ball, radius):
  """The lid margin's vertices spread along the drawn edges of the eye opening, lying on the eyeball."""
  inner, outer = margin[:, 0].argmin(), margin[:, 0].argmax()
  count = len(margin)
  paths = [[(inner + step) % count for step in range((outer - inner) % count + 1)], [(inner - step) % count for step in range((inner - outer) % count + 1)]]
  if margin[paths[0], 2].mean() < margin[paths[1], 2].mean():
    paths.reverse()
  placed = numpy.empty_like(margin)
  for path, edge in zip(paths, (upper[:, [0, 2]], lower[:, [0, 2]])):
    flat = alongPath(edge, lengthShares(margin[path][:, [0, 2]]))
    away = ((flat - ball[[0, 2]]) ** 2).sum(axis=1)
    if (away >= radius * radius).any():
      raise ValueError("the drawn eye opening is wider than the eyeball behind it")
    placed[path, 0], placed[path, 2] = flat[:, 0], flat[:, 1]
    placed[path, 1] = ball[1] + numpy.sqrt(radius * radius - away) + lidLift
  return placed


def closedMouth(rim, line):
  """The edges of both lips laid on the drawn line of the closed mouth, given from the middle to the corner."""
  reach = numpy.abs(rim[:, 0])
  placed = alongPath(line, reach / reach.max())
  placed[:, 0] *= numpy.sign(rim[:, 0])
  return placed


def curved(points):
  """A smooth curve through the points."""
  points = numpy.array(points, dtype=float)
  padded = numpy.concatenate([[2.0 * points[0] - points[1]], points, [2.0 * points[-1] - points[-2]]])
  pieces = []
  for before, start, end, after in zip(padded[:-3], padded[1:-2], padded[2:-1], padded[3:]):
    for step in range(curveSteps):
      share = step / curveSteps
      pieces.append(0.5 * (2.0 * start + (end - before) * share + (2.0 * before - 5.0 * start + 4.0 * end - after) * share ** 2
        + (3.0 * start - before - 3.0 * end + after) * share ** 3))
  return numpy.array(pieces + [points[-1]])


def lengthShares(points):
  lengths = numpy.concatenate([[0.0], numpy.cumsum(numpy.linalg.norm(numpy.diff(points, axis=0), axis=1))])
  return lengths / lengths[-1]


def alongPath(points, shares):
  """Points of a path of straight pieces at shares of its length."""
  points = numpy.asarray(points, dtype=float)
  places = lengthShares(points)
  return numpy.stack([numpy.interp(shares, places, points[:, axis]) for axis in range(points.shape[1])], axis=1)


def warp(shape, shared, drawn, values):
  """The operation that carries a head from its undrawn build to the drawn head with these slider values, smoothly for everything between the drawn points."""
  head = shared.head(shape.coordinates)
  shifts, marginShifts, rimShifts = shared.shifts(drawn, values)
  ball, radius = eyeball(drawn)
  isMiddle = shared.anchors.isMiddle
  shifts[isMiddle, 0] = 0.0
  sources = numpy.concatenate([head.places, head.places[~isMiddle] * mirrored, head.margin, head.margin * mirrored, head.rim])
  moves = numpy.concatenate([shifts, shifts[~isMiddle] * mirrored, marginShifts, marginShifts * mirrored, rimShifts])
  places = head.inFrame(shape.coordinates)
  headAndNeck = head.frame.head + makehuman.boneMask(len(places), neckBones)
  fade = smoothStep(0.5, 1.0, headAndNeck) * smoothStep(*neckFade, places[:, 2])
  moving = numpy.nonzero(fade > 0.0)[0]
  displacement = numpy.zeros_like(shape.coordinates)
  displacement[moving] = spread(sources, moves, places[moving]) * outward * head.frame.unit * fade[moving, None]
  for side, letter in ((1.0, "l"), (-1.0, "r")):
    joint, target, helper = (shape.groups[name.format(letter)] for name in ("joint-{}-eye", "joint-{}-eye-target", "helper-{}-eye"))
    center = shape.coordinates[joint].mean(axis=0)
    place = head.outOfFrame(ball * (side, 1.0, 1.0))
    displacement[joint] = place - center
    aim = shape.coordinates[target].mean(axis=0)
    displacement[target] = place + numpy.array([0.0, -numpy.linalg.norm(aim - center), 0.0]) - aim
    reach = shape.coordinates[helper] - center
    halfWidth = (reach[:, 0].max() - reach[:, 0].min()) / 2.0
    displacement[helper] = place + reach * (radius * head.frame.unit / halfWidth) - shape.coordinates[helper]
  return lambda coordinates: coordinates + displacement


def spread(sources, moves, points):
  """The smoothest displacement that moves every source as told: radial basis functions |r| with an affine part."""
  keep = []
  for index, source in enumerate(sources):
    if not keep or numpy.linalg.norm(sources[keep] - source, axis=1).min() > sameSpot:
      keep.append(index)
  sources, moves = sources[keep], moves[keep]
  count = len(sources)
  system = numpy.zeros((count + 4, count + 4))
  system[:count, :count] = numpy.linalg.norm(sources[:, None] - sources[None], axis=2)
  system[:count, count] = 1.0
  system[:count, count + 1:] = sources
  system[count:, :count] = system[:count, count:].T
  solved = numpy.linalg.solve(system, numpy.concatenate([moves, numpy.zeros((4, 3))]))
  distances = numpy.linalg.norm(points[:, None] - sources[None], axis=2)
  return distances @ solved[:count] + solved[count] + points @ solved[count + 1:]


def plainHead(shared, drawn):
  """The drawn head with every slider at 0, which carries the drawing."""
  shape = Shape(shared.macroHead(drawn["base"], drawn["race"]), shared.groups, shared.polygons)
  shape.apply(warp(shape, shared, drawn, {}))
  shape.apply(eyes.lidsOffBalls(shape, shared.sockets))
  return DrawnHead(shape.coordinates, shared, drawn)
