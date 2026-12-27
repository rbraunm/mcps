"""A stroke as an area: everything a round nib covers as it runs along a line and presses harder or lighter."""
import math

import numpy

sharpestCorner = 4


def arcPoints(largest, tolerance):
  return max(4, min(48, math.ceil(math.pi / math.acos(max(0.0, 1 - tolerance / largest))) + 1)) if largest > tolerance else 4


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
