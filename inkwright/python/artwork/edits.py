"""Changes to a project's things, named by address: eye is a part, eye.marks.upper.weight a value of it, styles.skin a
style, poses.shout, sheets.heads and references.front the things of those kinds."""
import json
import math
import re
from typing import Annotated, Literal

import numpy
from pydantic import Field, ValidationError

from artwork import models
from artwork.curves import DrawingError, parseKnot, parsePlace
from artwork.evaluation import evaluated
from artwork.fitting import fitted, lightnessOf
from artwork.inBetweens import partBetween
from artwork.library import Library, kinds, modelOf, problemsOf, stylesFile

Address = Annotated[str, Field(min_length=1)]


class Put(models.Strict):
  """Makes a thing, or replaces it whole. A mark or a knot that is new goes last, or before or after another."""
  do: Literal["put"]
  at: Address
  value: object
  before: str | None = None
  after: str | None = None


class Set(models.Strict):
  """Changes one value: to a new one, times a number, or plus a number. Times works on every width of a profile."""
  do: Literal["set"]
  at: Address
  to: object = None
  times: models.Finite | None = None
  plus: models.Finite | None = None
  keys: Literal["carry", "leave"] = "carry"


class Remove(models.Strict):
  do: Literal["remove"]
  at: Address


class Copy(models.Strict):
  do: Literal["copy"]
  at: Address
  to: Address


class Move(models.Strict):
  """Moves, turns and scales paths, knots, points, constructions, placed parts or a whole part about a place. With a
  reach, what lies at the place moves in full and what lies further off less, down to nothing at that distance."""
  do: Literal["move"]
  at: Annotated[list[Address], Field(min_length=1)]
  by: tuple[models.Finite, models.Finite] = (0, 0)
  turn: models.Finite = 0
  scale: models.Size | tuple[models.Size, models.Size] = 1
  about: models.Place | None = None
  reach: models.Size | None = None
  keys: Literal["carry", "leave"] = "carry"


class Fit(models.Strict):
  """Draws a path that lies about right onto a reference: its knots move, by no more than reach, to where the picture
  has its ink, or with what edge to where two colours meet. Knots on landmarks and other lines stay. widths names a
  stroke of the part that is given the widths the ink has."""
  do: Literal["fit"]
  at: Address
  to: str
  reach: models.Size
  what: Literal["ink", "edge"] = "ink"
  widths: models.Name | None = None


class InBetween(models.Strict):
  """Makes a part between two others that are drawn alike, at a share of the way: a breakdown to draw on from. Lines are
  matched by the names of their paths, and along them by the knots that have a name in both."""
  do: Literal["between"]
  first: models.Name
  second: models.Name
  share: Annotated[float, Field(gt=0, lt=1)]
  to: models.Name


Change = Annotated[Put | Set | Remove | Copy | Move | Fit | InBetween, Field(discriminator="do")]


def splitAddress(address):
  """The file an address lies in and its steps inside that file. The numbers of a control's keys may hold a dot, and
  what follows one is an address of its own."""
  head, _, rest = address.partition(".")
  if head in ("styles", "pens"):
    return stylesFile, address.split(".")
  if head in kinds:
    thing, _, rest = rest.partition(".")
    path = f"{head}/{thing}.json"
  elif head == "parts":
    raise DrawingError(f"a part is named by its own name alone, not {address}")
  else:
    thing, path = head, f"parts/{head}.json"
  if not models.namePattern.match(thing):
    raise DrawingError(f"{address!r} names nothing: a name is {models.nameRule}")
  key = re.match(r"\A(controls\.[A-Za-z0-9]+\.keys)\.(-?\d+(?:\.\d+)?)(?:\.(.+))?\Z", rest)
  if key:
    return path, [*key[1].split("."), key[2], *([key[3]] if key[3] else [])]
  return path, rest.split(".") if rest else []


def placeIn(members, step, address):
  """Where in a list a step points: a mark by its id, a knot by its name, any member by its number."""
  for index, member in enumerate(members):
    if isinstance(member, dict) and member.get("id") == step:
      return index
    if isinstance(member, str) and "@" not in step and re.match(rf"{step}(?:=|[!<>~]|\Z)", member):
      return index
  if step.isdigit() and int(step) < len(members):
    return int(step)
  known = [member["id"] if isinstance(member, dict) else member.partition("=")[0] for member in members
    if isinstance(member, dict) or isinstance(member, str) and "=" in member]
  raise DrawingError(f"{address}: there is no {step}; there are {', '.join(known) or len(members)}")


