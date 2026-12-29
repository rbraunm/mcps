"""Flat drawings and small stones for the effects: a curl of dust as an animator would draw it, one drawing for each step of its life, and chips broken off a floor."""
import math
import bmesh
import bpy
from mathutils import Vector


def dustDrawing(name, paint, life, chance):
  """One drawing of a cloud of dust that rolls outward (to +X) and curls over itself, one metre long; life runs from 0 to 1. Its lower side is in shade."""
  grown = 1.0 - (1.0 - min(life / 0.35, 1.0)) ** 2
  left = 1.0 - max(0.0, (life - 0.45) / 0.55) ** 1.3
  body = []
  for step in range(17):
    along = step / 16
    bumps = 1.0 + 0.45 * math.sin(along * 13.0 + chance[0] * 6.0) * math.sin(math.pi * along)
    body.append((1.25 * along - 0.7, 0.1 * left * math.sin(math.pi * along ** 0.6) * bumps))
  outlines = [[(x, 0.0) for x, _ in reversed(body)] + body]
  for index in range(3):
    radius = (0.04 + 0.05 * chance[1 + index]) * left * (0.6 + 0.4 * grown)
    outlines.append(circle(-0.25 + 0.2 * index + 0.08 * chance[4], 0.09 * left, radius))
  rolling = 0.5 + 0.3 * life
  for start, high, wide, thick, turn in ((0.1, 0.23, 0.21, 0.15, 1.0), (-0.24, 0.17, 0.14, 0.1, 0.85), (0.4, 0.11, 0.1, 0.07, 1.1)):
    outlines.extend(curl(start, high * (0.4 + 0.6 * grown) * (0.55 + 0.45 * left), wide * (0.7 + 0.3 * grown), thick * left ** 1.5, turn * rolling))
  mesh = bpy.data.meshes.new(name)
  vertices, faces = [], []
  for outline in outlines:
    faces.append(tuple(range(len(vertices), len(vertices) + len(outline))))
    vertices.extend((grown * x, 0.0, grown * z) for x, z in outline)
  mesh.from_pydata(vertices, [], faces)
  low = 0.05 * left
  mesh.attributes.new("shadeBias", "FLOAT", "POINT").data.foreach_set("value",
    [max(-3.0, min(3.0, 30.0 * (z / grown - low - 0.03 * math.sin(x * 21.0)))) for x, _, z in vertices])
  mesh.materials.append(paint)
  return mesh


def circle(x, z, radius, sides=18):
  return [(x + radius * math.cos(2.0 * math.pi * side / sides), max(0.0, z + radius * math.sin(2.0 * math.pi * side / sides))) for side in range(sides)]


def curl(start, high, wide, thick, turns):
  """A tongue that rises from the cloud, rolls back over itself and ends in a point, as short overlapping pieces."""
  points = []
  steps = 26
  for step in range(steps + 1):
    along = step / steps
    angle = -0.5 * math.pi + 2.0 * math.pi * turns * along
    radius = wide * (1.0 - 0.72 * along)
    points.append((start + radius * math.cos(angle), high + radius * math.sin(angle) * 0.85, thick * (1.0 - along) ** 0.7 * min(1.0, 0.55 + 3.0 * along)))
  pieces = []
  for (x1, z1, wide1), (x2, z2, wide2) in zip(points, points[1:]):
    aside = Vector((z1 - z2, x2 - x1)).normalized() / 2.0
    pieces.append([(x1 - aside.x * wide1, z1 - aside.y * wide1), (x2 - aside.x * wide2, z2 - aside.y * wide2),
      (x2 + aside.x * wide2, z2 + aside.y * wide2), (x1 + aside.x * wide1, z1 + aside.y * wide1)])
  return pieces


def chipMesh(name, paint, chance):
  """A broken piece of stone with flat faces, about one metre across."""
  shape = bmesh.new()
  for _ in range(9):
    point = Vector((chance.uniform(-1, 1), chance.uniform(-1, 1), chance.uniform(-1, 1))).normalized() * chance.uniform(0.4, 0.55)
    shape.verts.new((point.x * 1.3, point.y, point.z * 0.7))
  bmesh.ops.convex_hull(shape, input=shape.verts)
  mesh = bpy.data.meshes.new(name)
  shape.to_mesh(mesh)
  shape.free()
  mesh.materials.append(paint)
  return mesh
