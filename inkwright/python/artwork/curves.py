"""Curves through knots. An artist says which places a line runs through, which of them are corners and, where it
matters, in which direction the line passes; the curve between them is Hobby's (the one Metafont draws)."""
import dataclasses
import functools
import math
import re

import numpy

number = r"-?(?:\d+\.?\d*|\.\d+)"
name = r"[A-Za-z][A-Za-z0-9]*"
placeForm = rf"(?:(?P<x>{number}),(?P<y>{number})|(?P<line>{name}(?:\.{name})?)@(?P<along>{number}|{name})|(?P<point>{name}(?:\.{name})?))" \
  rf"(?:\+(?P<dx>{number}),(?P<dy>{number}))?"
placePattern = re.compile(rf"\A{placeForm}\Z")
knotPattern = re.compile(rf"\A(?:(?P<name>{name})=)?{placeForm}(?P<corner>!)?(?:<(?P<into>{number}))?"
  rf"(?:>(?P<out>{number}))?(?:~(?P<tension>{number}))?\Z")
piecePattern = re.compile(rf"\A(?P<back>-)?(?P<line>{name}(?:\.{name})?)"
  rf"(?:\[(?P<first>{number}|{name})\.\.(?P<last>{number}|{name})\])?\Z")
nothing = 1e-9
# Between two states of a drawing, or two frames, most lines are the same: what was worked out from the same knots is
# the same line, and what was made of the same line the same again.
linesRemembered = 20000


class DrawingError(Exception):
  pass


@dataclasses.dataclass(frozen=True)
class Place:
  """Numbers, a landmark, or a spot along a line, each with an offset."""
  text: str
  point: str
  line: str
  along: object
  offset: tuple


@dataclasses.dataclass(frozen=True)
class Knot:
  name: str
  place: Place
  corner: bool
  into: float
  out: float
  tension: float


@dataclasses.dataclass(frozen=True)
class Piece:
  line: str
  first: object
  last: object
  back: bool


def along(text):
  if text is None:
    return None
  return text if text[0].isalpha() else float(text)


def placeOf(text, match):
  if match["x"] is not None:
    base = (float(match["x"]), float(match["y"]))
  else:
    base = (0.0, 0.0)
  dx, dy = float(match["dx"] or 0), float(match["dy"] or 0)
  return Place(text, match["point"], match["line"], along(match["along"]), (base[0] + dx, base[1] + dy))


@functools.lru_cache(maxsize=linesRemembered)
def parsePlace(text):
  match = placePattern.match(text)
  if not match:
    raise DrawingError(f"a place is written x,y or point or line@along, with +dx,dy after it to stand off from it; got "
      f"{text!r}")
  return placeOf(text, match)


def standsOn(place):
  """The landmark a knot stands on names the knot, unless it has a name of its own."""
  return place.point if place.point and "." not in place.point and place.offset == (0, 0) else None


@functools.lru_cache(maxsize=linesRemembered)
def parseKnot(text):
  match = knotPattern.match(text)
  if not match:
    raise DrawingError("a knot is written place, with name= before it, and after it ! for a corner, <angle for the "
      f"direction the line comes in, >angle for the one it goes on in, ~tension; got {text!r}")
  into, out = (float(match[key]) if match[key] is not None else None for key in ("into", "out"))
  corner = match["corner"] is not None
  if not corner and into is not None and out is not None and into != out:
    raise DrawingError(f"{text!r} comes in and goes on in different directions, which only a corner (!) does")
  if not corner:
    into = out = out if out is not None else into
  tension = float(match["tension"] or 1)
  if tension < 0.75:
    raise DrawingError(f"a tension is 0.75 or more (1 is the plain curve, more pulls it straighter), got {text!r}")
  place = placeOf(text, match)
  return Knot(match["name"] or standsOn(place), place, corner, into, out, tension)


def withPlace(text, place):
  """A place's or a knot's text with its place exchanged and the rest kept."""
  name, given, rest = text.rpartition("=")
  return name + given + place + rest[len(re.split(r"[!<>~]", rest, maxsplit=1)[0]):]


@functools.lru_cache(maxsize=linesRemembered)
def parsePiece(text):
  match = piecePattern.match(text)
  if not match:
    raise DrawingError("a piece of a line is written line, with - before it to run backwards and [from..to] after it, "
      f"each a named knot or a share of its length from 0 to 1; got {text!r}")
  return Piece(match["line"], along(match["first"]), along(match["last"]), match["back"] is not None)


