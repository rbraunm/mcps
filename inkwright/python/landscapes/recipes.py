"""What the file of a landscape holds: its palette, its wind and its parts, each a few marks made by rules, by seeds and
by places set by hand. A value left out has the default given here and is not written."""
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from artwork.models import Colour, Finite, Name, NotNegative, Share, Size, Strict, checked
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


class Mark(Strict):
  id: Name
  seed: Whole = 0
  within: Name | None = None
  soft: NotNegative = 0
  opacity: Share = 1
  light: bool = False
  brush: Brush | None = None
  hidden: bool = False


class Area(Mark):
  """Flat paint within outlines; curved runs a curve through their places, which breaks at the places marked !."""
  kind: Literal["area"]
  outlines: Annotated[list[Outline], Field(min_length=1)]
  curved: bool = False
  colour: Name
  edge: Edge | None = None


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


AnyMark = Annotated[Area | Strokes | Grass | Bush | Stone | Crowns, Field(discriminator="kind")]


def ranked(points):
  if not isinstance(points, float) and any(depth <= 0 for _, _, depth in points):
    raise ValueError("a depth is over 0")
  return points


class LandscapePart(Strict):
  """A named part. depth is how far away it lies, the ground at the lower edge of the picture being 1: one number, or two
  or three places of it, [x, y, depth], that tell how a plane leans. shift, scale and turn move it as a whole about its
  pivot; drift is how far it slides in a second; on holds its movement for so many frames."""
  id: Name
  about: str = ""
  depth: Annotated[Size | Annotated[list[tuple[Finite, Finite, Size]], Field(min_length=2, max_length=3)], AfterValidator(ranked)]
  shift: Place = (0, 0)
  scale: Size = 1
  pivot: Place = (0, 0)
  drift: Place = (0, 0)
  on: Annotated[int, Field(ge=1, le=24)] = 2
  hidden: bool = False
  marks: list[AnyMark] = []


class Landscape(Strict):
  """A painted place, its parts from the farthest to the nearest."""
  about: str = ""
  frame: tuple[Finite, Finite, Size, Size]
  paper: Share = 0.03
  wind: Wind = Wind()
  palette: dict[Name, Colour | Wash] = {}
  parts: list[LandscapePart] = []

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
        named = {getattr(mark, field, None) for field in ("colour", "under", "sheen", "lit", "dark", "shade", "crack", "petal",
          "heart")} | set(getattr(mark, "colours", ()))
        if named - {None} - set(self.palette):
          raise ValueError(f"{where}: the palette has no {', '.join(sorted(named - {None} - set(self.palette)))}")
        spoken = {getattr(mark, field, None) for field in ("within", "around", "over")} - {None}
        if spoken - known:
          raise ValueError(f"{where}: {part.id} has no area {', '.join(sorted(spoken - known))} before it")
        if mark.kind in ("area", "stone"):
          known.add(mark.id)
    return self
