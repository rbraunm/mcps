"""Changes to a project's things, named by address: eye is a part, eye.marks.upper.weight a value of it, styles.skin a
style, poses.shout, sheets.heads, references.front and landscapes.hill the things of those kinds."""
import json
import math
import os
import re
from typing import Annotated, Literal

import numpy
from pydantic import Field, ValidationError

from artwork import models
from artwork.curves import DrawingError, parseKnot, parsePlace, withPlace
from artwork.evaluation import evaluated
from artwork.fitting import fitted, lightnessOf
from artwork.inBetweens import partBetween
from artwork.layers import Draw, Sway, drawnOn, swayed
from artwork.library import Library, kinds, modelOf, namedBy, problemsOf, stylesFile
from artwork.taking import Take, takenFrom, takenIntoMark, takenIntoPart
from people.dressing import dressed
from people.model import BodyPose, Eye, merged
from people.solving import Body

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


class Register(models.Strict):
  """Lays a reference under a part: spots of the part, as places, are said to lie at places of the reference's own
  pixels, and the reference is scaled, turned and moved to fit them best. What is left over at each spot is where the
  picture disagrees with the drawing."""
  do: Literal["register"]
  at: Address
  part: models.Name
  spots: Annotated[dict[models.Place, tuple[models.Finite, models.Finite]], Field(min_length=2)]


class Warp(models.Strict):
  """Draws a part over a reference that lies under it: spots of the part go exactly to the places given, in units, and
  all between them goes along smoothly. Parts placed in it move and grow with what is around them."""
  do: Literal["warp"]
  at: models.Name
  spots: Annotated[dict[models.Place, tuple[models.Finite, models.Finite]], Field(min_length=3)]


class Bring(models.Strict):
  """Takes things of another project over with all they need: parts they place, poses, styles, pens. What is here under
  the same name and differs is kept and told, or with anew replaced."""
  do: Literal["bring"]
  origin: str
  things: Annotated[list[Address], Field(min_length=1)]
  anew: bool = False


class InBetween(models.Strict):
  """Makes a part between two others that are drawn alike, at a share of the way: a breakdown to draw on from. Lines are
  matched by the names of their paths, and along them by the knots that have a name in both."""
  do: Literal["between"]
  first: models.Name
  second: models.Name
  share: Annotated[float, Field(gt=0, lt=1)]
  to: models.Name


class DrawFigure(models.Strict):
  """Draws a person in a pose, clothed, as a part of ordinary paths and marks: the pose is one of his by name, or stated here. eye
  says from where he is seen, if not from where the pose means it, light where the light is: right, down and away; rim is the style of the hard edge it puts on
  him. 0,0 is the ground under his pelvis."""
  do: Literal["figure"]
  at: models.Name
  person: models.Name
  pose: models.Name | BodyPose
  eye: Eye | None = None
  light: tuple[models.Finite, models.Finite, models.Finite] = (-0.75, -0.5, -0.45)
  rim: models.Name | None = None


Change = Annotated[DrawFigure | Take | Bring | Draw | Sway | Put | Set | Remove | Copy | Move | Fit | InBetween | Register | Warp, Field(discriminator="do")]


