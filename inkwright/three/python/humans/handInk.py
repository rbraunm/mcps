"""What is drawn on the hands: nails, the marks of the knuckles, the tendons, the folds of the palm, and what some poses add to them."""
import math
import numpy
from . import bodySliders, hands, meshData, skinDecal
from .figure import follow

lift = 0.001
stationSpacing = 0.0015
thinnest = 0.15
fingerCast, palmCast = 0.017, 0.045


class Stroke:
  """A line on one part of the hand: through places given along the part and round it, its width in metres and how far each end thins out."""

  def __init__(self, amount, places, width, taper):
    self.amount, self.places, self.width, self.taper = amount, places, width, taper


# On a finger's last piece: how far along it, then degrees from its back toward the thumb.
nail = Stroke("lineNails", ((0.84, -56.0), (0.62, -54.0), (0.48, -34.0), (0.44, 0.0), (0.48, 34.0), (0.62, 54.0), (0.84, 56.0)), 0.0009, (0.3, 0.3))
# On the back or the palm: how far from the wrist to the knuckles, then how far across from the little finger's root (0) to the index's (1).
backStrokes = (
  Stroke("lineTendons", ((0.52, 0.76), (0.66, 0.82), (0.8, 0.88)), 0.0013, (0.5, 0.7)),
  Stroke("lineTendons", ((0.36, 0.58), (0.56, 0.61), (0.76, 0.64)), 0.0014, (0.4, 0.8)),
  Stroke("lineTendons", ((0.56, 0.36), (0.68, 0.35), (0.79, 0.33)), 0.0012, (0.5, 0.7)),
)
knuckle = ((0.9, -0.055), (0.98, -0.045), (1.0, 0.015), (0.94, 0.065))
# How many of the mark's four places each knuckle shows, from the index to the little finger: equal marks look stamped.
knuckleShares = (4, 4, 3, 2)
knuckleWidth, knuckleTaper = 0.0013, (0.3, 0.6)
palmStrokes = (
  Stroke("linePalm", ((0.9, 0.98), (0.7, 0.72), (0.45, 0.6), (0.18, 0.6)), 0.0012, (0.2, 0.7)),
)


def creases(places, width):
  """Short marks across a finger's back beside a joint: how far along the piece, from which side to which."""
  return [((share, near), (share + 0.02, (near + far) / 2.0), (share, far), width) for share, near, far in places]


# What a pose draws beside the marks every hand has: strokes on a finger's piece (finger, piece, places, width) and on the back (places, width).
offeredFingers = [
  *((finger, piece, places, width) for finger in bodySliders.fingers for piece in (1, 2) for *places, width in creases(((0.9, 8.0, 46.0), (1.02, 14.0, 52.0)), 0.0011)),
  *((bodySliders.thumb, 2, places, width) for *places, width in creases(((0.92, -40.0, 20.0), (1.04, -30.0, 30.0)), 0.001)),
]
offeredBack = (
  (((0.16, 0.84), (0.46, 0.76), (0.74, 0.8), (1.0, 0.7)), 0.0068),
  (((0.4, 0.44), (0.66, 0.4), (0.94, 0.43)), 0.0055),
  (((0.0, 0.52), (0.14, 0.56), (0.32, 0.54)), 0.0045),
  (((0.86, 1.04), (0.93, 0.95), (1.0, 0.97), (1.03, 1.06)), 0.0013),
)
poseDrawings = {"offered": (offeredFingers, offeredBack)}
sunk = 0.004


class Drawing:
  """Ribbons being laid on a hand, with where each point goes when the drawing is taken off."""

  def __init__(self):
    self.vertices, self.faces, self.widths, self.hidden = [], [], [], []

  def lay(self, places, project, width, taper):
    first = len(self.vertices)
    stations = strip(self.vertices, self.faces, [project(*place) for place in rounded(places)], width, taper)
    self.hidden.extend(point - normal * sunk for point, normal in zip(*stations) for _ in range(2))
    self.widths.extend([width] * (len(self.vertices) - first))

  def item(self, figure, name):
    item = skinDecal.meshObject(f"{figure.who.name}.{name}", self.vertices, self.faces, [figure.paint("ink")], figure.collections(), figure.rig)
    item["ink"] = "none"
    item.data.attributes.new("strokeWidth", "FLOAT", "POINT").data.foreach_set("value", self.widths)
    figure.carry(item, self.vertices)
    return item


