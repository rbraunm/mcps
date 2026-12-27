"""Text that moves by its parts: how the letters, words or lines of a title arrive, leave, wander and are sung.

Each part of the text goes, one after another, from where `away` says to its place over `frames` frames (arrive), and back
out over the last frames of the shot (leave). between is how many frames later each part starts than the one before it, in
the order said. sung colours the text as it is sung: over each word, from `starts` to `ends` (frames of the shot, one a word; the next word's start where ends are
left out) or evenly over the shot, its colour goes from left to right into another. wander lets every part swing about its place.

Every number is worked out from the frame alone, so a moving title is the same in every render."""
import math
from fractions import Fraction
from typing import Self

from pydantic import field_validator, model_validator

from videoEdit.exactTime import ExactRatio
from videoEdit.expressions import randomOf
from videoEdit.keyframes import easings, mostFrames
from videoEdit.projectFiles import ProjectError
from videoEdit.strictModel import StrictModel

parts = ("letter", "word", "line", "whole")
orders = ("forwards", "backwards", "outwards", "inwards", "random")


def overshoot(share):
  back = share - 1
  return 1 + 2.7 * back ** 3 + 1.7 * back ** 2


def bounce(share):
  for start, low, high in ((0.0, 0.0, 1.0), (4 / 11, 0.75, 0.0), (8 / 11, 0.9375, 0.0), (10 / 11, 0.984375, 0.0)):
    if share < start + 4 / 11 * (1 if start == 0 else {4 / 11: 1, 8 / 11: 0.5, 10 / 11: 0.25}[start]):
      middle = {0.0: 0.0, 4 / 11: 6 / 11, 8 / 11: 9 / 11, 10 / 11: 10.5 / 11}[start]
      return 7.5625 * (share - middle) ** 2 + low
  return 1.0


ways = {**{name: (lambda share, eased=eased: float(eased(share))) for name, eased in easings.items()}, "overshoot": overshoot, "bounce": bounce}


class Away(StrictModel):
  """Where a part comes from, as against its place: moved, scaled and turned about its middle, at an opacity, blurred by
  nothing; lengths in shares of the text's size. drawn is the share of its outline that is drawn before it fills."""
  x: ExactRatio = Fraction(0)
  y: ExactRatio = Fraction(0)
  scale: ExactRatio = Fraction(1)
  rotation: ExactRatio = Fraction(0)
  opacity: ExactRatio = Fraction(0)
  scatter: ExactRatio = Fraction(0)
  drawn: bool = False


class Passage(StrictModel):
  frames: int
  between: ExactRatio
  order: str
  easing: str
  start: int = 0
  away: Away

  @model_validator(mode="after")
  def partsAreKnown(self) -> Self:
    if not 1 <= self.frames <= mostFrames or not 0 <= self.between <= mostFrames or not 0 <= self.start <= mostFrames:
      raise ValueError("a passage lasts a frame or more, and starts and follows on by none or more")
    if self.order not in orders or self.easing not in ways:
      raise ValueError(f"a passage goes in the order {list(orders)}, eased by {list(ways)}, got {self.order[:30]!r}, {self.easing[:30]!r}")
    return self


class Sung(StrictModel):
  colour: str
  starts: list[int] | None = None
  ends: list[int] | None = None

  @field_validator("colour")
  @classmethod
  def isAColour(cls, colour):
    if len(colour) != 7 or colour[0] != "#" or any(letter not in "0123456789abcdefABCDEF" for letter in colour[1:]):
      raise ValueError(f"a colour is #RRGGBB, got {colour[:20]!r}")
    return colour


class Wander(StrictModel):
  """How far a part swings, in shares of the text's size, and turns, in degrees; how many seconds a swing lasts."""
  amount: ExactRatio
  turning: ExactRatio
  seconds: ExactRatio


class TextMotion(StrictModel):
  by: str
  arrive: Passage | None = None
  leave: Passage | None = None
  sung: Sung | None = None
  wander: Wander | None = None

  @model_validator(mode="after")
  def partIsKnown(self) -> Self:
    if self.by not in parts:
      raise ValueError(f"a text moves by its {list(parts)}, got {self.by[:30]!r}")
    return self


