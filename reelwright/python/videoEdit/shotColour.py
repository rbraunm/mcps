"""Colour: what a shot's, a track's or an adjustment layer's colour settings do to a picture, and how one shot's
colour is measured against another's.

The settings work on R'G'B' at full range, the levels as they are stored and composited, each channel taken as a
number x from 0 to 1 (level / 255). They are applied in this order, and nothing is cut off between the steps:

  curves      per channel, the channel's own curve and then the master curve: a curve is points (in, out) in levels
              0 to 255, joined by straight lines, flat before the first point and after the last
  warmth w    red * 2^(w / 4) and blue * 2^(-w / 4): at 1 red gains 19 percent and blue loses 16
  exposure e  every channel * 2^(e / 2.2): e stops of light for levels with a gamma of 2.2
  contrast c  1/2 + (x - 1/2) * c
  saturation s  y + (x - y) * s with y = 0.2126 * red + 0.7152 * green + 0.0722 * blue
  (brought into 0 to 1)
  lut         the table of a .cube file, between whose entries the colour is taken by straight lines (along each
              channel for a 1D table, trilinear for a 3D one), over the range of input the file states

A picture is not sent through these formulas pixel by pixel. They are worked out here for latticeSide levels of
each channel, evenly spread from 0 to 255 (a Hald table of 64 * 64 * 64 colours), and ffmpeg's haldclut filter
takes each pixel's colour from that table, between the eight entries around it, tetrahedrally. Settings that follow
one another (a shot's, then its track's) are worked out through one another into one table, so there is one such
step however many settings apply. A table that leaves every colour as it is, is not applied at all.

Matching measures two pictures and makes curves: per channel a straight line that gives the target the
reference's mean, or its mean and spread, or the line through the levels at which matching shares of the two pictures' pixels
lie below (their quantiles)."""
import os
from fractions import Fraction

import numpy

from videoEdit import keyframes
from videoEdit.projectFiles import ProjectError

haldLevel = 8
latticeSide = haldLevel * haldLevel
haldSide = haldLevel ** 3
numbers = ("exposure", "contrast", "saturation", "warmth")
neutral = {"exposure": 0, "contrast": 1, "saturation": 1, "warmth": 0}
channels = ("red", "green", "blue")
# Rec. 709's shares of red, green and blue in brightness.
brightnessShares = numpy.array([0.2126, 0.7152, 0.0722])
brightnessWeights = (0.2126, 0.7152, 0.0722)
largestTable = 129
# The shares of a picture's pixels at which a quantile match compares the two pictures' levels.
matchShares = (0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99)
# How finely the distance between two pictures' colours is measured: at this many evenly spread shares.
distanceShares = 256


def isNeutral(colour):
  return (all(not keyframes.isKeyed(getattr(colour, name)) and getattr(colour, name) == neutral[name] for name in numbers)
    and colour.curves is None and colour.lut is None)


def changes(colour, first, end):
  """Whether a colour's numbers differ among the frames first to end - 1 that its keyframes count."""
  return any(len(set(keyframes.valuesOver(getattr(colour, name), first, end))) > 1 for name in numbers)


def numbersOn(colour, frame):
  return tuple(float(keyframes.valueAt(getattr(colour, name), frame)) for name in numbers)


def curved(x, points):
  """Levels 0 to 1 through a curve of points (in, out) in levels 0 to 255."""
  return numpy.interp(x * 255, [float(point[0]) for point in points], [float(point[1]) for point in points]) / 255


def readCube(path):
  """(the table of a .cube file as [red, green, blue, 3] for a 3D table or [entry, 3] for a 1D one, the lowest
  input of each channel, the highest)."""
  size, kind, low, high, rows = None, None, [0.0] * 3, [1.0] * 3, []
  with open(path, encoding="utf-8", errors="replace") as cubeFile:
    for number, line in enumerate(cubeFile, 1):
      words = line.split("#")[0].split()
      if not words or words[0] == "TITLE":
        continue
      try:
        if words[0] in ("LUT_3D_SIZE", "LUT_1D_SIZE"):
          kind, size = words[0][4:6], int(words[1])
        elif words[0] in ("DOMAIN_MIN", "DOMAIN_MAX"):
          (low if words[0] == "DOMAIN_MIN" else high)[:] = [float(word) for word in words[1:4]]
        elif words[0] in ("LUT_3D_INPUT_RANGE", "LUT_1D_INPUT_RANGE"):
          low, high = [float(words[1])] * 3, [float(words[2])] * 3
        else:
          rows.append([float(word) for word in words[:3]])
          if len(words) != 3:
            raise ValueError
      except (ValueError, IndexError):
        raise ProjectError(f"line {number} of {path} is no line of a .cube file: {line.strip()[:60]!r}") from None
  if kind is None or not 2 <= size <= (largestTable if kind == "3D" else 65536):
    raise ProjectError(f"{path} states no table size a .cube file has (LUT_3D_SIZE from 2 to {largestTable}, or "
      "LUT_1D_SIZE from 2 to 65536)")
  wanted = size ** 3 if kind == "3D" else size
  if len(rows) != wanted or any(not below < above for below, above in zip(low, high)):
    raise ProjectError(f"{path} states a {kind} table of {wanted} entries over inputs from {low} to {high} and holds "
      f"{len(rows)}")
  table = numpy.array(rows, dtype=numpy.float64)
  if not numpy.isfinite(table).all():
    raise ProjectError(f"{path} holds entries that are no numbers")
  # A 3D table's entries are listed with red changing fastest.
  return (table.reshape(size, size, size, 3).transpose(2, 1, 0, 3) if kind == "3D" else table), low, high


