"""A head in space with a drawn face on it: skull, jaw and nose as one skin, hair of single locks with roots, and eyes, brows, mouth and
folds as shapes that lie on the skin. Places of a head are forward, up and to its left from where it sits on the neck, in heads."""
import math

import numpy

from people.solving import unit
from stage.drawn import ink
from stage.render import coloured, gridFaces, shaped, tube

# Rings of the skull from the chin up; each from the middle of the face by the corner of its front, the cheek, the side before the ear
# and the back corner to the middle of the back, as forward and left.
heights = numpy.array([-0.117, -0.115, -0.1, -0.06, 0.0, 0.06, 0.105, 0.17, 0.235, 0.33, 0.415, 0.47, 0.51, 0.6, 0.74, 0.86, 0.94, 0.97])
rings = numpy.array([
  [(0.2, 0.0)] * 6, [(0.3, 0), (0.29, 0.03), (0.25, 0.05), (0.15, 0.05), (0.08, 0.03), (0.06, 0)], [(0.375, 0), (0.355, 0.08), (0.27, 0.11), (0.12, 0.1), (0.02, 0.06), (0.0, 0)],
  [(0.415, 0), (0.39, 0.096), (0.29, 0.15), (0.1, 0.18), (-0.04, 0.11), (-0.07, 0)], [(0.42, 0), (0.392, 0.105), (0.29, 0.192), (0.07, 0.24), (-0.11, 0.165), (-0.15, 0)],
  [(0.402, 0), (0.375, 0.115), (0.285, 0.206), (0.06, 0.258), (-0.18, 0.2), (-0.23, 0)], [(0.425, 0), (0.385, 0.112), (0.285, 0.224), (0.055, 0.276), (-0.23, 0.225), (-0.28, 0)],
  [(0.42, 0), (0.375, 0.118), (0.288, 0.258), (0.05, 0.293), (-0.28, 0.24), (-0.33, 0)], [(0.412, 0), (0.37, 0.135), (0.298, 0.28), (0.05, 0.3), (-0.3, 0.25), (-0.37, 0)],
  [(0.408, 0), (0.362, 0.165), (0.3, 0.3), (0.05, 0.312), (-0.33, 0.26), (-0.4, 0)], [(0.402, 0), (0.346, 0.165), (0.283, 0.287), (0.05, 0.318), (-0.35, 0.27), (-0.42, 0)],
  [(0.428, 0), (0.392, 0.175), (0.292, 0.284), (0.04, 0.322), (-0.355, 0.275), (-0.43, 0)], [(0.444, 0), (0.41, 0.18), (0.292, 0.284), (0.03, 0.326), (-0.36, 0.275), (-0.435, 0)],
  [(0.428, 0), (0.385, 0.18), (0.26, 0.285), (0.01, 0.33), (-0.355, 0.28), (-0.44, 0)], [(0.375, 0), (0.335, 0.17), (0.205, 0.265), (-0.01, 0.315), (-0.33, 0.27), (-0.415, 0)],
  [(0.25, 0), (0.22, 0.13), (0.12, 0.2), (-0.02, 0.24), (-0.25, 0.2), (-0.325, 0)], [(0.1, 0), (0.08, 0.075), (0.03, 0.12), (-0.03, 0.14), (-0.14, 0.11), (-0.19, 0)],
  [(-0.01, 0), (-0.015, 0.008), (-0.02, 0.012), (-0.03, 0.014), (-0.04, 0.01), (-0.045, 0)]])
around = numpy.array([0, 0.13, 0.3, 0.52, 0.8, 1.0])
# What an expression is made of: the brow's inner and outer end and all of it, the furrow between, how open the lid is and how far the lower
# one is raised, the mouth's half breadth, how far it is open, its corners, how much of the teeth shows, and tears.
amounts = ("inner", "outer", "brow", "furrow", "lid", "lower", "breadth", "open", "corner", "teeth", "tears")
faces = {name: dict(zip(amounts, row)) for name, row in {
  "calm": (0, 0, 0, 0, 0.72, 0, 0.07, 0, 0, 0, 0), "afraid": (0.034, -0.006, 0.026, 0.45, 1.12, -0.05, 0.068, 0.034, -0.014, 0.6, 0), "rage": (-0.034, 0.016, -0.008, 1, 0.8, 0.25, 0.108, 0.07, -0.016, 1, 0),
  "grief": (0.04, -0.018, 0.002, 0.6, 0.52, 0.3, 0.08, 0.02, -0.028, 0.7, 0.6), "laughing": (0.006, 0.0, 0.02, 0, 0.05, 0.9, 0.125, 0.085, 0.04, 1, 0), "smile": (0.006, 0.002, 0.008, 0, 0.7, 0.35, 0.1, 0, 0.018, 0, 0),
  "cold": (-0.014, 0.006, -0.008, 0.25, 0.6, 0.05, 0.078, 0, -0.006, 0, 0), "awe": (0.02, 0.012, 0.036, 0, 1.02, -0.04, 0.05, 0.03, 0, 0.2, 0), "cry": (0.018, -0.004, 0.0, 0.9, 0.42, 0.5, 0.098, 0.135, -0.012, 1, 0.2),
  "pain": (0.014, -0.014, -0.016, 1, 0.1, 0.55, 0.112, 0.03, -0.022, 1, 0), "closed": (0.0, 0, 0, 0, 0.0, 0, 0.074, 0, 0, 0, 0), "greed": (-0.028, 0.018, 0, 0.8, 0.95, 0.2, 0.118, 0.035, 0.024, 1, 0),
  "empty": (0.008, -0.01, 0, 0.1, 0.55, 0, 0.074, 0.006, -0.01, 0, 0)}.items()}
