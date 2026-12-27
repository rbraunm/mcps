"""Shapes to pixels: a picture of a stated window of a drawing at a stated scale."""
import concurrent.futures
import dataclasses

import numpy

from artwork import raster
from artwork.curves import DrawingError
from artwork.evaluation import combined

mostPixels = 64_000_000


@dataclasses.dataclass(frozen=True)
class Window:
  """What of a drawing is shown: its top left corner and its size in units, and how many pixels make a unit."""
  left: float
  top: float
  width: float
  height: float
  scale: float

  def pixels(self):
    size = round(self.width * self.scale), round(self.height * self.scale)
    if min(size) < 1 or size[0] * size[1] > mostPixels:
      raise DrawingError(f"a picture is from 1 pixel to {mostPixels} pixels in all, got {size[0]} by {size[1]}")
    return size

  @property
  def origin(self):
    return numpy.array([self.left, self.top])


def inverseOf(matrix, window):
  """From pixels of the window to the units inside a matrix."""
  toPixels = combined(numpy.array([[window.scale, 0, -window.left * window.scale], [0, window.scale, -window.top
    * window.scale]]), matrix)
  whole = numpy.linalg.inv(numpy.vstack([toPixels, [0, 0, 1]]))
  return whole[:2]


def colourOf(style):
  return numpy.array([int(style.colour[place:place + 2], 16) / 255 for place in (1, 3, 5)], numpy.float32)


class Prepared:
  """A shape in the pixels of one window."""

  def __init__(self, shape, library, window, width, height):
    self.shape = shape
    self.edges = raster.edgesOf(shape.rings, window.scale, window.origin)
    self.box = raster.boxOf(self.edges, width, height)
    self.inside, self.outside = ([raster.edgesOf(rings, window.scale, window.origin) for rings in areas]
      for areas in (shape.inside, shape.outside))
    self.alpha = None
    self.style = None if shape.kind == "paint" else library.looks(shape)
    if shape.soft * window.scale > 0.1 and shape.kind != "paint":
      self.soften(shape.soft * window.scale / 2, width, height)
    if shape.kind == "paint":
      self.picture, self.inverse = library.mediaPicture(shape.media, shape.soft), inverseOf(shape.matrix, window)
    elif self.style.texture:
      texture = self.style.texture
      cosine, sine = numpy.cos(numpy.radians(texture.turn)), numpy.sin(numpy.radians(texture.turn))
      lattice = numpy.array([[cosine / texture.drawnOut, sine / texture.drawnOut, 0], [-sine, cosine, 0]]) / texture.size
      self.inverse = combined(lattice, inverseOf(shape.matrix, window))

  def soften(self, deviation, width, height):
    """A soft shape is spread as a whole, from a little beyond the picture's edge, and then held by its areas."""
    reach = int(numpy.ceil(4 * deviation)) + 1
    left, right, top, bottom = raster.boxOf(self.edges + [reach, reach, reach, reach], width + 2 * reach,
      height + 2 * reach)
    left, right, top, bottom = max(left - reach, 0), min(right + reach, width + 2 * reach), max(top - reach, 0), \
      min(bottom + reach, height + 2 * reach)
    if right <= left or bottom <= top:
      self.box = (0, 0, 0, 0)
      return
    mask = numpy.zeros(((bottom - top) * raster.samples, right - left), numpy.uint8)
    raster.fillMask(self.edges + [reach, reach, reach, reach], top, mask, left)
    coverage = raster.softened(raster.coverageOf(mask), deviation)
    whole = numpy.zeros((height + 2 * reach, width + 2 * reach), numpy.float32)
    whole[top:bottom, left:right] = coverage
    self.alpha = whole[reach:reach + height, reach:reach + width]
    self.box = (max(left - reach, 0), min(right - reach, width), max(top - reach, 0), min(bottom - reach, height))


def painted(shapes, library, window, ground=None):
  """The picture as colours multiplied by their alpha, both from 0 to 1. Without a ground it is clear behind."""
  width, height = window.pixels()
  prepared = [Prepared(shape, library, window, width, height) for shape in shapes]
  prepared = [ready for ready in prepared if ready.box[0] < ready.box[1] and ready.box[2] < ready.box[3]]
  picture = numpy.zeros((height, width, 4), numpy.float32)
  # Beside what is drawn there is only the ground.
  near, far, above, below = (0, width, 0, height) if ground is not None else (0, 0, 0, 0) if not prepared else     tuple(least(ready.box[side] for ready in prepared) for side, least in enumerate((min, max, min, max)))

  def paintBand(first):
    last = min(first + raster.bandRows, below)
    canvas = numpy.zeros(((last - first) * raster.samples, far - near, 4), numpy.float32)
    if ground is not None:
      canvas[:] = [*colourOf(library.style(ground)), 1]
    for ready in prepared:
      left, right, top, bottom = ready.box
      top, bottom = max(top, first), min(bottom, last)
      if top < bottom:
        layShape(ready, canvas[(top - first) * raster.samples:(bottom - first) * raster.samples], near, left, right, top, bottom)
    picture[first:last, near:far] = raster.averaged(canvas)
  with concurrent.futures.ThreadPoolExecutor(raster.threads) as pool:
    list(pool.map(paintBand, range(above, below, raster.bandRows)))
  return picture


def layShape(ready, canvas, near, left, right, top, bottom):
  """Lays a shape on a canvas whose first column is near."""
  mask = numpy.zeros(((bottom - top) * raster.samples, right - left), numpy.uint8)
  if ready.alpha is None:
    raster.fillMask(ready.edges, top, mask, left)
  else:
    mask[:] = 1
  for areas, keep in ((ready.inside, True), (ready.outside, False)):
    for edges in areas:
      area = numpy.zeros_like(mask)
      raster.fillMask(edges, top, area, left)
      mask &= area if keep else 1 - area
  # Keys that meet at 0 or 1 leave a little rounding.
  opacity = round(ready.shape.opacity, 9)
  if not 0 <= opacity <= 1:
    raise DrawingError(f"the mark {ready.shape.mark} comes to an opacity of {opacity:g}, which is from 0 to 1")
  if ready.shape.kind == "paint":
    raster.layPicture(canvas, near, left, top, mask, ready.picture, ready.inverse, opacity)
    return
  shape = (bottom - top, right - left)
  alpha = numpy.full(shape, opacity, numpy.float32) if ready.alpha is None else ready.alpha[top:bottom, left:right] * opacity
  texture = ready.style.texture
  mottle = raster.mottleField(left, top, shape[1], shape[0], ready.inverse, texture.seed) if texture else \
    numpy.zeros(shape, numpy.float32)
  raster.layColour(canvas, left - near, mask, colourOf(ready.style), alpha.astype(numpy.float32), mottle,
    texture.strength if texture else 0.0)


def asBytes(picture):
  """Eight bits a channel, colours no longer multiplied by their alpha."""
  alpha = picture[..., 3:]
  colours = numpy.divide(picture[..., :3], alpha, out=numpy.zeros_like(picture[..., :3]), where=alpha > 0)
  return (numpy.concatenate([colours, alpha], axis=2) * 255 + 0.5).clip(0, 255).astype(numpy.uint8)
