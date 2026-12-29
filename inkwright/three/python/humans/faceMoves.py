import numpy

reach = 1.0


def along(axis, gain, pivot=0.0, of=None):
  """A move along an axis that grows with the point's distance from the pivot along another (or the same) axis."""
  def move(place):
    offset = numpy.zeros(3)
    offset[axis] = gain * (place[axis if of is None else of] - pivot)
    return offset
  return move


across, forward, up = 0, 1, 2
profile = ("foreheadMiddle", "browMiddle", "browInner", "nasion", "noseTip", "noseTipUnder", "noseBase", "ridgeTop", "ridgeTip", "noseSideMiddle",
  "wing", "wingUnder", "lipGroove", "lipUpper", "lipUpperSide", "lipLower", "lipLowerSide", "chinGroove", "chinFront", "chinFrontSide", "chinUnder",
  "chinCorner", "throatFront", "mouthLine")
edge = ("edgeHigh", "edgeCheekbone", "edgeMiddle", "edgeLow", "edgeJaw")
sides = ("temple", "sideHigh", "sideMiddle", "sideLow", "jawEar", "jawHigh", "jawSide", "jawCorner", "jawBack", "browTail", *edge)
mouth = ("lipGroove", "lipUpper", "lipUpperSide", "lipLower", "lipLowerSide", "chinGroove", "mouthLine")
brow = ("browUpper", "browLower")
eyelids = ("eyeUpper", "eyeLower")

