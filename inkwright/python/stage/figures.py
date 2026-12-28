"""The people of a stage as drawings: each body the stage has posed, seen through its eye, drawn as a figure is (people/dressing.py), black first and the
light on it as a few shapes with corners, in the clothes of his look and the palette of the slot's light."""
import dataclasses
import functools
import json
import math

import numpy

from artwork import studio
from artwork.curves import DrawingError
from artwork.evaluation import evaluated
from artwork.library import stylesFile
from artwork.painting import Window, painted
from people.dressing import Figure, ink, line
from people.seeing import seenFrom
from people.model import Boots, Cloak, Clothes, Coat, Skin, Trousers
from stage.figure import flip
from stage.hanging import changedAt
from stage.staging import copied

partName = "figureOfTheStage"
inkColour = "#040305"
# A look says how wide a coat falls as a share of a head at its hem, a figure's clothes how far it flares from the hips.
flareOfLook = 2.5
shortestSkirt = 0.1
# People are drawn to be seen: the light on a figure comes at least so much from the side of the eye.
fromTheEye = 0.4
# So many pixels broad the line round a piece of cloth is in a picture 1920 wide, however large he is seen.
lineBroad = 2.6
# The joints by which a figure is laid on the place its body has in the picture.
laidBy = ("skull", "neck", "pelvis", "leftShoulder", "rightShoulder", "leftHip", "rightHip", "leftAnkle", "rightAnkle")
# A figure is flat, so many head lengths from the eye as the middle of its joints; only what stands more than so far before that covers it.
between = 0.6


@dataclasses.dataclass(frozen=True)
class Through:
  """The stage's eye as a figure is seen through it: how far round him to the right, how high above his ground, how far off."""
  turn: float
  height: float
  distance: float


def throughOf(eye, root, body):
  """A figure is seen by one who looks at the middle of his body; this is where the stage's eye stands for that."""
  centre = body.joints["pelvis"] * (1, 0, 1) + body.joints["loin"] * (0, 1, 0)
  viewer = (eye.position - root) * flip
  way = centre - viewer
  return Through(round(math.degrees(math.atan2(-way[0], way[2])), 2), round(float(-viewer[1]), 3), round(math.hypot(way[0], way[2]), 3))


def shaded(colour, share):
  return "#%02x%02x%02x" % tuple(int(int(colour[place:place + 2], 16) * share) for place in (1, 3, 5))


def dressedIn(look, who, hands):
  """The clothes and skin a figure is drawn in, from the look of somebody on a stage, and the styles they are painted in: a cloth's own colour under both of its
  names, the one that ends in Dark being what the dark side of the light makes of it."""
  coat = look.coat
  styles = {f"{who}Skin": look.skin, f"{who}SkinDark": look.skin, f"{who}Coat": coat.colour, f"{who}CoatDark": coat.colour,
    f"{who}Belt": coat.belt or shaded(coat.colour, 0.3), f"{who}Trousers": look.trousers, f"{who}TrousersDark": look.trousers, f"{who}Boots": look.boots,
    f"{who}BootsDark": look.boots, ink: inkColour, **({f"{who}Cloak": look.cloak.colour, f"{who}CloakDark": look.cloak.colour} if look.cloak else {})}
  clothes = Clothes(coat=Coat(style=f"{who}Coat", dark=f"{who}CoatDark", beltStyle=f"{who}Belt", skirt=max(coat.skirt, shortestSkirt), flare=coat.flare * flareOfLook, torn=coat.ragged,
    collar=0.2 if coat.collar == "stand" else 0.12 if coat.collar else 0), trousers=Trousers(style=f"{who}Trousers", dark=f"{who}TrousersDark"), boots=Boots(style=f"{who}Boots", dark=f"{who}BootsDark"),
    cloak=Cloak(style=f"{who}Cloak", dark=f"{who}CloakDark", length=look.cloak.length, torn=look.cloak.ragged) if look.cloak else None)
  return {"clothes": clothes, "skin": Skin(style=f"{who}Skin", dark=f"{who}SkinDark"), "drawn": hands, "hung": []}, styles


def lacking(look):
  """What somebody wears that a figure does not draw yet."""
  return [name for name, there in (("a shawl", look.shawl), ("a braid", look.hair and look.hair.braid)) if there]


