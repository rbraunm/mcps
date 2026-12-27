"""A title's picture as shapes: where every letter of it stands on a frame, and the letters, their outline, their shadow and
the box as shapes the engine draws (vectorPaths.py). shotTitles.py says what the lines are and where they lie; textMotion.py
how the parts of a text move.

The box lies lowest, over it the shadow, which is the letters with their outline moved by its offset and blurred, then the
outlines of all letters, then the letters. An outline reaches so many pixels out from a letter's edge, round at its corners."""
import dataclasses
import math

import numpy

from videoEdit import keyframes, textMotion, textOutlines, vectorPaths
from videoEdit.drawings import trimmed
from videoEdit.timelineModel import titleValues


@dataclasses.dataclass
class Letter:
  """A glyph with an outline: its rings and its place in ems from the text's top left corner; the part of the text it moves
  with; its word's number, and from where to where across the text that word lies."""
  rings: tuple
  x: float
  y: float
  part: int
  word: int
  span: tuple


@dataclasses.dataclass
class Laid:
  """A title's lines laid under one another, in ems: its letters, its width and height, the box (left, top, right, bottom) of
  each part, and how many words there are."""
  letters: list
  width: float
  height: float
  parts: list
  words: int


def laid(path, title):
  """A title's lines, whose left ends, middles or right ends lie in line by its align."""
  above, below, step = textOutlines.heights(path)
  lines = [textOutlines.shaped(path, line) for line in title.lines]
  width = max(line.width for line in lines)
  by = "whole" if title.motion is None else title.motion.by
  letters, parts, words = [], [], 0
  for row, line in enumerate(lines):
    left = {"left": 0, "centre": (width - line.width) / 2, "right": width - line.width}[title.align]
    top, spans, starts = row * step, [], []
    for place, character in enumerate(line.text):
      if character.isspace():
        continue
      if place == 0 or line.text[place - 1].isspace():
        starts.append(place)
    ends = [next((place for place in range(start, len(line.text)) if line.text[place].isspace()), len(line.text)) for start in starts]
    reach = [[(glyph.x, glyph.x + glyph.advance) for glyph in line.glyphs if start <= glyph.character < end] for start, end in zip(starts, ends)]
    spans = [(min(first for first, _ in found), max(last for _, last in found)) if found else (0, 1) for found in reach]
    held = {}
    for glyph in line.glyphs:
      word = next((number for number, (start, end) in enumerate(zip(starts, ends)) if start <= glyph.character < end), None)
      if word is None:
        continue
      key = {"letter": glyph.character, "word": word, "line": 0, "whole": 0}[by]
      box = [left + glyph.x, top, left + glyph.x + glyph.advance, top + above + below]
      if by == "whole" and parts:
        held[key] = 0
      if key not in held:
        held[key] = len(parts)
        parts.append(box)
      else:
        before = parts[held[key]]
        parts[held[key]] = [min(before[0], box[0]), min(before[1], box[1]), max(before[2], box[2]), max(before[3], box[3])]
      letters.append(Letter(textOutlines.outline(path, glyph.number), left + glyph.x, top + above + glyph.y, held[key], words + word,
        (left + spans[word][0], left + spans[word][1])))
    words += len(starts)
  return Laid(letters, width, (len(lines) - 1) * step + above + below, parts, words)


def corner(title, whole, size):
  """Where the top left corner of a title's lines lies in the frame it is laid out in, at a size of its letters."""
  across = {"left": 0, "centre": 0.5, "right": 1}[title.align]
  down = {"top": 0, "middle": 0.5, "bottom": 1}[title.verticalAlign]
  return numpy.array([float(title.x) - across * whole.width * size, float(title.y) - down * whole.height * size])


def numbersOn(title, frame):
  """A title's keyframed values on a frame of its shot."""
  return {name: float(keyframes.valueAt(getattr(title, name), frame)) for name in titleValues}


def colourOf(text, opacity=1.0):
  return (*(int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)), opacity)


def sungAt(title, words, frame, length):
  """How far each word of a title is sung on a frame, 0 to 1."""
  starts = title.motion.sung.starts
  if starts is None:
    return [min(1.0, max(0.0, words * (frame + 1) / length - word)) for word in range(words)]
  return [min(1.0, max(0.0, (frame - start) / max(1, end - start))) for start, end in zip(starts, [*starts[1:], length])]


