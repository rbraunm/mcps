"""Everything below the jaw. A girth's value is a share of the limb's radius, a length's a share of the length; a recipe's value 1 is the whole MakeHuman target."""
import numpy
from . import makehuman
from .shape import bell, smoothStep

sideLetters = {"L": "l", "R": "r"}
sideSigns = {"L": 1.0, "R": -1.0}
segments = {
  "upperArm": ("joint-{}-shoulder", "joint-{}-elbow", "upperarm01.{}", ("upperarm01.{}", "upperarm02.{}"), "lowerarm01.{}"),
  "forearm": ("joint-{}-elbow", "joint-{}-hand", "upperarm01.{}", ("lowerarm01.{}", "lowerarm02.{}"), "wrist.{}"),
  "thigh": ("joint-{}-upper-leg", "joint-{}-knee", "upperleg01.{}", ("upperleg01.{}", "upperleg02.{}"), "lowerleg01.{}"),
  "shin": ("joint-{}-knee", "joint-{}-ankle", "upperleg01.{}", ("lowerleg01.{}", "lowerleg02.{}"), "foot.{}"),
}
around = None
front = (0.0, -1.0, 0.0)
back = (0.0, 1.0, 0.0)
outer = (1.0, 0.0, 0.0)
inner = (-1.0, 0.0, 0.0)
thumb = 1
fingers = (2, 3, 4, 5)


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


def moving(step):
  return lambda coordinates: coordinates + step


def girth(name, center, spread, toward=around):
  """A slider that thickens a limb around one place along a segment, all round or toward one side."""
  def slider(shape, value, side):
    segment = Segment(shape, name, side)
    weights = numpy.exp(-((segment.along - center) / spread) ** 2) * segment.limb
    if toward is not None:
      direction = numpy.array(toward) * (sideSigns[side], 1.0, 1.0)
      direction = direction - (direction @ segment.axis) * segment.axis
      direction /= numpy.linalg.norm(direction)
      reach = numpy.linalg.norm(segment.spokes, axis=1)
      facing = numpy.clip(segment.spokes @ direction / numpy.maximum(reach, 1e-9), 0.0, 1.0)
      weights = weights * facing * facing
    step = segment.spokes * (weights * value)[:, None]
    ownHalf = (shape.coordinates[:, 0] * sideSigns[side] > 0.0) & (step[:, 0] * sideSigns[side] < 0.0)
    step[ownHalf, 0] *= smoothStep(0.0, 0.05, numpy.abs(shape.coordinates[ownHalf, 0]))
    return moving(step)
  return slider


def lengthOf(name):
  """A slider that lengthens a segment: its own vertices stretch along it and everything beyond moves with its far joint."""
  def slider(shape, value, side):
    segment = Segment(shape, name, side)
    carried = segment.beyond + segment.own * numpy.clip(segment.along, 0.0, 1.0)
    return moving(numpy.outer(numpy.clip(carried, 0.0, 1.0) * value * segment.length, segment.axis))
  return slider


def recipeOf(positive, negative):
  """A slider made of MakeHuman targets, one recipe for values above zero and one for values below; ? in a name stands for the side."""
  def slider(shape, value, side=None):
    recipe = positive if value > 0 else negative
    weights = {name if side is None else name.replace("?", sideLetters[side]): gain * abs(value) for name, gain in recipe.items()}

    def operation(coordinates):
      shaped = coordinates.copy()
      makehuman.addTargets(shaped, weights)
      return shaped
    return operation
  return slider


def pair(name, gain=1.0):
  return recipeOf({f"{name}-incr": gain}, {f"{name}-decr": gain})


class Shoulder:
  """How far each vertex goes with the shoulder joint: nothing at the inner end of the collarbone, wholly from the joint outward."""

  def __init__(self, shape, side):
    letter = sideLetters[side]
    count = len(shape.coordinates)
    self.root = shape.center(f"joint-{letter}-clavicle")
    self.joint = shape.center(f"joint-{letter}-shoulder")
    self.half = abs(self.joint[0])
    girdle = makehuman.boneMask(count, makehuman.boneFamily(f"clavicle.{side}"))
    arm = makehuman.boneMask(count, makehuman.boneFamily(f"upperarm01.{side}"))
    outward = (shape.coordinates[:, 0] - self.root[0]) / (self.joint[0] - self.root[0])
    self.carried = numpy.clip(arm + (girdle - arm) * smoothStep(0.0, 1.0, outward), 0.0, 1.0)


