"""What is measured of a whole clip, frame by frame, for the corrections that change over its length: the mean colour
of each of tileRows by tileColumns tiles of every frame, in levels of R'G'B' at full range, upright. It is derived
data, kept in the project's cache (cache/measures) under a hash of the clip's content, its stream, this rule and
ffmpeg's version, and measured again whenever it is missing. Every frame measured is proven by the checksum it was
logged with.

The pulse of a clip is how far each frame's brightness lies from what the frames around it lead to, as a natural
logarithm, by what most of the picture says: per tile the logarithm of the brightness, less its trend (a Gaussian
of trendFrames frames either side, taken twice, the second time with what stood out of the first held to
heldDeviations times its usual size), and of the tiles' answers the median. So a figure that walks in, a light in a
corner or a camera's move changes some tiles and not the median, while a generated clip's pulsing changes all. A
clip that changes its picture is measured on either side of the change apart."""
import hashlib
import json
import math
import os
import tempfile

import numpy
from scipy.ndimage import gaussian_filter1d

from videoEdit import sourceColour, sourceProbe
from videoEdit.mediaTools import MediaError, decoderComplaints, pictureInput, provenFrames
from videoEdit.projectFiles import cacheFolderName, derivedFolder, unfinished

measureRule = 1
measuresFolder = "measures"
tileRows, tileColumns = 9, 16
trendFrames = 8.0
heldDeviations = 2.0
# A picture changes where the middle tile's brightness jumps by this much, as a natural logarithm.
changeOfPicture = 0.25
# A tile darker than this says nothing of a pulse: a level more or less is most of its brightness.
darkestTile = 8.0
brightnessShares = numpy.array([0.2126, 0.7152, 0.0722])


def tilesOf(context, name):
  """The tiles of every frame of a logged clip, [frame, row, column, 3], from the project's cache or measured into
  it now."""
  source = context.source(name)
  path, frameTimes = context.verifiedSource(name)
  video, tools = source.measured.video, context.tools
  key = hashlib.sha256(json.dumps({"rule": measureRule, "ffmpeg": tools.version, "stream": video.stream,
    "source": source.measured.identity.sha256}, sort_keys=True).encode("ascii")).hexdigest()
  target = os.path.join(derivedFolder(context.folder, cacheFolderName, measuresFolder), f"{key}.npy")
  if not os.path.exists(target):
    stored, turn = sourceProbe.upright(video, (tileColumns, tileRows))
    chain = ",".join(["showinfo", sourceColour.stated(sourceColour.colourOf(tools, video)),
      f"scale={stored[0]}:{stored[1]}:out_range=pc:flags=area+accurate_rnd+full_chroma_int", "format=gbrp16le", *turn,
      "format=rgb48le"])
    output, report = tools.runFFmpeg(["-copyts", *pictureInput(path), "-map", f"0:{video.stream}", "-vf", chain,
      "-fps_mode", "passthrough", "-f", "rawvideo", "-"], reads=provenFrames)
    if [(timestamp, checksum) for _, _, timestamp, checksum in sourceProbe.shownFrames(report)] != list(zip(
        frameTimes.timestamps, frameTimes.checksums)):
      raise MediaError(f"{path} does not decode to the frames it was logged with, so nothing was measured of it"
        + decoderComplaints(report))
    tiles = numpy.frombuffer(output, dtype="<u2").reshape(frameTimes.count, tileRows, tileColumns, 3) / 257
    with unfinished(target) as partial:
      with open(partial, "wb") as measured:
        numpy.save(measured, tiles.astype(numpy.float32))
  return numpy.load(target).astype(numpy.float64)


def trendOf(series):
  """The trend of series [frame, tile]: a Gaussian, then again with the frames that stood out held near it."""
  smooth = lambda values: gaussian_filter1d(values, trendFrames, axis=0, mode="nearest")
  first = smooth(series)
  apart = series - first
  usual = 1.4826 * numpy.median(numpy.abs(apart), axis=0, keepdims=True)
  return smooth(first + numpy.clip(apart, -heldDeviations * usual, heldDeviations * usual))


def pulseOf(tiles):
  """Per frame, how far its brightness lies from its trend, as a natural logarithm: 0.02 is two percent too bright."""
  brightness = (tiles @ brightnessShares).reshape(len(tiles), -1)
  seen = brightness[:, numpy.median(brightness, axis=0) >= darkestTile]
  pulse = numpy.zeros(len(tiles))
  if seen.shape[1] == 0 or len(tiles) < 3:
    return pulse
  level = numpy.log(numpy.maximum(seen, 1.0))
  jumps = numpy.flatnonzero(numpy.abs(numpy.median(numpy.diff(level, axis=0), axis=1)) > changeOfPicture) + 1
  for first, end in zip([0, *jumps], [*jumps, len(tiles)]):
    if end - first >= 3:
      pulse[first:end] = numpy.median(level[first:end] - trendOf(level[first:end]), axis=1)
  return pulse


def flickerOf(tiles):
  """How much a clip pulses: the root mean square of its pulse, in percent."""
  return 100 * math.sqrt(float(numpy.mean(pulseOf(tiles) ** 2)))