third, half = Fraction(1, 3), Fraction(1, 2)
# What a motion's name alone gives: how the parts arrive, and by which.
named = {
  "fade": ("letter", {"frames": 10, "between": 1}, {}),
  "rise": ("letter", {"frames": 14, "between": 1, "easing": "easeOut"}, {"y": Fraction(3, 5)}),
  "drop": ("letter", {"frames": 18, "between": 1, "easing": "bounce"}, {"y": Fraction(-3, 2)}),
  "pop": ("letter", {"frames": 12, "between": 2, "easing": "overshoot"}, {"scale": Fraction(0), "opacity": Fraction(1)}),
  "typewriter": ("letter", {"frames": 1, "between": 2, "easing": "linear"}, {}),
  "words": ("word", {"frames": 12, "between": 5, "easing": "easeOut"}, {"y": third, "scale": Fraction(9, 10)}),
  "spin": ("letter", {"frames": 18, "between": 2, "easing": "easeOut"}, {"rotation": Fraction(-90), "scale": half}),
  "assemble": ("letter", {"frames": 20, "between": 0, "easing": "easeInOut", "order": "random"}, {"scatter": Fraction(4), "rotation": Fraction(60)}),
  "write": ("letter", {"frames": 24, "between": 3, "easing": "easeInOut"}, {"drawn": True, "opacity": Fraction(1)}),
}


def motion(name, by=None, leave=None, sung=None, starts=None, ends=None, wander=None, **given):
  """A motion by its name, each part of it changed where it is said."""
  if name is not None and name not in named:
    raise ProjectError(f"a text's motion is one of {list(named)}, got {name!r:.40}")
  if leave is not None and leave not in named:
    raise ProjectError(f"a text leaves by one of {list(named)}, got {leave!r:.40}")

  def passage(which, changed):
    unit, times, away = named[which]
    times = {"order": "forwards", "easing": "linear", **times, **{key: value for key, value in changed.items() if key in Passage.model_fields}}
    away = {**away, **{key: value for key, value in changed.items() if key in Away.model_fields}}
    return Passage(**{**times, "between": Fraction(times["between"])}, away=Away(**away))
  return TextMotion(by=by or (named[name or leave][0] if name or leave else "word" if wander is not None and sung is None else "letter"), arrive=None if name is None else passage(name, given),
    leave=None if leave is None else passage(leave, {}), sung=None if sung is None else Sung(colour=sung, starts=starts, ends=ends),
    wander=None if wander is None else Wander(amount=Fraction(wander), turning=Fraction(1, 2), seconds=Fraction(7)))


def ranks(order, count):
  """Which turn each of count parts takes."""
  middle = (count - 1) / 2
  if order == "forwards":
    return list(range(count))
  if order == "backwards":
    return [count - 1 - place for place in range(count)]
  if order == "random":
    found = sorted(range(count), key=lambda place: randomOf(place, 11))
  else:
    found = sorted(range(count), key=lambda place: abs(place - middle) if order == "outwards" else -abs(place - middle))
  turns = [0] * count
  for turn, place in enumerate(found):
    turns[place] = turn
  return turns


def stateOf(motion, place, count, frame, length, frameRate):
  """Where part place of count is on a frame of a shot of a length: x and y in shares of the size, scale, degrees, opacity,
  and the share of its outline that is drawn, or None where it is simply there."""
  x, y, scale, rotation, opacity, drawn = 0.0, 0.0, 1.0, 0.0, 1.0, None
  for passage, isIn in ((motion.arrive, True), (motion.leave, False)):
    if passage is None:
      continue
    turn = ranks(passage.order, count)[place]
    whole = passage.frames + float(passage.between) * (count - 1)
    start = (passage.start if isIn else length - passage.start - whole) + float(passage.between) * turn
    share = min(1.0, max(0.0, (frame + 1 - start) / passage.frames if isIn else (frame + 1 - start) / passage.frames))
    there = ways[passage.easing](share) if isIn else 1 - ways[passage.easing](share)
    away, left = passage.away, 1 - there
    x += left * (float(away.x) + float(away.scatter) * randomOf(2 * place, 5))
    y += left * (float(away.y) + float(away.scatter) * randomOf(2 * place + 1, 5) * 0.6)
    scale *= max(0.0, 1 + left * (float(away.scale) - 1))
    rotation += left * float(away.rotation) * (randomOf(place, 6) if away.scatter else 1)
    opacity *= min(1.0, max(0.0, 1 + left * (float(away.opacity) - 1)))
    if away.drawn and there < 1:
      drawn = max(0.0, there)
  if motion.wander is not None:
    turns = frame / float(frameRate) / float(motion.wander.seconds)
    x += float(motion.wander.amount) * math.sin(2 * math.pi * (turns + 0.37 * place)) * 0.6
    y += float(motion.wander.amount) * math.sin(2 * math.pi * (1.31 * turns + 0.61 * place))
    rotation += float(motion.wander.turning) * math.sin(2 * math.pi * (0.83 * turns + 0.23 * place))
  return x, y, scale, rotation, opacity, drawn


def moves(motion):
  return motion is not None
