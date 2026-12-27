"""Painted shapes to pixels. A shape is a polygon with a colour, or with a wash its colour is taken from place by place,
the unevenness of brush and paper on it, and how much of each pixel it covers worked out exactly."""
import concurrent.futures
import functools
import math

import numba
import numpy
from scipy import ndimage

textureSide = 1024
bandRows = 40
pool = concurrent.futures.ThreadPoolExecutor(16)


@functools.cache
def paperTexture():
  """The tooth of the paper, from about -1 to 1, repeating at its edges."""
  noise = numpy.random.default_rng(5).standard_normal((textureSide, textureSide))
  layers = [ndimage.gaussian_filter(noise, spread, mode="wrap") for spread in (0.7, 1.6, 5)]
  return evened(sum(layer / layer.std() * share for layer, share in zip(layers, (0.5, 0.35, 0.15))))


@functools.cache
def brushTexture():
  """Broad strokes side by side along the rows, each a little lighter or darker, repeating at its edges."""
  random = numpy.random.default_rng(9)
  field = numpy.zeros((textureSide, textureSide))
  for length, breadth, count in ((330, 46, 500), (210, 26, 900), (120, 12, 1600)):
    for left, top, tone in zip(random.integers(0, textureSide, count), random.integers(0, textureSide, count),
        random.standard_normal(count)):
      long, broad = round(length * random.uniform(0.6, 1.4)), round(breadth * random.uniform(0.6, 1.4))
      along = numpy.minimum(numpy.linspace(0, 1, long) * 6, numpy.linspace(1, 0, long) * 3).clip(0, 1)
      bristles = ndimage.gaussian_filter1d(random.standard_normal(broad), 1.2) * 0.5
      across = numpy.minimum(numpy.linspace(0, 1, broad), numpy.linspace(1, 0, broad)).clip(0, 0.16) / 0.16
      cover = across[:, None] * along * 0.55
      rows, columns = (top + numpy.arange(broad)) % textureSide, (left + numpy.arange(long)) % textureSide
      place = numpy.ix_(rows, columns)
      field[place] = field[place] * (1 - cover) + (tone + bristles[:, None]) * cover
  return evened(ndimage.gaussian_filter(field, 0.8, mode="wrap"))


@functools.cache
def tornTexture():
  """Lumps of every size, from about -1 to 1, repeating at its edges: what is cut off at a height in them has a torn edge."""
  noise = numpy.random.default_rng(14).standard_normal((textureSide, textureSide))
  layers = [ndimage.gaussian_filter(noise, spread, mode="wrap") for spread in (44, 17, 6, 2)]
  return evened(sum(layer / layer.std() * share for layer, share in zip(layers, (0.5, 0.3, 0.2, 0.1))))


def evened(field):
  return ((field - field.mean()) / (2 * field.std())).clip(-1.5, 1.5).astype(numpy.float32)


@numba.njit(cache=True, nogil=True, fastmath=True)
def layEdge(x0, y0, x1, y1, width, height, cover):
  """Adds what one edge covers to the running differences of a small picture; font rasterizers work this way."""
  if y0 == y1:
    return
  way = 1.0
  if y0 > y1:
    x0, y0, x1, y1, way = x1, y1, x0, y0, -1.0
  if y1 <= 0 or y0 >= height:
    return
  slope = (x1 - x0) / (y1 - y0)
  if y0 < 0:
    x0, y0 = x0 - y0 * slope, 0.0
  x = x0
  for row in range(int(y0), min(height, int(math.ceil(y1)))):
    down = min(row + 1.0, y1) - max(float(row), y0)
    following = x + slope * down
    share = way * down
    left, right = (x, following) if x < following else (following, x)
    left, right = min(max(left, 0.0), width), min(max(right, 0.0), width)
    first = int(left)
    if right <= first + 1:
      middle = (left + right) / 2 - first
      cover[row, first] += share * (1 - middle)
      cover[row, first + 1] += share * middle
    else:
      steep = 1 / (right - left)
      inside = 1 - (left - first)
      begun = 0.5 * steep * inside * inside
      cover[row, first] += share * begun
      last = int(math.ceil(right))
      if last == first + 2:
        beyond = right - first - 1
        ended = 0.5 * steep * beyond * beyond
        cover[row, first + 1] += share * (1 - begun - ended)
        cover[row, first + 2] += share * ended
      else:
        second = steep * (1.5 - (left - first))
        cover[row, first + 1] += share * (second - begun)
        for column in range(first + 2, last - 1):
          cover[row, column] += share * steep
        reached = second + (last - first - 3) * steep
        beyond = right - (last - 1)
        ended = 0.5 * steep * beyond * beyond
        cover[row, last - 1] += share * (1 - reached - ended)
        cover[row, last] += share * ended
    x = following


