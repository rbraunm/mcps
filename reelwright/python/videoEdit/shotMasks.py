"""Masks: where a shot's picture shows. A mask is a grey level for every pixel of the frame, 0 where the picture
is taken away and 255 where it stays, and a shot's masks, combined in the order they are listed, are multiplied
into its alpha: alpha * level, a 255th of the product rounded down.

A drawn shape (a rectangle, an ellipse, an outline through points) is worked out here, per pixel of the render, from
the distance d of the pixel's centre inside the shape's edge, in pixels of the timeline's frame, negative outside:

  level = round(255 * hold(1/2 + d / max(feather, pixel)))        hold: brought into 0 to 1

with pixel the width of one of the render's pixels in those pixels (1 for a render at the timeline's size of a shot
that is not scaled). So the edge goes from nothing to all over feather pixels, half of them either side of the
shape's own line, and a shape without feather has an edge one pixel of the render wide: sharp where it lies on
whole pixels, soft between them.

  rectangle  d is the distance to the nearest side inside, and outside the distance to the rectangle
  ellipse    with k = hypot(u / a, v / b) for a point (u, v) from the centre and half axes a and b,
             d = k * (1 - k) / hypot(u / a^2, v / b^2): the distance for a circle, and near the line for any ellipse
  outline    the distance to the nearest of its sides, inside by the even-odd rule; a curved outline is the closed
             Catmull-Rom curve through its points, each span drawn as curveSteps straight sides

A shape of no width or no height covers nothing. A rectangle and an ellipse are turned clockwise about their
centre. A mask in the space picture is drawn on the shot as it lies in the frame without its transform and goes
through the transform with the picture; one in the space frame stays where it is drawn. A matte is another shot's
picture as its transform places it in the frame, whatever its opacity: its alpha, or its brightness
(54 * red + 183 * green + 19 * blue + 128) / 256, rounded down, times its alpha over 255.

The masks of a shot are combined from the first: with M what the masks before left (nothing before a mask that
adds, everything before one that subtracts or intersects) and m the mask's own level, 255 - m for an inverted one,
add gives max(M, m), subtract min(M, 255 - m) and intersect min(M, m)."""
import math

import numpy

from videoEdit import keyframes

curveSteps = 8
# The masks of a shot whose levels change from frame to frame are handed to ffmpeg a frame each, so the shot is cut
# into pieces of at most this many frames, counted from its first.
maskedFrames = 96
outlineWidth = 1.5


def valuesOn(mask, first, end):
  """What a drawn mask is on each of its shot's frames first to end - 1, frame 0 being the shot's first: (feather,
  the five numbers of a box) or (feather, the points of an outline), as floats."""
  curves = [keyframes.valuesOver(mask.value(name), first, end) for name in mask.valueNames]
  frames = [tuple(float(level) for level in levels) for levels in zip(*curves)]
  if mask.shape != "outline":
    return frames
  return [(levels[0], tuple(zip(levels[1::2], levels[2::2]))) for levels in frames]


def outlineOf(points, curved):
  """The corners of an outline as it is drawn: its points, or for a curved one the points of the closed
  Catmull-Rom curve through them, curveSteps to a span."""
  if not curved:
    return list(points)
  count, drawn = len(points), []
  for place in range(count):
    before, start, end, after = (points[(place + offset) % count] for offset in (-1, 0, 1, 2))
    for step in range(curveSteps):
      t = step / curveSteps
      drawn.append(tuple(0.5 * (2 * start[axis] + (end[axis] - before[axis]) * t
        + (2 * before[axis] - 5 * start[axis] + 4 * end[axis] - after[axis]) * t * t
        + (3 * start[axis] - before[axis] - 3 * end[axis] + after[axis]) * t ** 3) for axis in (0, 1)))
  return drawn


def reachOf(mask, values, pixel):
  """(left, top, right, bottom) in the mask's own pixels of everything that lies inside the shape or within its
  edge, pixel being the width of one of the render's pixels in them."""
  feather = max(values[0], pixel) / 2 + outlineWidth * pixel
  if mask.shape == "outline":
    corners = outlineOf(values[1], mask.curved)
    return (min(x for x, _ in corners) - feather, min(y for _, y in corners) - feather,
      max(x for x, _ in corners) + feather, max(y for _, y in corners) + feather)
  _, centreX, centreY, width, height, _ = values
  reach = math.hypot(width, height) / 2 + feather
  return centreX - reach, centreY - reach, centreX + reach, centreY + reach


