"""A part at one setting of its controls, worked out into the shapes that are painted, in the order they are painted."""
import dataclasses
import math
import zlib

import numpy

from artwork import constructions
from artwork.curves import DrawingError, joined, lineThrough, parseKnot, parsePiece, parsePlace
from artwork.raster import mottleAt
from artwork.strokes import drawnStroke
from landscapes.outlines import edged, evenly, stepFor


@dataclasses.dataclass(frozen=True)
class Shape:
  """One mark, ready to paint: rings that hold it, areas it stays inside of, and areas cut out of it."""
  mark: str
  kind: str
  style: str
  rings: list
  inside: list
  outside: list
  opacity: float
  soft: float
  matrix: numpy.ndarray
  media: str = None
  palette: str = None
  columnPalette: str = None
  toward: str = None
  passed: float = 0
  columnToward: str = None
  columnPassed: float = 0

  def coloured(self, palette):
    return dataclasses.replace(self, palette=palette)

  def lit(self, palette):
    return dataclasses.replace(self, columnPalette=palette)

  def faded(self, opacity):
    return dataclasses.replace(self, opacity=self.opacity * opacity)

  def onItsColumnsWay(self, toward, passed):
    if self.kind == "paint":
      raise DrawingError(f"the mark {self.mark} is a picture: only what is drawn passes toward {toward} with its column")
    return dataclasses.replace(self, columnToward=toward, columnPassed=passed)


def placing(at, scale, stretch, turn, flip):
  """The matrix of a placed thing: flipped, then stretched along its own height, scaled, turned and moved."""
  cosine, sine = math.cos(math.radians(turn)) * scale, math.sin(math.radians(turn)) * scale
  across = -1 if flip else 1
  return numpy.array([[cosine * across, -sine * stretch, at[0]], [sine * across, cosine * stretch, at[1]]])


def combined(outer, inner):
  return numpy.array([[*(outer[row, :2] @ inner[:, :2]), float(outer[row, :2] @ inner[:, 2] + outer[row, 2])]
    for row in (0, 1)])


def moved(matrix, points):
  return points @ matrix[:, :2].T + matrix[:, 2]


def scaleOf(matrix):
  return math.sqrt(abs(float(numpy.linalg.det(matrix[:, :2]))))


straying = 0.55
upright = numpy.array([[1.0, 0, 0], [0, 1.0, 0]])


def settingsOf(library, partName, poses, settings):
  """Every control of a part at its value: at rest, then by each pose in turn, then as set."""
  part = library.part(partName)
  values = {name: control.rest for name, control in part.controls.items()}
  for poseName in poses:
    pose = library.pose(poseName)
    if pose.part != partName:
      raise DrawingError(f"the pose {poseName} is one of the part {pose.part}, not of {partName}")
    values.update(checkedSettings(partName, part, pose.set, f"the pose {poseName}"))
  values.update(checkedSettings(partName, part, settings, "the setting"))
  return values


def swapsOf(library, poses):
  swaps = {}
  for name in poses:
    swaps.update(library.pose(name).swap)
  return swaps


def strayOf(name, index, tracing):
  """How far a hand that draws a line again lands beside its knot."""
  seed = sum((place + 1) * ord(letter) for place, letter in enumerate(name)) + 613 * tracing
  return numpy.array([mottleAt(index * 1.37 + 0.31, 0.5, seed), mottleAt(index * 1.37 + 0.31, 7.5, seed)]) * straying


def checkedSettings(partName, part, settings, what):
  for name, value in settings.items():
    if name not in part.controls:
      raise DrawingError(f"{what} names the control {name}, and {partName} has {', '.join(part.controls) or 'none'}")
    control = part.controls[name]
    if not control.least <= value <= control.most:
      raise DrawingError(f"{what} puts {partName}'s control {name} at {value:g}, outside {control.least:g} to "
        f"{control.most:g}")
  return settings