# Which part of a face goes first when it changes, and until when.
turns = {"lid": (0, 0.4), "lower": (0, 0.45), "inner": (0.15, 0.65), "outer": (0.15, 0.7), "brow": (0.1, 0.65), "furrow": (0.2, 0.7), "tears": (0.5, 1)}


def expression(face):
  """The amounts of a word, or of several words mixed; what trembles is kept beside them."""
  if isinstance(face, str):
    return {**faces[face], "trembles": 0.0}
  words = {word: much for word, much in face.items() if word != "trembles"}
  whole = sum(words.values()) or 1
  return {**{name: sum(faces[word][name] * much for word, much in words.items()) / whole for name in amounts}, "trembles": face.get("trembles", 0.0)}


def onItsWay(first, second, share):
  """Between two expressions: the eyes go first, then the brow, then the mouth."""
  one, other, result = expression(first), expression(second), {}
  for name in one:
    begin, end = turns.get(name, (0.35, 1))
    part = min(1, max(0, (share - begin) / (end - begin)))
    result[name] = one[name] + (other[name] - one[name]) * part * part * (3 - 2 * part)
  return result


def curved(points, count, closed=False):
  """A smooth line through points."""
  points = numpy.asarray(points, float)
  if closed:
    points = numpy.concatenate([points[-1:], points, points[:2]])
  else:
    points = numpy.concatenate([2 * points[:1] - points[1:2], points, 2 * points[-1:] - points[-2:-1]])
  spans = len(points) - 3
  at = numpy.linspace(0, spans, count, endpoint=not closed)
  index = numpy.minimum(at.astype(int), spans - 1)
  t = (at - index)[:, None]
  a, b, c, d = (points[index + step] for step in range(4))
  return 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3)


