"""The reference rasterizer. Every pixel holds 16 samples, each in a sixteenth row and a sixteenth column of its own, and
a sample lies inside a shape or outside it. Marks are laid on one another sample by sample and the samples are averaged
at the end, so where two shapes share an edge nothing behind them shows through."""
import math
import os

import cv2
import numba
import numpy

from artwork.curves import DrawingError

samples = 16
offsets = (numpy.arange(samples) * 7 % samples + 0.5) / samples
bandRows = 32
finestBell = 6
# Each band of a picture is painted by one thread from beginning to end: on a busy machine threads that meet after
# every mark wait for the slowest of them each time.
threads = 8


# How far from its ground's colour, as a share of the farthest two colours lie apart, a pixel is still ground and from where on it is
# wholly the drawing: a painted ground is never quite even, and the ink of a line lies much farther from it than both.
groundWithin, drawingFrom = 0.1, 0.22
# A drawing may run off its picture here and there; more of the border than this in another colour is no plain ground.
borderOffGround = 0.4


def groundCleared(picture):
  """A picture that stands on a plain even ground, with that ground taken away: the ground is the colour most of the border
  has, what is as it is becomes clear, and where a line's edge runs into it the line keeps its own colour."""
  colours = picture.astype(numpy.float32) / 255
  border = numpy.concatenate([colours[0], colours[-1], colours[:, 0], colours[:, -1]])
  ground = numpy.median(border, axis=0)
  if (numpy.linalg.norm(border - ground, axis=1) / math.sqrt(3) > groundWithin).mean() > borderOffGround:
    raise DrawingError("the picture stands on no plain ground: its border is of several colours")
  alpha = ((numpy.linalg.norm(colours - ground, axis=2) / math.sqrt(3) - groundWithin) / (drawingFrom - groundWithin)).clip(0, 1)[..., None]
  own = ((colours - (1 - alpha) * ground) / numpy.maximum(alpha, 1e-3)).clip(0, 1)
  return (numpy.concatenate([own, alpha], axis=2) * 255 + 0.5).astype(numpy.uint8)


def pictureIn(path, how):
  """The pixels of a picture file, read as OpenCV's how says, or what is wrong with it."""
  if not os.path.isfile(path):
    raise DrawingError(f"there is no picture {path}")
  held = numpy.fromfile(path, numpy.uint8)
  picture = cv2.imdecode(held, how) if len(held) else None
  if picture is None:
    raise DrawingError(f"{path} is not a picture that can be read")
  return picture


def edgesOf(rings, scale, origin):
  """The edges of all rings, in pixels; level ones cross no row of samples and are left out."""
  parts = []
  for ring in rings:
    placed = (ring - origin) * scale
    parts.append(numpy.concatenate([placed, numpy.roll(placed, -1, axis=-2)], axis=-1).reshape(-1, 4))
  if not parts:
    return numpy.zeros((0, 4))
  edges = numpy.concatenate(parts)
  return edges[edges[:, 1] != edges[:, 3]]


def boxOf(edges, width, height):
  """The pixels a shape can touch, as first and end column and row."""
  if not len(edges):
    return 0, 0, 0, 0
  left, right = edges[:, [0, 2]].min(), edges[:, [0, 2]].max()
  top, bottom = edges[:, [1, 3]].min(), edges[:, [1, 3]].max()
  return (max(0, math.floor(left) - 1), max(0, min(width, math.ceil(right) + 1)), max(0, math.floor(top)),
    max(0, min(height, math.ceil(bottom))))


@numba.njit(cache=True, nogil=True)
def firstRow(y):
  """The first row of samples at or below a height, a row lying in the middle of its sixteenth."""
  return int(math.ceil(y * samples - 0.5))


