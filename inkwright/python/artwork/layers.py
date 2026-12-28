"""Drawing in one go: layers written as lines of knots, read straight off a picture, and the field that sways them."""
import math
from typing import Annotated, Literal

import numpy
from pydantic import Field

from artwork import models
from artwork.curves import DrawingError, parseKnot, withPlace
from artwork.pictures import labelRows


class Layer(models.Strict):
  """A path and the mark that paints it. fill names the style of a closed shape; line is a stroke's width, tapered to
  its ends, or its profile. A fill with a line gets that line round it, in ink or the style of outline."""
  id: models.Name
  knots: str
  fill: models.Name | None = None
  line: models.NotNegative | models.Profile | None = None
  style: models.Name = "ink"
  pen: models.Name | None = None
  closed: bool = False
  soft: models.NotNegative = 0
  opacity: models.Share = 1
  clip: list[models.Name] = []
  tension: Annotated[float, Field(ge=1, le=20)] = 1


Window = tuple[models.Finite, models.Finite, models.Size]


class Draw(models.Strict):
  """Draws a part from layers, painted in their order: knots are "x,y x,y ..." as a path has them. A layer whose id the
  part has is drawn anew where it lies; the others go last, or before a mark; anew empties the part first. seen is
  [left, top, pixelsPerUnit] of a picture of one column whose pixels the knots were read from; without it they are
  units. A shape read in several enlarged pictures has seen as their windows by name, {"a": [left, top, pixelsPerUnit],
  ...}, and among its knots the word @a before those read in that one. A knot where the line turns by more than
  corners degrees is a corner."""
  do: Literal["draw"]
  at: models.Name
  layers: Annotated[list[Layer], Field(min_length=1)]
  about: str | None = None
  anew: bool = False
  before: models.Name | None = None
  seen: Window | Annotated[dict[models.Name, Window], Field(min_length=1)] | None = None
  corners: Annotated[float, Field(gt=0, le=180)] = 75


class Sway(models.Strict):
  """Gives a part controls that move all its paths as one field, for wind in hair or cloth: at 1 what lies further than
  still from about goes by the units given, the more the further out, in full at still plus over; from -1.5 to 1.5.
  Parts placed in it that have a control of that name go along."""
  do: Literal["sway"]
  at: models.Name
  controls: Annotated[dict[models.Name, tuple[models.Finite, models.Finite]], Field(min_length=1)]
  about: tuple[models.Finite, models.Finite] = (0, 0)
  still: models.NotNegative = 0
  over: models.Size = 100
  paths: list[models.Name] | None = None


class Lock(models.Strict):
  """One lock: from its root to its tip in an arc that lies bend units off the straight way, clockwise above 0, and width broad at its root. style is its own
  colour; without one it is the dark alone."""
  id: models.Name
  root: tuple[models.Finite, models.Finite]
  tip: tuple[models.Finite, models.Finite]
  bend: models.Finite = 0
  width: models.Size
  style: models.Name | None = None


class Locks(models.Strict):
  """Draws hair or torn cloth as locks, painted in their order so that each lies on the one before: a lock is a tongue from its root to its tip, and its dark lies
  under it as a wedge, the same tongue from a root moved by under. Each is a blade of the part under its own name, its dark <id>Under, and can be changed like
  any other. wind names controls and how far the tip of the longest lock goes with each at 1, the shorter ones less by their length; the roots stay. A lock the
  part has is drawn anew where it lies; the others go last, or before a mark."""
  do: Literal["locks"]
  at: models.Name
  locks: Annotated[list[Lock], Field(min_length=1)]
  dark: models.Name = "ink"
  under: tuple[models.Finite, models.Finite] = (4, 13)
  wind: dict[models.Name, tuple[models.Finite, models.Finite]] = {}
  before: models.Name | None = None


def written(place):
  return f"{round(float(place[0]), 2) + 0:g},{round(float(place[1]), 2) + 0:g}"


def unitsOf(text, seen):
  """A knot's text with its pixels made units; one that stands on a landmark or a line stays."""
  place = parseKnot(text).place
  if place.point is not None or place.line is not None:
    return text
  left, top, scale = seen
  return withPlace(text, written((left + place.offset[0] / scale, top + (place.offset[1] - labelRows) / scale)))


