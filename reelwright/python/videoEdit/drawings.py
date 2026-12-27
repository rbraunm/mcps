"""Drawings: a shot whose picture is shapes, drawn anew by the engine at whatever size it is shown (vectorPaths.py), and
transparent everywhere else. A drawing is a list of shapes, each laid over the ones before it.

A shape is a path through points of the timeline's frame, or a rectangle, an ellipse, a star, a polygon of its sides. Its
values are keyframed like any other (setKeyframe with sun.x, sun being the shape's name): x and y, by which it is moved
(for the named kinds the place of its middle); scale and rotation about its middle; opacity; strokeWidth; and trimStart and
trimEnd, the share of its line that is drawn, so that a line draws itself. fill and stroke are colours or null, fillTo a
second colour the fill goes over into, down the shape, at gradientAngle, or outwards from its middle. A point of a path has
a width of its own, a factor of strokeWidth, and taper lets the line run out at its start, its end or both. inside names
another shape of the drawing, whose inside alone shows it; a shape neither filled nor stroked is there for that."""
import math
import re
from typing import Self

import numpy
from pydantic import model_validator

from videoEdit import keyframes, vectorPaths
from videoEdit.exactTime import ExactRatio, formatTime
from videoEdit.keyframes import Animated, levelsOf
from videoEdit.projectFiles import ProjectError
from videoEdit.strictModel import StrictModel

shapeKinds = ("path", "rectangle", "ellipse", "star", "polygon")
tapers, gradients = ("none", "start", "end", "both"), ("none", "linear", "radial")
colourText = re.compile(r"\A#[0-9A-Fa-f]{6}\Z")
shapeName = re.compile(r"\A[A-Za-z][A-Za-z0-9]{0,39}\Z")
# What each value is when nothing states it, and its lowest and highest.
shapeValues = {"x": (0, -65536, 65536), "y": (0, -65536, 65536), "width": (100, 0, 65536), "height": (100, 0, 65536),
  "corner": (0, 0, 65536), "scale": (1, 0, 64), "rotation": (0, -3600000, 3600000), "opacity": (1, 0, 1), "strokeWidth": (0, 0, 4096),
  "trimStart": (0, 0, 1), "trimEnd": (1, 0, 1), "gradientAngle": (90, -3600000, 3600000)}
mostShapes, mostPoints = 400, 4000


class ShapePoint(StrictModel):
  x: Animated
  y: Animated
  width: ExactRatio


class Shape(StrictModel):
  name: str
  kind: str
  points: list[ShapePoint] | None
  closed: bool
  curved: bool
  sides: int | None
  fill: str | None
  fillTo: str | None
  gradient: str
  stroke: str | None
  taper: str
  inside: str | None
  values: dict[str, Animated]

  def value(self, name):
    if name in self.values:
      return self.values[name]
    place, axis = pointOf(self, name)
    return getattr(self.points[place], axis)

  def setValue(self, name, value):
    if name in self.values:
      self.values[name] = value
    else:
      place, axis = pointOf(self, name)
      setattr(self.points[place], axis, value)

  @property
  def valueNames(self):
    return (*self.values, *(f"{axis}{place}" for place, point in enumerate(self.points or (), 1) for axis in "xy"
      if keyframes.isKeyed(getattr(point, axis)) or keyframes.isDriven(getattr(point, axis))))

  @model_validator(mode="after")
  def partsBelongToItsKind(self) -> Self:
    if not shapeName.match(self.name):
      raise ValueError(f"a shape's name is a letter and up to 39 letters and digits, got {self.name[:60]!r}")
    what = f"the shape {self.name}"
    if self.kind not in shapeKinds or self.taper not in tapers or self.gradient not in gradients:
      raise ValueError(f"{what} is one of {list(shapeKinds)}, tapered {list(tapers)}, with a gradient {list(gradients)}, got "
        f"{self.kind[:30]!r}, {self.taper[:30]!r} and {self.gradient[:30]!r}")
    if (self.points is not None) != (self.kind == "path") or (self.points is not None and not 2 <= len(self.points) <= mostPoints):
      raise ValueError(f"{what}: a path has 2 to {mostPoints} points, and no other kind has any")
    if (self.sides is not None) != (self.kind in ("star", "polygon")) or (self.sides is not None and not 3 <= self.sides <= 200):
      raise ValueError(f"{what}: a star and a polygon have 3 to 200 sides, and no other kind has any")
    if any(colour is not None and not colourText.match(colour) for colour in (self.fill, self.fillTo, self.stroke)):
      raise ValueError(f"{what}: a colour is #RRGGBB, got {[self.fill, self.fillTo, self.stroke]}")
    if (self.fillTo is not None) != (self.gradient != "none"):
      raise ValueError(f"{what}: a gradient goes from fill to fillTo, and only a gradient has fillTo")
    if set(self.values) != set(shapeValues):
      raise ValueError(f"{what} has the values {list(shapeValues)}, got {list(self.values)[:20]}")
    for name, (_, low, high) in shapeValues.items():
      if any(not low <= level <= high for level in levelsOf(self.values[name])):
        raise ValueError(f"{what}: {name} is from {low} to {high}, got {[formatTime(level) for level in levelsOf(self.values[name])][:8]}")
    if any(not 0 <= point.width <= 64 for point in self.points or ()):
      raise ValueError(f"{what}: a point's width is a factor from 0 to 64")
    return self


