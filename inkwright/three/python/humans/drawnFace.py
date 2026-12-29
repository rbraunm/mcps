import functools
import numpy
from common import workFolders
from . import landmarks, makehuman
from .shape import Shape, smoothStep
from .sliders import FaceFrame
from .skinDecal import Skin

neckFade = (0.05, 0.6)
lidLift = 0.012
sameSpot = 1e-3
farAway = 10.0
mirrored = numpy.array([-1.0, 1.0, 1.0])
outward = numpy.array([1.0, -1.0, 1.0])


@functools.cache
def readFace(name):
  """A drawn face: where the landmarks lie on the drawing, in half distances between the drawn eyes, and the build of the head it was measured for."""
  face = workFolders.readData("people", f"face.{name}")
  known = set(landmarks.names)
  given = set(face["points"])
  if given - known:
    raise KeyError(f"the face {name} names the landmarks {sorted(given - known)}; the landmarks are {sorted(known)}")
  lacking = {landmark for landmark in known - given if landmarks.names[landmark] != "skull"}
  if lacking:
    raise KeyError(f"the face {name} lacks the landmarks {sorted(lacking)}")
  return face


class Head:
  """A head's landmarks, lid margin and eyeball in its own frame: across, forward, up from the point between the eyes, in half eye distances."""

  def __init__(self, coordinates, groups, polygons, base):
    self.shape = Shape(coordinates, groups, polygons)
    self.frame = FaceFrame(self.shape)
    self.anchors = base.anchors
    self.margin = self.inFrame(coordinates[base.margin])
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
    self.skinPolygons = topology.polygons
    reference = self.macroHead(landmarks.referenceBase, landmarks.referenceRace)
    self.anchors = landmarks.Anchors(reference, self.skinPolygons, FaceFrame(Shape(reference, groups, polygons)))

  def macroHead(self, base, race):
    coordinates = self.baseCoordinates.copy()
    makehuman.addTargets(coordinates, makehuman.macroTargets(base, race))
    return coordinates

  def offsets(self, name):
    """How far the drawn face's anchors, lid margin and eyeball lie from those of the plain head it was measured for."""
    face = readFace(name)
    head = Head(self.macroHead(face["base"], face["race"]), self.groups, self.polygons, self)
    scale = face["unit"]
    drawn = {landmark: numpy.array(place) * scale for landmark, place in face["points"].items()}
    shifts = numpy.zeros((len(self.anchors.recipes), 3))
    for index, recipe in enumerate(self.anchors.recipes):
      if recipe and all(landmark in drawn for landmark, _ in recipe):
        shifts[index] = sum(drawn[landmark] * share for landmark, share in recipe) - head.places[index]
    ball = numpy.array(face["eye"]["ball"]) * scale
    radius = face["eye"]["radius"] * scale
    upper, lower = (numpy.array(face["eye"][edge]) * scale for edge in ("upper", "lower"))
    marginShifts = drawnMargin(head.margin, upper, lower, ball, radius) - head.margin
    return shifts, marginShifts, ball, radius


class DrawnHead:
  """The plain head a drawn face was measured for, carried fully to that drawing: what is drawn on it in the drawing's own units goes with the skin to every other head."""

  def __init__(self, shared, name):
    self.face = readFace(name)
    shape = Shape(shared.macroHead(self.face["base"], self.face["race"]), shared.groups, shared.polygons)
    self.frame = FaceFrame(shape)
    self.unit = self.frame.unit * self.face["unit"]
    shape.apply(warp(shape, shared, {"all": {name: 1.0}}))
    self.coordinates = shape.coordinates
    self.skin = Skin(self.coordinates, shared.skinPolygons)
    self.places = (self.coordinates - self.frame.origin) / self.unit * outward
    self.balls = [numpy.array(self.face["eye"]["ball"]) * (side, 1.0, 1.0) for side in (1.0, -1.0)]
    self.ballRadius = self.face["eye"]["radius"]

  def fromFront(self, across, up):
    """The nearest skin or eyeball seen from the front at a place of the drawing, and the way out of it."""
    origin = self.frame.origin + numpy.array([across, -farAway, up]) * self.unit
    point, normal = self.skin.project(origin, (0.0, 1.0, 0.0))
    for ball in self.balls:
      away = (across - ball[0]) ** 2 + (up - ball[2]) ** 2
      if away < self.ballRadius ** 2:
        forward = ball[1] + numpy.sqrt(self.ballRadius ** 2 - away)
        onBall = self.frame.origin + numpy.array([across, -forward, up]) * self.unit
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
  for path, edge in zip(paths, (upper, lower)):
    flat = alongPath(edge, lengthShares(margin[path][:, [0, 2]]))
    away = ((flat - ball[[0, 2]]) ** 2).sum(axis=1)
    if (away >= radius * radius).any():
      raise ValueError("the drawn eye opening is wider than the eyeball behind it")
    placed[path, 0], placed[path, 2] = flat[:, 0], flat[:, 1]
    placed[path, 1] = ball[1] + numpy.sqrt(radius * radius - away) + lidLift
  return placed


