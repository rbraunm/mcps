"""What the file of a landscape holds: its palette, its wind and its parts, each a few marks made by rules, by seeds and
by places set by hand. A value left out has the default given here and is not written."""
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from artwork.curves import DrawingError
from artwork.models import Colour, Finite, Name, NotNegative, Share, Size, Source, Strict, checked
from landscapes.outlines import parsedOutline

Outline = Annotated[str, checked(parsedOutline)]
Whole = Annotated[int, Field(ge=0)]
Place = tuple[Finite, Finite]


def evenRows(rows):
  if len({len(row) for row in rows}) != 1 or len(rows) < 2 or len(rows[0]) < 2:
    raise ValueError("a wash has at least two rows of at least two colours, all rows of one length")
  return rows


class Wash(Strict):
  """Colours that run into one another over a box [left, top, right, bottom]: rows of them, from the top."""
  box: tuple[Finite, Finite, Finite, Finite]
  rows: Annotated[list[list[Colour]], AfterValidator(evenRows)]


class Wind(Strict):
  """Gusts that travel over the ground towards an angle; speed and length are those at the nearest ground."""
  towards: Finite = 0
  strength: NotNegative = 0.8
  speed: Finite = 900
  gustLength: Size = 1500


class Edge(Strict):
  """The character of an outline: torn along turn as wind tears cloud, broken as rock, brushed as by a loaded brush."""
  rule: Literal["torn", "broken", "brushed"]
  size: Size
  turn: Finite = 0


class Brush(Strict):
  """Broad strokes seen inside a colour: how much lighter and darker, the way they run and their size."""
  strength: Share
  turn: Finite = 0
  size: Size = 1


def risen(sizes):
  if sizes is not None and not sizes[0] < sizes[1]:
    raise ValueError(f"a range of magnification rises from its first number to its second, got {sizes}")
  return sizes


class Mark(Strict):
  """magnified is the range of magnification a mark is drawn for, up to but not at its second number: a thing drawn anew for
  the near view stands in for the one of the wide view there. A shot has the magnification it begins with. shownBy names
  a light of the shot: the mark is what that light draws on things, there only as far as it reaches."""
  id: Name
  seed: Whole = 0
  within: Name | None = None
  soft: NotNegative = 0
  opacity: Share = 1
  light: bool = False
  brush: Brush | None = None
  hidden: bool = False
  shownBy: Name | None = None
  magnified: Annotated[tuple[NotNegative, Size] | None, AfterValidator(risen)] = None
  drawnFrom: Source | None = None


class Area(Mark):
  """Flat paint within outlines; curved runs a curve through their places, which breaks at the places marked !."""
  kind: Literal["area"]
  outlines: Annotated[list[Outline], Field(min_length=1)]
  curved: bool = False
  colour: Name
  edge: Edge | None = None


class Layer(Strict):
  """edge gives the outlines another character than they were drawn with, such as streaks torn along the wind. Outlines set by
  hand are written here; those taken from a reference, too many to be read, lie in the media folder, and taken names them."""
  colour: Name
  edge: Edge | None = None
  outlines: Annotated[list[Outline], Field(min_length=1)] | None = None
  taken: Annotated[str, Field(pattern=r"^[0-9a-f]{64}\.txt$")] | None = None

  @model_validator(mode="after")
  def hasOutlines(self):
    if (self.outlines is None) == (self.taken is None):
      raise ValueError("a layer has either outlines or taken")
    return self


class Halo(Strict):
  """Light round a thing that shines: its own lowest shapes spread over a reach and added to what is behind it."""
  colour: Name
  reach: Size
  amount: Share = 0.6


class Drawn(Mark):
  """A thing drawn shape by shape, as read off a concept or set by hand: layers of flat colour from the lowest to the
  uppermost, each a list of outlines with curves between their places and corners at the ones marked !. With a root it
  sways about it in the wind, so many degrees at the top; stir lets its edges play by so many units, neighbours alike."""
  kind: Literal["drawn"]
  layers: Annotated[list[Layer], Field(min_length=1)]
  curved: bool = True
  root: Place | None = None
  sway: NotNegative = 0
  stir: NotNegative = 0
  halo: Halo | None = None


