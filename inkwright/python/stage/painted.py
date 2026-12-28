"""A place drawn from one spot in parts: each lies on a plane of its own in the space of the stage, a wall so far away or the ground, and is thrown onto it from the
spot it is drawn from. Seen from there it is the drawing itself; when the eye moves the parts shift against each other."""
import dataclasses
import functools
import math
import os

import cv2
import numpy

from artwork import studio
from artwork.curves import DrawingError
from artwork.painting import Window, asBytes, painted

# So many pixels a unit of the drawing is kept at.
finer = 2


@dataclasses.dataclass(frozen=True)
class Held:
  """The picture of a part, colours by their alpha, and where in the drawing it lies."""
  picture: numpy.ndarray
  low: tuple
  high: tuple


def heldPart(folder, name):
  path = os.path.join(folder, "parts", f"{name}.json")
  if not os.path.isfile(path):
    raise DrawingError(f"a painted place names the part {name}, and {folder} has none of that name")
  return heldAt(folder, name, os.stat(path).st_mtime_ns, os.stat(os.path.join(folder, "styles.json")).st_mtime_ns)


@functools.lru_cache(maxsize=128)
def heldAt(folder, name, _changed, _coloured):
  with studio.openProject(folder).reading() as library:
    shapes = library.shapes(name, [], {}, 0.2)
    spots = numpy.concatenate([numpy.asarray(ring).reshape(-1, 2) for shape in shapes for ring in shape.rings])
    low, high = numpy.floor(spots.min(0)) - 1, numpy.ceil(spots.max(0)) + 1
    whole = asBytes(painted(shapes, library, Window(*low, *(high - low), finer)))
  whole[..., :3] = (whole[..., :3].astype(numpy.uint16) * whole[..., 3:] // 255).astype(numpy.uint8)
  return Held(whole, tuple(low), tuple(high))


@functools.lru_cache(maxsize=64)
def colourNamed(folder, name, _coloured):
  with studio.openProject(folder).reading() as library:
    text = library.style(name).colour
  return numpy.array([int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)], numpy.float32)


def swung(layer, down, frame):
  """How far cloth that hangs from its upper edge swings to the side, in head lengths: a wave that runs down it."""
  seed = sum(map(ord, layer.name)) % 7 / 7
  slow, fast = (numpy.sin(2 * math.pi * (frame / 24 / long - down * waves + seed)) for long, waves in ((2.8, 0.6), (1.2, 1.5)))
  return layer.waves * down ** 1.4 * (0.75 * slow + 0.25 * fast)


def framed(layer, held, told, view, scale, middle, shape, ahead, right):
  """The rows and columns of the picture in which a part can be seen, or all of them where it reaches behind the eye."""
  rows, columns = shape
  if layer.beyond or layer.level is not None:
    return slice(0, rows), slice(0, columns)
  corners = numpy.array([[x, y] for x in (held.low[0], held.high[0]) for y in (held.low[1], held.high[1])])
  aside, up = (corners[:, 0] - told.middle[0]) / told.focal * layer.away + layer.moved[0], (told.middle[1] - corners[:, 1]) / told.focal * layer.away + layer.moved[1]
  aside = numpy.concatenate([aside - layer.waves, aside + layer.waves])
  places = numpy.array(told.at, float) + aside[:, None] * right + numpy.tile(up, 2)[:, None] * (0, 1, 0) + layer.away * ahead
  seen = (places - view.spot) @ view.rows.T
  if seen[:, 2].min() < 0.3:
    return slice(0, rows), slice(0, columns)
  across, down = middle[0] + seen[:, 0] / seen[:, 2] * scale, middle[1] + seen[:, 1] / seen[:, 2] * scale
  span = lambda values, most: slice(*(int(value) for value in numpy.clip([values.min() - 2, values.max() + 3], 0, most)))
  return span(down, rows), span(across, columns)


def paint(picture, depths, told, folder, view, scale, middle, styles, frame):
  """Lays the parts into a picture and how far away its pixels are, wherever nothing nearer stands."""
  spot, turn = numpy.array(told.at, float), math.radians(told.around)
  ahead, right = numpy.array([math.sin(turn), 0, math.cos(turn)]), numpy.array([math.cos(turn), 0, -math.sin(turn)])
  from_ = view.spot - spot
  # The ground first, then the walls from the farthest to the nearest.
  for layer in sorted(told.layers, key=lambda layer: -(layer.away if layer.level is None else 1e8)):
    style = styles.get(layer.name)
    if style == "gone":
      continue
    held = heldPart(folder, layer.part)
    box = framed(layer, held, told, view, scale, middle, depths.shape, ahead, right)
    if box[0].start >= box[0].stop or box[1].start >= box[1].stop:
      continue
    below, across = numpy.mgrid[box].astype(numpy.float32)
    ways = ((across[..., None] - middle[0]) / scale) * view.rows[0].astype(numpy.float32) + ((below[..., None] - middle[1]) / scale) * view.rows[1].astype(numpy.float32) + view.rows[2].astype(numpy.float32)
    # Along each way of the eye, how far off the plane of the part lies.
    with numpy.errstate(divide="ignore", invalid="ignore"):
      far = (layer.level - view.spot[1]) / ways[..., 1] if layer.level is not None else (layer.away - from_ @ ahead) / (ways @ ahead.astype(numpy.float32))
    far = numpy.where(numpy.isfinite(far) & (far > 0.3), far, 1e9).astype(numpy.float32)
    places = from_.astype(numpy.float32) + ways * far[..., None]
    forward = numpy.maximum(places @ ahead.astype(numpy.float32), 0.05)
    x = told.middle[0] + told.focal * (places @ right.astype(numpy.float32) - layer.moved[0]) / forward
    y = told.middle[1] - told.focal * (places[..., 1] - layer.moved[1]) / forward
    if layer.waves:
      x = x - swung(layer, ((y - held.low[1]) / (held.high[1] - held.low[1])).clip(0, 1), frame) * told.focal / layer.away
    seen = cv2.remap(held.picture, ((x - held.low[0]) * finer - 0.5).astype(numpy.float32), ((y - held.low[1]) * finer - 0.5).astype(numpy.float32), cv2.INTER_LINEAR,
      borderMode=cv2.BORDER_CONSTANT).astype(numpy.float32) / 255
    cover, colours = seen[..., 3], seen[..., :3]
    if layer.beyond:
      colours = colours + colourNamed(folder, layer.beyond, os.stat(os.path.join(folder, "styles.json")).st_mtime_ns) * (1 - cover[..., None])
      cover = numpy.ones_like(cover)
    else:
      colours = colours / numpy.maximum(cover[..., None], 1e-4)
    cover = cover * (far < 1e8) * (far < depths[box])
    if style == "black":
      colours = colours * 0
    elif style == "grey":
      colours = numpy.repeat((colours @ numpy.array([0.3, 0.59, 0.11], numpy.float32))[..., None], 3, 2)
    elif style == "light":
      colours = colours * 0 + 1
    picture[box] += (colours - picture[box]) * (cover * (1 if layer.veil is None else layer.veil))[..., None]
    if layer.veil is None:
      depths[box] = numpy.where(cover > 0.5, far, depths[box])
