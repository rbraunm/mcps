"""Keyframes: the one way a value of the timeline changes over frames. A value is a number, which it then is on
every frame, or a list of keyframes, at least one, in order of their frames. A keyframe holds a frame, the value on
that frame, and how the value goes on from there to the next keyframe. Before the first keyframe the value is the
first one's, from the last keyframe on the last one's.

The frames count frames of the timeline from the first frame of whatever owns the value: of a shot for a shot's
values, of the timeline for a track's. They are whole numbers and may lie before or after the owner's own frames.

Between a keyframe on frame f0 with value v0 and the next on f1 with v1, the value on frame f is
v0 + (v1 - v0) * e(x) with x = (f - f0) / (f1 - f0), worked out in exact fractions:

  hold       e(x) = 0
  linear     e(x) = x
  easeIn     e(x) = x * x
  easeOut    e(x) = 1 - (1 - x) * (1 - x)
  easeInOut  e(x) = x * x * (3 - 2 * x)
  bezier     the cubic Bezier curve through (0, 0), (x1, y1), (x2, y2) and (1, 1), its four numbers from 0 to 1:
             e(x) is the curve's y at the parameter t whose x is x, t being found by halving the range from 0 to 1
             bezierHalvings times and taking the lower end, so it is a multiple of 2 ** -bezierHalvings.

Every e runs from 0 to 1 without leaving that range, so a value never leaves the range between two keyframes.

In place of either an expression may give the value (expressions.py), on top of a number or keyframes as its base."""
import bisect
from fractions import Fraction
from typing import Annotated, Self

import numpy
from pydantic import AfterValidator, BeforeValidator, Discriminator, PlainSerializer, Tag, model_validator

from videoEdit.exactTime import ExactRatio, formatTime, parseTime
from videoEdit.expressions import Followed
from videoEdit.projectFiles import ProjectError
from videoEdit.strictModel import StrictModel

interpolations = ("hold", "linear", "easeIn", "easeOut", "easeInOut", "bezier")
bezierHalvings = 32
# The most frames a timeline runs for, and so the furthest a frame number lies from 0: a day at 240 frames a
# second. Every count of frames in a timeline file is held to it, so that none is a number no render could reach.
mostFrames = 24 * 60 * 60 * 240


class Keyframe(StrictModel):
  frame: int
  value: ExactRatio
  interpolation: str
  bezier: list[ExactRatio] | None

  @model_validator(mode="after")
  def interpolationIsKnown(self) -> Self:
    if not -mostFrames <= self.frame <= mostFrames:
      raise ValueError(f"a keyframe's frame lies within {mostFrames} frames of its owner's first, got {self.frame}")
    if self.interpolation not in interpolations:
      raise ValueError(f"a keyframe's interpolation is one of {list(interpolations)}, got {self.interpolation!r}")
    if (self.interpolation == "bezier") != (self.bezier is not None):
      raise ValueError("a keyframe has the four numbers x1, y1, x2, y2 of a Bezier curve when its interpolation is "
        "bezier, and only then")
    if self.bezier is not None and (len(self.bezier) != 4 or any(not 0 <= number <= 1 for number in self.bezier)):
      raise ValueError("a Bezier curve is four numbers x1, y1, x2, y2, each from 0 to 1, got "
        f"{[formatTime(number) for number in self.bezier]}")
    return self


def isKeyed(value):
  return isinstance(value, list)


def inOrder(value):
  if isKeyed(value):
    if not value:
      raise ValueError("a keyframed value has at least one keyframe")
    frames = [keyframe.frame for keyframe in value]
    if any(later <= earlier for earlier, later in zip(frames, frames[1:])):
      raise ValueError(f"a value's keyframes are in order of their frames, one a frame, got frames {frames}")
  return value


Stated = Annotated[Annotated[ExactRatio, Tag("number")] | Annotated[list[Keyframe], Tag("keyframes")],
  Discriminator(lambda value: "keyframes" if isKeyed(value) else "number"), AfterValidator(inOrder)]


class Driven(Followed):
  """A value an expression gives, on top of what base states."""
  base: Stated | None = None


