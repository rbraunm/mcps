"""What colour settings do to colours, as formulas alone: numpy in, numpy out, in double precision, knowing nothing of
what carries them out on a picture (the engine's kernel `grade`, which the tests hold to these).

Colours are R'G'B' at full range, each channel a number x from 0 to 1 (level / 255), [count, 3]. y is the brightness
0.2126 red + 0.7152 green + 0.0722 blue. The settings apply in this order, and nothing is cut off between the steps:

  curves         a channel goes through its own curve and then through the master: points (in, out) in levels, joined
                 by straight lines, or, smooth, by the monotone cubic through them (Fritsch and Carlson: it passes no
                 point's level between two points, so a smooth curve has no humps its points have not), flat before
                 the first and after the last
  warmth w       red * 2^(w / 4), blue * 2^(-w / 4)
  tint t         green * 2^(-t / 4), red and blue * 2^(t / 8): towards magenta above 0, towards green below
  exposure e     every channel * 2^(e / 2.2)
  shadows s, highlights h   the colour times y' / y. With u = 2 (y - 1/2) where y is above 1/2: y' = y + 0.9 s y (1 -
                 y)^2 below 1; and above 1/2, for h below 0, 1/2 + u / (2 (1 - h u)), which brings back what an
                 exposure drove past white, and for h above 0, 1/2 + u (1 + h u / 2) / 2
  contrast c     1/2 + (x - 1/2) c
  wheels         per channel: gain * (x + lift * (1 - x)), then max(0, that) ^ (1 / gamma): lift moves the dark end
                 and leaves white, gain the bright end and leaves black, gamma the middle
  hue d          the colour difference (Cb, Cr by BT.709) turned by d degrees at the same y, clockwise on a
                 vectorscope from blue towards green
  saturation s   y + (x - y) s
  vibrance v     y + (x - y) (1 + v (1 - S)), S = (max - min) / max: what is pale already takes the most of it
  ranges         one range of colour changed alone: its weight (rangeWeights) times the colour through the range's own
                 exposure, warmth, tint, hue and saturation, plus the rest of the colour as it was; ranges follow one
                 another
  (brought into 0 to 1)
  table          of a .cube file

A range's weight is the product of three windows, each 1 inside its bounds and falling to 0 over the softness beyond
them, by 3 z^2 - 2 z^3: the hue in degrees from the range's centre (softness times 180 degrees), S, and y."""
import numpy

brightnessShares = numpy.array([0.2126, 0.7152, 0.0722])
channels = ("red", "green", "blue")
shadowReach = 0.9
least = 1e-6


def brightnessOf(colours):
  return colours @ brightnessShares


def saturationOf(colours):
  highest = colours.max(axis=1)
  return numpy.where(highest > least, (highest - colours.min(axis=1)) / numpy.maximum(highest, least), 0.0)


def hueOf(colours):
  """The hue of colours in degrees, 0 for red, 120 for green, 240 for blue; 0 for greys."""
  red, green, blue = colours.T
  highest, spread = colours.max(axis=1), colours.max(axis=1) - colours.min(axis=1)
  spread = numpy.where(spread > least, spread, 1.0)
  hue = numpy.where(highest == red, (green - blue) / spread % 6, numpy.where(highest == green, (blue - red) / spread + 2,
    (red - green) / spread + 4))
  return numpy.where(colours.max(axis=1) - colours.min(axis=1) > least, hue * 60, 0.0)


def slopesOf(into, out):
  """The slopes at the points of the monotone cubic through them (Fritsch and Carlson)."""
  widths, rises = numpy.diff(into), numpy.diff(out) / numpy.diff(into)
  if len(rises) == 1:
    return numpy.repeat(rises, 2)
  slopes = numpy.zeros(len(into))
  before, after = widths[1:] + 2 * widths[:-1], 2 * widths[1:] + widths[:-1]
  same = rises[:-1] * rises[1:] > 0
  between = numpy.where(same, rises[:-1] * rises[1:], 1.0)
  slopes[1:-1] = numpy.where(same, (before + after) * between / (before * numpy.where(same, rises[1:], 1.0)
    + after * numpy.where(same, rises[:-1], 1.0)), 0.0)
  for end, near, far in ((0, 0, 1), (-1, -1, -2)):
    slope = ((2 * widths[near] + widths[far]) * rises[near] - widths[near] * rises[far]) / (widths[near] + widths[far])
    if slope * rises[near] <= 0:
      slope = 0.0
    elif rises[near] * rises[far] <= 0 and abs(slope) > 3 * abs(rises[near]):
      slope = 3 * rises[near]
    slopes[end] = slope
  return slopes


def curved(x, points, smooth):
  """Levels 0 to 1 through a curve of points (in, out) in levels 0 to 255."""
  into, out = (numpy.array([float(point[place]) for point in points]) for place in (0, 1))
  if not smooth:
    return numpy.interp(x * 255, into, out) / 255
  slopes, at = slopesOf(into, out), numpy.clip(x * 255, into[0], into[-1])
  place = numpy.clip(numpy.searchsorted(into, at, side="right") - 1, 0, len(into) - 2)
  width = into[place + 1] - into[place]
  z = (at - into[place]) / width
  return ((1 + 2 * z) * (1 - z) ** 2 * out[place] + z * (1 - z) ** 2 * width * slopes[place] + z * z * (3 - 2 * z) * out[place + 1]
    + z * z * (z - 1) * width * slopes[place + 1]) / 255


