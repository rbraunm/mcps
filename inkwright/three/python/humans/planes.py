import bpy
import numpy
from common import paints, workFolders

uvName = "planes"
sourceUV = "UVMap"
texels = 1024
bleed = 4
faceArea = numpy.array([[0.70, 0.28], [0.995, 0.665]])
faceShare = 0.7
neckReach = numpy.radians(115.0)
neckAhead = 0.035
neckRadius = 0.12
belowNeck = 0.03
offFace = (0.5 / texels, 0.5 / texels)
outward = numpy.array([1.0, -1.0, 1.0])
tones = ("plane", "deep")


def build(figure, plain):
  """The head's designed planes as a normal map: each area drawn on the face has one normal, so it goes from light to shade as a whole, with a clean edge. Where an area is deep, the map's alpha is 0. A second map holds the band of shadow that a light from below leaves over the eyes."""
  mesh = figure.body.data
  corners = layUV(figure)
  vertices = numpy.empty(len(mesh.loops), dtype=numpy.int32)
  mesh.loops.foreach_get("vertex_index", vertices)
  areas = figure.drawn["planes"]
  loops, weights, texelIndices = rasterized(corners)
  places = numpy.einsum("ijk,ij->ik", plain.places.astype(numpy.float32)[vertices[loops]], weights)
  normals = numpy.array([facing(area, figure.who.sliders) for area in areas], dtype=numpy.float32) * outward
  normals /= numpy.linalg.norm(normals, axis=1)[:, None]
  isDeep = numpy.array([area.get("tone", "plane") == "deep" for area in areas], dtype=numpy.float32)
  bandAreas = figure.drawn["band"]
  isDark = numpy.array([area["dark"] for area in bandAreas] + [False], dtype=numpy.float32)
  wanted = numpy.zeros((len(places), 3), dtype=numpy.float32)
  covered, deep, dark = (numpy.zeros(len(places), dtype=numpy.float32) for _ in range(3))
  # Four samples a texel give the areas soft borders one texel wide, which the shader's hard cut turns back into a clean slanted edge.
  toRight, toTop = texelSteps(places, texelIndices)
  for right, top in ((-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25)):
    sample = places + toRight * right + toTop * top
    chosen = areaOf(sample, areas)
    onArea = chosen >= 0
    found = normals[chosen[onArea]]
    found[:, 0] *= numpy.where(sample[onArea, 0] < 0.0, -1.0, 1.0)
    wanted[onArea] += found
    covered += onArea
    deep[onArea] += isDeep[chosen[onArea]] / 4.0
    dark += isDark[areaOf(sample, bandAreas)] / 4.0
  kept = covered >= 2
  drawnOn = numpy.zeros(texels * texels, dtype=bool)
  drawnOn[texelIndices] = True
  band = numpy.tile(numpy.array([0.0, 0.0, 0.0, 1.0], dtype=numpy.float32), (texels * texels, 1))
  band[texelIndices, :3] = dark[:, None]
  loops, weights, texelIndices, wanted, deep = loops[kept], weights[kept], texelIndices[kept], wanted[kept], deep[kept]
  pixels = numpy.empty((texels * texels, 4), dtype=numpy.float32)
  pixels[:] = (0.5, 0.5, 1.0, 1.0)
  pixels[texelIndices, :3] = inTangentSpace(mesh, wanted, loops, weights) * 0.5 + 0.5
  pixels[texelIndices, 3] = 1.0 - deep
  skin = figure.paint("skin")
  skin[paints.normalMapProperty] = packedImage(f"{figure.who.name}.{uvName}", bled(pixels, drawnOn))
  skin[paints.normalMapUVProperty] = uvName
  skin[paints.deepProperty] = figure.who.paints["skinDeep"]["shade"]
  skin[paints.bandMapProperty] = packedImage(f"{figure.who.name}.band", bled(band, drawnOn))


def packedImage(name, pixels):
  image = bpy.data.images.new(name, texels, texels, alpha=True)
  image.colorspace_settings.name = "Non-Color"
  image.alpha_mode = "CHANNEL_PACKED"
  image.pixels.foreach_set(pixels.reshape(-1))
  image.pack()
  return image


