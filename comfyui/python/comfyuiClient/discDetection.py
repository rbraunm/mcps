import math

import numpy

from comfyuiClient import imageOperations

borderShare = 0.02
foregroundTolerance = 0.1
radiusShares = (0.2, 0.5)
rayCount = 720
rimWindowShare = 0.03
searchWindowShare = 0.15
windowStep = 0.25
edgeStep = 1.0
rimEdgeShare = 0.25
fitPasses = 3
rimCoverageMinimum = 0.85
supersampling = 4
luminanceWeights = numpy.array([0.2126, 0.7152, 0.0722])
overrideAdvice = "pass circle=[cx, cy, r] in source pixels"
# Each centre search grid: half width and step as shares of the short side, rays, and radius step in px.
searchGrids = ((0.08, 0.02, 90, 4.0), (0.02, 0.005, 180, 2.0))


def raysOf(count):
  return numpy.arange(count) * (2 * math.pi / count)


rayAngles = raysOf(rayCount)


def circleText(circle):
  return f"[{', '.join(f'{value:.1f}' for value in circle)}]"


def borderMedian(rgb):
  """The background colour: the median of the ring 2% of the short side wide around the frame."""
  height, width = rgb.shape[:2]
  band = max(1, round(min(width, height) * borderShare))
  ring = numpy.concatenate([rgb[:band].reshape(-1, 3), rgb[-band:].reshape(-1, 3),
    rgb[band:-band, :band].reshape(-1, 3), rgb[band:-band, -band:].reshape(-1, 3)])
  return numpy.median(ring, axis=0)


def rimFeatures(rgb, background):
  """Luminance, and how far each colour lies off the background's colour axis: a shadow only darkens the background,
  so it has no such colour, while a lit gold rim is brighter or more coloured than whatever lies outside it."""
  # The small grey offset keeps the axis defined on a black background, where it becomes the grey axis.
  axis = (background + 0.001) / numpy.linalg.norm(background + 0.001)
  offAxis = rgb - (rgb @ axis)[..., None] * axis
  return numpy.ascontiguousarray(numpy.stack([rgb @ luminanceWeights, numpy.linalg.norm(offAxis, axis=2)], axis=2))


def sampleBilinear(features, xs, ys):
  """Values at continuous coordinates (pixel i spans i to i+1), and which points lie within the pixel centres."""
  height, width = features.shape[:2]
  columns, rows = xs - 0.5, ys - 0.5
  inside = (columns >= 0) & (columns <= width - 1) & (rows >= 0) & (rows <= height - 1)
  columns, rows = numpy.clip(columns, 0, width - 1), numpy.clip(rows, 0, height - 1)
  left = numpy.minimum(columns.astype(numpy.intp), width - 2)
  top = numpy.minimum(rows.astype(numpy.intp), height - 2)
  across, down = (columns - left)[..., None], (rows - top)[..., None]
  pixels = features.reshape(-1, features.shape[2])
  index = top * width + left
  topLeft, topRight = pixels.take(index, axis=0), pixels.take(index + 1, axis=0)
  bottomLeft, bottomRight = pixels.take(index + width, axis=0), pixels.take(index + width + 1, axis=0)
  upper = topLeft + (topRight - topLeft) * across
  lower = bottomLeft + (bottomRight - bottomLeft) * across
  return upper + (lower - upper) * down, inside


def rimEdges(features, centre, radii, angles=rayAngles):
  """How much brighter and more coloured the inside is than the outside along each ray at each radius, shaped
  (rays, radii), zero where that cannot be measured inside the image, and where it can."""
  cosines, sines = numpy.cos(angles)[:, None], numpy.sin(angles)[:, None]
  outer, outerInside = sampleBilinear(features, centre[0] + (radii + edgeStep) * cosines,
    centre[1] + (radii + edgeStep) * sines)
  inner, innerInside = sampleBilinear(features, centre[0] + (radii - edgeStep) * cosines,
    centre[1] + (radii - edgeStep) * sines)
  measured = outerInside & innerInside
  return numpy.where(measured, numpy.clip(inner - outer, 0, None).sum(axis=-1) / (2 * edgeStep), 0), measured


