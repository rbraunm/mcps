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
  its ends, or its profile. A fill with a line gets that line round it, in ink or the style of outline. edge gives the
  fill's outline a character: torn along a turn, broken, brushed."""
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
  edge: models.Edge | None = None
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


class Bend(models.Strict):
  """Turns what lies beyond a line of a part about a place, as a hand turns at the wrist: across is the line, two places;
  toward is any place on the side that turns; by is the turn in degrees, clockwise above 0; about is the place turned
  round, the line's middle when left out. Within fade units beyond the line the turn grows from nothing, so that an
  outline stays whole. Parts placed beyond it go along, and what keys of controls hold of the paths. paths names the
  ones bent; without it all."""
  do: Literal["bend"]
  at: models.Name
  across: tuple[tuple[models.Finite, models.Finite], tuple[models.Finite, models.Finite]]
  toward: tuple[models.Finite, models.Finite]
  by: models.Finite
  about: tuple[models.Finite, models.Finite] | None = None
  fade: models.NotNegative = 0
  paths: list[models.Name] | None = None


class Carry(models.Strict):
  """Gives a part a control that carries it into another drawing of the same layers, for the drawings in between two
  keys: at 0 it is as it is, at 1 every path lies as the path of that name in to, and parts placed in both stand as
  there. A path both have has as many knots in both. With about, a place, the knots go round it on arcs, as an arm
  swings round its elbow; without, straight. paths names the ones carried; without it all that both have."""
  do: Literal["carry"]
  at: models.Name
  to: models.Name
  control: models.Name
  about: tuple[models.Finite, models.Finite] | None = None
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
  part has is drawn anew where it lies; the others go last, or before a mark. clip names paths of the part the locks lie within and nowhere else: the folds of
  cloth are locks without a style, their roots where the cloth is gathered, clipped to the cloth's own shape."""
  do: Literal["locks"]
  at: models.Name
  locks: Annotated[list[Lock], Field(min_length=1)]
  dark: models.Name = "ink"
  under: tuple[models.Finite, models.Finite] = (4, 13)
  wind: dict[models.Name, tuple[models.Finite, models.Finite]] = {}
  clip: list[models.Name] = []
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
    marks.append({"id": layer.id, "kind": "fill", "within": [layer.id], "style": layer.fill, "edge": layer.edge and layer.edge.model_dump(), **shared})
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


def freePlace(text):
  """Where a knot or a placed part stands, if it stands free of points and lines."""
  place = parseKnot(text).place
  return None if place.point is not None or place.line is not None else numpy.array(place.offset, float)


def bent(part, change):
  first, second = (numpy.array(place, float) for place in change.across)
  along = second - first
  if not along.any():
    raise DrawingError(f"{change.at} is bent across a line, and across names one place twice")
  normal = numpy.array([-along[1], along[0]]) / numpy.linalg.norm(along)
  side = float((numpy.array(change.toward, float) - first) @ normal)
  if side == 0:
    raise DrawingError(f"{change.at}: toward lies on the line it is bent across; it is a place on the side that turns")
  normal = normal * math.copysign(1, side)
  pivot = numpy.array(change.about, float) if change.about is not None else (first + second) / 2

  def turnAt(place):
    beyond = float((place - first) @ normal)
    return 0.0 if beyond <= 0 else change.by * (1.0 if change.fade == 0 else min(beyond / change.fade, 1.0))

  def turned(place):
    angle, offset = math.radians(turnAt(place)), place - pivot
    return pivot + numpy.array([offset[0] * math.cos(angle) - offset[1] * math.sin(angle), offset[0] * math.sin(angle) +
      offset[1] * math.cos(angle)])

  def bentKnot(text):
    place = freePlace(text)
    return text if place is None else withPlace(text, written(turned(place)))

  names = change.paths if change.paths is not None else list(part["paths"])
  for name in names:
    if name not in part["paths"]:
      raise DrawingError(f"{change.at} has no path {name}; there are {', '.join(part['paths'])}")
    part["paths"][name]["knots"] = [bentKnot(text) for text in part["paths"][name]["knots"]]
  for stated in part["controls"].values():
    for key in stated["keys"].values():
      for name in names:
        if f"paths.{name}.knots" in key:
          key[f"paths.{name}.knots"] = [bentKnot(text) for text in key[f"paths.{name}.knots"]]
  if change.paths is None:
    for mark in part["marks"]:
      place = freePlace(mark["at"]) if mark["kind"] == "part" else None
      if place is not None and turnAt(place):
        mark["at"], mark["turn"] = written(turned(place)), mark["turn"] + turnAt(place)


