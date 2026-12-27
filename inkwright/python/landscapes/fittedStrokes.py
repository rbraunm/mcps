"""Brush strokes fitted to a picture within an outline: broad ones first, then ever finer ones where the painting is still
off, each running along what is there. What comes out are strokes, places and colours; the picture itself is done with."""
import math

import cv2
import numba
import numpy

spots = 7


def fittedStrokes(picture, inside, coarse, fine, care, seed):
  """The strokes, (points [stroke, spot, 2], radii, colours) in the picture's pixels, for the pixels that inside marks."""
  depth = cv2.distanceTransform(inside.astype(numpy.uint8), cv2.DIST_L2, 5)
  random = numpy.random.default_rng(seed)
  canvas = numpy.empty_like(picture)
  canvas[:] = picture[inside].mean(axis=0) if inside.any() else 0
  made = []
  radius = coarse
  while True:
    guide = spreadWithin(picture, inside, max(radius * 0.45, 0.6))
    tangents = tangentsOf(guide, radius)
    step = max(1, int(radius * 1.1))
    cells = random.permutation((picture.shape[0] // step + 1) * (picture.shape[1] // step + 1))
    chances = random.random((len(cells), 2))
    # Broad strokes are asked for less care: what they miss the finer ones see to.
    strokes = layStrokes(guide, canvas, depth, tangents, cells, chances, step, radius, care * (1 + 0.5 * (radius > fine * 1.5)))
    made.append(strokes)
    if radius <= fine:
      break
    radius = max(fine, radius / 1.9)
  return tuple(numpy.concatenate([strokes[index] for strokes in made]) for index in range(3))


def spreadWithin(picture, inside, deviation):
  """The picture spread softly, taking in nothing from outside."""
  weight = cv2.GaussianBlur(inside.astype(numpy.float32), (0, 0), deviation)
  spread = cv2.GaussianBlur(picture * inside[..., None].astype(numpy.float32), (0, 0), deviation)
  return numpy.where(weight[..., None] > 1e-3, spread / numpy.maximum(weight, 1e-3)[..., None], picture).astype(numpy.float32)


def tangentsOf(guide, radius):
  """The way of what is drawn at each pixel: along edges, not across them."""
  grey = guide @ numpy.array([0.3, 0.59, 0.11], numpy.float32)
  across, down = cv2.Sobel(grey, cv2.CV_32F, 1, 0), cv2.Sobel(grey, cv2.CV_32F, 0, 1)
  spread = max(radius * 0.8, 1.2)
  xx, xy, yy = (cv2.GaussianBlur(product, (0, 0), spread) for product in (across * across, across * down, down * down))
  return (0.5 * numpy.arctan2(2 * xy, xx - yy) + math.pi / 2).astype(numpy.float32)


@numba.njit(cache=True, nogil=True, fastmath=True)
def layStrokes(guide, canvas, depth, tangents, cells, chances, step, radius, care):
  rows, columns = guide.shape[:2]
  across = columns // step + 1
  points, radii, colours = numpy.empty((len(cells), spots, 2)), numpy.empty(len(cells)), numpy.empty((len(cells), 3))
  count = 0
  for index in range(len(cells)):
    top, left = cells[index] // across * step, cells[index] % across * step
    total, worst, spotX, spotY, seen = 0.0, -1.0, 0, 0, 0
    for y in range(top, min(top + step, rows)):
      for x in range(left, min(left + step, columns)):
        if depth[y, x] <= 0:
          continue
        off = abs(guide[y, x, 0] - canvas[y, x, 0]) + abs(guide[y, x, 1] - canvas[y, x, 1]) + abs(guide[y, x, 2] - canvas[y, x, 2])
        total += off
        seen += 1
        if off > worst:
          worst, spotX, spotY = off, x, y
    if seen == 0 or total / seen < care * 3 and worst < care * 9:
      continue
    colour = guide[spotY, spotX].copy()
    path = numpy.empty((2 * spots + 1, 2))
    path[spots] = spotX + 0.5, spotY + 0.5
    ends = [spots, spots]
    for side in range(2):
      x, y = float(spotX), float(spotY)
      angle = tangents[spotY, spotX] + side * math.pi
      wayX, wayY = math.cos(angle), math.sin(angle)
      longest = int(2 + chances[index, side] * (spots - 2))
      for reached in range(longest):
        x, y = x + wayX * radius * 0.85, y + wayY * radius * 0.85
        i, j = int(x), int(y)
        if i < 0 or j < 0 or i >= columns or j >= rows or depth[j, i] <= 0:
          break
        worse, before = 0.0, 0.0
        for channel in range(3):
          worse += abs(guide[j, i, channel] - colour[channel])
          before += abs(guide[j, i, channel] - canvas[j, i, channel])
        if worse > before + care:
          break
        ends[side] += -1 if side == 0 else 1
        path[ends[side]] = x + 0.5, y + 0.5
        turned = tangents[j, i]
        nextX, nextY = math.cos(turned), math.sin(turned)
        if nextX * wayX + nextY * wayY < 0:
          nextX, nextY = -nextX, -nextY
        wayX, wayY = wayX * 0.4 + nextX * 0.6, wayY * 0.4 + nextY * 0.6
    first, last = ends
    narrow = radius
    for place in range(first, last + 1):
      narrow = min(narrow, depth[int(path[place, 1] - 0.5), int(path[place, 0] - 0.5)] + 0.7)
    narrow = max(narrow, 0.7)
    for spot in range(spots):
      share = first + (last - first) * spot / (spots - 1)
      one = min(int(share), last - 1) if last > first else first
      two = min(one + 1, last)
      part = share - one
      points[count, spot, 0] = path[one, 0] * (1 - part) + path[two, 0] * part
      points[count, spot, 1] = path[one, 1] * (1 - part) + path[two, 1] * part
    radii[count], colours[count] = narrow, colour
    for place in range(first, last + 1):
      dab(canvas, path[place, 0], path[place, 1], narrow, colour)
      if place > first:
        dab(canvas, (path[place, 0] + path[place - 1, 0]) / 2, (path[place, 1] + path[place - 1, 1]) / 2, narrow, colour)
    count += 1
  return points[:count], radii[:count], colours[:count]


@numba.njit(cache=True, nogil=True, fastmath=True)
def dab(canvas, x, y, radius, colour):
  rows, columns = canvas.shape[:2]
  for row in range(max(int(y - radius), 0), min(int(y + radius) + 1, rows)):
    for column in range(max(int(x - radius), 0), min(int(x + radius) + 1, columns)):
      if (row + 0.5 - y) ** 2 + (column + 0.5 - x) ** 2 <= radius * radius:
        for channel in range(3):
          canvas[row, column, channel] = colour[channel]


def strokeShapes(points, radii, random, dry):
  """Strokes as polygons: a rounded beginning, sides not quite even, an end that thins."""
  way = numpy.gradient(points, axis=1)
  length = numpy.hypot(way[..., 0], way[..., 1])
  still = length.max(axis=1) < 1e-6
  way[still] = [1.0, 0.0]
  side = numpy.stack([-way[..., 1], way[..., 0]], axis=2) / numpy.maximum(numpy.hypot(way[..., 0], way[..., 1]), 1e-6)[..., None]
  ahead = way / numpy.maximum(numpy.hypot(way[..., 0], way[..., 1]), 1e-6)[..., None]
  body = numpy.array([0.72, 0.98, 1.0, 1.0, 0.98, 0.9, 0.55])[None, :, None] * radii[:, None, None]
  rough = 1 + dry * random.uniform(-0.6, 0.35, (len(points), 2, spots, 1))
  upper, lower = points + side * body * rough[:, 0], points - side * body * rough[:, 1]
  start = points[:, :1] - ahead[:, :1] * radii[:, None, None] * 0.75
  end = points[:, -1:] + ahead[:, -1:] * radii[:, None, None] * random.uniform(0.5, 1.2, (len(points), 1, 1))
  return numpy.concatenate([start, upper, end, lower[:, ::-1]], axis=1)
