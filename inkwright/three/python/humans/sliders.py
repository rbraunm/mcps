import numpy
from . import bodySliders, makehuman
from .shape import bell, smoothStep


targetRecipe = bodySliders.unsidedRecipe


class FaceFrame:
  """Places on a head measured from the point between the eyes, in units of half the distance between them: across (to the person's left), forward, up."""

  def __init__(self, shape):
    left = shape.center("joint-l-eye")
    right = shape.center("joint-r-eye")
    self.origin = (left + right) / 2.0
    self.unit = (left[0] - right[0]) / 2.0
    self.head = makehuman.boneMask(len(shape.coordinates), makehuman.boneFamily("head"))
    self.coordinates = shape.coordinates

  def point(self, across, forward, up):
    return self.origin + numpy.array([across, -forward, up]) * self.unit

  def around(self, place, radius):
    """Weights of the head's vertices around a place; the radius is per axis."""
    return bell(self.coordinates, self.point(*place), numpy.asarray(radius) * self.unit) * self.head

  def below(self, high, low):
    """Weights growing from 0 at the height high to 1 at low and under it."""
    heights = (self.coordinates[:, 2] - self.origin[2]) / self.unit
    return smoothStep(-high, -low, -heights) * self.head

  def ahead(self, back, front):
    """Weights growing from 0 at the depth back to 1 at front and before it."""
    depths = (self.origin[1] - self.coordinates[:, 1]) / self.unit
    return smoothStep(back, front, depths)


def moved(weights, offset):
  step = weights[:, None] * numpy.asarray(offset, dtype=float)
  return lambda coordinates: coordinates + step


def scaled(weights, pivot, gain):
  """Moves vertices away from the pivot by gain times their offset from it, per axis."""
  pivot = numpy.asarray(pivot, dtype=float)
  spread = weights[:, None] * numpy.asarray(gain, dtype=float)
  return lambda coordinates: coordinates + (coordinates - pivot) * spread


def chained(*operations):
  def operation(coordinates):
    for step in operations:
      coordinates = step(coordinates)
    return coordinates
  return operation


def bothSides(frame, place, radius, offset):
  """The same push on the left and, mirrored, on the right."""
  across, forward, up = place
  left = frame.around((across, forward, up), radius)
  right = frame.around((-across, forward, up), radius)
  shift = numpy.array([offset[0], -offset[1], offset[2]]) * frame.unit
  mirroredShift = shift * numpy.array([-1.0, 1.0, 1.0])
  step = left[:, None] * shift + right[:, None] * mirroredShift
  return lambda coordinates: coordinates + step


def eyePlace(shape, side):
  return shape.center(f"joint-{side}-eye")


def aroundEyes(shape, frame, radius):
  return [(bell(shape.coordinates, eyePlace(shape, side), numpy.asarray(radius) * frame.unit) * frame.head, eyePlace(shape, side)) for side in ("l", "r")]


def eyeSpacing(shape, value):
  frame = FaceFrame(shape)
  return bothSides(frame, (1.0, 0.75, 0.1), (1.0, 1.4, 1.0), (value, 0.0, 0.0))


def eyeWidth(shape, value):
  frame = FaceFrame(shape)
  return chained(*(scaled(weights, center, (value, 0.0, 0.0)) for weights, center in aroundEyes(shape, frame, (1.1, 1.3, 0.8))))


def eyeNarrow(shape, value):
  frame = FaceFrame(shape)
  return chained(*(scaled(weights, center, (0.0, 0.0, -value)) for weights, center in aroundEyes(shape, frame, (1.1, 1.3, 0.55))))


def eyeSlant(shape, value):
  frame = FaceFrame(shape)
  operations = []
  for (weights, center), sign in zip(aroundEyes(shape, frame, (1.1, 1.3, 0.8)), (1.0, -1.0)):
    lift = weights[:, None] * numpy.array([0.0, 0.0, value * sign])
    operations.append(lambda coordinates, lift=lift, center=center: coordinates + (coordinates[:, [0]] - center[0]) * lift)
  return chained(*operations)


def browRidge(shape, value):
  frame = FaceFrame(shape)
  return bothSides(frame, (1.0, 0.9, 0.75), (1.5, 0.9, 0.5), (0.0, 0.35 * value, -0.12 * value))


def noseBridge(shape, value):
  frame = FaceFrame(shape)
  return moved(frame.around((0.0, 1.0, -0.45), (0.45, 0.9, 0.8)), numpy.array([0.0, -0.3 * value, 0.0]) * frame.unit)


def noseForward(shape, value):
  frame = FaceFrame(shape)
  return moved(frame.around((0.0, 1.4, -1.35), (0.75, 0.8, 0.75)), numpy.array([0.0, -0.4 * value, 0.0]) * frame.unit)


def noseLength(shape, value):
  frame = FaceFrame(shape)
  return moved(frame.around((0.0, 1.3, -1.6), (0.9, 0.9, 0.65)), numpy.array([0.0, 0.0, -0.4 * value]) * frame.unit)


def noseWidth(shape, value):
  frame = FaceFrame(shape)
  return scaled(frame.around((0.0, 1.2, -1.5), (1.0, 0.9, 0.8)), frame.origin, (value, 0.0, 0.0))


def mouthForward(shape, value):
  frame = FaceFrame(shape)
  return moved(frame.around((0.0, 1.0, -2.45), (1.3, 0.9, 0.7)), numpy.array([0.0, -0.4 * value, 0.0]) * frame.unit)


def foreheadSlope(shape, value):
  frame = FaceFrame(shape)
  return moved(frame.around((0.0, 0.6, 1.9), (2.2, 1.3, 1.1)), numpy.array([0.0, 0.5 * value, 0.0]) * frame.unit)


