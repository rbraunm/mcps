import math
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from . import bodyForm
from . import drawing
from . import garments
from . import loops

hangParts = ("trunk", "leg.L", "leg.R")
beltColumns = 72
collarColumns = 48
slab = 0.012
fallGap = 0.014


def gridFaces(rows, columns, closed):
  """The quads of a grid whose vertices run column by column within each row."""
  last = columns if closed else columns - 1
  return [(row * columns + column, row * columns + (column + 1) % columns, (row + 1) * columns + (column + 1) % columns, (row + 1) * columns + column)
          for row in range(rows - 1) for column in range(last)]


def outermost(form, rig, height, worn):
  """The convex outline of the body and of the named garments at a height."""
  points = form.levelPoints(height, hangParts)
  for name in worn:
    garment = garments.garmentNamed(rig, name)
    points += [(vertex.co.x, vertex.co.y) for vertex in garment.data.vertices if abs(vertex.co.z - height) < slab and abs(vertex.co.x) < garments.trunkReach(form)]
  return loops.convexLoop(points)


def belt(form, rig, data, paintColors):
  """A belt round the waist over the named garments, with a buckle at the front, held stiffly to the hips. Returns its
  measures for things tucked into it."""
  height = form.along(data["level"]).z
  waist = loops.perimeter(loops.convexLoop(form.levelPoints(height, hangParts)))
  width = data["width"] * waist
  outline = outermost(form, rig, height, data["over"])
  ring = loops.ringOfGirth(outline, loops.perimeter(outline) + 2 * math.pi * data["thickness"], loops.evenly(beltColumns), 0.0)
  edge = data["edge"]["width"] * width
  heights = [height + width / 2, height + width / 2 - edge, height - width / 2 + edge, height - width / 2]
  points = [Vector((x, y, level)) for level in heights for x, y in ring]
  faces = gridFaces(4, beltColumns, True)
  paints = [data["edge"]["paint"] if row != 1 else data["paint"] for row in range(3) for column in range(beltColumns)]
  if "shownWithin" in data:
    seen = [min(index % beltColumns + 0.5, beltColumns - index % beltColumns - 0.5) / beltColumns < data["shownWithin"] for index in range(len(faces))]
    faces = [face for face, isSeen in zip(faces, seen) if isSeen]
    paints = [paint for paint, isSeen in zip(paints, seen) if isSeen]
    used = sorted({corner for face in faces for corner in face})
    points = [points[corner] for corner in used]
    faces = [tuple(used.index(corner) for corner in face) for face in faces]
  item = garments.garmentObject(rig, data["name"], points, faces, True)
  weights = form.levelWeights(height, ("trunk",))
  garments.skin(item, rig, [weights] * len(points))
  garments.paintFaces(item, rig, paintColors, paints)
  garments.thicken(item, data["thickness"])
  front = min(ring, key=lambda point: abs(point[0]) + (10 if point[1] > 0 else 0))
  buckle(rig, data["buckle"], width, Vector((0, front[1], height)), weights, paintColors)
  return {"ring": ring, "top": height + width / 4, "waist": waist, "middleY": sum(y for x, y in ring) / len(ring), "weights": weights}


def boxes(corners):
  """Closed boxes from (low, high) corners, as one list of points and faces."""
  points = []
  faces = []
  for low, high in corners:
    first = len(points)
    points += [Vector((x, y, z)) for z in (low[2], high[2]) for x, y in ((low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1]))]
    faces += [tuple(first + corner for corner in face) for face in ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))]
  return points, faces


def buckle(rig, data, beltWidth, place, weights, paintColors):
  """A square frame with its tongue, on the front of a belt."""
  halfHeight = data["height"] * beltWidth / 2
  halfWidth = data["width"] * beltWidth / 2
  bar = data["bar"] * beltWidth
  depth = data["depth"] * beltWidth
  corners = [
    ((-halfWidth, -depth, halfHeight - bar), (halfWidth, 0, halfHeight)),
    ((-halfWidth, -depth, -halfHeight), (halfWidth, 0, bar - halfHeight)),
    ((-halfWidth, -depth, bar - halfHeight), (bar - halfWidth, 0, halfHeight - bar)),
    ((halfWidth - bar, -depth, bar - halfHeight), (halfWidth, 0, halfHeight - bar)),
    ((bar - halfWidth, -depth * 0.8, -bar * 0.3), (0, 0, bar * 0.3)),
  ]
  points, faces = boxes(corners)
  item = garments.garmentObject(rig, data["name"], [place + point for point in points], faces, False)
  garments.skin(item, rig, [weights] * len(points))
  garments.paintFaces(item, rig, paintColors, [data["paint"]] * len(faces))


