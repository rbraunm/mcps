import numpy
from . import makehuman

sideLetters = {"L": "l", "R": "r"}
segments = {
  "upperArm": ("joint-{}-shoulder", "joint-{}-elbow", "upperarm01.{}", ("upperarm01.{}", "upperarm02.{}"), "lowerarm01.{}"),
  "forearm": ("joint-{}-elbow", "joint-{}-hand", "upperarm01.{}", ("lowerarm01.{}", "lowerarm02.{}"), "wrist.{}"),
  "thigh": ("joint-{}-upper-leg", "joint-{}-knee", "upperleg01.{}", ("upperleg01.{}", "upperleg02.{}"), "lowerleg01.{}"),
  "shin": ("joint-{}-knee", "joint-{}-ankle", "upperleg01.{}", ("lowerleg01.{}", "lowerleg02.{}"), "foot.{}"),
}
around = None
front = numpy.array([0.0, -1.0, 0.0])
back = numpy.array([0.0, 1.0, 0.0])


class Segment:
  """A stretch of a limb between two joints: where each vertex of the limb lies along it and away from its axis."""

  def __init__(self, shape, name, side):
    startJoint, endJoint, limbRoot, bones, distal = segments[name]
    self.start = shape.center(startJoint.format(sideLetters[side]))
    self.end = shape.center(endJoint.format(sideLetters[side]))
    count = len(shape.coordinates)
    self.limb = makehuman.boneMask(count, makehuman.boneFamily(limbRoot.format(side)))
    self.own = makehuman.boneMask(count, [bone.format(side) for bone in bones])
    self.beyond = makehuman.boneMask(count, makehuman.boneFamily(distal.format(side)))
    self.length = numpy.linalg.norm(self.end - self.start)
    self.axis = (self.end - self.start) / self.length
    self.along = (shape.coordinates - self.start) @ self.axis / self.length
    self.spokes = shape.coordinates - (self.start + numpy.outer(self.along * self.length, self.axis))


def girth(name, center, spread, toward=around, gain=1.0):
  """A slider that thickens a limb around one place along a segment, all round or toward one side."""
  def slider(shape, value, side):
    segment = Segment(shape, name, side)
    weights = numpy.exp(-((segment.along - center) / spread) ** 2) * segment.limb
    if toward is not None:
      reach = numpy.linalg.norm(segment.spokes, axis=1)
      facing = numpy.clip(segment.spokes @ toward / numpy.maximum(reach, 1e-9), 0.0, 1.0)
      weights = weights * facing * facing
    step = segment.spokes * (weights * value * gain)[:, None]
    return lambda coordinates: coordinates + step
  return slider


def lengthOf(name):
  """A slider that lengthens a segment: its own vertices stretch along it and everything beyond moves with its far joint."""
  def slider(shape, value, side):
    segment = Segment(shape, name, side)
    carried = segment.beyond + segment.own * numpy.clip(segment.along, 0.0, 1.0)
    step = numpy.outer(numpy.clip(carried, 0.0, 1.0) * value * segment.length, segment.axis)
    return lambda coordinates: coordinates + step
  return slider


def sidedRecipe(positive, negative):
  """A slider made of MakeHuman targets that exist per side (their names carry ? for the side)."""
  def slider(shape, value, side):
    recipe = positive if value > 0 else negative
    weights = {name.replace("?", sideLetters[side]): gain * abs(value) for name, gain in recipe.items()}

    def operation(coordinates):
      shaped = coordinates.copy()
      makehuman.addTargets(shaped, weights)
      return shaped
    return operation
  return slider


def handSize(shape, value, side):
  mask = makehuman.boneMask(len(shape.coordinates), makehuman.boneFamily(f"wrist.{side}"))
  pivot = shape.center(f"joint-{sideLetters[side]}-hand")
  spread = (mask * value)[:, None]
  return lambda coordinates: coordinates + (coordinates - pivot) * spread


def palmWidth(shape, value, side):
  letter = sideLetters[side]
  mask = makehuman.boneMask(len(shape.coordinates), makehuman.boneFamily(f"wrist.{side}"))
  pivot = shape.center(f"joint-{letter}-hand")
  across = shape.center(f"joint-{letter}-finger-2-1") - shape.center(f"joint-{letter}-finger-5-1")
  across /= numpy.linalg.norm(across)
  spread = mask * value
  return lambda coordinates: coordinates + numpy.outer(((coordinates - pivot) @ across) * spread, across)


def trapezius(shape, value, side):
  sign = 1.0 if side == "L" else -1.0
  neck = shape.center("joint-neck")
  shoulder = shape.center(f"joint-{sideLetters[side]}-shoulder")
  place = neck + (shoulder - neck) * 0.42 + numpy.array([0.0, 0.02, 0.035])
  radius = numpy.array([abs(shoulder[0] - neck[0]) * 0.45, 0.06, 0.05])
  scaled = (shape.coordinates - place) / radius
  weights = numpy.exp(-(scaled * scaled).sum(axis=1))
  step = weights[:, None] * numpy.array([0.0, 0.004, 0.03]) * value
  return lambda coordinates: coordinates + step