def lengthShares(points):
  lengths = numpy.concatenate([[0.0], numpy.cumsum(numpy.linalg.norm(numpy.diff(points, axis=0), axis=1))])
  return lengths / lengths[-1]


def alongPath(points, shares):
  """Points of a path of straight pieces at shares of its length."""
  points = numpy.asarray(points, dtype=float)
  places = lengthShares(points)
  return numpy.stack([numpy.interp(shares, places, points[:, axis]) for axis in range(points.shape[1])], axis=1)


def warp(shape, shared, mix):
  """The operation that carries the head from its plain build to the drawn faces of the mix ({feature: {face: weight}}, "all" for every feature)."""
  unknown = set(mix) - set(landmarks.features) - {"all", "eyes"}
  if unknown:
    raise KeyError(f"a face mix names the features {sorted(unknown)}; the features are {['all', 'eyes', *landmarks.features]}")
  head = Head(shape.coordinates, shape.groups, shape.polygons, shared)
  everywhere = mix.get("all", {})
  shifts = numpy.zeros_like(head.places)
  marginShifts = numpy.zeros_like(head.margin)
  ball, radius, eyeWeight = numpy.zeros(3), 0.0, 0.0
  for name in sorted({name for faces in mix.values() for name in faces}):
    faceShifts, faceMargin, faceBall, faceRadius = shared.offsets(name)
    weights = numpy.array([mix.get(feature, everywhere).get(name, 0.0) for feature in shared.anchors.features])
    shifts += faceShifts * weights[:, None]
    weight = mix.get("eyes", everywhere).get(name, 0.0)
    marginShifts += faceMargin * weight
    ball += faceBall * weight
    radius += faceRadius * weight
    eyeWeight += weight
  if abs(eyeWeight - 1.0) > 1e-6:
    raise ValueError(f"the weights of the drawn eyes add up to {eyeWeight}; an eyeball needs a sum of 1")
  isMiddle = shared.anchors.isMiddle
  shifts[isMiddle, 0] = 0.0
  sources = numpy.concatenate([head.places, head.places[~isMiddle] * mirrored, head.margin, head.margin * mirrored])
  moves = numpy.concatenate([shifts, shifts[~isMiddle] * mirrored, marginShifts, marginShifts * mirrored])
  fade = smoothStep(*neckFade, head.frame.head)
  moving = numpy.nonzero(fade > 0.0)[0]
  displacement = numpy.zeros_like(shape.coordinates)
  displacement[moving] = spread(sources, moves, head.inFrame(shape.coordinates[moving])) * outward * head.frame.unit * fade[moving, None]
  for side, letter in ((1.0, "l"), (-1.0, "r")):
    place = head.outOfFrame(ball * (side, 1.0, 1.0))
    joint = shape.groups[f"joint-{letter}-eye"]
    displacement[joint] = place - shape.coordinates[joint].mean(axis=0)
    helper = shape.groups[f"helper-{letter}-eye"]
    reach = shape.coordinates[helper] - shape.coordinates[joint].mean(axis=0)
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