def strongEdges(edges):
  """Peaks along each ray holding at least a quarter of that ray's strongest edge, so the rim is followed through
  light and shade."""
  middle = edges[:, 1:-1]
  isEdge = (middle >= edges[:, :-2]) & (middle > edges[:, 2:]) & \
    (middle >= rimEdgeShare * edges.max(axis=1, keepdims=True)) & (middle > 0)
  return numpy.pad(isEdge, ((0, 0), (1, 1)))


def outermost(isEdge):
  """Each ray's index of its outermost marked radius, and whether it has one."""
  return isEdge.shape[1] - 1 - numpy.argmax(isEdge[:, ::-1], axis=1), isEdge.any(axis=1)


def searchCentre(features, start):
  """The centre whose circles carry the strongest mean rim edge: concentric rings sharpen only at their own centre,
  while a drop shadow pulls the foreground's centroid off it."""
  side = min(features.shape[:2])
  centre = start
  for halfWidth, step, searchRayCount, radiusStep in searchGrids:
    offsets = numpy.arange(-halfWidth, halfWidth + step / 2, step) * side
    angles = raysOf(searchRayCount)
    radii = numpy.arange(radiusShares[0] * side, radiusShares[1] * side, radiusStep)

    def strength(candidate):
      edges, measured = rimEdges(features, candidate, radii, angles)
      return float((edges.sum(axis=0) / numpy.maximum(measured.sum(axis=0), 1)).max())

    centre = max([(centre[0] + across, centre[1] + down) for down in offsets for across in offsets], key=strength)
  return centre


def rimRadius(features, centre):
  """The median over the rays of each one's outermost strong edge between 0.2 and 0.5 of the short side."""
  side = min(features.shape[:2])
  radii = numpy.arange(radiusShares[0] * side, radiusShares[1] * side, 1.0)
  index, hasEdge = outermost(strongEdges(rimEdges(features, centre, radii)[0]))
  if hasEdge.sum() < rayCount / 2:
    raise ValueError(f"no clean disc: no rim edge between {radiusShares[0]} and {radiusShares[1]} of the frame's short "
      f"side around the foreground's centre; {overrideAdvice}")
  return float(numpy.median(radii[index[hasEdge]]))


def rimPoints(features, centre, radius):
  """Each ray's outermost strong edge (judged between 0.85 and 1.15 of radius, as far as the image reaches) kept where
  it lies within 3% of radius, and the share of rays kept."""
  radii = radius + numpy.arange(-searchWindowShare * radius, searchWindowShare * radius + windowStep / 2, windowStep)
  edges, measured = rimEdges(features, centre, radii)
  window = numpy.abs(radii - radius) <= rimWindowShare * radius
  index, hasEdge = outermost(strongEdges(edges) & window[None, :])
  windowIndexes = numpy.flatnonzero(window)
  found = hasEdge & measured[:, windowIndexes[0] - 1:windowIndexes[-1] + 2].all(axis=1)
  rays = numpy.arange(rayCount)
  previous, strength, following = (edges[rays, numpy.clip(index + offset, 0, len(radii) - 1)] for offset in (-1, 0, 1))
  curvature = previous - 2 * strength + following
  refinement = numpy.where(curvature < 0, 0.5 * (previous - following) / numpy.where(curvature < 0, curvature, -1), 0)
  edgeRadii = radii[index] + refinement * windowStep
  xs = centre[0] + edgeRadii * numpy.cos(rayAngles)
  ys = centre[1] + edgeRadii * numpy.sin(rayAngles)
  return xs[found], ys[found], float(found.sum() / rayCount)


def fitCircle(xs, ys):
  """Kasa's least-squares circle through the points."""
  meanX, meanY = xs.mean(), ys.mean()
  across, down = xs - meanX, ys - meanY
  matrix = numpy.stack([across, down, numpy.ones_like(across)], axis=1)
  (linearX, linearY, constant), *_ = numpy.linalg.lstsq(matrix, -(across ** 2 + down ** 2), rcond=None)
  centreX, centreY = -linearX / 2, -linearY / 2
  return float(meanX + centreX), float(meanY + centreY), float(math.sqrt(centreX ** 2 + centreY ** 2 - constant))


