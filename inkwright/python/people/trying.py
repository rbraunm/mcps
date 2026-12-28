"""Poses tried out: black figures as small as they are read, the bodies larger, and what can be measured of each."""
import dataclasses
import random

import cv2
import numpy

from artwork.curves import DrawingError
from people.between import between
from people.model import merged
from people.seeing import seenFrom
from people.solving import Body, other, sides, unit

manHeads, smallMan = 7.5, 200
factScale = 36
sharper = 2
paper, ink = (246, 244, 240), (20, 18, 24)
laidOver = (230, 30, 30)
colours = {"trunk": (196, 190, 178), "neck": (214, 176, 150), "head": (222, 184, 156), "leftArm": (210, 132, 92), "leftHand": (226, 176, 146),
  "rightArm": (110, 146, 188), "rightHand": (190, 196, 214), "leftLeg": (178, 122, 96), "rightLeg": (104, 126, 156)}
steps = ((0.35, 1.0), (-0.12, 0.72), (-2, 0.42))
weights = {"loin": 0.3, "neck": 0.2, "pelvis": 0.16, "head": 0.08, "leftElbow": 0.05, "rightElbow": 0.05, "leftKnee": 0.08, "rightKnee": 0.08}


def solved(person, poses):
  """Each pose as a body, or as the reason why there is none."""
  known = {pose.id: pose for pose in person.poses}
  if len({pose.id for pose in poses}) != len(poses):
    raise DrawingError("every pose needs an id of its own")
  known |= {pose.id: pose for pose in poses}
  result = []
  for pose in poses:
    try:
      result.append((pose.id, Body(person, merged(pose, known))))
    except (DrawingError, ValueError) as error:
      result.append((pose.id, str(error)))
  return result


def windowAround(bodies, eye=None):
  """One window for all of them, in heads, so that every figure stands in the same place at the same size."""
  low, high = numpy.full(2, 1e9), numpy.full(2, -1e9)
  for body in bodies:
    seen = seenFrom(body, eye or body.pose.eye)
    for middles, reach in ((seen.balls[:, :2], seen.balls[:, 3:4]), (seen.eggs[:, :2], seen.eggs[:, 12:14])):
      low, high = numpy.minimum(low, (middles - reach).min(0)), numpy.maximum(high, (middles + reach).max(0))
  low, high = low - 0.3, high + 0.3
  return low[0], low[1], high[0] - low[0], high[1] - low[1]


@dataclasses.dataclass
class SheetView:
  """A view of a sheet in head lengths, 0,0 on the ground under him: its name, its window, and what paints a window of it at a scale."""
  name: str
  window: tuple
  painted: object

  def __post_init__(self):
    _, top, _, height = self.window
    if not (2 < -top < 14 and top + height > -0.1):
      raise DrawingError(f"{self.name} is not in head lengths: its 0,0 has to lie on the ground under him and a unit has to be a head, but it goes from {top:g} to {top + height:g}; "
        "import it with that origin and those pixelsPerUnit")


def besideBody(view, body, window, scale, eye):
  """The view in the height of the bodies' window, with the outline of the body, as it is seen from there, laid over it."""
  window = view.window[0], window[1], view.window[2], window[3]
  picture = fitted(view.painted(window, scale), (round(window[3] * scale), round(window[2] * scale)))
  owners, _, _ = seenFrom(body, eye).look(window, scale)
  outlines, _ = cv2.findContours((owners > 0).astype(numpy.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
  ground = round(-window[1] * scale)
  picture[ground:ground + 1] = (150, 150, 150)
  cv2.polylines(picture, outlines, True, laidOver, max(1, round(scale / 40)), cv2.LINE_AA)
  return picture


def shrunk(picture):
  return cv2.resize(picture, None, fx=1 / sharper, fy=1 / sharper, interpolation=cv2.INTER_AREA)


def black(body, window, scale, eye):
  owners, _, _ = seenFrom(body, eye).look(window, scale * sharper)
  return shrunk(numpy.where((owners > 0)[..., None], 0, 255).astype(numpy.uint8).repeat(3, axis=2))


def shaded(body, window, scale, eye):
  """The volumes in three tones, his left side warm and his right side cool, with ink where one ends before another."""
  seen = seenFrom(body, eye)
  owners, depths, lit = seen.look(window, scale * sharper)
  tone = numpy.select([lit > low for low, _ in steps], [share for _, share in steps])
  table = numpy.array([(255, 255, 255), *(colours[name] for name in seen.names)], numpy.float32)
  picture = table[owners] * numpy.where(owners > 0, tone, 1)[..., None]
  ground = round(-window[1] * scale * sharper)
  if 0 <= ground < len(picture):
    picture[ground:ground + sharper][owners[ground:ground + sharper] == 0] = (150, 150, 150)
  edges = numpy.zeros(owners.shape, numpy.uint8)
  for there, here in (((slice(1, None), slice(None)), (slice(None, -1), slice(None))), ((slice(None), slice(1, None)), (slice(None), slice(None, -1)))):
    edges[here] |= (owners[there] != owners[here]) | (numpy.abs(depths[there] - depths[here]) > 0.22)
  edges = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (sharper * 2 - 1, sharper * 2 - 1)))
  picture[edges > 0] = ink
  face = seen.body.frames["head"]
  for aside in (-0.15, 0.15):
    x, y, z, _ = seen.seen(seen.body.joints["skull"] + face[1] * 0.42 + face[0] * 0.4 + face[2] * aside)
    column, row = int((x - window[0]) * scale * sharper), int((y - window[1]) * scale * sharper)
    if (seen.matrix @ face[0])[2] < 0.3 and 0 <= row < owners.shape[0] and 0 <= column < owners.shape[1] and owners[row, column] == seen.names.index("head") + 1 and z - 0.12 < depths[row, column]:
      cv2.circle(picture, (column, row), round(0.05 * scale * sharper), ink, -1, cv2.LINE_AA)
  return shrunk(picture.clip(0, 255).astype(numpy.uint8))


