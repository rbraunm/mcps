"""Effects: what is done to a layer's picture beyond its colour settings and looks, as a list on a shot or a track that is
worked through in its order, the shot's before the track's. Each is {"kind", "space", "values", "options"}: the values are
keyframed like any other (setKeyframes with effect1.amount, the number being the effect's place in the list), the options
are not.

space says when an effect is applied. picture: to the shot's own picture as it lies in the frame untransformed, before its
transform, so the effect goes along with it (a face that bends goes on bending while the shot is pushed in). frame: to the
layer as it lies in the frame, after its colour and its looks.

Lengths and places are in pixels of the timeline's frame, x to the right and y down from its top left corner; angles are in
degrees. What bends a picture shows what lies past its edge as in a mirror, or, with edges empty, as nothing. What is meant as light works on light where the layer's `light` says linear (compositor.py)."""
import re
from fractions import Fraction
from typing import Self

from pydantic import field_validator, model_validator

from videoEdit.exactTime import formatTime
from videoEdit.keyframes import Animated, levelsOf
from videoEdit.projectFiles import ProjectError
from videoEdit.strictModel import StrictModel

spaces = ("picture", "frame")
far = 65536
mostPins, mostEcho = 40, 12
pinValue = re.compile(r"\Apin([1-9][0-9]?)\.(x|y|toX|toY)\Z")


class Kind:
  """One kind of effect: what it does in a line, where it is usually applied, its values as {name: (what it is when left
  out, for a frame of a width and a height, lowest, highest)} and its options as {name: (usual, what it may be)}."""

  def __init__(self, does, space, values, options=None):
    self.does, self.space, self.values, self.options = does, space, values, options or {}


share = lambda usual, high=1: (lambda w, h: Fraction(usual), 0, high)
length = lambda part, high=far: (lambda w, h: Fraction(round(1000 * h * part), 1000), 0, high)
place = lambda across: ((lambda w, h: Fraction(w, 2)) if across else (lambda w, h: Fraction(h, 2)), -far, far)
number = lambda usual, low, high: (lambda w, h: Fraction(usual), low, high)
flag, whole = (True, False), int
beyond = ("mirror", ("mirror", "empty"))
kinds = {
  "softness": Kind("a diffusion filter before the lens: the light parts lay a soft veil over what is darker while the drawing stays sharp",
    "frame", {"amount": share("0.45"), "radius": length(1 / 36, 512)}),
  "halation": Kind("the red-orange rim film gives to bright things, where light passes the emulsion and comes back from its base",
    "frame", {"amount": share("0.25", 4), "threshold": share("0.6"), "radius": length(1 / 70, 512)}, {"colour": ("#FF4A1C", str)}),
  "aberration": Kind("red and blue drawn slightly larger and smaller than green, as a simple lens does towards its corners",
    "frame", {"amount": length(1 / 540, 200)}),
  "filmGrain": Kind("grain as film has it: soft clumps of a size, strongest in the middle tones, partly its own in every colour",
    "frame", {"amount": share("0.5", 4), "size": length(1 / 540, 64), "colour": share("0.35")}, {"seed": (1, whole)}),
  "celGrain": Kind("the fine grain of a photographed cel: alike in dark and light, and none in pure black and pure white", "frame",
    {"amount": share("0.19", 4), "size": length(1 / 900, 64), "colour": share("0.35")}, {"seed": (1, whole)}),
  "trails": Kind("the layer's earlier frames left behind, each fainter than the one after it", "frame",
    {"strength": share("0.6")}, {"count": (4, whole), "every": (1, whole)}),
  "defocus": Kind("out of focus as a lens is: every point becomes an even disc of the radius, so bright points become discs",
    "frame", {"radius": length(1 / 90, 256)}),
  "motionStreak": Kind("a smear along a line, as of a whip pan", "frame", {"length": length(1 / 12, 4096), "angle": number(0, -far, far)}),
  "rays": Kind("light streaming out of everything bright, evenly round it or, with a spread below 360, about an angle; or, from "
    "point, away from the centre", "frame", {"amount": share("0.7", 8), "threshold": share("0.7"), "reach": share("0.5"),
    "angle": number(0, -far, far), "spread": number(360, 0, 360), "centreX": place(True), "centreY": place(False)},
    {"from": ("bright", ("bright", "point")), "seed": (1, whole)}),
  "lightFrom": Kind("the light of another shot falling on this one, a fire on a wall or a beam on a face: what is lit gives it back by its own "
    "colour, and its edges towards the light catch a rim", "frame", {"amount": share("1", 16), "threshold": share("0.35"), "reach": length(1 / 6, 1024),
    "rim": share("1", 16), "rimWidth": length(1 / 90, 256)}, {"shot": (None, whole)}),
  "displace": Kind("every pixel pushed by a map: the brightness of another shot, or a drawn turbulence that wanders", "picture",
    {"across": length(1 / 60), "down": length(1 / 60), "size": length(1 / 6), "evolution": number(0, -far, far)},
    {"map": (None, whole), "seed": (1, whole), "edges": beyond}),
  "wave": Kind("the picture swaying in waves across one way", "picture", {"amount": length(1 / 90), "length": length(1 / 5),
    "phase": number(0, -far, far), "angle": number(0, -far, far)}, {"edges": beyond}),
  "twirl": Kind("the picture turned about a point, most at the point and not at all beyond the radius", "picture",
    {"angle": number(90, -3600, 3600), "radius": length(1 / 3), "centreX": place(True), "centreY": place(False)}, {"edges": beyond}),
  "bulge": Kind("the picture swollen about a point, or pinched below 0", "picture", {"amount": number("0.4", -1, 1), "radius": length(1 / 3),
    "centreX": place(True), "centreY": place(False)}, {"edges": beyond}),
  "lens": Kind("the bend of a wide lens: straight lines at the edges bow outwards, below 0 inwards", "frame",
    {"amount": number("0.15", -1, 1)}, {"edges": beyond}),
  "behind": Kind("the picture painted over from around where another shot, a part cut out of the same picture, shows it: what "
    "was behind that part when it moves away", "picture", {"grow": length(1 / 180, 512)}, {"shot": (None, whole)}),
  "corners": Kind("the picture's four corners, as it lies in the frame, pinned to four points: a screen, a page, a wall", "picture",
    {f"{side}{axis}": ((lambda w, h, right=right, bottom=bottom, axis=axis: Fraction(w * right if axis == "X" else h * bottom)), -far, far)
      for side, right, bottom in (("topLeft", 0, 0), ("topRight", 1, 0), ("bottomRight", 1, 1), ("bottomLeft", 0, 1)) for axis in "XY"}),
  "pins": Kind("a still bent a little, for hair, cloth, breathing or a tilt of the head: each pin holds a point of the picture (x, y) and carries it to another (toX, "
    "toY), and the picture between them turns and moves with as little stretching as it can; stiffness below 1 lets parts grow and shrink as well", "picture", {}, {"stiffness": ("1", str)}),
}