def splitAddress(address):
  """The file an address lies in and its steps inside that file. The numbers of a control's keys may hold a dot, and
  what follows one is an address of its own."""
  head, _, rest = address.partition(".")
  if head in ("styles", "pens", "palettes"):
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

  def __init__(self, library, others):
    self.library, self.others, self.values, self.carried, self.left = library, others, {}, [], []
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

  def figureThing(self, change):
    person = self.drafted().person(change.person)
    if person.clothes is None or person.skin is None:
      raise DrawingError(f"{change.person} has no clothes and skin to be drawn in")
    known = {pose.id: pose for pose in person.poses}
    if isinstance(change.pose, str) and change.pose not in known:
      raise DrawingError(f"{change.person} has no pose {change.pose}; there are {', '.join(known) or 'none'}")
    pose = merged(known[change.pose] if isinstance(change.pose, str) else change.pose, known)
    path = f"parts/{change.at}.json"
    self.values[path] = modelled(path, {"about": f"{change.person}, {pose.id}: {pose.about}",
      **dressed(Body(person, pose), change.eye or pose.eye, change.light, change.rim)}).model_dump(mode="json")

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
    isMark = steps[-2:-1] in (["marks"], ["parts"])
    if isMark:
      if not isinstance(value, dict) or value.get("id", step) != step:
        raise DrawingError(f"{change.at}: a mark or a part of a landscape is an object, and its id is the one of its address")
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

  def registerThing(self, change):
    path, steps = splitAddress(change.at)
    if not path.startswith("references/") or steps:
      raise DrawingError(f"{change.at}: what is registered is a reference, as in references.front")
    evaluation = evaluated(self.drafted(), change.part, [], {}, 0.05)
    here = numpy.array([evaluation.resolve(parsePlace(spot)) for spot in change.spots])
    there = numpy.array(list(change.spots.values()), float)
    # A turn and a scale are one complex number, which least squares gives at once.
    first, second = (complexOf(points - points.mean(0)) for points in (here, there))
    if abs(first).max() < 1e-9:
      raise DrawingError("the spots of a registration lie apart from one another")
    ratio = complex((first.conj() @ second) / (first.conj() @ first))
    value = self.value(path)
    value["pixelsPerUnit"], value["turn"] = abs(ratio), math.degrees(math.atan2(ratio.imag, ratio.real))
    middle = complexOf(there.mean(0)) - ratio * complexOf(here.mean(0))
    value["origin"] = [middle.real, middle.imag]
    left = (there[:, 0] + 1j * there[:, 1] - middle) / ratio - complexOf(here)
    self.told.append(f"{change.at}: {abs(ratio):.3f} pixels a unit, turned {value['turn']:.1f}; the picture has "
      + ", ".join(f"{spot} by {off.real:+.1f},{off.imag:+.1f}" for spot, off in zip(change.spots, left)))

  def warpThing(self, change):
    path, name = f"parts/{change.at}.json", change.at
    evaluation, value = evaluated(self.drafted(), name, [], {}, 0.05), self.value(path)
    here = numpy.array([evaluation.resolve(parsePlace(spot)) for spot in change.spots])
    bend = smoothBend(here, numpy.array(list(change.spots.values()), float))
    after = {point: bend(evaluation.landmark(point)) for point in value["points"]}

    def gone(text, parse):
      place = parse(text).place if parse is parseKnot else parsePlace(text)
      if place.line is not None or place.point and place.point not in after:
        return text
      across, down = bend(evaluation.resolve(place)) - (after[place.point] if place.point else 0)
      stated = f"{across:.2f},{down:.2f}"
      return withPlace(text, f"{place.point}+{stated}" if place.point and max(abs(across), abs(down)) > 0.02 else
        place.point or stated)
    for point, text in list(value["points"].items()):
      if parsePlace(text).line is None:
        value["points"][point] = f"{after[point][0]:.2f},{after[point][1]:.2f}"
    for line in value["paths"].values():
      line["knots"] = [gone(text, parseKnot) for text in line["knots"]]
    for holder in [*value["constructions"].values(), *value["marks"]]:
      if "at" in holder and parsePlace(holder["at"]).line is None:
        spot = evaluation.resolve(parsePlace(holder["at"]))
        slopes = numpy.array([(bend(spot + step) - bend(spot - step)) / 4 for step in ((2, 0), (0, 2))]).T
        grown = math.sqrt(abs(float(numpy.linalg.det(slopes))))
        holder["at"] = gone(holder["at"], None)
        if "scale" in holder:
          holder["scale"] *= grown
          holder["turn"] += math.degrees(math.atan2(slopes[1, 0] - slopes[0, 1], slopes[0, 0] + slopes[1, 1]))
        elif holder["kind"] == "ellipse":
          holder["width"], holder["height"] = holder["width"] * grown, holder["height"] * grown
    value["controls"] = {}
    self.told.append(f"{name}: drawn over; its controls held the old places and are gone")

  def bringThing(self, change):
    waiting, taken = [splitAddress(address)[0] for address in change.things], []
    if os.path.realpath(change.origin) == os.path.realpath(self.library.folder):
      raise DrawingError("bring takes things from another project; within one, copy does")
    with self.others(change.origin) as other:
      while waiting:
        path = waiting.pop()
        if path in taken or path == stylesFile:
          continue
        taken.append(path)
        model = other.model(path)
        for name in namedBy(model):
          if name.endswith(".json"):
            waiting.append(name)
          else:
            kind, _, thing = name.partition(".")
            self.bringOne(stylesFile, kind, thing, other.model(stylesFile).model_dump(mode="json")[kind][thing], change.anew)
        self.bringOne(path, None, None, model.model_dump(mode="json"), change.anew)

  def bringOne(self, path, kind, thing, value, anew):
    there = path in self.values and self.values[path] is not None or self.library.version(path) is not None
    held = (self.value(path)[kind].get(thing) if kind else self.value(path)) if there else None
    if held is not None and held != value and not anew:
      self.told.append(f"{thing or path.removesuffix('.json')} is here already and otherwise; it was kept")
    elif kind:
      self.value(path)[kind][thing] = value
    else:
      self.values[path] = value

  def drawThing(self, change):
    path = f"parts/{change.at}.json"
    if path not in self.values and self.library.version(path) is None or self.values.get(path, path) is None:
      self.values[path] = models.Part().model_dump(mode="json")
    self.told += drawnOn(self.value(path), change)

  def swayThing(self, change):
    swayed(self.value(f"parts/{change.at}.json"), change, lambda name: self.value(f"parts/{name}.json")["controls"])

  def betweenThing(self, change):
    drafted = self.drafted()
    self.putThing(Put(do="put", at=change.to, value=partBetween(*(evaluated(drafted, name, [], {}, 0.05) for name in
      (change.first, change.second)), change.share)))

  def takeThing(self, change):
    made, told, window = takenFrom(self.drafted(), change)
    path, steps = splitAddress(change.at)
    source = {"reference": change.reference, "window": window}
    if path.startswith("landscapes/"):
      if len(steps) != 4 or steps[0] != "parts" or steps[2] != "marks":
        raise DrawingError(f"{change.at}: what is taken into a landscape is a mark, as in landscapes.hill.parts.near.marks.stone")
      holder = reach(self.value(path), steps[:3], change.at)
      mark = next((mark for mark in holder if mark["id"] == steps[3]), None)
      if mark is None:
        mark = {"id": steps[3]}
        holder.insert(placeIn(holder, change.before, change.at) if change.before else len(holder), mark)
      takenIntoMark(mark, change, made, self.library.folder)
      mark["drawnFrom"], colours = source, self.value(path)["palette"]
      missing = {tone.style or tone.id: colour for tone, shapes, colour in made if shapes and (tone.style or tone.id) not in colours}
      colours.update(missing)
    elif path.startswith("parts/") and not steps:
      if path not in self.values and self.library.version(path) is None or self.values.get(path, path) is None:
        self.values[path] = models.Part().model_dump(mode="json")
      takenIntoPart(self.value(path), change, made)
      self.value(path)["drawnFrom"], styles = source, self.value(stylesFile)["styles"]
      missing = {tone.style or tone.id: colour for tone, shapes, colour in made if shapes and (tone.style or tone.id) not in styles}
      styles.update({name: {"colour": colour} for name, colour in missing.items()})
    else:
      raise DrawingError(f"{change.at}: a thing is taken into a part or into a mark of a landscape")
    self.told += told + ([f"colours made: {', '.join(f'{name} {colour}' for name, colour in missing.items())}"] if missing else [])

  def moveThing(self, change):
    targets = {}
    for address in change.at:
      path, steps = splitAddress(address)
      targets.setdefault(path, []).append((address, steps))
    for path, inside in targets.items():
      if not path.startswith(("parts/", "sheets/")):
        raise DrawingError(f"{path}: only what lies in a part or a sheet can be moved")
      Mover(self, path, change).run(inside)


def complexOf(points):
  return points[..., 0] + 1j * points[..., 1]


def smoothBend(here, there):
  """The bend of a thin plate that takes each place here to its place there."""
  count = len(here)

  def pull(distance):
    return numpy.where(distance > 0, distance ** 2 * numpy.log(numpy.maximum(distance, 1e-12)), 0)
  flat = numpy.hstack([numpy.ones((count, 1)), here])
  whole = numpy.zeros((count + 3, count + 3))
  whole[:count, :count] = pull(numpy.hypot(*(here[:, None] - here[None]).transpose(2, 0, 1)))
  whole[:count, count:], whole[count:, :count] = flat, flat.T
  try:
    weights = numpy.linalg.solve(whole, numpy.vstack([there, numpy.zeros((3, 2))]))
  except numpy.linalg.LinAlgError:
    raise DrawingError("the spots lie on one line or on one another, which no bend can be made of") from None

  def bend(place):
    near = pull(numpy.hypot(*(numpy.asarray(place, float) - here).T))
    return near @ weights[:count] + weights[count] + place[0] * weights[count + 1] + place[1] * weights[count + 2]
  return bend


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
