"""Synthetic test images with known geometry: a coin in the Throne of Destiny medallion style, with its gold rim, dark
inner ring, engraved line, and an offset soft drop shadow on a tan ground."""
import numpy
from PIL import Image

groundColor = (0.53, 0.38, 0.2)
shadowColor = (0.2, 0.14, 0.08)
shadowStrength = 0.6
# Each layer from the outside in: a share of the coin's radius and its colour.
coinLayers = ((1.0, (0.85, 0.68, 0.25)), (0.88, (0.25, 0.18, 0.08)), (0.78, (0.75, 0.6, 0.2)), (0.42, (0.2, 0.15, 0.05)),
  (0.4, (0.75, 0.6, 0.2)))


def coin(side, centre, radius, shadowOffset, verticalScale=1.0):
  """Straight-alpha RGBA floats of a coin whose rim is the circle (centre, radius) in continuous pixel coordinates;
  verticalScale squeezes it into an ellipse."""
  across = numpy.arange(side)[None, :] + 0.5 - centre[0]
  down = (numpy.arange(side)[:, None] + 0.5 - centre[1]) / verticalScale
  distance = numpy.hypot(across, down)
  image = numpy.broadcast_to(numpy.array(groundColor), (side, side, 3)).copy()
  shadowDistance = numpy.hypot(across - shadowOffset[0], down - shadowOffset[1])
  shadow = shadowStrength * numpy.clip((radius + 30 - shadowDistance) / 40, 0, 1)[..., None]
  image = image * (1 - shadow) + numpy.array(shadowColor) * shadow
  for share, color in coinLayers:
    coverage = numpy.clip(share * radius - distance + 0.5, 0, 1)[..., None]
    image = image * (1 - coverage) + numpy.array(color) * coverage
  return numpy.concatenate([image, numpy.ones((side, side, 1))], axis=2)


def saveImage(path, rgba):
  Image.fromarray(numpy.round(rgba[..., :3] * 255).astype(numpy.uint8), "RGB").save(path)
  return path
