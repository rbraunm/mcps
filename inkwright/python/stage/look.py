"""How a person looks on the stage: his own colours and masses, plain enough to be known at a glance."""
from typing import Annotated, Literal

from pydantic import Field

from artwork.models import Colour, Finite, NotNegative, Share, Size, Strict


class Hair(Strict):
  """length: how far below the ears it hangs at the back; fringe: how far it comes down the brow; thick, how far it stands off;
  rough, how uneven it is; crown, how far the top goes bald; wave, how it curls; flies, how far its
  ends are blown away from the head; swept, how far it is combed back off the brow; tips, the
  colour of the ends when they have another than the roots; streak, that of the locks over the brow and at the sides; braid, how long it hangs over
  the left shoulder."""
  colour: Colour
  tips: Colour | None = None
  length: Finite = 0.1
  fringe: Finite = 0.1
  thick: NotNegative = 0.08
  rough: NotNegative = 0.05
  crown: NotNegative = 0
  wave: NotNegative = 0
  flies: NotNegative = 0
  swept: Share = 0
  streak: Colour | None = None
  braid: Size | None = None


class Face(Strict):
  """The build of a face: size, against a head length; chin, how long and strong, and nose, how far it stands out, from 0 to 1; soft: a woman's or a child's; wide, eyes and brow, how
  broad the head, how large the eyes and how heavy the brows are, 1 for a common man."""
  size: Size = 0.88
  chin: Share = 0.5
  nose: Share = 0.5
  soft: Share = 0
  wide: Size = 1
  eyes: Size = 1
  brow: Size = 1


class Coat(Strict):
  """skirt: how far it hangs below the belt, 0 for a jacket or a shirt; flare, how wide it falls; ragged, how torn its hem is;
  waist: how far it is drawn in there, 0 for a coat that hangs straight from the shoulders; loose, how wide the sleeves are;
  shirt shows where the coat stands open, wide says how far; collar: folded over with points, standing, or standing off wide."""
  colour: Colour
  skirt: NotNegative = 1.6
  flare: NotNegative = 0.12
  waist: Share = 0.1
  loose: NotNegative = 0.07
  ragged: NotNegative = 0
  trim: Colour | None = None
  belt: Colour | None = None
  opens: bool = False
  shirt: Colour | None = None
  wide: Annotated[float, Field(ge=0, le=1)] = 0
  collar: Literal["fold", "stand", "flare"] | None = None
  collarColour: Colour | None = None


class Cloak(Strict):
  colour: Colour
  length: Size = 4.6
  ragged: NotNegative = 0
  hood: bool = False


class Look(Strict):
  """jaw: how broad and square the jaw; gaunt: how hollow the cheeks are; lines: how deep the folds of the face; burns: eyes and mouth are fire of that colour; shawl: one laid round the shoulders and tied in front; turnUps, the trousers turned up over the boots; noHand: the sleeve ends in an empty cuff; sword: one sheathed at the left hip;
  threads: black threads in the whites of the eyes."""
  skin: Colour = "#c98f70"
  hair: Hair | None = None
  face: Face = Face()
  coat: Coat = Coat(colour="#6b5a48")
  sleeves: Colour | None = None
  trousers: Colour = "#3a3036"
  boots: Colour = "#4c2a21"
  cloak: Cloak | None = None
  shawl: Colour | None = None
  turnUps: Colour | None = None
  eyes: Colour = "#7f95aa"
  burns: Colour | None = None
  jaw: Annotated[float, Field(ge=0, le=1)] = 0
  gaunt: Annotated[float, Field(ge=0, le=1)] = 0
  lines: Annotated[float, Field(ge=0, le=1)] = 0
  noHand: Literal["left", "right"] | None = None
  scar: Colour | None = None
  sword: Colour | None = None
  threads: bool = False