def neckLength(shape, value):
  head = makehuman.boneMask(len(shape.coordinates), makehuman.boneFamily("head"))
  neck = makehuman.boneMask(len(shape.coordinates), ("neck01", "neck02", "neck03"))
  low = shape.center("joint-neck")
  high = shape.center("joint-head")
  axis = high - low
  span = numpy.linalg.norm(axis)
  axis /= span
  along = numpy.clip((shape.coordinates - low) @ axis / span, 0.0, 1.0)
  step = numpy.outer(numpy.clip(head + neck * along, 0.0, 1.0) * value * span, axis)
  return lambda coordinates: coordinates + step


def unsidedRecipe(positive, negative):
  """A slider made of MakeHuman targets: one recipe for values above zero, one for values below."""
  def slider(shape, value):
    recipe = positive if value > 0 else negative
    weights = {name: gain * abs(value) for name, gain in recipe.items()}

    def operation(coordinates):
      shaped = coordinates.copy()
      makehuman.addTargets(shaped, weights)
      return shaped
    return operation
  return slider


def pair(name, gain=1.0):
  return {f"{name}-incr": gain}, {f"{name}-decr": gain}


sided = {
  "shoulderCap": sidedRecipe(*pair("arms/?-upperarm-shoulder-muscle")),
  "upperArmMuscle": sidedRecipe(*pair("arms/?-upperarm-muscle")),
  "upperArmFat": sidedRecipe(*pair("arms/?-upperarm-fat")),
  "forearmMuscle": sidedRecipe(*pair("arms/?-lowerarm-muscle")),
  "forearmFat": sidedRecipe(*pair("arms/?-lowerarm-fat")),
  "thighMuscle": sidedRecipe(*pair("legs/?-upperleg-muscle")),
  "thighFat": sidedRecipe(*pair("legs/?-upperleg-fat")),
  "calfMuscle": sidedRecipe(*pair("legs/?-lowerleg-muscle")),
  "calfFat": sidedRecipe(*pair("legs/?-lowerleg-fat")),
  "fingerLength": sidedRecipe(*pair("hands/?-hand-fingers-length")),
  "fingerThickness": sidedRecipe(*pair("hands/?-hand-fingers-diameter")),
  "footSize": sidedRecipe(*pair("feet/?-foot-scale")),
  "footWidth": sidedRecipe(*pair("feet/?-foot-scale-horiz")),
  "bicep": girth("upperArm", 0.45, 0.3, front, 0.5),
  "tricep": girth("upperArm", 0.5, 0.32, back, 0.5),
  "upperArmGirth": girth("upperArm", 0.5, 0.45),
  "elbow": girth("forearm", 0.0, 0.14),
  "forearm": girth("forearm", 0.28, 0.24),
  "forearmGirth": girth("forearm", 0.5, 0.45),
  "wrist": girth("forearm", 1.0, 0.16),
  "thigh": girth("thigh", 0.4, 0.35),
  "thighFront": girth("thigh", 0.45, 0.32, front, 0.5),
  "thighBack": girth("thigh", 0.45, 0.32, back, 0.5),
  "knee": girth("shin", 0.0, 0.12),
  "calf": girth("shin", 0.3, 0.22, back, 0.6),
  "shinGirth": girth("shin", 0.5, 0.45),
  "ankle": girth("shin", 1.0, 0.12),
  "upperArmLength": lengthOf("upperArm"),
  "forearmLength": lengthOf("forearm"),
  "thighLength": lengthOf("thigh"),
  "shinLength": lengthOf("shin"),
  "handSize": handSize,
  "palmWidth": palmWidth,
  "trapezius": trapezius,
}

unsided = {
  "chest": unsidedRecipe(*pair("torso/torso-muscle-pectoral")),
  "backWidth": unsidedRecipe(*pair("torso/torso-muscle-dorsi")),
  "ribCage": unsidedRecipe({"torso/torso-scale-depth-incr": 0.6, "torso/measure-underbust-circ-incr": 1.0}, {"torso/torso-scale-depth-decr": 0.6, "torso/measure-underbust-circ-decr": 1.0}),
  "waist": unsidedRecipe(*pair("torso/measure-waist-circ")),
  "belly": unsidedRecipe({"stomach/stomach-pregnant-incr": 0.35, "stomach/stomach-tone-decr": 0.6}, {"stomach/stomach-tone-incr": 1.0}),
  "hips": unsidedRecipe({"hip/hip-scale-horiz-incr": 1.0, "torso/measure-hips-circ-incr": 0.5}, {"hip/hip-scale-horiz-decr": 1.0, "torso/measure-hips-circ-decr": 0.5}),
  "buttocks": unsidedRecipe(*pair("buttocks/buttocks-volume")),
  "torsoLength": unsidedRecipe(*pair("torso/torso-scale-vert")),
  "chestTaper": unsidedRecipe(*pair("torso/torso-vshape")),
  "neckWidth": unsidedRecipe({"neck/neck-scale-horiz-incr": 1.0, "neck/neck-scale-depth-incr": 1.0}, {"neck/neck-scale-horiz-decr": 1.0, "neck/neck-scale-depth-decr": 1.0}),
  "neckLength": neckLength,
}
