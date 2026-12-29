"""Flat drawings and small stones for the effects: a curl of dust as an animator would draw it, one drawing for each step of its life, and chips broken off a floor."""
import math
import bmesh
import bpy
from mathutils import Vector


def dustDrawing(name, paint, life, chance):
  """One drawing of a low flat cloud of dust, one metre long, that rolls outward (to +X) in a few round lobes, each with a curl of shade in it; life runs from 0 to 1, and it thins out from the middle on."""
  grown = 1.0 - (1.0 - min(life / 0.3, 1.0)) ** 2
  left = max(0.02, 1.0 - max(0.0, (life - 0.35) / 0.65) ** 1.2)
  light, dark = dustOutlines(life, grown, left, chance)
  mesh = bpy.data.meshes.new(name)
  vertices, faces, biases = [], [], []
  for outlines, before, bias in ((light, 0.0, 3.0), (dark, -0.004, -3.0)):
    for outline in outlines:
      faces.append(tuple(range(len(vertices), len(vertices) + len(outline))))
      vertices.extend((grown * x, before, grown * max(z, 0.0)) for x, z in outline)
      biases.extend(bias if bias < 0.0 else max(-3.0, min(3.0, 40.0 * (z - 0.03 * left - 0.02 * math.sin(x * 19.0)))) for x, z in outline)
  mesh.from_pydata(vertices, [], faces)
  mesh.attributes.new("shadeBias", "FLOAT", "POINT").data.foreach_set("value", biases)
  mesh.materials.append(paint)
  return mesh


def dustOutlines(life, grown, left, chance):
  """The cloud's light pieces and the curls of shade on them."""
  body = []
  for step in range(25):
    along = step / 24
    waves = 1.0 + 0.35 * math.sin(along * 17.0 + chance[0] * 6.0)
    body.append((1.5 * along - 0.85, 0.06 * left * math.sin(math.pi * along ** 0.75) * waves))
  light, dark = [[(x, 0.0) for x, _ in reversed(body)] + body], []
  for index, (x, z, radius) in enumerate(((0.33, 0.07, 0.1), (0.13, 0.09, 0.125), (-0.06, 0.08, 0.1), (-0.24, 0.05, 0.075), (0.48, 0.025, 0.05), (-0.42, 0.02, 0.04))):
    size = radius * left * (0.8 + 0.4 * chance[index]) * (0.5 + 0.5 * grown)
    light.append(lobe(x, z * left, size, chance[index]))
    if radius > 0.07:
      dark.extend(curl(x + 0.1 * size, z * left - 0.1 * size, 0.6 * size, 0.5 * size, -0.55 - 0.1 * life, 2.8 + chance[index]))
  # The crest: a thick tongue that rises out of the cloud, leans outward and rolls back in on itself.
  for x, z, wide, turned in ((0.22, 0.17, 0.115, -0.7), (-0.14, 0.13, 0.07, -0.62)):
    light.extend(curl(x + 0.1 * life, z * (0.45 + 0.55 * grown) * left + 0.03 * life, wide * (0.6 + 0.4 * grown), 1.25 * wide * left ** 1.6, turned - 0.12 * life, 4.0, 0.7))
  return light, dark


def lobe(x, z, radius, chance, sides=26):
  """A round bulge, a little flattened and uneven."""
  outline = []
  for side in range(sides):
    angle = 2.0 * math.pi * side / sides
    uneven = 1.0 + 0.07 * math.sin(3.0 * angle + chance * 6.0) + 0.04 * math.sin(5.0 * angle + chance * 11.0)
    outline.append((x + 1.12 * radius * uneven * math.cos(angle), z + 0.92 * radius * uneven * math.sin(angle)))
  return outline


def curl(x, z, wide, thick, turns, begins, inward=0.75):
  """A hook that rolls inward and ends in a point, as short overlapping pieces."""
  points = []
  steps = 18
  for step in range(steps + 1):
    along = step / steps
    angle = begins + 2.0 * math.pi * turns * along
    radius = wide * (1.0 - inward * along)
    points.append((x + radius * math.cos(angle), z + radius * math.sin(angle) * 0.85, thick * (1.0 - along) ** 0.85))
  sides = []
  for index, (x, z, wide) in enumerate(points):
    (x1, z1, _), (x2, z2, _) = points[max(0, index - 1)], points[min(steps, index + 1)]
    aside = Vector((z1 - z2, x2 - x1)).normalized() * wide / 2.0
    sides.append(((x - aside.x, z - aside.y), (x + aside.x, z + aside.y)))
  return [[low1, low2, high2, high1] for (low1, high1), (low2, high2) in zip(sides, sides[1:])]


def chipMesh(name, paint, chance):
  """A broken piece of stone with flat faces, about one metre across."""
  shape = bmesh.new()
  for _ in range(9):
    point = Vector((chance.uniform(-1, 1), chance.uniform(-1, 1), chance.uniform(-1, 1))).normalized() * chance.uniform(0.4, 0.55)
    shape.verts.new((point.x * 1.3, point.y, point.z * 0.42))
  bmesh.ops.convex_hull(shape, input=shape.verts)
  mesh = bpy.data.meshes.new(name)
  shape.to_mesh(mesh)
  shape.free()
  mesh.materials.append(paint)
  return mesh
