"""Changes to a project's things, named by address: eye is a part, eye.marks.upper.weight a value of it, styles.skin a
style, poses.shout, sheets.heads, references.front and landscapes.hill the things of those kinds. In a stage, stages.6.4, people go by
their names and what is told by frames by @ and the frame: stages.6.4.people.smith.does.@34.face."""
import json
import os
import re
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from artwork import models
from artwork.curves import DrawingError
from artwork.heads import DrawHead, headFrom
from artwork.layers import Bend, Carry, Draw, Locks, Sway, bent, carried, drawnOn, lockedOn, swayed
from artwork.library import Library, kinds, modelOf, namedBy, stylesFile
from artwork.models import problemsOf
from artwork.taking import Take, takenFrom, takenIntoMark, takenIntoPart
from people.dressing import dressed
from people.model import BodyPose, Eye, merged
from people.solving import Body

Address = Annotated[str, Field(min_length=1)]
# A stage is called by numbers with a dot between them, or by a name.
stagePattern = re.compile(r"\A(\d+(?:\.\d+)*[A-Za-z]*|[A-Za-z][A-Za-z0-9]*)(?:\.(.+))?\Z")
# What a stage may leave unsaid, and what it is made as when something is put into it.
stageLists = ("people", "things", "eye", "does", "becomes", "goes", "floods")
stageObjects = ("heads", "hands", "light")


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
  """Takes things of another project over with all they need: parts they place, poses, styles, pens; a palette by its own name, palettes.dusk. What is here under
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


class Expose(models.Strict):
  """Makes the staged slot stage, of this project's stages, the shot at: a column for everybody whose sheet (people.<who>.drawn) has a head, the head that looks
  most nearly the way the stage sees him, joined to his neck where the stage has it, as large and as tilted, on every frame, and from frame to frame the pose his
  sheet gives the word of his face. places is the folder of the stage's rough places. A word his sheet has no pose for is refused with those it has, unless
  the head's standIns say which word is shown in its place. every: on how many frames the stage is asked where he is. ground is the style
  behind everything. Who has no drawn head, and what of the staging the drawings do not follow, is told and stands in the shot's about."""
  do: Literal["expose"]
  at: models.Name
  stage: str
  places: str
  ground: models.Name | None = None
  every: Annotated[int, Field(ge=1, le=12)] = 2


Change = Annotated[DrawFigure | DrawHead | Expose | Take | Bring | Draw | Locks | Sway | Bend | Carry | Put | Set | Remove | Copy, Field(discriminator="do")]


def splitAddress(address):
  """The file an address lies in and its steps inside that file. The numbers of a control's keys may hold a dot, and
  what follows one is an address of its own."""
  head, _, rest = address.partition(".")
  if head in ("styles", "pens", "palettes"):
    return stylesFile, address.split(".")
  if head == "stages":
    found = stagePattern.match(rest)
    if not found:
      raise DrawingError(f"{address!r} names no stage: one is called like 6.4, 6.4b or opening")
    return f"stages/{found[1]}.json", found[2].split(".") if found[2] else []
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
  steps = rest.split(".") if rest else []
  # A move of a control is named set.<control>, one name with a dot in it.
  for index in range(len(steps) - 2, 0, -1):
    if steps[index - 1] == "moves" and steps[index] == "set":
      steps[index:index + 2] = [f"set.{steps[index + 1]}"]
  return path, steps


def placeIn(members, step, address):
  """Where in a list a step points: a mark by its id, a knot by its name, what is told by frames by @ and the frame, somebody by who he is, a
  thing by what it is, any member by its number."""
  if found := pointedAt(members, step):
    if len(found) == 1:
      return found[0]
    raise DrawingError(f"{address}: there are {len(found)} called {step}; name one by its number, {', '.join(map(str, found))}")
  for index, member in enumerate(members):
    if isinstance(member, dict) and member.get("id") == step:
      return index
    if isinstance(member, str) and "@" not in step and re.match(rf"{step}(?:=|[!<>~]|\Z)", member):
      return index
  if step.isdigit() and int(step) < len(members):
    return int(step)
  known = [(momentIn({"at": 0, **member}) if step.startswith("@") else calledIn(member)) or "one without a name" if isinstance(member, dict) else member.partition("=")[0] for member in members
    if isinstance(member, dict) or isinstance(member, str) and "=" in member]
  raise DrawingError(f"{address}: there is no {step}; there are {', '.join(known) or len(members)}")


def calledIn(member):
  """What a member of a list goes by: its id, or who somebody or what a thing of a stage is."""
  return next((str(member[name]) for name in ("id", "who", "what") if name in member), None)


def momentIn(member):
  """What is told by frames goes by its frame, or by its moment in words."""
  return f"@{member['at']}" if isinstance(member.get("at"), (int, float, str)) else None