def reach(value, steps, address):
  for step in steps:
    if isinstance(value, dict):
      if step not in value:
        raise DrawingError(f"{address}: there is no {step}; there are {', '.join(map(str, value)) or 'none yet'}")
      value = value[step]
    elif isinstance(value, list):
      value = value[placeIn(value, step, address)]
    else:
      raise DrawingError(f"{address}: {step} is asked of a single value")
  return value


class Draft:
  """A project's files while a set of changes is made to them, each file whole with its defaults filled in."""

  def __init__(self, library):
    self.library, self.values, self.carried, self.left = library, {}, [], []
    self.told = []

  def value(self, path):
    if path not in self.values:
      self.values[path] = self.library.model(path).model_dump(mode="json")
    if self.values[path] is None:
      raise DrawingError(f"there is no {path.removesuffix('.json')} any more")
    return self.values[path]

  def changes(self):
    """The files that changed, each checked and as it is written; None for one that is gone."""
    changes = {}
    for path, value in self.values.items():
      content = None if value is None else models.writeJSON(models.stated(modelled(path, value)))
      there = self.library.version(path) is not None
      if (content is not None or there) and not (there and content == models.writeJSON(models.stated(
          self.library.model(path)))):
        changes[path] = content
    return changes

  def drafted(self):
    return Library(self.library.view, self.library.folder, self.changes())

  def make(self, change):
    getattr(self, change.do + "Thing")(change)

  def putThing(self, change):
    path, steps = splitAddress(change.at)
    if not steps:
      if change.before or change.after:
        raise DrawingError(f"{change.at}: before and after are for marks and knots")
      self.values[path] = modelled(path, change.value).model_dump(mode="json")
      return
    holder, step = reach(self.value(path), steps[:-1], change.at), steps[-1]
    value = change.value
    if isinstance(holder, dict):
      if change.before or change.after:
        raise DrawingError(f"{change.at}: before and after are for marks and knots")
      holder[step] = value
      return
    if not isinstance(holder, list):
      raise DrawingError(f"{change.at}: {step} cannot be put into a single value")
    isMark = steps[-2:-1] == ["marks"]
    if isMark:
      if not isinstance(value, dict) or value.get("id", step) != step:
        raise DrawingError(f"{change.at}: a mark is an object, and its id is the one of its address")
      value = {"id": step, **value}
    elif isinstance(value, str) and not step.isdigit() and "=" not in value:
      value = f"{step}={value}"
    index = next((index for index, member in enumerate(holder) if isMark and member["id"] == step
      or isinstance(member, str) and member.startswith(f"{step}=") or not isMark and step == str(index)), None)
    beside = change.before or change.after
    if index is not None and beside:
      holder.pop(index)
    if beside:
      holder.insert(placeIn(holder, beside, change.at) + (1 if change.after else 0), value)
    elif index is not None:
      holder[index] = value
    else:
      holder.append(value)

  def setThing(self, change):
    given = [way for way in ("to", "times", "plus") if way in change.model_fields_set]
    if len(given) != 1:
      raise DrawingError(f"{change.at}: a value is set to, times or plus one thing, got {', '.join(given) or 'none'}")
    path, steps = splitAddress(change.at)
    if not steps:
      raise DrawingError(f"{change.at}: a whole thing is put, not set")
    holder, step = reach(self.value(path), steps[:-1], change.at), steps[-1]
    if isinstance(holder, list):
      step = placeIn(holder, step, change.at)
    elif step not in holder and steps[-2:-1] != ["set"]:
      reach(holder, [step], change.at)
    if given == ["to"]:
      holder[step] = change.to
    else:
      holder[step] = altered(holder[step], change, change.at)
    self.throughKeys(path, steps, change, given[0])

  def throughKeys(self, path, steps, change, way):
    if not path.startswith("parts/") or steps[0] == "controls":
      return
    address = ".".join(steps)
    for control, stated in self.value(path)["controls"].items():
      for at, key in stated["keys"].items():
        if address in key:
          if way == "to" or change.keys == "leave":
            self.left.append(f"{control} {at} keeps its own {address}")
          else:
            key[address] = altered(key[address], change, change.at)
            self.carried.append(f"{control} {at}: {address}")

  def removeThing(self, change):
    path, steps = splitAddress(change.at)
    if not steps:
      self.value(path)
      self.values[path] = None
      return
    holder = reach(self.value(path), steps[:-1], change.at)
    del holder[placeIn(holder, steps[-1], change.at) if isinstance(holder, list) else steps[-1]
      if steps[-1] in holder else reach(holder, [steps[-1]], change.at)]

  def copyThing(self, change):
    path, steps = splitAddress(change.at)
    value = json.loads(json.dumps(reach(self.value(path), steps, change.at)))
    if isinstance(value, dict):
      value.pop("id", None)
    self.putThing(Put(do="put", at=change.to, value=value))

  def fitThing(self, change):
    path, steps = splitAddress(change.at)
    if len(steps) != 2 or steps[0] != "paths" or not change.to.startswith("references."):
      raise DrawingError(f"{change.at}: a fit takes a path, as in eye.paths.upper, to a reference, as in "
        "references.front")
    drafted, name = self.drafted(), path[6:-5]
    reference = drafted.reference(change.to.removeprefix("references."))
    evaluation = evaluated(drafted, name, [], {}, 0.05)
    stated = reach(self.value(path), steps, change.at)
    knots = [parseKnot(text) for text in stated["knots"]]
    held = [knot.place.point is not None or knot.place.line is not None for knot in knots]
    result = fitted(knots, [evaluation.resolve(knot.place) for knot in knots], held, stated["closed"],
      lightnessOf(drafted.mediaPicture(reference.media)), reference, change.reach, change.what, 0.05)
    for index, position in enumerate(result.positions):
      if not held[index]:
        stated["knots"][index] = withPlace(stated["knots"][index], f"{position[0]:.2f},{position[1]:.2f}")
    if change.widths:
      mark = reach(self.value(path), ["marks", change.widths], change.at)
      if mark["kind"] != "stroke":
        raise DrawingError(f"{change.widths} is a {mark['kind']}, and only a stroke has widths")
      mark["widths"] = result.widths
    self.told.append(f"{change.at}: strays {result.strayed:.2f} from the picture's {change.what}, clearness "
      f"{result.clear:.2f} of 1" + (f", widths {result.widths}" if change.widths else ""))

  def betweenThing(self, change):
    drafted = self.drafted()
    self.putThing(Put(do="put", at=change.to, value=partBetween(*(evaluated(drafted, name, [], {}, 0.05) for name in
      (change.first, change.second)), change.share)))

  def moveThing(self, change):
    targets = {}
    for address in change.at:
      path, steps = splitAddress(address)
      targets.setdefault(path, []).append((address, steps))
    for path, inside in targets.items():
      if not path.startswith(("parts/", "sheets/")):
        raise DrawingError(f"{path}: only what lies in a part or a sheet can be moved")
      Mover(self, path, change).run(inside)