# Every head slider: which named points of the drawn head it moves, and how far at a value of 1, in half distances between the eyes.
# A name moves all points of its group (the eyelids, the mouth's line and the drawn brow's edges are rows of points).
moves = {
  "faceWidth": {name: along(across, 0.2) for name in (*sides, "browOuter", "outsideEye", "foreheadSide", "earTop", "earBack", "earLobe", "jawMiddle")},
  "faceLength": {name: along(up, 0.15) for name in (*(name for name in profile if not name.startswith(("brow", "fore", "nasion"))), "cheekFront", "cheekLow",
    "edgeMiddle", "edgeLow", "edgeJaw", "jawSide", "jawFront", "jawMiddle", "jawBack", "jawCorner", "jawHigh", "throat", "throatSide")},
  "eyeDepth": {name: (0.0, 0.3, 0.0) for name in profile},
  "foreheadSlope": {"hairline": (0.0, -0.4, 0.0), "foreheadMiddle": (0.0, -0.2, 0.0), "foreheadSide": (0.0, -0.2, 0.0)},
  "foreheadHeight": {"hairline": (0.0, 0.0, 0.3), "foreheadMiddle": (0.0, 0.0, 0.15), "foreheadSide": (0.0, 0.0, 0.15)},
  "browRidge": {"browMiddle": (0.0, 0.2, 0.0), "browInner": (0.0, 0.25, 0.0), "browOver": (0.0, 0.25, 0.0), "browOuter": (0.0, 0.2, 0.0)},
  "browHeight": {**{name: (0.0, 0.0, 0.2) for name in brow}, "browInner": (0.0, 0.0, 0.1), "browOver": (0.0, 0.0, 0.1), "browOuter": (0.0, 0.0, 0.1)},
  "browThickness": {"browUpper": lambda place: numpy.array([0.0, 0.0, 0.1 * browFullness(place)]), "browLower": lambda place: numpy.array([0.0, 0.0, -0.1 * browFullness(place)])},
  "browSlant": {name: along(up, 0.25, 1.0, across) for name in brow},
  "browArch": {name: lambda place: numpy.array([0.0, 0.0, 0.25 * numpy.exp(-((place[0] - 1.5) / 0.4) ** 2)]) for name in brow},
  "browTail": {name: lambda place: numpy.array([0.0, 0.0, -0.3 * max(0.0, min(1.0, (place[0] - 1.45) / 0.5))]) for name in brow},
  "browLength": {name: along(across, 0.2, 0.25) for name in brow},
  "eyeWidth": {name: along(across, 0.3, 1.0) for name in eyelids},
  "eyeOpen": {"eyeUpper": lambda place: numpy.array([0.0, 0.0, 0.12 * eyeBulge(place)]), "eyeLower": lambda place: numpy.array([0.0, 0.0, -0.08 * eyeBulge(place)])},
  "eyeStare": {"eyeUpper": lambda place: numpy.array([0.0, 0.0, (0.035 + 0.12 * (place[0] - 0.5)) * eyeBlock(place)]), "eyeLower": lambda place: numpy.array([0.0, 0.0, -0.09 * eyeBlock(place)])},
  "eyeSlant": {name: along(up, 0.25, 1.0, across) for name in eyelids},
  "noseBridge": {"nasion": (0.0, 0.25, 0.0), "ridgeTop": (0.0, 0.25, 0.0), "noseSideTop": (0.0, 0.1, 0.0)},
  "noseForward": {"noseTip": (0.0, 0.4, 0.0), "noseTipUnder": (0.0, 0.4, 0.0), "ridgeTip": (0.0, 0.4, 0.0), "wing": (0.0, 0.2, 0.0), "wingUnder": (0.0, 0.2, 0.0), "noseBase": (0.0, 0.1, 0.0)},
  "noseLength": {name: (0.0, 0.0, -0.3) for name in ("noseTip", "noseTipUnder", "noseBase", "ridgeTip", "wing", "wingUnder")},
  "noseTipDrop": {"noseTip": (0.0, 0.0, -0.2), "noseTipUnder": (0.0, 0.0, -0.1), "ridgeTip": (0.0, 0.0, -0.2)},
  "noseWidth": {"wing": (0.2, 0.0, 0.0), "wingUnder": (0.15, 0.0, 0.0), "noseSideMiddle": (0.15, 0.0, 0.0), "noseSideTop": (0.1, 0.0, 0.0)},
  "noseRidge": {"ridgeTop": (0.1, 0.0, 0.0), "ridgeTip": (0.12, 0.0, 0.0)},
  "cheekbone": {"edgeCheekbone": (0.2, 0.1, 0.0), "cheekUnderEye": (0.0, 0.2, 0.0), "underLid": (0.0, 0.1, 0.0), "sideMiddle": (0.1, 0.0, 0.0)},
  "cheekForward": {"edgeHigh": (0.0, 0.3, 0.0), "edgeCheekbone": (0.0, 0.4, 0.0), "edgeMiddle": (0.0, 0.25, 0.0), "outsideEye": (0.0, 0.1, 0.0)},
  "faceWedge": {"cheekLow": (0.0, -0.25, 0.0), "edgeLow": (0.0, -0.15, 0.0), "edgeJaw": (0.0, -0.3, 0.0), "jawFront": (0.0, -0.3, 0.0), "chinCorner": (-0.05, -0.3, 0.0), "chinFrontSide": (-0.03, -0.25, 0.0), "jawMiddle": (0.0, -0.1, 0.0)},
  "cheekHollow": {"jawSide": (-0.1, 0.0, 0.0), "edgeMiddle": (-0.25, -0.1, 0.0), "edgeLow": (-0.25, -0.1, 0.0), "cheekFront": (0.0, -0.2, 0.0), "cheekLow": (0.0, -0.25, 0.0)},
  "mouthHeight": {name: (0.0, 0.0, 0.3) for name in mouth},
  "mouthWidth": {"mouthLine": lambda place: numpy.array([0.5 * place[0], -0.3 * place[0] ** 2, 0.0])},
  "mouthCurve": {"mouthLine": lambda place: numpy.array([0.0, 0.0, 0.2 * place[0] ** 2])},
  "mouthForward": {name: (0.0, 0.25, 0.0) for name in mouth},
  "lipFullness": {"lipUpper": (0.0, 0.08, 0.1), "lipUpperSide": (0.0, 0.08, 0.1), "lipLower": (0.0, 0.08, -0.1), "lipLowerSide": (0.0, 0.08, -0.1)},
  "jawWidth": {"jawSide": (0.35, 0.0, 0.0), "jawEar": (0.15, 0.0, 0.0), "jawHigh": (0.3, 0.0, 0.0), "jawCorner": (0.4, 0.0, 0.0), "jawBack": (0.4, 0.0, 0.0), "jawMiddle": (0.35, 0.0, 0.0), "jawFront": (0.25, 0.0, 0.0), "edgeLow": (0.1, 0.0, 0.0), "edgeJaw": (0.2, 0.0, 0.0)},
  "jawCorner": {"jawHigh": (0.0, -0.1, -0.1), "jawCorner": (0.0, -0.15, -0.3), "jawBack": (0.0, 0.0, -0.25), "jawMiddle": (0.0, 0.0, -0.15)},
  "chinWidth": {"chinCorner": (0.3, 0.0, 0.0), "jawFront": (0.25, 0.0, 0.0), "chinFrontSide": (0.2, 0.0, 0.0), "jawMiddle": (0.1, 0.0, 0.0)},
  "chinForward": {"chinFront": (0.0, 0.4, 0.0), "chinFrontSide": (0.0, 0.4, 0.0), "chinUnder": (0.0, 0.3, 0.0), "chinCorner": (0.0, 0.3, 0.0), "jawFront": (0.0, 0.1, 0.0), "throatFront": (0.0, 0.2, 0.0)},
  "chinLength": {"chinUnder": (0.0, 0.0, -0.3), "chinCorner": (0.0, 0.0, -0.3), "jawFront": (0.0, 0.0, -0.2), "chinFront": (0.0, 0.0, -0.2), "chinFrontSide": (0.0, 0.0, -0.2), "throatFront": (0.0, 0.0, -0.3), "throat": (0.0, 0.0, -0.2)},
  "earSize": {"earTop": (0.0, 0.0, 0.2), "earBack": (0.05, -0.2, 0.0), "earLobe": (0.0, 0.0, -0.2)},
  "earHeight": {name: (0.0, 0.0, 0.3) for name in ("earTop", "earBack", "earLobe")},
  "earAngle": {"earTop": (0.25, 0.0, 0.0), "earBack": (0.35, 0.0, 0.0), "earLobe": (0.15, 0.0, 0.0)},
}