def carried(part, other, change):
  """Writes the control that carries the part into the other, and tells what is in one of the two only."""
  names = change.paths if change.paths is not None else [name for name in part["paths"] if name in other["paths"]]
  pivot = None if change.about is None else numpy.array(change.about, float)
  steps = (1.0,) if pivot is None else (0.25, 0.5, 0.75, 1.0)

  def between(first, last, share):
    if pivot is None or min(numpy.linalg.norm(first - pivot), numpy.linalg.norm(last - pivot)) < 1e-6:
      return first + (last - first) * share
    out, back = first - pivot, last - pivot
    swing = (math.atan2(back[1], back[0]) - math.atan2(out[1], out[0]) + math.pi) % (2 * math.pi) - math.pi
    angle = math.atan2(out[1], out[0]) + swing * share
    reach = numpy.linalg.norm(out) + (numpy.linalg.norm(back) - numpy.linalg.norm(out)) * share
    return pivot + reach * numpy.array([math.cos(angle), math.sin(angle)])

  keys = {step: {} for step in steps}
  for name in names:
    for holder, which in ((part, change.at), (other, change.to)):
      if name not in holder["paths"]:
        raise DrawingError(f"{which} has no path {name}; there are {', '.join(holder['paths'])}")
    here, there = part["paths"][name]["knots"], other["paths"][name]["knots"]
    if len(here) != len(there):
      raise DrawingError(f"the path {name} has {len(here)} knots in {change.at} and {len(there)} in {change.to}: a drawing is "
        "carried into one of the same knots")
    if here == there:
      continue
    places = [(freePlace(one), freePlace(two)) for one, two in zip(here, there)]
    if any(one is None or two is None for one, two in places):
      raise DrawingError(f"the path {name} has knots that stand on points or lines; carried are knots that stand free")
    for step in steps:
      keys[step][f"paths.{name}.knots"] = [withPlace(text, written(between(one, two, step))) for text, (one, two) in
        zip(here, places)]
  if change.paths is None:
    placed = {mark["id"]: mark for mark in other["marks"] if mark["kind"] == "part"}
    for mark in part["marks"]:
      there = placed.get(mark["id"]) if mark["kind"] == "part" else None
      if there is None:
        continue
      one, two = freePlace(mark["at"]), freePlace(there["at"])
      for step in steps:
        if one is not None and two is not None and not numpy.allclose(one, two):
          keys[step][f"marks.{mark['id']}.at"] = written(between(one, two, step))
        for field in ("turn", "scale"):
          if mark[field] != there[field]:
            keys[step][f"marks.{mark['id']}.{field}"] = mark[field] + (there[field] - mark[field]) * step
  if not keys[1.0]:
    raise DrawingError(f"{change.at} and {change.to} are the same drawing: there is nothing to carry")
  part["controls"][change.control] = {"rest": 0, "least": 0, "most": 1, "keys": {f"{step:g}": key for step, key in keys.items()},
    "about": f"carries it into {change.to}"}
  apart = [name for name in other["paths"] if name not in part["paths"]] + [name for name in part["paths"] if name not in
    other["paths"]]
  return [f"{change.at}: in one of the two only, and not carried: {', '.join(apart)}"] if apart and change.paths is None else []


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
    marks, ids = [{"id": name, "kind": "fill", "within": [name], "style": lock.style if name == lock.id else change.dark, "clip": change.clip} for name in made], [mark["id"] for mark in part["marks"]]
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