def shoulderMoving(direction):
  def slider(shape, value, side):
    shoulder = Shoulder(shape, side)
    step = numpy.array(direction) * (sideSigns[side], 1.0, 1.0) * value * shoulder.half
    return moving(numpy.outer(shoulder.carried, step))
  return slider


def shoulderRoundness(shape, value, side):
  """Below zero the shoulder's outer corner stands out square, above zero it falls away in a round."""
  shoulder = Shoulder(shape, side)
  corner = shoulder.joint + numpy.array([0.18 * sideSigns[side], 0.0, 0.26]) * shoulder.half
  weights = bell(shape.coordinates, corner, numpy.array([0.36, 0.45, 0.3]) * shoulder.half)
  return moving(numpy.outer(weights * -value * 0.16 * shoulder.half, numpy.array([0.6 * sideSigns[side], 0.0, 0.8])))


def collarbone(shape, value, side):
  """The ridge of the collarbone, with the hollows above and below it."""
  letter = sideLetters[side]
  root, joint = shape.center(f"joint-{letter}-clavicle"), shape.center(f"joint-{letter}-shoulder")
  axis = joint - root
  length = numpy.linalg.norm(axis)
  axis /= length
  along = (shape.coordinates - root) @ axis / length
  off = shape.coordinates - root - numpy.outer(along * length, axis)
  isFront = smoothStep(-0.01, 0.02, root[1] - shape.coordinates[:, 1] + 0.05)
  run = smoothStep(-0.05, 0.15, along) * smoothStep(-0.95, -0.7, -along)
  height = off[:, 2] / length
  profile = numpy.exp(-((height - 0.02) / 0.05) ** 2) - 0.55 * numpy.exp(-((height - 0.14) / 0.06) ** 2) - 0.3 * numpy.exp(-((height + 0.12) / 0.06) ** 2)
  weights = run * isFront * profile * value * 0.06 * length
  return moving(numpy.outer(weights, numpy.array([0.0, -0.8, 0.6])))


def trapezius(shape, value, side):
  neck = shape.center("joint-neck")
  shoulder = shape.center(f"joint-{sideLetters[side]}-shoulder")
  half = abs(shoulder[0] - neck[0])
  place = numpy.array([neck[0] + (shoulder[0] - neck[0]) * 0.42, neck[1] + 0.12 * half, max(neck[2], shoulder[2])])
  weights = bell(shape.coordinates, place, numpy.array([0.45, 0.4, 0.45]) * half)
  return moving(numpy.outer(weights * value * half, numpy.array([0.0, 0.1, 1.0])))