def factsOf(body, eye):
  """What the eye asks of a pose, measured in the outline seen from there."""
  window = windowAround([body], eye)
  seen = seenFrom(body, eye)
  owners, _, _ = seen.look(window, factScale)
  area = lambda *names: seen.outline(window, factScale, names)
  joints, stage, facts = body.joints, body.frames["stage"], {}
  head, _ = area("head")
  for side in sides:
    arm, near = area(f"{side}Arm", f"{side}Hand")
    rest, far = area("trunk", "head", f"{side}Leg", f"{other(side)}Leg")
    shared = arm & rest
    hidden = shared.sum() / arm.sum()
    facts[f"{side}Arm"] = f"{hidden:.0%} within the body's outline" + (f", {'before' if (near[shared] < far[shared]).mean() > 0.5 else 'behind'} it"
      if hidden > 0.05 else "")
  arms, _ = area("leftArm", "leftHand", "rightArm", "rightHand")
  others, _ = area("trunk", "leftArm", "leftHand", "rightArm", "rightHand", "leftLeg", "rightLeg")
  facts["headClear"] = f"{1 - (head & others).sum() / head.sum():.0%}"
  x, y, _, _ = seen.seen(joints["face"])
  rows, columns = numpy.ogrid[:owners.shape[0], :owners.shape[1]]
  face = head & ((columns / factScale + window[0] - x) ** 2 + (rows / factScale + window[1] - y) ** 2 < 0.34 ** 2)
  covered = face & arms & (owners != seen.names.index("head") + 1)
  if (seen.matrix @ body.frames["head"][0])[2] < 0.5 and covered.sum() > 0.03 * face.sum():
    facts["armsBeforeFace"] = f"{covered.sum() / face.sum():.0%}"
  weight = sum(joints[name] * share for name, share in weights.items())
  spots = numpy.array([[joints[side + name] @ stage[axis] for axis in (0, 2)] for side in sides for name in ("Heel", "Toe")])
  outside = beyond(spots, numpy.array([weight @ stage[0], weight @ stage[2]]))
  facts["weight"] = "over the feet" if outside is None else outside
  chord, lower, upper = (seen.matrix @ (joints[end] - joints[start]) for start, end in (("pelvis", "neck"), ("pelvis", "loin"), ("loin", "neck")))
  facts["spine"] = (f"leans {abs(numpy.degrees(numpy.arctan2(chord[0], -chord[1]))):.0f} to the {'right' if chord[0] > 0 else 'left'} in the picture, "
    f"bends {numpy.degrees(numpy.arccos(numpy.clip(unit(lower) @ unit(upper), -1, 1))):.0f}")
  bend = lambda *names: 180 - numpy.degrees(numpy.arccos(numpy.clip(unit(joints[names[0]] - joints[names[1]]) @ unit(joints[names[2]] - joints[names[1]]), -1, 1)))
  facts["bent"] = ", ".join(f"{side} {what} {bend(*(side + name for name in names)):.0f}" for what, names in
    (("elbow", ("Shoulder", "Elbow", "Wrist")), ("knee", ("Hip", "Knee", "Ankle"))) for side in sides)
  facts["tall"] = f"{-window[1] - 0.3:.1f} heads"
  return facts


def beyond(spots, weight):
  """How far the weight falls outside the ground the feet enclose, or None."""
  hull = cv2.convexHull(spots.astype(numpy.float32))
  gap = cv2.pointPolygonTest(hull, tuple(float(value) for value in weight), True)
  if gap >= -0.08:
    return None
  middle = spots.mean(0)
  way = weight - middle
  return f"{-gap:.1f} heads {'in front of' if way[0] > 0 and abs(way[0]) > abs(way[1]) else 'behind' if abs(way[0]) > abs(way[1]) else 'beside'} the feet"


