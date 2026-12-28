"""A person as a body in space, and the poses he is put into. Lengths are in head lengths, angles in degrees."""
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from artwork.models import Finite, Name, NotNegative, Profile, Size, Strict
from stage.look import Look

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
  hipTurn: Angle = 100
  twist: Angle = 50
  lean: Angle = 75
  leanAside: Angle = 40
  arch: Angle = 70
  curl: Angle = 70
  bend: Angle = 60
  neckForward: Angle = 60
  neckBack: Angle = 45
  elbow: Angle = 148
  knee: Angle = 145
  headTurn: Angle = 85
  headUp: Angle = 80
  headDown: Angle = 60
  shoulderGives: NotNegative = 0.3
  armBack: Angle = 65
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
  faces. way names how the hand comes here from the pose before: past the ear and over the shoulder, low past the ribs, or wide round.
  shape: loose, as it hangs, a fist, open, round what it holds, or pointing."""
  at: str | Triple | None = None
  toward: Triple | None = None
  stretch: Annotated[float, Field(gt=0.2, le=1)] = 0.99
  elbow: Literal["down", "up", "out", "in", "back", "forward", "behind"] | Triple = "down"
  way: Literal["straight", "pastEar", "low", "wide"] = "straight"
  shape: Literal["loose", "fist", "open", "holds", "points"] = "fist"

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
  """sink: how much lower than the legs allow, or height: how high the hips are above the ground, to sit or kneel; forward and left: how far from the middle between the feet."""
  sink: NotNegative = 0.012
  height: Size | None = None
  forward: Finite = 0
  left: Finite = 0


class Eye(Strict):
  """From where he is seen: turn, how far the viewer has gone round him to the right; height, how high above the ground his eye is;
  distance, how far off. A near eye makes what comes towards it large; a low one lets him tower."""
  model_config = ConfigDict(extra="forbid", frozen=True)

  turn: Finite = 0
  height: Finite = 4.5
  distance: Annotated[float, Field(ge=3)] = 30


class BodyPose(Strict):
  """A pose by what is meant. facing is the way of the action, a side of the picture or an angle from the viewer to the
  picture's right; "forward" is that way everywhere below. hips turns the pelvis from it to his left, twist the chest from
  the pelvis. lean is of the trunk, forward and to his left; arch throws the chest out, below 0 it curls in; bend bows the spine
  aside, the chest to his left over hips thrust to his right. neck pushes the head forward and down between the shoulders, below 0 throws
  it back. force says what carries through the whole of him and how much: braced, his weight dropped and thrown back against what
  pulls; driven, hurled forward off the rear foot; reared, the back arched, the chest out, the head thrown back; ducked, the head driven
  down between the shoulders; wrung, the chest wound open against the hips; shrugged, the shoulders up at the jaw. look is a way or
  a place of the body; face are the settings of his drawn head; tips lays all of him down, 90 on his back and -90 on his face, rolls onto his left, and lifts
  him off the ground; eye is from where the pose is meant to be seen; tilt lays the head to his left. like takes everything not said here from another pose."""
  id: Name
  like: Name | None = None
  about: str = ""
  facing: Literal["left", "right", "viewer", "away"] | Finite = "viewer"
  hips: Finite = 0
  twist: Finite = 0
  bend: Finite = 0
  feet: dict[Side, Foot] = {}
  pelvis: Pelvis = Pelvis()
  lean: Pair = (0, 0)
  arch: Finite = 0
  neck: Finite = 0
  force: dict[Literal["braced", "driven", "reared", "ducked", "wrung", "shrugged"], Annotated[float, Field(ge=0, le=1.5)]] = {}
  look: str | Triple = "forward"
  tilt: Annotated[float, Field(ge=-40, le=40)] = 0
  hands: dict[Side, Hand] = {}
  face: dict[Name, Finite] = {}
  eye: Eye = Eye()
  tips: Finite = 0
  rolls: Finite = 0
  lifts: NotNegative = 0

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
  below, flaring and torn at its hem; collar: how high. dark is the style of the coat where the light does not fall, inside its line; without it that is black."""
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
  """dark: their style where the light does not fall; without it that is black."""
  style: Name
  dark: Name | None = None
  ease: NotNegative = 0.07


