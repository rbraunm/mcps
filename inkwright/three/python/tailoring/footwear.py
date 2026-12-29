import math
from mathutils import Vector
from . import drawing
from . import folds
from . import garments
from . import loops
from .fittings import gridFaces
import numpy

columns = 48
soleRows = 2
instepRise = 1.6
shaftStart = 3.2


def footFrame(form, side):
  """The heel's place on the ground, the foot's direction and its length, from the foot's own outline."""
  ankle = form.joint(f"foot.{side}")[0]
  toe = form.joint(f"toe1-1.{side}")[1]
  forward = Vector((toe.x - ankle.x, toe.y - ankle.y, 0)).normalized()
  parts = (f"foot.{side}",)
  found = [form.points[index] for index in range(len(form.points)) if form.visible[index] and form.parts[index] in parts and form.points[index].z < ankle.z]
  reaches = [(point - ankle).dot(forward) for point in found]
  heel = Vector((ankle.x, ankle.y, 0)) + forward * min(reaches)
  return heel, forward, max(reaches) - min(reaches)


def soleLine(share, heelHeight, toeLift):
  """The height of the sole above the ground along the foot: up on the heel, down at the ball, the toe a little up."""
  if share < 0.3:
    return heelHeight
  if share < 0.66:
    turn = (share - 0.3) / 0.36
    return heelHeight * (0.5 + 0.5 * math.cos(math.pi * turn))
  return toeLift * ((share - 0.66) / 0.34) ** 2


def bodyLevel(height, ankleHeight):
  """The height of the foot whose outline a boot has at a height: leather stands higher than the foot in it, which gives
  the round toe and the high instep; on the shaft both heights are the same again."""
  if height < instepRise * ankleHeight:
    return height / instepRise
  if height < shaftStart * ankleHeight:
    share = (height / ankleHeight - instepRise) / (shaftStart - instepRise)
    return ankleHeight * (1 + (shaftStart - 1) * share)
  return height


def boot(form, rig, data, side, paintColors):
  """A tall boot: rings from the sole up over the foot and the leg, a sole and a heel block under it."""
  heel, forward, length = footFrame(form, side)
  across = Vector((-forward.y, forward.x, 0))
  ankle = form.joint(f"foot.{side}")[0]
  knee = form.joint(f"lowerleg01.{side}")[0]
  top = ankle.z + (knee.z - ankle.z) * data["top"]
  heelHeight = data["heelHeight"] * length
  soleThickness = data["soleThickness"] * length
  toeLift = data["toeLift"] * length
  parts = (f"leg.{side}", f"foot.{side}")

  def local(point):
    offset = Vector((point[0], point[1], 0)) - heel
    return offset.dot(forward), offset.dot(across)

  low = [soleThickness * step / soleRows for step in range(soleRows + 1)]
  footSteps = 14
  instep = instepRise * ankle.z
  ankleGirth = loops.perimeter(loops.convexLoop([local(point) for point in form.levelPoints(ankle.z, parts)])) * (1 + data["ankle"])
  calfGirth = max(form.limbGirth("leg", side, 1.2 + 0.05 * step) for step in range(8))
  topGirth = calfGirth * (1 + data["shaft"])
  heights = low + [soleThickness + (instep - soleThickness) * (step + 1) / footSteps for step in range(footSteps)]
  legSteps = round((top - instep) / 0.016)
  heights += [instep + (top - instep) * (step + 1) / legSteps for step in range(legSteps)]
  rings = []
  for number, height in enumerate(heights):
    level = max(bodyLevel(height, ankle.z), 0.014)
    outline = [local(point) for point in form.levelPoints(level, parts)]
    if height < instep:
      stretched = []
      for reach, sideways in outline:
        share = reach / length
        stretched.append((reach * (1 + data["toeLength"] * max(0.0, share - 0.6)), sideways))
      outline = stretched
    hull = loops.convexLoop(outline)
    if height < instep:
      girth = loops.perimeter(hull) * (1 + data["foot"])
    else:
      share = (height - instep) / (top - instep)
      least = loops.perimeter(hull) * 1.03
      girth = max(least, ankleGirth + (topGirth - ankleGirth) * min(1.0, share / data["stiffFrom"]) ** 0.8)
    if number <= soleRows:
      girth *= 1 + data["welt"]
    dense = loops.ringOfGirth([(sideways, -reach) for reach, sideways in hull], girth, loops.evenly(columns), 0.0)
    rings.append([(-second, first) for first, second in dense])
  legBase = len(low) + footSteps
  for smoothing in range(3):
    for number in range(legBase - 3, len(rings) - 1):
      rings[number] = [tuple((before + 2 * here + after) / 4 for before, here, after in zip(*spots)) for spots in zip(rings[number - 1], rings[number], rings[number + 1])]
  points = []
  for height, ring in zip(heights, rings):
    fade = max(0.0, 1 - height / ankle.z)
    for reach, sideways in ring:
      share = min(max(reach / length, 0.0), 1.0)
      points.append(heel + forward * reach + across * sideways + Vector((0, 0, height + soleLine(share, heelHeight, toeLift) * fade)))
  rows = len(heights)
  bias, points = wrinkles(points, rows, heights, ankle.z, top, data["folds"], forward)
  faces = gridFaces(rows, columns, True)
  firstPole = len(points)
  points.append(sum((points[column] for column in range(columns)), Vector()) / columns)
  faces += [(column, firstPole, (column + 1) % columns) for column in range(columns)]
  paints = [data["solePaint"] if row < soleRows else data["paint"] for row in range(rows - 1) for column in range(columns)]
  if "band" in data:
    for row in range(rows - 1):
      if heights[row] > top - data["band"]["width"] * length:
        for column in range(columns):
          paints[row * columns + column] = data["band"]["paint"]
  paints += [data["solePaint"]] * columns
  weights = [form.surfaceWeights(point) if point.z > ankle.z * 0.6 else form.surfaceWeights(Vector((point.x, point.y, max(point.z, 0.02)))) for point in points]
  weights = [garments.belowKnee(own, 1.0) for own in weights]
  bias.append(0.0)

  heelPoints, heelFaces = heelBlock(rings[0], heel, forward, across, length, heelHeight)
  offset = len(points)
  points += heelPoints
  faces += [tuple(offset + corner for corner in face) for face in heelFaces]
  paints += [data["solePaint"]] * len(heelFaces)
  footOnly = {f"foot.{side}": 1.0}
  weights += [footOnly] * len(heelPoints)
  bias += [0.0] * len(heelPoints)
  item = garments.garmentObject(rig, f"{data['name']}.{side}", points, faces, True)
  item.data.attributes.new("shadeBias", "FLOAT", "POINT").data.foreach_set("value", bias)
  garments.skin(item, rig, weights)
  garments.paintFaces(item, rig, paintColors, paints)
  if paintColors[data["paint"]].get("drawn"):
    shaft = next(row for row, height in enumerate(heights) if height >= instep)
    grounds = [(row >= shaft) * drawing.quarters + int((column / columns + 0.5 / drawing.quarters) % 1.0 * drawing.quarters) for row in range(rows - 1) for column in range(columns)]
    drawing.wholeGrounds(item, grounds + [2 * drawing.quarters] * (len(faces) - len(grounds)), 2 * drawing.quarters)
  garments.inkEdges(item, [(soleRows * columns + column, soleRows * columns + (column + 1) % columns) for column in range(columns)])