@numba.njit(cache=True, nogil=True)
def fillMask(edges, firstPixelRow, mask, firstColumn):
  """Marks the samples of mask, whose rows start at a pixel row and whose columns are pixels, that lie inside: where
  the edges to their left wind round them."""
  rows, columns = mask.shape
  top = firstPixelRow * samples
  counts = numpy.zeros(rows + 1, numpy.int64)
  for index in range(len(edges)):
    y0, y1 = min(edges[index, 1], edges[index, 3]), max(edges[index, 1], edges[index, 3])
    for row in range(max(firstRow(y0) - top, 0), min(firstRow(y1) - top, rows)):
      counts[row + 1] += 1
  starts = numpy.cumsum(counts)
  crossings = numpy.empty(starts[-1], numpy.float64)
  windings = numpy.empty(starts[-1], numpy.int8)
  filled = starts.copy()
  for index in range(len(edges)):
    x0, y0, x1, y1 = edges[index]
    winding = 1
    if y0 > y1:
      x0, y0, x1, y1, winding = x1, y1, x0, y0, -1
    slope = (x1 - x0) / (y1 - y0)
    for row in range(max(firstRow(y0) - top, 0), min(firstRow(y1) - top, rows)):
      crossings[filled[row]] = x0 + ((row + top + 0.5) / samples - y0) * slope
      windings[filled[row]] = winding
      filled[row] += 1
  for row in range(rows):
    begin, end = starts[row], starts[row + 1]
    if begin == end:
      continue
    order = begin + numpy.argsort(crossings[begin:end], kind="mergesort")
    offset = offsets[row % samples] + firstColumn
    total = 0
    for place in range(len(order) - 1):
      total += windings[order[place]]
      if total != 0:
        first = max(int(math.ceil(crossings[order[place]] - offset)), 0)
        last = min(int(math.ceil(crossings[order[place + 1]] - offset)), columns)
        for column in range(first, last):
          mask[row, column] = 1


@numba.njit(cache=True, nogil=True)
def coverageOf(mask):
  rows, columns = mask.shape[0] // samples, mask.shape[1]
  coverage = numpy.zeros((rows, columns), numpy.float32)
  for row in range(rows):
    for sample in range(samples):
      for column in range(columns):
        coverage[row, column] += mask[row * samples + sample, column]
    coverage[row] /= samples
  return coverage


def bell(deviation):
  """A Gaussian spread over pixels, each one's weight the whole of the bell over it."""
  reach = max(1, math.ceil(4 * deviation))
  weights = numpy.array([(math.erf((step + 0.5) / deviation / math.sqrt(2)) - math.erf((step - 0.5) / deviation
    / math.sqrt(2))) / 2 for step in range(-reach, reach + 1)])
  return weights / weights.sum()


