"""What changes in a shot beside its people and its eye: parts of the place, people and things go, turn black, light or grey, or fly apart,
all at once or from somewhere."""
import dataclasses
import math

import cv2
import numpy

from artwork.curves import DrawingError
from stage.staging import eased, parts as bodyParts

weights = numpy.array([0.3, 0.59, 0.11], numpy.float32)
sides = ("left", "right", "top", "bottom")
styles = {"dark": "black", "black": "black", "grey": "grey", "back": None}
heldBy = "rightHand"


@dataclasses.dataclass
class Step:
  """Names that come to a style from a frame on; comes: over all of it ("whole"), from the edges, a side or a place of the shot."""
  names: tuple
  style: str | None
  comes: str
  at: float
  over: float

  def share(self, frame, drawn=2):
    return min(max((frame - self.at + drawn) / max(self.over, drawn), 0.0), 1.0)


def stepsOf(goes, kinds, first):
  """The goes of a shot as steps in the order of their frames, and those in which something flies apart or cracks."""
  steps, aparts, cracks = [], [], []
  known = list(dict.fromkeys(name for names in kinds.values() for name in names))
  for go in sorted(goes, key=lambda go: go.at):
    asked = [go.what] if isinstance(go.what, str) else go.what
    names = tuple(known) if "everything" in asked else tuple(name for name in asked if name in known)
    strange = [name for name in asked if name not in known and name != "everything"]
    if strange:
      raise DrawingError(f"goes: there is no {', '.join(strange)}; there are everything, {', '.join(known)}")
    for name in asked:
      fits = [kind for kind, names in kinds.items() if name in names]
      if len(fits) > 1:
        raise DrawingError(f"goes: {name} is {' and '.join(fits)}: give the thing an id, to which alone it then answers")
    word, _, where = go.how.partition(" from ")
    where = where.removeprefix("the ")
    if where == "hand":
      where = f"{first}.{heldBy}"
    if word == "apart" and where in ("", "below"):
      aparts.append((names, where == "below", go.at, go.over))
      steps.append(Step(names, "gone", "whole", go.at + go.over, 0))
    elif go.how == "cracks":
      cracks.append((names, go.at, go.over))
    elif go.how == "to light":
      steps += [Step(names, "light", "whole", go.at, go.over / 2), Step(names, "gone", "whole", go.at + go.over / 2, go.over / 2)]
    elif word in styles:
      steps.append(Step(names, styles[word], where or "whole", go.at, go.over))
    else:
      if go.how != "fades":
        raise DrawingError(f"goes: something fades, goes to light, cracks, flies apart (from below), or is {', '.join(styles)} from somewhere, not {go.how!r}")
      steps.append(Step(names, "gone", "whole", go.at, go.over))
  return sorted(steps, key=lambda step: step.at), aparts, cracks


def coveredBy(comes, share, height, width, frame, spot):
  """How far what comes from somewhere has covered each pixel: with a share of 1 all of them. spot is where a place lies in the picture."""
  if comes == "whole":
    return numpy.float32(eased(share, "steady"))
  down, across = numpy.mgrid[0:1:height * 1j, 0:1:width * 1j]
  if comes == "edges":
    gone, soft = 1 - 2 * numpy.maximum(abs(across - 0.5), abs(down - 0.5)), 0.12
    along = numpy.arctan2(down - 0.5, across - 0.5)
    gone = gone + 0.05 * numpy.sin(along * 9 + 1) + 0.04 * numpy.sin(along * 17)
  elif comes in sides:
    gone, along = {"left": (across, down), "right": (1 - across, down), "top": (down, across), "bottom": (1 - down, across)}[comes]
    # Its rim runs in tongues, like oil.
    gone, soft = gone + 0.06 * numpy.sin(along * 9 + frame * 0.11) + 0.03 * numpy.sin(along * 23 - frame * 0.17), 0.015
  else:
    gone, soft = numpy.hypot(across - spot[0], (down - spot[1]) * height / width) / 1.1, 0.25
  return ((share * (1.1 + soft + 0.1) - 0.1 - gone) / soft).clip(0, 1)[..., None].astype(numpy.float32)


def styled(colours, style):
  """Colours in rows, of any scale, as a style has them."""
  if style == "black":
    return colours * 0
  return numpy.repeat((colours @ weights)[:, None], 3, axis=1) if style == "grey" else colours


def flownApart(corners, middle, reach, share, fromBelow=False):
  """Triangles (one, three corners, xyz) on their way outward from a middle, each turning small as it goes."""
  centres = corners.mean(1)
  if fromBelow:
    low, high = centres[:, 1].min(), centres[:, 1].max()
    share = (share * 1.7 - (centres[:, 1] - low) / max(high - low, 1e-6) * 0.7).clip(0, 1)
  share = numpy.broadcast_to(share, len(centres))[:, None]
  chance = numpy.random.default_rng(11)
  away = (centres - middle) * (1, 0.35, 1)
  away = away / numpy.maximum(numpy.linalg.norm(away, axis=1), 1e-6)[:, None] + chance.normal(0, 0.25, centres.shape) + (0, 0.25 if fromBelow else 0.05, 0)
  gone = centres + away * share ** 1.4 * reach * chance.uniform(0.6, 1.4, len(centres))[:, None]
  return (corners - centres[:, None]) * (1 - share[..., None] ** 2) + gone[:, None]


