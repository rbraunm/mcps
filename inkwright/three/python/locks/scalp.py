import math
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

scalpGroup = "scalp"
centreDepth = 1.2
hairlineStep = 2.0
normalSpread = 5.0
skinReach = 2.5


def bodyOf(rig):
  who = rig.name.removesuffix(".rig")
  for child in rig.children:
    if child.name == f"{who}.body":
      return child
  raise ValueError(f"{rig.name} has no child {who}.body")


def direction(azimuth, elevation):
  """Unit vector from the skull's centre: azimuth 0 is the face, 90 the person's left, 180 the back; elevation 90 is the top."""
  azimuthAngle = math.radians(azimuth)
  elevationAngle = math.radians(elevation)
  flat = math.cos(elevationAngle)
  return Vector((flat * math.sin(azimuthAngle), -flat * math.cos(azimuthAngle), math.sin(elevationAngle)))


class Scalp:
  """The hair-bearing skin of a body at rest, in the rig's space."""

  def __init__(self, rig):
    body = bodyOf(rig)
    if scalpGroup not in body.vertex_groups:
      raise ValueError(f"{body.name} has no vertex group {scalpGroup}")
    skinPoints, skinPolygons, self.points, self.normals, self.polygons = restSkin(rig, body)
    lowest = Vector(min(point[axis] for point in self.points) for axis in range(3))
    highest = Vector(max(point[axis] for point in self.points) for axis in range(3))
    self.radius = (highest.x - lowest.x) / 2
    self.centre = Vector(((lowest.x + highest.x) / 2, (lowest.y + highest.y) / 2, highest.z - centreDepth * self.radius))
    self.tree = BVHTree.FromPolygons(self.points, self.polygons)
    self.skinTree = BVHTree.FromPolygons(skinPoints, skinPolygons)
    self.hairlines = {}

  def skinDistance(self, outward):
    """How far the outside of the head is from the skull's centre in a direction, or None where the head has ended."""
    reach = skinReach * self.radius
    point, _, _, _ = self.skinTree.ray_cast(self.centre + outward * reach, -outward, reach)
    return None if point is None else (point - self.centre).length

  def cast(self, azimuth, elevation):
    point, normal, _, _ = self.tree.ray_cast(self.centre, direction(azimuth, elevation))
    return point, normal

  def hairlineElevation(self, azimuth):
    """The lowest elevation at which this azimuth still has scalp."""
    key = round(azimuth, 3)
    if key not in self.hairlines:
      onScalp = 90.0
      if self.cast(azimuth, onScalp)[0] is None:
        raise ValueError("the top of the head is not in the scalp")
      while onScalp > -90.0 and self.cast(azimuth, onScalp - hairlineStep)[0] is not None:
        onScalp -= hairlineStep
      offScalp = onScalp - hairlineStep
      for _ in range(6):
        middle = (onScalp + offScalp) / 2
        if self.cast(azimuth, middle)[0] is None:
          offScalp = middle
        else:
          onScalp = middle
      self.hairlines[key] = onScalp
    return self.hairlines[key]

  def heightOf(self, point):
    """How high a point of the head is on the scalp: 0 on the hairline under it, 1 on top."""
    outward = (point - self.centre).normalized()
    azimuth = math.degrees(math.atan2(outward.x, -outward.y))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, outward.z))))
    hairline = self.hairlineElevation(round(azimuth))
    return max(0.0, min(1.0, (elevation - hairline) / (90.0 - hairline)))

  def root(self, azimuth, height):
    """A place on the scalp: height 0 is the hairline at this azimuth, 1 the top. Returns point, normal, down, side."""
    if not 0.0 <= height <= 1.0:
      raise ValueError(f"root height {height} is outside 0 to 1")
    hairline = self.hairlineElevation(azimuth)
    elevation = hairline + (90.0 - hairline) * height
    point, _ = self.cast(azimuth, elevation)
    radial = direction(azimuth, elevation)
    normal = Vector((0.0, 0.0, 0.0))
    for azimuthOffset, elevationOffset in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
      _, nearNormal = self.cast(azimuth + azimuthOffset * normalSpread, min(90.0, max(hairline, elevation + elevationOffset * normalSpread)))
      if nearNormal is not None:
        normal += nearNormal if nearNormal.dot(radial) > 0 else -nearNormal
    normal.normalize()
    azimuthAngle = math.radians(azimuth)
    side = Vector((math.cos(azimuthAngle), math.sin(azimuthAngle), 0.0))
    side = (side - normal * side.dot(normal)).normalized()
    down = side.cross(normal)
    if down.dot(direction(azimuth, elevation - 90.0)) < 0:
      down = -down
    return point, normal, down, side


def restSkin(rig, body):
  """The body as it is at rest with every modifier but the pose: all its points and polygons, then the scalp's points, normals and polygons."""
  groupIndex = body.vertex_groups[scalpGroup].index
  posePosition = rig.data.pose_position
  rig.data.pose_position = "REST"
  try:
    bpy.context.view_layer.update()
    evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    toRig = rig.matrix_world.inverted() @ evaluated.matrix_world
    turn = toRig.to_3x3().inverted().transposed()
    skinPoints = [toRig @ vertex.co for vertex in mesh.vertices]
    skinPolygons = [tuple(polygon.vertices) for polygon in mesh.polygons]
    scalpIndex = {}
    points = []
    normals = []
    for vertex in mesh.vertices:
      if any(element.group == groupIndex and element.weight > 0.5 for element in vertex.groups):
        scalpIndex[vertex.index] = len(points)
        points.append(skinPoints[vertex.index])
        normals.append((turn @ vertex.normal).normalized())
    polygons = [tuple(scalpIndex[index] for index in polygon) for polygon in skinPolygons if all(index in scalpIndex for index in polygon)]
    evaluated.to_mesh_clear()
  finally:
    rig.data.pose_position = posePosition
    bpy.context.view_layer.update()
  if not polygons:
    raise ValueError(f"{body.name} has no faces in the vertex group {scalpGroup}")
  return skinPoints, skinPolygons, points, normals, polygons