def spaced(text):
  """The corners of a face in space, "x,y,z x,y,z": aside, up from the ground, and how far away."""
  places = []
  for word in text.split():
    try:
      x, y, z = (float(value) for value in word.split(","))
    except ValueError:
      raise DrawingError(f"a corner in space is x,y,z, got {word!r}") from None
    if z <= 0:
      raise DrawingError(f"a corner in space lies before the eye, at a depth over 0, got {word!r}")
    places.append((x, y, z))
  if len(places) < 3:
    raise DrawingError(f"a face has at least three corners, got {text!r}")
  return places


class Built(Mark):
  """Flat faces of what is built, each given by its corners in space, seen from the landscape's eye: x aside from it, y up
  from the ground, z the depth. Every camera sees them right. Below the ground they are what a polished floor mirrors."""
  kind: Literal["built"]
  faces: Annotated[list[Annotated[str, checked(spaced)]], Field(min_length=1)]
  colour: Name
  edge: Edge | None = None


class Eye(Strict):
  """From where a place is seen: at, the spot of the picture that everything far away runs to, on the horizon, and how high
  above the ground it is, in the units of the nearest ground."""
  at: Place
  height: Size


class Strokes(Mark):
  """Single strokes of a brush strewn within an area: so many to 100 by 100 units, each length by breadth, along turn."""
  kind: Literal["strokes"]
  over: Name
  colours: Annotated[list[Name], Field(min_length=1)]
  density: Size
  length: Size
  breadth: Size
  turn: Finite = 0
  spread: NotNegative = 8
  dry: Share = 0.3
  vary: NotNegative = 0.04


class Grass(Mark):
  """Blades in clumps, rooted along a line, round areas or strewn over one. Round an area, blades of its own colour stand
  on its upper edge and blades of the colour under it reach over its lower one. length is that at the nearest ground."""
  kind: Literal["grass"]
  along: Outline | None = None
  around: Name | None = None
  over: Name | None = None
  colour: Name
  under: Name | None = None
  sheen: Name | None = None
  length: Size
  breadth: Size = 0.13
  density: Size = 1
  lean: Finite = -60
  fan: NotNegative = 16
  clump: Size = 1
  vary: NotNegative = 0.03
  stiff: Size = 1


class Sward(Mark):
  """A field of grass seen near: pointed blades in bundles that lean one way, laid from the far ones to the near ones, lit in
  masses drawn out by the wind and dark between them. patch is how long such a mass is, lit how much of the field is; tips
  are single blades of another colour, a share of the bundles. length is that at the nearest ground."""
  kind: Literal["sward"]
  over: Name
  colour: Name
  dark: Name
  tip: Name | None = None
  tips: Share = 0.05
  lit: Share = 0.5
  patch: Size = 900
  length: Size
  breadth: Size = 0.085
  density: Size = 1
  lean: Finite = -36
  fan: NotNegative = 17
  vary: NotNegative = 0.02
  stiff: Size = 1


class Bush(Mark):
  """A shrub: a dark mass of leaves, lit leaves on it, flowers at places set by hand, "x,y" with their size after it."""
  kind: Literal["bush"]
  outline: Outline
  root: Place
  leaf: Size
  dark: Name
  lit: Name
  litShare: Share = 0.45
  flowers: list[tuple[Finite, Finite, Size]] = []
  buds: Whole = 0
  twigs: Whole = 0
  petal: Name | None = None
  heart: Name | None = None
  stiff: Size = 1


class Stone(Mark):
  """A boulder on the ground at a place, lit from the right."""
  kind: Literal["stone"]
  at: Place
  width: Size
  height: Size
  lit: Name
  shade: Name
  crack: Name
  ridge: Share = 0.45


class Crowns(Mark):
  """Trees seen as a mass from afar: crowns side by side along a line, the lower edges of areas or all over them, drop of
  their colour below them, lit where the light falls on them. height is that at the nearest ground."""
  kind: Literal["crowns"]
  along: Outline | None = None
  around: Name | None = None
  over: Name | None = None
  colour: Name
  lit: Name | None = None
  height: Size
  conifers: Share = 0
  drop: NotNegative = 0
  density: Size = 1
  vary: NotNegative = 0.02