def softened(coverage, deviation):
  """A Gaussian spread with nothing beyond the edge. A wide one is made on a smaller picture, whose shrinking and
  growing again spread by themselves, by a quarter of a cell squared, which its bell leaves out."""
  cell = max(1, int(deviation // finestBell))
  if cell == 1:
    return cv2.sepFilter2D(coverage, -1, bell(deviation), bell(deviation), borderType=cv2.BORDER_CONSTANT)
  height, width = coverage.shape
  rows, columns = -(-height // cell), -(-width // cell)
  padded = numpy.zeros((rows * cell, columns * cell), numpy.float32)
  padded[:height, :width] = coverage
  weights = bell(math.sqrt((deviation / cell) ** 2 - 0.25))
  small = cv2.sepFilter2D(cv2.resize(padded, (columns, rows), interpolation=cv2.INTER_AREA), -1, weights, weights,
    borderType=cv2.BORDER_CONSTANT)
  return cv2.resize(small, (columns * cell, rows * cell), interpolation=cv2.INTER_LINEAR)[:height, :width].clip(0, 1)


@numba.njit(cache=True, nogil=True)
def latticeValue(column, row, seed):
  mixed = (column * 374761393 + row * 668265263 + seed * 2147483647) & 0xffffffff
  mixed = ((mixed ^ (mixed >> 13)) * 1274126177) & 0xffffffff
  mixed = ((mixed ^ (mixed >> 16)) * 2246822519) & 0xffffffff
  return ((mixed ^ (mixed >> 13)) & 0xffffff) / 0xffffff * 2 - 1


@numba.njit(cache=True, nogil=True)
def mottleAt(x, y, seed):
  """Uneven from -1 to 1: values on a lattice, smoothly joined, at three sizes each half the one before."""
  total, share = 0.0, 4 / 7
  for octave in range(3):
    column, row = int(math.floor(x)), int(math.floor(y))
    across, down = x - column, y - row
    across, down = across * across * (3 - 2 * across), down * down * (3 - 2 * down)
    upper = latticeValue(column, row, seed + octave) * (1 - across) + latticeValue(column + 1, row, seed + octave) * across
    lower = (latticeValue(column, row + 1, seed + octave) * (1 - across)
      + latticeValue(column + 1, row + 1, seed + octave) * across)
    total += share * (upper * (1 - down) + lower * down)
    x, y, share = x * 2, y * 2, share / 2
  return total


@numba.njit(cache=True, nogil=True)
def mottleField(firstColumn, firstRowOfField, columns, rows, inverse, seed):
  """The mottle under each pixel's middle, by the matrix that takes a pixel to the lattice."""
  field = numpy.empty((rows, columns), numpy.float32)
  for row in range(rows):
    for column in range(columns):
      x, y = firstColumn + column + 0.5, firstRowOfField + row + 0.5
      field[row, column] = mottleAt(inverse[0, 0] * x + inverse[0, 1] * y + inverse[0, 2],
        inverse[1, 0] * x + inverse[1, 1] * y + inverse[1, 2], seed)
  return field


@numba.njit(cache=True, nogil=True)
def layColour(canvas, firstColumn, mask, colour, alpha, mottle, strength):
  """Lays a colour over the samples the mask holds; alpha and mottle are given for each pixel."""
  rows, columns = mask.shape
  for row in range(rows):
    for column in range(columns):
      if mask[row, column]:
        cover = alpha[row // samples, column]
        if cover <= 0:
          continue
        lighter = 1 + strength * mottle[row // samples, column]
        rest = 1 - cover
        place = canvas[row, firstColumn + column]
        for channel in range(3):
          place[channel] = place[channel] * rest + min(colour[channel] * lighter, 1) * cover
        place[3] = place[3] * rest + cover


@numba.njit(cache=True, nogil=True)
def layPicture(canvas, canvasColumn, firstColumn, firstPixelRow, mask, picture, inverse, opacity):
  """Lays a picture, its colours multiplied by its alpha, over the samples the mask holds, on a canvas that
  begins at a column of its own."""
  rows, columns = mask.shape
  height, width = picture.shape[:2]
  for row in range(rows):
    offset = offsets[row % samples]
    y = firstPixelRow + (row + 0.5) / samples
    for column in range(columns):
      if mask[row, column]:
        x = firstColumn + column + offset
        across = inverse[0, 0] * x + inverse[0, 1] * y + inverse[0, 2] - 0.5
        down = inverse[1, 0] * x + inverse[1, 1] * y + inverse[1, 2] - 0.5
        left, top = int(math.floor(across)), int(math.floor(down))
        partAcross, partDown = across - left, down - top
        place = canvas[row, firstColumn + column - canvasColumn]
        total = numpy.zeros(4)
        for stepDown in range(2):
          for stepAcross in range(2):
            weight = (partAcross if stepAcross else 1 - partAcross) * (partDown if stepDown else 1 - partDown)
            pixel = picture[min(max(top + stepDown, 0), height - 1), min(max(left + stepAcross, 0), width - 1)]
            for channel in range(4):
              total[channel] += weight * pixel[channel]
        rest = 1 - total[3] * opacity
        for channel in range(4):
          place[channel] = place[channel] * rest + total[channel] * opacity


@numba.njit(cache=True, nogil=True)
def averaged(canvas):
  rows, columns = canvas.shape[0] // samples, canvas.shape[1]
  picture = numpy.zeros((rows, columns, 4), numpy.float32)
  for row in range(rows):
    for sample in range(samples):
      for column in range(columns):
        for channel in range(4):
          picture[row, column, channel] += canvas[row * samples + sample, column, channel]
    picture[row] /= samples
  return picture
