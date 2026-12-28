"""What a stage file says beside its people and its eye: the place they are in, simple things, light that changes, the whole picture
going over to a colour, who stands left and who right; and moments said as words of the song."""
import copy
import functools
import json
import os
import re
import typing
from typing import Annotated, Literal

import numpy
from pydantic import BaseModel, Field, RootModel, ValidationError, model_validator

from artwork.curves import DrawingError
from artwork.models import Colour, Finite, Name, NotNegative, Share, Size, Strict, problemsOf
from stage.growing import Fires, Blades, Clouds, Courses, Cracks, Peaks, Shades
from stage.model import Stage

Triple = tuple[Finite, Finite, Finite]
Frame = Annotated[Finite, Field(ge=0)]
drawnHere = ("fire", "sword", "staff", "statue", "leaf", "cord", "beam", "stream", "ring", "light", "cloudsPass", "box", "column")
cuesFile = "cues.json"


class Part(Strict):
  """Faces by their colour, each its corners "x,y,z x,y,z ...". stands: where it stands, x, y, z, and by how much it is turned and how large; only and
  without: the states of the place it is there in or not; far: it goes with the eye, behind everything; veil: how much it covers, painted last;
  gradient: the sky, colours by degrees above the horizon, from one softly into the next; the others are what grows in it (growing.py)."""
  about: str = ""
  faces: dict[str, list[str]] = {}
  gradient: list[tuple[Finite, str]] = []
  clouds: list[Clouds] = []
  peaks: list[Peaks] = []
  blades: list[Blades] = []
  courses: list[Courses] = []
  cracks: list[Cracks] = []
  shades: list[Shades] = []
  fires: list[Fires] = []
  stands: list[Annotated[list[Finite], Field(min_length=3, max_length=5)]] = []
  only: list[str] = []
  without: list[str] = []
  far: bool = False
  veil: Share | None = None


class Layer(Strict):
  """A part of a painted place, drawn in the project the stage lies in: on a wall so far away from where it was drawn or on the ground at a level. moved: how far it is
  shifted, right and up, in head lengths; beyond: the style that goes on beyond its edge; veil: how much it covers, as a shaft of light does; waves: how far
  the lower end of cloth that hangs swings to the side, in head lengths."""
  name: Name
  part: Name
  away: Size | None = None
  level: Finite | None = None
  moved: tuple[Finite, Finite] = (0, 0)
  beyond: Name | None = None
  veil: Share | None = None
  waves: NotNegative = 0

  @model_validator(mode="after")
  def liesSomewhere(self):
    if (self.away is None) == (self.level is None):
      raise ValueError("a layer lies so far away or on a level")
    if self.waves and self.away is None:
      raise ValueError("what waves hangs so far away; the ground does not wave")
    return self


class Painted(Strict):
  """A place drawn from one spot (painted.py): where that is, which way it looks, 0 straight away and 90 to the right, how many pixels of the drawing a thing one head large
  one head away measures, and the pixel straight ahead on the horizon."""
  at: Triple
  around: Finite = 0
  focal: Size
  middle: tuple[Finite, Finite]
  layers: Annotated[list[Layer], Field(min_length=1)]
  only: list[str] = []
  without: list[str] = []


class Place(Strict):
  """A place in its rough form, places/<name>.json, of flat faces in plain colours. marks: places with a name, for the eye and for things; eyes: from
  where it is worth being seen."""
  about: str = ""
  states: dict[str, str] | list[str] = {}
  colours: dict[str, Colour]
  parts: dict[str, Part]
  marks: dict[str, Annotated[list[Finite], Field(min_length=3, max_length=4)]] = {}
  eyes: dict[str, dict] = {}
  painted: list[Painted] = []


Along = Literal["ahead", "back", "up", "down", "left", "right"] | Triple


class Turned(Strict):
  at: Frame
  along: Along


class Simple(Strict):
  """A thing as a simple shape. moves: where it is at frames, straight between them; grows: from which frame to which it comes to its full
  length or size, or goes when the later one is said first; along: a direction of the stage or a way of its holder, or what it is at each of some frames, between
  which it turns the shortest way; fire: thick is how broad what burns is, size how high its tongues go, wick makes it one narrow flame, leans degrees
  to the right, to makes a blast of it, colours from its rim to its heart; burns: a sword or a staff is of fire, whose tongues go so high; glows: yes, no, or from which frame on; faces: which way a statue looks,
  a side or an angle from the viewer to the right, else as its holder does; ends: how thick a beam is where it arrives. stream: a broad current of light from at to to; ring:
  one that lies level and grows to its size; light: a soft one with nothing hard in it, through which what stands behind is seen; cloudsPass: scraps of cloud
  that tear past the eye as if it flew."""
  what: Literal[("ribbon", "ball", "rod", *drawnHere)]
  id: Name | None = None
  at: str | Triple | None = None
  to: str | Triple | None = None
  along: Along | Annotated[list[Turned], Field(min_length=1)] | None = None
  length: Size | None = None
  size: Size | None = None
  thick: Size | None = None
  ends: Size | None = None
  slack: Finite = 0
  colour: Colour | None = None
  colours: Annotated[list[Colour], Field(min_length=2, max_length=4)] | None = None
  burns: Size | None = None
  wick: bool = False
  leans: Finite = 0
  glows: bool | Frame | None = None
  faces: Literal["left", "right", "viewer", "away"] | Finite | None = None
  since: Frame = 0
  until: Frame | None = None
  moves: list[tuple[Frame, Triple]] = []
  grows: tuple[Frame, Frame] | None = None