class Line(Mark):
  """Strokes set by hand along lines: ropes, beams, cracks, the edge of a roof. A width for each share of the way. on names a
  drawn thing before it that it is drawn on and moves with, as veins do with their petals."""
  kind: Literal["line"]
  on: Name | None = None
  along: Annotated[list[Outline], Field(min_length=1)]
  curved: bool = False
  colour: Name
  width: Size
  taper: Share = 0.4
  uneven: Share = 0.2


class Tree(Mark):
  """A tree without its leaves, or with them where leaf names their colour: its foot, how high and how broad it is, how
  many boughs leave the trunk and in how many generations, and where on the trunk they begin (clear)."""
  kind: Literal["tree"]
  at: Place
  height: Size
  breadth: Size
  lean: Finite = 0
  spread: Finite = 42
  boughs: Annotated[int, Field(ge=1, le=30)] = 9
  generations: Annotated[int, Field(ge=1, le=5)] = 4
  clear: Share = 0.35
  droop: Finite = 0
  bark: Name
  lit: Name | None = None
  litShare: Share = 0.3
  fleck: Name | None = None
  leaf: Name | None = None
  leafSize: Size = 8
  stiff: Size = 1


class Trees(Tree):
  """Many such trees, or firs, along a line of their feet, each its own; height, breadth and all are those at the nearest
  ground, and vary by vary."""
  kind: Literal["trees"]
  at: Place = (0, 0)
  along: Outline
  count: Annotated[int, Field(ge=1, le=400)]
  firs: Share = 0
  vary: Share = 0.25


class Fir(Mark):
  """A fir, its boughs in rows, with the lighter tops of them where lit names their colour."""
  kind: Literal["fir"]
  at: Place
  height: Size
  breadth: Size
  colour: Name
  lit: Name | None = None
  stiff: Size = 2


class Masonry(Mark):
  """Stones fitted together over an area: in courses or as they came, each with a lit upper side, the joints showing the
  colour below. size is a stone's breadth at the nearest ground, flat how much lower than broad it is."""
  kind: Literal["masonry"]
  over: Name
  size: Size
  flat: Annotated[float, Field(gt=0, le=3)] = 0.6
  joint: Share = 0.12
  uneven: Share = 0.35
  stone: Name
  lit: Name | None = None
  shade: Name | None = None
  vary: NotNegative = 0.07


class Rim(Mark):
  """The edge of a thing that is turned to a light, as a strip that is broadest where it faces turn. of names an area before
  it, or a colour of a drawn thing as <mark>.<colour>; least is the shortest piece worth a stroke."""
  kind: Literal["rim"]
  of: str
  colour: Name
  turn: Finite
  width: Size
  least: NotNegative = 6


class Litter(Mark):
  """Leaves lying over an area of ground."""
  kind: Literal["litter"]
  over: Name
  colours: Annotated[list[Name], Field(min_length=1)]
  density: Size
  size: Size
  flat: Share = 0.45
  vary: NotNegative = 0.08


class Glow(Mark):
  """Light about a place, brightest there and gone at its reach; flicker lets it breathe as fire does."""
  kind: Literal["glow"]
  at: Place
  reach: Size
  colour: Name
  flat: Annotated[float, Field(gt=0, le=1)] = 1
  flicker: Share = 0


class Crystals(Mark):
  """Shards that grow from a line out of the rock: each a lit and a shaded side and a bright edge."""
  kind: Literal["crystals"]
  along: Outline
  height: Size
  breadth: Size = 0.22
  density: Size = 1
  turn: Finite = -90
  fan: NotNegative = 35
  lit: Name
  shade: Name
  edge: Name


class Ripples(Mark):
  """Short level strokes on water over an area, that come and go."""
  kind: Literal["ripples"]
  over: Name
  colours: Annotated[list[Name], Field(min_length=1)]
  density: Size
  length: Size
  breadth: Size
  restless: Share = 0.6
  vary: NotNegative = 0.05