class Head:
  """One head put into the solids: its skin, its hair, and what is drawn on it."""

  def __init__(self, clothed, says, gaze, frame, still):
    self.clothed, self.look, self.solids = clothed, clothed.look, clothed.solids
    self.root, self.frame = clothed.joints["skull"], clothed.frames["head"]
    self.said, self.gaze, self.number, self.still = says, gaze, frame, still
    self.shape = clothed.look.face
    self.drawn = []
    self.build()
    begun = self.solids.count
    self.skin()
    self.hair()
    self.features()
    across = numpy.linspace(self.heights[0], self.heights[-1], 60)
    foremost = self.depthAt(numpy.full(60, 0.05), across)
    self.solids.heads.append({"from": begun, "to": self.solids.count, "root": self.root, "frame": self.frame, "drawn": self.drawn, "owner": clothed.owner("head"), "neck": clothed.owner("neck"),
      "hair": (clothed.owner("hair"), clothed.owner("lock0"), clothed.owner("lock0") + lockCount), "soft": self.shape.soft, "wide": self.shape.wide, "size": self.shape.size, "ridge": self.ridge,
      "jaw": float(self.heights[1] - heights[1]), "skinAt": lambda up: numpy.interp(up, across, foremost)})

  def on(self, places):
    """From forward, up and left to the stage."""
    return self.root + numpy.asarray(places, float) * self.shape.size @ self.frame

  def build(self):
    """The rings as this person has them, with the jaw let down as far as the mouth is open."""
    shape, look = self.shape, self.look
    self.rings, self.heights = rings.copy(), heights.copy()
    low = numpy.interp(heights, [-0.115, 0.0, 0.2, 0.3], [1, 1, 0.35, 0])
    broad = 1 + (0.16 * look.jaw - 0.2 * shape.soft) * numpy.interp(heights, [-0.1, 0.0, 0.17, 0.33], [1, 1, 0.8, 0])
    self.rings[:, 1:4, 1] *= broad[:, None]
    self.rings[:, :, 1] *= shape.wide
    cheek = numpy.interp(heights, [0.02, 0.12, 0.22, 0.32], [0, 1, 1, 0]) * (0.05 * look.gaunt + 0.012 * (1 - shape.soft))
    self.rings[:, 2, 1] -= cheek
    self.rings[:, 2, 0] -= cheek * 0.6
    self.rings[:, :2, 0] -= numpy.interp(heights, [0.45, 0.51, 0.58], [0, 1, 0])[:, None] * 0.022 * shape.soft
    self.rings[:, :2, 0] += numpy.interp(heights, [-0.115, -0.06, 0.03, 0.07], [1, 1, 0.8, 0])[:, None] * 0.07 * (shape.chin - 0.45)
    self.heights -= low * self.said["open"] * 0.85 + low * 0.16 * (shape.chin - 0.4)

  def depthAt(self, aside, up):
    """How far forward the skin lies at places of the front half."""
    aside, up = numpy.abs(numpy.asarray(aside, float)), numpy.asarray(up, float)
    ahead, beside = (numpy.stack([numpy.interp(up, self.heights, self.rings[:, column, axis]) for column in range(4)], -1) for axis in (0, 1))
    index = (beside[..., 1:3] < aside[..., None]).sum(-1)[..., None]
    pick = lambda values, at: numpy.take_along_axis(values, at, -1)[..., 0]
    share = numpy.clip((aside - pick(beside, index)) / numpy.maximum(pick(beside, index + 1) - pick(beside, index), 1e-6), 0, 1)
    return pick(ahead, index) * (1 - share) + pick(ahead, index + 1) * share

  def skin(self):
    count = 32
    rows = numpy.interp(numpy.linspace(0, 1, 32), numpy.linspace(0, 1, len(self.heights)), self.heights)
    half = numpy.linspace(0, 1, count // 2 + 1)
    places = []
    for up in rows:
      ring = numpy.stack([[numpy.interp(up, self.heights, self.rings[:, column, axis]) for axis in (0, 1)] for column in range(6)])
      line = curved(ring, 41)
      share = numpy.interp(numpy.linspace(0, 5, 41), range(6), around)
      side = numpy.column_stack([numpy.interp(half, share, line[:, axis]) for axis in (0, 1)])
      whole = numpy.concatenate([side, side[-2:0:-1] * (1, -1)])
      places.append(numpy.column_stack([whole[:, 0], numpy.full(count, up), whole[:, 1]]))
    grid = numpy.concatenate(places)
    mesh = gridFaces(len(rows), count)
    normals = shaped(grid, mesh, grid - (0.02, 0.42, 0))
    self.clothed.add("head", self.look.skin, (self.on(grid), mesh, normals @ self.frame))
    self.nose()
    for outward in (1, -1):
      low, high = (self.on([(ahead, up, outward * 0.32 * self.shape.wide)])[0] for ahead, up in ((0.085, 0.2), (0.03, 0.4)))
      self.clothed.add("head", self.look.skin, tube(low, high, [(0, 0.034), (0.6, 0.074), (1, 0.062)], 12, flat=0.66, wide=self.frame[0]))
      way = outward * self.shape.wide
      for line, broad in (((0.045, 0.3), (0.02, 0.36), (0.045, 0.415), (0.085, 0.385)), 0.01), (((0.09, 0.225), (0.07, 0.3), (0.06, 0.35), (0.085, 0.36)), 0.022):
        places = numpy.array([(ahead, up, 0.374 * way) for ahead, up in curved(line, 16)])
        self.drawn.append({"colour": ink, "places": self.on(places), "width": broad * numpy.sin(numpy.linspace(0.25, math.pi - 0.1, 16)), "glows": False, "beside": True})

  def nose(self):
    long, size = 0.03 * (self.shape.nose - 0.5), 1 - 0.3 * self.shape.soft
    ridge = [(0.398, 0.45), (0.438, 0.40), (0.478 + long * 0.5, 0.33), (0.528 + long, 0.274), (0.522 + long, 0.248), (0.466, 0.222), (0.41, 0.205)]
    wide = [0.03, 0.03, 0.034, 0.03, 0.028, 0.018, 0.01]
    base = [0.05, 0.052, 0.062, 0.066, 0.064, 0.04, 0.02]
    middle, places = numpy.array(ridge), []
    middle[:, 0] = 0.4 + (middle[:, 0] - 0.4) * size
    for (ahead, up), top, foot in zip(middle, wide, base):
      skin = self.depthAt(foot, up) - 0.012
      places += [(skin, up, -foot), (ahead - 0.018, up, -top * 0.55), (ahead, up, 0), (ahead - 0.018, up, top * 0.55), (skin, up, foot)]
    grid = numpy.array(places)
    mesh = gridFaces(len(ridge), 5, False)
    self.clothed.add("head", self.look.skin, (self.on(grid), mesh, shaped(grid, mesh, grid - (0.3, 0.3, 0)) @ self.frame))
    self.ridge = middle[::-1, ::-1]

  # What is drawn on the skin. Each is a colour, places on the stage, how it is filled, and how it lies: near or on the skin.

  def shapeOn(self, colour, spots, off=0.01, width=None, closed=True, count=28, glows=False, **more):
    """A closed shape, or with a width a line, told as aside and up on the skin."""
    line = curved(spots, count, closed)
    places = numpy.column_stack([self.depthAt(line[:, 0], line[:, 1]) + off, line[:, 1], line[:, 0]])
    if isinstance(width, list):
      width = numpy.interp(numpy.linspace(0, 1, count), *numpy.array(width, float).T)
    self.drawn.append({"colour": colour, "places": self.on(places), "width": None if width is None else numpy.broadcast_to(width, count), "glows": glows, "beside": abs(float(places[:, 2].mean())) > 0.075, **more})

  def features(self):
    look, shape, said = self.look, self.shape, self.said
    blink = 0.0 if self.still else max(0, 1 - abs((self.number + self.clothed.number * 3) % 86 - 40) / 3)
    lid = max(0.0, said["lid"] * (1 - blink))
    tremble = said["trembles"] * math.sin(self.number * 2.3) * 0.006
    size = shape.eyes
    for side in (1, -1):
      at, height = 0.135 * side * shape.wide, 0.408
      spot = lambda out, up: (at + side * out * size, height + up * size)
      slant = 0.012 * (1 - shape.soft)
      high = 0.034 * lid
      upper = [(-0.07, -0.012), (-0.035, -0.002 + high * 0.75), (0.012, 0.002 + high), (0.05, 0.004 + high * 0.7 + slant * 0.5), (0.078, 0.002 + slant * min(1, lid))]
      raised = 0.022 * said["lower"]
      lower = [(0.078, 0.0 + slant * min(1, lid)), (0.045, -0.016 + min(raised, high)), (0.0, -0.022 + min(raised, high)), (-0.04, -0.018 + min(raised, high) * 0.7), (-0.07, -0.012)]
      # The hollow under the brow.
      self.shapeOn(None, [spot(-0.085, 0.0), spot(-0.075, 0.045), spot(-0.02, 0.058), spot(0.06, 0.055), spot(0.1, 0.03), spot(0.07, 0.012), spot(0.02, 0.0)], 0.006, hollow=True)
      if lid > 0.12:
        white = [spot(*place) for place in upper] + [spot(*place) for place in lower[1:-1]]
        fire = coloured(look.burns) if look.burns else None
        self.shapeOn(fire if fire is not None else numpy.array([232.0, 226, 222]), white, 0.012, glows=fire is not None, called=(side, "white"))
        way = self.frame @ (self.gaze if self.gaze is not None else self.frame[0])
        shift = float(numpy.clip(math.atan2(way[2], max(0.25, way[0])) * 0.075, -0.04, 0.04)), float(numpy.clip(way[1] * 0.045, -0.014, 0.014))
        circle = lambda much: [(at + shift[0] + 0.03 * much * size * math.cos(angle), height + 0.002 + shift[1] + 0.032 * much * size * math.sin(angle)) for angle in numpy.linspace(0, 2 * math.pi, 10, endpoint=False)]
        if fire is None:
          self.shapeOn(ink, circle(1.12), 0.013, within=(side, "white"))
          self.shapeOn(coloured(look.eyes), circle(0.92), 0.014, within=(side, "white"))
          self.shapeOn(ink, circle(0.46), 0.015, within=(side, "white"))
          self.shapeOn(numpy.array([250.0, 250, 250]), [(x + 0.012 * size, y + 0.012 * size) for x, y in circle(0.2)], 0.016, within=(side, "white"), glows=True)
        else:
          self.shapeOn(numpy.array([255.0, 226, 120]), circle(0.8), 0.014, within=(side, "white"), glows=True)
        if look.threads:
          for lean, start in ((0.5, -0.95), (-0.4, 1.0), (0.2, 0.8), (-0.6, -0.8)):
            self.shapeOn(ink, [spot(0.072 * start, 0.01 * lean), spot(0.05 * start, 0.008 * lean + 0.004), spot(0.03 * start, 0.012 * lean)], 0.016, 0.0045, False, 8, within=(side, "white"))
      # The upper lid is the heaviest line of a face, thickest over the outer half.
      heavy = 0.021 - 0.004 * shape.soft
      self.shapeOn(ink, [spot(*place) for place in upper] + [spot(0.092, -0.004 + slant)], 0.017, [(0, 0.004), (0.35, heavy * 0.8), (0.75, heavy), (1, 0.002)], False, 20)
      self.shapeOn(ink, [spot(*place) for place in lower[:3]], 0.015, [(0, 0.004), (0.3, 0.004 + 0.004 * said["lower"]), (1, 0.001)], False, 12)
      if lid > 0.2:
        self.shapeOn(None, [spot(-0.05, high * 0.8 + 0.018), spot(0.01, high + 0.02), spot(0.06, high * 0.7 + 0.02)], 0.012, [(0, 0.001), (0.5, 0.005), (1, 0.001)], False, 12)
      # The brow lies close over the eye.
      base = 0.054 + said["brow"] + 0.02 * shape.soft
      thick = 0.034 * shape.brow
      brow = [(-0.092, base + said["inner"] - thick * 0.45), (-0.09, base + said["inner"] + thick * 0.5), (0.0, base + (said["inner"] + said["outer"]) * 0.5 + 0.012 + thick * 0.62), (0.07, base + said["outer"] + 0.012 + thick * 0.4),
        (0.13, base + said["outer"] - 0.006), (0.06, base + said["outer"] + 0.004 - thick * 0.25), (-0.01, base + (said["inner"] + said["outer"]) * 0.5 - thick * 0.4)]
      dark = coloured(look.hair.colour) * 0.12 + 6 if look.hair else ink
      self.shapeOn(dark, [(at + side * out * (1 - 0.12 * shape.soft), height + up) for out, up in brow], 0.02, count=30)
      if shape.soft < 0.5 and lid < 0.95:
        # Brow and lid are one dark shape towards the nose.
        self.shapeOn(dark, [(at - side * 0.1, height + base + said["inner"]), (at - side * 0.03, height + base + said["inner"] * 0.6), spot(-0.045, high * 0.7), spot(-0.078, -0.012)], 0.02, count=16, hollow=True)
      if said["furrow"] > 0.2:
        much = said["furrow"]
        self.shapeOn(ink, [(0.028 * side, 0.45), (0.034 * side, 0.485), (0.026 * side, 0.45 + 0.09 * much)], 0.014, [(0, 0.002), (0.5, 0.007 * much), (1, 0.001)], False, 10)
      if said["tears"] > 0.05:
        self.shapeOn(numpy.array([226.0, 234, 248]), [spot(-0.04, -0.02), spot(-0.03, -0.022), spot(-0.028, -0.12), spot(-0.022, -0.25 * said["tears"] - 0.06), spot(-0.038, -0.12)], 0.016, glows=True)
      # The nostril, and the fold from it when he is old, strains or laughs.
      self.shapeOn(ink, [(0.014 * side, 0.405), (0.022 * side, 0.33), (0.03 * side, 0.262), (0.058 * side, 0.243), (0.05 * side, 0.215), (0.02 * side, 0.21), (0.012 * side, 0.27), (0.01 * side, 0.34)], 0.05, count=26, shaded=side)
      deep = max(look.lines, 0.75 * abs(said["corner"]) / 0.03, 0.6 * said["furrow"] * (said["open"] > 0.02))
      if deep > 0.12:
        out = said["breadth"] + 0.028
        self.shapeOn(ink if deep > 0.5 else None, [(0.066 * side, 0.238), (0.098 * side, 0.2), (out * side, 0.12)], 0.012, [(0, 0.001), (0.4, 0.009 * min(1, deep)), (1, 0.001)], False, 14)
      if look.lines > 0.3 or look.gaunt > 0.3:
        much = max(look.lines, look.gaunt)
        self.shapeOn(None, [spot(-0.06, -0.03), spot(0.0, -0.045), spot(0.055, -0.036)], 0.012, [(0, 0.001), (0.5, 0.007 * much), (1, 0.001)], False, 12)
        self.shapeOn(ink, [(0.235 * side, 0.29), (0.2 * side, 0.2), (0.155 * side, 0.1)], 0.012, [(0, 0.001), (0.45, 0.011 * much), (1, 0.001)], False, 14)
        self.shapeOn(ink, [spot(0.095, 0.012), spot(0.125, 0.022)], 0.012, [(0, 0.004), (1, 0.001)], False, 6)
    if look.lines > 0.3:
      for up, broad in ((0.585, 0.1), (0.63, 0.13)):
        self.shapeOn(None, [(-broad, up + 0.012), (-0.03, up), (0.03, up + 0.004), (broad, up + 0.01)], 0.012, [(0, 0.001), (0.5, 0.007 * look.lines), (1, 0.001)], False, 14)
    self.mouth(tremble)
    if look.hair and look.hair.crown < 0.05:
      for side in (1, -1):
        low = 0.17 + 0.16 * shape.soft
        places, _ = self.scalp([side * 66, side * 88, side * 84, side * 77, side * 70, side * 63], [0.52, 0.5, 0.36, low, 0.3, 0.38])
        self.drawn.append({"colour": coloured(look.hair.colour) * 0.12 + 6, "places": self.on(places + numpy.array([0, 0, 0.012 * side])), "width": None, "glows": False, "beside": True})
    if look.scar:
      self.shapeOn(coloured(look.scar), [(0.24, 0.33), (0.18, 0.25), (0.13, 0.16), (0.17, 0.24)], 0.012, count=12)
      self.shapeOn(coloured(look.scar), [(0.14, 0.29), (0.19, 0.24), (0.225, 0.19), (0.185, 0.235)], 0.012, count=12)

  def mouth(self, tremble):
    look, shape, said = self.look, self.shape, self.said
    level, half, opened, corner = 0.108 + tremble, said["breadth"] * (1 - 0.18 * shape.soft), said["open"], said["corner"]
    line = lambda share, up=0.0: (half * share, level + corner * abs(share) ** 1.7 + up)
    if opened > 0.008:
      top = [line(share, 0.22 * opened * (1 - share * share)) for share in (-1, -0.6, -0.2, 0.2, 0.6, 1)]
      under = [line(share, -0.95 * opened * (1 - abs(share) ** 2.6)) for share in (0.72, 0.3, -0.3, -0.72)]
      self.shapeOn(coloured(look.burns) if look.burns else numpy.array([96.0, 40, 34]) + numpy.array([-50.0, -26, -16]) * min(1, opened / 0.05), top + under, 0.012, glows=bool(look.burns), called=(0, "mouth"), count=36)
      if said["teeth"] > 0.15 and not look.burns:
        deep = min(0.03, 0.6 * opened) * said["teeth"]
        self.shapeOn(numpy.array([236.0, 230, 220]), [line(share * 0.9, 0.24 * opened * (1 - share * share)) for share in (-1, -0.5, 0, 0.5, 1)] + [line(share * 0.86, 0.2 * opened * (1 - share * share) - deep) for share in
          (1, 0.4, -0.4, -1)], 0.013, within=(0, "mouth"), count=30)
        if opened > 0.05:
          self.shapeOn(numpy.array([150.0, 74, 70]), [line(share, -0.62 * opened) for share in (-0.5, 0.5)] + [line(share, -1.1 * opened) for share in (0.6, -0.6)], 0.013, within=(0, "mouth"), count=20)
      self.shapeOn(ink, top, 0.015, [(0, 0.004), (0.5, 0.008), (1, 0.004)], False, 20)
      if opened > 0.04:
        self.shapeOn(ink, [line(1)] + under + [line(-1)], 0.015, [(0, 0.003), (0.5, 0.005), (1, 0.003)], False, 20)
    else:
      self.shapeOn(ink, [line(share, 0.004 * (1 - share * share) - 0.0012 * math.cos(share * 9)) for share in (-1, -0.66, -0.33, 0, 0.33, 0.66, 1)], 0.015, [(0, 0.004), (0.2, 0.01), (0.8, 0.01), (1, 0.004)], False, 24)
    below = level - 0.95 * opened - 0.042
    if shape.soft > 0.5:
      self.shapeOn(numpy.array([150.0, 62, 60]), [line(-0.7, 0.002), line(0, 0.016), line(0.7, 0.002), line(0, -0.022 - 0.95 * opened)] if opened <= 0.008 else [line(-0.6, -0.9 * opened), line(0, -0.95 * opened), line(0.6, -0.9 * opened),
        line(0, -1.1 * opened - 0.02)], 0.011, count=20)
    self.shapeOn(None, [(-0.045, below), (0, below - 0.004), (0.045, below), (0.0, below - 0.02)], 0.012, count=16)

  # Hair.

  def scalp(self, turn, up):
    """The skin at angles from the front to the left and at heights, forward, up, left, and the way out of it there."""
    turn, up = numpy.broadcast_arrays(numpy.asarray(turn, float), numpy.asarray(up, float))
    away = numpy.abs((turn + 180) % 360 - 180)
    ring = numpy.stack([numpy.stack([numpy.interp(up, heights, self.rings[:, column, axis]) for column in range(6)], -1) for axis in (0, 1)], -1)
    angles = numpy.maximum.accumulate(numpy.degrees(numpy.arctan2(ring[..., 1], ring[..., 0])), axis=-1)
    angles[..., -1] = 180
    index = (angles[..., 1:5] < away[..., None]).sum(-1)
    pick = lambda values, at: numpy.take_along_axis(values, at[..., None], -1)[..., 0]
    low, high = pick(angles, index), pick(angles, index + 1)
    share = numpy.clip((away - low) / numpy.maximum(high - low, 1e-6), 0, 1)
    ahead, aside = (pick(ring[..., axis], index) * (1 - share) + pick(ring[..., axis], index + 1) * share for axis in (0, 1))
    places = numpy.stack([ahead, up, aside * numpy.where((turn + 180) % 360 - 180 >= 0, 1, -1)], -1)
    out = places - numpy.stack([up * 0, 0.42 + 0.1 * (up - 0.42), up * 0], -1)
    return places, out / numpy.linalg.norm(out, axis=-1)[..., None]

  def hair(self):
    hair = self.look.hair
    if hair is None:
      return
    root, tip = coloured(hair.colour), coloured(hair.tips or hair.colour)
    self.cap(hair, root)
    wind, down = self.frame @ self.clothed.wind, self.frame @ numpy.array([0.0, -1.0, 0.0])
    count, bald = 10 if hair.length < 0.8 else 20, 0.93 - hair.crown if hair.crown > 0.01 else 2
    t = numpy.linspace(0, 1, count)[:, None]
    lying = float(numpy.clip((0.7 - abs(down[1])) / 0.4, 0, 1))
    short = min(1, 0.45 + 2.5 * max(0, hair.length))
    full, thin = 0.45 + min(0.75, 5 * hair.thick), hair.crown > 0.05
    for number, (mass, turn, begins, late, chance) in enumerate(locks):
      if begins > bald or mass == "fringe" and bald < 1:
        continue
      way = 1 if turn >= 0 else -1
      long = max(0, hair.length - 0.25)
      ends, sideways, lift = {"top": (0.55, 14 + 10 * way, 0.7), "fringe": (0.74 - 1.75 * hair.fringe, 9, 0.35), "side": (0.42 - 1.7 * long, 24 * way, 0.35), "back": (0.36 - 0.5 * hair.length, 8 * way, 0.9),
        "nape": (0.15 - 1.1 * hair.length + 0.2 * max(0, 1 - 4 * hair.length) * (abs(turn) < 130), 5 * way, 1.3)}[mass]
      ends += (chance - 0.5) * (0.14 + 0.9 * hair.rough)
      up = begins + (ends - begins) * t[:, 0]
      onSkull = numpy.maximum(up, 0.24)
      skin, out = self.scalp(turn + sideways * t[:, 0] + (chance - 0.5) * 16 * t[:, 0], onSkull)
      stands = 0.035 + (hair.thick * {"top": 1.15, "back": 1.25, "side": 0.8, "nape": 0.7, "fringe": 0.8}[mass] + 0.02 * (mass == "top")) * numpy.sin(numpy.minimum(t + 0.3 * (mass == "top"), 0.6) / 0.6 * math.pi / 2) * (1 - 0.6 * (mass == "fringe") * t) + (hair.rough + 0.05) * lift * short * 0.75 * (0.4 + chance) * t ** 3
      # On one who lies it spreads over the ground about his head.
      falls = (1 - lying) * numpy.array([0.0, -1.0, 0.0]) + lying * unit(self.frame @ (numpy.array([0.0, 0.8 - 1.1 * chance, way * (0.4 + chance)]) @ self.frame * (1, 0, 1)) + 0.4 * down)
      line = skin + out * stands + (onSkull - up)[:, None] * falls
      size = float(numpy.linalg.norm(numpy.diff(line, axis=0), axis=1).sum())
      if hair.swept and mass in ("fringe", "top") and abs(turn) < 75:
        # Combed back it starts at a parting that runs from the brow to the crown, and lies over the skull to either side and behind.
        order = (number - firstOf["fringe"]) if mass == "fringe" else None
        aside = 1 if turn > parting or order is not None and order % 5 in (1, 3) else -1
        starts = numpy.array([parting + aside * 3, 0.79 + 0.016 * order]) if order is not None else numpy.array([turn, begins])
        stops = numpy.array([aside * (72 + 26 * chance + 7 * (order or 0)), 0.7 - 0.2 * chance]) if order is not None else numpy.array([aside * (105 + 60 * chance), 0.78 - 0.24 * chance])
        turns_, height = starts[0] + (stops[0] - starts[0]) * t[:, 0] ** 0.85, starts[1] + (stops[1] - starts[1]) * t[:, 0] ** 1.9
        skin, out = self.scalp(turns_, height)
        back = skin + out * (0.03 + hair.thick * (0.8 + 0.6 * chance) * numpy.sin(numpy.minimum(t * 1.8, 1) * math.pi / 2) + (0.06 + 1.3 * hair.rough) * chance * t ** 2.5)
        line = line * (1 - hair.swept) + back * hair.swept
      swing = math.sin(self.number / 48 * 2 * math.pi - late)
      hangs = max(0.0, size - 0.25)
      line = line + ((wind * (0.55 + 0.35 * swing) + numpy.array([0, 0.015, 0.02]) * swing) * (0.2 + size) + (down + (0, 1, 0)) * (1 - lying) * hangs * 0.7) * t ** 1.8
      if hair.flies and mass in ("side", "back", "nape", "fringe"):
        line = line + (out * (1, 0, 1) * (t - 0.35 * t ** 3) + numpy.array([0, 0.45, 0]) * t ** 4) * hair.flies * (0.3 + 0.6 * chance) * t * (0.35 if mass == "fringe" else 1)
      if size > 0.7:
        line = self.clear(line)
      if lying:
        places = self.on(line)
        places[:, 1] = numpy.maximum(places[:, 1], self.clothed.root[1] + 0.16 + 0.06 * chance)
        line = (places - self.root) @ self.frame.T / self.shape.size
        out = out * (1 - lying * t) - down * lying * t * 1.4
      along = numpy.gradient(line, axis=0)
      along /= numpy.maximum(numpy.linalg.norm(along, axis=1), 1e-6)[:, None]
      across = numpy.cross(along, out)
      across /= numpy.maximum(numpy.linalg.norm(across, axis=1), 1e-6)[:, None]
      line = line + across * hair.wave * 0.16 * (1 + 0.7 * max(0, size - 0.6)) * numpy.sin(t * (5 + 3 * size) + late) * numpy.minimum(t * 1.6, 1)
      over = numpy.cross(across, along)
      over *= numpy.sign((over * out).sum(1))[:, None]
      broad = {"top": 0.115, "fringe": 0.075, "side": 0.075, "back": 0.11, "nape": 0.08}[mass] * full * (0.62 + 0.8 * chance) * (0.45 if thin else 1)
      width = broad * numpy.interp(t, [0, 0.35, 0.6, 1], [0.75, 1, 0.82, 0]) + 0.001
      # A lock is a wedge with a ridge a little beside its middle.
      strip = numpy.stack([line - across * width, line + over * width * 0.4 + across * width * 0.2, line + across * width, line - over * width * 0.3], 1)
      # All locks together are one mass: the light takes a lock from its ridge on, so that what is lit of it ends in points, or leaves it black.
      up_ = (out + out[count // 2]) / 2 * numpy.interp(t, [0, 0.15, 1], [0.6, 1, 0.9]) * (0.82 + 0.36 * (number * 7 % 5) / 4)
      looks = [up_ * 0.5, up_, up_ * 0.5]
      fade = numpy.round(numpy.clip((t[:-1] - 0.1 - 0.3 * chance) / 0.4, 0, 1))
      streaked = hair.streak and (mass in ("side", "nape") or mass == "fringe" and number - firstOf["fringe"] < 7)
      first, last = (coloured(hair.streak),) * 2 if streaked else (root, tip)
      rows = numpy.arange(count - 1)
      mesh = numpy.concatenate([numpy.column_stack([rows, rows + 1, rows + count]), numpy.column_stack([rows + 1, rows + count + 1, rows + count])])
      colour = first + (last - first) * fade
      for one, two in ((0, 1), (1, 2), (2, 3), (3, 0)):
        normals = numpy.concatenate([-over, -over] if 3 in (one, two) else [looks[one], looks[two]])
        self.clothed.add(f"lock{number}", numpy.concatenate([colour, colour]), (self.on(numpy.concatenate([strip[:, one], strip[:, two]])), mesh, normals @ self.frame))

  def clear(self, line):
    """Long hair lies on neck, shoulders and back and not in them."""
    joints, chest, trunk = self.clothed.joints, self.clothed.frames["chest"], numpy.array(self.clothed.body.person.volumes.trunk)
    away = (self.on(line) - joints["neck"]) @ chest.T
    shoulder = abs((joints["leftShoulder"] - joints["rightShoulder"]) @ chest[2]) / 2 + 0.24
    deep = numpy.interp(-away[:, 1], [-0.25, 0.1, 0.5], [0.33, 0.42, trunk[:, 2].max() + 0.2])
    wide = numpy.interp(-away[:, 1], [-0.2, 0.0, 0.25], [0.33, 0.5, shoulder])
    inside = numpy.hypot(away[:, 0] / deep, away[:, 2] / wide)
    out = numpy.where((away[:, 1] < 0.25) & (inside < 1), 1 / numpy.maximum(inside, 0.05), 1)
    away[:, 0], away[:, 2] = away[:, 0] * out, away[:, 2] * out
    return (away @ chest + joints["neck"] - self.root) @ self.frame.T / self.shape.size

  def cap(self, hair, colour):
    """What lies under the locks, close to the skull and nearly black."""
    count, rows = 32, [0.0, 0.12, 0.24, 0.36, 0.48, 0.58, 0.68, 0.78, 0.86, 0.92, 0.96, 0.985, 1.0]
    if hair.crown > 0.01:
      rows = [up for up in rows if up < 0.93 - hair.crown]
    turns_ = numpy.linspace(-180, 180, count, endpoint=False)
    line = lambda way: 0.8 if way < 44 else 0.66 if way < 56 else 0.5 if way < 68 else 0.42 if way < 100 else 0.2 - 0.6 * max(0, hair.length) if way > 118 else 0.42 - 1.2 * max(0, hair.length)
    lowest = numpy.array([line(abs(turn)) for turn in turns_])
    raised = numpy.maximum(numpy.array(rows)[:, None], lowest)
    spots, out = self.scalp(turns_[None], numpy.minimum(raised, 0.968))
    grid = (spots + out * (0.018 + (0.2 + 0.7 * (raised > 0.88)[..., None]) * hair.thick) + numpy.maximum(0, raised - 0.968)[..., None] * (0, 1, 0)).reshape(-1, 3)
    outward = grid - (0, 0.42, 0)
    self.clothed.add("hair", colour * 0.18, (self.on(grid), gridFaces(len(rows), count), outward / numpy.linalg.norm(outward, axis=1)[:, None] @ self.frame))


def grown():
  """The roots every head shares: which mass, where round the head and how high, when it swings, and a chance of its own."""
  chance = numpy.random.default_rng(4)
  result = [("nape", turn, 0.42) for turn in (105, -105, 127, -127, 150, -150, 172)]
  result += [("back", turn, 0.74) for turn in (100, -100, 124, -124, 148, -148, 172)]
  result += [("side", turn, 0.72) for turn in (58, -58, 74, -74, 91, -91)]
  result += [("fringe", turn, 0.86) for turn in (-68, -53, -39, -26, -13, 0, 13, 27, 42, 56)]
  result += [("top", turn, 0.955) for turn in (180, 152, -152, 124, -124, 98, -98, 74, -74, 50, -50, 26, -26, 2)]
  return [(*root, 0.8 * index % 6.3, float(chance.uniform())) for index, root in enumerate(result)]


locks = grown()
lockCount = len(locks)
firstOf = {mass: next(index for index, lock in enumerate(locks) if lock[0] == mass) for mass in ("fringe", "top")}
parting = 27
