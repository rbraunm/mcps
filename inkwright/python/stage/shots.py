"""What a stage file says beside its people and its eye: the place they are in, simple things, light that changes, the whole picture
going over to a colour, who stands left and who right; and moments said as words of the song."""
import json
import os
import re
from typing import Annotated, Literal

import numpy
from pydantic import Field, ValidationError

from artwork.curves import DrawingError
from artwork.library import problemsOf
from artwork.models import Colour, Finite, Name, Share, Size, Strict
from stage.model import Stage

Triple = tuple[Finite, Finite, Finite]
Frame = Annotated[Finite, Field(ge=0)]
drawnHere = ("flame", "sword", "staff", "statue", "leaf", "cord", "beam", "stream", "ring", "light", "cloudsPass", "box", "column")
cuesFile = "cues.json"


class Part(Strict):
  """Faces by their colour, each its corners "x,y,z x,y,z ...". stands: where it stands, x, y, z, and by how much it is turned and how large; only and
  without: the states of the place it is there in or not; far: it goes with the eye, behind everything; veil: how much it covers, painted last."""
  about: str = ""
  faces: dict[str, list[str]]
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


class Simple(Strict):
  """A thing as a simple shape. moves: where it is at frames, straight between them; grows: from which frame to which it comes to its full
  length or size, or goes when the later one is said first; ends: how thick a beam is where it arrives. stream: a broad current of light from at to to; ring:
  one that lies level and grows to its size; light: a soft one with nothing hard in it, through which what stands behind is seen; cloudsPass: scraps of cloud
  that tear past the eye as if it flew."""
  what: Literal[("ribbon", "ball", "rod", *drawnHere)]
  id: Name | None = None
  at: str | Triple | None = None
  to: str | Triple | None = None
  along: Triple | None = None
  length: Size | None = None
  size: Size | None = None
  thick: Size | None = None
  ends: Size | None = None
  slack: Finite = 0
  colour: Colour | None = None
  glows: bool | None = None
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
  of its states the place is from a frame on; line: who is at the left of the picture and who at the right."""
  place: Name | None = None
  places: list[tuple[Frame, Name]] = []
  states: list[tuple[Frame, list[str]]] = []
  things: list[Simple] = []
  lights: list[Lit] = []
  floods: list[Flood] = []
  goes: list[Go] = []
  line: tuple[Name, Name] | None = None


class Sung(Strict):
  """What is sung in a shot on which of its frames, and its beats."""
  length: Annotated[int, Field(ge=1)]
  words: list[tuple[str, int]] = []
  beats: list[int] = []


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


def readStage(path, sung):
  """The people and the eye of a stage file, what is round them, and what of it nobody here understands, which is left out."""
  with open(path, encoding="utf-8") as file:
    given = json.load(file)
  length, leftOut = given.get("length"), []
  if not isinstance(length, int):
    raise DrawingError("a stage says its length in frames")
  moment = lambda value: frameOf(value, sung, length)
  for part in [*given.get("eye", []), *(does for one in given.get("people", []) for does in one.get("does", []))]:
    if "at" in part:
      part["at"] = moment(part["at"])
  own = {name: given.pop(name) for name in ("place", "places", "states", "floods", "goes", "line", "lights") if name in given}
  if isinstance(given.get("light"), list):
    own["lights"] = given.pop("light")
  states = own.get("states", [])
  own["states"] = [[0, states]] if all(isinstance(state, str) for state in states) else [[moment(state["at"]), state["are"]] for state in states]
  own["places"] = [[moment(at), name] for at, name in own.get("places", [])]
  for name in ("floods", "lights", "goes"):
    own[name] = [{("colour" if field == "color" else field): moment(value) if field == "at" else value for field, value in each.items()} for each in own.get(name, [])]
  if isinstance(given.get("light"), dict) and "color" in given["light"]:
    given["light"]["colour"] = given["light"].pop("color")
  things, own["things"] = given.get("things", []), []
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
    if "grows" in thing:
      thing["grows"] = [moment(at) for at in thing["grows"]]
  for thing in things:
    if thing.get("what") == "cloudsPass":
      thing.setdefault("at", [0, 0, 0])
  isHere = lambda thing: thing.get("what") in drawnHere or thing.get("what") in ("ribbon", "ball", "rod") and (thing.get("glows") or "moves" in thing or "grows" in thing)
  own["things"], given["things"] = [thing for thing in things if isHere(thing)], [thing for thing in things if not isHere(thing)]
  return understood(Stage, given, leftOut), understood(Round, own, leftOut), leftOut


def understood(model, given, leftOut):
  """The model of what is given, without the parts that it does not know; a thing it cannot take goes as a whole."""
  for _ in range(200):
    try:
      return model.model_validate(given)
    except ValidationError as error:
      problem = error.errors()[0]
      place = list(problem["loc"])
      if problem["type"] != "extra_forbidden":
        cut = max((index for index, part in enumerate(place) if isinstance(part, int) and isinstance(reached(given, place[:index]), list)), default=None)
        if cut is None or place[0] not in ("things", "floods", "lights", "goes"):
          raise DrawingError(problemsOf(error)) from error
        place = place[:cut + 1]
      holder = reached(given, place[:-1])
      if not isinstance(holder, dict | list):
        raise DrawingError(problemsOf(error)) from error
      leftOut.append(f"{'.'.join(str(part) for part in place)}: {json.dumps(holder[place[-1]])[:90]} ({problem['msg']})")
      del holder[place[-1]]
  raise DrawingError("more than two hundred things of it are not understood")


def reached(value, place):
  for part in place:
    if isinstance(value, dict) and part not in value or isinstance(value, list) and not (isinstance(part, int) and part < len(value)) or not isinstance(value, dict | list):
      return None
    value = value[part]
  return value


def readPlace(places, name):
  path = os.path.join(places, f"{name}.json")
  if not os.path.isfile(path):
    return None
  try:
    with open(path, "rb") as file:
      return Place.model_validate_json(file.read())
  except ValidationError as error:
    raise DrawingError(f"places/{name}.json: {problemsOf(error)}") from error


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