class Hand:
  """The hand's own directions, and how far each finger's vertices belong to it."""

  def __init__(self, shape, side):
    self.shape = shape
    self.side = side
    self.letter = sideLetters[side]
    self.count = len(shape.coordinates)
    self.pivot = shape.center(f"joint-{self.letter}-hand")
    self.whole = makehuman.boneMask(self.count, makehuman.boneFamily(f"wrist.{side}"))
    self.fingers = {finger: makehuman.boneMask(self.count, makehuman.boneFamily(f"finger{finger}-1.{side}")) for finger in (thumb, *fingers)}
    self.palm = numpy.clip(self.whole - sum(self.fingers.values()), 0.0, 1.0)
    across = self.joint(2, 1) - self.joint(5, 1)
    self.across = across / numpy.linalg.norm(across)
    out = (self.joint(3, 1) + self.joint(4, 1)) / 2.0 - self.pivot
    self.length = numpy.linalg.norm(out)
    normal = numpy.cross(out, self.across)
    self.back = normal / numpy.linalg.norm(normal)
    bulge = self.joint(3, 2) - (self.joint(3, 1) + self.joint(3, 4)) / 2.0
    if bulge @ self.back < 0.0:
      self.back = -self.back

  def joint(self, finger, number):
    return self.shape.center(f"joint-{self.letter}-finger-{finger}-{number}")

  def piece(self, finger, number):
    """Weights of the finger's vertices from this piece on, where they lie along it, and their spokes from its axis."""
    beyond = numpy.zeros(self.count)
    for later in range(number + 1, 4):
      beyond += makehuman.boneMask(self.count, [f"finger{finger}-{later}.{self.side}"])
    own = makehuman.boneMask(self.count, [f"finger{finger}-{number}.{self.side}"])
    start, end = self.joint(finger, number), self.joint(finger, number + 1)
    axis = end - start
    along = (self.shape.coordinates - start) @ axis / (axis @ axis)
    return own, beyond, along, self.shape.coordinates - start - numpy.outer(along, axis), axis


  def fingerSides(self, finger, axis):
    """A finger piece's own directions: along it, its back, and its side; the thumb's back looks away from the little finger's root."""
    along = axis / numpy.linalg.norm(axis)
    back = self.back if finger != thumb else self.joint(thumb, 4) - self.joint(5, 1)
    back = back - (back @ along) * along
    back /= numpy.linalg.norm(back)
    side = numpy.cross(along, back)
    return numpy.stack([along, back, side * numpy.sign(side @ self.across) if finger != thumb else side])

  def solids(self):
    """The hand's box-like parts: each one's vertex weights and its three directions."""
    out = (self.joint(3, 1) + self.joint(4, 1)) / 2.0 - self.pivot
    parts = [(self.palm, self.fingerSides(3, out))]
    for finger in (thumb, *fingers):
      for number in (1, 2, 3):
        own, _, _, _, axis = self.piece(finger, number)
        parts.append((own, self.fingerSides(finger, axis)))
    return parts


def handPlanes(shape, value, side):
  """Squares the round fingers into boxes with flat backs and sides."""
  hand = Hand(shape, side)
  step = numpy.zeros((hand.count, 3))
  for finger in (thumb, *fingers):
    for number in (1, 2, 3):
      own, _, along, spokes, axis = hand.piece(finger, number)
      _, backward, sideward = hand.fingerSides(finger, axis)
      high, wide = spokes @ backward, spokes @ sideward
      reach = numpy.maximum(numpy.hypot(high, wide), 1e-9)
      box = 1.0 / ((numpy.abs(high) / reach) ** 4 + (numpy.abs(wide) / reach) ** 4) ** 0.25
      open_ = smoothStep(-0.1, 0.4, along) if number == 1 else 1.0
      step += (numpy.outer(high, backward) + numpy.outer(wide, sideward)) * (own * open_ * (box * 0.94 - 1.0) * value)[:, None]
  return moving(step)


def fingersLong(which):
  def slider(shape, value, side):
    hand = Hand(shape, side)
    step = numpy.zeros((hand.count, 3))
    for finger in which:
      for number in (1, 2, 3):
        own, beyond, along, _, axis = hand.piece(finger, number)
        step += numpy.outer((beyond + own * numpy.clip(along, 0.0, 1.0)) * value, axis)
    return moving(step)
  return slider


def fingersThick(which, first, last):
  """Thickens fingers by a share that goes from first at the root to last at the tip."""
  def slider(shape, value, side):
    hand = Hand(shape, side)
    step = numpy.zeros((hand.count, 3))
    for finger in which:
      for number in (1, 2, 3):
        own, _, along, spokes, _ = hand.piece(finger, number)
        share = (number - 1 + numpy.clip(along, 0.0, 1.0)) / 3.0
        ends = smoothStep(-0.2, 0.5, along) if number == 1 else 1.0
        step += spokes * (own * ends * (first + (last - first) * share) * value)[:, None]
    return moving(step)
  return slider


