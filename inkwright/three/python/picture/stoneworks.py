"""Painted stone as arrays: large uneven blocks, broken joints, brush marks and dark runs, drawn by numbers so that every place can have its own."""
import hashlib
import json
import pathlib
import numpy
import bpy
from common.workFolders import workFolder


def grown(values, shape):
  """A small grid of values enlarged to a shape, smoothly."""
  rows = numpy.linspace(0.0, values.shape[0] - 1.001, shape[0])
  columns = numpy.linspace(0.0, values.shape[1] - 1.001, shape[1])
  top, left = rows.astype(int), columns.astype(int)
  down, across = rows - top, columns - left
  down, across = (down * down * (3.0 - 2.0 * down))[:, None], (across * across * (3.0 - 2.0 * across))[None, :]
  upper = values[top][:, left] * (1.0 - across) + values[top][:, left + 1] * across
  lower = values[top + 1][:, left] * (1.0 - across) + values[top + 1][:, left + 1] * across
  return upper * (1.0 - down) + lower * down


class Surface:
  """A painted face of stone, width by height in metres; rows of its arrays run upward from the lower edge."""

  def __init__(self, width, height, density, seed):
    self.width, self.height = width, height
    self.shape = (int(round(height * density)), int(round(width * density)))
    self.chance = numpy.random.default_rng(seed)
    self.x = ((numpy.arange(self.shape[1]) + 0.5) / density)[None, :].repeat(self.shape[0], axis=0)
    self.y = ((numpy.arange(self.shape[0]) + 0.5) / density)[:, None].repeat(self.shape[1], axis=1)

  def noise(self, across, along, octaves=1):
    """Smooth noise from 0 to 1 whose marks are about across metres wide and along metres high."""
    total, weight, sum = 0.0, 1.0, 0.0
    for octave in range(octaves):
      cells = (int(self.height / along * 2 ** octave) + 3, int(self.width / across * 2 ** octave) + 3)
      total = total + weight * grown(self.chance.random(cells), self.shape)
      sum += weight
      weight *= 0.5
    return total / sum

  def slanted(self, wide, long, slope):
    """Brush strokes: noise drawn out along a slope."""
    reach = self.width + abs(slope) * self.height + 1.0
    cells = self.chance.random((int(self.height / long) + 3, int(reach / wide) + 3))
    u = (self.x + slope * self.y + (abs(slope) * self.height if slope < 0.0 else 0.0)) / wide
    v = self.y / long
    column, row = u.astype(int), v.astype(int)
    a, b = u - column, v - row
    column, row = numpy.minimum(column, cells.shape[1] - 2), numpy.minimum(row, cells.shape[0] - 2)
    a, b = a * a * (3 - 2 * a), b * b * (3 - 2 * b)
    return (cells[row, column] * (1 - a) + cells[row, column + 1] * a) * (1 - b) + (cells[row + 1, column] * (1 - a) + cells[row + 1, column + 1] * a) * b


def spread(values):
  low, high = numpy.percentile(values, (2, 98))
  return numpy.clip((values - low) / (high - low), 0.0, 1.0)


def soft(values, low, high):
  return numpy.clip((values - low) / (high - low), 0.0, 1.0)


def cut(length, low, high, chance, avoid=(), apart=0.0):
  """Places along a length, uneven steps apart, kept away from the ones to avoid."""
  while True:
    places = [0.0]
    while places[-1] < length:
      places.append(places[-1] + chance.uniform(low, high))
    inner = places[1:-1]
    if length - inner[-1] < low * 0.5:
      inner = inner[:-1]
    if all(abs(place - other) > apart for place in inner for other in avoid):
      return inner
    apart *= 0.97


def blocks(surface, courses, lengths, roughness):
  """For every point: the distance to the nearest joint, the place of its block in its own number, and whether that joint lies above it."""
  chance = surface.chance
  warp = 0.05 * (surface.noise(0.9, 0.9, 2) - 0.5) + roughness * (surface.noise(0.12, 0.12, 3) - 0.5)
  bend = 0.05 * (surface.noise(0.9, 0.9, 2) - 0.5) + roughness * (surface.noise(0.12, 0.12, 3) - 0.5)
  x, y = surface.x + bend, surface.y + warp
  levels = numpy.array([-9.0, *cut(surface.height, *courses, chance), surface.height + 9.0])
  row = numpy.searchsorted(levels, y) - 1
  below, above = y - levels[row], levels[row + 1] - y
  distance = numpy.minimum(below, above)
  block = numpy.zeros(surface.shape)
  before = ()
  for index in range(len(levels) - 1):
    joints = cut(surface.width, *lengths, chance, before, 0.22)
    before = joints
    edges = numpy.array([-9.0, *joints, surface.width + 9.0])
    here = row == index
    column = numpy.searchsorted(edges, x[here]) - 1
    distance[here] = numpy.minimum(distance[here], numpy.minimum(x[here] - edges[column], edges[column + 1] - x[here]))
    block[here] = chance.random(len(edges))[column]
  return distance, block, above


