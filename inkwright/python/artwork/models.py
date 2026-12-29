"""What the files of a project hold. A value that is left out has the default given here and is not written."""
import json
import math
import re
from typing import Annotated, Literal

import numpy
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from artwork.curves import DrawingError, parseKnot, parsePiece, parsePlace
from landscapes.outlines import checkOutline, plainKnot

nameRule = "letters and digits, starting with a letter"
namePattern = re.compile(r"\A[A-Za-z][A-Za-z0-9]{0,63}\Z")
colourPattern = re.compile(r"\A#[0-9a-f]{6}\Z")
longestLine = 116


def checked(parse):
  def check(text):
    try:
      parse(text)
    except DrawingError as error:
      raise ValueError(str(error)) from error
    return text
  return AfterValidator(check)


def named(text):
  if not namePattern.match(text):
    raise ValueError(f"a name is {nameRule}, got {text!r}")
  return text


def placedWithin(text):
  for mark in text.split("."):
    named(mark)
  return text


def versioned(text):
  character, separator, version = text.partition(".")
  named(character)
  if not separator or not namePattern.match(version):
    raise ValueError(f"a version of a character is written character.version, got {text!r}")
  return text


def rising(profile):
  shares = [share for share, _ in profile]
  if not shares or shares != sorted(set(shares)) or shares[0] < 0 or shares[-1] > 1:
    raise ValueError(f"a profile is [share of the length, value] pairs with shares rising from 0 to 1, got {profile}")
  return profile


def coloured(text):
  if not colourPattern.match(text):
    raise ValueError(f"a colour is # and six lower-case hexadecimal digits, got {text!r}")
  return text


Finite = Annotated[float, Field(allow_inf_nan=False)]
Size = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NotNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Share = Annotated[float, Field(ge=0, le=1)]
Name = Annotated[str, AfterValidator(named)]
# A part placed in a part: its mark, and through the parts it lies in where it lies deeper, arm.forearm.hand.
MarkPath = Annotated[str, AfterValidator(placedWithin)]
Place = Annotated[str, checked(parsePlace)]
# Nearly every knot is two plain numbers, which one look tells.
Knot = Annotated[str, checked(lambda text: plainKnot.fullmatch(text) or parseKnot(text))]
Piece = Annotated[str, checked(parsePiece)]
Profile = Annotated[list[tuple[Finite, Finite]], AfterValidator(rising)]
Colour = Annotated[str, AfterValidator(coloured)]
Version = Annotated[str, AfterValidator(versioned)]
Pieces = Annotated[list[Piece], Field(min_length=1)]


class Strict(BaseModel):
  model_config = ConfigDict(extra="forbid")


class Path(Strict):
  """Tension pulls the whole line straighter between its knots, as cloth and leather want; a knot's own comes on top."""
  knots: Annotated[list[Knot], Field(min_length=2)]
  closed: bool = False
  tension: Annotated[float, Field(ge=1, le=20)] = 1


class Control(Strict):
  """Drives any values of the part: each key holds what they are when the control stands there. At rest they are as the
  part itself states them, and between keys they pass evenly from one to the next."""
  rest: Finite
  least: Finite
  most: Finite
  keys: dict[str, dict[str, object]]
  about: str = ""


class Ellipse(Strict):
  kind: Literal["ellipse"]
  at: Place
  width: Size
  height: Size
  turn: Finite = 0


class Blade(Strict):
  kind: Literal["blade"]
  at: Place
  turn: Finite
  length: Size
  bend: Finite
  late: Share = 0
  taperLate: Annotated[float, Field(ge=1, le=6)] = 1
  rootWidth: Size
  pointWidth: Size
  pointLength: Size
  pointRoundness: Annotated[float, Field(ge=1, le=6)] = 2
  tipSide: Annotated[float, Field(ge=-1, le=1)] = 0


class Band(Strict):
  kind: Literal["band"]
  along: Piece
  widths: Profile


class Beside(Strict):
  kind: Literal["beside"]
  along: Piece
  by: Profile


class Between(Strict):
  kind: Literal["between"]
  first: Piece
  second: Piece
  share: Profile


Construction = Annotated[Ellipse | Blade | Band | Beside | Between, Field(discriminator="kind")]