def pointedAt(members, step):
  known = (lambda member: momentIn({"at": 0, **member})) if step.startswith("@") else calledIn
  return [index for index, member in enumerate(members) if isinstance(member, dict) and known(member) == step]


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

  def exposeThing(self, change):
    waiting = sorted(path.removesuffix(".json").replace("/", ".") for path in self.changes() if path.startswith(("stages/", "people/")))
    if waiting:
      raise DrawingError(f"expose reads the stage and its people as they are written: change {', '.join(waiting)} in an edit before this one")
    # The stage paints with the studio, which is built on these changes.
    from stage.exposing import exposed
    shot, told = exposed(self.drafted(), self.library.folder, change)
    path = f"shots/{change.at}.json"
    self.values[path] = modelled(path, shot).model_dump(mode="json")
    self.told += told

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
    if path.startswith("stages/"):
      putOnStage(self.value(path), steps, change)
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
    putIntoList(holder, index, value, change)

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
    elif step not in holder and steps[-2:-1] != ["set"] and not (path.startswith("stages/") and given == ["to"]):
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
      if change.to.rpartition(".")[2].startswith("@"):
        value.pop("at", None)
    self.putThing(Put(do="put", at=change.to, value=value))

  def bringThing(self, change):
    named, taken = [splitAddress(address) for address in change.things], []
    waiting = [path for path, _ in named if path != stylesFile]
    if os.path.realpath(change.origin) == os.path.realpath(self.library.folder):
      raise DrawingError("bring takes things from another project; within one, copy does")
    with self.others(change.origin) as other:
      for path, steps in named:
        if path == stylesFile:
          held = other.model(stylesFile).model_dump(mode="json")
          if len(steps) != 2 or steps[1] not in held[steps[0]]:
            raise DrawingError(f"{'.'.join(steps)}: of styles, pens and palettes one is brought by its name, as palettes.dusk; there it has "
              f"{', '.join(held[steps[0]]) or 'none'}")
          self.bringOne(stylesFile, steps[0], steps[1], held[steps[0]][steps[1]], change.anew)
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

  def locksThing(self, change):
    path = f"parts/{change.at}.json"
    if path not in self.values and self.library.version(path) is None or self.values.get(path, path) is None:
      self.values[path] = models.Part().model_dump(mode="json")
    lockedOn(self.value(path), change)

  def swayThing(self, change):
    swayed(self.value(f"parts/{change.at}.json"), change, lambda name: self.value(f"parts/{name}.json")["controls"])

  def bendThing(self, change):
    bent(self.value(f"parts/{change.at}.json"), change)

  def carryThing(self, change):
    self.told += carried(self.value(f"parts/{change.at}.json"), self.value(f"parts/{change.to}.json"), change)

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


def putIntoList(holder, index, value, change):
  """In the place of the member with that number, before or after another, or last."""
  beside = change.before or change.after
  if index is not None and beside:
    holder.pop(index)
  if beside:
    holder.insert(placeIn(holder, beside, change.at) + (1 if change.after else 0), value)
  elif index is not None:
    holder[index] = value
  else:
    holder.append(value)


def putOnStage(stage, steps, change):
  """Puts a value into a stage, whose file says no more than was told: lists and objects on the way that were left unsaid are made."""
  holder, step, value = stage, steps[-1], change.value
  for index, name in enumerate(steps[:-1]):
    if isinstance(holder, dict) and name not in holder and (name in (*stageLists, *stageObjects) or steps[:index] == ["heads"]):
      holder[name] = {} if name in stageObjects else []
    holder = reach(holder, [name], change.at)
  if not isinstance(holder, list):
    if not isinstance(holder, dict) or change.before or change.after:
      raise DrawingError(f"{change.at}: only what lies in a list is put before or after, and nothing into a single value")
    holder[step] = value
    return
  if step.isdigit():
    if int(step) > len(holder):
      raise DrawingError(f"{change.at}: there are {len(holder)}, so the next is number {len(holder)}")
    putIntoList(holder, int(step) if int(step) < len(holder) else None, value, change)
    return
  value = stagedAs(value, steps[-2], step, change.at)
  index = placeIn(holder, step, change.at) if pointedAt(holder, step) else None
  frames = [member.get("at", 0) for member in [*holder, value] if isinstance(member, dict)]
  if index is None and step.startswith("@") and not (change.before or change.after) and not any(isinstance(frame, str) for frame in frames):
    # What is told by frames stands in their order.
    holder.insert(sum(frame <= value["at"] for frame in frames[:-1]), value)
    return
  putIntoList(holder, index, value, change)


def stagedAs(value, holds, step, address):
  """What is put into a list of a stage with the name or the frame of its address said in it."""
  if not isinstance(value, dict):
    raise DrawingError(f"{address}: what is put here is an object in braces")
  if step.startswith("@"):
    moment = int(step[1:]) if step[1:].isdigit() else step[1:]
    if value.get("at", moment) != moment:
      raise DrawingError(f"{address}: its at is {value['at']!r}, and its address says {step}")
    return {"at": moment, **value}
  if calledIn(value) == step:
    return value
  return {"who": step, **value} if holds in ("people", "becomes") and "who" not in value else {**value, "id": step}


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
