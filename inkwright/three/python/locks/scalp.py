import math
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

scalpGroup = "scalp"
centreDepth = 1.2
hairlineStep = 2.0
skinReach = 2.5
neckReach = 1.5
massEdge = 30.0
# Azimuth and elevation at which the hair begins to stand off the head, and where it stands off in full.
swellFrom = (60.0, 75.0)
swellFull = (105.0, 30.0)


def eased(share):
  share = min(1.0, max(0.0, share))
  return share * share * (3.0 - 2.0 * share)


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
    skinPoints, skinPolygons, self.points, self.polygons = restSkin(rig, body)
    lowest = Vector(min(point[axis] for point in self.points) for axis in range(3))
    highest = Vector(max(point[axis] for point in self.points) for axis in range(3))
    self.radius = (highest.x - lowest.x) / 2
    self.centre = Vector(((lowest.x + highest.x) / 2, (lowest.y + highest.y) / 2, highest.z - centreDepth * self.radius))
    self.tree = BVHTree.FromPolygons(self.points, self.polygons)
    self.skinTree = BVHTree.FromPolygons(skinPoints, skinPolygons)
    self.hairlines = {}
    self.heads = {}

  def skinDistance(self, outward):
    """How far the outside of the head is from the skull's centre in a direction, or None where the head has ended."""
    reach = skinReach * self.radius
    point, _, _, _ = self.skinTree.ray_cast(self.centre + outward * reach, -outward, reach)
    return None if point is None else (point - self.centre).length

  def massDistance(self, outward, lift):
    """How far the body of the hair is from the skull's centre in a direction: the head, plus the lift where the scalp is under it, sinking to the skin round the hairline."""
    key = (round(outward.x, 3), round(outward.y, 3), round(outward.z, 3))
    if key not in self.heads:
      azimuth = math.degrees(math.atan2(outward.x, -outward.y))
      elevation = math.degrees(math.asin(max(-1.0, min(1.0, outward.z))))
      above = min(1.0, max(0.0, (elevation - self.hairlineElevation(round(azimuth))) / massEdge + 0.1))
      skin = self.skinDistance(outward)
      self.heads[key] = (self.radius if skin is None else min(skin, neckReach * self.radius), above * (2.0 - above))
    head, share = self.heads[key]
    return head + lift * self.radius * share

  def flowDistance(self, outward, lift, swell):
    """How far the surface the locks flow over is from the skull's centre: the body of the hair, standing off the head by the swell at the sides and by its second value at the back, down to the nape."""
    skin = self.skinDistance(outward)
    head = self.radius if skin is None else min(skin, neckReach * self.radius)
    azimuth = abs(math.degrees(math.atan2(outward.x, -outward.y)))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, outward.z))))
    share = eased((azimuth - swellFrom[0]) / (swellFull[0] - swellFrom[0])) * eased((swellFrom[1] - elevation) / (swellFrom[1] - swellFull[1]))
    beside, behind = swell
    stands = beside + (behind - beside) * eased((azimuth - swellFull[0]) / (180.0 - swellFull[0]))
    return max(self.massDistance(outward, lift), head + (lift + stands) * share * self.radius)

  def cast(self, azimuth, elevation):
    """The scalp's point in a direction from the skull's centre, or None where there is no scalp."""
    return self.tree.ray_cast(self.centre, direction(azimuth, elevation))[0]

  def hairlineElevation(self, azimuth):
    """The lowest elevation at which this azimuth still has scalp."""
    key = round(azimuth, 3)
    if key not in self.hairlines:
      onScalp = 90.0
      if self.cast(azimuth, onScalp) is None:
        raise ValueError("the top of the head is not in the scalp")
      while onScalp > -90.0 and self.cast(azimuth, onScalp - hairlineStep) is not None:
        onScalp -= hairlineStep
      offScalp = onScalp - hairlineStep
      for _ in range(6):
        middle = (onScalp + offScalp) / 2
        if self.cast(azimuth, middle) is None:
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


def restSkin(rig, body):
  """The body as it is at rest with every modifier but the pose: all its points and polygons, then the scalp's points and polygons."""
  groupIndex = body.vertex_groups[scalpGroup].index
  posePosition = rig.data.pose_position
  rig.data.pose_position = "REST"
  try:
    bpy.context.view_layer.update()
    evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    toRig = rig.matrix_world.inverted() @ evaluated.matrix_world
    skinPoints = [toRig @ vertex.co for vertex in mesh.vertices]
    skinPolygons = [tuple(polygon.vertices) for polygon in mesh.polygons]
    scalpIndex = {}
    points = []
    for vertex in mesh.vertices:
      if any(element.group == groupIndex and element.weight > 0.5 for element in vertex.groups):
        scalpIndex[vertex.index] = len(points)
        points.append(skinPoints[vertex.index])
    polygons = [tuple(scalpIndex[index] for index in polygon) for polygon in skinPolygons if all(index in scalpIndex for index in polygon)]
    evaluated.to_mesh_clear()
  finally:
    rig.data.pose_position = posePosition
    bpy.context.view_layer.update()
  if not polygons:
    raise ValueError(f"{body.name} has no faces in the vertex group {scalpGroup}")
  return skinPoints, skinPolygons, points, polygons
