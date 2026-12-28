"""Changes to a project's things, named by address: eye is a part, eye.marks.upper.weight a value of it, styles.skin a
style, poses.shout, sheets.heads, references.front and landscapes.hill the things of those kinds."""
import json
import os
import re
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from artwork import models
from artwork.curves import DrawingError
from artwork.heads import DrawHead, headFrom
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


class Bring(models.Strict):
  """Takes things of another project over with all they need: parts they place, poses, styles, pens. What is here under
  the same name and differs is kept and told, or with anew replaced."""
  do: Literal["bring"]
  origin: str
  things: Annotated[list[Address], Field(min_length=1)]
  anew: bool = False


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


Change = Annotated[DrawFigure | DrawHead | Take | Bring | Draw | Sway | Put | Set | Remove | Copy, Field(discriminator="do")]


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

  def headThing(self, change):
    parts, colours, told = headFrom(self.drafted(), change)
    styles = self.value(stylesFile)["styles"]
    styles.update({name: {"colour": colour} for name, colour in colours.items() if name not in styles})
    for name, part in parts.items():
      self.values[f"parts/{name}.json"] = modelled(f"parts/{name}.json", part).model_dump(mode="json")
    self.told += told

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