class Drawing:
  """The shapes of a title over the frames of its shot, in a picture whose pixel is a perPixel-th of its frame's and whose
  top left lies at a corner, in its own pixels."""

  def __init__(self, path, title, length, frameRate, perPixel=1.0, at=(0, 0)):
    self.path, self.title, self.length, self.frameRate, self.perPixel = path, title, length, frameRate, perPixel
    self.at, self.whole, self.known = numpy.array(at, dtype=float), laid(path, title), {}

  def matrices(self, numbers, frame):
    """Per part of the text the matrix from ems to pixels of the picture on a frame, how much of it shows, and the share of its
    outline that is drawn, or None."""
    size, title, found = numbers["size"], self.title, []
    start = corner(title, self.whole, size)
    for place, box in enumerate(self.whole.parts):
      x, y, scale, rotation, opacity, drawn = 0, 0, 1, 0, 1, None
      if title.motion is not None:
        x, y, scale, rotation, opacity, drawn = textMotion.stateOf(title.motion, place, len(self.whole.parts), frame, self.length, self.frameRate)
      middle = numpy.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])
      turn = math.radians(rotation)
      matrix = scale * size * self.perPixel * numpy.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]])
      goes = (start + (middle + [x, y]) * size) * self.perPixel - self.at - matrix @ middle
      found.append((matrix, goes, opacity, drawn, scale))
    return found

  def on(self, frame):
    """(the box as a list of shapes, the shadow's shapes, the letters' shapes) on a frame of the shot."""
    numbers = numbersOn(self.title, frame)
    parts = self.matrices(numbers, frame)
    sung = None if self.title.motion is None or self.title.motion.sung is None else sungAt(self.title, self.whole.words, frame, self.length)
    key = (tuple(numbers.values()), tuple((*matrix.ravel(), *goes, opacity, drawn) for matrix, goes, opacity, drawn, _ in parts), tuple(sung or ()))
    if key not in self.known:
      self.known[key] = self.made(numbers, parts, sung)
    return self.known[key]

  def made(self, numbers, parts, sung):
    title, around = self.title, numbers["outline"] * self.perPixel
    fills, lines, shadows = [], [], []
    moved = numpy.array([numbers["shadowX"], numbers["shadowY"]]) * self.perPixel
    for letter in self.whole.letters:
      matrix, goes, opacity, drawn, scale = parts[letter.part]
      if opacity <= 0 or scale <= 0 or not letter.rings:
        continue
      rings = [(ring + [letter.x, letter.y]) @ matrix.T + goes for ring in letter.rings]
      closed = lambda width: [numpy.column_stack([numpy.concatenate([ring, ring[:1]]), numpy.full(len(ring) + 1, width)]) for ring in rings]
      full, colour = opacity, colourOf(title.colour)
      if drawn is not None:
        thin = max(numbers["size"] * self.perPixel / 60, 0.6)
        lines.append(vectorPaths.Shape(vectorPaths.line, [trimmed(run, 0, drawn) for run in closed(thin)], colour, opacity))
        full = opacity * min(1.0, max(0.0, (drawn - 0.6) / 0.4))
      if around * scale > 0.05 and full > 0:
        lines.append(vectorPaths.Shape(vectorPaths.line, closed(around * scale), colourOf(title.outlineColour), full))
      if full > 0:
        fill = vectorPaths.Shape(vectorPaths.filled, rings, colour, full)
        if sung is not None and sung[letter.word] > 0:
          fill.colour = colourOf(title.motion.sung.colour)
          if sung[letter.word] < 1:
            # Sung goes over into unsung across a tenth of an em.
            edge = letter.span[0] + sung[letter.word] * (letter.span[1] - letter.span[0])
            fill.second, fill.along = colour, tuple(number for side in (-0.05, 0.05) for number in matrix @ [edge + side, letter.y] + goes)
        fills.append(fill)
      if numbers["shadowOpacity"] > 0 and full > 0:
        tint = colourOf(title.shadowColour)
        shadows.append(vectorPaths.Shape(vectorPaths.filled, [ring + moved for ring in rings], tint, full))
        if around * scale > 0.05:
          shadows.append(vectorPaths.Shape(vectorPaths.line, [run + [*moved, 0] for run in closed(around * scale)], tint, full))
    box = []
    if numbers["boxOpacity"] > 0:
      left, top, right, bottom = self.boxOf(numbers)
      box = [vectorPaths.Shape(vectorPaths.filled, [numpy.array([[left, top], [right, top], [right, bottom], [left, bottom]])],
        colourOf(title.boxColour), numbers["boxOpacity"])]
    return box, shadows, lines + fills

  def boxOf(self, numbers):
    start, padding = corner(self.title, self.whole, numbers["size"]), numbers["boxPadding"]
    end = start + numpy.array([self.whole.width, self.whole.height]) * numbers["size"]
    return [*((start - padding) * self.perPixel - self.at), *((end + padding) * self.perPixel - self.at)]


def inkBox(path, title, frame=0):
  """(left, top, right, bottom) of what a title draws when its parts are in their places, in pixels of the frame it is laid
  out in: its letters, their outline, the shadow as far as its blur shows and the box; None where it draws nothing."""
  still = Drawing(path, title.model_copy(update={"motion": None}), 1, 1)
  numbers = numbersOn(title, frame)
  box, shadows, letters = still.on(frame)
  found = []
  for shapes, more in ((box, 0), (shadows, 2.5 * numbers["shadowBlur"]), (letters, 0)):
    for shape in shapes:
      for run in shape.runs:
        reach = more + (run[:, 2].max() if shape.kind == vectorPaths.line else 0)
        found.append([*(run[:, :2].min(axis=0) - reach), *(run[:, :2].max(axis=0) + reach)])
  if not found:
    return None
  found = numpy.array(found)
  return [math.floor(found[:, 0].min()), math.floor(found[:, 1].min()), math.ceil(found[:, 2].max()), math.ceil(found[:, 3].max())]


def reachesEdge(box, frame):
  """Whether what a title draws reaches an edge of its frame, where the rest of it is cut off."""
  return box is not None and (box[0] <= 0 or box[1] <= 0 or box[2] >= frame[0] or box[3] >= frame[1])