class Lit(Strict):
  """The light from a frame on; over: how long it takes to change to it; palette, in place of colour and dark, reach and lamp as for a stage's light."""
  at: Frame = 0
  from_: Annotated[Triple, Field(alias="from")] = (-0.7, 0.6, -0.5)
  colour: Colour = "#ffffff"
  dark: Share = 0.75
  palette: Name | None = None
  reach: Size | None = None
  lamp: str | Triple | None = None
  over: Annotated[float, Field(ge=1)] = 6


class Hung(Strict):
  """From a frame on this drawing, heads/<drawing>.json of the stage's folder, or his own head again without one; over: so many frames in which it comes out of the one before; tilt,
  degrees clockwise, and size on top of how his head stands and how large it is there; trembles: how much it shakes from drawing
  to drawing, 1 as in weeping; mirrored: turned over."""
  at: Frame = 0
  drawing: str | None = None
  over: Frame = 0
  tilt: Finite = 0
  size: Size = 1
  trembles: Annotated[float, Field(ge=0)] = 0
  mirrored: bool = False


class Flood(Strict):
  """The whole picture goes over to a colour and stays there; much 0 brings it back."""
  at: Frame
  over: Annotated[float, Field(ge=1)] = 8
  colour: Colour = "#ffffff"
  much: Share = 1


class Go(Strict):
  """Parts of the place, people, things or everything change from a frame on. how: fades; to light, glows white and is gone; black, only its outline
  stays; cracks run over it, over a thing alone; apart, in pieces outward, also apart from below; or dark, black, grey or back from the edges, left, right, top, bottom, the hand or
  a place of somebody."""
  what: str | list[str]
  at: Frame = 0
  over: Annotated[float, Field(ge=0)] = 12
  how: str = "fades"


class Round(Strict):
  """What is round the people of a shot. places: another place from a frame on; states: in which
  of its states the place is from a frame on; back: how far the place steps back behind the people, 0 not at all and 1 to a few dim tones; heads: what drawings hang on whom; line: who is at the left of the picture and who at the right."""
  place: Name | None = None
  places: list[tuple[Frame, Name]] = []
  states: list[tuple[Frame, list[str]]] = []
  things: list[Simple] = []
  lights: list[Lit] = []
  floods: list[Flood] = []
  goes: list[Go] = []
  back: Share = 0
  heads: dict[Name, Annotated[list[Hung], Field(min_length=1)]] = {}
  line: tuple[Name, Name] | None = None


class Sung(Strict):
  """What is sung in a shot on which of its frames, and its beats."""
  length: Annotated[int, Field(ge=1)]
  words: list[tuple[str, int]] = []
  beats: list[int] = []


def hungAt(keys, frame):
  """What hangs by a frame, back to front: (key, how far it is there)."""
  past = [key for key in keys if key.at <= frame]
  if not past:
    return []
  share = 1.0 if not past[-1].over else min((frame - past[-1].at + 2) / past[-1].over, 1.0)
  return [(past[-1], share)] if share >= 1 or len(past) < 2 else [(past[-2], 1.0), (past[-1], share)]


class Cues(Strict):
  shots: dict[str, Sung] = {}


pattern = re.compile(r"\A([^\d+-][^+]*?)(?: (\d+))?([+-]\d+)?\Z")


def bare(word):
  return re.sub(r"[^\w']", "", word).lower()


def frameOf(moment, sung, length):
  """A moment as a frame: a number, a word of the song ("take", "take 2", "take+4"), "beat 3" or "end"."""
  if not isinstance(moment, str):
    return moment
  found = pattern.match(moment.strip())
  word, which, more = (bare(found[1]), int(found[2] or 1), int(found[3] or 0)) if found else (None, 0, 0)
  words, beats = (sung.words, sung.beats) if sung else ([], [])
  frames = [length] if word == "end" else beats if word == "beat" else [frame for said, frame in words if bare(said) == word]
  if not 0 < which <= len(frames):
    raise DrawingError(f"there is no moment {moment!r} in this shot: sung are {', '.join(said for said, _ in words) or 'nothing'}, and it has {len(beats)} beats")
  return min(max(frames[which - 1] + more, 0), length)