def isDriven(value):
  return isinstance(value, Driven)


Animated = Annotated[Annotated[ExactRatio, Tag("number")] | Annotated[list[Keyframe], Tag("keyframes")]
  | Annotated[Driven, Tag("expression")], Discriminator(lambda value: "keyframes" if isKeyed(value) else "expression"
  if isinstance(value, (dict, Driven)) else "number"), AfterValidator(inOrder)]


def moment(frame):
  return Fraction(frame) if isinstance(frame, int) and not isinstance(frame, bool) else parseTime(frame)


def momentStated(frame):
  return int(frame) if frame.denominator == 1 else formatTime(frame)


class SoundKeyframe(Keyframe):
  """A keyframe of a sound's value, whose frame may be any time between two frames of the picture."""
  frame: Annotated[Fraction, BeforeValidator(moment), PlainSerializer(momentStated)]


AnimatedSound = Annotated[Annotated[ExactRatio, Tag("number")] | Annotated[list[SoundKeyframe], Tag("keyframes")]
  | Annotated[Driven, Tag("expression")], Discriminator(lambda value: "keyframes" if isKeyed(value) else "expression"
  if isinstance(value, (dict, Driven)) else "number"), AfterValidator(inOrder)]


def ofSound(value):
  """A value for a sound: keyframes set on whole frames as those of a sound, which may lie between two."""
  if not isKeyed(value):
    return value
  return [key if isinstance(key, SoundKeyframe) else SoundKeyframe(frame=key.frame, value=key.value, interpolation=key.interpolation, bezier=key.bezier)
    for key in value]


def bezierShare(curve, share):
  x1, y1, x2, y2 = curve
  along = lambda t, first, second: 3 * (1 - t) ** 2 * t * first + 3 * (1 - t) * t ** 2 * second + t ** 3
  low, high = Fraction(0), Fraction(1)
  for _ in range(bezierHalvings):
    middle = (low + high) / 2
    if along(middle, x1, x2) <= share:
      low = middle
    else:
      high = middle
  return along(low, y1, y2)


easings = {"linear": lambda share: share, "easeIn": lambda share: share * share,
  "easeOut": lambda share: 1 - (1 - share) * (1 - share), "easeInOut": lambda share: share * share * (3 - 2 * share)}


def eased(keyframe, share):
  """e(x) of a keyframe's interpolation."""
  if keyframe.interpolation == "hold":
    return Fraction(0)
  if keyframe.interpolation == "bezier":
    return bezierShare(keyframe.bezier, share)
  return easings[keyframe.interpolation](share)


def valueAt(value, frame, depth=0):
  """The value on a frame, or at a place between two, as an exact fraction."""
  if isDriven(value):
    return value.at(frame, lambda own: valueAt(value.base, own), depth)
  if not isKeyed(value):
    return value
  place = bisect.bisect_right([keyframe.frame for keyframe in value], frame)
  if place == 0:
    return value[0].value
  earlier = value[place - 1]
  if place == len(value) or earlier.frame == frame:
    return earlier.value
  later = value[place]
  return earlier.value + (later.value - earlier.value) * eased(earlier, Fraction(frame - earlier.frame,
    later.frame - earlier.frame))


def valuesOver(value, first, end):
  """The value on each of the frames first to end - 1."""
  if isDriven(value):
    return [valueAt(value, frame) for frame in range(first, end)]
  if not isKeyed(value) or end - 1 <= value[0].frame or first >= value[-1].frame:
    return [valueAt(value, first)] * (end - first)
  return [valueAt(value, frame) for frame in range(first, end)]


def levelsOf(value):
  """Every number a value is given as: its own, its keyframes', or what its expression gives on each frame of its owner
  (none before it has one). On no frame is it outside their range."""
  if isDriven(value):
    return [valueAt(value, frame) for frame in range(value.length)] if value.isBound else []
  return [keyframe.value for keyframe in value] if isKeyed(value) else [value]