def painted(width, height, density, seed, courses, lengths, joint, blackFrom=None, runs=0.7, roughness=0.05, dark=None, blackest=None, opening=None):
  """The four values of a stone face at every point, 0 to 1: how light its paint is, where a brush leaves the light first, how much of it is drawn line or black, and its pale broken edges.

  blackFrom is the height from which the face is black, its lower edge hanging down in runs. dark is the share of the face that sinks into black here and there, blackest a place (its middle, its reach) round which it does so most. opening tells a window: low and high corners, the width of its left and right jambs, of its sill, the height of a jamb's stones, and it may tell a ledge beside it (left, right, top).
  """
  surface = Surface(width, height, density, seed)
  distance, block, above = blocks(surface, courses, lengths, roughness)
  hatch = spread(0.4 * surface.slanted(0.012, 0.09, 0.8) + 0.35 * surface.slanted(0.022, 0.17, 0.65) + 0.25 * surface.slanted(0.05, 0.3, 0.75))
  speckle = spread(surface.noise(0.016, 0.014, 2))
  mottle = spread(surface.noise(0.32, 0.26, 4))
  wash = spread(surface.noise(1.3, 1.0, 2))
  tone = 0.36 * block + 0.2 * mottle + 0.12 * wash + 0.18 * hatch + 0.14 * speckle
  brush = spread(0.35 * mottle + 0.3 * speckle + 0.35 * hatch + 0.3 * surface.noise(0.07, 0.05, 2))
  pressed = joint * (0.25 + 1.6 * spread(surface.noise(0.28, 0.28, 2)) ** 2)
  chips = 0.045 * soft(surface.noise(0.055, 0.05, 2), 0.66, 0.85) * soft(surface.noise(0.3, 0.3), 0.45, 0.65)
  heavy = pressed + chips
  line = 1.0 - soft(distance, heavy, heavy + 0.007)
  grime = (1.0 - soft(distance, 0.0, 0.12 * spread(surface.noise(0.2, 0.2, 2)) + 0.004)) * (0.35 + 0.4 * hatch)
  pale = (1.0 - soft(numpy.abs(distance - heavy - 0.012), 0.004, 0.01)) * soft(surface.noise(0.12, 0.12, 2) + 0.25 * hatch, 0.62, 0.78)
  black = numpy.maximum(line, grime)
  strands = (0.6 * surface.noise(0.05, 1.6, 2) + 0.7 * surface.noise(0.17, 2.2, 2)) ** 3.0 * soft(surface.noise(0.4, 2.5, 2), 0.3, 0.75)
  strands = strands / strands.max()
  if blackFrom is not None:
    edge = blackFrom + 1.1 * (block - 0.5) + 0.5 * (spread(surface.noise(0.35, 9.0, 3)) - 0.5) - runs * strands
    # The stones sink into the dark: a slow uneven fall, worked with the brush, and only some of the damp hangs down hard-edged.
    sinking = soft(surface.y + 0.9 * (mottle - 0.5) + 0.5 * (hatch - 0.5) + 0.7 * (wash - 0.5), blackFrom - 1.0, blackFrom + 0.55) ** 1.3
    hung = numpy.maximum(sinking, 0.75 * soft(surface.y, edge + 0.35, edge + 0.6) * soft(sinking, 0.15, 0.5))
    black = numpy.maximum(black, hung)
    pale = pale * (1.0 - hung)
  # Under some joints the damp has run down the stone.
  damp = soft(0.42 * strands * soft(wash, 0.35, 0.8) - above, 0.0, 0.03)
  black = numpy.maximum(black, 0.85 * damp)
  if dark is not None:
    # Large blacks from which single stones come out: whole blocks sink, with soft worked borders.
    nearness = 0.0
    if blackest is not None:
      (x, y), wide = blackest
      nearness = 0.9 * numpy.exp(-((surface.x - x) ** 2 + (surface.y - y) ** 2) / wide ** 2)
    sunk = soft(0.62 * spread(surface.noise(1.9, 1.3, 2)) + 0.38 * block+ 0.16 * (hatch - 0.5) + nearness, 1.0 - dark - 0.13, 1.0 - dark + 0.13)
    black, pale, tone = numpy.maximum(black, 0.94 * sunk), pale * (1.0 - sunk) * 0.6, tone * 0.72
  if opening is not None:
    tone, black, pale = framed(surface, opening, tone, black, pale, speckle, hatch, mottle)
    line = numpy.zeros(surface.shape)
  return numpy.stack((numpy.clip(tone, 0.0, 1.0), brush, numpy.clip(black, 0.0, 1.0), numpy.clip(pale * (1.0 - line), 0.0, 1.0)), axis=-1)