def isTurning(thing):
  return isinstance(thing.get("along"), list) and all(isinstance(turn, dict) for turn in thing["along"])


def loaded(path, missing=None):
  """The object a JSON file holds, or why there is none."""
  if not os.path.isfile(path):
    raise DrawingError(missing or f"there is no {path}")
  try:
    with open(path, encoding="utf-8") as file:
      held = json.load(file)
  except ValueError as error:
    raise DrawingError(f"{path} is no JSON: {error}") from error
  if not isinstance(held, dict):
    raise DrawingError(f"{path} holds no object in braces")
  return held


def namesIn(folder):
  return ", ".join(sorted(file[:-5] for file in os.listdir(folder) if file.endswith(".json"))) if os.path.isdir(folder) else ""


def momentsOf(sung):
  """What turns a moment of a shot into its frame."""
  return lambda moment, length: frameOf(moment, sung, length)


def readStage(folder, version, name, sung):
  known = stageNames(folder, version)
  if name not in known:
    raise DrawingError(f"there is no stage {name}; there are {', '.join(known) or 'none yet'}")
  return stageOf(loaded(os.path.join(folder, version, f"{name}.json")), momentsOf(sung), f"{name}.json")


def requireObjects(where, name, value):
  if not isinstance(value, list) or not all(isinstance(member, dict) for member in value):
    raise DrawingError(f"{where}: {name} is a list of objects in braces, not {json.dumps(value, ensure_ascii=False)[:60]}")


def requireShape(given, where):
  """That lists and objects are where a stage has them, before their moments are read as frames."""
  for name in ("people", "eye", "things", "goes", "floods", "lights"):
    requireObjects(where, name, given.get(name, []))
  for index, one in enumerate(given.get("people", [])):
    for name in ("does", "becomes"):
      requireObjects(where, f"people.{index}.{name}", one.get(name, []))
  if not isinstance(given.get("heads", {}), dict):
    raise DrawingError(f"{where}: heads is an object, a list of drawings for each name")
  for name, keys in given.get("heads", {}).items():
    requireObjects(where, f"heads.{name}", keys)
  states = given.get("states", [])
  if not isinstance(states, list) or not (all(isinstance(state, str) for state in states) or all(isinstance(state, dict) and {"at", "are"} <= set(state) for state in states)):
    raise DrawingError(f'{where}: states is a list of names, or of {{"at": 20, "are": ["burning"]}}')
  for name, pairs, example in [("places", given.get("places", []), '[[60, "cave"]]'), *((f"things.{index}.moves", thing.get("moves", []), "[[0, [x, y, z]], [20, [x, y, z]]]")
      for index, thing in enumerate(given.get("things", [])))]:
    if not isinstance(pairs, list) or not all(isinstance(pair, list) and len(pair) == 2 for pair in pairs):
      raise DrawingError(f"{where}: {name} is a list of pairs, {example}")


def stageOf(held, momentIn, where):
  """The people and the eye of what a stage file holds, and what is round them."""
  given = copy.deepcopy(held)
  requireShape(given, where)
  length = given.get("length")
  if not isinstance(length, int):
    raise DrawingError(f"{where}: a stage says its length in frames")
  moment = lambda value: momentIn(value, length)
  for part in [*given.get("eye", []), *(does for one in given.get("people", []) for does in one.get("does", []))]:
    if "at" in part:
      part["at"] = moment(part["at"])
  own = {name: given.pop(name) for name in ("place", "places", "states", "floods", "goes", "heads", "line", "lights", "back") if name in given}
  if isinstance(given.get("light"), list):
    own["lights"] = given.pop("light")
  states = own.get("states", [])
  own["states"] = [[0, states]] if all(isinstance(state, str) for state in states) else [[moment(state["at"]), state["are"]] for state in states]
  own["places"] = [[moment(at), name] for at, name in own.get("places", [])]
  for name in ("floods", "lights", "goes"):
    own[name] = [{("colour" if field == "color" else field): moment(value) if field == "at" else value for field, value in each.items()} for each in own.get(name, [])]
  if isinstance(given.get("light"), dict) and "color" in given["light"]:
    given["light"]["colour"] = given["light"].pop("color")
  own["heads"] = {name: [{**key, "at": moment(key.get("at", 0))} for key in keys] for name, keys in own.get("heads", {}).items()}
  things, own["things"] = given.get("things", []), []
  strange = [str(thing.get("what")) for thing in things if thing.get("what") not in (*drawnHere, "ribbon", "ball", "rod", "bow")]
  if strange:
    raise DrawingError(f"{where}: there is no thing {', '.join(strange)}; there are ribbon, ball, rod, bow, {', '.join(drawnHere)}")
  for thing in things:
    for old, new in (("shines", "glows"), ("color", "colour")):
      if old in thing:
        thing[new] = thing.pop(old)
    if "during" in thing:
      thing["since"], thing["until"] = thing.pop("during")
    for name in ("since", "until"):
      if thing.get(name) is not None:
        thing[name] = moment(thing[name])
    if "moves" in thing:
      thing["moves"] = [[moment(at), spot] for at, spot in thing["moves"]]
    if isTurning(thing):
      thing["along"] = [{**turn, "at": moment(turn.get("at", 0))} for turn in thing["along"]]
    if "grows" in thing:
      thing["grows"] = [moment(at) for at in thing["grows"]]
  for thing in things:
    if thing.get("what") == "cloudsPass":
      thing.setdefault("at", [0, 0, 0])
  isHere = lambda thing: thing.get("what") in drawnHere or thing.get("what") in ("ribbon", "ball", "rod") and (thing.get("glows") or "moves" in thing or "grows" in thing or isTurning(thing))
  own["things"], given["things"] = [thing for thing in things if isHere(thing)], [thing for thing in things if not isHere(thing)]
  return checked(Stage, given, where), checked(Round, own, where)


