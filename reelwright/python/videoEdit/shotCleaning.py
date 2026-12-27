"""Cleaning a clip: what is done to a shot's own frames before anything else, as data on the shot or on its track
(the part `clean` of a look), rendered from the clip again every time. The frames are the clip's own, at their own
size and in its own order, each proven by its logged checksum before it is touched.

In this order, a shot's own and then its track's:

  deblock d   what a hard-compressed clip shows of its blocks of 8 by 8: ffmpeg's deblock (weak) over the edges of
              the blocks, then nlmeans of strength d (patches of 3, looked for 2 pixels either way) for the rest.
              Measured on frames encoded too low, deblock alone gives back 0.1 decibels and nlmeans 0.35 to 0.6.
  denoise n   noise of a standard deviation of n levels. First over time: every pixel is meaned with its own values
              on the denoiseReach frames either side that lie within 4 n of it, as long as they stray no more than
              8 n in all (ffmpeg's atadenoise): what stands still loses its noise and what moves is left. Then
              within the frame by nlmeans of strength n / 2. A filter that remembers every frame before it (hqdn3d)
              would give a frame another picture in every piece, and gave less.
  deband b    steps of up to b levels in slow gradients: ffmpeg's deband at 16 bits a channel over debandReach
              pixels, brought back to 8 bits with a dither, so that the smooth gradient survives.
  lines l     drawn lines made crisper: l times the difference from a blur of 5 by 5 pixels added back (unsharp),
              only on and beside edges (a Sobel edge of more than 24 of 255 in the slightly blurred brightness,
              widened by a pixel), so flat colour and its noise stay as they are, to the level.
  deflicker f the clip's pulse (clipMeasures.py) taken out by the share f: each frame's levels times
              exp(-f * pulse), once the picture is in R'G'B'.

The filters over time need the frames around a piece, so the clip's frames from denoiseReach before the first to
denoiseReach after the last that a piece shows are handed over, and a cleaned frame is the same picture whichever
piece shows it. The picture is cleaned as the clip stores it where that is planar Y'CbCr of 8 bits; any other is
brought to 4:4:4 first, by its own matrix. Transparency is left as it is."""
import math

from videoEdit import clipMeasures, sourceColour
from videoEdit.timelineModel import cleanRanges

# Goes into the key of every piece that shows a cleaned clip, and up with anything here that changes a pixel.
cleanRule = 1
denoiseReach = 4
debandReach = 32
cleanedAsStored = ("yuv420p", "yuv422p", "yuv444p", "yuvj420p", "yuvj422p", "yuvj444p", "yuv420p10le", "yuv422p10le",
  "yuv444p10le")
# A 4:4:4 picture made of R'G'B' pixels for cleaning: the matrix and range it is then in.
unpackedColour = ("bt709", "pc")
patches = "p=3:r=5"


def cleansOf(looks):
  """What of a shot's looks, its own and its track's, cleans its clip."""
  return [look.clean for look, _ in looks if look.clean is not None]


def reachOf(cleans):
  """How many frames either side of one the cleaning looks at."""
  return denoiseReach if any(clean.denoise for clean in cleans) else 0


def changesFrames(cleans):
  """Whether the clip's own frames are filtered: all but the deflicker, which works on the picture once it is in
  R'G'B'."""
  return any(getattr(clean, name) for clean in cleans for name in cleanRanges if name != "deflicker")


def handedOn(tools, video):
  """(the pixel format, the colour) a clip's frames are in once they are cleaned."""
  colour, held = sourceColour.colourOf(tools, video), tools.pixelFormat(video.pixelFormat)
  if video.pixelFormat in cleanedAsStored:
    return video.pixelFormat, colour
  return "yuva444p" if held.holdsAlpha else unpackedAs(held), unpackedColour if held.isRGB or held.isGrey else colour


def unpackedAs(held):
  """The format frames that are not cleaned as they are stored are brought to: of more than 8 bits to 10, those with alpha to 8."""
  return "yuv444p10le" if held.bits > 8 and not held.holdsAlpha else "yuv444p"


def cleaning(tools, video, cleans, label):
  """(the filters that clean a clip's stored frames, the colour the frames are then in). label names the branches."""
  colour, pixelFormat = sourceColour.colourOf(tools, video), video.pixelFormat
  before, after = [], []
  if pixelFormat not in cleanedAsStored:
    held = tools.pixelFormat(pixelFormat)
    if held.isRGB or held.isGrey:
      into, colour = f"scale={sourceColour.converting(unpackedColour)}:flags=accurate_rnd+full_chroma_int", unpackedColour
    else:
      into = "scale=flags=accurate_rnd+full_chroma_int"
    before = [sourceColour.stated(sourceColour.colourOf(tools, video)), into, f"format={unpackedAs(held)}"]
    pixelFormat = unpackedAs(held)
    if held.holdsAlpha:
      own = "format=rgba," if held.isPalette else ""
      before.insert(0, f"split[{label}own][{label}alpha];[{label}alpha]{own}alphaextract[{label}level];[{label}own]null")
      after = [f"format=yuv444p[{label}cleaned];[{label}cleaned][{label}level]alphamerge"]
  filters = [*before]
  for place, clean in enumerate(cleans):
    if clean.deblock:
      filters += ["deblock=filter=weak:block=8", f"nlmeans=s={max(1.0, float(clean.deblock)):.4f}:{patches}"]
    if clean.denoise:
      low, high = (min(0.3, times * float(clean.denoise) / 255) for times in (4, 8))
      filters += ["atadenoise=" + ":".join(f"{plane}a={low:.6f}:{plane}b={high:.6f}" for plane in range(3))
        + f":s={2 * denoiseReach + 1}", f"nlmeans=s={max(1.0, float(clean.denoise) / 2):.4f}:{patches}"]
    if clean.deband:
      limit = f"{float(clean.deband) / 255:.6f}"
      filters += ["format=yuv444p16le", f"deband=1thr={limit}:2thr={limit}:3thr={limit}:range={debandReach}:blur=1",
        f"scale=sws_dither=bayer,format={pixelFormat}"]
    if clean.lines:
      name = f"{label}line{place}"
      filters.append(f"split=3[{name}a][{name}b][{name}c];[{name}c]gblur=1,sobel=scale=1,lutyuv=y='clip((val-24*maxval/255)*8,0,maxval)',"
        f"dilation[{name}m];[{name}b]unsharp=5:5:{float(clean.lines):.4f}:5:5:0[{name}s];"
        f"[{name}a][{name}s][{name}m]maskedmerge=planes=1")
  return [*filters, *after], colour


def gains(context, name, frames, cleans):
  """What the levels of the given frames of a clip are multiplied by to take its pulse out, or None where nothing
  is asked for."""
  share = sum(float(clean.deflicker) for clean in cleans if clean.deflicker)
  if not share:
    return None
  pulse = clipMeasures.pulseOf(clipMeasures.tilesOf(context, name))
  return [math.exp(-share * pulse[frame]) for frame in frames]
