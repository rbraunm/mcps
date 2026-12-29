import bpy
import numpy
from common import paints, workFolders
from . import headFrame

uvName = "planes"
sourceUV = "UVMap"
texels = 2048
bleed = 6
finer = 4
shownFrom = 0.5
# The black line round a head, in half eye distances: the heaviest line of a drawn face.
contourWidth = 0.09
faceArea = numpy.array([[0.70, 0.28], [0.995, 0.665]])
faceShare = 0.7
neckReach = numpy.radians(115.0)
neckAhead = 0.035
neckRadius = 0.12
belowNeck = 0.03
offFace = (0.5 / texels, 0.5 / texels)
outward = numpy.array([1.0, -1.0, 1.0])
tones = ("plane", "deep")
darks = ("shade", "dusk", "black")


def build(figure, plain):
  """The head's designed planes as a map of normals: each area drawn on the face has one normal, told along the skull's axes, so it goes from light to shade as a whole, with a clean edge, whatever an expression does to the skin. Grey is no plane: the skin's own normal holds. Where an area is deep, the map's alpha is 0. A map of tones says which places are darker than the shade when they are in it: dusk in red, black in green. Another map holds the band of shadow that a light from below leaves over the eyes."""
  mesh = figure.body.data
  corners = layUV(figure)
  vertices = numpy.empty(len(mesh.loops), dtype=numpy.int32)
  mesh.loops.foreach_get("vertex_index", vertices)
  sliders = figure.who.sliders
  areas = [shaped(area, sliders) for area in figure.drawn["planes"] if "amount" not in area or sliders[area["amount"]] >= shownFrom]
  loops, weights, texelIndices = rasterized(corners)
  places = numpy.einsum("ijk,ij->ik", plain.places.astype(numpy.float32)[vertices[loops]], weights)
  normals = numpy.array([facing(area, figure.who.sliders) for area in areas], dtype=numpy.float32) * outward
  normals /= numpy.linalg.norm(normals, axis=1)[:, None]
  for area in areas:
    if area.get("dark", "shade") not in darks:
      raise ValueError(f"the area {area['name']} takes {area['dark']!r} in shade; it is one of {darks}")
  isDeep = numpy.array([area.get("tone", "plane") == "deep" for area in areas], dtype=numpy.float32)
  isDusk, isBlack = (numpy.array([area.get("dark", "shade") == name for area in areas], dtype=numpy.float32) for name in ("dusk", "black"))
  bandAreas = figure.drawn["band"]
  isDark = numpy.array([area["dark"] for area in bandAreas] + [False], dtype=numpy.float32)
  drawnOn = numpy.zeros(texels * texels, dtype=bool)
  drawnOn[texelIndices] = True
  chosen, banded = areaOf(places, areas), areaOf(places, bandAreas)
  onArea = chosen >= 0
  told = [normals[chosen] * onArea[:, None], onArea.astype(numpy.float32), *(value[chosen] * onArea for value in (isDeep, isDusk, isBlack)), isDark[banded]]
  told[0][:, 0] *= numpy.where(places[:, 0] < 0.0, -1.0, 1.0)
  # Where areas meet, many samples a texel give a border one texel wide, which the shader's hard cut turns back into a clean slanted edge.
  border = meeting(chosen, texelIndices) | meeting(banded, texelIndices)
  toRight, toTop = (step[border] for step in texelSteps(places, texelIndices))
  sums = [numpy.zeros_like(value[border]) for value in told]
  steps = (numpy.arange(finer) + 0.5) / finer - 0.5
  for right in steps:
    for top in steps:
      sample = places[border] + toRight * right + toTop * top
      found, bandFound = areaOf(sample, areas), areaOf(sample, bandAreas)
      on = found >= 0
      facingHere = normals[found] * on[:, None]
      facingHere[:, 0] *= numpy.where(sample[:, 0] < 0.0, -1.0, 1.0)
      for total, value in zip(sums, (facingHere, on, isDeep[found] * on, isDusk[found] * on, isBlack[found] * on, isDark[bandFound])):
        total += value / finer ** 2
  for value, total in zip(told, sums):
    value[border] = total
  wanted, covered, deep, dusk, black, dark = told
  band, toneMap = (numpy.tile(numpy.array([0.0, 0.0, 0.0, 1.0], dtype=numpy.float32), (texels * texels, 1)) for _ in range(2))
  band[texelIndices, :3] = dark[:, None]
  toneMap[texelIndices, 0], toneMap[texelIndices, 1] = dusk, black
  kept = covered >= 0.5
  texelIndices, wanted, deep = texelIndices[kept], wanted[kept], deep[kept]
  pixels = numpy.empty((texels * texels, 4), dtype=numpy.float32)
  pixels[:] = (0.5, 0.5, 0.5, 1.0)
  wanted /= numpy.linalg.norm(wanted, axis=1)[:, None]
  pixels[texelIndices, :3] = wanted @ headFrame.axesOf(figure).T * 0.5 + 0.5
  pixels[texelIndices, 3] = 1.0 - deep
  skin = figure.paint("skin")
  skin[paints.planeMapProperty] = packedImage(f"{figure.who.name}.{uvName}", bled(pixels, drawnOn))
  skin[paints.normalMapUVProperty] = uvName
  skin[paints.deepProperty] = figure.who.paints["skinDeep"]["shade"]
  skin[paints.contourProperty] = contourWidth * float(figure.own.unit)
  skin[paints.duskProperty] = figure.who.paints["skinDusk"]["shade"]
  skin[paints.toneMapProperty] = packedImage(f"{figure.who.name}.tones", bled(toneMap, drawnOn))
  skin[paints.bandMapProperty] = packedImage(f"{figure.who.name}.band", bled(band, drawnOn))


def meeting(chosen, texelIndices):
  """Which texels have a neighbour in another area."""
  grid = numpy.full(texels * texels, -2, dtype=numpy.int32)
  grid[texelIndices] = chosen
  grid = grid.reshape(texels, texels)
  differs = numpy.zeros_like(grid, dtype=bool)
  for axis in (0, 1):
    for step in (1, -1):
      other = numpy.roll(grid, step, axis=axis)
      differs |= (other != grid) & (other != -2)
  return differs.reshape(-1)[texelIndices]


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


def shaped(area, sliders):
  """The area with its outline moved toward its other one as far as a slider says."""
  if "toward" not in area:
    return area
  plain, other = (numpy.array(outline, dtype=float) for outline in (area["polygon"], area["toward"]["polygon"]))
  return {**area, "polygon": plain + (other - plain) * sliders[area["toward"]["by"]]}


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
  path = workFolders.workFolder("cache") / "facePlanes.npz"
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
