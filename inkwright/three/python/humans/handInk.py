"""What is drawn on the hands: nails, the marks of the knuckles, the tendons, the folds of the palm."""
import math
import numpy
from . import bodySliders, skinDecal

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


def build(figure):
  sliders = figure.who.sliders
  vertices, faces, widths = [], [], []

  def lay(stroke, project):
    amount = sliders[stroke.amount]
    if amount < 0.0:
      raise ValueError(f"{figure.who.name}: {stroke.amount} is {amount}; what is drawn cannot be less than nothing")
    if amount > 0.0:
      width = stroke.width * math.sqrt(amount)
      strip(vertices, faces, [project(*place) for place in rounded(stroke.places)], width, stroke.taper)
      widths.extend([width] * (len(vertices) - len(widths)))

  for side in bodySliders.sideLetters:
    if f"hand.{side}" in figure.rig["missing"]:
      continue
    hand = bodySliders.Hand(figure.shape, side)
    for finger in (bodySliders.thumb, *bodySliders.fingers):
      lay(nail, onFinger(figure.skin, hand, finger))
    for sign, strokes in ((1.0, backStrokes), (-1.0, palmStrokes)):
      for stroke in strokes:
        lay(stroke, onPalm(figure.skin, hand, sign))
    roots = [((hand.joint(finger, 1) - hand.joint(5, 1)) @ hand.across) / ((hand.joint(2, 1) - hand.joint(5, 1)) @ hand.across) for finger in bodySliders.fingers]
    for root, share in zip(roots, knuckleShares):
      lay(Stroke("lineKnuckles", [(out, root + across) for out, across in knuckle[-share:]], knuckleWidth, knuckleTaper), onPalm(figure.skin, hand, 1.0))
  if not faces:
    return
  item = skinDecal.meshObject(f"{figure.who.name}.handInk", vertices, faces, [figure.paint("ink")], figure.collections(), figure.rig)
  item["ink"] = "none"
  item.data.attributes.new("strokeWidth", "FLOAT", "POINT").data.foreach_set("value", widths)
  figure.carry(item, vertices)


def onFinger(skin, hand, finger):
  start, end = hand.joint(finger, 3), hand.joint(finger, 4)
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