def pointOf(shape, name):
  found = re.match(r"\A([xy])([1-9][0-9]{0,3})\Z", name) if isinstance(name, str) else None
  if found is None or shape.points is None or int(found.group(2)) > len(shape.points):
    raise ProjectError(f"the values of the shape {shape.name} are {list(shape.values)}"
      + (f" and x1, y1 to x{len(shape.points)}, y{len(shape.points)}" if shape.points else "") + f", got {name!r:.60}")
  return int(found.group(2)) - 1, found.group(1)


class Drawing(StrictModel):
  shapes: list[Shape]

  @property
  def valueNames(self):
    return tuple(f"{shape.name}.{name}" for shape in self.shapes for name in shape.valueNames)

  def shape(self, name):
    found = [shape for shape in self.shapes if shape.name == name]
    if not found:
      raise ProjectError(f"the drawing has no shape named {name!r:.60}; it has {[shape.name for shape in self.shapes]}")
    return found[0]

  def value(self, name):
    shape, _, own = name.partition(".")
    return self.shape(shape).value(own)

  def setValue(self, name, value):
    shape, _, own = name.partition(".")
    self.shape(shape).setValue(own, value)

  @model_validator(mode="after")
  def namesAreUsedOnce(self) -> Self:
    names = [shape.name for shape in self.shapes]
    if not 1 <= len(names) <= mostShapes or len(set(names)) != len(names):
      raise ValueError(f"a drawing has 1 to {mostShapes} shapes, each of a name of its own, got {names[:40]}")
    for shape in self.shapes:
      if shape.inside is not None and (shape.inside not in names or shape.inside == shape.name):
        raise ValueError(f"the shape {shape.name} shows inside {shape.inside[:60]!r}, and the other shapes are {names[:40]}")
    return self


def shaped(name, kind, points=None, closed=False, curved=False, sides=None, fill=None, fillTo=None, gradient="none", stroke=None,
    taper="none", inside=None, **values):
  """A shape with what is given and what is usual for the rest; points are [x, y] or [x, y, width]."""
  strays = [value for value in values if value not in shapeValues]
  if strays:
    raise ProjectError(f"a shape takes {list(shapeValues)}, got {strays}")
  if fillTo is not None and gradient == "none":
    gradient = "linear"
  given = {**{value: usual for value, (usual, _, _) in shapeValues.items()}, **({"strokeWidth": 4} if stroke else {}), **values}
  return Shape(name=name, kind=kind, points=None if points is None else [ShapePoint(x=ratio(point[0]), y=ratio(point[1]),
    width=ratio(point[2]) if len(point) > 2 else ratio(1)) for point in points], closed=closed, curved=curved, sides=sides, fill=fill,
    fillTo=fillTo, gradient=gradient, stroke=stroke, taper=taper, inside=inside, values={value: ratio(number)
    for value, number in given.items()})


def ratio(number):
  from fractions import Fraction
  return Fraction(str(number)) if isinstance(number, (int, float)) else number


def colourOf(text):
  return tuple(int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)) + (1.0,)


def outlineOf(shape, on):
  """(the points [x, y, width factor] of a shape about its own middle, whether it is closed, how far the middle is moved)."""
  if shape.kind == "path":
    points = numpy.array([[on(point.x), on(point.y), float(point.width)] for point in shape.points])
    if shape.curved:
      points = vectorPaths.through(points, shape.closed)
      points[:, 2] = numpy.maximum(points[:, 2], 0)
    middle = (points[:, :2].min(axis=0) + points[:, :2].max(axis=0)) / 2
    points[:, :2] -= middle
    return points, shape.closed, middle
  wide, high = on(shape.values["width"]) / 2, on(shape.values["height"]) / 2
  if shape.kind == "rectangle":
    corner = min(on(shape.values["corner"]), wide, high)
    if corner <= 0:
      points = numpy.array([[-wide, -high], [wide, -high], [wide, high], [-wide, high]])
    else:
      turn = numpy.linspace(0, math.pi / 2, 12)
      quarter = numpy.stack([numpy.cos(turn), numpy.sin(turn)], axis=1) * corner
      points = numpy.concatenate([numpy.stack([c * quarter[:, 0] - s * quarter[:, 1], s * quarter[:, 0] + c * quarter[:, 1]], axis=1)
        + [x * (wide - corner), y * (high - corner)] for c, s, x, y in ((1, 0, 1, 1), (0, 1, -1, 1), (-1, 0, -1, -1), (0, -1, 1, -1))])
  else:
    count = {"ellipse": 120, "star": 2 * (shape.sides or 0), "polygon": shape.sides}[shape.kind]
    turn = numpy.arange(count) * 2 * math.pi / count - math.pi / 2
    far = numpy.where(numpy.arange(count) % 2, 0.42, 1.0) if shape.kind == "star" else 1.0
    points = numpy.stack([numpy.cos(turn) * wide * far, numpy.sin(turn) * high * far], axis=1)
  return numpy.concatenate([points, numpy.ones((len(points), 1))], axis=1), True, numpy.zeros(2)


