"""What a stage file says beside its people and its eye: the place they are in, simple things, light that changes, the whole picture
going over to a colour, who stands left and who right; and moments said as words of the song."""
import functools
import json
import os
import re
import typing
from typing import Annotated, Literal

import numpy
from pydantic import BaseModel, Field, ValidationError

from artwork.curves import DrawingError
from artwork.library import problemsOf
from artwork.models import Colour, Finite, Name, Share, Size, Strict
from stage.growing import Blades, Clouds, Courses, Cracks, Peaks, Shades
from stage.model import Stage

Triple = tuple[Finite, Finite, Finite]
Frame = Annotated[Finite, Field(ge=0)]
drawnHere = ("flame", "sword", "staff", "statue", "leaf", "cord", "beam", "stream", "ring", "light", "cloudsPass", "box", "column")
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
  stands: list[Annotated[list[Finite], Field(min_length=3, max_length=5)]] = []
  only: list[str] = []
  without: list[str] = []
  far: bool = False
  veil: Share | None = None


class Place(Strict):
  """A place in its rough form, places/<name>.json, of flat faces in plain colours. marks: places with a name, for the eye and for things; eyes: from
  where it is worth being seen."""
  about: str = ""
  states: dict[str, str] | list[str] = {}
  colours: dict[str, Colour]
  parts: dict[str, Part]
  marks: dict[str, Annotated[list[Finite], Field(min_length=3, max_length=4)]] = {}
  eyes: dict[str, dict] = {}


Along = Literal["ahead", "back", "up", "down", "left", "right"] | Triple


class Turned(Strict):
  at: Frame
  along: Along


class Simple(Strict):
  """A thing as a simple shape. moves: where it is at frames, straight between them; grows: from which frame to which it comes to its full
  length or size, or goes when the later one is said first; along: a direction of the stage or a way of its holder, or what it is at each of some frames, between
  which it turns the shortest way; glows: yes, no, or from which frame on; faces: which way a statue looks,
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
  glows: bool | Frame | None = None
  faces: Literal["left", "right", "viewer", "away"] | Finite | None = None
  since: Frame = 0
  until: Frame | None = None
  moves: list[tuple[Frame, Triple]] = []
  grows: tuple[Frame, Frame] | None = None


class Lit(Strict):
  """The light from a frame on; over: how long it takes to change to it."""
  at: Frame = 0
  from_: Annotated[Triple, Field(alias="from")] = (-0.7, 0.6, -0.5)
  colour: Colour = "#ffffff"
  dark: Share = 0.75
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
  of its states the place is from a frame on; heads: what drawings hang on whom; line: who is at the left of the picture and who at the right."""
  place: Name | None = None
  places: list[tuple[Frame, Name]] = []
  states: list[tuple[Frame, list[str]]] = []
  things: list[Simple] = []
  lights: list[Lit] = []
  floods: list[Flood] = []
  goes: list[Go] = []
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


def readStage(path, sung):
  """The people and the eye of a stage file, and what is round them."""
  with open(path, encoding="utf-8") as file:
    given = json.load(file)
  length, where = given.get("length"), os.path.basename(path)
  if not isinstance(length, int):
    raise DrawingError(f"{where}: a stage says its length in frames")
  moment = lambda value: frameOf(value, sung, length)
  for part in [*given.get("eye", []), *(does for one in given.get("people", []) for does in one.get("does", []))]:
    if "at" in part:
      part["at"] = moment(part["at"])
  own = {name: given.pop(name) for name in ("place", "places", "states", "floods", "goes", "heads", "line", "lights") if name in given}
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
  return placeAt(path, places, name, os.stat(path).st_mtime_ns if os.path.isfile(path) else None)


@functools.lru_cache(maxsize=64)
def placeAt(path, places, name, changed):
  if not os.path.isfile(path):
    raise DrawingError(f"there is no place {name}; there are {', '.join(sorted(file[:-5] for file in os.listdir(places) if file.endswith('.json')))}")
  with open(path, encoding="utf-8") as file:
    return checked(Place, json.load(file), f"the place {name}")


def readCues(folder):
  path = os.path.join(folder, cuesFile)
  if not os.path.isfile(path):
    return Cues()
  with open(path, "rb") as file:
    return Cues.model_validate_json(file.read())


def marksOf(marks):
  """Named places as spots an eye, a look or a hand can go to."""
  return {f"{name}.{part}": numpy.array(spot[:3] if part != "facing" else (0, 0, 0), float) for name, spot in marks.items() for part in ("chest", "head", "eyes", "facing")}


def stageNames(folder, version="stages"):
  """The shots of a version, a folder of stage files, in the order of their names, 2 before 10."""
  if not os.path.isdir(os.path.join(folder, version)):
    raise DrawingError(f"{folder} holds no folder {version}")
  names = [file[:-5] for file in os.listdir(os.path.join(folder, version)) if file.endswith(".json")]
  return sorted(names, key=lambda name: [(1, "", int(part)) if part.isdigit() else (0, part, 0) for part in re.findall(r"\d+|[^\d.]+", name)])