def standCollar(form, rig, data, pattern, paintColors):
  """A stiff collar standing on a coat's neckline, open at the throat, a lighter band along its edge."""
  height = data["height"] * pattern.neckGirth
  halfGap = data["gap"] * math.pi
  edge = data["edge"]["width"] * height
  levels = [0.0, 0.25, 0.5, 0.75, 1.0 - data["edge"]["width"], 1.0]
  halfGap = max(halfGap, pattern.neckStart())
  angles = [halfGap + (2 * math.pi - 2 * halfGap) * step / collarColumns for step in range(collarColumns + 1)]
  bandAngle = 2 * math.pi * edge / pattern.neckGirth
  angles = [angles[0], angles[0] + bandAngle, *angles[2:-2], angles[-1] - bandAngle, angles[-1]]
  points = []
  middle = Vector((0, pattern.neckSide.y, 0))
  for level in levels:
    for angle in angles:
      base = pattern.neckPoint(angle)
      outward = Vector((base.x, base.y - middle.y, 0)).normalized()
      front = max(0.0, math.cos(angle))
      rise = height * (1 - data["frontDip"] * front ** 4)
      points.append(base + outward * (data["lean"] * height * level) + Vector((0, 0, rise * level - data["sink"] * height * (1 - level))))
  columns = len(angles)
  faces = gridFaces(len(levels), columns, False)
  paints = []
  for row in range(len(levels) - 1):
    for column in range(columns - 1):
      onEdge = row == len(levels) - 2 or column in (0, columns - 2)
      paints.append(data["edge"]["paint"] if onEdge else data["paint"])
  item = garments.garmentObject(rig, data["name"], points, faces, True)
  garments.skin(item, rig, [pattern.weightsNear(pattern.neckPoint(angle)) for level in levels for angle in angles])
  garments.paintFaces(item, rig, paintColors, paints)
  garments.thicken(item, data["thickness"], garments.liningSlot(item, rig, paintColors, data["lining"]))


def fallCollar(form, rig, data, pattern, paintColors):
  """A collar that stands on a garment's neckline, rolls over and lies down on it, longer toward its two front points;
  spread is how far the points still lie to the side, 1 as far as the rest."""
  height = data["height"] * pattern.neckGirth
  width = data["width"] * pattern.neckGirth
  point_ = data["point"] * pattern.neckGirth
  start = max(data["gap"] * math.pi, pattern.neckStart())
  angles = [start + (2 * math.pi - 2 * start) * step / collarColumns for step in range(collarColumns + 1)]
  under = garments.garmentNamed(rig, data["on"])
  tree = BVHTree.FromPolygons([vertex.co for vertex in under.data.vertices], [tuple(polygon.vertices) for polygon in under.data.polygons])
  falls = [0.0, 0.3, 0.6, 0.8, 1.0]
  points = []
  for angle in angles:
    base = pattern.neckPoint(angle)
    outward = Vector((base.x, base.y - pattern.neckSide.y, 0)).normalized()
    front = max(0.0, (math.cos(angle) - math.cos(math.pi * 0.62)) / (math.cos(start) - math.cos(math.pi * 0.62)))
    sideways = Vector((outward.x, outward.y * (1 - 0.8 * front), 0)).normalized()
    rise = height * (1 - data["frontDip"] * front ** 2)
    roll = base + Vector((0, 0, rise)) + outward * (data["lean"] * height)
    column = [base - Vector((0, 0, 0.2 * height)), base.lerp(roll, 0.6)]
    tip = base + sideways * (width * (1 - (1 - data["spread"]) * front ** 2)) - Vector((0, 0, data["drop"] * width + point_ * front ** 4))
    for fall in falls:
      place = roll.lerp(tip, fall) + outward * (fallGap * min(1.0, 0.3 + 2 * fall))
      location, normal, index, distance = tree.find_nearest(place)
      if fall > 0.5 or (place - location).dot(normal) < data["lift"]:
        place = location + normal * data["lift"]
      column.append(place)
    points += column
  rows = 2 + len(falls)
  faces = gridFaces(len(angles), rows, False)
  item = garments.garmentObject(rig, data["name"], points, faces, True)
  garments.skin(item, rig, [pattern.weightsNear(place) for place in points])
  garments.paintFaces(item, rig, paintColors, [data["paint"]] * len(faces))
  if paintColors[data["paint"]].get("drawn"):
    drawing.wholeGrounds(item, [min(column * 4 // (len(angles) - 1), 3) for column in range(len(angles) - 1) for row in range(rows - 1)])
  garments.leanToLight(item, data["lightLean"])
  last = len(angles) - 1
  rim = [column * rows + rows - 1 for column in range(len(angles))]
  ends = [[column * rows + row for row in range(2, rows)] for column in (0, last)]
  garments.inkEdges(item, [pair for line in (rim, *ends) for pair in zip(line, line[1:])])
  garments.thicken(item, data["thickness"])
