"""Pictures of what no render holds by itself: a layer alone, a shot before its transform, what a mask leaves. Each is
an image the engine makes by the passes a render makes it by (compositor.py), every source frame proven, taken out at 8
bits; what is then drawn on it here, or laid under it, is for the eye alone."""
import os

import numpy

from videoEdit import sourceProbe
from videoEdit.engine import Scene, builtEngine
from videoEdit.mediaTools import ownRender
from videoEdit.sourceColour import rgbMatrix
from videoEdit.sourceFrames import Clip, checkerLevels, checkerSquare

# Every picture of a source needs a decoder of its own; so many run at once.
picturesAtOnce = 8


def taken(tools, made):
  """The images that functions add to a scene of one frame, made(scene) each, as levels [row, column, 4] of red, green,
  blue and alpha, the colours not multiplied by the alpha."""
  pictures = []
  for start in range(0, len(made), picturesAtOnce):
    scene = Scene(builtEngine(), 1)
    pictures += scene.pictures(tools, [make(scene) for make in made[start:start + picturesAtOnce]])
  return pictures


def rounded(levels):
  return numpy.floor(numpy.clip(levels, 0, 255) + 0.5).astype(numpy.uint8)


def checkerboard(size):
  """Grey squares, on which what is transparent shows as such: levels [row, column, 3]."""
  across, down = (numpy.arange(side) // checkerSquare for side in size)
  return numpy.repeat(numpy.array(checkerLevels, dtype=numpy.uint8)[(across + down[:, None]) % 2][..., None], 3, axis=2)


def laidOver(under, picture, corner=(0, 0)):
  """A picture [row, column, 4] laid over levels [row, column, 3] of its size or larger, its top left corner at a column
  and a row; what of it lies outside them is left out."""
  over, (left, top) = under.astype(numpy.float64), corner
  low = max(0, left), max(0, top)
  high = min(under.shape[1], left + picture.shape[1]), min(under.shape[0], top + picture.shape[0])
  if low[0] < high[0] and low[1] < high[1]:
    part = picture[low[1] - top:high[1] - top, low[0] - left:high[0] - left].astype(numpy.float64)
    share, held = part[..., 3:] / 255, over[low[1]:high[1], low[0]:high[0]]
    over[low[1]:high[1], low[0]:high[0]] = held * (1 - share) + part[..., :3] * share
  return rounded(over)


def checkered(picture):
  return laidOver(checkerboard((picture.shape[1], picture.shape[0])), picture)


def clipOf(tools, pictures, folder):
  """Pictures [row, column, 3] of one size as a clip of one frame each, in a file of the folder, for tiles to be cut
  from."""
  height, width = pictures[0].shape[:2]
  path, raw = (os.path.join(folder, f"own{len(os.listdir(folder))}.{ending}") for ending in ("mov", "rgb"))
  numpy.stack(pictures).astype(numpy.uint8).tofile(raw)
  tools.runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{width}x{height}", "-framerate", "1", "-i", raw,
    "-c:v", "png", "-pred", "none", "-y", path], reads=ownRender)
  os.remove(raw)
  return Clip("own", path, sourceProbe.renderedFrameTimes(tools, path)[0], None, 0, (rgbMatrix, "pc"))