def modelled(path, value):
  try:
    return modelOf(path).model_validate_json(json.dumps(value))
  except ValidationError as error:
    raise DrawingError(f"{path}: {problemsOf(error)}") from error


def altered(value, change, address):
  if isinstance(value, bool) or not isinstance(value, (int, float, list)):
    raise DrawingError(f"{address} is {value!r}, and only a number or a profile can be set times or plus")
  if isinstance(value, list):
    if not all(isinstance(pair, list) and len(pair) == 2 for pair in value):
      raise DrawingError(f"{address} is not a profile of [share, value] pairs")
    return [[share, altered(number, change, address)] for share, number in value]
  return value * change.times if change.times is not None else value + change.plus


class Mover:
  """One move within one part: every place it takes in goes where the move takes it, and a place that stands on a
  landmark keeps standing on it."""

  def __init__(self, draft, path, change):
    self.draft, self.path, self.change = draft, path, change
    self.value = draft.value(path)
    self.name = path[6:-5] if path.startswith("parts/") else f"sheets.{path[7:-5]}"
    self.evaluation = evaluated(draft.drafted(), self.name, [], {}, 0.05)
    about = self.change.about
    self.about = self.evaluation.resolve(parsePlace(about)) if about else None
    scale = change.scale if isinstance(change.scale, tuple) else (change.scale, change.scale)
    cosine, sine = math.cos(math.radians(change.turn)), math.sin(math.radians(change.turn))
    self.matrix = numpy.array([[cosine * scale[0], -sine * scale[1]], [sine * scale[0], cosine * scale[1]]])
    if self.about is None and (change.turn or scale != (1, 1) or change.reach):
      raise DrawingError("a turn, a scale and a reach need about, the place they are about")

  def displacement(self, position):
    if self.about is None:
      return numpy.array(self.change.by, float)
    whole = self.matrix @ (position - self.about) + self.about - position + self.change.by
    if self.change.reach is None:
      return whole
    near = max(0.0, 1 - (math.dist(position, self.about) / self.change.reach) ** 2)
    return whole * near * near

  def run(self, targets):
    # Landmarks go first: what stands on one that moved has then already gone with it.
    points = [name for name in self.value.get("points", {}) if self.taken(targets, ["points", name])]
    before = {name: self.evaluation.landmark(name).copy() for name in self.value.get("points", {})}
    self.after = {name: place + self.displacement(place) if name in points else place for name, place in before.items()}
    found = False
    for name in points:
      found = True
      self.shift(self.value["points"], name, f"points.{name}")
    for name, path in self.value.get("paths", {}).items():
      for index, text in enumerate(path["knots"]):
        knot = parseKnot(text)
        if self.taken(targets, ["paths", name, "knots", knot.name or str(index)]) or self.taken(targets, ["paths", name,
            "knots", str(index)]):
          found = True
          self.shift(path["knots"], index, f"paths.{name}.knots", index)
    for name, made in self.value.get("constructions", {}).items():
      if "at" in made and self.taken(targets, ["constructions", name]):
        found = True
        self.shift(made, "at", f"constructions.{name}.at")
        self.resize(made, ("width", "height") if made["kind"] == "ellipse" else ("length", "bend", "rootWidth",
          "pointWidth", "pointLength"))
    for mark in self.value["marks"]:
      if "at" in mark and self.taken(targets, ["marks", mark["id"]]):
        found = True
        self.shift(mark, "at", f"marks.{mark['id']}.at")
        self.resize(mark, ("scale",) if mark["kind"] == "part" else ("unitsPerPixel",))
    if not found:
      raise DrawingError(f"there is nothing to move at {', '.join(address for address, _ in targets)}; a move takes "
        "paths, knots, points, constructions and placed parts")

  def taken(self, targets, steps):
    return any(steps[:len(target)] == target or steps[:2] == target and len(steps) > 2 for _, target in targets)

  def resize(self, holder, fields):
    if self.change.reach is not None:
      return
    holder["turn"] = holder["turn"] + self.change.turn
    scale = self.change.scale
    if isinstance(scale, tuple) and scale[0] != scale[1] and fields != ("width", "height"):
      raise DrawingError("a placed part and a blade are scaled alike both ways")
    pair = scale if isinstance(scale, tuple) else (scale, scale)
    for field, by in zip(fields, pair if fields == ("width", "height") else (pair[0],) * len(fields)):
      holder[field] = holder[field] * by

  def shift(self, holder, step, address, index=None):
    """Moves one place and, unless they are left, the places a control's keys give it."""
    old = parseKnot(holder[step]).place if index is not None else parsePlace(holder[step])
    if old.line is not None:
      return
    position = self.evaluation.resolve(old)
    by = self.displacement(position)
    holder[step] = self.rewritten(holder[step], old, position + by)
    if self.path.startswith("sheets/"):
      return
    for control, stated in self.value["controls"].items():
      for at, key in stated["keys"].items():
        places = key.get(address)
        if places is None:
          continue
        if self.change.keys == "leave":
          self.note(self.draft.left, f"{control} {at} keeps its own {address}")
          continue
        text = places[index] if index is not None else places
        place = parseKnot(text).place if index is not None else parsePlace(text)
        if place.line is not None:
          continue
        there = self.evaluation.resolve(place)
        text = self.rewritten(text, place, there + (by if self.change.reach else self.displacement(there)))
        if index is not None:
          places[index] = text
        else:
          key[address] = text
        self.note(self.draft.carried, f"{control} {at}: {address}")

  def note(self, notes, text):
    if text not in notes:
      notes.append(text)

  def rewritten(self, text, place, position):
    """The text of a place or a knot with its place put elsewhere, and its directions turned with it."""
    base = self.after.get(place.point, None) if place.point else numpy.zeros(2)
    if base is None:
      base = self.evaluation.landmark(place.point)
    across, down = (round(float(value), 3) + 0 for value in position - base)
    stated = f"{across:g},{down:g}" if not place.point else place.point if not (across or down) else \
      f"{place.point}+{across:g},{down:g}"
    knot = parseKnot(text)
    if self.change.reach is None:
      for mark, angle in (("<", knot.into), (">", knot.out)):
        if angle is not None and mark in text:
          direction = self.matrix @ [math.cos(math.radians(angle)), math.sin(math.radians(angle))]
          text = re.sub(rf"{mark}-?[\d.]+", f"{mark}{math.degrees(math.atan2(direction[1], direction[0])):.4g}", text)
    return withPlace(text, stated)


def withPlace(text, place):
  """A place's or a knot's text with its place exchanged and the rest kept."""
  name, given, rest = text.rpartition("=")
  return name + given + place + rest[len(re.split(r"[!<>~]", rest, maxsplit=1)[0]):]
