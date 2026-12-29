import bpy
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

partPrefixes = (
  ("upperarm", "arm", True),
  ("lowerarm", "arm", True),
  ("shoulder01", "arm", True),
  ("wrist", "hand", True),
  ("finger", "hand", True),
  ("metacarpal", "hand", True),
  ("upperleg", "leg", True),
  ("lowerleg", "leg", True),
  ("foot", "foot", True),
  ("toe", "foot", True),
  ("neck", "neck", False),
  ("root", "trunk", False),
  ("pelvis", "trunk", False),
  ("spine", "trunk", False),
  ("breast", "trunk", False),
  ("clavicle", "trunk", False),
)


def partOfBone(boneName):
  stem, dot, side = boneName.partition(".")
  for prefix, part, sided in partPrefixes:
    if stem.startswith(prefix):
      return f"{part}.{side}" if sided else part
  return "head"


def personName(rig):
  name, dot, suffix = rig.name.rpartition(".")
  if suffix != "rig" or not name:
    raise ValueError(f"{rig.name!r} is not a person's rig: its name does not end in .rig")
  return name


def bodyOf(rig):
  bodyName = f"{personName(rig)}.body"
  body = bpy.data.objects.get(bodyName)
  if body is None or body.parent != rig:
    raise LookupError(f"{rig.name} has no body {bodyName}")
  return body


def restMesh(rig, body, deformOnly):
  previousPosition = rig.data.pose_position
  shown = [(modifier, modifier.show_viewport) for modifier in body.modifiers]
  rig.data.pose_position = "REST"
  if deformOnly:
    for modifier in body.modifiers:
      if modifier.type != "ARMATURE":
        modifier.show_viewport = False
  try:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    return bpy.data.meshes.new_from_object(body.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph)
  finally:
    rig.data.pose_position = previousPosition
    for modifier, wasShown in shown:
      modifier.show_viewport = wasShown
    bpy.context.evaluated_depsgraph_get().update()


class BodyForm:
  """A body at rest in its rig's space: the surface, its weights, its parts and the skeleton's joints."""

  def __init__(self, rig):
    self.rig = rig
    self.body = bodyOf(rig)
    toRig = rig.matrix_world.inverted() @ self.body.matrix_world
    whole = restMesh(rig, self.body, True)
    shownMesh = restMesh(rig, self.body, False)
    if len(whole.vertices) != len(self.body.data.vertices):
      raise RuntimeError(f"{self.body.name}: a deforming modifier changes the vertex count")
    self.points = [toRig @ vertex.co for vertex in whole.vertices]
    shownTree = KDTree(len(shownMesh.vertices))
    for index, vertex in enumerate(shownMesh.vertices):
      shownTree.insert(toRig @ vertex.co, index)
    shownTree.balance()
    self.visible = [shownTree.find(point)[2] < 1e-5 for point in self.points]
    groupNames = [group.name for group in self.body.vertex_groups]
    boneNames = {bone.name for bone in rig.data.bones}
    self.weights = []
    self.parts = []
    for vertex in whole.vertices:
      weights = {}
      for element in vertex.groups:
        name = groupNames[element.group]
        if name in boneNames and element.weight > 0:
          weights[name] = element.weight
      self.weights.append(weights)
      shares = {}
      for name, weight in weights.items():
        part = partOfBone(name)
        shares[part] = shares.get(part, 0) + weight
      self.parts.append(max(shares, key=shares.get) if shares else None)
    self.polygons = [tuple(polygon.vertices) for polygon in whole.polygons if all(self.visible[index] for index in polygon.vertices)]
    self.normals = [Vector(vertex.normal) for vertex in whole.vertices]
    self.tree = BVHTree.FromPolygons(self.points, self.polygons)
    self.joints = {bone.name: (bone.head_local.copy(), bone.tail_local.copy()) for bone in rig.data.bones}
    self.heights = numpy.array([point.z for point in self.points])
    bpy.data.meshes.remove(whole)
    bpy.data.meshes.remove(shownMesh)

  def joint(self, boneName):
    if boneName not in self.joints:
      raise KeyError(f"{self.rig.name} has no bone {boneName}")
    return self.joints[boneName]

  def along(self, place):
    """The point at a fraction along a bone at rest; place is [bone name, fraction]."""
    boneName, fraction = place
    head, tail = self.joint(boneName)
    return head.lerp(tail, fraction)

  def slabPoints(self, low, high, parts):
    """The (x, y) of the visible vertices of some parts between two heights."""
    chosen = numpy.nonzero((self.heights >= low) & (self.heights <= high))[0]
    return [(self.points[index].x, self.points[index].y) for index in chosen if self.visible[index] and self.parts[index] in parts]

  def surfaceWeights(self, point):
    """Bone weights of the body's surface nearest to a point."""
    location, normal, polygonIndex, distance = self.tree.find_nearest(point)
    corners = self.polygons[polygonIndex]
    shares = [1 / max((self.points[index] - location).length, 1e-6) for index in corners]
    total = sum(shares)
    weights = {}
    for index, share in zip(corners, shares):
      for name, weight in self.weights[index].items():
        weights[name] = weights.get(name, 0) + weight * share / total
    strongest = sorted(weights.items(), key=lambda item: -item[1])[:4]
    kept = sum(weight for name, weight in strongest)
    return {name: weight / kept for name, weight in strongest}

  def standOff(self, point, clearance, snap=False):
    """The point moved out of the body to a clearance from its surface; with snap, also drawn in to it."""
    location, normal, polygonIndex, distance = self.tree.find_nearest(point)
    offset = point - location
    if offset.dot(normal) > 0 and distance > 1e-6:
      if distance >= clearance and not snap:
        return point
      return location + offset * (clearance / distance)
    return location + normal * clearance
