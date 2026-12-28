"""Drawings hung on somebody's neck in place of his head in space: placed, turned and sized as his head is, covered by what is nearer, in the light of
the shot. A drawing is of one side; where he is seen too far from it, it is refused and not bent."""
import functools
import math
import os
from typing import Literal

import cv2
import numpy

from artwork.curves import DrawingError
from artwork.models import Colour, Finite, Name, Size, Strict
from artwork.raster import pictureIn
from people.model import Pair
from stage.changing import styled
from stage.drawn import tonesOf
from stage.figure import parts
from stage.render import awayAt
from stage.shots import checked, hungAt, loaded, namesIn

folderName = "heads"
farthestOff = 25
# How far before the joint of the neck the drawing lies, so that chin and hair cover the neck and a collar or a hand before them covers the drawing.
before = 0.3
collarParts = [parts.index("collar"), parts.index("shirtCollar")]
clothes = ("coat", "collar", "trim", "shirt", "cloak")
headParts = [index for index, part in enumerate(parts) if part in ("head", "hair") or part.startswith("lock")]


class HeadDrawing(Strict):
  """picture: a file beside this one, clear where nothing is drawn; shadow: another of the same size, white where the drawn shadow lies, which
  the light of a shot then darkens; loose: a third, black where the drawing is firm and the lighter the more it goes with the wind, white at the tips of hair; neck: where in it the head sits on the neck; perHead: how many of its pixels make a head length; side: which way he looks in it,
  0 at us, 90 to the picture's right, -45 half to the left; rise: how many degrees we stand above his eyes; tilt: how far it leans clockwise as drawn;
  lightFrom: from which side of the picture its shadow is drawn; collar: the flat colours in which cloth is drawn in it, each with what of his clothes it is: coat, collar,
  trim, shirt or cloak. It then takes their colour and the light that lies on them, and his own collar is left out;
  jaw: the line from ear to ear under the chin, from left to right, above which no cloth of his comes, if it is another than that of a common head seen from there."""
  about: str = ""
  who: Name
  picture: str
  shadow: str | None = None
  loose: str | None = None
  neck: Pair
  perHead: Size
  side: Finite
  rise: Finite = 0
  tilt: Finite = 0
  lightFrom: str | None = None
  collar: dict[Colour, Literal[clothes]] = {}
  jaw: list[Pair] = []


@functools.lru_cache(maxsize=64)
def readDrawing(folder, name, worn=()):
  heads = os.path.join(folder, folderName)
  told = checked(HeadDrawing, loaded(os.path.join(heads, f"{name}.json"), f"there is no head {name}; there are {namesIn(heads) or 'none'}"), f"the head {name}")
  pictures = []
  for part in (told.picture, told.shadow, told.loose):
    if part is not None:
      try:
        pictures.append(pictureIn(os.path.join(heads, part), cv2.IMREAD_UNCHANGED))
      except DrawingError as error:
        raise DrawingError(f"the head {name}: {error}") from error
  colours = pictures[0]
  if colours.ndim != 3 or colours.shape[2] != 4:
    raise DrawingError(f"the head {name}: {told.picture} has no alpha")
  colours = cv2.cvtColor(colours, cv2.COLOR_BGRA2RGBA).astype(numpy.float32) / 255
  greys = []
  for part in (told.shadow, told.loose):
    grey = numpy.zeros(colours.shape[:2], numpy.float32)
    if part is not None:
      held = pictures[1 if part == told.shadow else -1]
      grey = held.astype(numpy.float32).reshape(*held.shape[:2], -1)[..., :3].mean(2) / 255
      if grey.shape != colours.shape[:2]:
        raise DrawingError(f"the head {name}: {part} is not as large as {told.picture}")
    greys.append(grey)
  shadow, loose = greys
  # What is loose is so round the hair too, where a lock comes to lie when it is blown there.
  loose = cv2.GaussianBlur(cv2.dilate(loose, numpy.ones((5, 5), numpy.uint8), iterations=max(1, round(told.perHead / 60))), (0, 0), told.perHead / 40)
  colours, cloth = clothed(colours, told, dict(worn))
  # Covered colours and the shadow in them, so that shrinking mixes nothing in from what is clear.
  return told, numpy.dstack([colours[..., :3] * colours[..., 3:], colours[..., 3], shadow * colours[..., 3], loose, cloth * colours[..., 3]])


