"""One registry of everything a session can ask for by name: the operations of an edit, the views of pictures and the
readings of inspect. A function becomes one by its decorator, and its name, its arguments with their types and defaults, and
its docstring are all there is to say: what a call is checked against, what discover finds and what it tells come from them.

  @operation("timing", "cut shorten lengthen")
  def trimShot(edit, shot: int, edge: Literal["start", "end"], frames: int): ...

  @view("shots", "movement zoom")
  def motion(project, timeline: str, shot: int): ...

  @reading("shots", "speed ramp retime")
  def shotTime(project, timeline: str, shot: int): ...

The first argument is what the call works on: an Editing for an operation, a ProjectContext for the others. An argument named
timeline is the call's timeline where it states none. A view returns {"file": the picture's path, ...what it says beside it}.
A module that holds some is named in editSurface/__init__.py."""
import dataclasses
import inspect
import json
import re
import types
import typing
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Literal

import pydantic
from pydantic import BeforeValidator, ConfigDict, WithJsonSchema

from videoEdit.exactTime import formatTime, parseTime
from videoEdit.projectFiles import ProjectError, problemsOf


def exactly(value):
  """A number as it is written: a JSON number by its own decimals, and a text as a decimal or a fraction."""
  if isinstance(value, bool):
    raise ValueError("a number is wanted, got true or false")
  return Fraction(Decimal(repr(value))) if isinstance(value, (int, float)) else parseTime(value)


Exact = Annotated[Fraction, BeforeValidator(exactly), WithJsonSchema({"type": ["number", "string"], "description":
  "a number, or text such as \"12.5\" or \"1001/30000\""})]
Point = Annotated[list[Exact], pydantic.Field(min_length=2, max_length=2)]
Rectangle = Annotated[list[Exact], pydantic.Field(min_length=4, max_length=4)]
Ripple = Literal["track", "all"]
shown = {Exact: "number", Point: "[x, y]", Rectangle: "[left, top, width, height]"}
kinds = ("operation", "view", "reading")
registered = {kind: {} for kind in kinds}
areas = {"timing": "placing, trimming, moving, speed", "layers": "tracks, transforms, opacity, masks, outputs", "colour": "colour, looks, cleaning, keys",
  "text": "titles and lyric lines", "sound": "gains, filters, mix", "project": "timelines, the library's notes, grades, styles", "shots": "single shots and frames",
  "sources": "logged clips", "song": "the song", "review": "what changed, what is left to look at", "music": "going with the sound"}


@dataclasses.dataclass(frozen=True)
class Registered:
  kind: str
  name: str
  area: str
  words: str
  function: object
  model: type

  @property
  def purpose(self):
    first = re.split(r"(?<=[.:;]) ", " ".join(self.function.__doc__.split()), maxsplit=1)[0].rstrip(".:;")
    return first.rpartition(" (")[0] if first.count("(") > first.count(")") else first

  @property
  def signature(self):
    """The arguments as a call states them, each with what it may be and what it is when left out."""
    told = []
    for name, field in self.model.model_fields.items():
      kind = kindOf(typing.get_type_hints(self.function, include_extras=True)[name])
      told.append(f"{name}: {kind}" if field.is_required() else f"{name}?: {kind}" if field.default is None
        else f"{name}: {kind} = {json.dumps(plain(field.default))}")
    return f"{self.name}({', '.join(told)})"

  def arguments(self, given):
    try:
      checked = self.model.model_validate(given)
    except pydantic.ValidationError as error:
      raise ProjectError(f"{problemsOf(error)}. It is {self.signature}") from error
    return {name: getattr(checked, name) for name in self.model.model_fields}


def kindOf(annotation):
  """A type in the words of a signature."""
  for known, word in shown.items():
    if annotation is known or annotation == known:
      return word
  if annotation is type(None):
    return "null"
  origin, parts = typing.get_origin(annotation), typing.get_args(annotation)
  if origin is Annotated:
    return kindOf(parts[0])
  if origin is Literal:
    return "|".join(json.dumps(part) for part in parts)
  if origin in (types.UnionType, typing.Union):
    return "|".join(kindOf(part) for part in parts if part is not type(None))
  if origin is list:
    return f"[{kindOf(parts[0])}, ...]"
  if origin is dict:
    return f"{{{kindOf(parts[0])}: {kindOf(parts[1])}}}"
  if isinstance(annotation, type) and issubclass(annotation, pydantic.BaseModel):
    hints = typing.get_type_hints(annotation, include_extras=True)
    return "{" + ", ".join(f"{name}{'' if field.is_required() else '?'}: {kindOf(hints[name])}" for name, field in annotation.model_fields.items()) + "}"
  return {int: "int", str: "text", bool: "bool", float: "number", dict: "{...}"}.get(annotation, str(annotation))


def registering(kind):
  def withPlace(area, words=""):
    if area not in areas:
      raise ValueError(f"an area is one of {list(areas)}, got {area}")

    def register(function):
      name, hints = function.__name__, typing.get_type_hints(function, include_extras=True)
      if name in registered[kind] or not function.__doc__:
        raise ValueError(f"the {kind} {name} is registered twice or has no docstring")
      parameters = list(inspect.signature(function).parameters.values())[1:]
      if kind == "operation" and {"op", "id", "timeline"} & {parameter.name for parameter in parameters}:
        raise ValueError(f"op, id and timeline are of every operation, and {name} takes one of them as its own")
      fields = {parameter.name: (hints[parameter.name], ... if parameter.default is inspect.Parameter.empty else parameter.default)
        for parameter in parameters}
      model = pydantic.create_model(name, __config__=ConfigDict(extra="forbid", strict=True, arbitrary_types_allowed=True), **fields)
      registered[kind][name] = Registered(kind, name, area, words, function, model)
      return function
    return register
  return withPlace


operation, view, reading = (registering(kind) for kind in kinds)


def find(kind, name):
  known = registered[kind]
  if name not in known:
    near = [other for other in known if name.lower() in other.lower() or other.lower() in name.lower()]
    raise ProjectError(f"there is no {kind} {name!r:.80}; " + (f"there is {', '.join(near)}" if near else f"discover finds them, "
      f"among {', '.join(sorted(known))}"))
  return known[name]


def called(kind, name, subject, given, timeline=None):
  """Calls a registered function with arguments as they were sent."""
  found = find(kind, name)
  if timeline is not None and "timeline" in found.model.model_fields and "timeline" not in given:
    given = {**given, "timeline": timeline}
  return found.function(subject, **found.arguments(given))


def plain(value):
  """A result as JSON has it: exact numbers as text, those no one would write by hand, as an eased value is, to six digits."""
  if isinstance(value, Fraction):
    isWritten = value.denominator <= 10000 or 120000 % value.denominator == 0
    return formatTime(value) if isWritten else f"{float(value):.6g}"
  if isinstance(value, pydantic.BaseModel):
    return value.model_dump(mode="json")
  if isinstance(value, dict):
    return {name: plain(member) for name, member in value.items()}
  if isinstance(value, (list, tuple, set)):
    return [plain(member) for member in value]
  return value
