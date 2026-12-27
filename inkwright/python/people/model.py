"""A person as a body in space, and the poses he is put into. Lengths are in head lengths, angles in degrees."""
from typing import Annotated, Literal

from pydantic import Field, model_validator

from artwork.models import Finite, Name, NotNegative, Profile, Size, Strict

Triple = tuple[Finite, Finite, Finite]
Pair = tuple[Finite, Finite]
Angle = Annotated[float, Field(ge=0, le=180)]
Side = Literal["left", "right"]


class Bones(Strict):
  """What never changes its length. The shoulders lie below and beside the foot of the neck, the hips beside the middle of the pelvis."""
  ankle: Size = 0.32
  heel: Size = 0.2
  foot: Size = 0.62
  toes: Size = 0.24
  shin: Size = 1.72
  thigh: Size = 1.86
  hip: Size = 0.36
  loin: Size = 1.0
  chest: Size = 1.25
  shoulder: tuple[Size, Size] = (0.26, 0.86)
  upperArm: Size = 1.38
  forearm: Size = 1.12
  hand: Size = 0.46
  neck: Size = 0.44


class Limits(Strict):
  """How far joints go. A shoulder gives by a length towards what the arm reaches for."""
  hipTurn: Angle = 90
  twist: Angle = 50
  lean: Angle = 75
  leanAside: Angle = 40
  arch: Angle = 45
  curl: Angle = 70
  elbow: Angle = 148
  knee: Angle = 145
  headTurn: Angle = 85
  headUp: Angle = 65
  headDown: Angle = 60
  shoulderGives: NotNegative = 0.3
  armBack: Angle = 55
  armAcross: Angle = 40


class Volumes(Strict):
  """What lies round the bones: for a limb its half thickness at shares of its length, for the trunk how far it goes aside
  and forward at shares of the way from the hips to the foot of the neck, for the head half axes aside, up and forward."""
  neck: Profile = [(0, 0.29), (1, 0.25)]
  girdle: Profile = [(0, 0.2), (0.5, 0.24), (1, 0.25)]
  blade: Profile = [(0, 0.34), (1, 0.27)]
  upperArm: Profile = [(0, 0.31), (0.4, 0.25), (1, 0.18)]
  forearm: Profile = [(0, 0.18), (0.25, 0.215), (1, 0.13)]
  thigh: Profile = [(0, 0.41), (0.35, 0.385), (1, 0.25)]
  shin: Profile = [(0, 0.24), (0.28, 0.265), (1, 0.15)]
  foot: Profile = [(0, 0.17), (0.7, 0.15), (1, 0.1)]
  trunk: Annotated[list[tuple[Finite, Size, Size]], Field(min_length=2)] = [(-0.08, 0.42, 0.36), (0.06, 0.58, 0.43), (0.22, 0.55, 0.39), (0.36, 0.53, 0.36),
    (0.58, 0.7, 0.45), (0.76, 0.8, 0.5), (0.9, 0.7, 0.42), (1, 0.36, 0.3)]
  skull: tuple[Size, Size, Size] = (0.37, 0.41, 0.46)
  face: tuple[Size, Size, Size] = (0.26, 0.34, 0.27)
  jaw: Profile = [(0, 0.1), (1, 0.085)]


class Hand(Strict):
  """Where a hand is, or which way the arm reaches and how much of its length it uses. at is a place of the body with an
  offset, "head+0,0.2,0.7": forward, up and out to the hand's own side, as the chest stands; or a place of the stage,
  forward, up and to his left of where he stands. toward is a direction of the stage. elbow says which way it points:
  out and in as the chest stands, behind straight behind the hand on the line from the other hand, the others by the way he
  faces. way names how the hand comes here from the pose before: past the ear and over the shoulder, low past the ribs, or wide round."""
  at: str | Triple | None = None
  toward: Triple | None = None
  stretch: Annotated[float, Field(gt=0.2, le=1)] = 0.99
  elbow: Literal["down", "up", "out", "in", "back", "forward", "behind"] | Triple = "down"
  way: Literal["straight", "pastEar", "low", "wide"] = "straight"
  shape: Literal["fist", "open"] = "fist"

  @model_validator(mode="after")
  def isSomewhere(self):
    if self.at is not None and self.toward is not None:
      raise ValueError("a hand is at a place or reaches toward one")
    return self


class Foot(Strict):
  """Where the ankle stands, forward and to his left of where he stands; toes: which way they point, from the way he faces
  to his left; heel: how far it is lifted; up: how high the foot is in the air."""
  at: Pair | None = None
  toes: Finite | None = None
  heel: Annotated[float, Field(ge=0, le=80)] = 0
  up: NotNegative = 0