def knuckles(shape, value, side):
  """Bony joints: the row at the back of the hand stands up, the finger joints thicken and the stretches between them thin."""
  hand = Hand(shape, side)
  step = numpy.zeros((hand.count, 3))
  for finger in fingers:
    lift = bell(shape.coordinates, hand.joint(finger, 1) + hand.back * 0.11 * hand.length, 0.11 * hand.length) * hand.whole
    step += numpy.outer(lift * value * 0.05 * hand.length, hand.back)
  for finger in (thumb, *fingers):
    for number in (1, 2, 3):
      own, _, along, spokes, _ = hand.piece(finger, number)
      swell = numpy.where(number == 1, 0.0, numpy.exp(-((along - 0.0) / 0.2) ** 2)) + numpy.where(number == 3, 0.0, numpy.exp(-((along - 1.0) / 0.2) ** 2))
      waist = numpy.exp(-((along - 0.5) / 0.2) ** 2)
      step += spokes * (own * (0.22 * swell - 0.12 * waist) * value)[:, None]
  return moving(step)


def handSize(shape, value, side):
  hand = Hand(shape, side)
  return lambda coordinates: coordinates + (coordinates - hand.pivot) * (hand.whole * value)[:, None]


def palmWidth(shape, value, side):
  hand = Hand(shape, side)
  offsets = hand.palm * ((shape.coordinates - hand.pivot) @ hand.across)
  for finger, mask in hand.fingers.items():
    offsets += mask * ((hand.joint(finger, 1) - hand.pivot) @ hand.across)
  return moving(numpy.outer(offsets * value, hand.across))


def palmThickness(shape, value, side):
  hand = Hand(shape, side)
  middle = (hand.pivot + hand.joint(3, 1)) / 2.0
  return moving(numpy.outer(hand.palm * ((shape.coordinates - middle) @ hand.back) * value, hand.back))


def footScaled(axis):
  def slider(shape, value, side):
    count = len(shape.coordinates)
    foot = makehuman.boneMask(count, makehuman.boneFamily(f"foot.{side}"))
    pivot = shape.center(f"joint-{sideLetters[side]}-ankle").copy()
    sole = shape.coordinates[shape.groups["body"], 2].min()
    pivot[2] = sole
    spread = numpy.outer(foot * value, axis)
    return lambda coordinates: coordinates + (coordinates - pivot) * spread
  return slider


class Trunk:
  """Heights along the trunk: 0 at the hip joints, 1 at the root of the neck."""

  def __init__(self, shape):
    count = len(shape.coordinates)
    self.low = shape.center("joint-l-upper-leg")[2]
    self.high = shape.center("joint-neck")[2]
    self.length = self.high - self.low
    self.up = (shape.coordinates[:, 2] - self.low) / self.length
    self.arms = sum(makehuman.boneMask(count, makehuman.boneFamily(f"upperarm01.{side}")) for side in sideLetters)
    self.legs = sum(makehuman.boneMask(count, makehuman.boneFamily(f"upperleg01.{side}")) for side in sideLetters)
    self.shoulderUp = (shape.center("joint-l-shoulder")[2] - self.low) / self.length

  def carrying(self, profile):
    """A profile of the height for the trunk; the arms go with the height of the shoulder joint, the legs stay."""
    return (profile(self.up) * (1.0 - self.arms) + profile(self.shoulderUp) * self.arms) * (1.0 - numpy.clip(self.legs, 0.0, 1.0))


def trunkScaled(center, spread, axis):
  """A slider that widens or deepens the trunk round one height without moving the arms."""
  def slider(shape, value):
    trunk = Trunk(shape)
    count = len(shape.coordinates)
    middle = shape.coordinates.copy()
    skin = numpy.zeros(count, dtype=bool)
    skin[shape.groups["body"]] = True
    own = skin & (trunk.arms + trunk.legs < 0.1)
    heights = numpy.linspace(0.0, 1.1, 12)
    depths = []
    for height in heights:
      band = shape.coordinates[own & (abs(trunk.up - height) < 0.06), 1]
      depths.append((band.min() + band.max()) / 2.0)
    middle[:, 0] = 0.0
    middle[:, 1] = numpy.interp(trunk.up, heights, depths)
    head = makehuman.boneMask(count, makehuman.boneFamily("neck01"))
    shoulders = sum(Shoulder(shape, side).carried for side in sideLetters)
    weights = numpy.exp(-((trunk.up - center) / spread) ** 2) * (1.0 - numpy.clip(shoulders + head, 0.0, 1.0))
    return moving((shape.coordinates - middle) * numpy.outer(weights * value, axis))
  return slider