class Fitted(Mark):
  """What a reference shows within an outline, painted over in strokes of the brush, coarse ones first and fine ones where
  it needs them; care is how far a colour may be off. The strokes are worked out once and are then the part's own."""
  kind: Literal["fitted"]
  outline: Outline
  curved: bool = False
  reference: Name
  coarse: Size = 30
  fine: Size = 3.4
  care: Share = 0.035
  dry: Share = 0.3


AnyMark = Annotated[Area | Built | Drawn | Sward | Strokes | Grass | Bush | Stone | Crowns | Line | Tree | Trees | Fir | Masonry | Rim | Litter | Glow | Crystals
  | Ripples | Fitted, Field(discriminator="kind")]


def ranked(points):
  if not isinstance(points, float) and any(depth <= 0 for _, _, depth in points):
    raise ValueError("a depth is over 0")
  return points


class Grade(Strict):
  """Another light on a part's own colours: how colourful they stay, then each channel times one number and plus another."""
  colourful: NotNegative = 1
  times: tuple[Finite, Finite, Finite] = (1, 1, 1)
  plus: tuple[Finite, Finite, Finite] = (0, 0, 0)


class LandscapePart(Strict):
  """A named part. depth is how far away it lies, the ground at the lower edge of the picture being 1: one number, or two
  or three places of it, [x, y, depth], that tell how a plane leans. shift, scale and turn move it as a whole about its
  pivot; drift is how far it slides in a second; on holds its movement for so many frames. One that waits is there only in a
  shot that says from when."""
  id: Name
  about: str = ""
  depth: Annotated[Size | Annotated[list[tuple[Finite, Finite, Size]], Field(min_length=2, max_length=3)], AfterValidator(ranked)]
  shift: Place = (0, 0)
  scale: Size = 1
  pivot: Place = (0, 0)
  drift: Place = (0, 0)
  on: Annotated[int, Field(ge=1, le=24)] = 2
  hidden: bool = False
  grade: Grade | None = None
  waits: bool = False
  marks: list[AnyMark] = []


class Landscape(Strict):
  """A painted place, its parts from the farthest to the nearest."""
  about: str = ""
  frame: tuple[Finite, Finite, Size, Size]
  paper: Share = 0.03
  wind: Wind = Wind()
  eye: Eye | None = None
  palette: dict[Name, Colour | Wash] = {}
  parts: list[LandscapePart] = []

  def references(self):
    """The references its fitted marks are worked out from."""
    return {mark.reference for part in self.parts for mark in part.marks if mark.kind == "fitted"}

  @model_validator(mode="after")
  def standsTogether(self):
    """Every colour is of the palette and every area a mark speaks of comes before it in its part."""
    if len({part.id for part in self.parts}) != len(self.parts):
      raise ValueError("two parts have one id")
    for part in self.parts:
      known = set()
      for mark in part.marks:
        where = f"{part.id}.{mark.id}"
        if mark.id in {before.id for before in part.marks[:part.marks.index(mark)]}:
          raise ValueError(f"{part.id} has two marks {mark.id}")
        named = {layer.colour for layer in getattr(mark, "layers", [])} | {halo.colour for halo in [getattr(mark, "halo", None)] if halo} | {getattr(mark, field, None) for field in ("colour", "under", "sheen", "lit", "dark", "shade", "crack", "petal",
          "heart", "bark", "fleck", "tip", "leaf", "stone", "edge") if isinstance(getattr(mark, field, None), str)} | set(getattr(mark, "colours", ()))
        if named - {None} - set(self.palette):
          raise ValueError(f"{where}: the palette has no {', '.join(sorted(named - {None} - set(self.palette)))}")
        spoken = {getattr(mark, field, None) for field in ("within", "around", "over", "on")} | ({mark.of.partition(".")[0]} if mark.kind == "rim"
          else set())
        spoken -= {None}
        if spoken - known:
          raise ValueError(f"{where}: {part.id} has no area {', '.join(sorted(spoken - known))} before it")
        if mark.kind == "built" and self.eye is None:
          raise ValueError(f"{where} is built in space, which needs the landscape's eye")
        if mark.kind in ("area", "stone", "fitted", "drawn", "built"):
          known.add(mark.id)
    return self