def inside(mask, values, x, y):
  """How far inside the shape's edge each point lies, in the mask's own pixels, negative outside; None for a shape
  of no width or height."""
  if mask.shape == "outline":
    corners = outlineOf(values[1], mask.curved)
    nearest, within = numpy.full(x.shape, numpy.inf), numpy.zeros(x.shape, dtype=bool)
    for (startX, startY), (endX, endY) in zip(corners, corners[1:] + corners[:1]):
      alongX, alongY = endX - startX, endY - startY
      length = alongX * alongX + alongY * alongY
      share = numpy.clip(((x - startX) * alongX + (y - startY) * alongY) / length, 0, 1) if length else 0
      nearest = numpy.minimum(nearest, numpy.hypot(x - startX - share * alongX, y - startY - share * alongY))
      if alongY:
        within ^= ((startY > y) != (endY > y)) & (x < startX + (y - startY) * alongX / alongY)
    return numpy.where(within, nearest, -nearest)
  _, centreX, centreY, width, height, rotation = values
  if width <= 0 or height <= 0:
    return None
  cosine, sine = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
  u, v = cosine * (x - centreX) + sine * (y - centreY), -sine * (x - centreX) + cosine * (y - centreY)
  if mask.shape == "rectangle":
    beyondX, beyondY = numpy.abs(u) - width / 2, numpy.abs(v) - height / 2
    return -(numpy.hypot(numpy.maximum(beyondX, 0), numpy.maximum(beyondY, 0))
      + numpy.minimum(numpy.maximum(beyondX, beyondY), 0))
  a, b = width / 2, height / 2
  k, slope = numpy.hypot(u / a, v / b), numpy.hypot(u / (a * a), v / (b * b))
  return numpy.where(slope > 0, k * (1 - k) / numpy.where(slope > 0, slope, 1), min(a, b))


def drawn(mask, values, mapped, size):
  """(the levels of a drawn mask over a render of a size, before it is inverted; whether each pixel lies on the
  shape's own line). mapped is (a, b, c, d, e, f): the centre of the render's pixel (X, Y) lies at
  (a * X + b * Y + c, d * X + e * Y + f) in the mask's own pixels. Only the pixels the shape can reach are worked
  out."""
  levels = numpy.zeros((size[1], size[0]), dtype=numpy.uint8)
  onLine = numpy.zeros((size[1], size[0]), dtype=bool)
  a, b, c, d, e, f = mapped
  across = a * e - b * d
  pixel = math.sqrt(abs(across))
  left, top, right, bottom = reachOf(mask, values, pixel)
  corners = [((e * (x - c) - b * (y - f)) / across, (a * (y - f) - d * (x - c)) / across)
    for x in (left, right) for y in (top, bottom)]
  firstX, firstY = (max(0, math.floor(min(corner[axis] for corner in corners))) for axis in (0, 1))
  endX, endY = (min(size[axis], math.ceil(max(corner[axis] for corner in corners)) + 1) for axis in (0, 1))
  if firstX >= endX or firstY >= endY:
    return levels, onLine
  columns, rows = numpy.meshgrid(numpy.arange(firstX, endX, dtype=numpy.float64),
    numpy.arange(firstY, endY, dtype=numpy.float64))
  distance = inside(mask, values, a * columns + b * rows + c, d * columns + e * rows + f)
  if distance is None:
    return levels, onLine
  levels[firstY:endY, firstX:endX] = numpy.floor(255 * numpy.clip(0.5 + distance / max(values[0], pixel), 0, 1) + 0.5)
  onLine[firstY:endY, firstX:endX] = numpy.abs(distance) <= outlineWidth * pixel / 2
  return levels, onLine


def combined(left, mask, level):
  """What is left of a picture after one more mask: left is None before the first."""
  own = 255 - level if mask.inverted else level
  if mask.combine == "add":
    return own if left is None else numpy.maximum(left, own)
  return (255 - own if mask.combine == "subtract" else own) if left is None else numpy.minimum(left,
    255 - own if mask.combine == "subtract" else own)
