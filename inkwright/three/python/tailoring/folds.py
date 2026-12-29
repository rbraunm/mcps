import math
import numpy

finest = 0.012
stepAlong = 0.02
stepAcross = 0.012


class Fold:
  """A fold drawn on a piece of cloth: a long pointed black shape along a line from one place to another, and under it
  a groove as steep as its slope. Places are (u round the piece, v down it); the width is a share of the piece's girth.
  A wedge is widest where it starts; a leaf is pointed at both ends. Tone 0 is black in any light; below 0 the fold is
  the cloth's own paint turned from the light by so much, so that it goes black except where the light is full on it."""

  def __init__(self, start, end, width, bow, shape, slope, tone):
    if shape not in ("wedge", "leaf"):
      raise ValueError(f"a fold is a wedge or a leaf, not {shape!r}")
    self.start = numpy.array(start, dtype=float)
    self.end = numpy.array(end, dtype=float)
    self.width = width
    self.bow = bow
    self.shape = shape
    self.slope = slope
    self.tone = tone

  def halfWidth(self, along):
    if self.shape == "wedge":
      return self.width / 2 * (1 - along) ** 0.9
    return self.width / 2 * numpy.where(along < 0.35, along / 0.35, (1 - along) / 0.65) ** 0.9

  def mirrored(self):
    return Fold((-self.start[0], self.start[1]), (-self.end[0], self.end[1]), self.width, -self.bow, self.shape, self.slope, self.tone)


def readFolds(entries):
  made = []
  for entry in entries:
    fold = Fold(entry["start"], entry["end"], entry["width"], entry["bow"], entry["shape"], entry["slope"], entry["tone"])
    made.append(fold)
    if entry["mirror"]:
      made.append(fold.mirrored())
  return made


class Piece:
  """A piece's measures: its girth at even steps down it, and its length."""

  def __init__(self, girths, length):
    self.girths = numpy.array(girths, dtype=float)
    self.length = length

  def girth(self, v):
    return numpy.interp(v, numpy.linspace(0, 1, len(self.girths)), self.girths)


def frame(fold, piece):
  """The fold's line in metres on the piece laid flat: its start, direction and length, and the girth it is drawn at."""
  girth = piece.girth(numpy.array([fold.start[1], fold.end[1]])).mean()
  aim = numpy.array([(fold.end[0] - fold.start[0]) * girth, (fold.end[1] - fold.start[1]) * piece.length])
  reach = numpy.linalg.norm(aim)
  return girth, aim / reach, reach


def carve(u, v, piece, made):
  """How deep the grooves are at each place, and how dark (0 to 1) their middles are; u wraps at 1."""
  depth = numpy.zeros_like(u)
  dark = numpy.zeros_like(u)
  for fold in made:
    girth, aim, reach = frame(fold, piece)
    turn = (u - fold.start[0] + 0.5) % 1.0 - 0.5
    down = (v - fold.start[1]) * piece.length
    along = (turn * girth * aim[0] + down * aim[1]) / reach
    sideways = -turn * piece.girth(v) * aim[1] + down * aim[0]
    share = numpy.clip(along, 0.0, 1.0)
    sideways = sideways + fold.bow * reach * 4 * share * (1 - share)
    half = fold.halfWidth(share) * girth
    outside = numpy.maximum(numpy.maximum(-along, along - 1), 0) * reach
    inside = numpy.clip(half - numpy.hypot(sideways, outside), 0.0, None)
    depth = numpy.maximum(depth, inside * fold.slope)
    dark = numpy.maximum(dark, inside / numpy.maximum(half, finest))
  return depth, dark


def panels(u, v, piece, lines):
  """How far a round piece moves inward (or out, below 0) to become flat panels between lines that run down it; each line
  is its u at the top and at the bottom. Light then turns to shadow along straight lines."""
  if len(lines) < 3:
    raise ValueError("a piece has at least three panels")
  places = numpy.sort((numpy.array([line[0] for line in lines])[:, None] * (1 - v) + numpy.array([line[1] for line in lines])[:, None] * v) % 1.0, axis=0)
  after = (places[None, :, :] > u[None, None, :])[0]
  following = numpy.where(after.any(axis=0), after.argmax(axis=0), 0)
  spot = numpy.arange(len(u))
  right = places[following, spot]
  left = places[following - 1, spot]
  span = (right - left) % 1.0
  half = math.pi * span
  off = 2 * math.pi * ((u - left) % 1.0) - half
  if half.max() > 1.2:
    raise ValueError("a panel is wider than a third of its piece")
  radius = piece.girth(v) / (2 * math.pi)
  return radius * ((1 + numpy.cos(half)) / 2 - numpy.cos(half) / numpy.cos(off))


def drawn(fold, piece):
  """The fold's black shape as a small grid of places on the piece: (u, v) per vertex, its quads, and how many
  vertices a row across it has."""
  girth, aim, reach = frame(fold, piece)
  stepsAlong = max(8, round(reach / stepAlong))
  stepsAcross = 2 * max(2, round(fold.width * girth / stepAcross / 2))
  places = []
  for step in range(stepsAlong + 1):
    along = step / stepsAlong
    half = float(fold.halfWidth(numpy.array(along))) * girth
    middle = -fold.bow * reach * 4 * along * (1 - along)
    for rung in range(stepsAcross + 1):
      sideways = middle + half * (2 * rung / stepsAcross - 1)
      x = aim[0] * along * reach - aim[1] * sideways
      y = aim[1] * along * reach + aim[0] * sideways
      v = min(max(fold.start[1] + y / piece.length, 0.0), 1.0)
      local = girth + (float(piece.girth(v)) - girth) * abs(aim[1])
      places.append((fold.start[0] + (aim[0] * along * reach) / girth - aim[1] * sideways / local, v))
  across = stepsAcross + 1
  faces = [(step * across + rung, step * across + rung + 1, (step + 1) * across + rung + 1, (step + 1) * across + rung)
           for step in range(stepsAlong) for rung in range(stepsAcross)]
  return places, faces, across
