import numpy
from .skinDecal import Skin

referenceBase = {"sex": "male", "age": 23, "stature": 0.75, "muscle": 0.62, "weight": 0.38, "proportions": 0.9}
referenceRace = {"caucasian": 1.0, "asian": 0.0, "african": 0.0}

# Places on the reference head as (across to the left, forward, up) from the point between the eyes, in half eye distances.
# None is filled in by looking straight from the front (forward) or from the side (across).
features = {
  "skull": {
    "hairline": (0.0, None, 1.9),
    "foreheadMiddle": (0.0, None, 1.05),
    "foreheadSide": (1.15, None, 1.05),
    "temple": (None, -0.75, 0.75),
    "sideHigh": (None, -1.6, 1.0),
    "sideMiddle": (None, -1.5, -0.2),
    "sideLow": (None, -1.3, -1.2),
    "earTop": (None, -2.6, 0.16),
    "earBack": (None, -3.15, -0.4),
    "earLobe": (None, -2.5, -1.45),
  },
  "brow": {
    "browMiddle": (0.0, None, 0.5),
    "browInner": (0.55, None, 0.45),
    "browOver": (1.1, None, 0.5),
    "browOuter": (1.65, None, 0.42),
    "browTail": (None, -0.65, 0.5),
  },
  "nose": {
    "nasion": (0.0, None, 0.0),
    "noseTip": (0.0, None, -1.2),
    "noseTipUnder": (0.0, None, -1.46),
    "noseBase": (0.0, 1.11, -1.69),
    "ridgeTop": (0.2, None, -0.2),
    "ridgeTip": (0.26, None, -1.2),
    "noseSideTop": (0.42, None, -0.3),
    "noseSideMiddle": (0.5, None, -0.9),
    "wing": (0.57, None, -1.3),
    "wingUnder": (0.46, 0.85, -1.5),
  },
  "cheek": {
    "cheekUnderEye": (1.05, None, -0.65),
    "underLid": (1.05, None, -0.36),
    "outsideEye": (1.68, None, -0.05),
    "cheekFront": (0.95, None, -1.4),
    "cheekLow": (0.95, None, -2.05),
    "edgeHigh": (1.85, None, 0.0),
    "edgeCheekbone": (1.8, None, -0.8),
    "edgeMiddle": (1.6, None, -1.6),
    "edgeLow": (1.4, None, -2.4),
    "edgeJaw": (1.1, None, -3.2),
  },
  "mouth": {
    "lipGroove": (0.0, None, -1.87),
    "lipUpper": (0.0, None, -2.13),
    "lipUpperSide": (0.27, None, -2.12),
    "lipLower": (0.0, None, -2.6),
    "lipLowerSide": (0.35, None, -2.58),
    "chinGroove": (0.0, None, -2.9),
  },
  "jaw": {
    "chinFront": (0.0, None, -3.3),
    "chinFrontSide": (0.42, None, -3.3),
    "chinUnder": (0.0, 0.42, -3.85),
    "chinCorner": (0.5, 0.3, -3.78),
    "jawFront": (0.9, -0.2, -3.62),
    "jawMiddle": (1.3, -0.8, -3.4),
    "jawBack": (1.65, -1.4, -3.05),
    "jawCorner": (1.87, -1.85, -2.7),
    "jawHigh": (2.05, -2.1, -2.2),
    "jawSide": (None, -1.25, -2.35),
    "jawEar": (2.15, -2.25, -1.7),
    "throatFront": (0.0, -0.1, -3.97),
    "throat": (0.0, -1.0, -4.12),
    "throatSide": (0.8, -1.0, -3.95),
  },
}
chains = (
  ("brow", "browInner", "browOver", 1), ("brow", "browOver", "browOuter", 1),
  ("nose", "nasion", "noseTip", 4), ("nose", "ridgeTop", "ridgeTip", 3), ("nose", "noseTip", "noseTipUnder", 1),
  ("nose", "noseTipUnder", "noseBase", 1), ("nose", "noseSideTop", "noseSideMiddle", 1), ("nose", "noseSideMiddle", "wing", 1),
  ("cheek", "edgeHigh", "edgeCheekbone", 1), ("cheek", "edgeCheekbone", "edgeMiddle", 1), ("cheek", "edgeMiddle", "edgeLow", 1),
  ("cheek", "edgeLow", "edgeJaw", 1), ("cheek", "cheekUnderEye", "edgeCheekbone", 1), ("cheek", "cheekFront", "edgeMiddle", 1),
  ("mouth", "chinGroove", "chinFront", 1), ("jaw", "chinFront", "chinUnder", 1), ("jaw", "chinUnder", "chinCorner", 1),
  ("jaw", "chinCorner", "jawFront", 1), ("jaw", "jawFront", "jawMiddle", 1), ("jaw", "jawMiddle", "jawBack", 1),
  ("jaw", "jawBack", "jawCorner", 1), ("jaw", "jawCorner", "jawHigh", 1), ("jaw", "jawHigh", "jawEar", 1),
  ("jaw", "chinFrontSide", "chinCorner", 1), ("jaw", "chinUnder", "throatFront", 1), ("jaw", "throatFront", "throat", 2),
)
held = ((0.0, -2.0, 3.3), (1.6, -1.5, 2.4), (2.2, -3.0, 1.6), (0.0, -5.6, 1.0), (1.4, -5.0, 0.0), (0.0, -4.8, -1.2), (1.7, -3.2, -2.6), (1.85, -2.2, -4.2), (0.0, -1.35, -5.2))
farAway = 10.0
middleReach = 0.02
names = {name: feature for feature, places in features.items() for name in places}


class Anchors:
  """The landmarks, and evenly spaced points on the straight chains between them, tied to the triangles of the shared mesh, on the left side and the middle."""

  def __init__(self, coordinates, skinPolygons, frame):
    skin = Skin(coordinates, skinPolygons)

    def onHead(place):
      across, forward, up = place
      if forward is None:
        point, _ = skin.project(frame.point(across, farAway, up), (0.0, 1.0, 0.0))
      elif across is None:
        point, _ = skin.project(frame.point(farAway, forward, up), (-1.0, 0.0, 0.0))
      else:
        point, _ = skin.nearest(frame.point(across, forward, up))
      return point

    marks = {name: onHead(place) for places in features.values() for name, place in places.items()}
    points = list(marks.values())
    self.features = [names[name] for name in marks]
    self.recipes = [((name, 1.0),) for name in marks]
    for feature, first, last, between in chains:
      for step in range(1, between + 1):
        share = step / (between + 1)
        points.append(skin.nearest(marks[first] * (1.0 - share) + marks[last] * share)[0])
        self.features.append(feature)
        self.recipes.append(((first, 1.0 - share), (last, share)))
    for place in held:
      points.append(skin.nearest(frame.point(*place))[0])
      self.features.append("held")
      self.recipes.append(())
    points = numpy.array(points)
    self.binding = skin.bind(points, coordinates)
    self.isMiddle = numpy.abs(points[:, 0] - frame.origin[0]) < middleReach * frame.unit

  def places(self, coordinates):
    return self.binding.follow(coordinates)