def clothed(colours, told, worn):
  """The drawing with its cloth in the colours of what he wears, and where cloth is. Between cloth and ink a pixel is a darker cloth."""
  cloth = numpy.zeros(colours.shape[:2], numpy.float32)
  result = colours.copy()
  below = ~aboveJaw(told, *numpy.meshgrid(numpy.arange(colours.shape[1]), numpy.arange(colours.shape[0])))
  for drawn, part in told.collar.items():
    own = numpy.array([int(drawn[place:place + 2], 16) / 255 for place in (1, 3, 5)], numpy.float32)
    much = (colours[..., :3] @ own / (own @ own)).clip(0, 1)
    flat = (numpy.abs(colours[..., :3] - own).max(2) < 0.025) & (colours[..., 3] > 0) & below
    # Hair may be of nearly the same red, and teeth of a shirt's white: cloth lies under the jaw, and darker cloth is only what borders on cloth.
    beside = cv2.dilate(flat.astype(numpy.uint8), numpy.ones((7, 7), numpy.uint8)) > 0
    here = flat | beside & (numpy.abs(colours[..., :3] - much[..., None] * own).max(2) < 0.06) & (much > 0.3) & (colours[..., 3] > 0)
    if part in worn:
      result[here, :3] = much[here, None] * worn[part]
    cloth[here] = 1
  return result, cloth


def wornBy(look):
  """The colours of somebody's clothes, by the names a drawing calls them."""
  told = {"coat": look.coat.colour, "collar": look.coat.collarColour or look.coat.colour, "trim": look.coat.trim, "shirt": look.coat.shirt, "cloak": look.cloak and look.cloak.colour}
  return tuple((name, tuple(int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5))) for name, colour in told.items() if colour)


def seenFrom(eye, spots, name):
  """Which way he looks in the picture, how far the eye stands above him, and how far his head leans clockwise."""
  # From his eyes: near by, the way from his neck is another.
  toEye = eye.position - spots[f"{name}.eyes"]
  ahead, up = spots[f"{name}.ahead"], spots[f"{name}.headUp"]
  aside, toward = eye.matrix[0] @ ahead, toEye @ ahead / numpy.linalg.norm(toEye)
  level = math.hypot(aside, toward)
  rise = math.degrees(math.asin(numpy.clip(toEye @ up / numpy.linalg.norm(toEye), -1, 1)))
  return math.degrees(math.atan2(aside, toward)) if level > 0.05 else 0.0, rise, math.degrees(math.atan2(eye.matrix[0] @ up, eye.matrix[1] @ up))


def between(side, rise, otherSide, otherRise):
  way = lambda a, b: numpy.array([math.sin(math.radians(a)) * math.cos(math.radians(b)), math.sin(math.radians(b)), math.cos(math.radians(a)) * math.cos(math.radians(b))])
  return math.degrees(math.acos(numpy.clip(way(side, rise) @ way(otherSide, otherRise), -1, 1)))


def refuseWrongSide(folder, name, key, eye, spots, frame):
  told, _ = readDrawing(folder, key.drawing)
  side = -told.side if key.mirrored else told.side
  seen, rise, _ = seenFrom(eye, spots, name)
  off = between(seen, rise, side, told.rise)
  if off > farthestOff:
    raise DrawingError(f"at frame {frame} {name} is seen {off:.0f} degrees off the side the head {key.drawing} is drawn from: he looks {seen:.0f} and is seen from {rise:.0f} above, "
      f"it is drawn for {side:g} and {told.rise:g}; up to {farthestOff} is let pass")


def withoutHeads(solids, order, names, collared):
  """Takes the heads in space of some away, where drawings hang, and the collars of those whose drawing brings one."""
  bare = {order.index(name) * len(parts) + part for name in names for part in [*headParts, *(collarParts if name in collared else ())]}
  kept, necks = [index for index, owners in enumerate(solids.owners) if int(owners[0]) not in bare], {order.index(name) * len(parts) + parts.index("neck") for name in names}
  for index in kept:
    if int(solids.owners[index][0]) in necks:
      # His own neck stays behind the drawn one, thinner, so that nothing of it shows beside that.
      rings = solids.places[index].reshape(-1, 12, 3)
      solids.places[index] = (rings.mean(1, keepdims=True) + (rings - rings.mean(1, keepdims=True)) * 0.7).reshape(-1, 3)
  for name in ("faces", "colours", "owners", "glows"):
    setattr(solids, name, [getattr(solids, name)[index] for index in kept])
  solids.heads = [head for head in solids.heads if head["owner"] not in bare]


def beforeHim(solids, order, name, eye, width, height):
  """How far away is what can lie before a drawing: whatever is not his own cloth, hands above all; what he has round his neck and shoulders; and the coat itself."""
  first = order.index(name) * len(parts)
  wraps, coat = ({first + parts.index(part) for part in told} for told in (("cloak", "hood", "shawl", "knot", *("collar", "shirtCollar")), ("trunk", "skirt")))

  def away(isMeant):
    faces = [held for held, owners in zip(solids.faces, solids.owners) if isMeant(int(owners[0]))]
    return awayAt(numpy.concatenate(solids.places), numpy.concatenate(faces), eye, width, height) if faces else numpy.full((height, width), numpy.inf, numpy.float32)
  return away(lambda owner: owner not in wraps | coat | {first + parts.index("neck")}), away(wraps.__contains__), away(coat.__contains__)