class Boots(Strict):
  """top: at which share of the shin they begin; dark: their style where the light does not fall, without it black."""
  style: Name
  dark: Name | None = None
  ease: NotNegative = 0.05
  top: Annotated[float, Field(ge=0, lt=0.9)] = 0.42


class Cloak(Strict):
  """A cloak that hangs from the shoulders: length, how far below them its hem is, in head lengths; torn, how ragged that hem; dark, its style where the
  light does not fall, without it black."""
  style: Name
  dark: Name | None = None
  length: Size = 4.6
  torn: NotNegative = 0.1


class Clothes(Strict):
  coat: Coat
  trousers: Trousers
  boots: Boots
  cloak: Cloak | None = None


class DrawnPart(Strict):
  """A drawing of a head or of a hand in one of the shapes a pose gives hands, joined at joint, a place in it. faces: which way it looks, from the viewer to the picture's right; rise: from how many
  degrees above his eyes it is seen. points: for a hand the direction it reaches in, for a head how far it is tilted, as drawn. For a head, says names the pose
  of the project that is each word of a face, standIns which of those words is shown for a word that has no pose yet, palette the light it stands in where the
  light of a slot names none, collar that it brings his collar, so that his own in space is left out, and said what the owner said of it, in their own
  words, nothing while they have not."""
  part: Name
  shows: Literal["head", "fist", "open", "loose", "holds", "points"]
  faces: Finite = 0
  rise: Finite = 0
  points: Finite = 0
  unitsPerHead: Size = 100
  set: dict[Name, Finite] = {}
  joint: Pair = (0, 0)
  palette: Name | None = None
  says: dict[Name, Name] = {}
  standIns: dict[Name, Name] = {}
  collar: bool = False
  said: str = ""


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
  """A person: how he is built, or whose build he shares, and the poses he is known in. What is left out is that of a man of seven and a half heads."""
  about: str = ""
  built: Name | None = None
  headLength: Size = 100
  bones: Bones = Bones()
  limits: Limits = Limits()
  volumes: Volumes = Volumes()
  skin: Skin | None = None
  clothes: Clothes | None = None
  drawn: list[DrawnPart] = []
  hung: list[Hung] = []
  poses: list[BodyPose] = []
  look: Look | None = None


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


# What each word of force adds, at 1, to a pose; twist and hips go the way they go already.
forces = {
  "braced": {"sink": 0.55, "forward": -0.55, "lean": -16, "neck": 12, "shrug": 0.5},
  "driven": {"sink": 0.35, "forward": 0.6, "lean": 18, "neck": 10, "heel": 40, "shrug": 0.35},
  "reared": {"arch": 42, "neck": -28, "lift": 45, "lean": -6},
  "ducked": {"neck": 34, "arch": -12, "shrug": 0.6},
  "wrung": {"twist": 26, "hips": -10},
  "shrugged": {"shrug": 1.0}}


def forced(pose, limits):
  """The pose with what its words of force do to all of him, as far as his joints go, and how far his shoulders rise and his look lifts."""
  added = {}
  for word, much in pose.force.items():
    for name, value in forces[word].items():
      added[name] = added.get(name, 0) + value * much
  within = lambda value, least, most: min(max(value, least), most)
  way = 1 if pose.twist + pose.hips >= 0 else -1
  rear = min(pose.feet, key=lambda side: pose.feet[side].at[0] if pose.feet[side].at else 0) if pose.feet else None
  feet = {side: foot.model_copy(update={"heel": min(80, foot.heel + (added.get("heel", 0) if side == rear else 0))}) for side, foot in pose.feet.items()}
  return pose.model_copy(update={"feet": feet, "pelvis": pose.pelvis.model_copy(update={"sink": pose.pelvis.sink + added.get("sink", 0), "forward": pose.pelvis.forward + added.get("forward", 0)}),
    "lean": (within(pose.lean[0] + added.get("lean", 0), -limits.lean, limits.lean), pose.lean[1]), "arch": within(pose.arch + added.get("arch", 0), -limits.curl, limits.arch),
    "neck": within(pose.neck + added.get("neck", 0), -limits.neckBack, limits.neckForward), "twist": within(pose.twist + way * added.get("twist", 0), -limits.twist, limits.twist),
    "hips": within(pose.hips + way * added.get("hips", 0), -limits.hipTurn, limits.hipTurn)}), added.get("shrug", 0), added.get("lift", 0)