@numba.njit(cache=True, nogil=True, fastmath=True)
def sampled(texture, x, y):
  side = texture.shape[0]
  x, y = x - 0.5, y - 0.5
  column, row = math.floor(x), math.floor(y)
  across, down = x - column, y - row
  column, row = int(column) & (side - 1), int(row) & (side - 1)
  beside, below = (column + 1) & (side - 1), (row + 1) & (side - 1)
  return ((texture[row, column] * (1 - across) + texture[row, beside] * across) * (1 - down)
    + (texture[below, column] * (1 - across) + texture[below, beside] * across) * down)


@numba.njit(cache=True, nogil=True, fastmath=True)
def underLight(colour, light):
  """A colour under so much light: up to 2 as much of it as there is, so that black stays black; beyond that all is flooded."""
  if light <= 1:
    return colour * light
  rest = 1 - min(colour, 0.999)
  shown = 1 - rest * math.exp(-colour * (min(light, 2.0) - 1) / rest)
  return shown if light <= 2 else 1 - (1 - shown) * math.exp(1.1 * (2 - light))


@numba.njit(cache=True, nogil=True, fastmath=True)
def fillShapes(points, starts, boxes, order, colours, washes, washMix, washBoxes, fields, paper, brush, paperTone, brushTone,
    brushTurns, brushSizes, clips, planes, backs, paperSize, lit, shown, lights, lightStep, canvas, top):
  """Paints the shapes, in their order, into the rows of a picture that begin at top. backs takes a pixel to the place in
  the painting it shows; planes hold how much of each pixel the areas that shapes are kept within cover."""
  rows, columns = canvas.shape[:2]
  cover = numpy.zeros((rows, columns + 2), numpy.float32)
  washRows, washColumns = fields.shape[1:3]
  for shape in order:
    left, right = int(max(math.floor(boxes[shape, 0]), 0)), int(min(math.ceil(boxes[shape, 2]), columns))
    first, last = int(max(math.floor(boxes[shape, 1]) - top, 0)), int(min(math.ceil(boxes[shape, 3]) - top, rows))
    if left >= right or first >= last:
      continue
    wide = right - left
    for row in range(first, last):
      for column in range(wide + 2):
        cover[row - first, column] = 0
    begin, end = starts[shape], starts[shape + 1]
    before = end - 1
    for corner in range(begin, end):
      layEdge(points[before, 0] - left, points[before, 1] - top - first, points[corner, 0] - left, points[corner, 1] - top
        - first, wide, last - first, cover)
      before = corner
    red, green, blue, alpha = colours[shape, 0], colours[shape, 1], colours[shape, 2], colours[shape, 3]
    wash, mix, clip = washes[shape], washMix[shape], clips[shape]
    grain, tone = paperTone[shape], brushTone[shape]
    turnAcross, turnDown = math.cos(brushTurns[shape]) / brushSizes[shape], math.sin(brushTurns[shape]) / brushSizes[shape]
    back = backs[shape]
    if wash >= 0:
      box = washBoxes[wash]
      perColumn, perRow = (washColumns - 1) / (box[2] - box[0]), (washRows - 1) / (box[3] - box[1])
    for row in range(first, last):
      run = 0.0
      line = cover[row - first]
      place = canvas[row]
      y = row + top + 0.5
      for column in range(left, right):
        run += line[column - left]
        share = abs(run)
        if share < 0.002:
          continue
        share = min(share, 1.0) * alpha
        if clip >= 0:
          share *= planes[clip, row + top, column]
        x = column + 0.5
        atX, atY = back[0] * x + back[1] * y + back[2], back[3] * x + back[4] * y + back[5]
        r, g, b = red, green, blue
        if wash >= 0:
          across = min(max((atX - box[0]) * perColumn, 0.0), washColumns - 1.001)
          down = min(max((atY - box[1]) * perRow, 0.0), washRows - 1.001)
          i, j = int(across), int(down)
          across, down = across - i, down - j
          w0, w1, w2, w3 = (1 - across) * (1 - down), across * (1 - down), (1 - across) * down, across * down
          upper, lower = fields[wash, j], fields[wash, j + 1]
          r += mix * (upper[i, 0] * w0 + upper[i + 1, 0] * w1 + lower[i, 0] * w2 + lower[i + 1, 0] * w3 - r)
          g += mix * (upper[i, 1] * w0 + upper[i + 1, 1] * w1 + lower[i, 1] * w2 + lower[i + 1, 1] * w3 - g)
          b += mix * (upper[i, 2] * w0 + upper[i + 1, 2] * w1 + lower[i, 2] * w2 + lower[i + 1, 2] * w3 - b)
        lighter = 1.0
        if grain > 0:
          lighter += grain * sampled(paper, atX / paperSize, atY / paperSize)
        if tone > 0:
          lighter += tone * sampled(brush, turnAcross * atX + turnDown * atY, turnAcross * atY - turnDown * atX)
        if shown[shape] == -1:
          continue
        if lit[shape] >= 0:
          across, down = min(x / lightStep, lights.shape[2] - 1.001), min(y / lightStep, lights.shape[1] - 1.001)
          i, j = int(across), int(down)
          across, down = across - i, down - j
          upper, lower = lights[lit[shape], j], lights[lit[shape], j + 1]
          w0, w1, w2, w3 = (1 - across) * (1 - down), across * (1 - down), (1 - across) * down, across * down
          if shown[shape] == 1:
            reached = max(upper[i, 1] * w0 + upper[i + 1, 1] * w1 + lower[i, 1] * w2 + lower[i + 1, 1] * w3, 0.0)
            share *= min(reached, 1.0)
          else:
            r = underLight(r * lighter, upper[i, 0] * w0 + upper[i + 1, 0] * w1 + lower[i, 0] * w2 + lower[i + 1, 0] * w3)
            g = underLight(g * lighter, upper[i, 1] * w0 + upper[i + 1, 1] * w1 + lower[i, 1] * w2 + lower[i + 1, 1] * w3)
            b = underLight(b * lighter, upper[i, 2] * w0 + upper[i + 1, 2] * w1 + lower[i, 2] * w2 + lower[i + 1, 2] * w3)
            lighter = 1.0
        rest = 1 - share
        place[column, 0] = place[column, 0] * rest + r * lighter * share
        place[column, 1] = place[column, 1] * rest + g * lighter * share
        place[column, 2] = place[column, 2] * rest + b * lighter * share
        place[column, 3] = place[column, 3] * rest + share


