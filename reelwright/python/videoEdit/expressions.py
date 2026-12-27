"""Expressions: a value of the timeline that follows from others instead of being keyframed. {"expression": "...", "base":
a number or keyframes or null, "shift": frames} stands wherever keyframes may stand.

An expression is one line of arithmetic, worked out anew for every frame. It is a small language of its own, read from
Python's grammar and nothing else of Python: numbers, + - * / % **, comparisons, `a if condition else b`, and, or, not,
and these names:

  value            what base gives on the frame, so that an expression can lie on top of keyframes
  frame, time      the frame counted from the shot's first (the timeline's for a track's or the camera's), and its seconds
  timelineFrame, timelineTime, length, width, height    the frame in the cut, its seconds, how many frames the owner lasts,
                   the timeline's frame
  shot(12).positionX, shot(12, -5).scale, track("V1").opacity, camera().positionX
                   a value of another shot, a track or the camera on the same frame of the cut, or so many frames earlier
  beat(), beat(2), bar()     how far the song has gone from its last beat to its next, 0 to 1 (beat(2): over every two);
                   needs the song's beat map
  sin(x), cos(x)   of x turns (1 is a full circle), so sin(time / 2) sways once in two seconds
  abs min max floor round sqrt pow clamp(x, low, high) mix(a, b, share) smooth(low, high, x) step(edge, x)
  pulse(x)         1 where x is a whole number, falling to 0 by the next: pulse(beat()) is a flash on every beat
  noise(x, seed)   a smooth wander between -1 and 1 that is the same in every render; random(n, seed) one number from -1 to
                   1 for a whole n

There is no clock, no file, no chance that is not seeded and no memory of the frame before, so a frame is the same however
the cut is parted. The result is kept to a millionth."""
import ast
import hashlib
import math
import weakref
from fractions import Fraction
from typing import Self

from pydantic import ConfigDict, PrivateAttr, model_validator

from videoEdit.projectFiles import ProjectError
from videoEdit.strictModel import StrictModel

longestExpression = 2000
kept = 1000000
deepest = 40


def spun(turned):
  return lambda x: turned(2 * math.pi * x)


def randomOf(n, seed=0):
  digest = hashlib.sha256(f"reelwright {seed} {math.floor(n)}".encode("ascii")).digest()
  return int.from_bytes(digest[:6], "big") / 2 ** 47 - 1


def noiseOf(x, seed=0):
  low = math.floor(x)
  share = x - low
  share = share * share * share * (share * (6 * share - 15) + 10)
  return randomOf(low, seed) * (1 - share) + randomOf(low + 1, seed) * share


def held(x, low, high):
  return max(low, min(high, x))


def smoothed(low, high, x):
  share = held((x - low) / (high - low), 0.0, 1.0)
  return share * share * (3 - 2 * share)


functions = {"sin": spun(math.sin), "cos": spun(math.cos), "abs": abs, "min": min, "max": max, "floor": math.floor,
  "round": lambda x: math.floor(x + 0.5), "sqrt": math.sqrt, "pow": math.pow, "clamp": held, "mix": lambda a, b, share: a + (b - a) * share,
  "smooth": smoothed, "step": lambda edge, x: 1.0 if x >= edge else 0.0, "pulse": lambda x: (1 - (x - math.floor(x))) ** 3,
  "noise": noiseOf, "random": randomOf}
ofTheOwner = ("value", "frame", "time", "timelineFrame", "timelineTime", "length", "width", "height")
reached = ("shot", "track", "camera")
ofTheSong = ("beat", "bar")
arithmetic = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
  ast.Mod: lambda a, b: a % b, ast.Pow: lambda a, b: a ** b}
comparisons = {ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
  ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}


def read(text):
  """An expression's tree, checked to hold nothing but the language."""
  if not 0 < len(text) <= longestExpression:
    raise ValueError(f"an expression is 1 to {longestExpression} characters of text")
  try:
    tree = ast.parse(text.strip(), mode="eval").body
  except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
    raise ValueError(f"the expression {text[:200]!r} does not read as one line of arithmetic: {error}") from error
  known = [*ofTheOwner, *(f"{name}()" for name in (*functions, *reached, *ofTheSong))]

  def checked(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float) and abs(node.value) < 1e9:
      return
    if isinstance(node, ast.Name) and node.id in ofTheOwner:
      return
    if isinstance(node, ast.BinOp) and type(node.op) in arithmetic:
      return checked(node.left), checked(node.right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd, ast.Not)):
      return checked(node.operand)
    if isinstance(node, ast.BoolOp):
      return [checked(part) for part in node.values]
    if isinstance(node, ast.Compare) and all(type(op) in comparisons for op in node.ops):
      return [checked(part) for part in (node.left, *node.comparators)]
    if isinstance(node, ast.IfExp):
      return checked(node.test), checked(node.body), checked(node.orelse)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords and node.func.id in (*functions, *ofTheSong):
      return [checked(part) for part in node.args]
    if isinstance(node, ast.Attribute):
      names, base = [node.attr], node.value
      while isinstance(base, ast.Attribute):
        names, base = [base.attr, *names], base.value
      if isinstance(base, ast.Call) and isinstance(base.func, ast.Name) and base.func.id in reached and not base.keywords:
        what, arguments = base.func.id, base.args
        named = isinstance(arguments[0], ast.Constant) if arguments else what == "camera"
        if named and (what == "camera" or isinstance(arguments[0].value, int if what == "shot" else str)):
          return [checked(part) for part in (arguments if what == "camera" else arguments[1:])]
    raise ValueError(f"the expression {text[:200]!r} holds {ast.unparse(node)[:80]!r}, which is none of its language: numbers, "
      f"+ - * / % **, comparisons, if and else, {', '.join(known)}, and a value reached as shot(12).positionX")
  checked(tree)
  return tree


