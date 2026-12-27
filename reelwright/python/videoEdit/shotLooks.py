"""Looks: what is done to a layer's picture beyond its colour. A shot and a track each have a look, and an
adjustment's look works on the frame as the layers below it built it. A layer's picture goes through the key of
its shot and of its track, its colour settings, and then the looks, the shot's and then its track's, each in this
order; its masks and its opacity come after. Every length is in pixels of the timeline's frame and is scaled with a
render of another size; every number may be keyframed, and takes hold on its own frame.

  clean      The clip's own frames, before they are placed: shotCleaning.py.
  key        chroma: with Cb = (blue - Y') / 1.8556 + 128/255 and Cr = (red - Y') / 1.5748 + 128/255 (BT.709), and d =
             sqrt(((Cb - keyCb)^2 + (Cr - keyCr)^2) / 2), meaned over the pixel and its eight neighbours (beyond the
             frame's edge the edge pixel goes on), the share kept is hold((d - tolerance) / softness), or with
             softness 0 all where d is above tolerance and nothing elsewhere. luma: with b how far the pixel's
             brightness Y' lies outside the key colour's Y' less and plus tolerance, the share kept is 0 where b is 0
             and hold(b / softness) elsewhere. The share is multiplied into the layer's alpha like a mask's. despill
             then changes what is left of a green key's picture to green - despill * max(0, green - (red + blue) / 2),
             and of a blue key's likewise with blue.
  blur       A Gaussian blur with the standard deviation blur; beyond the frame's edge the edge pixel goes on. It
             means premultiplied pixels, so the edge of a layer that does not fill the frame goes soft without a dark
             rim, and light where `light` is linear, else levels (compositor.py).
  sharpen    level + sharpen * (level - blurred), held to 0 to 1, blurred the picture blurred by sharpenRadius * the
             frame's height, of levels whatever `light` is.
  glow       With `light` linear, a pixel gives off strength * its light * s, s going smoothly (x * x * (3 - 2 * x))
             from 0 where its brightest channel is at threshold to 1 where that is at 1; that light, blurred by
             radius, is added to the picture's, and blend changes nothing. With `light` display, bright = hold(
             strength * (level - threshold) / (1 - threshold)), blurred by radius, is laid back by screen, 1 - (1 -
             level) * (1 - glow), or by add, min(1, level + glow). A glow stays inside its layer's alpha.
  vignette   Each channel is multiplied by v. With d the distance of a pixel's centre from the frame's centre, across
             and down each as a share of half the frame, over sqrt(2) (so 0 at the centre and 1 in the corners), x =
             hold((d - radius) / softness + 1/2) and v = 1 - amount * x * x * (3 - 2 * x).
  grain      Each channel becomes level + g / 255, held to 0 to 1, with g = floor(amount * (sum - 131070) / d + 1/2),
             held to -128 to 127, sum being the grain sum of the pixel's cell on that frame of the timeline and d
             = sqrt(4 * (65536^2 - 1) / 12), its deviation. The frame is divided into cells of size pixels of the
             timeline's frame, ceil(width / size) across and ceil(height / size) down, and a render's pixel takes
             the cell its centre lies in, so a draft shows a sample of the final's grain. A cell's sum is worked
             out from the grain's seed and the timeline's frame number alone (grainNumbers), so a frame has the same
             grain in every render, piece and picture.

Levels run from 0 to 1. hold brings a number into 0 to 1."""
import math
from fractions import Fraction

import numpy

from videoEdit import keyframes
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import colourText, neutralLook

# Goes into the key of every piece that has grain, and up with anything here that changes it.
lookRule = 1
# The standard deviation of the blur a sharpening measures against, as a share of the frame's height.
sharpenRadius = Fraction(1, 720)
# A grain is the sum of this many numbers of 16 bits, each evenly spread, brought to mean 0 and deviation 1.
grainTerms = 4
grainMean = grainTerms * 65535 / 2
grainDeviation = math.sqrt(grainTerms * (65536 ** 2 - 1) / 12)
# Y'CbCr from R'G'B' by BT.709 at full range.
lumaWeights = (0.2126, 0.7152, 0.0722)
# A chroma key's usual tolerance and softness, as shares of how far its colour lies from grey, and the least that
# may be for the colour to be keyed by.
usualTolerance, usualSoftness, leastChroma = Fraction(36, 100), Fraction(24, 100), 0.03