def posture(shape, value):
  """Above zero the chest is carried high and the head back, below zero the upper back rounds and the neck hangs forward."""
  trunk = Trunk(shape)
  forward = trunk.carrying(lambda up: 0.05 * numpy.exp(-((up - 0.72) / 0.22) ** 2) - 0.09 * smoothStep(0.72, 1.12, up))
  return moving(numpy.outer(forward * value * trunk.length, numpy.array([0.0, -1.0, 0.0])))


def spineCurve(shape, value):
  """The S of the spine seen from the side: above zero a hollow small of the back under a rounded upper back, below zero a straight one."""
  trunk = Trunk(shape)
  forward = trunk.carrying(lambda up: 0.07 * numpy.exp(-((up - 0.3) / 0.2) ** 2) - 0.05 * numpy.exp(-((up - 0.8) / 0.2) ** 2))
  return moving(numpy.outer(forward * value * trunk.length, numpy.array([0.0, -1.0, 0.0])))


def headOnNeck(shape):
  """How far each vertex goes with the head: nothing at the neck's root, wholly from the head joint upward."""
  count = len(shape.coordinates)
  head = makehuman.boneMask(count, makehuman.boneFamily("head"))
  neck = makehuman.boneMask(count, ("neck01", "neck02", "neck03"))
  low, high = shape.center("joint-neck"), shape.center("joint-head")
  axis = high - low
  along = numpy.clip((shape.coordinates - low) @ axis / (axis @ axis), 0.0, 1.0)
  return numpy.clip(head + neck * along, 0.0, 1.0), axis


def neckScaled(axis):
  def slider(shape, value):
    count = len(shape.coordinates)
    neck = makehuman.boneMask(count, ("neck01", "neck02", "neck03"))
    low, high = shape.center("joint-neck"), shape.center("joint-head")
    along = (shape.coordinates[:, 2] - low[2]) / (high[2] - low[2])
    middle = low + numpy.outer(numpy.clip(along, 0.0, 1.0), high - low)
    weights = numpy.clip(neck, 0.0, 1.0) * smoothStep(-0.35, 0.35, along)
    return moving((shape.coordinates - middle) * numpy.outer(weights * value, axis))
  return slider


def neckLength(shape, value):
  carried, axis = headOnNeck(shape)
  return moving(numpy.outer(carried * value, axis))


def neckForward(shape, value):
  carried, axis = headOnNeck(shape)
  return moving(numpy.outer(carried * value * numpy.linalg.norm(axis), numpy.array([0.0, -1.0, 0.0])))