def bled(pixels, drawnOn):
  """The map with the borders of its parts carried outward, so that reading it between texels finds nothing foreign at a seam."""
  pixels, known = pixels.reshape(texels, texels, 4), drawnOn.reshape(texels, texels).copy()
  for _ in range(bleed):
    for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
      near = numpy.roll(known, step, axis=axis) & ~known
      pixels[near] = numpy.roll(pixels, step, axis=axis)[near]
      known |= near
  return pixels


def facing(area, sliders):
  """Which way an area faces (across, forward, up); a slider may turn it from its plain direction to another."""
  plain = numpy.array(area["normal"], dtype=float)
  if "turned" not in area:
    return plain
  return plain + (numpy.array(area["turned"]["normal"]) - plain) * sliders[area["turned"]["by"]]


def layUV(figure):
  """A map of its own for the front of the head and, beside it, the neck unrolled; every other face lies on one texel that changes nothing. Returns the map's corners per face, NaN off the two."""
  mesh = figure.body.data
  source = numpy.empty(len(mesh.loops) * 2)
  mesh.uv_layers[sourceUV].data.foreach_get("uv", source)
  corners = ((source.reshape(-1, 2) - faceArea[0]) / (faceArea[1] - faceArea[0])).reshape(-1, 4, 2)
  isSkin = numpy.zeros(len(corners), dtype=bool)
  isSkin[figure.topology.faceIndices] = True
  onFace = isSkin & ((corners > 0.002) & (corners < 0.998)).all(axis=(1, 2))
  corners[:, :, 0] *= faceShare
  base = figure.shared.baseCoordinates
  joints = [figure.shape.groups[name] for name in ("joint-neck", "joint-head")]
  low, high = (base[joint].mean(axis=0) for joint in joints)
  neck = base[figure.shared.polygons]
  middle = low + (high - low) * ((neck[:, :, [2]] - low[2]) / (high[2] - low[2]))
  middle[:, :, 1] -= neckAhead
  spokes = neck - middle
  turn = numpy.arctan2(spokes[:, :, 0], -spokes[:, :, 1])
  onNeck = isSkin & ~onFace
  onNeck[figure.topology.faceIndices[figure.topology.enclosed(figure.topology.mouthRim())]] = False
  onNeck &= ((numpy.hypot(spokes[:, :, 0], spokes[:, :, 1]) < neckRadius) & (numpy.abs(turn) < neckReach) & (neck[:, :, 2] < high[2]) & (neck[:, :, 2] > low[2] - belowNeck)).all(axis=1)
  heights = neck[onNeck][:, :, 2]
  corners[onNeck, :, 0] = faceShare + (1.0 - faceShare) * (0.5 + turn[onNeck] / neckReach * 0.48)
  corners[onNeck, :, 1] = 0.01 + 0.98 * (heights - heights.min()) / (heights.max() - heights.min())
  corners[~(onFace | onNeck)] = numpy.nan
  layer = mesh.uv_layers.new(name=uvName, do_init=False)
  layer.data.foreach_set("uv", numpy.where(numpy.isnan(corners), offFace, corners).reshape(-1))
  return corners


def texelSteps(places, texelIndices):
  """How a place on the face changes from a texel to the next one on the right and above; 0 at the edge of the map's face."""
  grid = numpy.full((texels * texels, 3), numpy.nan, dtype=numpy.float32)
  grid[texelIndices] = places
  steps = []
  for stride in (1, texels):
    step = grid[numpy.minimum(texelIndices + stride, texels * texels - 1)] - places
    steps.append(numpy.where(numpy.isnan(step), 0.0, step))
  return steps


def rasterized(corners):
  """Every texel on the face: the three face corners (loops) of the triangle it lies in, their weights, and its index in the image. The shared mesh gives the same answer for everybody, so it is kept in the cache folder."""
  path = workFolders.workFolder("cache") / f"facePlanes.npz"
  if path.is_file():
    with numpy.load(path) as stored:
      if numpy.array_equal(stored["corners"], corners, equal_nan=True):
        return stored["loops"], stored["weights"], stored["indices"]
  loops, weights, indices = rasterize(corners)
  numpy.savez(path, corners=corners, loops=loops, weights=weights, indices=indices)
  return loops, weights, indices