class Mark(Strict):
  """Its colour may be on the way from its style toward another; how far it has passed is a value a control can drive."""
  id: Name
  style: Name | None = None
  toward: Name | None = None
  passed: Share = 0
  clip: list[Name] = []
  soft: NotNegative = 0
  opacity: Share = 1
  shift: tuple[Finite, Finite] = (0, 0)
  when: dict[Name, tuple[Finite, Finite]] = {}


class Stroke(Mark):
  kind: Literal["stroke"]
  along: Pieces
  widths: Profile
  weight: NotNegative = 1
  pen: Name | None = None
  closed: bool = False


class Edge(Strict):
  """The character of an outline: torn along turn as wind tears cloud, broken as rock, brushed as by a loaded brush."""
  rule: Literal["torn", "broken", "brushed"]
  size: Size
  turn: Finite = 0


class Fill(Mark):
  """edge gives its outline a character, as cloud, cloth and rock have theirs, alike on every frame."""
  kind: Literal["fill"]
  within: Pieces
  holes: list[Pieces] = []
  edge: Edge | None = None


class Paint(Mark):
  """Painted pixels, a picture of the media folder, laid with its middle at a place; soft puts it out of focus."""
  kind: Literal["paint"]
  media: str
  at: Place
  unitsPerPixel: Size
  turn: Finite = 0


class Placed(Mark):
  """Another part, placed by its own origin. One that rides stands on a spot along a line and turns with the line: its
  turn is then measured from the direction the line runs in there. Its opacity fades each of its marks; a palette
  gives its styles other colours."""
  kind: Literal["part"]
  part: Name
  at: Place = "0,0"
  scale: Size = 1
  stretch: Size = 1
  turn: Finite = 0
  rides: bool = False
  flip: bool = False
  poses: list[Name] = []
  set: dict[Name, Finite] = {}
  swap: dict[MarkPath, Name] = {}
  palette: Name | None = None


AnyMark = Annotated[Stroke | Fill | Paint | Placed, Field(discriminator="kind")]


class Source(Strict):
  """Where a thing was drawn from: a reference and the window of it, in the drawing's units."""
  reference: Name
  window: tuple[Finite, Finite, Size, Size]


Garment = Literal["coat", "collar", "trim", "shirt", "cloak"]


class Seen(Strict):
  """From where a head is drawn: side is which way it looks, 0 at us and 90 to the picture's right, rise how many degrees we stand above its eyes.
  tilt how far it leans clockwise as drawn; waves names the marks of it that go with the wind; collar says which of its marks are cloth, and of what of his clothes."""
  side: Finite
  rise: Finite = 0
  tilt: Finite = 0
  collar: dict[Name, Garment] = {}
  waves: list[Name] = []


class Part(Strict):
  """A drawing. version, as in rand.falme, says that it shows a character as he is in one part of the story alone."""
  about: str = ""
  drawnFrom: Source | None = None
  controls: dict[Name, Control] = {}
  points: dict[Name, Place] = {}
  paths: dict[Name, Path] = {}
  constructions: dict[Name, Construction] = {}
  marks: list[AnyMark] = []
  version: Version | None = None
  seen: Seen | None = None


class Texture(Strict):
  """Uneven colour laid into a style: how much lighter and darker, over spots of what size, drawn out along a
  direction. The seed says which."""
  strength: Share
  size: Size
  drawnOut: Annotated[float, Field(ge=1)] = 1
  turn: Finite = 0
  seed: Annotated[int, Field(ge=0)]


class Style(Strict):
  colour: Colour
  texture: Texture | None = None


class Pen(Strict):
  """How a hand draws: the widths of a stroke are its own times what the pen does to them. Lean makes a line heavier
  where its right side faces the light, which is where an outline drawn clockwise lies in the shadow, and lighter on
  the other side. At corners and at its ends a line comes down to a share of its width, over a reach, and uneven lets
  it swell and thin by itself, over spots of a size. Dry frays its two edges, each by itself, by a share of its width, as
  a brush running out of ink on rough paper."""
  model_config = ConfigDict(extra="forbid", frozen=True)

  weight: NotNegative = 1
  light: Finite = -120
  lean: Share = 0
  corners: Share = 1
  ends: Share = 1
  reach: Size = 10
  uneven: Share = 0
  spots: Size = 20
  dry: Share = 0