sided = {
  "shoulderWidth": (shoulderMoving(outer), 0.26),
  "shoulderHeight": (shoulderMoving((0.0, 0.0, 1.0)), 0.35),
  "shoulderForward": (shoulderMoving(front), 0.25),
  "shoulderRoundness": (shoulderRoundness, 1.0),
  "shoulderCap": (pair("arms/?-upperarm-shoulder-muscle"), 1.5),
  "collarbone": (collarbone, 1.0),
  "trapezius": (trapezius, 0.35),
  "bicep": (girth("upperArm", 0.55, 0.24, front), 0.5),
  "tricep": (girth("upperArm", 0.45, 0.28, back), 0.5),
  "upperArmGirth": (girth("upperArm", 0.55, 0.4), 0.4),
  "elbow": (girth("forearm", 0.0, 0.14), 0.3),
  "forearm": (girth("forearm", 0.26, 0.24), 0.5),
  "wrist": (girth("forearm", 1.0, 0.16), 0.35),
  "handSize": (handSize, 0.3),
  "palmWidth": (palmWidth, 0.35),
  "palmThickness": (palmThickness, 0.5),
  "handPlanes": (handPlanes, 1.0),
  "knuckles": (knuckles, 1.5),
  "fingerLength": (fingersLong(fingers), 0.35),
  "fingerThickness": (fingersThick(fingers, 1.0, 1.0), 0.4),
  "fingerTaper": (fingersThick(fingers, 0.3, -1.0), 0.5),
  "thumbLength": (fingersLong((thumb,)), 0.25),
  "thumbThickness": (fingersThick((thumb,), 1.0, 1.0), 0.4),
  "thigh": (girth("thigh", 0.4, 0.35), 0.3),
  "thighFront": (girth("thigh", 0.5, 0.3, front), 0.5),
  "thighBack": (girth("thigh", 0.45, 0.32, back), 0.5),
  "thighInner": (girth("thigh", 0.3, 0.28, inner), 0.4),
  "thighOuter": (girth("thigh", 0.35, 0.32, outer), 0.5),
  "knee": (girth("shin", 0.0, 0.12), 0.3),
  "calf": (girth("shin", 0.3, 0.22, back), 0.6),
  "shinGirth": (girth("shin", 0.5, 0.45), 0.35),
  "ankle": (girth("shin", 0.95, 0.12), 0.3),
  "footSize": (footScaled((1.0, 1.0, 1.0)), 0.3),
  "footLength": (footScaled((0.0, 1.0, 0.0)), 0.3),
  "footWidth": (footScaled((1.0, 0.0, 0.0)), 0.3),
  "upperArmLength": (lengthOf("upperArm"), 0.25),
  "forearmLength": (lengthOf("forearm"), 0.25),
  "thighLength": (lengthOf("thigh"), 0.25),
  "shinLength": (lengthOf("shin"), 0.25),
}

unsided = {
  "chest": (pair("torso/torso-muscle-pectoral"), 1.5),
  "backWidth": (pair("torso/torso-muscle-dorsi"), 1.5),
  "chestWidth": (trunkScaled(0.72, 0.26, (1.0, 0.0, 0.0)), 0.2),
  "chestDepth": (trunkScaled(0.74, 0.26, (0.0, 1.0, 0.0)), 0.3),
  "lowerRibs": (trunkScaled(0.5, 0.16, (1.0, 0.5, 0.0)), 0.3),
  "waistWidth": (trunkScaled(0.3, 0.17, (1.0, 0.0, 0.0)), 0.3),
  "waistDepth": (trunkScaled(0.3, 0.17, (0.0, 1.0, 0.0)), 0.35),
  "belly": (recipeOf({"stomach/stomach-pregnant-incr": 0.35, "stomach/stomach-tone-decr": 0.6}, {"stomach/stomach-tone-incr": 1.0}), 1.5),
  "hips": (recipeOf({"hip/hip-scale-horiz-incr": 1.0, "torso/measure-hips-circ-incr": 0.5}, {"hip/hip-scale-horiz-decr": 1.0, "torso/measure-hips-circ-decr": 0.5}), 1.5),
  "buttocks": (pair("buttocks/buttocks-volume"), 1.2),
  "torsoLength": (pair("torso/torso-scale-vert"), 1.5),
  "chestTaper": (pair("torso/torso-vshape"), 1.5),
  "breastSpacing": (pair("breast/breast-dist"), 1.0),
  "breastHeight": (recipeOf({"breast/breast-trans-up": 1.0}, {"breast/breast-trans-down": 1.0}), 1.0),
  "breastFullness": (recipeOf({"breast/breast-volume-vert-up": 1.0}, {"breast/breast-volume-vert-down": 1.0}), 1.0),
  "neckWidth": (neckScaled((1.0, 0.0, 0.0)), 0.4),
  "neckDepth": (neckScaled((0.0, 1.0, 0.0)), 0.5),
  "neckLength": (neckLength, 0.45),
  "neckForward": (neckForward, 0.5),
  "posture": (posture, 1.0),
  "spineCurve": (spineCurve, 1.0),
}