def framed(surface, opening, tone, black, pale, speckle, hatch, mottle):
  """Paler, rougher stones round a window: jambs in short blocks at its sides, a broken bright sill, and the dark they stand out from."""
  x = surface.x + 0.05 * (surface.noise(0.16, 0.12, 4) - 0.5)
  y = surface.y + 0.04 * (surface.noise(0.14, 0.2, 4) - 0.5)
  (left, low), (right, high) = opening["low"], opening["high"]
  outerLeft, outerRight = left - opening["jambs"][0], right + opening["jambs"][1]
  bottom = low - opening["sill"]
  onSides = (((x > outerLeft) & (surface.x < left)) | ((surface.x > right) & (x < outerRight))) & (y > low - 0.02)
  onSill = (y > bottom) & (surface.y < low + 0.01) & (x > outerLeft - 0.05) & (x < outerRight + 0.05)
  frame = onSides | onSill
  nearFrame = (x > outerLeft - 0.022) & (x < outerRight + 0.022) & (y > bottom - 0.03) & ~frame
  rows = (y - low) / opening["blocks"] + 0.35 * (surface.x > right)
  joint = numpy.abs(rows - numpy.round(rows)) * opening["blocks"]
  worn = 0.45 * mottle + 0.3 * speckle + 0.25 * hatch
  tone = numpy.where(frame, 0.4 + 0.6 * worn, tone)
  broken = soft(0.6 * surface.noise(0.03, 0.09, 3) + 0.4 * hatch, 0.6, 0.72) * soft(surface.noise(0.3, 0.3), 0.5, 0.7)
  lines = numpy.where(onSides, 1.0 - soft(joint, 0.006, 0.016), 0.0)
  black = numpy.where(frame, numpy.maximum(lines, 0.75 * broken), numpy.where(nearFrame, numpy.maximum(black, 0.9), black))
  lip = onSill & (surface.y > low - 0.35 * opening["sill"])
  pale = numpy.where(frame, numpy.where(lip, 1.0, 0.8 * soft(worn, 0.6, 0.75)), pale)
  if "ledge" in opening:
    first, last, top = opening["ledge"]
    inside = numpy.minimum(numpy.minimum(x - first, last - x), top - y)
    tone = numpy.where(inside > 0.0, tone * 0.6 + 0.5, tone)
    black = numpy.where(inside > 0.02, black * 0.5, numpy.where(inside > -0.012, 1.0, black))
    pale = numpy.where((inside > 0.02) & (top - y < 0.045), 1.0, numpy.where(inside > 0.0, 0.0, pale))
  return tone, black, pale


def picture(name, **faceData):
  """The painted face as an image of Blender's, from the cache when it was painted before with this data by this code."""
  code = pathlib.Path(__file__).read_bytes()
  key = hashlib.sha256(code + json.dumps(faceData, sort_keys=True).encode()).hexdigest()[:16]
  folder = workFolder("cache") / "stone"
  folder.mkdir(exist_ok=True)
  kept = folder / f"{name}.{key}.npy"
  if not kept.exists():
    values = painted(**faceData)
    for older in folder.glob(f"{name}.*.npy"):
      older.unlink()
    numpy.save(kept, (values * 255.0 + 0.5).astype(numpy.uint8))
  values = numpy.load(kept).astype(numpy.float32) / 255.0
  existing = bpy.data.images.get(name)
  if existing is not None:
    bpy.data.images.remove(existing)
  image = bpy.data.images.new(name, values.shape[1], values.shape[0], alpha=True, is_data=True)
  image.alpha_mode = "CHANNEL_PACKED"
  image.pixels.foreach_set(values.ravel())
  image.update()
  image.pack()
  return image