def usual(kind, timeline, colour=None):
  """What a look is on a timeline when nothing about it is stated: numbers that make it look like itself. A chroma
  key's tolerance and softness follow from its colour (green where none is stated): how far that colour lies from
  grey in the colour plane, as the key measures distance, times usualTolerance and usualSoftness, so that grey is
  not taken away with a key colour that is dark or pale."""
  height = Fraction(timeline.height)
  if kind == "chromaKey":
    colour = "#00FF00" if colour is None else colour
    if not colourText.match(colour):
      raise ProjectError(f"a key's colour is #RRGGBB, got {colour[:20]!r}")
    _, blue, red = keyColour(colour)
    fromGrey = math.hypot(blue - 128 / 255, red - 128 / 255) / math.sqrt(2)
    if fromGrey < leastChroma:
      raise ProjectError(f"{colour} is grey or nearly so, and a chroma key takes away by hue and saturation: it would "
        "take every grey with it; lumaKey takes away by brightness")
    return {"kind": "chroma", "colour": colour, "tolerance": Fraction(round(usualTolerance * fromGrey * 1000), 1000),
      "softness": Fraction(round(usualSoftness * fromGrey * 1000), 1000), "despill": Fraction(1 if spills(colour) else 0)}
  return {"blur": {"amount": height / 60}, "sharpen": {"amount": Fraction(1, 2)},
    "glow": {"strength": Fraction(3, 5), "threshold": Fraction(3, 5), "radius": height / 36, "blend": "screen"},
    "grain": {"amount": Fraction(37, 10), "size": max(Fraction(1), height / 1080), "seed": 1},
    "vignette": {"amount": Fraction(2, 5), "radius": Fraction(4, 5), "softness": Fraction(3, 5)},
    "deblock": {"amount": Fraction(2)}, "deband": {"amount": Fraction(3)}, "lines": {"amount": Fraction(6, 5)},
    "denoise": {}, "deflicker": {"amount": Fraction(1)},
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


def grainNumbers(seed, frame, columns, rows):
  """What the grain of every cell on one frame of a timeline is worked out from, [row, column]: numpy's PCG64
  generator, seeded with the two numbers (seed, frame), puts out one number of 64 bits a cell, row by row. A
  cell's sum is that of its number's four parts of 16 bits, and its grain n is (sum - grainMean) /
  grainDeviation: mean 0, deviation 1."""
  return numpy.random.PCG64(numpy.random.SeedSequence([seed, frame])).random_raw(rows * columns).reshape(rows, columns)


def grainPlanes(grain, amounts, frames, size, frameSize):
  """The grain of a render of a size on frames of a timeline whose frame is frameSize, as levels about 128,
  [frame, row, column]: 128 + floor((sum - grainMean) * amount / grainDeviation + 1/2), held to 0 to 255; amounts
  are the grain's amount on each of those frames. Only the cells a render's pixels take are worked out, and the
  level of every sum there can be is worked out once an amount."""
  cell = float(grain.size)
  columns, rows = (math.ceil(side / cell) for side in frameSize)
  across = numpy.minimum(((numpy.arange(size[0]) + 0.5) * frameSize[0] / size[0] / cell).astype(numpy.int64), columns - 1)
  down = numpy.minimum(((numpy.arange(size[1]) + 0.5) * frameSize[1] / size[1] / cell).astype(numpy.int64), rows - 1)
  everyCell = (size[0], size[1]) == (columns, rows)
  everySum = numpy.arange(grainTerms * 65535 + 1)
  levelOf, planes = {}, numpy.empty((len(frames), size[1], size[0]), dtype=numpy.uint8)
  for place, (frame, amount) in enumerate(zip(frames, amounts)):
    numbers = grainNumbers(grain.seed, frame, columns, rows)
    parts = numpy.ascontiguousarray(numbers if everyCell else numbers[down[:, None], across[None, :]]).view(
      numpy.uint16).reshape(size[1], size[0], grainTerms)
    sums = parts[..., 0].astype(numpy.uint32)
    for term in range(1, grainTerms):
      sums += parts[..., term]
    if amount not in levelOf:
      levelOf[amount] = numpy.clip(numpy.floor((everySum - grainMean) * amount / grainDeviation + 128.5), 0, 255).astype(
        numpy.uint8)
    planes[place] = levelOf[amount][sums]
  return planes


def keyColour(colour):
  """(Y', Cb, Cr) of a key's colour, 0 to 1, by the BT.709 matrix at full range, Cb and Cr about 128/255."""
  red, green, blue = (int(colour[place:place + 2], 16) for place in (1, 3, 5))
  brightness = lumaWeights[0] * red + lumaWeights[1] * green + lumaWeights[2] * blue
  return tuple(level / 255 for level in (brightness, 128 + (blue - brightness) / 1.8556, 128 + (red - brightness) / 1.5748))


def spills(colour):
  """Whether despill can take a key's colour out of what the key leaves: the colour holds more green or more blue
  than red."""
  red, green, blue = (int(colour[place:place + 2], 16) for place in (1, 3, 5))
  return red < max(green, blue)


def spilling(colour):
  """Which of green and blue a key's colour holds most of: the channel despill takes out."""
  _, green, blue = (int(colour[place:place + 2], 16) for place in (1, 3, 5))
  return "green" if green >= blue else "blue"