class Line:
  """A line as it is drawn: many points, how far along each lies as a share of the length, its named spots, and which
  points are corners."""

  def __init__(self, points, spots=None, corners=()):
    self.points = numpy.asarray(points, dtype=numpy.float64)
    steps = numpy.hypot(*numpy.diff(self.points, axis=0).T)
    self.length = float(steps.sum())
    if self.length < nothing:
      raise DrawingError("a line has no length")
    self.shares = numpy.concatenate([[0.0], numpy.cumsum(steps) / self.length])
    self.shares[-1] = 1.0
    self.spots = spots or {}
    self.corners = tuple(corners)

  def shareOf(self, where):
    if isinstance(where, str):
      if where not in self.spots:
        raise DrawingError(f"the line has no knot named {where}; it has {', '.join(self.spots) or 'no named knots'}")
      return self.spots[where]
    if not 0 <= where <= 1:
      raise DrawingError(f"a share of a line's length is from 0 to 1, got {where}")
    return where

  def at(self, where):
    share = self.shareOf(where)
    return numpy.array([numpy.interp(share, self.shares, self.points[:, axis]) for axis in (0, 1)])

  def headingAt(self, where):
    """The direction of travel at a spot, in degrees."""
    share = self.shareOf(where)
    after = min(max(int(numpy.searchsorted(self.shares, share, side="right")), 1), len(self.points) - 1)
    across, down = self.points[after] - self.points[after - 1]
    return math.degrees(math.atan2(down, across))

  @functools.lru_cache(maxsize=linesRemembered)
  def cut(self, first, last):
    first, last = self.shareOf(first), self.shareOf(last)
    if first >= last:
      raise DrawingError(f"a piece of a line runs forward from its first place to its last, got {first:g} to {last:g}; "
        "put - before the line to run backwards")
    inside = [index for index, share in enumerate(self.shares) if first + nothing < share < last - nothing]
    points = [self.at(first), *self.points[inside], self.at(last)]
    spots = {name: (share - first) / (last - first) for name, share in self.spots.items() if first <= share <= last}
    return Line(points, spots, [inside.index(corner) + 1 for corner in self.corners if corner in inside])

  @functools.lru_cache(maxsize=linesRemembered)
  def reversed(self):
    last = len(self.points) - 1
    return Line(self.points[::-1], {name: 1 - share for name, share in self.spots.items()},
      [last - corner for corner in reversed(self.corners)])

  def directions(self):
    """The unit direction of travel at each point, the mean of both sides'."""
    steps = numpy.diff(self.points, axis=0)
    steps /= numpy.maximum(numpy.hypot(*steps.T), nothing)[:, None]
    both = numpy.concatenate([steps[:1], steps[:-1] + steps[1:], steps[-1:]])
    lengths = numpy.hypot(*both.T)
    turned = lengths < 1e-6
    both[turned] = numpy.concatenate([steps, steps[-1:]])[turned]
    lengths[turned] = 1
    return both / lengths[:, None]

  def beside(self, distances):
    """The line that runs at a distance from this one, given at each point; more than 0 is to its right."""
    directions = self.directions()
    return Line(self.points + numpy.stack([-directions[:, 1], directions[:, 0]], axis=1) * distances[:, None],
      self.spots, self.corners)

  def even(self, count):
    shares = numpy.linspace(0, 1, count)
    return numpy.stack([numpy.interp(shares, self.shares, self.points[:, axis]) for axis in (0, 1)], axis=1)


@functools.lru_cache(maxsize=linesRemembered)
def joined(lines, closed=False):
  """Lines one after another; where one does not start where the last ended, a straight line closes the gap. Closed, the
  last goes back to the first, a little beyond its start, so that the corner there is a corner too."""
  points, corners = list(lines[0].points), list(lines[0].corners)
  for line in lines[1:]:
    touching = math.dist(points[-1], line.points[0]) < 1e-6
    corners.append(len(points) - 1)
    offset = len(points) - (1 if touching else 0)
    if not touching:
      corners.append(offset)
    corners.extend(offset + corner for corner in line.corners)
    points.extend(line.points[1:] if touching else line.points)
  if closed:
    if math.dist(points[-1], points[0]) > 1e-6:
      corners.append(len(points) - 1)
      points.append(points[0])
    corners.append(len(points) - 1)
    points.append(points[0] + (points[1] - points[0]) * 1e-3)
  return Line(points, {}, corners)


def velocity(first, second):
  numerator = 2 + math.sqrt(2) * (math.sin(first) - math.sin(second) / 16) * (math.sin(second) - math.sin(first) / 16) \
    * (math.cos(first) - math.cos(second))
  return numerator / (3 * (1 + (math.sqrt(5) - 1) / 2 * math.cos(first) + (3 - math.sqrt(5)) / 2 * math.cos(second)))


def turned(angle):
  return math.remainder(angle, 2 * math.pi)