def browFullness(place):
  """1 along the brow, falling to nearly nothing at its outer end, where the edges meet and must not cross."""
  return min(1.0, max(0.1, (2.0 - place[0]) / 0.6))


def eyeBulge(place):
  """1 over the middle of the eye, 0 at its corners."""
  return max(0.0, 1.0 - ((place[0] - 1.04) / 0.54) ** 2)


def eyeBlock(place):
  """1 nearly from corner to corner of the eye, 0 at both: a lid torn open is blunt at its ends."""
  return max(0.0, 1.0 - ((place[0] - 1.04) / 0.54) ** 6)


def moved(points, values):
  """The drawn head's named points (one place or a row of places each) with the sliders of the values applied; every slider moves the head as it is drawn, so their order does not matter."""
  shifts = {name: numpy.zeros_like(places) for name, places in points.items()}
  for slider, value in values.items():
    for name, shift in moveOf(slider, points).items():
      shifts[name] += shift * value
  return {name: places + shifts[name] for name, places in points.items()}


def moveOf(slider, points):
  """What a value of 1 of the slider does to each named point."""
  shifts = {}
  for name, move in moves[slider].items():
    if name not in points:
      continue
    places = numpy.atleast_2d(points[name])
    shift = numpy.array([move(place) if callable(move) else move for place in places], dtype=float)
    shifts[name] = shift.reshape(points[name].shape)
  return shifts
