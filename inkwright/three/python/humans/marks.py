import math
import numpy
from . import skinDecal

limbs = {"forearm.R": ("lowerarm01.R", "lowerarm02.R"), "forearm.L": ("lowerarm01.L", "lowerarm02.L")}
lifts = {"ground": 0.001, "ink": 0.0014, "body": 0.0018, "trim": 0.0022}
castFrom = 0.15
stationStep = 0.0015
groundColumns, groundRows = 64, 60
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


def snake(layers, mark, start, low, high, hasHead, phase):
  width = mark["width"]
  count = int((high - low) / stationStep)
  share = numpy.linspace(0.0, 1.0, count + 1)
  run = low + (high - low) * share
  swing = 2.0 * math.pi * run / mark["wave"] + phase
  centers = numpy.stack([start + 2.0 * math.pi * layers.radius * mark["turns"] * share + mark["sway"] * numpy.sin(swing), run], axis=1)
  halves = width / 2.0 * numpy.clip((1.0 - share) * 6.0, 0.25, 1.0)
  tangents = numpy.gradient(centers, axis=0)
  tangents /= numpy.linalg.norm(tangents, axis=1)[:, None]
  across = numpy.stack([-tangents[:, 1], tangents[:, 0]], axis=1)
  every = lambda metres: max(int(metres / stationStep), 1)
  for index in range(every(0.012), count - every(0.02), every(0.011)):
    layers.inked(*hooked(centers[index] + across[index] * halves[index] * 0.5, across[index] - tangents[index] * 0.5, width * 0.95, width * 0.4, 1.3), "trim")
  for index in range(every(0.03), count - every(0.02), every(mark["wave"] * 0.75)):
    bone, thick = hooked(centers[index] - across[index] * halves[index] * 0.6, tangents[index] * 0.5 - across[index], width * 1.0, width * 0.6, -1.3)
    for turn in (-0.8, 0.0, 0.8):
      layers.inked(*hooked(bone[-3], math.cos(turn) * tangents[index] - math.sin(turn) * across[index], width * 0.6, width * 0.22, -0.8), "trim")
    layers.inked(bone, thick, "body")
  forward, up = -tangents[0], across[0]
  if hasHead:
    for lift in (0.6, 0.0, -0.6):
      layers.inked(*hooked(centers[0] + up * halves[0] * lift, up * (0.9 + lift) - forward * 0.8, width * 1.1, width * 0.35, 0.5 - lift), "trim")
  layers.inked(centers, halves, "body")
  layers.ribbon(centers - across * (halves * 0.5)[:, None], halves * 0.12, "ink", 2)
  for index in range(every(0.004), count - every(0.01), every(0.0045)):
    layers.ribbon(numpy.array([centers[index] - across[index] * halves[index] * 0.5, centers[index] - tangents[index] * halves[index] * 0.3, centers[index] + across[index] * halves[index] * 0.85]), numpy.full(3, 0.0003), "ink", 2)
  if hasHead:
    neck, thick = hooked(centers[0], forward, width * 1.5, width * 1.15, -1.6)
    layers.inked(neck, thick, "body")
    layers.inked(*hooked(neck[5] + up * width * 0.1, up * 0.7 + forward, width * 0.8, width * 0.2, -0.9), "trim")
    layers.ribbon(numpy.array([neck[3] - forward * width * 0.16, neck[3], neck[3] + forward * width * 0.16]) + up * width * 0.14, numpy.array([0.0003, width * 0.1, 0.0003]), "trim", 3)
  else:
    layers.inked(*hooked(centers[0], forward, width * 2.4, width * 0.98, 3.4, 17), "body")


def hooked(root, direction, length, width, bend, count=9):
  """A curved tapering tongue from its root: a claw, a whisker, a flame of the mane."""
  share = numpy.linspace(0.0, 1.0, count)
  heading = math.atan2(direction[1], direction[0]) + bend * share
  steps = numpy.stack([numpy.cos(heading), numpy.sin(heading)], axis=1) * (length / (count - 1))
  centers = root + numpy.cumsum(steps, axis=0) - steps[0]
  return centers, width / 2.0 * (1.0 - share) ** 0.7 + 0.0002


def woundCreature(figure, mark):
  """A long creature on a ground of its own colour, its body snaking along the limb in several coils side by side: thick, inked and scaled, with a mane of flames, clawed legs, and a head at the limb's far end."""
  limb = Limb(figure, mark["limb"])
  low, high = mark["from"] * limb.length, mark["to"] * limb.length
  radius = limb.radius(mark["from"] + 0.1)
  layers = Layers(limb, radius)
  girth = 2.0 * math.pi * radius
  layers.strip([[(girth * column / groundColumns, along) for column in range(groundColumns + 1)] for along in numpy.linspace(low - mark["width"], high, groundRows)], "ground")
  for coil in range(mark["coils"]):
    start = mark["startAngle"] * radius + girth * coil / mark["coils"]
    snake(layers, mark, start, low, high, coil == 0, 2.0 * math.pi * coil / mark["coils"])
  paintNames = list(lifts)
  item = skinDecal.meshObject(f"{figure.who.name}.{mark['name']}", layers.vertices, layers.faces, [figure.paint(mark["paints"][name]) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(paint) for paint in layers.paints])
  figure.carry(item, layers.vertices)