def balanced(colours, warmth, tint):
  if warmth == 0 and tint == 0:
    return colours
  return colours * [2 ** (warmth / 4 + tint / 8), 2 ** (-tint / 4), 2 ** (-warmth / 4 + tint / 8)]


def recovered(colours, highlights, shadows):
  if highlights == 0 and shadows == 0:
    return colours
  y = brightnessOf(colours)
  toned = y + shadowReach * shadows * y * numpy.clip(1 - y, 0, None) ** 2
  over = numpy.clip(2 * toned - 1, 0, None)
  toned = numpy.where(over > 0, 0.5 + over / 2 * (1 / (1 - highlights * over) if highlights < 0 else 1 + highlights * over / 2),
    toned)
  return colours * numpy.where(y > least, toned / numpy.maximum(y, least), 1.0)[:, None]


def wheeled(colours, lift, gamma, gain):
  lifted = numpy.array(gain) * (colours + numpy.array(lift) * (1 - colours))
  return numpy.maximum(lifted, 0) ** (1 / numpy.array(gamma)) if any(level != 1 for level in gamma) else lifted


def turned(colours, degrees):
  if degrees == 0:
    return colours
  y = brightnessOf(colours)
  blue, red = (colours[:, 2] - y) / 1.8556, (colours[:, 0] - y) / 1.5748
  cosine, sine = numpy.cos(numpy.radians(degrees)), numpy.sin(numpy.radians(degrees))
  blue, red = blue * cosine + red * sine, red * cosine - blue * sine
  first, last = y + 1.5748 * red, y + 1.8556 * blue
  return numpy.stack([first, (y - brightnessShares[0] * first - brightnessShares[2] * last) / brightnessShares[1], last], axis=1)


def saturated(colours, saturation, vibrance=0):
  if saturation != 1:
    y = brightnessOf(colours)[:, None]
    colours = y + (colours - y) * saturation
  if vibrance != 0:
    y, factor = brightnessOf(colours)[:, None], 1 + vibrance * (1 - numpy.clip(saturationOf(numpy.clip(colours, 0, None)), 0, 1))
    colours = y + (colours - y) * numpy.maximum(factor, 0)[:, None]
  return colours


def window(values, low, high, softness):
  """1 from low to high, falling to 0 over softness beyond either."""
  outside = numpy.maximum(low - values, values - high)
  if softness <= 0:
    return (outside <= 0).astype(numpy.float64)
  z = numpy.clip(1 - outside / softness, 0, 1)
  return z * z * (3 - 2 * z)


def rangeWeights(colours, hue, hueWidth, saturations, brightnesses, softness):
  """How much of each colour lies in a range, 0 to 1."""
  held = numpy.clip(colours, 0, 1)
  apart = numpy.abs((hueOf(held) - hue + 180) % 360 - 180)
  weights = window(saturationOf(held), *saturations, softness) * window(brightnessOf(held), *brightnesses, softness)
  # A grey has no hue: a range that asks for one leaves out what has next to no colour by its saturations.
  return weights if hueWidth >= 360 else weights * window(apart, 0, hueWidth / 2, 180 * softness)


def throughTable(colours, cube):
  """Colours through the table of a .cube file (shotColour.readCube): by straight lines along each channel for a 1D
  table, trilinearly for a 3D one."""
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


def beforeRanges(colours, colour, numbers):
  """Colours through a colour's settings up to its ranges. colour holds the curves; numbers is {name: number} of its
  keyframed numbers on a frame."""
  found = colours
  if colour.curves is not None:
    found = numpy.stack([curved(curved(found[:, place], getattr(colour.curves, channel), colour.curves.smooth),
      colour.curves.master, colour.curves.smooth) for place, channel in enumerate(channels)], axis=1)
  found = balanced(found, numbers["warmth"], numbers["tint"])
  if numbers["exposure"] != 0:
    found = found * 2 ** (numbers["exposure"] / 2.2)
  found = recovered(found, numbers["highlights"], numbers["shadows"])
  if numbers["contrast"] != 1:
    found = 0.5 + (found - 0.5) * numbers["contrast"]
  if colour.wheels is not None:
    found = wheeled(found, *([numbers[f"{wheel}.{channel}"] for channel in channels] for wheel in ("lift", "gamma", "gain")))
  return saturated(turned(found, numbers["hue"]), numbers["saturation"], numbers["vibrance"])


def weightsOf(colours, own):
  """The weights of a range of a colour's settings (timelineModel.ColourRange) on colours."""
  return rangeWeights(colours, float(own.hue), float(own.hueWidth), [float(level) for level in own.saturations],
    [float(level) for level in own.brightnesses], float(own.softness))


def throughRange(colours, own, numbers, name):
  """Colours through one range: what of them lies in it changed by its numbers, named name.exposure and so on."""
  weights = weightsOf(colours, own)[:, None]
  changed = balanced(colours, numbers[f"{name}.warmth"], numbers[f"{name}.tint"]) * 2 ** (numbers[f"{name}.exposure"] / 2.2)
  changed = saturated(turned(changed, numbers[f"{name}.hue"]), numbers[f"{name}.saturation"])
  return colours + weights * (changed - colours)


def graded(colours, colour, numbers, cube):
  """Colours through all of a colour's settings on a frame; cube is the table of its .cube file or None."""
  found = beforeRanges(colours, colour, numbers)
  for place, own in enumerate(colour.ranges, 1):
    found = throughRange(found, own, numbers, f"range{place}")
  found = numpy.clip(found, 0, 1)
  return found if cube is None else numpy.clip(throughTable(found, cube), 0, 1)