def build(figure):
  sliders = figure.who.sliders
  always = Drawing()

  def lay(stroke, project):
    amount = sliders[stroke.amount]
    if amount < 0.0:
      raise ValueError(f"{figure.who.name}: {stroke.amount} is {amount}; what is drawn cannot be less than nothing")
    if amount > 0.0:
      always.lay(stroke.places, project, stroke.width * math.sqrt(amount), stroke.taper)

  for side in bodySliders.sideLetters:
    if f"hand.{side}" in figure.rig["missing"]:
      continue
    hand = bodySliders.Hand(figure.shape, side)
    for finger in (bodySliders.thumb, *bodySliders.fingers):
      lay(nail, onFinger(figure.skin, hand, finger, 3))
    for sign, strokes in ((1.0, backStrokes), (-1.0, palmStrokes)):
      for stroke in strokes:
        lay(stroke, onPalm(figure.skin, hand, sign))
    roots = [((hand.joint(finger, 1) - hand.joint(5, 1)) @ hand.across) / ((hand.joint(2, 1) - hand.joint(5, 1)) @ hand.across) for finger in bodySliders.fingers]
    for root, share in zip(roots, knuckleShares):
      lay(Stroke("lineKnuckles", [(out, root + across) for out, across in knuckle[-share:]], knuckleWidth, knuckleTaper), onPalm(figure.skin, hand, 1.0))
    for pose, (onFingers, onBack) in poseDrawings.items():
      drawing = Drawing()
      for finger, piece, places, width in onFingers:
        drawing.lay(places, onFinger(figure.skin, hand, finger, piece), width, (0.4, 0.4))
      for places, width in onBack:
        drawing.lay(places, onPalm(figure.skin, hand, 1.0), width, (0.5, 0.35))
      shownWith(drawing.item(figure, f"handInk.{pose}.{side}"), figure.rig, hands.drawingControl(side, pose), drawing.hidden)
  if always.faces:
    always.item(figure, "handInk")


def shownWith(item, rig, control, hidden):
  """Lets the drawing lie on the skin only as far as the rig's control says, and under it otherwise."""
  shown = meshData.readCoordinates(item.data)
  meshData.writeCoordinates(item.data, numpy.array(hidden))
  item.shape_key_add(name="Basis")
  key = item.shape_key_add(name=control)
  key.data.foreach_set("co", shown.reshape(-1))
  rig[control] = 0.0
  rig.id_properties_ui(control).update(min=0.0, max=1.0)
  follow(key.driver_add("value"), rig, control)


def onFinger(skin, hand, finger, piece):
  start, end = hand.joint(finger, piece), hand.joint(finger, piece + 1)
  along, back, side = hand.fingerSides(finger, end - start)

  def project(share, degrees):
    direction = back * math.cos(math.radians(degrees)) + side * math.sin(math.radians(degrees))
    return skin.project(start + (end - start) * share + direction * fingerCast, -direction)
  return project


def onPalm(skin, hand, sign):
  little, index = hand.joint(5, 1), hand.joint(2, 1)

  def project(out, across):
    root = little + (index - little) * across
    wrist = hand.pivot + hand.across * (across - 0.5) * 0.045
    return skin.project(wrist + (root - wrist) * out + hand.back * sign * palmCast, -hand.back * sign)
  return project


def rounded(places):
  """The line through the places with its corners cut twice."""
  points = numpy.array(places, dtype=float)
  for _ in range(2):
    cut = numpy.concatenate([points[:-1] * 0.75 + points[1:] * 0.25, points[:-1] * 0.25 + points[1:] * 0.75])
    order = numpy.arange(len(points) - 1)
    points = numpy.concatenate([points[:1], cut[numpy.stack([order, order + len(order)], axis=1).ravel()], points[-1:]])
  return points


def strip(vertices, faces, stations, width, taper):
  """Adds a ribbon through the places, two points to a station; returns the stations and the skin's normals there."""
  points, normals = (numpy.array(part) for part in zip(*stations))
  shares = numpy.concatenate([[0.0], numpy.cumsum(numpy.linalg.norm(numpy.diff(points, axis=0), axis=1))])
  count = max(int(shares[-1] / stationSpacing), 4) + 1
  shares /= shares[-1]
  even = numpy.linspace(0.0, 1.0, count)
  points, normals = (numpy.stack([numpy.interp(even, shares, part[:, axis]) for axis in range(3)], axis=1) for part in (points, normals))
  along = numpy.gradient(points, axis=0)
  across = numpy.cross(normals, along)
  across /= numpy.linalg.norm(across, axis=1)[:, None]
  thickness = numpy.sqrt(numpy.clip(even / taper[0], thinnest, 1.0) * numpy.clip((1.0 - even) / taper[1], thinnest, 1.0))
  start = len(vertices)
  for point, normal, side, share in zip(points, normals, across, thickness):
    vertices.extend(point + normal * lift + side * width / 2.0 * share * sign for sign in (-1.0, 1.0))
  faces.extend((start + 2 * index, start + 2 * index + 1, start + 2 * index + 3, start + 2 * index + 2) for index in range(count - 1))
  return points, normals
