"""Text as outlines: HarfBuzz shapes a line of text with a font (its kerning, its ligatures, its marks) and gives the outline
of every glyph. Everything here counts in ems, the font's size being 1, x to the right and y down from the baseline, so that
a text is as sharp at one size as at another and can be drawn, bent and moved like any other shape (vectorPaths.py)."""
import dataclasses
import functools
import os

import numpy
import uharfbuzz

from videoEdit import vectorPaths

# How far, in ems, a curve's straight pieces may lie from it.
within = 0.0005


@dataclasses.dataclass(frozen=True)
class Glyph:
  """A glyph of a line: its number in the font, the place in the line of the first character it draws, where its origin lies
  and how far it carries the line on."""
  number: int
  character: int
  x: float
  y: float
  advance: float


@dataclasses.dataclass(frozen=True)
class Line:
  text: str
  glyphs: tuple
  width: float


@functools.lru_cache(maxsize=64)
def fontRead(path, size, modified):
  with open(path, "rb") as fontFile:
    font = uharfbuzz.Font(uharfbuzz.Face(uharfbuzz.Blob(fontFile.read())))
  return font


def fontOf(path):
  """The first face of a font file, read once for as long as the file stays as it is."""
  found = os.stat(path)
  return fontRead(path, found.st_size, found.st_mtime_ns)


def hasGlyph(path, character):
  return bool(fontOf(path).get_nominal_glyph(ord(character)))


def heights(path):
  """(how far a line reaches over its baseline, how far under it, how far the next one's top lies below its own)."""
  font = fontOf(path)
  extents, em = font.get_font_extents("ltr"), font.face.upem
  return extents.ascender / em, -extents.descender / em, (extents.ascender - extents.descender + extents.line_gap) / em


@functools.lru_cache(maxsize=4096)
def shapedBy(font, text):
  if not text:
    return Line(text, (), 0.0)
  held = uharfbuzz.Buffer()
  held.add_str(text)
  held.guess_segment_properties()
  uharfbuzz.shape(font, held)
  em, x, glyphs = font.face.upem, 0.0, []
  for fact, place in zip(held.glyph_infos, held.glyph_positions):
    glyphs.append(Glyph(fact.codepoint, fact.cluster, x + place.x_offset / em, -place.y_offset / em, place.x_advance / em))
    x += place.x_advance / em
  return Line(text, tuple(glyphs), x)


def shaped(path, text):
  return shapedBy(fontOf(path), text)


def quadratic(first, middle, last):
  return vectorPaths.curve(first, first + 2 / 3 * (middle - first), last + 2 / 3 * (middle - last), last, within)


@functools.lru_cache(maxsize=8192)
def outlineBy(font, number):
  em, runs = font.face.upem, []
  point = lambda x, y: numpy.array([x / em, -y / em])
  pen = uharfbuzz.DrawFuncs()
  pen.set_move_to_func(lambda x, y, _: runs.append([point(x, y)[None]]))
  pen.set_line_to_func(lambda x, y, _: runs[-1].append(point(x, y)[None]))
  pen.set_quadratic_to_func(lambda a, b, x, y, _: runs[-1].append(quadratic(runs[-1][-1][-1], point(a, b), point(x, y))))
  pen.set_cubic_to_func(lambda a, b, c, d, x, y, _: runs[-1].append(vectorPaths.curve(runs[-1][-1][-1], point(a, b), point(c, d),
    point(x, y), within)))
  pen.set_close_path_func(lambda _: None)
  font.draw_glyph(number, pen, None)
  found = []
  for run in runs:
    run = numpy.concatenate(run)
    run = run[:-1] if len(run) > 1 and numpy.allclose(run[0], run[-1]) else run
    if len(run) > 2:
      found.append(run)
  return None if not found else (vectorPaths.Geometry(vectorPaths.filled, found), vectorPaths.Geometry(vectorPaths.line,
    [numpy.concatenate([ring, ring[:1]]) for ring in found]))


def outline(path, number):
  """(a glyph as an outline to fill, the line round it, of no width of its own), or None for one that shows nothing."""
  return outlineBy(fontOf(path), number)
