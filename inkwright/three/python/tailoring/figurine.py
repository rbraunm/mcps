import math
from mathutils import Vector
from . import garments
from .fittings import gridFaces

around = 24
robe = ((0.0, 0.19, 0.10), (0.2, 0.17, 0.11), (0.42, 0.15, 0.11), (0.58, 0.165, 0.11), (0.68, 0.14, 0.10), (0.74, 0.07, 0.07), (0.76, 0.05, 0.05))
head = ((0.72, 0.03, 0.05), (0.76, 0.055, 0.075), (0.81, 0.062, 0.07), (0.86, 0.058, 0.065), (0.90, 0.035, 0.04), (0.915, 0.005, 0.005))
arm = ((0.60, -0.10, 0.075), (0.72, -0.155, 0.06), (0.84, -0.155, 0.042), (0.93, -0.14, 0.03), (0.965, -0.11, 0.028))
orb = (1.03, -0.075, 0.055)
drapeCount = 7
drapeDepth = 0.18
orbSteps = 10


def loft(rings, drape):
  """Rings of (height, sideways, half width, half depth) as one closed tube."""
  points = []
  for height, sideways, halfWidth, halfDepth in rings:
    for step in range(around):
      angle = 2 * math.pi * step / around
      fullness = 1 + drape * math.cos(drapeCount * angle)
      points.append(Vector((sideways + halfWidth * math.sin(angle) * fullness, -halfDepth * math.cos(angle) * fullness, height)))
  faces = gridFaces(len(rings), around, True)
  last = (len(rings) - 1) * around
  return points, faces + [tuple(range(around - 1, -1, -1)), tuple(range(last, last + around))]


def shownRobe(tucked):
  """The robe from where it comes out of the belt upward."""
  above = [ring for ring in robe if ring[0] > tucked]
  below = [ring for ring in robe if ring[0] <= tucked]
  if not above or not below:
    raise ValueError(f"the figure is tucked in to {tucked} of its height; its robe reaches from 0 to {robe[-1][0]}")
  share = (tucked - below[-1][0]) / (above[0][0] - below[-1][0])
  return [tuple(low + (high - low) * share for low, high in zip(below[-1], above[0])), *above]


def figurine(rig, data, belt, paintColors):
  """A small standing figure in a robe that holds up a sphere, tucked upright behind a belt and rigid with it. Its
  sizes are shares of its height; the custom property orb is the sphere's middle at rest, in the rig's space."""
  height = data["height"] * belt["waist"]
  tucked = data["tucked"]
  parts = [
    (loft([(up, 0.0, width, depth) for up, width, depth in shownRobe(tucked)], drapeDepth), data["paint"]),
    (loft([(up, 0.0, width, depth) for up, width, depth in head], 0.0), data["paint"]),
    (loft([(up, sideways, width, width) for up, sideways, width in arm], 0.0), data["paint"]),
    (loft([(orb[0] - orb[2] * math.cos(math.pi * step / orbSteps), orb[1], max(orb[2] * math.sin(math.pi * step / orbSteps), 0.001), max(orb[2] * math.sin(math.pi * step / orbSteps), 0.001)) for step in range(orbSteps + 1)], 0.0), data["orbPaint"]),
  ]
  angle = data["turn"] * 2 * math.pi
  ring = belt["ring"]
  place = max(ring, key=lambda point: point[0] * math.sin(angle) - (point[1] - belt["middleY"]) * math.cos(angle))
  outward = Vector((math.sin(angle), -math.cos(angle), 0))
  sideways = Vector((math.cos(angle), math.sin(angle), 0))
  foot = Vector((place[0], place[1], belt["top"]))

  def placed(point):
    standing = max(0.0, min(1.0, (point.z - tucked) / 0.1))
    return foot + sideways * point.x * height - outward * ((point.y - 0.12 * standing) * height) + Vector((0, 0, (point.z - tucked) * height))

  points, faces, paints = [], [], []
  for (partPoints, partFaces), paint in parts:
    first = len(points)
    points += [placed(point) for point in partPoints]
    faces += [tuple(first + corner for corner in face) for face in partFaces]
    paints += [paint] * len(partFaces)
  item = garments.garmentObject(rig, data["name"], points, faces, True)
  item["orb"] = list(placed(Vector((orb[1], 0.0, orb[0]))))
  valleys = [round(around * (2 * fold + 1) / (2 * drapeCount)) for fold in (0, 1, drapeCount - 2, drapeCount - 1)]
  garments.inkEdges(item, [(row * around + valley, (row + 1) * around + valley) for row in range(2) for valley in valleys])
  garments.leanToLight(item, data["lean"])
  garments.skin(item, rig, [belt["weights"]] * len(points))
  garments.paintFaces(item, rig, paintColors, paints)