def written(cell, text, size=0.5):
  cv2.putText(cell, text, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, size, (40, 40, 40), 1, cv2.LINE_AA)
  return cell


def headed(picture, text):
  cell = numpy.full((picture.shape[0] + 22, picture.shape[1], 3), 255, numpy.uint8)
  cell[22:] = picture
  return written(cell, text)


def fitted(picture, size):
  cell = numpy.full((*size, 3), 255, numpy.uint8)
  rows, columns = (min(have, room) for have, room in zip(picture.shape, size))
  cell[:rows, :columns] = picture[:rows, :columns]
  return cell


def told(text, size):
  """An empty cell that says why there is no figure."""
  cell = numpy.full((*size, 3), 255, numpy.uint8)
  words, line, row = text.split(), "", 40
  for word in [*words, None]:
    if word is None or len(line) + len(word) > size[1] // 8:
      cv2.putText(cell, line, (6, row), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 170), 1, cv2.LINE_AA)
      line, row = "", row + 18
    line = f"{line} {word}" if line else word
  return cell


def rowsOf(cells, columns):
  rows = []
  for start in range(0, len(cells), columns):
    row = cells[start:start + columns]
    rows.append(numpy.hstack([*row, *(numpy.full_like(row[0], 255) for _ in range(columns - len(row)))]))
  return rows


def stacked(rows):
  width = max(row.shape[1] for row in rows)
  return numpy.vstack([numpy.hstack([row, numpy.full((row.shape[0], width - row.shape[1], 3), 255, numpy.uint8)]) for row in rows])


def tried(person, poses, eyes, halfway, man, columns, sheet=()):
  """The picture of all poses and the facts of each, from its own eye or from each of those given, each with its view of a sheet before them."""
  if len(sheet) > max(1, len(eyes)):
    raise DrawingError(f"each view of a sheet goes with an eye: there are {len(sheet)} views and {len(eyes)} eyes")
  bodies = solved(person, poses)
  standing = [body for _, body in bodies if not isinstance(body, str)]
  if not poses:
    raise DrawingError("there is no pose to try")
  if not standing:
    raise DrawingError("; ".join(f"{name}: {reason}" for name, reason in bodies))
  between_ = [(f"{'half way' if halfway == 1 else f'{number}/{halfway + 1}'} to {second[0]}", between(first[1], second[1], number / (halfway + 1)))
    for first, second in zip(bodies, bodies[1:]) if not (isinstance(first[1], str) or isinstance(second[1], str)) for number in range(1, halfway + 1)]
  columns = min(columns, len(bodies))
  rows = []
  small, large = smallMan / manHeads, man / manHeads
  for index, eye in enumerate(eyes or [None]):
    window = windowAround(standing + [body for _, body in between_], eye)
    view = sheet[index] if index < len(sheet) else None
    if view:
      # Both have to be in it whole, at one size and with their feet on one line.
      top, bottom = min(window[1], view.window[1]), max(window[1] + window[3], min(view.window[1] + view.window[3], 0.8))
      window = window[0], top, window[2], bottom - top
    for kind, scale, group in [*([(black, small, bodies)] if index == 0 else []), (shaded, large, bodies), *([(shaded, large * 0.6, between_)] if index == 0 and between_ else [])]:
      size = round(window[3] * scale), round(window[2] * large)
      made = rowsOf([headed(told(body, size) if isinstance(body, str) else fitted(kind(body, window, scale, eye or body.pose.eye), size),
        name + (f", from {eye.turn:g}" if len(eyes) > 1 and kind is shaded else "")) for name, body in group], columns)
      if view and kind is shaded and group is bodies:
        made[0] = numpy.hstack([headed(besideBody(view, standing[0], window, scale, eye or standing[0].pose.eye), view.name), made[0]])
      rows += made
  first = eyes[0] if eyes else None
  facts = {name: {"refused": body} if isinstance(body, str) else factsOf(body, first or body.pose.eye) for name, body in bodies}
  for name, body in between_:
    found = factsOf(body, first or body.pose.eye)
    if "armsBeforeFace" in found:
      facts.setdefault("halfway", {})[name] = f"arms before {found['armsBeforeFace']} of the face"
  return stacked(rows), facts, blindSheet(bodies, first)


def blindSheet(bodies, eye):
  """The black figures numbered in another order, for a reader who is told nothing, and which is which."""
  known = [(name, body) for name, body in bodies if not isinstance(body, str)]
  random.Random("".join(name for name, _ in known)).shuffle(known)
  window = windowAround([body for _, body in known], eye)
  scale = 2 * smallMan / manHeads
  cells = [headed(black(body, window, scale, eye or body.pose.eye), str(number)) for number, (_, body) in enumerate(known, 1)]
  return numpy.vstack(rowsOf(cells, min(3, len(cells)))), {str(number): name for number, (name, _) in enumerate(known, 1)}