class Effect(StrictModel):
  kind: str
  space: str
  values: dict[str, Animated]
  options: dict[str, str | int | None]

  @field_validator("kind")
  @classmethod
  def isKnown(cls, kind):
    if kind not in kinds:
      raise ValueError(f"an effect is one of {list(kinds)}, got {kind[:60]!r}")
    return kind

  @property
  def pins(self):
    return sorted({int(pinValue.match(name).group(1)) for name in self.values}) if self.kind == "pins" else []

  def value(self, name):
    if name not in self.values:
      raise ProjectError(f"the values of this {self.kind} are {list(self.values)}, got {name[:60]!r}")
    return self.values[name]

  def setValue(self, name, keyframes):
    self.value(name)
    self.values[name] = keyframes

  @model_validator(mode="after")
  def partsAreItsKinds(self) -> Self:
    known = kinds[self.kind]
    if self.space not in spaces:
      raise ValueError(f"an effect's space is one of {list(spaces)}, got {self.space[:60]!r}")
    if self.kind == "pins":
      numbers = self.pins if all(pinValue.match(name) for name in self.values) else []
      if not 1 <= len(numbers) <= mostPins or len(self.values) != 4 * len(numbers):
        raise ValueError(f"pins are 1 to {mostPins}, each with x, y, toX and toY, as pin1.x; got {list(self.values)[:12]}")
      if self.space != "picture" or not re.match(r"\A(0|1|0?\.[0-9]+|0\.[0-9]+)\Z", self.options.get("stiffness") or ""):
        raise ValueError("pins bend a shot's own picture (space picture), with a stiffness from 0 to 1")
      bounds = {name: (-far, far) for name in self.values}
    else:
      if set(self.values) != set(known.values):
        raise ValueError(f"a {self.kind} has the values {list(known.values)}, got {list(self.values)[:20]}")
      bounds = {name: held[1:] for name, held in known.values.items()}
    if set(self.options) != set(known.options):
      raise ValueError(f"a {self.kind} has the options {list(known.options)}, got {list(self.options)[:20]}")
    for name, (low, high) in bounds.items():
      if any(not low <= level <= high for level in levelsOf(self.values[name])):
        raise ValueError(f"the {name} of a {self.kind} is from {formatTime(Fraction(low))} to {formatTime(Fraction(high))}, got "
          f"{[formatTime(level) for level in levelsOf(self.values[name])][:8]}")
    for name, (usual, allowed) in known.options.items():
      if self.options[name] not in allowed if isinstance(allowed, tuple) else not (self.options[name] == usual or type(self.options[name]) is allowed):
        raise ValueError(f"the {name} of a {self.kind} is {f'one of {list(allowed)}' if isinstance(allowed, tuple) else allowed.__name__}, got "
          f"{self.options[name]!r:.40}")
    if self.kind in ("behind", "lightFrom") and self.options["shot"] is None:
      raise ValueError("behind names, as its option shot, the part cut out of the same picture, and lightFrom the shot that gives the light")
    if self.kind == "trails" and not (1 <= self.options["count"] <= mostEcho and 1 <= self.options["every"] <= 24):
      raise ValueError(f"trails leave 1 to {mostEcho} frames behind, every 1 to 24, got {self.options}")
    if "colour" in self.options and not re.match(r"\A#[0-9A-Fa-f]{6}\Z", self.options["colour"] or ""):
      raise ValueError(f"a colour is #RRGGBB, got {self.options['colour']!r:.40}")
    return self


def usual(kind, size, given=None, options=None, space=None):
  """An effect of a kind with the values given and what it usually has for the others in a frame of a size."""
  if kind not in kinds:
    raise ProjectError(f"an effect is one of {list(kinds)}, got {kind!r:.60}")
  known, given, options = kinds[kind], given or {}, options or {}
  strays = [name for name in given if name not in known.values and kind != "pins"] + [name for name in options if name not in known.options]
  if strays:
    raise ProjectError(f"a {kind} takes {list(known.values) + list(known.options)}, got {strays}")
  values = {name: given.get(name, held[0](*size)) for name, held in known.values.items()} if kind != "pins" else dict(given)
  return Effect(kind=kind, space=space or known.space, values=values, options={name: options.get(name, held[0])
    for name, held in known.options.items()})
