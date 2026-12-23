"""Looks: what is done to a layer's picture beyond its colour. A shot and a track each have a look, and an
adjustment's look works on the frame as the layers below it built it. A layer's picture goes through the key of
its shot and of its track, its colour settings, and then the looks, the shot's and then its track's, each in this
order; its masks and its opacity come after. Every length is in pixels of the timeline's frame and is scaled with a
render of another size; every number may be keyframed, and takes hold on its own frame.

  key        The layer's picture as placed is brought to Y'CbCr by the BT.709 matrix at full range, without
             subsampling. chroma: with d = sqrt(((Cb - keyCb)^2 + (Cr - keyCr)^2) / (2 * 255^2)), meaned over the
             pixel and its eight neighbours (beyond the frame's edge the edge pixel goes on), the level is
             255 * hold((d - tolerance) / softness), or with softness 0, 255 where d is above tolerance and 0
             elsewhere: ffmpeg's chromakey. luma: with y the pixel's Y', k the key colour's, b = floor(255 *
             max(0, k / 255 - tolerance)), w = floor(255 * min(1, k / 255 + tolerance)) and s = floor(255 *
             softness), the level is 0 from b to w, (y - w) * 255 // s above w and 255 - (y - b + s) * 255 // s
             below b while y lies within s of them, and 255 beyond: ffmpeg's lumakey. The level is multiplied into
             the layer's alpha like a mask's. despill then changes what is left of a green key's picture to
             green - despill * max(0, green - (red + blue) / 2), and of a blue key's likewise with blue: ffmpeg's
             despill.
  blur       ffmpeg's gblur with sigma = blur and three steps: a Gaussian blur to within a few levels. A layer that
             does not fill the frame with opaque pixels is blurred with its colours multiplied by its alpha, so
             that its edge goes soft without a dark rim; beyond the frame's edge the edge pixel goes on.
  sharpen    level + d - 128, held to 0 to 255, with d = floor(128.5 + sharpen * (level - blurred)), the difference
             held to -128 to 127 before and d to 0 to 255 after, and blurred the picture through gblur with sigma
             = sharpenRadius * the frame's height.
  glow       bright = floor(0.5 + strength * (level - 255 * threshold) / (1 - threshold)), held to 0 to 255, is
             blurred by gblur with sigma = radius and laid back on the picture by screen, 255 - (255 - level) *
             (255 - glow) // 255, or by add, min(255, level + glow). A glow stays inside its layer's alpha.
  vignette   Each channel is multiplied by v, level * v // 255. With d the distance of a pixel's centre from the
             frame's centre, across and down each as a share of half the frame, over sqrt(2) (so 0 at the centre
             and 1 in the corners), x = hold((d - radius) / softness + 1/2) and v = round(255 * (1 - amount * x * x
             * (3 - 2 * x))).
  grain      Each channel becomes level + g, held to 0 to 255, with g = round(amount * n) held to -128 to 127 and
             n the grain of the pixel's cell on that frame of the timeline. The frame is divided into cells of
             size pixels of the timeline's frame, ceil(width / size) across and ceil(height / size) down, and a
             render's pixel takes the cell its centre lies in, so a draft shows a sample of the final's grain.
             n is worked out from the grain's seed and the timeline's frame number alone (grainField), so a frame
             has the same grain in every render, piece and picture.

hold brings a number into 0 to 1."""
import math
from fractions import Fraction

import numpy

from videoEdit import keyframes
from videoEdit.timelineModel import lookParts, neutralLook

# Goes into the key of every piece that carries a look, and up with anything here that changes a pixel.
lookRule = 1
blurSteps = 3
# The standard deviation of the blur a sharpening measures against, as a share of the frame's height.
sharpenRadius = Fraction(1, 720)
# A grain is the sum of this many numbers of 16 bits, each evenly spread, brought to mean 0 and deviation 1.
grainTerms = 4
grainDeviation = math.sqrt(grainTerms * (65536 ** 2 - 1) / 12)
# Y'CbCr from R'G'B' by BT.709 at full range.
lumaWeights = (0.2126, 0.7152, 0.0722)
kinds = ("blur", "sharpen", "glow", "grain", "vignette", "chromaKey", "lumaKey")


def usual(kind, timeline):
  """What a look is on a timeline when nothing about it is stated: numbers that make it look like itself."""
  height = Fraction(timeline.height)
  return {"blur": {"amount": height / 60}, "sharpen": {"amount": Fraction(1, 2)},
    "glow": {"strength": Fraction(3, 5), "threshold": Fraction(3, 5), "radius": height / 36, "blend": "screen"},
    "grain": {"amount": Fraction(37, 10), "size": max(Fraction(1), height / 1080), "seed": 1},
    "vignette": {"amount": Fraction(2, 5), "radius": Fraction(4, 5), "softness": Fraction(3, 5)},
    "chromaKey": {"kind": "chroma", "colour": "#00FF00", "tolerance": Fraction(3, 20), "softness": Fraction(1, 10),
      "despill": Fraction(1)},
    "lumaKey": {"kind": "luma", "colour": "#000000", "tolerance": Fraction(1, 10), "softness": Fraction(1, 10),
      "despill": Fraction(0)}}[kind]