def faceLength(shape, value):
  frame = FaceFrame(shape)
  drop = frame.head[:, None] * numpy.array([0.0, 0.0, value])
  eyeHeight = frame.origin[2]
  return lambda coordinates: coordinates + numpy.minimum(coordinates[:, [2]] - eyeHeight, 0.0) * drop


def chinLength(shape, value):
  frame = FaceFrame(shape)
  return moved(frame.below(-2.5, -3.7) * frame.ahead(-3.4, -1.2), numpy.array([0.0, 0.0, -value]) * frame.unit)


def chinForward(shape, value):
  frame = FaceFrame(shape)
  return moved(frame.around((0.0, 0.8, -3.5), (1.6, 1.2, 0.8)), numpy.array([0.0, -0.5 * value, 0.0]) * frame.unit)


def chinWidth(shape, value):
  frame = FaceFrame(shape)
  return scaled(frame.around((0.0, 0.6, -3.8), (1.7, 1.3, 0.8)), frame.origin, (value, 0.0, 0.0))


def jawWidth(shape, value):
  frame = FaceFrame(shape)
  return bothSides(frame, (2.0, -1.9, -2.7), (0.9, 1.4, 1.0), (0.5 * value, 0.0, 0.0))


def jawCorner(shape, value):
  frame = FaceFrame(shape)
  return bothSides(frame, (1.95, -2.1, -2.9), (0.8, 1.2, 0.8), (0.0, -0.2 * value, -0.5 * value))


def cheekHollow(shape, value):
  frame = FaceFrame(shape)
  return bothSides(frame, (1.75, -0.3, -2.0), (0.7, 1.0, 0.8), (-0.4 * value, -0.15 * value, 0.0))


def cheekbone(shape, value):
  frame = FaceFrame(shape)
  return bothSides(frame, (2.0, -0.3, -0.9), (0.6, 1.0, 0.5), (0.3 * value, 0.15 * value, 0.0))


def faceFlat(shape, value):
  frame = FaceFrame(shape)
  return bothSides(frame, (1.75, 0.1, -0.6), (0.7, 0.9, 1.3), (0.0, 0.4 * value, 0.0))


def headSize(shape, value):
  frame = FaceFrame(shape)
  return scaled(frame.head, shape.center("joint-head"), (value, value, value))


def shoulderWidth(shape, value):
  count = len(shape.coordinates)
  left = makehuman.boneMask(count, makehuman.boneFamily("clavicle.L"))
  right = makehuman.boneMask(count, makehuman.boneFamily("clavicle.R"))
  reach = value * shape.center("joint-l-shoulder")[0]
  step = (left - right)[:, None] * numpy.array([reach, 0.0, 0.0])
  return lambda coordinates: coordinates + step


registry = {
  "mouthWidth": targetRecipe({"mouth/mouth-scale-horiz-incr": 1.0}, {"mouth/mouth-scale-horiz-decr": 1.0}),
  "lipFullness": targetRecipe(
    {"mouth/mouth-upperlip-volume-incr": 1.0, "mouth/mouth-lowerlip-volume-incr": 1.0, "mouth/mouth-upperlip-height-incr": 0.5, "mouth/mouth-lowerlip-height-incr": 0.5},
    {"mouth/mouth-upperlip-volume-decr": 1.0, "mouth/mouth-lowerlip-volume-decr": 1.0, "mouth/mouth-upperlip-height-decr": 0.5, "mouth/mouth-lowerlip-height-decr": 0.5}),
  "noseStraight": targetRecipe({"nose/nose-hump-decr": 0.5, "nose/nose-greek-incr": 1.0}, {"nose/nose-hump-incr": 0.5, "nose/nose-greek-decr": 1.0}),
  "noseScale": targetRecipe({"nose/nose-scale-vert-incr": 1.0}, {"nose/nose-scale-vert-decr": 1.0}),
  "noseTipDrop": targetRecipe({"nose/nose-point-down": 1.0}, {"nose/nose-point-up": 1.0}),
  **bodySliders.unsided,
  "eyeSpacing": eyeSpacing,
  "eyeWidth": eyeWidth,
  "eyeNarrow": eyeNarrow,
  "eyeSlant": eyeSlant,
  "browRidge": browRidge,
  "noseBridge": noseBridge,
  "noseForward": noseForward,
  "noseLength": noseLength,
  "noseWidth": noseWidth,
  "mouthForward": mouthForward,
  "foreheadSlope": foreheadSlope,
  "cheekbone": cheekbone,
  "cheekHollow": cheekHollow,
  "faceFlat": faceFlat,
  "jawWidth": jawWidth,
  "jawCorner": jawCorner,
  "chinWidth": chinWidth,
  "chinForward": chinForward,
  "chinLength": chinLength,
  "faceLength": faceLength,
  "headSize": headSize,
  "shoulderWidth": shoulderWidth,
}

sided = bodySliders.sided
sides = ("L", "R")
reach = 2.0


def known(name):
  """Whether data may name this slider; a sided slider may carry .L or .R for one side."""
  stem, dot, side = name.rpartition(".")
  return name in registry or name in features or name in sided or (dot == "." and side in sides and stem in sided)


features = {
  "irisSize": 0.36,
  "irisRim": 0.16,
  "pupilSize": 0.36,
  "lidLine": 0.0022,
  "browThickness": 0.2,
  "browGap": 0.14,
  "browSlant": 0.1,
  "browArch": 0.04,
  "browLength": 1.3,
  "shadeSmooth": 0.0,
  "shadeUnderBrow": 0.0,
  "shadeNoseSide": 0.0,
  "shadeCheek": 0.0,
  "shadeUnderLip": 0.0,
  "shadeUnderNose": 0.0,
}