def figureOf(body, person, look, who, hands, root, eye, toward, perHead):
  """Somebody's body as the stage's eye sees it, as the value of a part, and the styles it is painted in. His head, his neck and his collar are not in it: they
  are the stage's, a drawing hung on him or his own in space. perHead: how many pixels a head length of his is in a picture 1920 wide."""
  dressing, styles = dressedIn(look, who, hands)
  own = copied(body)
  own.person = person.model_copy(update=dressing)
  right, up, away = eye.matrix @ numpy.asarray(toward, float)
  if away > -fromTheEye:
    across = math.hypot(right, up)
    right, up, away = (right / across * math.sqrt(1 - fromTheEye ** 2), up / across * math.sqrt(1 - fromTheEye ** 2), -fromTheEye) if across > 1e-6 else (0.0, 0.0, -1.0)
  figure = Figure(own, throughOf(eye, root, body), (right, -up, away), None, lineBroad / perHead / line)
  figure.head = figure.neck = figure.collar = lambda: None
  return figure.drawn(), styles


def placing(eye, root, body, person, width, height):
  """From the units of a figure, whose 0,0 is the ground under his pelvis, to the pixels of the stage's picture, and how far away he is: the figure is seen by an eye
  that looks straight at him, the stage's may look past him, so it is laid, turned and sized so that its joints lie as near as can be where the stage sees them."""
  seen = seenFrom(body, throughOf(eye, root, body))
  drawn = numpy.array([seen.seen(body.joints[name])[:2] for name in laidBy]) * person.headLength
  there = eye.seen([body.joints[name] * flip + root for name in laidBy], width, height)
  own, aimed = drawn - drawn.mean(0), there[:, :2] - there[:, :2].mean(0)
  # The turn and size that carry one set of places onto the other, as two numbers.
  along, across = (own * aimed).sum() / (own ** 2).sum(), (own[:, 0] * aimed[:, 1] - own[:, 1] * aimed[:, 0]).sum() / (own ** 2).sum()
  matrix = numpy.array([[along, -across, 0], [across, along, 0]])
  matrix[:, 2] = there[:, :2].mean(0) - matrix[:, :2] @ drawn.mean(0)
  return matrix, float(there[:, 2].mean())


def laid(pictured, away, figure, far):
  """A figure laid into the picture of the people, RGBA in eight bits, with how far away each pixel is: behind what stands clearly before him, before the rest,
  his own neck and collar in space among it, of which only what rises out of his clothes is seen then."""
  cover = figure[..., 3] * (away > far - between)
  held = pictured.astype(numpy.float32) / 255
  after = held[..., 3] * (1 - cover) + cover
  held[..., :3] = (held[..., :3] * (held[..., 3] * (1 - cover))[..., None] + figure[..., :3] / numpy.maximum(figure[..., 3:], 1e-4) * cover[..., None]) / numpy.maximum(after, 1e-4)[..., None]
  held[..., 3] = after
  return (held * 255 + 0.5).clip(0, 255).astype(numpy.uint8), numpy.where(cover > 0.5, far, away).astype(numpy.float32)


@functools.lru_cache(maxsize=4)
def readOnce(folder, parts, _changed):
  """The styles of a project and the drawings a figure places, read once: a figure is painted without holding the project."""
  with studio.openProject(folder).reading() as library:
    return library.sealed(parts, [])


def painting(folder, drawn, styles, palette, tones, matrix, width, height):
  """The picture of a figure, colours by their alpha, at its place in a picture of the stage. His clothes are in the light as the solids of a stage are: where
  the light falls in its colour, elsewhere in that of its dark side (tones); his hands, which are drawings, in the palette."""
  toned = lambda name, colour: "#%02x%02x%02x" % tuple(int(round(min(1.0, int(colour[place:place + 2], 16) / 255 * tone) * 255)) for place, tone in zip((1, 3, 5), tones[name.endswith("Dark")]))
  own = {name: colour if name == ink else toned(name, colour) for name, colour in styles.items()}
  library = readOnce(folder, tuple(sorted({mark["part"] for mark in drawn["marks"] if mark["kind"] == "part"})), changedAt(folder))
  held = library.model(stylesFile).model_dump(mode="json")
  held["styles"] = {**{name: {"colour": colour} for name, colour in own.items()}, **held["styles"]}
  if palette:
    held["palettes"][palette] = {**held["palettes"][palette], **{name: colour for name, colour in own.items() if name not in held["palettes"][palette]}}
  over = library.laidOver({stylesFile: json.dumps(held).encode(), f"parts/{partName}.json": json.dumps(drawn).encode()})
  shapes = evaluated(over, partName, [], {}, 0.25 / float(numpy.hypot(*matrix[0, :2]))).shapes(matrix)
  if palette:
    shapes = [shape.coloured(palette) for shape in shapes]
  return painted(shapes, over, Window(0, 0, width, height, 1.0))
