"""What state a clip is in, measured on frames spread over it and, for its flicker, on all of them: which clips a
cleaning (shotCleaning.py) would help, and how strong a denoise has to be.

  noise     the standard deviation, in levels, of what changes from pixel to pixel in the flat parts of the picture:
            1.4826 / 6 times the median of |1 -2 1, -2 4 -2, 1 -2 1| laid on the brightness (a sum that a slope and
            a straight edge leave at 0), over the pixels whose surroundings are flat.
  blocks    how many times the mean step between neighbouring pixels elsewhere the one across the edges of the blocks
            of 8 by 8 is, where the picture changes slowly. Clips compressed gently measured 1.8 to 2.1, one at a
            constant rate factor of 36 without its own deblocking 4.9, an MPEG-4 at a quantiser of 14 96.
  banding   of how much a slow gradient rises, the share in percent that it rises by in steps of two levels or more
            with flat levels either side.
  drift     how far, in levels, the clip strays from the colours of its own start at its worst (colourDrift.py).
  flicker   the root mean square of the clip's pulse, in percent (clipMeasures.py).
"""
from fractions import Fraction

import cv2
import numpy

from videoEdit import clipMeasures, colourDrift
from videoEdit.sourceFrames import clipOf, provenPixels, spreadFrames
from videoEdit.sourceLibrary import Condition

measuredFrames = 8
flatSlope = 0.35
slowSlope = 1.0
# What the steps elsewhere are taken as at least, in levels: a flat picture has none to compare with.
leastStep = 0.02
gradientSlopes = (0.01, 0.6)
diagonal = numpy.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=numpy.float32)
# From where on a clip is said to need each cleaning, by the look that does it.
helped = {"denoise": ("noise", Fraction(3, 2)), "deblock": ("blocks", Fraction(3)), "deband": ("banding", Fraction(25)),
  "deflicker": ("flicker", Fraction(3, 5)), "correctDrift": ("drift", Fraction(4))}
# A block's edge, a step and a slope say nothing of a clip where fewer pixels than this could be looked at.
fewestPixels = 2000
# How many pixels either side of a band's edge are flat.
bandFlank = 5


def blurred(brightness, sigma):
  return cv2.GaussianBlur(brightness, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE)


def slopeOf(brightness, sigma):
  soft = blurred(brightness, sigma)
  return cv2.magnitude(*(cv2.Sobel(soft, cv2.CV_32F, *way, ksize=1, scale=0.5) for way in ((1, 0), (0, 1))))


def widest(slope, side):
  """The largest slope within a square of a side about every pixel."""
  return cv2.dilate(slope, numpy.ones((side, side), dtype=numpy.uint8))


def noiseOf(brightness):
  flat = widest(slopeOf(brightness, 2.0), 5) < flatSlope
  if flat.sum() < fewestPixels:
    flat = numpy.ones(brightness.shape, dtype=bool)
  return 1.4826 / 6 * float(numpy.median(numpy.abs(cv2.filter2D(brightness, cv2.CV_32F, diagonal)[flat])))


def blocksOf(brightness):
  found = []
  for picture in (brightness, brightness.T.copy()):
    steps = numpy.abs(numpy.diff(picture, axis=1))
    slow = (widest(slopeOf(picture, 3.0), 5) < slowSlope)[:, 1:]
    edges = numpy.arange(1, picture.shape[1]) % 8 == 0
    at, beside = steps[:, edges][slow[:, edges]], steps[:, ~edges][slow[:, ~edges]]
    if at.size >= fewestPixels // 8:
      found.append(float(at.mean()) / (float(beside.mean()) + leastStep))
  return sum(found) / len(found) if found else 1.0


def bandingOf(brightness):
  rise = stepped = 0.0
  flank = numpy.ones((1, bandFlank), dtype=numpy.uint8)
  for picture in (brightness, brightness.T.copy()):
    slope = slopeOf(picture, 6.0)
    slow = (slope > gradientSlopes[0]) & (widest(slope, 9) < gradientSlopes[1])
    # The levels over a run of pixels: the flank to the left of a step ends on it, the one to the right starts after.
    high, low = cv2.dilate(picture, flank, anchor=(bandFlank - 1, 0)), cv2.erode(picture, flank, anchor=(bandFlank - 1, 0))
    middle, spread = (high + low) / 2, high - low
    step = middle[:, bandFlank + 1:] - middle[:, :-bandFlank - 1]
    flanked = (spread[:, bandFlank + 1:] < 1) & (spread[:, :-bandFlank - 1] < 1) & (numpy.abs(step) >= 1.5)
    inside = slow[:, 1:-bandFlank]
    across = numpy.abs(numpy.diff(blurred(picture, 6.0), axis=1))[:, :inside.shape[1]]
    rise += float(across[inside].sum())
    # A step is seen from as many pixels as lie between its flanks: two.
    stepped += float(numpy.abs(step)[inside & flanked].sum()) / 2
  return min(100.0, 100 * stepped / rise) if rise >= fewestPixels / 8 else 0.0


def conditionOf(context, name):
  """The Condition of a logged clip, measured now."""
  clip = clipOf(context.tools, context.roots, context.folder, name)
  frames = spreadFrames(0, clip.frameTimes.count - 1, measuredFrames)
  found = []
  for _, pixels in provenPixels(context.tools, clip, frames, (clip.video.width, clip.video.height)
      if clip.video.rotation in (0, 180) else (clip.video.height, clip.video.width)):
    brightness = (pixels @ clipMeasures.brightnessShares).astype(numpy.float32)
    found.append((noiseOf(brightness), blocksOf(brightness), bandingOf(brightness)))
  noise, blocks, banding = numpy.median(numpy.array(found), axis=0)
  tiles = clipMeasures.tilesOf(context, name)
  return Condition(**{what: Fraction(round(float(value) * 100), 100) for what, value in (("noise", noise),
    ("blocks", blocks), ("banding", banding), ("flicker", clipMeasures.flickerOf(tiles)),
    ("drift", colourDrift.driftAmount(tiles)))})


def wouldHelp(condition):
  """What a clip in a condition is helped by: looks of setLook, and correctDrift."""
  return [look for look, (what, limit) in helped.items() if getattr(condition, what) >= limit]
