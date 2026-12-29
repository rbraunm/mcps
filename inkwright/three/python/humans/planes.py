import bpy
import numpy
from common import paints

uvName = "planes"
sourceUV = "UVMap"
texels = 2048
faceArea = numpy.array([[0.70, 0.28], [0.995, 0.665]])
offFace = (0.5 / texels, 0.5 / texels)
outward = numpy.array([1.0, -1.0, 1.0])


def build(figure, drawn):
  """The head's designed planes as a normal map: each area drawn on the face has one normal, so it goes from light to shade as a whole, with a clean edge."""
  mesh = figure.body.data
  corners = layUV(mesh, figure.topology.faceIndices)
  planeOf, loops, weights, texelIndices = rasterize(corners)
  polygonLoops = numpy.arange(len(mesh.loops)).reshape(-1, 4)
  areas = drawn.face["planes"]
  loopVertices = numpy.empty(len(mesh.loops), dtype=numpy.int32)
  mesh.loops.foreach_get("vertex_index", loopVertices)
  cornerLoops = polygonLoops[planeOf[:, None], loops]
  places = (drawn.places[loopVertices[cornerLoops]].astype(numpy.float32) * weights[:, :, None]).sum(axis=1)
  chosen = areaOf(places, areas)
  onArea = chosen >= 0
  cornerLoops, weights, places, chosen, texelIndices = cornerLoops[onArea], weights[onArea], places[onArea], chosen[onArea], texelIndices[onArea]
  normals = numpy.array([area["normal"] for area in areas], dtype=numpy.float32) * outward
  normals /= numpy.linalg.norm(normals, axis=1)[:, None]
  wanted = normals[chosen]
  wanted[:, 0] *= numpy.where(places[:, 0] < 0.0, -1.0, 1.0)
  pixels = numpy.empty((texels * texels, 4), dtype=numpy.float32)
  pixels[:] = (0.5, 0.5, 1.0, 1.0)
  pixels[texelIndices, :3] = inTangentSpace(mesh, wanted, cornerLoops, weights) * 0.5 + 0.5
  image = bpy.data.images.new(f"{figure.who.name}.{uvName}", texels, texels, alpha=False)
  image.colorspace_settings.name = "Non-Color"
  image.pixels.foreach_set(pixels.reshape(-1))
  image.pack()
  skin = figure.paint("skin")
  skin[paints.normalMapProperty] = image
  skin[paints.normalMapUVProperty] = uvName


def layUV(mesh, skinFaces):
  """The front of the head spread over a whole map of its own; every other face on one texel that changes nothing. Returns the map's corners per face, NaN off the face."""
  source = numpy.empty(len(mesh.loops) * 2)
  mesh.uv_layers[sourceUV].data.foreach_get("uv", source)
  corners = ((source.reshape(-1, 2) - faceArea[0]) / (faceArea[1] - faceArea[0])).reshape(-1, 4, 2)
  inside = numpy.zeros(len(corners), dtype=bool)
  inside[skinFaces] = True
  inside &= ((corners > 0.002) & (corners < 0.998)).all(axis=(1, 2))
  layer = mesh.uv_layers.new(name=uvName, do_init=False)
  layer.data.foreach_set("uv", numpy.where(inside[:, None, None], corners, offFace).reshape(-1))
  return numpy.where(inside[:, None, None], corners, numpy.nan)