def withKeyframe(value, keyframe):
  """The value with a keyframe set: in place of the one on its frame, as one more, or as the first of a value that
  was a number; of a value an expression gives, in the base the expression lies on."""
  if isDriven(value):
    return value.model_copy(update={"base": withKeyframe(Fraction(0) if value.base is None else value.base, keyframe)})
  kept = [other for other in value if other.frame != keyframe.frame] if isKeyed(value) else []
  return sorted([*kept, keyframe], key=lambda other: other.frame)


def withoutKeyframe(value, frame, what):
  if isDriven(value):
    return value.model_copy(update={"base": withoutKeyframe(value.base, frame, what)})
  frames = [keyframe.frame for keyframe in value] if isKeyed(value) else []
  if frame not in frames:
    raise ProjectError(f"{what} has no keyframe on frame {frame}; it has them on {frames}")
  if len(frames) == 1:
    raise ProjectError(f"{what} has one keyframe; setKeyframe without a frame makes it a number that never "
      "changes")
  return [keyframe for keyframe in value if keyframe.frame != frame]


def shifted(value, frames):
  """The value with its keyframes moved by a number of frames."""
  if isDriven(value):
    return value.model_copy(update={"base": None if value.base is None else shifted(value.base, frames), "shift": value.shift - frames})
  if not isKeyed(value):
    return value
  return [keyframe.model_copy(update={"frame": keyframe.frame + frames}) for keyframe in value]


def scaled(value, factor):
  """The value times a factor on every frame."""
  if isDriven(value):
    return value.model_copy(update={"expression": f"({value.expression}) * {float(factor)!r}"})
  if not isKeyed(value):
    return value * factor
  return [keyframe.model_copy(update={"value": keyframe.value * factor}) for keyframe in value]


def described(keyframes):
  """A value for a result: its number, its keyframes, or its expression with what it lies on."""
  if isDriven(keyframes):
    return {"expression": keyframes.expression, **({} if keyframes.base is None else {"base": described(keyframes.base)}),
      **({} if keyframes.shift == 0 else {"shift": keyframes.shift})}
  if not isKeyed(keyframes):
    return formatTime(keyframes)
  return [{"frame": momentStated(keyframe.frame), "value": formatTime(keyframe.value), "interpolation": keyframe.interpolation,
    **({} if keyframe.bezier is None else {"bezier": [formatTime(number) for number in keyframe.bezier]})}
    for keyframe in keyframes]


def levelsAt(value, positions):
  """A value at many places at once, in frames and parts of one, in double precision: a number where it never changes. An
  expression is worked out on whole frames, and between two it goes evenly."""
  if isDriven(value):
    first = int(numpy.floor(positions[0]))
    levels = [float(level) for level in valuesOver(value, first, int(numpy.ceil(positions[-1])) + 2)]
    return numpy.interp(positions, numpy.arange(first, first + len(levels)), levels)
  if not isKeyed(value) or len(value) == 1:
    return float(levelsOf(value)[0])
  frames, levels = numpy.array([float(key.frame) for key in value]), numpy.array([float(key.value) for key in value])
  if all(key.interpolation == "linear" for key in value):
    return numpy.interp(positions, frames, levels)
  place = numpy.clip(numpy.searchsorted(frames, positions, side="right") - 1, 0, len(value) - 1)
  found = levels[place]
  for number in numpy.unique(place[(positions >= frames[0]) & (place < len(value) - 1)]):
    inside = (place == number) & (positions >= frames[0])
    share = (positions[inside] - frames[number]) / (frames[number + 1] - frames[number])
    found[inside] = levels[number] + (levels[number + 1] - levels[number]) * easedShares(value[number], share)
  return found


def easedShares(keyframe, share):
  if keyframe.interpolation == "hold":
    return numpy.zeros(len(share))
  if keyframe.interpolation != "bezier":
    return easings[keyframe.interpolation](share)
  x1, y1, x2, y2 = (float(number) for number in keyframe.bezier)
  t = numpy.linspace(0, 1, 4097)
  along = lambda first, second: 3 * (1 - t) ** 2 * t * first + 3 * (1 - t) * t ** 2 * second + t ** 3
  return numpy.interp(share, along(x1, x2), along(y1, y2))