def detectDisc(rgba):
  """The coin's rim circle in source pixels, how far the rim strays from it (RMS px), and the share of rays that
  found the rim. The rim is where the coin, brighter or more coloured than what lies outside it, ends."""
  rgb = imageOperations.composite(rgba, (0, 0, 0))
  background = borderMedian(rgb)
  foreground = numpy.abs(rgb - background).max(axis=2) > foregroundTolerance
  if not foreground.any():
    raise ValueError(f"no clean disc: the image is all background; {overrideAdvice}")
  features = rimFeatures(rgb, background)
  rows, columns = numpy.nonzero(foreground)
  centre = searchCentre(features, (float(columns.mean()) + 0.5, float(rows.mean()) + 0.5))
  radius = rimRadius(features, centre)
  for _ in range(fitPasses):
    xs, ys, _ = rimPoints(features, centre, radius)
    if len(xs) < 3:
      raise ValueError(f"no clean disc: the rim near radius {radius:.1f} px around ({centre[0]:.1f}, {centre[1]:.1f}) "
        f"has no clear edge; {overrideAdvice}")
    *centre, radius = fitCircle(xs, ys)
  xs, ys, rimCoverage = rimPoints(features, centre, radius)
  residual = float(math.sqrt(numpy.mean((numpy.hypot(xs - centre[0], ys - centre[1]) - radius) ** 2))) if len(xs) \
    else math.inf
  return {"circle": (centre[0], centre[1], radius), "residual": residual, "rimCoverage": rimCoverage}


def requireInside(circle, size):
  centreX, centreY, radius = circle
  width, height = size
  if radius <= 0 or centreX - radius < 0 or centreY - radius < 0 or centreX + radius > width or \
      centreY + radius > height:
    raise ValueError(f"the circle {circleText(circle)} does not lie inside the {width}x{height} image")


def findDisc(rgba):
  """detectDisc, refusing a circle the rim was found on for under 85% of its length, or one past the image. A rim off
  the circle by more than the 3% window is not found there, so coverage, not the residual, judges the fit: an ellipse
  of 0.93 or narrower stays under 85%."""
  detection = detectDisc(rgba)
  circle = detection["circle"]
  if detection["rimCoverage"] < rimCoverageMinimum:
    raise ValueError(f"no clean disc: the rim of the fitted circle {circleText(circle)} was found on "
      f"{detection['rimCoverage']:.0%} of it, under {rimCoverageMinimum:.0%}; {overrideAdvice}")
  requireInside(circle, imageOperations.imageSize(rgba))
  return detection


def circleCoverage(size, circle):
  """Each pixel's share inside the circle, from 4x4 samples in the pixels the edge crosses."""
  width, height = size
  centreX, centreY, radius = circle
  distance = numpy.hypot(numpy.arange(width)[None, :] + 0.5 - centreX, numpy.arange(height)[:, None] + 0.5 - centreY)
  coverage = (distance <= radius).astype(numpy.float64)
  rows, columns = numpy.nonzero(numpy.abs(distance - radius) < 1)
  offsets = (numpy.arange(supersampling) + 0.5) / supersampling
  inside = numpy.hypot(columns[:, None, None] + offsets[None, None, :] - centreX,
    rows[:, None, None] + offsets[None, :, None] - centreY) <= radius
  coverage[rows, columns] = inside.mean(axis=(1, 2))
  return coverage


def cutDisc(rgba, circle, size, margin):
  """The disc alone, transparent outside the circle, scaled so it spans size - 2 * margin pixels of a size square."""
  centreX, centreY, radius = circle
  masked = rgba.copy()
  masked[..., 3] *= circleCoverage(imageOperations.imageSize(rgba), circle)
  half = radius * size / (size - 2 * margin)
  return imageOperations.resizePremultiplied(masked, (size, size),
    (centreX - half, centreY - half, centreX + half, centreY + half))