def trimmed(points, start, end):
  """The part of a line of points between two shares of its length."""
  steps = numpy.hypot(*numpy.diff(points[:, :2], axis=0).T)
  along = numpy.concatenate([[0], numpy.cumsum(steps)])
  if along[-1] == 0 or end <= start:
    return points[:0]
  along /= along[-1]
  at = numpy.concatenate([[start], along[(along > start) & (along < end)], [end]])
  return numpy.stack([numpy.interp(at, along, points[:, column]) for column in range(points.shape[1])], axis=1)


def framesOf(drawing, frames, perPixel, corner=(0, 0)):
  """The shapes of a drawing on frames its keyframes count, or on one for all of them where nothing changes."""
  if not any(keyframes.isKeyed(value) or keyframes.isDriven(value) for value in map(drawing.value, drawing.valueNames)):
    frames = frames[:1]
  return [shapesOn(drawing, frame, perPixel, corner) for frame in frames]


def shapesOn(drawing, frame, perPixel, corner=(0, 0)):
  """The shapes of a drawing on a frame its keyframes count, for vectorPaths.drawn: in a picture whose pixel is a perPixel-th
  of the timeline's frame's and whose top left lies at a corner, in its own pixels."""
  on = lambda value: float(keyframes.valueAt(value, frame))
  made, clips, waiting = [], {}, []
  move = lambda points, matrix, place: numpy.concatenate([points[:, :2] @ matrix.T + place, points[:, 2:]], axis=1)
  for shape in drawing.shapes:
    points, closed, middle = outlineOf(shape, on)
    turn, scale = math.radians(on(shape.values["rotation"])), on(shape.values["scale"]) * perPixel
    matrix = scale * numpy.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]])
    place = (middle + [on(shape.values["x"]), on(shape.values["y"])]) * perPixel - numpy.array(corner, dtype=float)
    laid, opacity = move(points, matrix, place), on(shape.values["opacity"])
    clips[shape.name] = len(made)
    if shape.fill is not None or shape.stroke is None:
      second, along = None, None
      if shape.gradient != "none":
        low, high = laid[:, :2].min(axis=0), laid[:, :2].max(axis=0)
        if shape.gradient == "linear":
          angle = math.radians(on(shape.values["gradientAngle"])) + turn
          way = numpy.array([math.cos(angle), math.sin(angle)])
          reach = (laid[:, :2] - place) @ way
          along = (*(place + way * reach.min()), *(place + way * reach.max()))
        else:
          along = (*((low + high) / 2), *(high if shape.kind != "ellipse" else ((low + high) / 2 + [(high - low).max() / 2, 0])))
        second = colourOf(shape.fillTo)
      made.append(vectorPaths.Shape(vectorPaths.filled, [laid[:, :2]], colourOf(shape.fill or "#FFFFFF"), opacity if shape.fill else 0.0,
        second, along, shape.gradient == "radial"))
      waiting.append((len(made) - 1, shape.inside))
    width = on(shape.values["strokeWidth"]) * scale / 2
    if shape.stroke is not None and width > 0:
      line = numpy.concatenate([laid, laid[:1]]) if closed else laid
      line = trimmed(line, on(shape.values["trimStart"]), on(shape.values["trimEnd"]))
      if len(line):
        share = numpy.linspace(0, 1, len(line))
        run = numpy.minimum(1, share * 2.5) if shape.taper == "start" else numpy.minimum(1, (1 - share) * 2.5) if shape.taper == "end" else (
          numpy.sin(math.pi * share) ** 0.7 if shape.taper == "both" else 1.0)
        line[:, 2] *= width * run
        made.append(vectorPaths.Shape(vectorPaths.line, [line], colourOf(shape.stroke), opacity))
        waiting.append((len(made) - 1, shape.inside))
  for place, inside in waiting:
    made[place].clip = None if inside is None else clips[inside]
  return made