class StageFile(RootModel[dict[str, object]]):
  """A stage file just as it was written, checked as far as it can be by itself: its moments are words of a song only the shot knows."""

  @model_validator(mode="after")
  def canBeRead(self):
    try:
      stageOf(self.root, lambda moment, length: 0 if isinstance(moment, str) else moment, "")
    except DrawingError as error:
      raise ValueError(str(error).removeprefix(": ")) from error
    return self

  @property
  def about(self):
    return "; ".join(filter(None, [self.root.get("about"), f"{self.root['length']} frames", self.root.get("place"),
      ", ".join(one.get("id") or one["who"] for one in self.root.get("people", []))]))

  def whoIsIn(self):
    return {who for one in self.root.get("people", []) for who in [one["who"], *(each["who"] for each in one.get("becomes", []))]}


def checked(model, given, where):
  """The model of what a file says; what it does not know is refused with the file, the field and the fields there are."""
  try:
    return model.model_validate(given)
  except ValidationError as error:
    unknown = [f"{'.'.join(str(part) for part in problem['loc'])} is no field; there are {', '.join(fieldsAt(model, problem['loc'][:-1]))}"
      for problem in error.errors() if problem["type"] == "extra_forbidden"]
    raise DrawingError(f"{where}: {'; '.join(unknown) or problemsOf(error)}") from error


def fieldsAt(model, place):
  """The names of the fields of what lies at a place in a model."""
  def modelsIn(kind):
    if isinstance(kind, type) and issubclass(kind, BaseModel):
      return [kind]
    return [found for inner in typing.get_args(kind) for found in modelsIn(inner)]
  for part in place:
    named = {field.alias or name: field for name, field in model.model_fields.items()}
    if part in named:
      model = next(iter(modelsIn(named[part].annotation)), model)
  return [field.alias or name for name, field in model.model_fields.items()]


def readPlace(places, name):
  path = os.path.join(places, f"{name}.json")
  if not os.path.isdir(places):
    raise DrawingError(f"there is no folder {places} with the places")
  if not os.path.isfile(path):
    raise DrawingError(f"there is no place {name}; there are {namesIn(places) or 'none yet'}")
  return placeAt(path, name, os.stat(path).st_mtime_ns)


@functools.lru_cache(maxsize=64)
def placeAt(path, name, changed):
  return checked(Place, loaded(path), f"the place {name}")


def readCues(folder):
  path = os.path.join(folder, cuesFile)
  return checked(Cues, loaded(path), cuesFile) if os.path.isfile(path) else Cues()


def marksOf(marks):
  """Named places as spots an eye, a look or a hand can go to."""
  return {f"{name}.{part}": numpy.array(spot[:3] if part != "facing" else (0, 0, 0), float) for name, spot in marks.items() for part in ("chest", "head", "eyes", "facing")}


def stageNames(folder, version="stages"):
  """The shots of a version, a folder of stage files, in the order of their names, 2 before 10."""
  if not os.path.isdir(os.path.join(folder, version)):
    raise DrawingError(f"{folder} holds no folder {version}")
  names = [file[:-5] for file in os.listdir(os.path.join(folder, version)) if file.endswith(".json")]
  return sorted(names, key=lambda name: [(1, "", int(part)) if part.isdigit() else (0, part, 0) for part in re.findall(r"\d+|[^\d.]+", name)])