class Evaluation:
  def __init__(self, library, partName, settings, tolerance, swaps=None, tracing=0):
    self.library, self.partName, self.part = library, partName, library.part(partName)
    self.swaps, self.tracing = swaps or {}, tracing
    self.settings, self.tolerance = settings, tolerance
    self.lines, self.landmarks, self.working = {}, {}, []
    self.driven = {}
    for name, control in self.part.controls.items():
      for share, key in self.keysAt(control, settings[name]):
        for address, value in key.items():
          self.driven.setdefault(address, []).append((share, value))

  def keysAt(self, control, value):
    """The keys on both sides of a control's value, each with its share."""
    stands = sorted({control.rest: {}, **{float(at): key for at, key in control.keys.items()}}.items())
    if len(stands) == 1 or value == control.rest:
      return []
    places = [at for at, _ in stands]
    after = min(max(sum(1 for at in places if at < value), 1), len(places) - 1)
    share = min(max((value - places[after - 1]) / (places[after] - places[after - 1]), 0), 1)
    return [(part, key) for part, key in ((1 - share, stands[after - 1][1]), (share, stands[after][1])) if part and key]

  def number(self, address, base):
    return base + sum(share * (value - base) for share, value in self.driven.get(address, ()))

  def profile(self, address, base):
    """Pairs of a share of the length and a value; every key of a profile has as many pairs."""
    base = numpy.asarray(base, float)
    changed = base.copy()
    for share, value in self.driven.get(address, ()):
      if len(value) != len(base):
        raise DrawingError(f"{self.partName}.{address} has {len(base)} pairs, and a control's key gives it {len(value)}")
      changed += share * (numpy.asarray(value, float) - base)
    return changed

  def once(self, kind, name, work):
    """Works out one named thing, which may ask for others, and says so when it comes to need itself."""
    if (kind, name) in self.working:
      raise DrawingError(f"in {self.partName}, {' needs '.join(step for _, step in self.working)} needs {name}: a thing "
        "cannot be placed by itself")
    self.working.append((kind, name))
    try:
      return work()
    finally:
      self.working.pop()

  def resolve(self, place):
    if place.point is not None:
      return self.landmark(place.point) + place.offset
    if place.line is not None:
      return self.line(place.line).at(place.along) + place.offset
    return numpy.array(place.offset)

  def place(self, address, text):
    base = self.resolve(parsePlace(text))
    return base + sum(share * (self.resolve(parsePlace(value)) - base) for share, value in self.driven.get(address, ()))

  def landmark(self, name):
    if name not in self.landmarks:
      self.landmarks[name] = self.once("point", name, lambda: self.foundLandmark(name))
    return self.landmarks[name]

  def foundLandmark(self, name):
    if name in self.part.points:
      return self.place(f"points.{name}", self.part.points[name])
    owner, dot, own = name.partition(".")
    if dot and owner in self.part.constructions:
      landmarks = self.constructed(owner)[1]
      if own in landmarks:
        return numpy.asarray(landmarks[own], float)
    for mark in self.part.marks:
      if dot and mark.id == owner and mark.kind == "part":
        child, matrix = self.child(mark)
        return moved(matrix, child.landmark(own))
    raise DrawingError(f"{self.partName} has no point named {name}")

  def line(self, name):
    if name not in self.lines:
      self.lines[name] = self.once("line", name, lambda: self.foundLine(name))
    return self.lines[name]

  def foundLine(self, name):
    if name in self.part.paths:
      return self.pathLine(name, self.part.paths[name])
    owner, _, own = name.partition(".")
    if owner in self.part.constructions:
      lines = self.constructed(owner)[0]
      if own in lines:
        return lines[own]
      raise DrawingError(f"{self.partName}'s construction {owner} has the lines "
        f"{', '.join(f'{owner}.{line}' if line else owner for line in lines)}, not {name}")
    raise DrawingError(f"{self.partName} has no line named {name}")

  def pathLine(self, name, path):
    knots = [parseKnot(text) for text in path.knots]
    if path.tension != 1:
      knots = [dataclasses.replace(knot, tension=knot.tension * path.tension) for knot in knots]
    base = [self.resolve(knot.place) for knot in knots]
    places = [place.copy() for place in base]
    whole = f"paths.{name}.knots"
    for share, value in self.driven.get(whole, ()):
      if len(value) != len(knots):
        raise DrawingError(f"{self.partName}.{whole} has {len(knots)} knots, and a control's key gives it {len(value)}")
      for index, text in enumerate(value):
        places[index] += share * (self.resolve(parseKnot(text).place) - base[index])
    for index, knot in enumerate(knots):
      for address in (f"{whole}.{index}", f"{whole}.{knot.name}"):
        for share, value in self.driven.get(address, ()):
          places[index] += share * (self.resolve(parseKnot(value).place) - base[index])
    if self.tracing:
      places = [place + strayOf(name, index, self.tracing) if knot.place.line is None else place for index, (place, knot) in
        enumerate(zip(places, knots))]
    try:
      return lineThrough(knots, places, path.closed, self.tolerance)
    except DrawingError as error:
      raise DrawingError(f"{self.partName}'s path {name}: {error}") from error

  def piece(self, text):
    piece = parsePiece(text)
    line = self.line(piece.line)
    if piece.first is not None:
      try:
        line = line.cut(piece.first, piece.last)
      except DrawingError as error:
        raise DrawingError(f"{self.partName}'s {text}: {error}") from error
    return line.reversed() if piece.back else line

  def pieces(self, texts, closed=False):
    lines = tuple(self.piece(text) for text in texts)
    return joined(lines, closed) if len(lines) > 1 or closed else lines[0]

  def constructed(self, name):
    return self.once("construction", name, lambda: self.build(name, self.part.constructions[name]))

  def build(self, name, made):
    address = f"constructions.{name}"
    numbers = {field: self.number(f"{address}.{field}", value) for field, value in made
      if isinstance(value, (int, float))}
    try:
      if made.kind == "ellipse":
        return constructions.ellipse(self.place(f"{address}.at", made.at), **numbers, tolerance=self.tolerance)
      if made.kind == "blade":
        return constructions.blade(self.place(f"{address}.at", made.at), **numbers, tolerance=self.tolerance)
      if made.kind == "band":
        return constructions.band(self.piece(made.along), self.profile(f"{address}.widths", made.widths))
      if made.kind == "beside":
        return constructions.beside(self.piece(made.along), self.profile(f"{address}.by", made.by))
      return constructions.between(self.piece(made.first), self.piece(made.second),
        self.profile(f"{address}.share", made.share))
    except DrawingError as error:
      raise DrawingError(f"{self.partName}'s construction {name}: {error}") from error

  def child(self, mark):
    address = f"marks.{mark.id}"
    turn, scale, stretch = (self.number(f"{address}.{field}", getattr(mark, field)) for field in ("turn", "scale",
      "stretch"))
    if mark.rides:
      stand = parsePlace(mark.at)
      if stand.line is None:
        raise DrawingError(f"{self.partName}'s mark {mark.id} rides, and stands on no line but at {mark.at}")
      turn += self.line(stand.line).headingAt(stand.along)
    matrix = placing(self.place(f"{address}.at", mark.at), scale, stretch, turn, mark.flip)
    name = self.swaps.get(mark.id, mark.part)
    controls = self.library.part(name).controls
    # A drawing swapped in takes over what it has a control for; the rest was about the drawing it stands in for.
    settings = settingsOf(self.library, name, mark.poses if name == mark.part else [], mark.set if name == mark.part else
      {control: value for control, value in mark.set.items() if control in controls})
    for control in settings:
      # Several keys may together drive a control past its ends, where it stops.
      settings[control] = self.number(f"{address}.set.{control}", settings[control])
      settings[control] = min(max(settings[control], controls[control].least), controls[control].most)
    deeper = {path.removeprefix(f"{mark.id}."): part for path, part in self.swaps.items() if path.startswith(f"{mark.id}.")}
    if deeper and name != mark.part:
      raise DrawingError(f"{self.partName}'s mark {mark.id} is swapped for {name}, and {', '.join(sorted(deeper))} is swapped within "
        f"{mark.part}, which it no longer shows")
    swaps = {**swapsOf(self.library, mark.poses), **mark.swap, **deeper} if name == mark.part else {}
    return Evaluation(self.library, name, settings, self.tolerance / scale, swaps, self.tracing), matrix

  def check(self):
    """Works out every mark, shown or not, and then every value that a key of a control gives."""
    marks = {mark.id: mark for mark in self.part.marks}
    if len(marks) != len(self.part.marks):
      raise DrawingError(f"{self.partName} has two marks of one id: "
        f"{', '.join(sorted({mark.id for mark in self.part.marks if [other.id for other in self.part.marks].count(mark.id) > 1}))}")
    self.shapes(every=True)
    for name, control in self.part.controls.items():
      for key in control.keys.values():
        for address, value in key.items():
          self.checkKey(address, value)

  def checkKey(self, address, value):
    kind, _, rest = address.partition(".")
    thing, _, field = rest.partition(".")
    if kind == "points" or field == "at":
      self.resolve(parsePlace(value))
    elif kind == "paths" and field == "knots":
      if len(value) != len(self.part.paths[thing].knots):
        raise DrawingError(f"{self.partName}.{address} has {len(self.part.paths[thing].knots)} knots, and a control's key "
          f"gives it {len(value)}")
      for knot in value:
        self.resolve(parseKnot(knot).place)
    elif kind == "paths":
      self.resolve(parseKnot(value).place)
    elif isinstance(value, list):
      base = getattr(self.part.constructions[thing] if kind == "constructions" else next(mark for mark in self.part.marks
        if mark.id == thing), field)
      if len(value) != len(base):
        raise DrawingError(f"{self.partName}.{address} has {len(base)} pairs, and a control's key gives it {len(value)}")
    elif isinstance(value, bool) or not isinstance(value, (int, float)):
      raise DrawingError(f"{self.partName}.{address} is a number, and a control's key gives it {value!r}")

  def shows(self, mark):
    for name, (first, last) in mark.when.items():
      if name not in self.settings:
        raise DrawingError(f"{self.partName}'s mark {mark.id} shows by the control {name}, which is not there")
      value = self.settings[name]
      if not (first <= value < last or value == last == self.part.controls[name].most):
        return False
    return True

  def rings(self, mark, matrix=upright):
    address = f"marks.{mark.id}"
    if mark.kind == "stroke":
      line = self.pieces(mark.along, mark.closed)
      widths = self.profile(f"{address}.widths", mark.widths)
      return drawnStroke(line, tuple(map(tuple, widths.tolist())), self.number(f"{address}.weight", mark.weight),
        self.library.pen(mark.pen) if mark.pen else None, sum(map(ord, mark.id)) + 977 * self.tracing, tuple(matrix[:, :2].ravel().tolist())
        if mark.pen else None, self.tolerance)
    if mark.kind == "fill":
      points = self.pieces(mark.within).points
      if mark.edge is None:
        return [points]
      random = numpy.random.default_rng(zlib.crc32(f"{self.partName}.{mark.id}".encode()))
      return [edged(evenly(points, stepFor(mark.edge, 4), True), mark.edge, random)]
    raise DrawingError(f"{self.partName}'s mark {mark.id} is a {mark.kind}, and only strokes and fills hold others "
      "inside them")

  def shapes(self, matrix=upright, prefix="", inside=(), every=False):
    marks = {mark.id: mark for mark in self.part.marks}
    shapes = []
    for mark in self.part.marks:
      if not (self.shows(mark) or every):
        continue
      address = f"marks.{mark.id}"
      own = combined(matrix, placing(mark.shift, 1, 1, 0, False))
      held = list(inside)
      for other in mark.clip:
        if other not in marks:
          raise DrawingError(f"{self.partName}'s mark {mark.id} stays inside {other}, which is not there")
        held.append([moved(matrix, ring) for ring in self.rings(marks[other])])
      if mark.kind == "part":
        child, placed = self.child(mark)
        under = child.shapes(combined(own, placed), f"{prefix}{mark.id}/", held)
        opacity = self.number(f"{address}.opacity", mark.opacity)
        if mark.palette:
          under = [shape if shape.palette else shape.coloured(mark.palette) for shape in under]
        shapes += under if opacity == 1 else [shape.faded(opacity) for shape in under]
        continue
      if mark.kind == "paint":
        placed = placing(self.place(f"{address}.at", mark.at), mark.unitsPerPixel, 1, mark.turn, False)
        width, height = self.library.mediaSize(mark.media)
        across, down = width / 2, height / 2
        corners = numpy.array([[-across, -down], [across, -down], [across, down], [-across, down]])
        own = combined(own, placed)
        shapes.append(Shape(prefix + mark.id, mark.kind, None, [moved(own, corners)], held, [], self.number(
          f"{address}.opacity", mark.opacity), self.number(f"{address}.soft", mark.soft) / mark.unitsPerPixel, combined(own, numpy.array([[1.0, 0, -across], [0, 1.0,
          -down]])), mark.media))
        continue
      if mark.style is None:
        continue
      cuts = [[moved(own, self.pieces(hole).points)] for hole in mark.holes] if mark.kind == "fill" else []
      shapes.append(Shape(prefix + mark.id, mark.kind, mark.style, [moved(own, ring) for ring in self.rings(mark, own)],
        held, cuts, self.number(f"{address}.opacity", mark.opacity), self.number(f"{address}.soft", mark.soft)
        * scaleOf(matrix), own, toward=mark.toward, passed=self.passed(address, mark)))
    return shapes

  def passed(self, address, mark):
    if mark.toward is None:
      return 0
    passed = self.number(f"{address}.passed", mark.passed)
    if not -1e-9 <= passed <= 1 + 1e-9:
      raise DrawingError(f"{self.partName}'s mark {mark.id} has passed {passed:g} of the way to {mark.toward}, which is "
        "from 0 to 1")
    return min(max(passed, 0), 1)


def placedAt(library, partName, path):
  """The part that lies at a path of marks and None, or the part where the path ends and the mark it does not place."""
  for mark in path.split("."):
    placed = {placed.id: placed.part for placed in library.part(partName).marks if placed.kind == "part"}
    if mark not in placed:
      return partName, mark
    partName = placed[mark]
  return partName, None


def checkSwaps(library, partName, swaps):
  for path, name in swaps.items():
    within, missing = placedAt(library, partName, path)
    if missing:
      placed = sorted(mark.id for mark in library.part(within).marks if mark.kind == "part")
      raise DrawingError(f"{within} places no part as {missing} to swap; it places {', '.join(placed) or 'none'}")
    library.part(name)


def evaluated(library, partName, poses, settings, tolerance, swaps=None, tracing=0):
  swaps = {**swapsOf(library, poses), **(swaps or {})}
  checkSwaps(library, partName, swaps)
  return Evaluation(library, partName, settingsOf(library, partName, poses, settings), tolerance, swaps, tracing)