class Sheet(Strict):
  """A picture: a frame in its own units with parts placed in it."""
  about: str = ""
  frame: tuple[Finite, Finite, Size, Size]
  ground: Name | None = None
  marks: list[AnyMark] = []


class Flame(Strict):
  """One narrow flame, as on a candle: the place of its foot, how high and how broad it is."""
  at: tuple[Finite, Finite]
  height: Size
  width: Size


class Fire(Strict):
  """A living fire. What burns is shapes, closed outlines "x,y x,y! ...", or the outline of a part, and a flame if there is
  one. size is how high the tallest tongues shoot, broad how broad a tongue is of that, density how many there are, rise how
  many times its size the fire climbs in a second, towards which way it goes, sway how far tongues bend. most is a place where most of them
  stand, as the point of a blade. tones are styles from
  the outermost to the heart. After cycle drawings, twelve to a second, it begins again."""
  about: str = ""
  shapes: list[Annotated[str, checked(checkOutline)]] = []
  of: Name | None = None
  flame: Flame | None = None
  size: Size
  broad: Annotated[float, Field(gt=0.05, le=1)] = 0.3
  density: Size = 1
  rise: Size = 2.2
  towards: Finite = -90
  sway: Share = 0.2
  most: tuple[Finite, Finite] | None = None
  tones: Annotated[list[Name], Field(min_length=2, max_length=4)]
  cycle: Annotated[int, Field(ge=4, le=240)] = 36
  seed: Annotated[int, Field(ge=0)] = 0

  @model_validator(mode="after")
  def burnsSomething(self):
    if bool(self.shapes) and self.of is not None or not (self.shapes or self.of or self.flame):
      raise ValueError("a fire burns shapes or the outline of a part, has a flame, or both")
    return self


class Drawing(Strict):
  """What a column shows from a frame on, until its next one: a part at a setting, with other drawings swapped in for
  parts placed in it, a fire, which goes on drawing by drawing, or nothing."""
  frame: Annotated[int, Field(ge=0)]
  part: Name | None = None
  fire: Name | None = None
  poses: list[Name] = []
  set: dict[Name, Finite] = {}
  swap: dict[MarkPath, Name] = {}

  @model_validator(mode="after")
  def showsOne(self):
    if self.part is not None and self.fire is not None:
      raise ValueError("a drawing shows a part or a fire")
    return self


class Swap(Strict):
  """From a frame on, another drawing in the place of a placed part, or with None the part's own again."""
  frame: Annotated[int, Field(ge=0)]
  part: Name | None

def spaced(value):
  if isinstance(value, str) and value not in ("hold", "even", "ease", "in", "out"):
    raise ValueError(f"the way to the next key is hold, even, ease, in, out or four numbers of a curve, got {value!r}")
  if not isinstance(value, str) and not (0 <= value[0] <= 1 and 0 <= value[2] <= 1):
    raise ValueError(f"a curve [x1, y1, x2, y2] has its x from 0 to 1, got {value}")
  return value


Way = Annotated[str | tuple[Finite, Finite, Finite, Finite], AfterValidator(spaced)]


class Key(Strict):
  """A value at a frame and how it goes on to the next: held, evenly, easing out of this and into that one, only into
  it (out), only out of this one (in), or by a curve that may overshoot."""
  frame: Annotated[int, Field(ge=0)]
  value: Finite
  way: Way = "ease"


Keys = Annotated[list[Key], Field(min_length=1)]


class ColourKey(Strict):
  """A colour at a frame and how it goes on to the next, as a Key does."""
  frame: Annotated[int, Field(ge=0)]
  value: Colour
  way: Way = "ease"


class LightEdge(Strict):
  """An edge of light on a column: along its outline where that turns toward a light of the shot's landscape, width wide in
  the shot's units. It has the light's colour, comes and goes with its amount and breathes with it, and fades as the light
  does toward its reach. toward, across and down, is the way to a light that has no place."""
  light: Name
  width: Size = 3
  toward: tuple[Finite, Finite] | None = None


class GroundShadow(Strict):
  """The shadow a column throws on the ground away from a light of the shot's landscape: what the column shows, laid down
  from where its pivot stands, long times its height to the side away from the light and down times its height down the
  picture. dark is how dark it is while the light is whole; it comes and goes with the light, however far that reaches. soft spreads its
  edge, in the shot's units. toward, across and down, is the way to a light that has no place."""
  light: Name
  long: Size = 0.5
  down: Size = 0.12
  dark: Share = 0.6
  soft: NotNegative = 2
  toward: tuple[Finite, Finite] | None = None


