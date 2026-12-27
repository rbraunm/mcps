"""How a person looks on the stage: his own colours and masses, plain enough to be known at a glance."""
from typing import Annotated, Literal

from pydantic import Field

from artwork.models import Colour, Finite, NotNegative, Size, Strict


class Hair(Strict):
  """length: how far below the ears it hangs at the back; fringe: how far it comes down the brow; thick, how far it stands off;
  rough, how uneven it is; crown, how far the top goes bald; tips, the colour of the ends when they have another than the roots."""
  colour: Colour
  tips: Colour | None = None
  length: Finite = 0.1
  fringe: Finite = 0.1
  thick: NotNegative = 0.08
  rough: NotNegative = 0.05
  crown: NotNegative = 0


class Beard(Strict):
  colour: Colour
  length: NotNegative = 0.12


class Coat(Strict):
  """skirt: how far it hangs below the belt, 0 for a jacket or a shirt; flare, how wide it falls; ragged, how torn its hem is;
  shirt shows where the coat stands open, wide says how far."""
  colour: Colour
  skirt: NotNegative = 1.6
  flare: NotNegative = 0.3
  ragged: NotNegative = 0
  trim: Colour | None = None
  belt: Colour | None = None
  opens: bool = False
  shirt: Colour | None = None
  wide: Annotated[float, Field(ge=0, le=1)] = 0


class Cloak(Strict):
  colour: Colour
  length: Size = 4.6
  ragged: NotNegative = 0


class Look(Strict):
  """jaw: how broad and square the jaw; gaunt: how hollow the cheeks are; lines: how deep the folds of the face; burns: eyes and mouth are fire of that colour; noHand: the sleeve ends in an empty cuff; sword: one sheathed at the left hip;
  threads: black threads in the whites of the eyes."""
  skin: Colour = "#c98f70"
  hair: Hair | None = None
  beard: Beard | None = None
  coat: Coat = Coat(colour="#6b5a48")
  sleeves: Colour | None = None
  trousers: Colour = "#3a3036"
  boots: Colour = "#4c2a21"
  cloak: Cloak | None = None
  eyes: Colour = "#7f95aa"
  burns: Colour | None = None
  jaw: Annotated[float, Field(ge=0, le=1)] = 0
  gaunt: Annotated[float, Field(ge=0, le=1)] = 0
  lines: Annotated[float, Field(ge=0, le=1)] = 0
  noHand: Literal["left", "right"] | None = None
  scar: Colour | None = None
  sword: Colour | None = None
  threads: bool = False
