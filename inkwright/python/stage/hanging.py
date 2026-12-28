"""Drawings hung on somebody's neck in place of his head in space: placed, turned and sized as his head is, covered by what is nearer, in the light of
the shot. A drawing is of one side; where he is seen too far from it, it is refused and not bent."""
import functools
import json
import math
import os

import cv2
import numpy

from artwork.curves import DrawingError
from artwork.models import Finite, Name, Size, Strict
from people.model import Pair
from stage.changing import styled
from stage.drawn import tonesOf
from stage.figure import parts
from stage.shots import checked, hungAt

folderName = "heads"
farthestOff = 25
# How far before the joint of the neck the drawing lies, so that chin and hair cover the neck and a collar or a hand before them covers the drawing.
before = 0.3
headParts = [index for index, part in enumerate(parts) if part in ("head", "hair") or part.startswith("lock")]


class HeadDrawing(Strict):
  """picture: a file beside this one, clear where nothing is drawn; shadow: another of the same size, white where the drawn shadow lies, which
  the light of a shot then darkens; loose: a third, black where the drawing is firm and the lighter the more it goes with the wind, white at the tips of hair; neck: where in it the head sits on the neck; perHead: how many of its pixels make a head length; side: which way he looks in it,
  0 at us, 90 to the picture's right, -45 half to the left; rise: how many degrees we stand above his eyes; tilt: how far it leans clockwise as drawn;
  lightFrom: from which side of the picture its shadow is drawn."""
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


@functools.lru_cache(maxsize=64)
def readDrawing(folder, name):
  path = os.path.join(folder, folderName, f"{name}.json")
  if not os.path.isfile(path):
    held = os.path.join(folder, folderName)
    there = sorted(file[:-5] for file in os.listdir(held) if file.endswith(".json")) if os.path.isdir(held) else []
    raise DrawingError(f"there is no head {name}; there are {', '.join(there) or 'none'}")
  with open(path, encoding="utf-8") as file:
    told = checked(HeadDrawing, json.load(file), f"the head {name}")
  pictures = []
  for part in (told.picture, told.shadow, told.loose):
    if part is not None:
      picture = cv2.imdecode(numpy.fromfile(os.path.join(folder, folderName, part), numpy.uint8), cv2.IMREAD_UNCHANGED)
      if picture is None:
        raise DrawingError(f"the head {name}: {part} is no picture")
      pictures.append(picture)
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
  # Covered colours and the shadow in them, so that shrinking mixes nothing in from what is clear.
  return told, numpy.dstack([colours[..., :3] * colours[..., 3:], colours[..., 3], shadow * colours[..., 3], loose])


def seenFrom(eye, spots, name):
  """Which way he looks in the picture, how far the eye stands above him, and how far his head leans clockwise."""
  toEye = eye.position - spots[f"{name}.neck"]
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


def withoutHeads(solids, order, names):
  """Takes the heads in space of some away, where drawings hang."""
  bare = {order.index(name) * len(parts) + part for name in names for part in headParts}
  kept, necks = [index for index, owners in enumerate(solids.owners) if int(owners[0]) not in bare], {order.index(name) * len(parts) + parts.index("neck") for name in names}
  for index in kept:
    if int(solids.owners[index][0]) in necks:
      # His own neck stays behind the drawn one, thinner, so that nothing of it shows beside that.
      rings = solids.places[index].reshape(-1, 12, 3)
      solids.places[index] = (rings.mean(1, keepdims=True) + (rings - rings.mean(1, keepdims=True)) * 0.7).reshape(-1, 3)
  for name in ("faces", "colours", "owners", "glows"):
    setattr(solids, name, [getattr(solids, name)[index] for index in kept])
  solids.heads = [head for head in solids.heads if head["owner"] not in bare]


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


def hang(folder, name, keys, frame, eye, spots, pictured, away, tint, dark, style, wind=(0, 0, 0)):
  """Lays what hangs on somebody by a frame into the picture of the people, with how far away each pixel is. Also, where it lies and what of that is seen
  before people."""
  height, width = away.shape
  (x, y, far), = eye.seen(spots[f"{name}.neck"], width, height)
  lies = numpy.zeros((height, width), bool)
  if far < 0.3:
    return pictured, away, lies, lies
  _, _, lean = seenFrom(eye, spots, name)
  result, near = pictured.astype(numpy.float32) / 255, away.copy()
  for key, share in hungAt(keys, frame):
    if key.drawing is None:
      continue
    told, layers = readDrawing(folder, key.drawing)
    flip = -1 if key.mirrored else 1
    size = eye.focal(height) / far / told.perHead * key.size
    chance = numpy.random.default_rng(int(frame) // 2)
    turn = math.radians(lean - told.tilt * flip + key.tilt + key.trembles * chance.normal(0, 0.45))
    # From the picture's pixels to those of the drawing: its neck lies on his.
    placed = numpy.array([[math.cos(turn) * size * flip, -math.sin(turn) * size, 0], [math.sin(turn) * size * flip, math.cos(turn) * size, 0]])
    placed[:, 2] = (x, y) - placed[:, :2] @ told.neck
    whole = layers.shape[0]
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
    colours = colours * (light * (1 - shade) + shaded * shade)
    if style in ("black", "grey"):
      colours = styled(colours.reshape(-1, 3), style).reshape(colours.shape)
    elif style == "light":
      colours = numpy.ones_like(colours)
    lies = lies | (cover * share > 0.5)
    cover = cover * share * (away > far - before)
    after = result[..., 3] * (1 - cover) + cover
    result[..., :3] = (result[..., :3] * (result[..., 3] * (1 - cover))[..., None] + colours * cover[..., None]) / numpy.maximum(after, 1e-4)[..., None]
    result[..., 3] = after
    near = numpy.where(cover > 0.5, numpy.minimum(near, far - before), near)
  return (result * 255 + 0.5).clip(0, 255).astype(numpy.uint8), near, lies, lies & (away > far - before)
