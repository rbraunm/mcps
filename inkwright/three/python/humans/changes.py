import math
import numpy
import bpy
from . import makehuman, meshData

partRoots = {"hand.L": "wrist.L", "hand.R": "wrist.R"}
domeAngles = (math.radians(35.0), math.radians(65.0))
domeHeight = 0.45


def apply(person, rig, body):
  """Makes the person's changes to the body and names the missing parts on the rig for the other packages."""
  for change in person.changes:
    if set(change) != {"missing"}:
      raise ValueError(f"{person.name}: the change {change} is not understood; a change is {{'missing': part}}")
    removePart(person, rig, body, change["missing"])
  rig["missing"] = [change["missing"] for change in person.changes]


def removePart(person, rig, body, part):
  """Hides the part beyond its joint and closes the limb with a rounded end that follows the last bone left."""
  if part not in partRoots:
    raise KeyError(f"{person.name}: no part {part!r} can be missing; the parts are {sorted(partRoots)}")
  rootBone = rig.data.bones[partRoots[part]]
  limbBone = rootBone.parent
  joint = numpy.array(rootBone.head_local)
  axis = numpy.array(limbBone.tail_local - limbBone.head_local)
  axis /= numpy.linalg.norm(axis)
  mesh = body.data
  coordinates = meshData.readCoordinates(mesh)
  along = (coordinates - joint) @ axis
  partMask = makehuman.boneMask(len(coordinates), makehuman.boneFamily(rootBone.name))
  gone = (partMask > 0.0) & (along > 0.0)
  skin = numpy.zeros(len(coordinates), dtype=bool)
  skin[meshData.readGroups(body)["body"]] = True
  polygons = meshData.readPolygons(mesh)
  ring = boundaryRing(polygons[skin[polygons].all(axis=1)], gone)
  coordinates[ring] -= numpy.outer(along[ring], axis)
  meshData.writeCoordinates(mesh, coordinates)
  group = body.vertex_groups.new(name=f"missing.{part}")
  group.add([int(index) for index in numpy.nonzero(gone)[0]], 1.0, "REPLACE")
  mask = body.modifiers.new(f"missing.{part}", "MASK")
  mask.vertex_group = group.name
  mask.invert_vertex_group = True
  ringCoordinates = coordinates[ring]
  center = ringCoordinates.mean(axis=0)
  spokes = ringCoordinates - center
  if numpy.cross(spokes, numpy.roll(spokes, -1, axis=0)).sum(axis=0) @ axis < 0:
    ringCoordinates = ringCoordinates[::-1]
    spokes = spokes[::-1]
  height = domeHeight * numpy.linalg.norm(spokes, axis=1).mean()
  count = len(ring)
  vertices = [ringCoordinates]
  for angle in domeAngles:
    vertices.append(center + spokes * math.cos(angle) + axis * height * math.sin(angle))
  vertices.append((center + axis * height)[None, :])
  faces = []
  for level in range(len(domeAngles)):
    for index in range(count):
      following = (index + 1) % count
      faces.append((level * count + index, level * count + following, (level + 1) * count + following, (level + 1) * count + index))
  last = len(domeAngles) * count
  tip = last + count
  for index in range(count):
    faces.append((last + index, last + (index + 1) % count, tip))
  endMesh = bpy.data.meshes.new(f"{person.name}.end.{part}")
  endMesh.from_pydata(numpy.concatenate(vertices).tolist(), [], faces)
  endMesh.polygons.foreach_set("use_smooth", [True] * len(endMesh.polygons))
  endMesh.materials.append(mesh.materials[0])
  end = bpy.data.objects.new(endMesh.name, endMesh)
  for collection in body.users_collection:
    collection.objects.link(end)
  end.parent = rig
  end.vertex_groups.new(name=limbBone.name).add(list(range(len(endMesh.vertices))), 1.0, "REPLACE")
  end.modifiers.new("Armature", "ARMATURE").object = rig
  return end


def boundaryRing(polygons, gone):
  """The closed loop of kept vertices, in order, along the faces that lose a vertex."""
  cut = gone[polygons].any(axis=1)
  cutEdges = set()
  for polygon in polygons[cut]:
    for index in range(4):
      first, second = int(polygon[index]), int(polygon[(index + 1) % 4])
      if not gone[first] and not gone[second]:
        cutEdges.add((min(first, second), max(first, second)))
  keptEdges = set()
  touching = numpy.isin(polygons, numpy.array(sorted({vertex for edge in cutEdges for vertex in edge}))).any(axis=1) & ~cut
  for polygon in polygons[touching]:
    for index in range(4):
      first, second = int(polygon[index]), int(polygon[(index + 1) % 4])
      keptEdges.add((min(first, second), max(first, second)))
  neighbours = {}
  for first, second in cutEdges & keptEdges:
    neighbours.setdefault(first, []).append(second)
    neighbours.setdefault(second, []).append(first)
  if not neighbours or any(len(linked) != 2 for linked in neighbours.values()):
    raise ValueError("the cut does not leave one closed loop of vertices")
  start = next(iter(neighbours))
  ring = [start, neighbours[start][0]]
  while True:
    onward = [vertex for vertex in neighbours[ring[-1]] if vertex != ring[-2]][0]
    if onward == start:
      break
    ring.append(onward)
  if len(ring) != len(neighbours):
    raise ValueError("the cut leaves more than one loop of vertices")
  return numpy.array(ring, dtype=numpy.int64)
