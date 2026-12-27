"""Shapes made from the numbers that matter about them. Each returns its lines and landmarks by name; the name "" is the
construction's own."""
import math

import numpy

from artwork.curves import DrawingError, Line, steadyInterpolation

mostTurn = math.radians(170)


def ellipse(centre, width, height, turn, tolerance):
  largest = max(width, height) / 2
  count = max(16, 4 * math.ceil(math.pi / 4 / math.acos(max(0.0, 1 - min(1.0, tolerance / largest)))))
  angles = numpy.linspace(0, 2 * math.pi, count + 1)
  across, down = numpy.cos(angles) * width / 2, numpy.sin(angles) * height / 2
  cosine, sine = math.cos(math.radians(turn)), math.sin(math.radians(turn))
  points = numpy.stack([centre[0] + across * cosine - down * sine, centre[1] + across * sine + down * cosine], axis=1)
  points[-1] = points[0]
  line = Line(points)
  quarter = count // 4
  line.spots = {name: float(line.shares[index * quarter]) for index, name in enumerate(("right", "bottom", "left",
    "top"))}
  return {"": line}, {"centre": centre}


def curvedCentre(root, turn, length, bend, late, count):
  """A centre line that leaves its root in a stated direction and curves away, its curvature even (late 0) or growing
  from none at the root (late 1). Its bend is the greatest distance of the line from the straight one between its
  ends."""
  shares = numpy.linspace(0, 1, count)
  build = (1 - late) * shares + late * shares ** 2

  def centre(total):
    headings = math.radians(turn) + total * build
    middle = (headings[1:] + headings[:-1]) / 2
    steps = numpy.stack([numpy.cos(middle), numpy.sin(middle)], axis=1) * length / (count - 1)
    return numpy.concatenate([[root], root + numpy.cumsum(steps, axis=0)])

  def bow(total):
    points = centre(total)
    chord = points[-1] - points[0]
    offsets = points - points[0]
    return float(numpy.abs(chord[0] * offsets[:, 1] - chord[1] * offsets[:, 0]).max() / numpy.hypot(*chord))
  if abs(bend) > bow(mostTurn):
    raise DrawingError(f"a line of length {length:g} bends by {bow(mostTurn):.4g} at most, got {bend:g}")
  low, high = 0.0, mostTurn
  for _ in range(60):
    half = (low + high) / 2
    low, high = (half, high) if bow(half) < abs(bend) else (low, half)
  return centre(math.copysign((low + high) / 2, bend))


def blade(root, turn, length, bend, late, taperLate, rootWidth, pointWidth, pointLength, pointRoundness, tipSide, tolerance):
  if pointLength > length:
    raise DrawingError(f"the point of a blade ({pointLength:g}) is no longer than the blade ({length:g})")
  count = max(48, min(600, math.ceil(length / max(tolerance * 40, 1))))
  centre = Line(curvedCentre(numpy.asarray(root), turn, length, bend, late, count))
  distances = centre.shares * length
  begins = length - pointLength
  half = (rootWidth + (pointWidth - rootWidth) * numpy.clip(distances / max(begins, tolerance), 0, 1) ** taperLate) / 2
  into = numpy.clip((distances - begins) / pointLength, 0, 1) ** pointRoundness
  tip = tipSide * pointWidth / 2
  left, right = (centre.beside(side * half * (1 - into) + tip * into) for side in (-1, 1))
  outline = Line(numpy.concatenate([left.points, right.points[-2::-1], left.points[:1]]))
  outline.corners = (0, len(left.points) - 1, len(outline.points) - 2)
  return {"": outline, "centre": centre, "left": left, "right": right}, {"root": root, "tip": left.points[-1]}


def band(line, widths):
  """A ribbon along a line, as wide at each share of its length as stated."""
  half = steadyInterpolation([share for share, _ in widths], [width for _, width in widths], line.shares) / 2
  left, right = line.beside(-half), line.beside(half)
  outline = Line(numpy.concatenate([left.points, right.points[::-1], left.points[:1]]))
  outline.corners = (0, len(left.points) - 1, len(left.points), len(outline.points) - 2)
  return {"": outline, "left": left, "right": right}, {}


def beside(line, distances):
  return {"": line.beside(steadyInterpolation([share for share, _ in distances], [value for _, value in distances],
    line.shares))}, {}


def between(first, second, shares):
  """The line that runs between two others, at a share of the way from the first to the second that may change."""
  count = max(len(first.points), len(second.points))
  along = numpy.linspace(0, 1, count)
  way = steadyInterpolation([share for share, _ in shares], [value for _, value in shares], along)[:, None]
  return {"": Line(first.even(count) * (1 - way) + second.even(count) * way)}, {}