def rasterize(corners):
  found = []
  for face in numpy.nonzero(~numpy.isnan(corners[:, 0, 0]))[0]:
    for triangle in ((0, 1, 2), (0, 2, 3)):
      first, second, third = corners[face, triangle] * texels - 0.5
      low = numpy.ceil(numpy.minimum(numpy.minimum(first, second), third)).astype(int)
      high = numpy.floor(numpy.maximum(numpy.maximum(first, second), third)).astype(int)
      along, other = second - first, third - first
      area = along[0] * other[1] - along[1] * other[0]
      if (high < low).any() or abs(area) < 1e-9:
        continue
      columns, rows = numpy.meshgrid(numpy.arange(low[0], high[0] + 1), numpy.arange(low[1], high[1] + 1))
      columns, rows = columns.ravel(), rows.ravel()
      toColumn, toRow = columns - first[0], rows - first[1]
      secondWeight = (toColumn * other[1] - toRow * other[0]) / area
      thirdWeight = (along[0] * toRow - along[1] * toColumn) / area
      inside = (secondWeight >= -1e-6) & (thirdWeight >= -1e-6) & (secondWeight + thirdWeight <= 1.0 + 1e-6)
      if inside.any():
        found.append((numpy.tile(face * 4 + numpy.array(triangle), (int(inside.sum()), 1)),
          numpy.stack([1.0 - secondWeight - thirdWeight, secondWeight, thirdWeight], axis=1)[inside], (rows * texels + columns)[inside]))
  loops, weights, indices = (numpy.concatenate(parts) for parts in zip(*found))
  return loops.astype(numpy.int32), weights.astype(numpy.float32), indices.astype(numpy.int32)


def areaOf(places, areas):
  """Per place the last area that covers it, or -1. An area is a polygon in the front view (across, up) or the side view (forward, up), the same on both sides, and may hold only between two depths (its back and front)."""
  chosen = numpy.full(len(places), -1, dtype=numpy.int32)
  axes = {"front": (0, 2), "side": (1, 2)}
  flat = numpy.abs(places[:, 0]), places[:, 1], places[:, 2]
  for index, area in enumerate(areas):
    if area.get("tone", "plane") not in tones:
      raise ValueError(f"the area {area['name']} has the tone {area['tone']!r}; it is {sorted(tones)}")
    horizontal, vertical = (flat[axis] for axis in axes[area["view"]])
    polygon = numpy.array(area["polygon"], dtype=numpy.float32)
    near = numpy.nonzero((horizontal >= polygon[:, 0].min()) & (horizontal <= polygon[:, 0].max()) & (vertical >= polygon[:, 1].min()) & (vertical <= polygon[:, 1].max()))[0]
    x, y = horizontal[near], vertical[near]
    inside = numpy.zeros(len(near), dtype=bool)
    for start, end in zip(polygon, numpy.roll(polygon, -1, axis=0)):
      if start[1] != end[1]:
        inside ^= ((start[1] > y) != (end[1] > y)) & (x < (end[0] - start[0]) * (y - start[1]) / (end[1] - start[1]) + start[0])
    inside &= (flat[1][near] > area.get("back", -numpy.inf)) & (flat[1][near] < area.get("front", numpy.inf))
    chosen[near[inside]] = index
  return chosen


def inTangentSpace(mesh, wanted, loops, weights):
  mesh.calc_tangents(uvmap=uvName)
  count = len(mesh.loops)
  tangents, normals = numpy.empty(count * 3, dtype=numpy.float32), numpy.empty(count * 3, dtype=numpy.float32)
  signs = numpy.empty(count, dtype=numpy.float32)
  mesh.loops.foreach_get("tangent", tangents)
  mesh.loops.foreach_get("normal", normals)
  mesh.loops.foreach_get("bitangent_sign", signs)
  mesh.free_tangents()
  tangent = numpy.einsum("ijk,ij->ik", tangents.reshape(-1, 3)[loops], weights)
  normal = numpy.einsum("ijk,ij->ik", normals.reshape(-1, 3)[loops], weights)
  bitangent = numpy.cross(normal, tangent) * signs[loops[:, 0], None]
  volume = numpy.einsum("ij,ij->i", tangent, numpy.cross(bitangent, normal))[:, None]
  local = numpy.stack([numpy.einsum("ij,ij->i", wanted, numpy.cross(*axes)) for axes in ((bitangent, normal), (normal, tangent), (tangent, bitangent))], axis=1) / volume
  return local / numpy.linalg.norm(local, axis=1)[:, None]