def knotsRead(layer, seen):
  """A layer's knots in units: as written without seen, each scaled back from its window with it."""
  knots = layer.knots.split()
  if not isinstance(seen, dict):
    named = [text for text in knots if text.startswith("@")]
    if named:
      raise DrawingError(f"the layer {layer.id} names the window {named[0][1:]}, and seen holds no windows by name")
    return [unitsOf(text, seen) for text in knots] if seen else knots
  read, window = [], None
  for text in knots:
    if text.startswith("@"):
      if text[1:] not in seen:
        raise DrawingError(f"the layer {layer.id} names the window {text[1:]}; seen has {', '.join(seen)}")
      window = seen[text[1:]]
    elif window is None:
      raise DrawingError(f"the layer {layer.id} says before its first knot in which window of seen it was read: @{next(iter(seen))}")
    else:
      read.append(unitsOf(text, window))
  return read


def cornered(knots, closed, corners):
  parsed = [parseKnot(text) for text in knots]
  free = all(knot.place.point is None and knot.place.line is None for knot in parsed)
  if not free:
    return knots
  places = [numpy.array(knot.place.offset, float) for knot in parsed]
  result = []
  for index, (text, knot) in enumerate(zip(knots, parsed)):
    if not knot.corner and (closed or 0 < index < len(knots) - 1):
      into, out = places[index] - places[index - 1], places[(index + 1) % len(places)] - places[index]
      turn = abs((math.degrees(math.atan2(out[1], out[0]) - math.atan2(into[1], into[0])) + 180) % 360 - 180)
      if turn > corners and not set(text) & set("<>~"):
        text += "!"
    result.append(text)
  return result


def marksOf(layer):
  shared = {"soft": layer.soft, "opacity": layer.opacity, "clip": layer.clip}
  widths = [[0, 0.1 * layer.line], [0.5, layer.line], [1, 0.1 * layer.line]] if isinstance(layer.line, float) else \
    layer.line
  if layer.fill is None and layer.line is None:
    raise DrawingError(f"the layer {layer.id} is neither a fill nor a line")
  marks = []
  if layer.fill is not None:
    marks.append({"id": layer.id, "kind": "fill", "within": [layer.id], "style": layer.fill, **shared})
  if layer.line is not None:
    even = [[0, layer.line], [1, layer.line]] if layer.fill is not None and isinstance(layer.line, float) else widths
    marks.append({"id": f"{layer.id}Edge" if layer.fill is not None else layer.id, "kind": "stroke", "along": [layer.id],
      "widths": even, "style": layer.style, "pen": layer.pen, "closed": layer.closed or layer.fill is not None, **shared})
  return marks


def drawnOn(part, change):
  """The part, as its file holds it, with the layers drawn, and what was lost by it."""
  lost = []
  if change.about is not None:
    part["about"] = change.about
  if change.anew:
    part.update(controls={}, points={}, paths={}, constructions={}, marks=[])
  for layer in change.layers:
    knots = knotsRead(layer, change.seen)
    closed = layer.closed or layer.fill is not None
    if len(knots) < 2:
      raise DrawingError(f"the layer {layer.id} has fewer than two knots")
    part["paths"][layer.id] = {"knots": cornered(knots, closed, change.corners), "closed": closed, "tension": layer.tension}
    for control, stated in part["controls"].items():
      for key in stated["keys"].values():
        if key.pop(f"paths.{layer.id}.knots", None) is not None and control not in lost:
          lost.append(control)
    marks, ids = marksOf(layer), [mark["id"] for mark in part["marks"]]
    old = [ids.index(mark) for mark in (layer.id, f"{layer.id}Edge") if mark in ids]
    if old:
      place = old[0]
      part["marks"] = [mark for index, mark in enumerate(part["marks"]) if index not in old]
    elif change.before:
      if change.before not in ids:
        raise DrawingError(f"{change.at} has no mark {change.before}; there are {', '.join(ids)}")
      place = ids.index(change.before)
    else:
      place = len(ids)
    part["marks"][place:place] = marks
  return [f"{change.at}: what was drawn anew no longer goes with {', '.join(lost)}"] if lost else []