def wrinkles(points, rows, heights, ankleHeight, top, entries, forward):
  """The creases of worn leather: folds on (u round the leg from the back, v from the boot's top to the ankle and the instep)."""
  grid = numpy.array([tuple(point) for point in points])
  u = numpy.tile(numpy.arange(columns) / columns, rows)
  v = numpy.repeat((top - numpy.array(heights)) / (top - ankleHeight), columns)
  around = grid.reshape(rows, columns, 3)
  girths = numpy.repeat(numpy.linalg.norm(numpy.roll(around, -1, axis=1) - around, axis=2).sum(axis=1), columns)
  piece = folds.Piece(girths.reshape(rows, columns)[::-1, 0], top - ankleHeight)
  depth, dark = folds.carve(u, v, piece, folds.readFolds(entries))
  centres = numpy.repeat(around.mean(axis=1), columns, axis=0)
  inward = centres - grid
  inward[:, 2] = 0
  inward /= numpy.maximum(numpy.linalg.norm(inward, axis=1, keepdims=True), 1e-9)
  carved = grid + inward * depth[:, None]
  return [float(-value) for value in dark], [Vector(point) for point in carved]


def heelBlock(ring, heel, forward, across, length, heelHeight):
  """The block under the rear of the sole."""
  rear = [(min(reach, 0.27 * length), sideways) for reach, sideways in ring]
  count = len(rear)
  points = [heel + forward * reach * (0.97 if reach > 0 else 1.0) + across * sideways * 0.96 + Vector((0, 0, level)) for level in (heelHeight + 0.004, 0.0) for reach, sideways in rear]
  faces = gridFaces(2, count, True) + [tuple(range(count, 2 * count))]
  return points, faces


def boots(form, rig, data, paintColors):
  for side in ("L", "R"):
    boot(form, rig, data, side, paintColors)
  hidden = set()
  ankle = form.joint("foot.L")[0]
  knee = form.joint("lowerleg01.L")[0]
  top = ankle.z + (knee.z - ankle.z) * data["top"]
  for index, part in enumerate(form.parts):
    if part in ("leg.L", "leg.R", "foot.L", "foot.R") and form.points[index].z < top - 0.02:
      hidden.add(index)
  return hidden
