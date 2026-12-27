"""How the perception tools' pictures are drawn: on a dark ground, in Consolas, with one set of colours. Pictures are
[height, width, 3] of blue, green and red, as OpenCV writes them."""
import functools
import os
import textwrap

import cv2
import numpy

from videoEdit.projectFiles import makingDerived, reviewFolder
from videoEdit.sourceMotion import writePNG

surface, ink, quiet, faint, line = (0x19, 0x1a, 0x1a), (0xec, 0xef, 0xf0), (0xb7, 0xc2, 0xc3), (0x80, 0x87, 0x89), (0x38, 0x3a, 0x3c)
# Blue, orange, aqua, yellow, magenta, green: told apart by every eye beside one another on the dark ground.
series = tuple(tuple(int(code[place:place + 2], 16) for place in (4, 2, 0)) for code in
  ("3987e5", "d95926", "199e70", "c98500", "d55181", "008300"))
warning, serious = (0x19, 0xb2, 0xfa), (0x4b, 0x4b, 0xe5)
textSize = 15
mostSide = 2000
# How far a letter of the label font advances, as a share of the size OpenCV is told.
advance = 0.625


@functools.cache
def fontOf(path):
  return cv2.FontFace(path)


class Pen:
  """Writes text in this machine's label font."""

  def __init__(self, tools):
    self.font = fontOf(tools.labelFont)

  def write(self, picture, text, x, y, colour=ink, size=textSize):
    """Text with the top left of its line at x, y."""
    cv2.putText(picture, text, (int(x), int(y) + round(size * 0.85)), tuple(int(level) for level in colour), self.font, size, 400)

  def width(self, text, size=textSize):
    return round(len(text) * size * advance)

  def fitted(self, text, width, size=textSize):
    most = max(1, int(width / (size * advance)))
    return text if len(text) <= most else text[:max(1, most - 2)] + ".."

  def onPlate(self, picture, text, x, y, colour=ink, size=textSize):
    """Text over a dark plate, for writing on a picture."""
    wide = self.width(text, size)
    x, y = max(0, min(int(x), picture.shape[1] - wide - 4)), max(0, min(int(y), picture.shape[0] - size - 4))
    plate = picture[y:y + size + 4, x:x + wide + 6]
    plate[:] = (plate * 0.25).astype(numpy.uint8)
    self.write(picture, text, x + 3, y + 1, colour, size)


def blank(width, height, colour=surface):
  return numpy.full((int(height), int(width), 3), colour, numpy.uint8)


def turned(pixels):
  return cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)


def captioned(pen, picture, lines, colours=None):
  """A picture with lines of text under it."""
  band = blank(picture.shape[1], len(lines) * (textSize + 5) + 4)
  for place, text in enumerate(lines):
    pen.write(band, pen.fitted(text, picture.shape[1] - 8), 4, 3 + place * (textSize + 5), ink if colours is None else colours[place])
  return numpy.vstack([picture, band])


def tiled(tiles, columns, gap=4):
  """Pictures left to right, then down, a row as high as its highest."""
  rows = [tiles[place:place + columns] for place in range(0, len(tiles), columns)]
  width = max(sum(tile.shape[1] + gap for tile in row) - gap for row in rows)
  sheet = []
  for row in rows:
    band = blank(width, max(tile.shape[0] for tile in row))
    x = 0
    for tile in row:
      band[:tile.shape[0], x:x + tile.shape[1]] = tile
      x += tile.shape[1] + gap
    sheet += [band, blank(width, gap)]
  return numpy.vstack(sheet[:-1])


def stacked(pictures, gap=6):
  width = max(picture.shape[1] for picture in pictures)
  parts = []
  for picture in pictures:
    band = blank(width, picture.shape[0])
    band[:, :picture.shape[1]] = picture
    parts += [band, blank(width, gap)]
  return numpy.vstack(parts[:-1])


def headed(pen, picture, title, notes=()):
  """A picture under its title and what a reader has to know to read it."""
  most = max(20, int((picture.shape[1] - 12) / (textSize * advance)))
  notes = [part for note in notes for part in textwrap.wrap(note, most)]
  band = blank(picture.shape[1], 24 + len(notes) * (textSize + 4) + 4)
  pen.write(band, pen.fitted(title, picture.shape[1] - 12, 17), 6, 4, ink, 17)
  for place, note in enumerate(notes):
    pen.write(band, pen.fitted(note, picture.shape[1] - 12), 6, 25 + place * (textSize + 4), quiet)
  return numpy.vstack([band, picture])


def ramp(share):
  """One hue from the ground to its lightest, for a share from 0 to 1."""
  stops = numpy.array([[0x19, 0x1a, 0x1a], [0x95, 0x4f, 0x18], [0xe5, 0x87, 0x39], [0xf7, 0xd5, 0xb5]], numpy.float32)
  place = numpy.clip(numpy.asarray(share, numpy.float32), 0, 1) * (len(stops) - 1)
  low = numpy.minimum(place.astype(int), len(stops) - 2)
  part = (place - low)[..., None]
  return (stops[low] * (1 - part) + stops[low + 1] * part).astype(numpy.uint8)


def kept(context, subject, name, picture):
  """Writes a picture into the project's review folder and gives its path."""
  folder = reviewFolder(context.folder, "perception", "".join(letter if letter.isalnum() or letter in "-_" else "-" for letter in subject.name))
  path = os.path.join(folder, f"{name}.png")
  with makingDerived(context.folder):
    writePNG(picture, path)
  return path