def solveRun(places, tensions, first, last, closed):
  """The cubic pieces through places without a corner among them. First and last are directions or None; a closed run
  returns to its first place."""
  count = len(places)
  chords = [places[(index + 1) % count] - places[index] for index in range(count if closed else count - 1)]
  lengths = [abs(chord) for chord in chords]
  if min(lengths) < nothing:
    raise DrawingError("two knots of a line lie on the same place")
  headings = [math.atan2(chord.imag, chord.real) for chord in chords]
  pull = [1 / tension for tension in tensions]
  if not closed and count == 2 and first is None and last is None:
    return [(places[0], places[0] + chords[0] / 3, places[1] - chords[0] / 3, places[1])]
  turns = [turned(headings[index] - headings[index - 1]) if closed or 0 < index < count - 1 else 0.0
    for index in range(count)]
  matrix, right = numpy.zeros((count, count)), numpy.zeros(count)
  for index in range(count):
    if closed or 0 < index < count - 1:
      before, after = (index - 1) % count, (index + 1) % count
      incoming, outgoing = lengths[index - 1], lengths[index]
      square = pull[index] ** 2
      fromBefore, own = pull[before] / (square * incoming), (3 - pull[before]) / (square * incoming)
      ownAfter, fromAfter = (3 - pull[after]) / (square * outgoing), pull[after] / (square * outgoing)
      matrix[index, before] += fromBefore
      matrix[index, index] += own + ownAfter
      matrix[index, after] += fromAfter
      right[index] = -own * turns[index] - fromAfter * turns[after]
  if not closed:
    for index, near, direction, heading in ((0, 1, first, headings[0]), (count - 1, count - 2, last, headings[-1])):
      if direction is not None:
        matrix[index, index], right[index] = 1, turned(math.radians(direction) - heading)
      else:
        share = (pull[index] / pull[near]) ** 2
        matrix[index, index] = share * pull[index] + 3 - pull[near]
        matrix[index, near] = (3 - pull[index]) * share + pull[near]
        right[index] = -matrix[index, near] * turns[near] if index == 0 else 0
  leaving = numpy.linalg.solve(matrix, right)
  pieces = []
  for index, chord in enumerate(chords):
    after = (index + 1) % count
    out, into = leaving[index], -turns[after] - leaving[after]
    pieces.append((places[index], places[index] + chord * complex(math.cos(out), math.sin(out)) * velocity(out, into)
      * pull[index], places[after] - chord * complex(math.cos(into), -math.sin(into)) * velocity(into, out) * pull[after],
      places[after]))
  return pieces


def cubicPieces(knots, positions, closed):
  places = [complex(*position) for position in positions]
  count = len(places)
  if count < 2:
    raise DrawingError("a line runs through two knots or more")
  breaks = [index for index, knot in enumerate(knots) if knot.corner or knot.out is not None or knot.into is not None]
  if not closed:
    breaks = sorted({0, *breaks, count - 1})
  if not breaks:
    return solveRun(places, [knot.tension for knot in knots], None, None, True)
  pieces = []
  spans = list(zip(breaks, breaks[1:])) if not closed else list(zip(breaks, [*breaks[1:], breaks[0] + count]))
  for start, end in spans:
    indices = [index % count for index in range(start, end + 1)]
    pieces.append((start, solveRun([places[index] for index in indices], [knots[index].tension for index in indices],
      knots[indices[0]].out, knots[indices[-1]].into, False)))
  ordered = [piece for _, run in pieces for piece in run]
  offset = breaks[0] if closed else 0
  return ordered[-offset:] + ordered[:-offset] if offset else ordered


def lineThrough(knots, positions, closed, tolerance):
  return lineOf(tuple(knots), tuple((float(across), float(down)) for across, down in positions), closed, tolerance)


@functools.lru_cache(maxsize=linesRemembered)
def lineOf(knots, positions, closed, tolerance):
  """The line through knots at their positions, in points close enough together that it strays from the true curve by no
  more than the tolerance."""
  pieces = cubicPieces(knots, positions, closed)
  points, starts = [pieces[0][0]], [0]
  for first, second, third, fourth in pieces:
    bow = max(abs(first - 2 * second + third), abs(second - 2 * third + fourth))
    count = max(1, math.ceil(math.sqrt(0.75 * bow / tolerance)))
    for step in range(1, count + 1):
      share = step / count
      rest = 1 - share
      points.append(rest ** 3 * first + 3 * rest * rest * share * second + 3 * rest * share * share * third
        + share ** 3 * fourth)
    starts.append(len(points) - 1)
  line = Line([(point.real, point.imag) for point in points])
  line.spots = {knot.name: float(line.shares[starts[index]]) for index, knot in enumerate(knots) if knot.name}
  line.corners = tuple(starts[index] for index, knot in enumerate(knots) if knot.corner)
  return line


def steadyInterpolation(places, values, wanted):
  """Values between given ones without overshoot: the monotone cubic of Fritsch and Carlson."""
  places, values = numpy.asarray(places, float), numpy.asarray(values, float)
  if len(places) == 1:
    return numpy.full(len(wanted), values[0])
  steps = numpy.diff(places)
  slopes = numpy.diff(values) / steps
  tangents = numpy.zeros(len(places))
  tangents[0], tangents[-1] = slopes[0], slopes[-1]
  for index in range(1, len(places) - 1):
    before, after = slopes[index - 1], slopes[index]
    if before * after > 0:
      first, second = 2 * steps[index] + steps[index - 1], steps[index] + 2 * steps[index - 1]
      tangents[index] = (first + second) / (first / before + second / after)
  spans = numpy.clip(numpy.searchsorted(places, wanted, side="right") - 1, 0, len(steps) - 1)
  share = numpy.clip((wanted - places[spans]) / steps[spans], 0, 1)
  rest = 1 - share
  return (values[spans] * (1 + 2 * share) * rest ** 2 + values[spans + 1] * share ** 2 * (3 - 2 * share)
    + steps[spans] * share * rest * (tangents[spans] * rest - tangents[spans + 1] * share))