def isNeutral(look):
  return look == neutralLook()


def numbersOver(look, first, end):
  """The look's keyframed numbers on each of the frames first to end - 1 that its keyframes count, in the order of
  its valueNames, exact."""
  curves = [keyframes.valuesOver(getattr(*look.owned(name)), first, end) for name in look.valueNames]
  return list(zip(*curves))


def changes(look, first, end):
  """Whether what a look does differs among the frames first to end - 1 that its keyframes count: a number of it
  changes, or it has grain, which is another on every frame."""
  return look.grain is not None or len(set(numbersOver(look, first, end))) > 1


def over(part, name, first, end):
  """One number of a part of a look on each of the frames first to end - 1, as floats."""
  return [float(level) for level in keyframes.valuesOver(getattr(part, name), first, end)]


def described(look, first, end):
  """What decides what a look does on the frames first to end - 1 that its keyframes count, for a piece's key."""
  parts = {part: {name: value for name, value in getattr(look, part).model_dump(mode="json").items()
    if name not in ranges} for part, ranges in lookParts.items() if getattr(look, part) is not None}
  runs, last = [], None
  for numbers in numbersOver(look, first, end):
    if numbers == last:
      runs[-1][0] += 1
    else:
      runs.append([1, [str(number) for number in numbers]])
    last = numbers
  return {"rule": lookRule, "steps": blurSteps, "sharpenRadius": str(sharpenRadius), "names": list(look.valueNames),
    "parts": parts, "numbers": runs}


def grainField(seed, frame, columns, rows):
  """The grain of every cell on one frame of a timeline, [row, column], mean 0 and deviation 1: numpy's PCG64
  generator, seeded with the two numbers (seed, frame), puts out one number of 64 bits a cell, row by row, and a
  cell's grain is the sum of that number's four parts of 16 bits, less its mean, over its deviation."""
  raw = numpy.random.PCG64(numpy.random.SeedSequence([seed, frame])).random_raw(rows * columns)
  total = sum(((raw >> numpy.uint64(16 * part)) & numpy.uint64(65535)).astype(numpy.int64) for part in range(grainTerms))
  return ((total - grainTerms * 65535 / 2) / grainDeviation).reshape(rows, columns)


def grainPlanes(grain, amounts, frames, size, frameSize):
  """The grain of a render of a size on frames of a timeline whose frame is frameSize, as levels about 128,
  [frame, row, column]: amounts are the grain's amount on each of those frames."""
  cell = float(grain.size)
  columns, rows = (math.ceil(side / cell) for side in frameSize)
  across = numpy.minimum(((numpy.arange(size[0]) + 0.5) * frameSize[0] / size[0] / cell).astype(numpy.int64), columns - 1)
  down = numpy.minimum(((numpy.arange(size[1]) + 0.5) * frameSize[1] / size[1] / cell).astype(numpy.int64), rows - 1)
  planes = numpy.empty((len(frames), size[1], size[0]), dtype=numpy.uint8)
  for place, (frame, amount) in enumerate(zip(frames, amounts)):
    field = numpy.clip(numpy.floor(amount * grainField(grain.seed, frame, columns, rows) + 0.5), -128, 127)
    planes[place] = (field + 128).astype(numpy.uint8)[down][:, across]
  return planes


def vignettePlane(amount, radius, softness, size):
  """What a vignette multiplies a render of a size by, as levels of 255, [row, column]."""
  across = (numpy.arange(size[0]) + 0.5 - size[0] / 2) / (size[0] / 2)
  down = (numpy.arange(size[1]) + 0.5 - size[1] / 2) / (size[1] / 2)
  distance = numpy.hypot(across[None, :], down[:, None]) / math.sqrt(2)
  x = numpy.clip((distance - radius) / softness + 0.5, 0, 1)
  return numpy.floor(255 * (1 - amount * x * x * (3 - 2 * x)) + 0.5).astype(numpy.uint8)


def keyColour(colour):
  """(Y', Cb, Cr) of a key's colour, whole numbers of 0 to 255, by the BT.709 matrix at full range."""
  red, green, blue = (int(colour[place:place + 2], 16) for place in (1, 3, 5))
  brightness = lumaWeights[0] * red + lumaWeights[1] * green + lumaWeights[2] * blue
  return (math.floor(brightness + 0.5), math.floor(128 + (blue - brightness) / 1.8556 + 0.5),
    math.floor(128 + (red - brightness) / 1.5748 + 0.5))


def spilling(colour):
  """Which of green and blue a key's colour holds most of: the channel despill takes out."""
  _, green, blue = (int(colour[place:place + 2], 16) for place in (1, 3, 5))
  return "green" if green >= blue else "blue"
