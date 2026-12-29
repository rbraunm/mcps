import math
import numpy
from . import meshData, skinDecal

limbs = {"forearm.R": ("lowerarm01.R", "lowerarm02.R"), "forearm.L": ("lowerarm01.L", "lowerarm02.L")}
lifts = {"ground": 0.0004, "ink": 0.0007, "body": 0.001, "trim": 0.0013}
castFrom = 0.15
stationsPerTurn = 48
groundColumns, groundRows = 48, 40
inkEdge = 0.0016


def build(figure):
  """Marks on the skin that move with it."""
  for mark in figure.who.marks:
    if mark["kind"] != "woundCreature":
      raise ValueError(f"{figure.who.name}: no mark of the kind {mark['kind']!r} can be made; the kinds are ['woundCreature']")
    woundCreature(figure, mark)


class Limb:
  """Places on the skin of a limb by the share of its length from its far joint and the angle round it."""

  def __init__(self, figure, name):
    if name not in limbs:
      raise KeyError(f"{figure.who.name}: a mark cannot go on {name!r}; the limbs are {sorted(limbs)}")
    upperBone, lowerBone = (figure.rig.data.bones[bone] for bone in limbs[name])
    self.skin = figure.skin
    self.far = numpy.array(lowerBone.tail_local)
    span = numpy.array(upperBone.head_local) - self.far
    self.length = numpy.linalg.norm(span)
    self.axis = span / self.length
    side = numpy.cross(self.axis, (0.0, 0.0, 1.0))
    self.side = side / numpy.linalg.norm(side)
    self.other = numpy.cross(self.axis, self.side)

  def at(self, share, angle, lift):
    foot = self.far + self.axis * self.length * share
    outward = self.side * math.cos(angle) + self.other * math.sin(angle)
    location, normal = self.skin.project(foot + outward * castFrom, -outward)
    return location + normal * lift

  def radius(self, share):
    foot = self.far + self.axis * self.length * share
    return numpy.mean([numpy.linalg.norm(self.at(share, angle, 0.0) - foot) for angle in numpy.linspace(0.0, 2.0 * math.pi, 8, endpoint=False)])


class Layers:
  """Flat shapes drawn on the unrolled limb (metres round it, metres along it) and laid on its skin, each in its own paint."""

  def __init__(self, limb, radius):
    self.limb = limb
    self.radius = radius
    self.vertices = []
    self.faces = []
    self.paints = []

  def strip(self, rows, paint):
    start, count = len(self.vertices), len(rows[0])
    for row in rows:
      self.vertices.extend(self.limb.at(along / self.limb.length, around / self.radius, lifts[paint]) for around, along in row)
    for index in range(len(rows) - 1):
      for column in range(count - 1):
        low = start + index * count + column
        self.faces.append((low, low + 1, low + count + 1, low + count))
        self.paints.append(paint)

  def ribbon(self, centers, halves, paint, columns=5):
    tangents = numpy.gradient(centers, axis=0)
    tangents /= numpy.linalg.norm(tangents, axis=1)[:, None]
    across = numpy.stack([-tangents[:, 1], tangents[:, 0]], axis=1)
    steps = numpy.linspace(-1.0, 1.0, columns)
    self.strip([[center + side * half * step for step in steps] for center, side, half in zip(centers, across, halves)], paint)

  def inked(self, centers, halves, paint):
    self.ribbon(centers, halves + inkEdge, "ink")
    self.ribbon(centers, halves, paint)


def hooked(root, direction, length, width, bend, count=9):
  """A curved tapering tongue from its root: a claw, a whisker, a flame of the mane."""
  share = numpy.linspace(0.0, 1.0, count)
  heading = math.atan2(direction[1], direction[0]) + bend * share
  steps = numpy.stack([numpy.cos(heading), numpy.sin(heading)], axis=1) * (length / (count - 1))
  centers = root + numpy.cumsum(steps, axis=0) - steps[0]
  return centers, width / 2.0 * (1.0 - share) ** 0.7 + 0.0002