def checkedCube(tools, roots, projectFolder, table):
  """(the path of a colour's .cube file, its table as readCube gives it), the file checked to hold what it held
  when it was set."""
  path = roots.resolve(projectFolder, table.file)
  remedy = "set the file again (setColour with lut) or put the file back"
  if not os.path.isfile(path):
    raise ProjectError(f"the colour table {path} is not there; {remedy}")
  sha256, size = tools.cache.contentOf(path)
  if (sha256, size) != (table.sha256, table.size):
    raise ProjectError(f"{path} does not hold the colour table that was set: that had the SHA-256 {table.sha256} and "
      f"{table.size} bytes, and the file has {sha256} and {size}; {remedy}")
  return path, readCube(path)


def throughTable(colours, cube):
  """Colours [count, 3] in 0 to 1 through the table of a .cube file."""
  table, low, high = cube
  size = table.shape[0]
  place = numpy.clip((colours - low) / (numpy.array(high) - low), 0, 1) * (size - 1)
  if table.ndim == 2:
    return numpy.stack([numpy.interp(place[:, channel], numpy.arange(size), table[:, channel]) for channel in range(3)],
      axis=1)
  base = numpy.minimum(place.astype(numpy.int64), size - 2)
  share = place - base
  found = numpy.zeros_like(colours)
  for corner in range(8):
    offsets = [(corner >> channel) & 1 for channel in range(3)]
    weight = numpy.prod([share[:, channel] if offsets[channel] else 1 - share[:, channel] for channel in range(3)], axis=0)
    found += weight[:, None] * table[base[:, 0] + offsets[0], base[:, 1] + offsets[1], base[:, 2] + offsets[2]]
  return found


def graded(colours, colour, values, cube):
  """Colours [count, 3] in 0 to 1 through a colour's settings, values being its four numbers there."""
  exposure, contrast, saturation, warmth = values
  found = colours
  if colour.curves is not None:
    found = numpy.stack([curved(curved(found[:, place], getattr(colour.curves, channel)), colour.curves.master)
      for place, channel in enumerate(channels)], axis=1)
  found = found * [2 ** (warmth / 4 + exposure / 2.2), 2 ** (exposure / 2.2), 2 ** (-warmth / 4 + exposure / 2.2)]
  found = 0.5 + (found - 0.5) * contrast
  brightness = found @ numpy.array(brightnessWeights)
  found = numpy.clip(brightness[:, None] + (found - brightness[:, None]) * saturation, 0, 1)
  return found if cube is None else numpy.clip(throughTable(found, cube), 0, 1)


def lattice():
  """Every colour of the lattice, [count, 3] in 0 to 1, in the order of a Hald table: red changing fastest."""
  steps = numpy.arange(latticeSide) / (latticeSide - 1)
  blue, green, red = numpy.meshgrid(steps, steps, steps, indexing="ij")
  return numpy.stack([red.ravel(), green.ravel(), blue.ravel()], axis=1)


def haldOf(stages):
  """The Hald table of colour settings applied one after another, as a picture [row, column, 3] of 8-bit levels;
  stages are (colour, its four numbers, the table of its .cube file or None)."""
  found = lattice()
  for colour, values, cube in stages:
    found = graded(found, colour, values, cube)
  return numpy.floor(found * 255 + 0.5).astype(numpy.uint8).reshape(haldSide, haldSide, 3)


def throughHald(levels, hald):
  """8-bit colours [count, 3] through a Hald table between its entries, trilinearly: what a setting does to
  measured pixels, to within what ffmpeg's tetrahedral reading differs."""
  table = hald.reshape(latticeSide, latticeSide, latticeSide, 3).transpose(2, 1, 0, 3).astype(numpy.float64) / 255
  return throughTable(levels / 255, (table, [0.0] * 3, [1.0] * 3)) * 255