class Column(Strict):
  """One layer of a shot: its drawings with the frames they are exposed from, and what moves meanwhile. Moves are keys
  of x, y, scale, stretch, turn, opacity, left (how much of a fire there is, 1 to 0), passed (how far its colours have gone to
  the style toward names, 0 to 1: a light going off it or coming onto it) or set.<control>, looked up anew every on frames, so that a layer moves on ones, twos
  or threes. It is turned and scaled about its pivot, a place of the part's own units, which then lies at x, y. swaps
  exchanges drawings inside it at frames of their own, as mouths are; redrawn has its lines drawn anew, a little
  otherwise, every so many frames, which keeps a held drawing alive. A palette gives its styles other colours, for
  another light. depth is how far away it stands in the shot's landscape, and moves it as the landscape moves there; behind names
  the part of the landscape it stands next behind, where it is deeper in it than the other columns. isLight:
  it is what gives light, fire or a beam, and is handed to an editor as such. edges are the edges of light that lights of the
  landscape put on it, shadows what it throws on the ground away from them."""
  id: Name
  drawings: Annotated[list[Drawing], Field(min_length=1)]
  moves: dict[str, Keys] = {}
  swaps: dict[MarkPath, Annotated[list[Swap], Field(min_length=1)]] = {}
  on: Annotated[int, Field(ge=1, le=24)] = 2
  redrawn: Annotated[int, Field(ge=1)] | None = None
  palette: Name | None = None
  toward: Name | None = None
  pivot: tuple[Finite, Finite] = (0, 0)
  flip: bool = False
  depth: Size | None = None
  edges: list[LightEdge] = []
  shadows: list[GroundShadow] = []
  behind: Name | None = None
  isLight: bool = False


class Light(Strict):
  """A light on a shot's landscape. Without a place it lies on everything alike; with x and y, in the landscape's units, it
  is brightest there and gone at its reach, over the share of it that soft names. of are the parts, or <part>.<mark>, it falls
  on, all when left out; amount 1 shows their colours as they are, more floods them towards the light's own colour. depth is
  how far away it stands, flat makes it lower than broad, flicker lets it breathe as fire does. steps lets it
  fall off in so many flat steps with torn edges instead of softly. Marks of the landscape that name its id are shown by it alone.
  colour is one colour, or keys of colours for a light that changes its colour."""
  id: Name | None = None
  of: list[str] = []
  colour: Colour | Annotated[list[ColourKey], Field(min_length=1)] = "#ffffff"
  amount: Keys
  x: Keys | None = None
  y: Keys | None = None
  reach: Keys | None = None
  soft: Annotated[float, Field(gt=0, le=1)] = 0.6
  flat: Annotated[float, Field(gt=0, le=1)] = 1
  depth: Size | None = None
  flicker: Share = 0
  steps: Annotated[int, Field(ge=0, le=12)] = 0

  @model_validator(mode="after")
  def standsSomewhere(self):
    if len({self.x is None, self.y is None, self.reach is None}) != 1:
      raise ValueError("a light has x, y and reach, or none of them")
    return self


class Backdrop(Strict):
  """The landscape of a shot: front names the parts that stand before the columns, soft the part up to which it is out of
  focus and how softly. lights take the place of the light it was painted in: what none of them reaches is black. during says
  of parts that are not there all the while from which frame on they are, and before which they are gone, if they go: a thing
  whole and then broken is two parts."""
  of: Name
  front: list[Name] = []
  soft: tuple[Name, Size] | None = None
  lights: list[Light] = []
  during: dict[Name, tuple[Annotated[int, Field(ge=0)], int | None]] = {}


class Shot(Strict):
  """An exposure sheet: columns painted from the first to the last over a number of frames, seen through a camera whose
  moves are keys of x and y, the middle of what it sees, zoom and turn; before a landscape also aside, rise and forward, the
  camera's own way through it. cast says which version of each character is in it."""
  about: str = ""
  frame: tuple[Finite, Finite, Size, Size]
  ground: Name | None = None
  rate: Annotated[int, Field(ge=1, le=120)] = 24
  length: Annotated[int, Field(ge=1)]
  cast: dict[Name, Name] = {}
  landscape: Backdrop | None = None
  camera: dict[Literal["x", "y", "zoom", "turn", "aside", "rise", "forward"], Keys] = {}
  columns: list[Column] = []


