import numpy
from . import bodySliders, faceMoves, makehuman


class FaceFrame:
  """Places on a head measured from the point between the eyes, in units of half the distance between them: across (to the person's left), forward, up."""

  def __init__(self, shape):
    left = shape.center("joint-l-eye")
    right = shape.center("joint-r-eye")
    self.origin = (left + right) / 2.0
    self.unit = (left[0] - right[0]) / 2.0
    self.head = makehuman.boneMask(len(shape.coordinates), makehuman.boneFamily("head"))

  def point(self, across, forward, up):
    return self.origin + numpy.array([across, -forward, up]) * self.unit


def moved(weights, offset):
  step = weights[:, None] * numpy.asarray(offset, dtype=float)
  return lambda coordinates: coordinates + step


def headSize(shape, value):
  """The whole head larger or smaller about its joint with the neck."""
  weights = makehuman.boneMask(len(shape.coordinates), makehuman.boneFamily("head"))[:, None] * value
  pivot = shape.center("joint-head")
  return lambda coordinates: coordinates + (coordinates - pivot) * weights


sides = ("L", "R")
headSizeReach = 0.4


def known(name):
  """Whether data may name this slider; a sided one may carry .L or .R for one side, added to the plain value."""
  stem, dot, side = name.rpartition(".")
  return name in faceMoves.moves or name == "headSize" or name in features or name in bodySliders.unsided or name in bodySliders.sided or (dot == "." and side in sides and stem in bodySliders.sided)


def requireReach(who, name, value, furthest):
  if abs(value) > furthest + 1e-9:
    raise ValueError(f"{who}: the slider {name} at {value:.3f}, all layers added up, is beyond its reach of {furthest}")


# What is drawn on the head rather than shaped: the neutral value the data's layers add to.
features = {
  "irisSize": 0.161,
  "irisRim": 0.16,
  "pupilSize": 0.31,
  "eyeLight": 1.0,
  "lidLine": 1.0,
  "lowerLidLine": 0.8,
  "lineForehead": 0.0,
  "lineFurrow": 0.0,
  "lineCrow": 0.0,
  "lineBag": 0.0,
  "lineSmile": 0.0,
  "lineCheek": 0.0,
  "lineWing": 0.0,
  "lineBrowEnds": 0.0,
  "bridgeLight": 0.0,
  "lineThroat": 0.0,
  "lineMouth": 1.0,
  "lineMouthEnds": 0.0,
  "lineMouthDrop": 0.0,
  "lineNails": 1.0,
  "lineKnuckles": 0.4,
  "lineTendons": 0.0,
  "linePalm": 1.0,
  "cheekPlane": 0.0,
  "socketShade": 0.0,
  "sideForward": 0.0,
  "fringeShade": 0.0,
  "shadeSmooth": 0.0,
}
