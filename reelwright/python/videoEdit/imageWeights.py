"""The weights by which the engine's kernel `weigh` makes a row of pixels from another: a picture scaled one way, or
brought back from a blur that was worked out on some of its places. Each pixel put out has the first pixel it takes from and as many weights as the widest needs; they add up to
1, and a weight that would fall beyond the picture's edge goes to the edge pixel, so that the edge goes on.

Scaling is by the kernels ffmpeg's scaler has under the same names, stretched where the picture gets smaller, so that a
shot is scaled alike whichever of the two programs makes its piece:
  bicubic   (1.4 |x|^3 - 2.4 |x|^2 + 1) within 1, (-0.6 |x|^3 + 3 |x|^2 - 4.8 |x| + 2.4) within 2
  bilinear  1 - |x| within 1
  lanczos   sinc(x) sinc(x / 3) within 3
  spline    the natural cubic spline's kernel as ffmpeg has it, within 10"""
import functools
import math

import numpy

splineReach = 10


def cubic(x):
  x = numpy.abs(x)
  return numpy.where(x < 1, (1.4 * x - 2.4) * x * x + 1, numpy.where(x < 2, ((-0.6 * x + 3) * x - 4.8) * x + 2.4, 0))


def splined(x):
  """ffmpeg's getSplineCoeff: the kernel of an interpolating spline, piece by piece away from its middle."""
  found, x = numpy.zeros_like(x, dtype=numpy.float64), numpy.abs(x)
  a, b, c, d, away = 1.0, 0.0, -2.196152422706632, 1.196152422706632, x.copy()
  for _ in range(splineReach):
    inside = (away >= 0) & (away <= 1)
    found[inside] = (((d * away + c) * away + b) * away + a)[inside]
    a, b, c, d = 0.0, b + 2 * c + 3 * d, c + 3 * d, -b - 3 * c - 6 * d
    away = away - 1
  return found


kernels = {"bicubic": (cubic, 2), "bilinear": (lambda x: numpy.maximum(0, 1 - numpy.abs(x)), 1),
  "lanczos": (lambda x: numpy.where(numpy.abs(x) < 3, numpy.sinc(x) * numpy.sinc(x / 3), 0), 3), "spline": (splined, splineReach)}


def gathered(first, weights, count):
  """(first pixel, weights) with what lies beyond the picture's ends given to its end pixels, and adding up to 1."""
  taps = weights.shape[1]
  places = numpy.clip(first[:, None] + numpy.arange(taps), 0, count - 1)
  start = numpy.minimum(places[:, 0], max(0, count - taps))
  kept = numpy.zeros((len(first), min(taps, count)))
  numpy.add.at(kept, (numpy.arange(len(first))[:, None], places - start[:, None]), weights)
  return start.astype(numpy.uint32), (kept / kept.sum(axis=1, keepdims=True)).astype(numpy.float32)


@functools.lru_cache(maxsize=256)
def scaling(count, scaled, kernel="bicubic", start=0, wanted=None):
  """(first pixel, weights [pixel, tap]) that scale a row of count pixels to scaled ones, for the pixels start up to
  start + wanted of it (all of them where not said)."""
  shape, reach = kernels[kernel]
  ratio = count / scaled
  stretch = max(1.0, ratio)
  middles = (numpy.arange(start, start + (scaled if wanted is None else wanted)) + 0.5) * ratio - 0.5
  taps = 1 if count == scaled else 2 * math.ceil(reach * stretch) + 1
  first = numpy.round(middles).astype(numpy.int64) - taps // 2
  weights = shape((first[:, None] + numpy.arange(taps) - middles[:, None]) / stretch)
  return gathered(first, weights, count)


def spreading(count, step, reduced):
  """(first pixel, weights) that bring a row blurred on every step-th place back to its count pixels, by cubic weights
  between the places."""
  middles = (numpy.arange(count) + 0.5) / step - 0.5
  first = numpy.floor(middles).astype(numpy.int64) - 1
  # Between places a blur of at least three steps' deviation is smooth: the cubic B-spline would soften it further.
  weights = catmullRom(first[:, None] + numpy.arange(4) - middles[:, None])
  return gathered(first, weights, reduced)


def catmullRom(x):
  x = numpy.abs(x)
  return numpy.where(x < 1, (1.5 * x - 2.5) * x * x + 1, numpy.where(x < 2, ((-0.5 * x + 2.5) * x - 4) * x + 2, 0))