def aboveJaw(told, x, y):
  """Whether places of a drawing, told from its own corner, lie above the line that runs from ear to ear under the chin: no cloth of his own comes there."""
  if told.jaw:
    spots = numpy.array(told.jaw, float)
  else:
    turn, one = math.radians(told.side), told.perHead
    # As a head is built: the angle of the jaw under each ear, and the chin before it, a little lower for an open mouth.
    # Of who looks up one sees the underside of the jaw, down to the throat, and it is skin as the cheek is.
    under = -0.1 + 0.01 * min(max(-told.rise, 0), 20)
    built = [(0.02, 0.24, under), (0.3, 0.1, 0.17), (0.3, -0.1, 0.17), (0.02, -0.24, under)]
    built = sorted((told.neck[0] + (math.sin(turn) * ahead - math.cos(turn) * left) * one, told.neck[1] + down * one) for ahead, left, down in built)
    # Only the lower rim of these: the far ear is hidden behind the chin of one who is turned.
    spots = []
    for spot in built:
      while len(spots) > 1 and (spots[-1][0] - spots[-2][0]) * (spot[1] - spots[-2][1]) >= (spots[-1][1] - spots[-2][1]) * (spot[0] - spots[-2][0]):
        spots.pop()
      spots.append(spot)
    spots = numpy.array(spots)
  return y < numpy.interp(x, spots[:, 0], spots[:, 1])


def litOn(solids, order, name, eye, pictured, away, worn, unit):
  """Whether light lies on the breast and shoulders of somebody, carried on to where a drawing covers them: from 0 to 1 for each pixel."""
  height, width = away.shape
  own = order.index(name) * len(parts) + parts.index("trunk")
  faces = [held for held, owners in zip(solids.faces, solids.owners) if int(owners[0]) == own]
  if not faces:
    return numpy.ones((height, width), numpy.float32)
  there = (awayAt(numpy.concatenate(solids.places), numpy.concatenate(faces), eye, width, height) < away + 0.05) & (pictured[..., 3] > 0)
  bright = pictured[..., :3].astype(numpy.float32).max(2) / 255 > 0.45 * max(dict(worn)["coat"])
  spread = lambda what: cv2.GaussianBlur((there & what).astype(numpy.float32), (0, 0), max(1.0, unit * 0.16))
  known = spread(numpy.ones_like(there))
  return numpy.where(known > 0.01, ((spread(bright) / numpy.maximum(known, 1e-6) - 0.32) / 0.06).clip(0, 1), 1).astype(numpy.float32)


def blown(layers, placed, width, height, frame, perHead, wind, isLoose):
  """The drawing at its place in the picture, what is loose in it waving in the wind, later the farther from what is firm."""
  back = cv2.invertAffineTransform(placed)
  down, across = numpy.mgrid[0:height, 0:width].astype(numpy.float32)
  x, y = (back[row, 0] * across + back[row, 1] * down + back[row, 2] for row in (0, 1))
  strength = float(numpy.linalg.norm(wind))
  if isLoose and strength > 1e-3:
    loose = cv2.remap(layers[..., 5], x.astype(numpy.float32), y.astype(numpy.float32), cv2.INTER_LINEAR)
    far = numpy.hypot(x, y) / perHead
    wave = 0.35 + 0.8 * numpy.sin(2 * math.pi * frame / 26 - 5 * loose - 2.2 * far) + 0.35 * numpy.sin(2 * math.pi * frame / 11 - 9 * loose + 3.1 * far)
    way = back[:, :2] @ (wind / strength)
    way = way / numpy.linalg.norm(way)
    # Along the wind, and a little across it, by which locks part and close.
    reach = wave * loose ** 1.3 * min(0.16, 0.5 * strength) * perHead
    flutter = numpy.sin(2 * math.pi * frame / 17 - 7 * loose + 4 * far) * loose ** 1.3 * min(0.07, 0.22 * strength) * perHead
    x, y = x - way[0] * reach + way[1] * flutter, y - way[1] * reach - way[0] * flutter
  return inTwo(layers, lambda part: cv2.remap(part, x.astype(numpy.float32), y.astype(numpy.float32), cv2.INTER_LINEAR))


def inTwo(layers, work):
  """OpenCV takes no more than four layers at once."""
  return numpy.dstack([work(layers[..., :3]), work(layers[..., 3:])])