def sceneApart(scene, since, share, reach):
  """Sends what was laid into a scene after some counts of balls and faces outward in pieces."""
  balls, faces = scene.balls[since[0]:], scene.corners[since[1]:]
  middle = numpy.concatenate([held[:, :3] for held in balls] + [held[:, :9].reshape(-1, 3) for held in faces]).mean(0)
  for index, held in enumerate(balls, since[0]):
    centres = held[:, :3]
    # Each ball is a triangle to the rule of the pieces, which turns it small and carries it off.
    moved = flownApart(centres[:, None] + numpy.array([[1.0, 0, 0], [-0.5, 0, 0], [-0.5, 0, 0]]), middle, reach, share)
    scene.balls[index] = numpy.column_stack([moved.mean(1), held[:, 3] * (1 - share ** 2) * 0.7, held[:, 4]])
  for index, held in enumerate(faces, since[1]):
    scene.corners[index] = numpy.column_stack([flownApart(held[:, :9].reshape(-1, 3, 3), middle, reach, share).reshape(-1, 9), held[:, 9]])


def cracked(picture, mask, share):
  """Dark jagged lines that run over what the mask covers, with light in them, more and longer as they go on."""
  rows, columns = numpy.nonzero(mask)
  if not len(rows):
    return picture
  chance, lines = numpy.random.default_rng(23), []
  wide = max(float(numpy.ptp(rows)), float(numpy.ptp(columns)), 1.0)
  for line in range(9):
    reached = min(max(share * 1.8 - line * 0.09, 0), 1)
    index, angle = chance.integers(len(rows)), chance.uniform(0, 2 * math.pi)
    turns, spot = chance.normal(0, 0.7, 9), numpy.array([columns[index], rows[index]], float)
    spots = [spot]
    for turn in turns[:round(reached * 9)]:
      spots.append(spots[-1] + numpy.array([math.cos(angle + turn), math.sin(angle + turn)]) * wide * 0.11)
    lines.append((numpy.array(spots) * 16).astype(numpy.int32))
  thick, result = max(1, round(wide / 110)), picture.astype(numpy.float32).copy()
  for colour, much in (((0.03, 0.02, 0.05), thick + 2), ((1, 1, 0.92), thick)):
    drawn = numpy.zeros(mask.shape, numpy.uint8)
    if colour[0] == 1 and picture[mask].mean() > 0.55:
      # On stone as pale as its light a line of light would be nothing but a hole in the dark one.
      break
    cv2.polylines(drawn, [line for line in lines if len(line) > 1], False, 255, much, cv2.LINE_AA, 4)
    result += (numpy.array(colour, numpy.float32) - result) * (drawn / 255 * mask)[..., None].astype(numpy.float32)
  return result


def peopleStyled(solids, played, style, aparts):
  """Changes the solids of the people and of the things they hold: style by name, aparts (share, from below) by name."""
  order, count = list(played.somebodies), len(played.somebodies) * len(bodyParts)
  things = [thing.id or thing.what for thing in played.stage.things]
  kept, starts = [], numpy.cumsum([0, *(len(places) for places in solids.places)])
  before = len(solids.faces)
  for index in range(before):
    owner = int(solids.owners[index][0])
    name = order[owner // len(bodyParts)] if owner < count else things[owner - count]
    told = style.get(name)
    if told == "gone":
      continue
    solids.colours[index] = styled(solids.colours[index], told) if told != "light" else solids.colours[index] * 0 + 255
    if told == "light":
      solids.glows[index] = numpy.ones_like(solids.glows[index])
    if name not in aparts:
      kept.append(index)
      continue
    share, fromBelow, middle = aparts[name]
    places, faces = solids.places[index], solids.faces[index] - starts[index]
    corners = flownApart(places[faces], middle, 7, share, fromBelow)
    kept.append(len(solids.faces))
    solids.places.append(corners.reshape(-1, 3))
    solids.normals.append(solids.normals[index][faces].reshape(-1, 3))
    solids.cloth.append(solids.cloth[index][faces].reshape(-1, 4))
    solids.faces.append(numpy.arange(len(faces) * 3).reshape(-1, 3) + solids.count)
    solids.count += len(faces) * 3
    for held in (solids.colours, solids.owners, solids.glows):
      held.append(held[index])
  heads = []
  for head in solids.heads:
    name = order[head["owner"] // len(bodyParts)]
    if style.get(name) != "gone" and name not in aparts:
      heads.append({**head, "drawn": [{**shape, "colour": None if shape["colour"] is None else styled(shape["colour"][None], style.get(name))[0]} for shape in head["drawn"]]})
  solids.heads = heads
  if not kept:
    solids.places.clear()
  for name in ("faces", "colours", "owners", "glows"):
    setattr(solids, name, [getattr(solids, name)[index] for index in kept])


def requireSpot(comes):
  if comes not in ("whole", "edges", *sides) and "." not in comes:
    raise DrawingError(f"something comes from the edges, {', '.join(sides)} or a place such as \"smith.rightHand\", not from {comes!r}")