def statistics(levels, weights):
  """Per channel of pixels [count, 3] weighed by weights [count]: (mean, spread), the spread being the standard
  deviation."""
  total = weights.sum()
  if total <= 0:
    raise ProjectError("nothing of the picture lies in what is measured: its alpha is 0 everywhere there")
  means = (levels * weights[:, None]).sum(axis=0) / total
  spreads = numpy.sqrt((((levels - means) ** 2) * weights[:, None]).sum(axis=0) / total)
  return means, spreads


def quantiles(levels, weights, shares):
  """Per channel, the levels below which the given shares of the weighed pixels lie: [channel][share]."""
  found = []
  for channel in range(3):
    order = numpy.argsort(levels[:, channel], kind="stable")
    cumulative = numpy.cumsum(weights[order])
    found.append(numpy.interp(numpy.array(shares) * cumulative[-1], cumulative, levels[order, channel]))
  return numpy.array(found)


def distance(first, second):
  """How far apart the colours of two measured pictures, each (levels, weights), are, in levels: per channel the
  mean distance between the levels at which the same share of each picture's pixels lies below (the earth mover's
  distance between the two histograms of the channel), and the mean of the three."""
  shares = (numpy.arange(distanceShares) + 0.5) / distanceShares
  apart = numpy.abs(quantiles(*first, shares) - quantiles(*second, shares)).mean(axis=1)
  return [float(value) for value in apart], float(apart.mean())


def tidied(points):
  """Curve points to the 100th of a level, in rising order of their in, one point an in and at least two."""
  kept = {}
  for into, out in points:
    kept.setdefault(round(min(255, max(0, into)) * 100), round(min(255, max(0, out)) * 100))
  if len(kept) == 1:
    kept.setdefault(0 if 0 not in kept else 25500, next(iter(kept.values())))
  return [[Fraction(into, 100), Fraction(out, 100)] for into, out in sorted(kept.items())]


def matchingCurves(target, reference, method):
  """Per channel, the points (in, out), to the 100th of a level, of the curve that brings the target's measured
  colours to the reference's. mean: the line out = in + referenceMean - targetMean, which moves every level by the
  same and is the safe match from a region that holds a narrow range of levels. meanAndSpread: the straight line
  out = referenceMean + (in - targetMean) * referenceSpread / targetSpread (a target without spread is moved by
  the difference of the means). Either is given by the two points where the line leaves the levels 0 to 255. quantiles: the points (target's level, reference's level) at
  the shares matchShares, with the ends of the line through the outermost two carried to 0 and 255. tone: the line of
  meanAndSpread worked out once, from the brightness of the two pictures, and given to all three channels alike: it
  brings the target's lightness and contrast to the reference's and leaves its colour balance, for two pictures
  of different things."""
  if method == "tone":
    # One line for the three channels, from the brightness alone: the tonal range follows, the colour balance stays.
    grey = lambda levels, weights: (numpy.repeat(levels @ brightnessShares, 3).reshape(-1, 3), weights)
    target, reference = grey(*target), grey(*reference)
  if method in ("mean", "meanAndSpread", "tone"):
    (targetMeans, targetSpreads), (referenceMeans, referenceSpreads) = statistics(*target), statistics(*reference)
    curves = []
    for channel in range(3):
      matched = method != "mean" and targetSpreads[channel] > 0
      slope = min(max(referenceSpreads[channel] / targetSpreads[channel], 1 / 16), 16) if matched else 1.0
      line = lambda into: referenceMeans[channel] + (into - targetMeans[channel]) * slope
      back = lambda out: targetMeans[channel] + (out - referenceMeans[channel]) / slope
      curves.append(tidied([(max(0.0, back(0.0)), max(0.0, line(0.0))), (min(255.0, back(255.0)), min(255.0, line(255.0)))]))
    return curves
  if method != "quantiles":
    raise ProjectError(f"a match's method is mean, meanAndSpread, quantiles, tone or, to write nothing, measure, got {method!r}")
  ofTarget, ofReference = quantiles(*target, matchShares), quantiles(*reference, matchShares)
  curves = []
  for channel in range(3):
    points = list(zip(ofTarget[channel], ofReference[channel]))
    points = [point for place, point in enumerate(points) if place == 0 or point[0] > points[place - 1][0] + 0.5]
    if len(points) == 1:
      points = [(0.0, max(0.0, points[0][1] - points[0][0])), (255.0, min(255.0, points[0][1] + 255 - points[0][0]))]
    else:
      for near, far, end in ((points[0], points[1], 0.0), (points[-1], points[-2], 255.0)):
        slope = min(max((far[1] - near[1]) / (far[0] - near[0]), 1 / 16), 16)
        points.append((end, near[1] + (end - near[0]) * slope))
    curves.append(tidied(points))
  return curves
