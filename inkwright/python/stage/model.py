"""A shot said in a few lines: who is where and does what when, from where it is seen, and where the light comes from. Lengths are
head lengths of a man, x to the picture's right, y up, z away from us, the ground at 0; at is a frame."""
from typing import Annotated, Literal

from pydantic import Field

from artwork.curves import DrawingError
from artwork.models import Colour, Finite, Name, NotNegative, Share, Size, Strict

Spot = tuple[Finite, Finite] | tuple[Finite, Finite, Finite]
Frame = Annotated[Finite, Field(ge=0)]
Way = Literal["sudden", "steady", "slow", "cut"]
everyone = "everyone"
everyoneMissing = ('there is no people/everyone.json; it has to hold the poses anybody knows, at least how one stands: '
  '{"poses": [{"id": "stand"}]}')
# What of somebody a word can name, as in smith.rightHand.
bodyPlaces = ("head", "eyes", "mouth", "neck", "chest", "hips", "feet", "facing", "ahead", "headUp",
  *(f"{side}{part}" for side in ("left", "right") for part in ("Hand", "HandWay", "Shoulder", "Foot")))
Word = Literal["calm", "afraid", "rage", "grief", "laughing", "smile", "cold", "awe", "cry", "pain", "closed", "greed", "empty"]


def requireLook(who, person):
  if person.look is None:
    raise DrawingError(f"{who} has no look and cannot be shown on a stage: give people.{who} one, {{}} for a plain man without hair")


class Somewhere(Strict):
  """A place of the stage, where three bare numbers would be a direction."""
  place: tuple[Finite, Finite, Finite]


class Does(Strict):
  """What somebody has become by the frame at: a pose by name, a place he has come to, whom or what he faces and looks at, what his face
  says and what his hands have hold of; looks is a place by name, {"place": [x, y, z]}, or three bare numbers, which are a direction and not a place. He comes into it over the frames before: sudden in 4, steady in 12, slow all the time since what
  he did last, or over so many; walks lets him walk to the place;
  face is a word, or several and how much of each, with "trembles" beside them; mirrored does the pose with the other hand. What is not said stays."""
  at: Frame = 0
  pose: Name | None = None
  to: Spot | None = None
  walks: bool = False
  mirrored: bool | None = None
  faces: str | Finite | None = None
  looks: str | Somewhere | tuple[Finite, Finite, Finite] | None = None
  face: Word | dict[Word | Literal["trembles"], Share] | None = None
  hands: dict[Literal["left", "right"], str | tuple[Finite, Finite, Finite]] | None = None
  way: Way = "steady"
  over: Frame | None = None


class Becomes(Strict):
  """Somebody goes over into another person, every number of him on its way to that of the other: from the frame at, over so many frames,
  as far as share."""
  who: Name
  at: Frame = 0
  over: Annotated[Finite, Field(gt=0)] = 24
  share: Share = 1


class Somebody(Strict):
  """who is a person of people/, id his name in this shot when he is in it twice; tips lays him down: 90 on his back, -90 on his face,
  tipped about his feet; still: not even breath moves him; threads: black threads in the whites of his eyes."""
  who: Name
  id: Name | None = None
  stands: Spot = (0, 0)
  faces: str | Finite = "left"
  does: Annotated[list[Does], Field(min_length=1)] = [Does()]
  becomes: list[Becomes] = []
  still: bool = False
  threads: bool = False

  @property
  def called(self):
    return self.id or self.who


class Thing(Strict):
  """rod: a sword, staff or stave of a length held where it is said and pointing along, a direction of the stage or a way of whoever holds it; bow, a tall bow, upright
  where along does not say otherwise, its string drawn to to, with an arrow of a colour on it; once it is
  loosed the arrow flies along its line, or to the place flies, where it sticks; ribbon, from one place to another, sagging by slack; ball; what glows is lit by itself. from and until are frames."""
  what: Literal["rod", "bow", "ribbon", "ball"]
  id: Name | None = None
  at: str | tuple[Finite, Finite, Finite]
  to: str | tuple[Finite, Finite, Finite] | None = None
  along: Literal["ahead", "back", "up", "down", "left", "right"] | tuple[Finite, Finite, Finite] | None = None
  length: Size = 3
  thick: Size = 0.07
  slack: Finite = 0
  arrow: Colour | None = None
  loosed: Frame | None = None
  flies: str | tuple[Finite, Finite, Finite] | None = None
  colour: Colour = "#8a7a60"
  glows: bool = False
  since: Frame = 0
  until: Frame | None = None


class EyeKey(Strict):
  """From where it is seen by the frame at. on: whom, one or several, or a place; shows: how much of him fills the height of the picture, or
  a number of heads; side: from where, "front" of the stage, "left 25", "right 40", "behind", or of the person: "his front", "his left 30", "his back";
  height: at which height the eye is, a word or heads; aside, so many degrees further to the right, and lifts, higher;
  lens: how wide it sees; holds: where across the picture they are; roll tilts the
  picture. What is not said stays."""
  at: Frame = 0
  on: str | list[str] | tuple[Finite, Finite, Finite] | None = None
  shows: Literal["far", "wide", "whole", "knee", "waist", "bust", "face", "eyes"] | Size | None = None
  side: str | None = None
  height: Literal["ground", "knee", "waist", "chest", "eye", "above", "sky"] | Finite | None = None
  lens: Literal["wide", "normal", "long"] | Annotated[float, Field(ge=5, le=100)] | None = None
  holds: Literal["left", "center", "right"] | Annotated[float, Field(ge=-0.5, le=0.5)] | None = None
  roll: Finite | None = None
  aside: Finite = 0
  lifts: Finite = 0
  shakes: NotNegative = 0
  way: Way = "slow"


class Light(Strict):
  """from is where it comes from as seen from the middle of the stage; colour is its colour and dark says how black it is where it does not fall. palette names
  a palette of the project in their place: its light is the colour of the light, its shade what white becomes on the dark side, and drawn heads stand in it.
  reach: so many head lengths the light reaches over the place from where it burns; beyond, the place sinks into its shade. That is its lamp, a mark of the
  place (candle), somebody's place (smith.rightHand) or three numbers; without lamp the fires of the place and what glows on the stage; where there is neither,
  the people, or what the eye looks at. Without reach the light is everywhere, as the sun's is."""
  from_: Annotated[tuple[Finite, Finite, Finite], Field(alias="from")] = (-0.7, 0.6, -0.5)
  colour: Colour = "#ffffff"
  dark: Share = 0.75
  palette: Name | None = None
  reach: Size | None = None
  lamp: str | tuple[Finite, Finite, Finite] | None = None


class Stage(Strict):
  """place names the rough form of the place and states what it is like now; line says who stands left and who right of one another;
  goes and floods are for whoever paints the place and the light."""
  about: str = ""
  place: str | None = None
  states: list[str] = []
  line: list[Name] = []
  goes: list[dict[str, object]] = []
  floods: list[dict[str, object]] = []
  length: Annotated[int, Field(ge=1)]
  people: list[Somebody] = []
  things: list[Thing] = []
  eye: Annotated[list[EyeKey], Field(min_length=1)] = [EyeKey(shows="whole")]
  light: Light = Light()
  wind: tuple[Finite, Finite, Finite] = (0.15, 0, 0)