def rasterize(corners):
  """Every texel on the face: its polygon, the three polygon corners of the triangle it lies in, their weights, and its index in the image."""
  found = []
  for face in numpy.nonzero(~numpy.isnan(corners[:, 0, 0]))[0]:
    for triangle in ((0, 1, 2), (0, 2, 3)):
      first, second, third = corners[face, triangle] * texels - 0.5
      low = numpy.ceil(numpy.minimum(numpy.minimum(first, second), third)).astype(int)
      high = numpy.floor(numpy.maximum(numpy.maximum(first, second), third)).astype(int)
      if (high < low).any():
        continue
      columns, rows = numpy.meshgrid(numpy.arange(low[0], high[0] + 1), numpy.arange(low[1], high[1] + 1))
      columns, rows = columns.ravel(), rows.ravel()
      along, other = second - first, third - first
      area = along[0] * other[1] - along[1] * other[0]
      if abs(area) < 1e-9:
        continue
      toColumn, toRow = columns - first[0], rows - first[1]
      secondWeight = (toColumn * other[1] - toRow * other[0]) / area
      thirdWeight = (along[0] * toRow - along[1] * toColumn) / area
      inside = (secondWeight >= -1e-6) & (thirdWeight >= -1e-6) & (secondWeight + thirdWeight <= 1.0 + 1e-6)
      count = int(inside.sum())
      if count:
        found.append((numpy.full(count, face), numpy.tile(triangle, (count, 1)),
          numpy.stack([1.0 - secondWeight - thirdWeight, secondWeight, thirdWeight], axis=1)[inside], (rows * texels + columns)[inside]))
  faces, triangles, weights, indices = (numpy.concatenate(parts) for parts in zip(*found))
  return faces, triangles, weights.astype(numpy.float32), indices


def areaOf(places, areas):
  """Per place the last area that covers it, or -1. An area is a polygon in the front view (across, up) or the side view (forward, up), the same on both sides."""
  chosen = numpy.full(len(places), -1, dtype=numpy.int32)
  axes = {"front": (0, 2), "side": (1, 2)}
  flat = numpy.abs(places[:, 0]), places[:, 1], places[:, 2]
  for index, area in enumerate(areas):
    horizontal, vertical = (flat[axis] for axis in axes[area["view"]])
    polygon = numpy.array(area["polygon"], dtype=numpy.float32)
    near = numpy.nonzero((horizontal >= polygon[:, 0].min()) & (horizontal <= polygon[:, 0].max()) & (vertical >= polygon[:, 1].min()) & (vertical <= polygon[:, 1].max()))[0]
    x, y = horizontal[near], vertical[near]
    inside = numpy.zeros(len(near), dtype=bool)
    for start, end in zip(polygon, numpy.roll(polygon, -1, axis=0)):
      crosses = (start[1] > y) != (end[1] > y)
      if start[1] != end[1]:
        inside ^= crosses & (x < (end[0] - start[0]) * (y - start[1]) / (end[1] - start[1]) + start[0])
    chosen[near[inside]] = index
  return chosen


def inTangentSpace(mesh, wanted, cornerLoops, weights):
  mesh.calc_tangents(uvmap=uvName)
  count = len(mesh.loops)
  tangents, normals = numpy.empty(count * 3, dtype=numpy.float32), numpy.empty(count * 3, dtype=numpy.float32)
  signs = numpy.empty(count, dtype=numpy.float32)
  mesh.loops.foreach_get("tangent", tangents)
  mesh.loops.foreach_get("normal", normals)
  mesh.loops.foreach_get("bitangent_sign", signs)
  mesh.free_tangents()
  tangents, normals = tangents.reshape(-1, 3), normals.reshape(-1, 3)
  tangent = (tangents[cornerLoops] * weights[:, :, None]).sum(axis=1)
  normal = (normals[cornerLoops] * weights[:, :, None]).sum(axis=1)
  bitangent = numpy.cross(normal, tangent) * signs[cornerLoops[:, [0]]]
  volume = (tangent * numpy.cross(bitangent, normal)).sum(axis=1)[:, None]
  local = numpy.stack([(wanted * numpy.cross(bitangent, normal)).sum(axis=1), (wanted * numpy.cross(normal, tangent)).sum(axis=1),
    (wanted * numpy.cross(tangent, bitangent)).sum(axis=1)], axis=1) / volume
  return local / numpy.linalg.norm(local, axis=1)[:, None]