def swayed(part, change, controlsOf):
  names = change.paths if change.paths is not None else list(part["paths"])
  for control, by in change.controls.items():
    keys = {}
    for value in (-1.5, 1.5):
      key = {}
      for name in names:
        if name not in part["paths"]:
          raise DrawingError(f"{change.at} has no path {name}; there are {', '.join(part['paths'])}")
        knots = part["paths"][name]["knots"]
        moved = [swayedKnot(text, numpy.array(by) * value, change) for text in knots]
        if moved != knots:
          key[f"paths.{name}.knots"] = moved
      for mark in part["marks"]:
        if mark["kind"] == "part" and control in controlsOf(mark["part"]):
          key[f"marks.{mark['id']}.set.{control}"] = value
      keys[f"{value:g}"] = key
    part["controls"][control] = {"rest": 0, "least": -1.5, "most": 1.5, "keys": keys, "about": "sways it as one"}


def swayedKnot(text, by, change):
  knot = parseKnot(text)
  if knot.place.point is not None or knot.place.line is not None:
    return text
  across, down = knot.place.offset
  share = min(max((math.hypot(across - change.about[0], down - change.about[1]) - change.still) / change.over, 0), 1.6) ** 1.3
  # Neighbours do not go by quite the same, or it would slide as a sheet.
  uneven = numpy.array([1 + 0.5 * math.sin(down * 4 / change.over), 1 + 0.7 * math.sin(across * 3.5 / change.over + 1)])
  place = numpy.array([across, down]) + by * share * uneven
  return withPlace(text, written(place))


# A lock keeps most of its breadth to four fifths of its way and comes to a point that leans the way it bends; its dark is a line's breadth broader.
lockPoint, lockTaper, lockRoundness, lockLean, underBroader = 0.8, 0.82, 1.35, 0.6, 7


def bladeOf(lock, root, tip, width):
  """The blade that leaves a root and comes to a tip in the lock's arc."""
  across, down = tip[0] - root[0], tip[1] - root[1]
  chord = math.hypot(across, down)
  if chord < 2 * abs(lock.bend) or chord == 0:
    raise DrawingError(f"the lock {lock.id} bends by {lock.bend:g} over a way of {chord:.4g}: at most half its way")
  turned = math.copysign(4 * math.atan(2 * abs(lock.bend) / chord), lock.bend)
  length = chord * (turned / 2) / math.sin(turned / 2) if turned else chord
  return {"kind": "blade", "at": written(root), "turn": round(math.degrees(math.atan2(down, across) - turned / 2), 2), "length": round(length, 2), "bend": lock.bend,
    "tipSide": math.copysign(lockLean, lock.bend) if lock.bend else 0, "rootWidth": width, "pointWidth": round(width * lockTaper, 2), "pointLength": round(length * lockPoint, 2),
    "pointRoundness": lockRoundness}


def lockedOn(part, change):
  """The part, as its file holds it, with the locks drawn and the controls that give them to the wind."""
  longest = max(math.dist(lock.root, lock.tip) for lock in change.locks)

  def blades(lock, by):
    share = math.dist(lock.root, lock.tip) / longest
    tip = (lock.tip[0] + by[0] * share, lock.tip[1] + by[1] * share)
    below = (lock.root[0] + change.under[0], lock.root[1] + change.under[1])
    return {f"{lock.id}Under": bladeOf(lock, below, tip, lock.width + underBroader), **({lock.id: bladeOf(lock, lock.root, tip, lock.width)} if lock.style else {})}
  for lock in change.locks:
    made = blades(lock, (0, 0))
    part["constructions"].update(made)
    marks, ids = [{"id": name, "kind": "fill", "within": [name], "style": lock.style if name == lock.id else change.dark} for name in made], [mark["id"] for mark in part["marks"]]
    old = [ids.index(name) for name in (f"{lock.id}Under", lock.id) if name in ids]
    if old:
      place = old[0]
      part["marks"] = [mark for index, mark in enumerate(part["marks"]) if index not in old]
    elif change.before:
      if change.before not in ids:
        raise DrawingError(f"{change.at} has no mark {change.before}; there are {', '.join(ids)}")
      place = ids.index(change.before)
    else:
      place = len(ids)
    part["marks"][place:place] = marks
  for control, by in change.wind.items():
    keys = {f"{value:g}": {f"constructions.{name}.{what}": blade[what] for lock in change.locks for name, blade in blades(lock, (by[0] * value, by[1] * value)).items()
      for what in ("turn", "length", "pointLength")} for value in (-1, 1)}
    held = part["controls"].get(control, {"keys": {}})["keys"]
    part["controls"][control] = {"rest": 0, "least": -1, "most": 1, "keys": {value: {**held.get(value, {}), **key} for value, key in keys.items()}, "about": "the wind in its locks"}