class Pelvis(Strict):
  """sink: how much lower than the legs allow; forward and left: how far from the middle between the feet."""
  sink: NotNegative = 0.05
  forward: Finite = 0
  left: Finite = 0


class BodyPose(Strict):
  """A pose by what is meant. facing is the way of the action, a side of the picture or an angle from the viewer to the
  picture's right; "forward" is that way everywhere below. hips turns the pelvis from it to his left, twist the chest from
  the pelvis. lean is of the trunk, forward and to his left; arch throws the chest out, below 0 it curls in. look is a way or
  a place of the body; face are the settings of his drawn head; tilt lays the head to his left. like takes everything not said here from another pose."""
  id: Name
  like: Name | None = None
  about: str = ""
  facing: Literal["left", "right", "viewer", "away"] | Finite = "viewer"
  hips: Finite = 0
  twist: Finite = 0
  feet: dict[Side, Foot] = {}
  pelvis: Pelvis = Pelvis()
  lean: Pair = (0, 0)
  arch: Finite = 0
  look: str | Triple = "forward"
  tilt: Annotated[float, Field(ge=-40, le=40)] = 0
  hands: dict[Side, Hand] = {}
  face: dict[Name, Finite] = {}

  @model_validator(mode="after")
  def staysHimself(self):
    if self.like == self.id:
      raise ValueError("a pose is like another one")
    return self


class Skin(Strict):
  style: Name
  dark: Name


class Coat(Strict):
  """ease: how far the cloth stands off; belt: at which share of the way from hips to neck it is tied; skirt: how long it hangs
  below, flaring and torn at its hem; collar: how high. dark is the style of what glimmers in its black."""
  style: Name
  dark: Name | None = None
  beltStyle: Name
  toggle: Name | None = None
  ease: NotNegative = 0.07
  belt: Annotated[float, Field(gt=0, lt=0.6)] = 0.26
  skirt: Size = 1.5
  flare: NotNegative = 0.5
  torn: NotNegative = 0.06
  collar: NotNegative = 0.2


class Trousers(Strict):
  style: Name
  ease: NotNegative = 0.07


class Boots(Strict):
  """top: at which share of the shin they begin."""
  style: Name
  ease: NotNegative = 0.05
  top: Annotated[float, Field(ge=0, lt=0.9)] = 0.42


class Clothes(Strict):
  coat: Coat
  trousers: Trousers
  boots: Boots


class DrawnPart(Strict):
  """A drawing of a head or a hand, its 0,0 where it is joined. faces: which way it looks, from the viewer to the picture's right.
  points: for a hand the direction it reaches in, for a head how far it is tilted, as drawn."""
  part: Name
  shows: Literal["head", "fist", "open"]
  faces: Finite = 0
  points: Finite = 0
  unitsPerHead: Size = 100
  set: dict[Name, Finite] = {}


class Hung(Strict):
  """A thing that hangs at the belt, its 0,0 there: at, how far forward of what the trunk measures, how high, and how far to his left
  of it; along, which way it goes from there, as the pelvis stands; points: the direction it is drawn in."""
  id: Name
  part: Name
  at: Triple
  along: Triple
  points: Finite = 0
  unitsPerHead: Size = 100


class Person(Strict):
  """A person: how he is built, and the poses he is known in. What is left out is that of a man of seven and a half heads."""
  about: str = ""
  headLength: Size = 100
  bones: Bones = Bones()
  limits: Limits = Limits()
  volumes: Volumes = Volumes()
  skin: Skin | None = None
  clothes: Clothes | None = None
  drawn: list[DrawnPart] = []
  hung: list[Hung] = []
  poses: list[BodyPose] = []


def merged(pose, others):
  """The pose with what it takes over from the one it is like: a hand, a foot or the pelvis changes field by field."""
  seen, chain = {pose.id}, [pose]
  while chain[-1].like is not None:
    other = others.get(chain[-1].like)
    if other is None or other.id in seen:
      raise ValueError(f"{chain[-1].id} is like {chain[-1].like}, which {'is not there' if other is None else 'is like it in turn'}")
    seen.add(other.id)
    chain.append(other)
  result = {}
  for link in reversed(chain):
    for name, value in link.model_dump(exclude_unset=True).items():
      if name == "hands":
        value = {**result.get(name, {}), **{side: placed(result.get(name, {}).get(side, {}), hand) for side, hand in value.items()}}
      elif name == "feet":
        value = {**result.get(name, {}), **{side: {**result.get(name, {}).get(side, {}), **foot} for side, foot in value.items()}}
      elif name == "pelvis":
        value = {**result.get(name, {}), **value}
      result[name] = value
  result.pop("like", None)
  return BodyPose.model_validate(result)


def placed(before, now):
  kept = {name: value for name, value in before.items() if name not in ("at", "toward") or not {"at", "toward"} & set(now)}
  return {**kept, **now}
