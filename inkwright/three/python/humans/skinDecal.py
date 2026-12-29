import numpy
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


class Skin:
  """The body's skin as triangles, for laying things on it that then move with it."""

  def __init__(self, coordinates, skinPolygons):
    self.triangles = numpy.concatenate([skinPolygons[:, [0, 1, 2]], skinPolygons[:, [0, 2, 3]]])
    self.tree = BVHTree.FromPolygons(coordinates.tolist(), self.triangles.tolist())

  def project(self, origin, direction):
    """The point where a ray meets the skin, and the skin's normal there."""
    location, normal, _, _ = self.tree.ray_cast(Vector(origin), Vector(direction).normalized())
    if location is None:
      raise ValueError(f"nothing of the skin lies along {tuple(direction)} from {tuple(origin)}")
    return numpy.array(location), numpy.array(normal)

  def nearest(self, point):
    """The point of the skin nearest to a place, and the skin's normal there."""
    location, normal, _, _ = self.tree.find_nearest(Vector(point))
    return numpy.array(location), numpy.array(normal)

  def bind(self, points, coordinates):
    """Ties points near the skin to its triangles: corner vertices, their weights, and the height above the triangle."""
    points = numpy.asarray(points, dtype=float)
    found = [self.tree.find_nearest(Vector(point)) for point in points.tolist()]
    feet = numpy.array([location for location, _, _, _ in found])
    corners = self.triangles[[triangle for _, _, triangle, _ in found]].astype(numpy.int64)
    first, second, third = (coordinates[corners[:, corner]] for corner in range(3))
    normals = numpy.cross(second - first, third - first)
    areas = (normals * normals).sum(axis=1)
    secondWeights = (numpy.cross(feet - first, third - first) * normals).sum(axis=1) / areas
    thirdWeights = (numpy.cross(second - first, feet - first) * normals).sum(axis=1) / areas
    weights = numpy.stack([1.0 - secondWeights - thirdWeights, secondWeights, thirdWeights], axis=1)
    heights = ((points - feet) * normals).sum(axis=1) / numpy.sqrt(areas)
    return Binding(corners, weights, heights)


class Binding:
  def __init__(self, corners, weights, heights):
    self.corners = corners
    self.weights = weights
    self.heights = heights

  def follow(self, coordinates):
    """Where the bound points are when the skin has these coordinates."""
    first, second, third = (coordinates[self.corners[:, corner]] for corner in range(3))
    normals = numpy.cross(second - first, third - first)
    normals /= numpy.linalg.norm(normals, axis=1)[:, None]
    return first * self.weights[:, [0]] + second * self.weights[:, [1]] + third * self.weights[:, [2]] + normals * self.heights[:, None]

  def blend(self, perVertex):
    """Values of skin vertices carried over to the bound points."""
    return (perVertex[self.corners] * self.weights).sum(axis=1)


def meshObject(name, vertices, faces, materials, collections, rig):
  mesh = bpy.data.meshes.new(name)
  mesh.from_pydata(numpy.asarray(vertices).tolist(), [], [tuple(face) for face in faces])
  mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
  for material in materials:
    mesh.materials.append(material)
  item = bpy.data.objects.new(name, mesh)
  for collection in collections:
    collection.objects.link(item)
  item.parent = rig
  item.modifiers.new("Armature", "ARMATURE").object = rig
  return item