class Appearance(Strict):
  """A character as he is in one part of the story: what may never be seen on him there, and what always is when
  that place on him is."""
  about: str = ""
  never: list[Name] = []
  always: list[Name] = []


class Character(Strict):
  """One body and head under all its versions; a shot whose cast names a version refuses drawings of another."""
  about: str = ""
  versions: Annotated[dict[Name, Appearance], Field(min_length=1)]


class Pose(Strict):
  """Named settings of a part's controls and drawings swapped in for parts placed in it: an expression, a gesture."""
  about: str = ""
  part: Name
  set: dict[Name, Finite] = {}
  swap: dict[MarkPath, Name] = {}


class Reference(Strict):
  """A concept picture to draw from, never to be painted: where the drawing's origin lies in it, how many of its pixels
  make one unit and by how much it is turned against the drawing; where it came from, and what was drawn from it."""
  about: str = ""
  source: str = ""
  drawn: list[Name] = []
  media: str
  size: tuple[int, int]
  origin: tuple[Finite, Finite]
  pixelsPerUnit: Size
  turn: Finite = 0

  def pixelsOf(self, places):
    """Where places of the drawing lie in the picture."""
    cosine, sine = math.cos(math.radians(self.turn)) * self.pixelsPerUnit, math.sin(math.radians(self.turn)) \
      * self.pixelsPerUnit
    return numpy.asarray(places) @ numpy.array([[cosine, sine], [-sine, cosine]]) + self.origin

  def unitsOf(self, pixels):
    """Where places of the picture lie in the drawing."""
    cosine, sine = math.cos(math.radians(self.turn)) / self.pixelsPerUnit, math.sin(math.radians(self.turn)) \
      / self.pixelsPerUnit
    return (numpy.asarray(pixels) - self.origin) @ numpy.array([[cosine, -sine], [sine, cosine]])


class Styles(Strict):
  styles: dict[Name, Style] = {}
  pens: dict[Name, Pen] = {}
  palettes: dict[Name, dict[Name, Colour]] = {}


class Marker(Strict):
  format: int


def problemsOf(error):
  """What a model refuses, in a line. A file refused by its own check says itself where."""
  return "; ".join(": ".join(filter(None, ['.'.join(str(part) for part in problem['loc'] if part not in ('stroke', 'fill', 'paint', 'part')),
    problem['msg'].removeprefix('Value error, ')])) for problem in error.errors())


def rounded(value):
  if isinstance(value, float):
    value = round(value, 4)
    return int(value) if value == int(value) else value
  if isinstance(value, dict):
    return {key: rounded(member) for key, member in value.items()}
  if isinstance(value, (list, tuple)):
    return [rounded(member) for member in value]
  return value


def laidOut(value, indent=""):
  """JSON with everything that fits on a line on one, so a knot, a mark or a style is a line of its own."""
  text = json.dumps(value, ensure_ascii=False)
  if len(indent) + len(text) <= longestLine and not (isinstance(value, dict) and indent == ""):
    return text
  if isinstance(value, dict) and value:
    members = [f"{json.dumps(key, ensure_ascii=False)}: {laidOut(member, indent + ' ')}" for key, member in value.items()]
    return "{\n" + ",\n".join(f"{indent} {member}" for member in members) + f"\n{indent}}}"
  if isinstance(value, list) and value:
    if not any(isinstance(member, (dict, list)) for member in value):
      lines, line = [], ""
      for member in value:
        piece = json.dumps(member, ensure_ascii=False)
        if line and len(indent) + len(line) + len(piece) + 3 > longestLine:
          lines.append(line + ",")
          line = ""
        line += (", " if line else "") + piece
      return "[" + f"\n{indent} ".join([*lines, line]) + "]"
    return "[\n" + ",\n".join(f"{indent} {laidOut(member, indent + ' ')}" for member in value) + f"\n{indent}]"
  return text


def writeJSON(value):
  return (laidOut(rounded(value)) + "\n").encode()


def stated(model):
  """A model as its file holds it: what differs from the defaults, and what kind of thing it is."""
  return model.model_dump(mode="json", exclude_defaults=True)
