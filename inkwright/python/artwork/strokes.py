"""A stroke as an area: everything a round nib covers as it runs along a line and presses harder or lighter."""
import functools
import math

import numpy

from artwork.curves import Line, linesRemembered, steadyInterpolation
from artwork.raster import mottleAt

sharpestCorner = 4


def arcPoints(largest, tolerance):
  return max(4, min(48, math.ceil(math.pi / math.acos(max(0.0, 1 - tolerance / largest))) + 1)) if largest > tolerance else 4


@functools.lru_cache(maxsize=linesRemembered)
def drawnStroke(line, profile, weight, pen, seed, turned, tolerance):
  """The rings of a stroke with its widths, as a pen draws it where the part is turned as given."""
  widths = steadyInterpolation([share for share, _ in profile], [width for _, width in profile], line.shares) * weight
  if pen:
    widths = penned(line, widths, pen, seed, numpy.reshape(turned, (2, 2)))
  if pen and pen.dry:
    line, widths = frayed(line, widths, pen, seed)
  return sweptOutline(line, widths / 2, tolerance)


def frayed(line, widths, pen, seed):
  """The line pushed off its middle here and there, which with its uneven width frays both edges differently, and the
  widths at its points."""
  count = max(len(line.points), min(4000, math.ceil(line.length / (pen.spots / 12))))
  shares = numpy.unique(numpy.concatenate([line.shares, numpy.linspace(0, 1, count)]))
  places = numpy.stack([numpy.interp(shares, line.shares, line.points[:, axis]) for axis in (0, 1)], axis=1)
  steps = numpy.gradient(places, axis=0)
  steps /= numpy.maximum(numpy.hypot(*steps.T), 1e-12)[:, None]
  push = numpy.array([mottleAt(share * line.length / pen.spots * 4, 3.5, seed) for share in shares])
  widths = numpy.interp(shares, line.shares, widths)
  # Both ends stay where they are, so that a closed line closes.
  push *= widths * pen.dry * numpy.sin(numpy.pi * shares) ** 0.25
  corners = tuple(int(numpy.searchsorted(shares, line.shares[corner])) for corner in line.corners)
  return Line(places + numpy.stack([-steps[:, 1], steps[:, 0]], axis=1) * push[:, None], corners=corners), widths


def penned(line, widths, pen, seed, matrix):
  """The widths as a pen draws them; the light stays where it is when the part is turned or flipped."""
  factor = numpy.full(len(widths), pen.weight, float)
  along = line.shares * line.length
  if pen.lean:
    directions = line.directions() @ matrix.T
    if numpy.linalg.det(matrix) < 0:
      directions = -directions
    directions /= numpy.hypot(*directions.T)[:, None]
    light = math.radians(pen.light)
    facing = -directions[:, 1] * math.cos(light) + directions[:, 0] * math.sin(light)
    factor *= 1 + pen.lean * facing
  if pen.uneven:
    factor *= 1 + pen.uneven * numpy.array([mottleAt(place / pen.spots, 0.5, seed) for place in along])
  stops = [(0, pen.ends), *((corner, pen.corners) for corner in line.corners if 0 < corner < len(along) - 1),
    (len(along) - 1, pen.ends)]
  recovering = numpy.ones(len(widths))
  for index, (stop, share) in enumerate(stops):
    if share == 1:
      continue
    for neighbour, side in ((stops[index - 1][0] if index else None, -1), (stops[index + 1][0] if index + 1 < len(stops)
        else None, 1)):
      if neighbour is None:
        continue
      room = min(pen.reach, abs(along[neighbour] - along[stop]) * 0.45)
      if room <= 0:
        continue
      span = slice(neighbour, stop + 1) if side < 0 else slice(stop, neighbour + 1)
      way = numpy.clip(numpy.abs(along[span] - along[stop]) / room, 0, 1)
      recovering[span] = numpy.minimum(recovering[span], share + (1 - share) * numpy.sin(way * math.pi / 2))
  return widths * factor * recovering


def sweptOutline(line, radii, tolerance):
  """Rings whose union the nib covers: for each step of the line the hull of the nib at both its ends, and the point of
  each corner. All run the same way round."""
  steps = numpy.diff(line.points, axis=0)
  lengths = numpy.hypot(*steps.T)
  kept = (lengths > 1e-9) & (numpy.maximum(radii[:-1], radii[1:]) > 0)
  if not kept.any():
    return []
  first, second = line.points[:-1][kept], line.points[1:][kept]
  before, after = radii[:-1][kept], radii[1:][kept]
  headings = numpy.arctan2(steps[kept][:, 1], steps[kept][:, 0])
  opening = numpy.arccos(numpy.clip((before - after) / lengths[kept], -1, 1))
  share = numpy.linspace(0, 1, arcPoints(float(radii.max()), tolerance))
  ahead = headings[:, None] - opening[:, None] + 2 * opening[:, None] * share
  behind = headings[:, None] + opening[:, None] + (2 * math.pi - 2 * opening[:, None]) * share
  rings = [numpy.concatenate([second[:, None] + after[:, None, None] * numpy.stack([numpy.cos(ahead), numpy.sin(ahead)], 2),
    first[:, None] + before[:, None, None] * numpy.stack([numpy.cos(behind), numpy.sin(behind)], 2)], axis=1)]
  return rings + [ring for corner in line.corners if 0 < corner < len(line.points) - 1
    for ring in cornerPoint(line.points, corner, float(radii[corner]))]


def cornerPoint(points, corner, radius):
  into, out = points[corner] - points[corner - 1], points[corner + 1] - points[corner]
  into, out = into / max(math.hypot(*into), 1e-12), out / max(math.hypot(*out), 1e-12)
  crossing = into[0] * out[1] - into[1] * out[0]
  halfCosine = math.sqrt(max(0.0, (1 + float(into @ out)) / 2))
  if radius <= 0 or abs(crossing) < 1e-6 or halfCosine < 1 / sharpestCorner:
    return []
  side = -1 if crossing > 0 else 1
  first, second = side * numpy.array([-into[1], into[0]]), side * numpy.array([-out[1], out[0]])
  outward = (first + second) / math.hypot(*(first + second))
  ring = points[corner] + radius * numpy.array([[0, 0], first, outward / halfCosine, second])
  return [ring if side < 0 else ring[::-1]]