@numba.njit(cache=True, nogil=True, fastmath=True)
def fillCover(points, plane):
  """How much of each pixel one polygon covers, joined to what is in the plane."""
  rows, columns = plane.shape
  left, right = int(max(math.floor(points[:, 0].min()), 0)), int(min(math.ceil(points[:, 0].max()), columns))
  first, last = int(max(math.floor(points[:, 1].min()), 0)), int(min(math.ceil(points[:, 1].max()), rows))
  if left >= right or first >= last:
    return
  cover = numpy.zeros((last - first, right - left + 2), numpy.float32)
  before = len(points) - 1
  for corner in range(len(points)):
    layEdge(points[before, 0] - left, points[before, 1] - first, points[corner, 0] - left, points[corner, 1] - first, right - left,
      last - first, cover)
    before = corner
  for row in range(last - first):
    run = 0.0
    for column in range(right - left):
      run += cover[row, column]
      if run > 0.002 or run < -0.002:
        plane[row + first, column + left] = max(plane[row + first, column + left], min(abs(run), 1.0))


def paintOver(canvas, shapes, order):
  """Paints shapes on a picture, a band of it for each thread."""
  paper, brush = paperTexture(), brushTexture()

  def paintBand(top):
    band = canvas[top:top + bandRows]
    touching = order[(shapes.boxes[order, 3] > top) & (shapes.boxes[order, 1] < top + len(band)) & (shapes.boxes[order, 2]
      > 0) & (shapes.boxes[order, 0] < canvas.shape[1])]
    fillShapes(shapes.points, shapes.starts, shapes.boxes, touching, shapes.colours, shapes.washes, shapes.washMix,
      shapes.washBoxes, shapes.fields, paper, brush, shapes.paperTone, shapes.brushTone, shapes.brushTurns,
      shapes.brushSizes, shapes.clips, shapes.planes, shapes.backs, shapes.paperSize, shapes.lit, shapes.shown, shapes.lights, shapes.lightStep, band, top)
  list(pool.map(paintBand, range(0, len(canvas), bandRows)))


@numba.njit(cache=True, nogil=True, fastmath=True)
def layRows(canvas, layer, plane, opacity, light):
  rows, columns = canvas.shape[:2]
  for row in range(rows):
    for column in range(columns):
      share = opacity * (plane[row, column] if len(plane) else 1.0)
      over = layer[row, column]
      if share <= 0 or over[3] <= 0:
        continue
      place, rest = canvas[row, column], 1.0 if light else 1 - over[3] * share
      for channel in range(3):
        place[channel] = place[channel] * rest + over[channel] * share
      if not light:
        place[3] = place[3] * rest + over[3] * share


def layOver(canvas, layer, plane, opacity, light):
  """Lays a painted layer over a picture, or adds its light to it, as far as a plane covers it."""
  def layBand(top):
    layRows(canvas[top:top + bandRows], layer[top:top + bandRows], plane[top:top + bandRows], opacity, light)
  list(pool.map(layBand, range(0, len(canvas), bandRows)))
