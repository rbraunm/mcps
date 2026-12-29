import math
import bpy
from mathutils import geometry


def meshObject(name, vertices, faces, uvs, collection, material):
  """A mesh object whose UV map is given per vertex, in metres."""
  mesh = bpy.data.meshes.new(name)
  mesh.from_pydata(vertices, [], faces)
  layer = mesh.uv_layers.new(name="UVMap")
  for loop in mesh.loops:
    layer.data[loop.index].uv = uvs[loop.vertex_index]
  mesh.materials.append(material)
  item = bpy.data.objects.new(name, mesh)
  collection.objects.link(item)
  return item


class Pieces:
  """Collects quads and triangles with their own corners, to become one mesh object."""

  def __init__(self):
    self.vertices = []
    self.uvs = []
    self.faces = []

  def face(self, corners, uvs):
    start = len(self.vertices)
    self.vertices.extend(corners)
    self.uvs.extend(uvs)
    self.faces.append(tuple(range(start, start + len(corners))))

  def box(self, low, high, grain, shift=(0.0, 0.0)):
    """An axis-aligned box; U runs along the grain axis on every face that has it."""
    for axis in range(3):
      first, second = [other for other in range(3) if other != axis]
      if second == grain:
        first, second = second, first
      for side, order in ((low[axis], (0, 1, 2, 3)), (high[axis], (3, 2, 1, 0))):
        corners = []
        uvs = []
        for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
          corner = [0.0, 0.0, 0.0]
          corner[axis] = side
          corner[first] = high[first] if a else low[first]
          corner[second] = high[second] if b else low[second]
          corners.append(tuple(corner))
          uvs.append((corner[first] + shift[0], corner[second] + shift[1]))
        self.face([corners[index] for index in order], [uvs[index] for index in order])

  def cylinder(self, center, radius, low, high, segments=16):
    ring = [(center[0] + radius * math.cos(2 * math.pi * step / segments), center[1] + radius * math.sin(2 * math.pi * step / segments)) for step in range(segments)]
    for step in range(segments):
      (x1, y1), (x2, y2) = ring[step], ring[(step + 1) % segments]
      u1, u2 = radius * 2 * math.pi * step / segments, radius * 2 * math.pi * (step + 1) / segments
      self.face([(x1, y1, low), (x2, y2, low), (x2, y2, high), (x1, y1, high)], [(u1, low), (u2, low), (u2, high), (u1, high)])
    self.face([(x, y, high) for x, y in ring], list(ring))

  def build(self, name, collection, material):
    return meshObject(name, self.vertices, self.faces, self.uvs, collection, material)


def pointedArch(centerX, sill, width, height, steps=10):
  """The outline of a window with a pointed top, anticlockwise from the lower left, as (x, z) pairs."""
  half = width / 2.0
  rise = width * math.sin(math.radians(60.0))
  spring = sill + height - rise
  if spring <= sill:
    raise ValueError(f"a pointed window {width} wide needs more than {rise:.2f} of height, not {height}")
  outline = [(centerX - half, sill), (centerX + half, sill)]
  for step in range(steps + 1):
    angle = math.radians(60.0 * step / steps)
    outline.append((centerX - half + width * math.cos(angle), spring + width * math.sin(angle)))
  for step in range(1, steps + 1):
    angle = math.radians(120.0 + 60.0 * step / steps)
    outline.append((centerX + half + width * math.cos(angle), spring + width * math.sin(angle)))
  return outline


def archHalfWidth(width, sill, height, z):
  """Half the clear width of the pointed window at height z."""
  rise = width * math.sin(math.radians(60.0))
  spring = sill + height - rise
  if z <= spring:
    return width / 2.0
  return math.sqrt(width * width - (z - spring) ** 2) - width / 2.0


def pierced(outer, hole):
  """Triangles filling the outer outline around the hole; returns points and faces."""
  points = list(outer) + list(hole)
  triangles = geometry.tessellate_polygon([[(x, z, 0.0) for x, z in outer], [(x, z, 0.0) for x, z in hole]])
  return points, [tuple(triangle) for triangle in triangles]