def hang(folder, name, keys, frame, eye, spots, pictured, away, foremost, tint, dark, style, wind=(0, 0, 0), worn=(), lit=None, large=1.0):
  """Lays what hangs on somebody by a frame into the picture of the people, with how far away each pixel is. foremost is how
  far away what can lie before it is (beforeHim), large how large his own head is against a head length. Also, where it lies and what of that is seen before people."""
  height, width = away.shape
  (x, y, far), = eye.seen(spots[f"{name}.neck"], width, height)
  lies, shown = numpy.zeros((2, height, width), bool)
  if far < 0.3:
    return pictured, away, lies, lies
  _, _, lean = seenFrom(eye, spots, name)
  result, near = pictured.astype(numpy.float32) / 255, away.copy()
  for key, share in hungAt(keys, frame):
    if key.drawing is None:
      continue
    told, layers = readDrawing(folder, key.drawing, worn)
    flip = -1 if key.mirrored else 1
    size = eye.focal(height) / far / told.perHead * key.size * large
    chance = numpy.random.default_rng(int(frame) // 2)
    turn = math.radians(lean - told.tilt * flip + key.tilt + key.trembles * chance.normal(0, 0.45))
    # From the picture's pixels to those of the drawing: its neck lies on his.
    placed = numpy.array([[math.cos(turn) * size * flip, -math.sin(turn) * size, 0], [math.sin(turn) * size * flip, math.cos(turn) * size, 0]])
    placed[:, 2] = (x, y) - placed[:, :2] @ told.neck
    whole, unshrunk = layers.shape[0], placed
    if size < 0.7:
      # Warping alone would pick single pixels out of a large drawing.
      small = max(size, 0.02)
      shrunk = inTwo(layers, lambda part: cv2.resize(part, None, fx=small, fy=small, interpolation=cv2.INTER_AREA))
      scaled = numpy.array([shrunk.shape[1] / layers.shape[1], shrunk.shape[0] / layers.shape[0]])
      layers, placed = shrunk, numpy.column_stack([placed[:, 0] / scaled[0], placed[:, 1] / scaled[1], placed[:, 2]])
    laid = blown(layers, placed, width, height, frame, told.perHead * layers.shape[0] / whole, eye.matrix[:2] @ numpy.asarray(wind, float) * (1, -1), told.loose is not None)
    cover, shadow = laid[..., 3], laid[..., 4]
    colours = laid[..., :3] / numpy.maximum(cover, 1e-4)[..., None]
    shade = (shadow / numpy.maximum(cover, 1e-4))[..., None]
    light, _, shaded = tonesOf(tint, 1 - dark)
    cloth = (laid[..., 6] / numpy.maximum(cover, 1e-4)).clip(0, 1)[..., None]
    bright = numpy.minimum(1 - shade, 1.0 if lit is None else lit[..., None])
    onCloth = tint * bright + (1 - dark) * (1 - bright)
    colours = colours * ((light * (1 - shade) + shaded * shade) * (1 - cloth) + onCloth * cloth)
    if style in ("black", "grey"):
      colours = styled(colours.reshape(-1, 3), style).reshape(colours.shape)
    elif style == "light":
      colours = numpy.ones_like(colours)
    lies = lies | (cover * share > 0.5)
    others, wraps, coat = foremost
    back = cv2.invertAffineTransform(unshrunk)
    down, across = numpy.mgrid[0:height, 0:width]
    isFace = aboveJaw(told, *(back[row, 0] * across + back[row, 1] * down + back[row, 2] for row in (0, 1)))
    # A drawing that brings its collar lies on the coat; one that brings none goes down into it.
    free = (others > far - before) & (isFace | (wraps > far - before) & (bool(told.collar) | (coat > far - before)))
    # What cloth has cut off from the face is no throat any more but a patch on his breast; a thread of hair does not join it.
    firm = cv2.erode((free & (cover > 0.05)).astype(numpy.uint8), numpy.ones((3, 3), numpy.uint8), iterations=max(1, round(height / 270)))
    _, pieces = cv2.connectedComponents(firm)
    patches = (firm > 0) & ~numpy.isin(pieces, numpy.unique(pieces[isFace & (firm > 0)]))
    free &= cv2.dilate(patches.astype(numpy.uint8), numpy.ones((3, 3), numpy.uint8), iterations=max(1, round(height / 270)) + 1) == 0
    shown = shown | lies & free
    cover = cover * share * free
    after = result[..., 3] * (1 - cover) + cover
    result[..., :3] = (result[..., :3] * (result[..., 3] * (1 - cover))[..., None] + colours * cover[..., None]) / numpy.maximum(after, 1e-4)[..., None]
    result[..., 3] = after
    near = numpy.where(cover > 0.5, far - before, near)
  return (result * 255 + 0.5).clip(0, 255).astype(numpy.uint8), near, lies, shown