# The numbers a value may be, where its name says so; an expression that leaves them stops the render with the frame.
limits = {"opacity": (0, 1), "scale": (Fraction(1, 64), 64), "zoom": (Fraction(1, 64), 64), "speed": (-100, 100),
  "cropLeft": (0, 8192), "cropTop": (0, 8192), "cropRight": (0, 8192), "cropBottom": (0, 8192)}
living = weakref.WeakSet()


class Followed(StrictModel):
  """A value that an expression gives on every frame (keyframes.Driven, which says what base may be). shift is how many
  frames were taken off its owner's head since it was written (put on, below 0), so that every frame keeps its number."""
  model_config = ConfigDict(extra="forbid", strict=True, arbitrary_types_allowed=True)
  expression: str
  shift: int = 0
  _tree: object = PrivateAttr(None)
  _owner: object = PrivateAttr(None)
  _known: dict = PrivateAttr(default_factory=dict)

  @model_validator(mode="after")
  def isOfTheLanguage(self) -> Self:
    self._tree = read(self.expression)
    living.add(self)
    return self

  __hash__ = object.__hash__

  def bind(self, timeline, start, length, what, name):
    """Tells the value whose it is: the timeline, the frame of it its frames count from, how many frames that lasts, and
    what to call it."""
    self._owner, self._known = (weakref.ref(timeline), start, length, what, limits.get(name.rsplit(".", 1)[-1])), {}

  @property
  def isBound(self):
    return self._owner is not None and self._owner[0]() is not None

  @property
  def length(self):
    return self._owner[2]

  def at(self, frame, below, depth=0):
    """The value on a frame of its owner, whole or between two; below gives what base holds on a frame."""
    if frame in self._known:
      return self._known[frame]
    if not self.isBound:
      raise ProjectError(f"the expression {self.expression[:80]!r} stands outside a timeline")
    timeline, start, length, what, within = self._owner[0](), *self._owner[1:]
    if depth > deepest:
      raise ProjectError(f"{what} follows from itself through the values its expression reaches")
    own = frame + self.shift
    names = {"value": lambda: float(below(frame)) if self.base is not None else 0.0, "frame": lambda: float(own),
      "time": lambda: float(own / timeline.frameRate), "timelineFrame": lambda: float(start + frame),
      "timelineTime": lambda: float((start + frame) / timeline.frameRate), "length": lambda: float(length),
      "width": lambda: float(timeline.width), "height": lambda: float(timeline.height)}

    def other(node):
      parts, base = [node.attr], node.value
      while isinstance(base, ast.Attribute):
        parts, base = [base.attr, *parts], base.value
      kind, arguments, name = base.func.id, base.args, ".".join(parts)
      delay = arguments[1:] if kind != "camera" else arguments
      there = start + frame + (Fraction(worked(delay[0])).limit_denominator(1000) if delay else 0)
      if kind == "shot":
        owner = timeline.located(arguments[0].value)[1]
        there -= owner.start
      else:
        owner = timeline.track(arguments[0].value) if kind == "track" else timeline.camera
        if owner is None:
          raise ProjectError(f"{what} follows the camera, and the timeline has none")
      from videoEdit import keyframes
      return float(keyframes.valueAt(owner.value(name), there, depth + 1))

    def worked(node):
      if isinstance(node, ast.Constant):
        return float(node.value)
      if isinstance(node, ast.Name):
        return names[node.id]()
      if isinstance(node, ast.BinOp):
        return arithmetic[type(node.op)](worked(node.left), worked(node.right))
      if isinstance(node, ast.UnaryOp):
        level = worked(node.operand)
        return -level if isinstance(node.op, ast.USub) else level if isinstance(node.op, ast.UAdd) else float(not level)
      if isinstance(node, ast.BoolOp):
        found = [worked(part) for part in node.values]
        return float(all(found) if isinstance(node.op, ast.And) else any(found))
      if isinstance(node, ast.Compare):
        parts = [worked(part) for part in (node.left, *node.comparators)]
        return float(all(comparisons[type(op)](first, second) for op, first, second in zip(node.ops, parts, parts[1:])))
      if isinstance(node, ast.IfExp):
        return worked(node.body if worked(node.test) else node.orelse)
      if isinstance(node, ast.Attribute):
        return other(node)
      arguments = [worked(part) for part in node.args]
      if node.func.id in ofTheSong:
        return timeline.songPlace(node.func.id, start + frame, *arguments)
      return float(functions[node.func.id](*arguments))
    try:
      level = worked(self._tree)
    except (ArithmeticError, ValueError, TypeError) as error:
      raise ProjectError(f"{what} on its frame {float(frame):g}: the expression {self.expression[:120]!r} cannot be worked out: {error}"
        ) from error
    if isinstance(level, complex) or not math.isfinite(level) or abs(level) > 1e7:
      raise ProjectError(f"{what} on its frame {float(frame):g}: the expression {self.expression[:120]!r} gives {level}")
    if within is not None and not within[0] <= level <= within[1]:
      raise ProjectError(f"{what} is from {float(within[0]):g} to {within[1]}, and on its frame {float(frame):g} the expression "
        f"{self.expression[:120]!r} gives {level:g}")
    self._known[frame] = Fraction(round(level * kept), kept)
    return self._known[frame]