def woundCreature(figure, mark):
  """A long creature wound round a limb on a ground of its own colour: a thick inked body with a mane of flames, legs with claws, its head curling back at the limb's far end."""
  limb = Limb(figure, mark["limb"])
  low, high = mark["from"] * limb.length, mark["to"] * limb.length
  radius = limb.radius(mark["from"] + 0.1)
  layers = Layers(limb, radius)
  round_ = 2.0 * math.pi * radius
  layers.strip([[(round_ * column / groundColumns, along) for column in range(groundColumns + 1)] for along in numpy.linspace(low - 0.006, high, groundRows)], "ground")
  count = int(stationsPerTurn * mark["turns"])
  share = numpy.linspace(0.0, 1.0, count + 1)
  angle = mark["startAngle"] + 2.0 * math.pi * mark["turns"] * share
  run = low + (high - low) * share
  sway = mark["sway"] * numpy.sin(2.0 * math.pi * mark["bends"] * share)
  centers = numpy.stack([angle * radius, run + sway], axis=1)
  halves = mark["width"] / 2.0 * (0.72 + 0.28 * numpy.sin(math.pi * numpy.clip(share * 1.15 + 0.1, 0.0, 1.0))) * numpy.clip((1.0 - share) * 6.0, 0.25, 1.0)
  tangents = numpy.gradient(centers, axis=0)
  tangents /= numpy.linalg.norm(tangents, axis=1)[:, None]
  across = numpy.stack([-tangents[:, 1], tangents[:, 0]], axis=1)
  width = mark["width"]
  for index in range(6, count - 8, 5):
    layers.inked(*hooked(centers[index] + across[index] * halves[index] * 0.6, across[index] - tangents[index] * 0.4, width * 0.75, width * 0.42, 0.9), "trim")
  for index in range(14, count - 10, 22):
    for sign in (-1.0,):
      root = centers[index] + across[index] * sign * halves[index] * 0.7
      bone, thick = hooked(root, across[index] * sign + tangents[index] * 0.7, width * 1.1, width * 0.6, 1.4)
      layers.inked(bone, thick, "body")
      for turn in (-0.8, 0.0, 0.8):
        layers.inked(*hooked(bone[-3], numpy.array([math.cos(turn), math.sin(turn)]) @ numpy.array([tangents[index], across[index] * sign]), width * 0.5, width * 0.2, 0.8), "trim")
  layers.inked(centers, halves, "body")
  layers.ribbon(centers + across * (halves * 0.45)[:, None], halves * 0.16, "ink", 2)
  for index in range(3, count - 4, 3):
    layers.ribbon(numpy.array([centers[index] - across[index] * halves[index], centers[index] - tangents[index] * halves[index] * 0.25, centers[index] + across[index] * halves[index] * 0.4]), numpy.full(3, 0.00045), "ink", 2)
  head = centers[0]
  forward, up = -tangents[0], across[0]
  neck, neckHalves = hooked(head + tangents[0] * width * 0.3, forward + up * 0.2, width * 1.5, width * 0.95, -0.7)
  for lift in (0.5, 0.1, -0.3):
    layers.inked(*hooked(head + up * halves[0] * lift, up * 1.1 - forward * 0.9, width * 1.0, width * 0.3, -0.5 + lift), "trim")
  layers.inked(neck, neckHalves, "body")
  layers.inked(*hooked(neck[4] + up * width * 0.12, up * 0.6 - forward, width * 0.8, width * 0.22, 0.4), "trim")
  eye = neck[4] + up * width * 0.12
  layers.ribbon(numpy.array([eye - forward * width * 0.16, eye, eye + forward * width * 0.16]), numpy.array([0.0003, width * 0.08, 0.0003]), "trim", 3)
  paintNames = list(lifts)
  item = skinDecal.meshObject(f"{figure.who.name}.{mark['name']}", layers.vertices, layers.faces, [figure.paint(mark["paints"][name]) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(paint) for paint in layers.paints])
  vertices = layers.vertices
  binding = figure.skin.bind(vertices, figure.coordinates())
  boneNames = [group.name for group in figure.body.vertex_groups if group.name in figure.rig.data.bones]
  for boneName, boneWeights in meshData.readWeights(figure.body, boneNames).items():
    weights = binding.blend(boneWeights)
    members = numpy.nonzero(weights > 1e-4)[0]
    if len(members):
      carried = item.vertex_groups.new(name=boneName)
      for member in members:
        carried.add([int(member)], float(weights[member]), "REPLACE")
  figure.followers.append((item, binding))
  return item
