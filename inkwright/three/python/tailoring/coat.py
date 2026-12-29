import math
import bmesh
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree
from . import cloth
from . import drawing
from . import folds
from . import garments
from . import loops
from . import riders
from .subdivision import Refinement, normals

hangParts = ("trunk", "leg.L", "leg.R")
bowColumns = 3
sleeveBlendRows = 3
refinementSteps = 2
weightSmoothing = 2
legShareAtHem = 0.6
skinMargin = 0.004
panelRise = {"bodice": 0.3, "skirt": 0.12, "sleeve": 0.1}
cuffMargin = 0.05
coverReach = 0.1
edgeMargin = 0.022
smoothingSteps = 6


class CoatPattern:
  """A coat cut as pieces on one coarse grid, columns round the body from the front centre and rows from the shoulders
  down, with its sleeves sewn on. cut is the cloth as cut, worn is how it is put on the body. Every vertex knows its
  place (u round the piece, v down it) on the pieces it belongs to: bodice, skirt, sleeveL, sleeveR."""

  def __init__(self, form, data):
    self.form = form
    self.data = data
    self.clearance = data["clearance"]
    self.index = {}
    self.cut = []
    self.worn = []
    self.pins = []
    self.weights = []
    self.places = {"bodice": {}, "skirt": {}, "sleeveL": {}, "sleeveR": {}}
    self.faces = []
    self.pieces = []
    self.inStrip = []
    self.lengths = {}
    self.measure()
    self.hipWeights = form.levelWeights(self.waistHeight, ("trunk",))
    self.placeRings()
    self.placeTop()
    self.buildBody()
    self.smoothBodice()
    for side in ("L", "R"):
      self.buildSleeve(side)

  def measure(self):
    form = self.form
    data = self.data
    self.armGirth = form.limbGirth("arm", "L", 0.5)
    joint = form.joint("upperarm01.L")[0]
    top = form.tree.ray_cast(joint, Vector((0, 0, 1)))[0]
    if top is None:
      raise RuntimeError("the shoulder joint is not inside the body")
    shoulder = data["shoulder"]
    out = joint.x + shoulder["extension"] * self.armGirth
    self.tip = Vector((out, joint.y, top.z + self.clearance + shoulder["pad"] * self.armGirth))
    self.chestHeight = self.tip.z - shoulder["armholeDepth"] * self.armGirth
    self.waistHeight = form.along(data["waist"]["level"]).z
    self.hemHeight = form.along(data["hem"]["level"]).z
    if not self.chestHeight > self.waistHeight > self.hemHeight:
      raise ValueError(f"chest {self.chestHeight:.3f}, waist {self.waistHeight:.3f} and hem {self.hemHeight:.3f} are out of order")
    cell = data["cellSize"]
    chestGirth = loops.perimeter(self.outline(self.chestHeight, [])) * (1 + data["chest"]["ease"])
    self.quarter = round(chestGirth / cell / 4)
    self.columns = 4 * self.quarter
    self.columnWidth = chestGirth / self.columns
    half = max(1, round(shoulder["armholeWidth"] * self.armGirth / self.columnWidth / 2))
    self.yokeRows = max(2, round((self.tip.z - self.chestHeight) / cell))
    self.trunkRows = round((self.chestHeight - self.waistHeight) / cell)
    self.skirtRows = round((self.waistHeight - self.hemHeight) / cell)
    self.waistRow = self.yokeRows + self.trunkRows
    self.rows = self.waistRow + self.skirtRows
    self.frontEdgeL = self.quarter - half
    self.backEdgeL = self.quarter + half
    self.backEdgeR = 3 * self.quarter - half
    self.frontEdgeR = 3 * self.quarter + half
    self.measureNeck()
    front = data["front"]
    self.closedRow = -1 if "opening" in front else self.waistRow + round(self.skirtRows * front["closedTo"])

  def measureNeck(self):
    form = self.form
    neck = self.data["neck"]
    if neck["shape"] not in ("round", "v"):
      raise ValueError(f"a neckline is round or v, not {neck['shape']!r}")
    level = form.along(neck["level"])
    side = form.tree.ray_cast(Vector((1, level.y, level.z)), Vector((-1, 0, 0)))[0]
    back = form.tree.ray_cast(Vector((0, 1, level.z)), Vector((0, -1, 0)))[0]
    if side is None or back is None:
      raise RuntimeError(f"no neck at the height {level.z:.3f}")
    halfNeck = side.x
    front = form.tree.ray_cast(Vector((0, -1, level.z - neck["frontDrop"] * halfNeck)), Vector((0, 1, 0)))[0]
    ease = neck["ease"] * halfNeck
    self.neckSide = side + Vector((ease, 0, 0))
    self.neckFront = front + Vector((0, -ease, 0))
    self.neckBack = back + Vector((0, ease, 0))
    steps = 64
    ring = [self.neckPoint(2 * math.pi * step / steps) for step in range(steps)]
    self.neckGirth = sum((first - second).length for first, second in zip(ring, ring[1:] + ring[:1]))
    if self.frontEdgeL < 4:
      raise ValueError(f"{self.frontEdgeL} columns from the front to the armhole are too few; the cells are too large for this body")
    seam = (self.tip - self.neckSide).length
    share = self.neckGirth / 4 / (self.neckGirth / 4 + seam)
    self.neckColumns = min(max(2, round(self.frontEdgeL * share)), self.frontEdgeL - 2)
    self.shoulderColumns = self.frontEdgeL - self.neckColumns

  def turns(self, girth):
    """Where round a ring each column lies, first and last at the front: on the two edges of an open front, or with the
    second and the last but one on the edges of a front strip."""
    front = self.data["front"]
    if "opening" in front:
      edge = front["opening"] / 2
      return [edge + (1 - 2 * edge) * column / self.columns for column in range(self.columns + 1)]
    if "strip" not in front:
      return [column / self.columns for column in range(self.columns + 1)]
    edge = self.stripWidth / 2 / girth
    step = (1 - 2 * edge) / (self.columns - 2)
    return [0.0] + [edge + step * column for column in range(self.columns - 1)] + [1.0]

  def rowHeight(self, row):
    if row <= self.waistRow:
      return self.chestHeight + (self.waistHeight - self.chestHeight) * (row - self.yokeRows) / self.trunkRows
    return self.waistHeight + (self.hemHeight - self.waistHeight) * (row - self.waistRow) / self.skirtRows

  def outline(self, height, carried):
    return loops.convexLoop(self.form.levelPoints(height, hangParts) + carried)

  def leastGirth(self, body):
    """The girth at which cloth clears a body outline all round, however narrow the body."""
    return loops.perimeter(body) + 2 * math.pi * self.clearance * 1.05

  def placeRings(self):
    """The rings from the chest down. The skirt widens evenly from the waist to the hem, clear of the hips."""
    data = self.data
    self.rings = {}
    self.wornRings = {}
    self.ringGirths = {}
    hipGirth = max(loops.perimeter(self.outline(self.waistHeight - step * 0.02, [])) for step in range(1, 16))
    waistBody = loops.perimeter(self.outline(self.waistHeight, []))
    waistGirth = waistBody * (1 + data["waist"]["ease"])
    if "strip" in data["front"]:
      self.stripWidth = data["front"]["strip"]["width"] * waistBody
    hemGirth = hipGirth * data["hem"]["fullness"]
    carried = []
    for row in range(self.yokeRows, self.rows + 1):
      height = self.rowHeight(row)
      if row <= self.waistRow:
        share = (row - self.yokeRows) / self.trunkRows
        body = self.outline(height, [])
        ease = data["chest"]["ease"] + (data["waist"]["ease"] - data["chest"]["ease"]) * share
        carried = body
        girth = max(loops.perimeter(body) * (1 + ease), self.leastGirth(body))
      else:
        share = (row - self.waistRow) / self.skirtRows
        carried = self.outline(height, carried)
        girth = max(waistGirth + (hemGirth - waistGirth) * share, self.leastGirth(carried))
      self.ringGirths[row] = girth
      self.rings[row] = loops.ringOfGirth(carried, girth, self.turns(girth), self.clearance)
    self.straightenTrunk()
    self.beltRows = []
    if "belt" in data:
      self.beltRows = [self.waistRow]
      body = self.outline(self.waistHeight, [])
      beltGirth = waistBody * (1 + data["belt"]["ease"])
      drawn = loops.ringOfGirth(body, beltGirth, self.turns(beltGirth), 0.0)
      self.wornRings[self.waistRow] = drawn

  def straightenTrunk(self):
    """Draws the rings between chest and waist out to the straight line from one to the other: cloth spans the hollows."""
    chest, waist = self.rings[self.yokeRows], self.rings[self.waistRow]
    for row in range(self.yokeRows + 1, self.waistRow):
      share = (row - self.yokeRows) / self.trunkRows
      straight = [(x0 + (x1 - x0) * share, y0 + (y1 - y0) * share) for (x0, y0), (x1, y1) in zip(chest, waist)]
      middleY = sum(y for x, y in straight) / len(straight)
      self.rings[row] = [max(pair, key=lambda place: math.hypot(place[0], place[1] - middleY)) for pair in zip(self.rings[row], straight)]

  def neckStart(self):
    """The angle round the neckline at which the front edge starts: 0 for a closed front."""
    front = self.data["front"]
    return front["neckOpening"] * math.pi if "opening" in front else 0.0

  def neckPoint(self, angle):
    """The neckline: angle 0 is the front centre, a quarter turn the left side, a half turn the back."""
    forward = math.cos(angle)
    across = math.sin(angle)
    toward = self.neckFront if forward >= 0 else self.neckBack
    if self.data["neck"]["shape"] == "v" and forward > 0:
      share = math.asin(across) / (math.pi / 2)
      forward, across = 1 - abs(share), share
    return Vector((
      self.neckSide.x * across,
      self.neckSide.y + (toward.y - self.neckSide.y) * abs(forward),
      self.neckSide.z + (toward.z - self.neckSide.z) * abs(forward),
    ))

  def placeTop(self):
    """The top row: the two shoulder seams and the neckline between them."""
    self.top = {}
    seam = self.shoulderColumns
    neckLeft = self.neckPoint(math.pi / 2)
    neckRight = self.neckPoint(3 * math.pi / 2)
    tipRight = Vector((-self.tip.x, self.tip.y, self.tip.z))
    for step in range(seam + 1):
      left = self.tip.lerp(neckLeft, step / seam)
      right = tipRight.lerp(neckRight, step / seam)
      self.top[self.frontEdgeL - step] = left
      self.top[self.backEdgeL + step] = left
      self.top[self.frontEdgeR + step] = right
      self.top[self.backEdgeR - step] = right
    open_ = self.neckStart()
    for step in range(self.neckColumns + 1):
      angle = open_ + (math.pi / 2 - open_) * step / self.neckColumns
      self.top[step] = self.neckPoint(angle)
      self.top[self.columns - step] = self.neckPoint(-angle)
    for step in range(2 * self.neckColumns + 1):
      self.top[self.backEdgeL + seam + step] = self.neckPoint(math.pi / 2 + math.pi * step / (2 * self.neckColumns))
    if "strip" in self.data["front"]:
      share = self.stripWidth / 2 / self.neckSide.x
      if share >= 1:
        raise ValueError("the front strip is wider than the neck")
      self.top[1] = self.neckPoint(math.asin(share))
      self.top[self.columns - 1] = self.neckPoint(-math.asin(share))
    for column, point in self.top.items():
      self.top[column] = self.form.standOff(point, self.clearance)

  def canonical(self, row, column):
    """Sewing: two places on the grid that are one vertex."""
    if row == 0:
      if self.frontEdgeL - self.shoulderColumns <= column <= self.frontEdgeL:
        column = self.backEdgeL + self.frontEdgeL - column
      elif self.frontEdgeR <= column <= self.frontEdgeR + self.shoulderColumns:
        column = self.backEdgeR - (column - self.frontEdgeR)
    if column == self.columns and row <= self.closedRow:
      column = 0
    return ("body", row, column)

  def cellExists(self, row, column):
    if not (0 <= row < self.rows and 0 <= column < self.columns):
      return False
    if row < self.yokeRows and (self.frontEdgeL <= column < self.backEdgeL or self.backEdgeR <= column < self.frontEdgeR):
      return False
    return True

  def add(self, key, cut, worn, pin, weights):
    self.index[key] = len(self.cut)
    self.cut.append(cut)
    self.worn.append(worn)
    self.pins.append(pin)
    self.weights.append(weights)

  def ringPoint(self, rings, row, column):
    x, y = rings[row][column]
    return Vector((x, y, self.rowHeight(row)))

  def bodyPoint(self, row, column):
    if row >= self.yokeRows:
      cut = self.ringPoint(self.rings, row, column)
      worn = self.ringPoint(self.wornRings, row, column) if row in self.wornRings else cut
      return cut, worn
    fraction = row / self.yokeRows
    point = self.top[column].lerp(self.ringPoint(self.rings, self.yokeRows, column), fraction)
    bow = self.data["shoulder"]["armholeBow"] * self.armGirth * math.sin(math.pi * fraction)
    if column <= self.frontEdgeL:
      point.y -= bow * max(0, 1 - (self.frontEdgeL - column) / bowColumns)
    elif column <= self.backEdgeR:
      point.y += bow * max(0, 1 - min(column - self.backEdgeL, self.backEdgeR - column) / bowColumns)
    else:
      point.y -= bow * max(0, 1 - (column - self.frontEdgeR) / bowColumns)
    point = self.form.standOff(point, self.clearance)
    return point, point

  def weightsNear(self, point):
    """The coat's own bone weights at the place of its cloth nearest to a point."""
    nearest = min(range(len(self.worn)), key=lambda index: (self.worn[index] - point).length_squared)
    return self.skinning[nearest]

  def bodiceWeights(self, row, point):
    """The bodice goes with the body under it, but the shoulder seam stays on the shoulder when the arm moves."""
    weights = self.form.surfaceWeights(point)
    withArm = min(row / self.yokeRows, 1.0) ** 2
    held = {}
    for name, weight in weights.items():
      stem, dot, side = name.partition(".")
      if stem.startswith("upperarm"):
        held[name] = held.get(name, 0) + weight * withArm
        held[f"shoulder01.{side}"] = held.get(f"shoulder01.{side}", 0) + weight * (1 - withArm)
      else:
        held[name] = held.get(name, 0) + weight
    return held

  def skirtWeights(self, row, point):
    """The skirt goes with the hips at the waist and partly with the nearer leg at the hem."""
    share = (row - self.waistRow) / self.skirtRows
    hips = self.hipWeights
    if share <= 0:
      return hips
    knee = self.form.joint("lowerleg01.L")[0]
    toLeft = min(max(0.5 + point.x / (2 * knee.x), 0.0), 1.0)
    height = max(self.rowHeight(row), self.form.joint("foot.L")[0].z)
    legs = legShareAtHem * share
    mixed = {name: weight * (1 - legs) for name, weight in hips.items()}
    for side, sideShare in (("L", toLeft), ("R", 1 - toLeft)):
      hip = self.form.joint(f"upperleg01.{side}")[0]
      place = min(max((hip.z - height) / (hip.z - self.form.joint(f"lowerleg01.{side}")[0].z), 0.0), 1.9)
      for name, weight in self.form.limbWeights("leg", side, max(place, 0.6)).items():
        mixed[name] = mixed.get(name, 0) + weight * legs * sideShare
    return mixed

  def buildBody(self):
    hold = self.data["hold"]
    for row in range(self.rows + 1):
      for column in range(self.columns + 1):
        if not any(self.cellExists(cellRow, cellColumn) for cellRow in (row - 1, row) for cellColumn in (column - 1, column)):
          continue
        key = self.canonical(row, column)
        if key not in self.index:
          cut, worn = self.bodyPoint(row, column)
          if row <= self.data["pinnedRows"] or row in self.beltRows:
            pin = 1.0
          elif row <= self.waistRow:
            pin = hold["bodice"]
          else:
            pin = hold["skirt"]
          weights = self.bodiceWeights(row, worn) if row < self.waistRow else self.skirtWeights(row, worn)
          self.add(key, cut, worn, pin, weights)
        vertex = self.index[key]
        turn = self.turns(self.ringGirths[max(row, self.yokeRows)])[column]
        if row <= self.waistRow:
          self.places["bodice"][vertex] = (turn, row / self.waistRow)
        if row >= self.waistRow:
          self.places["skirt"][vertex] = (turn, (row - self.waistRow) / self.skirtRows)
    self.lengths["bodice"] = self.tip.z - self.waistHeight
    self.lengths["skirt"] = self.waistHeight - self.hemHeight
    for row in range(self.rows):
      for column in range(self.columns):
        if self.cellExists(row, column):
          self.faces.append([self.index[self.canonical(*place)] for place in ((row, column), (row + 1, column), (row + 1, column + 1), (row, column + 1))])
          self.pieces.append("bodice" if row < self.waistRow else "skirt")
          self.inStrip.append("strip" in self.data["front"] and column in (0, self.columns - 1))

  def shoulderSeams(self):
    """The two shoulder seams as pairs of vertices: straight lines that end in sharp corners."""
    lines = [[self.index[self.canonical(0, column)] for column in range(start, start + self.shoulderColumns + 1)] for start in (self.backEdgeL, self.backEdgeR - self.shoulderColumns)]
    return [pair for line in lines for pair in zip(line, line[1:])]

  def smoothBodice(self):
    """Evens the bodice out between the shoulder seams and the waist, clear of the body: cloth does not show each muscle."""
    keys = [key for key in self.index if key[0] == "body" and 0 < key[1] < self.waistRow]
    beside = {}
    for key in keys:
      kind, row, column = key
      near = [self.canonical(row + down, (column + over) % self.columns if self.closedRow >= row else column + over) for down, over in ((-1, 0), (1, 0), (0, -1), (0, 1))]
      beside[key] = [self.index[place] for place in near if place in self.index]
    for step in range(smoothingSteps):
      moved = {}
      for key, near in beside.items():
        here = self.worn[self.index[key]]
        middle = sum((self.worn[index] for index in near), Vector()) / len(near)
        moved[key] = self.form.standOff(here.lerp(middle, 0.5) if len(near) == 4 else here, self.clearance)
      for key, point in moved.items():
        self.worn[self.index[key]] = point
        self.cut[self.index[key]] = point

  def armholeKeys(self, side):
    """The armhole's vertices in order: the shoulder tip, down the front edge, along the bottom, up the back edge."""
    frontEdge, backEdge, step = (self.frontEdgeL, self.backEdgeL, 1) if side == "L" else (self.frontEdgeR, self.backEdgeR, -1)
    keys = [self.canonical(0, frontEdge)]
    keys += [self.canonical(row, frontEdge) for row in range(1, self.yokeRows + 1)]
    keys += [self.canonical(self.yokeRows, frontEdge + step * offset) for offset in range(1, abs(backEdge - frontEdge))]
    keys += [self.canonical(row, backEdge) for row in range(self.yokeRows, 0, -1)]
    return keys

  def buildSleeve(self, side):
    form = self.form
    sleeves = self.data["sleeves"]
    hole = self.armholeKeys(side)
    count = len(hole)
    holeCut = [self.cut[self.index[key]] for key in hole]
    start = sum(holeCut, Vector()) / count
    end = sleeves["end"][side]
    if not 1.2 < end < 2.5:
      raise ValueError(f"the sleeve ends at {end}; it ends between 1.2 and 2.5 (1 is the elbow, 2 the wrist)")
    elbow = form.limbPoint("arm", side, 1.0)
    lengths = [(elbow - start).length, (form.limbPoint("arm", side, end) - elbow).length]
    rows = round(sum(lengths) / self.data["cellSize"])

    def armPlace(row):
      travelled = sum(lengths) * row / rows
      if travelled <= lengths[0]:
        return travelled / lengths[0]
      return 1 + (end - 1) * (travelled - lengths[0]) / lengths[1]

    def centre(row):
      place = armPlace(row)
      if place > 1:
        return form.limbPoint("arm", side, place)
      return start.lerp(elbow, place)

    centres = [centre(row) for row in range(rows + 1)]
    tangents = [(centres[min(row + 1, rows)] - centres[max(row - 1, 0)]).normalized() for row in range(rows + 1)]
    up = holeCut[0] - start
    up = (up - tangents[0] * up.dot(tangents[0])).normalized()
    across = tangents[0].cross(up)
    if across.dot(holeCut[self.yokeRows // 2 + 1] - start) < 0:
      across = -across
    holeGirth = sum((first - second).length for first, second in zip(holeCut, holeCut[1:] + holeCut[:1]))
    piece = f"sleeve{side}"
    self.lengths[piece] = sum(lengths)
    girths = [sleeves["upper"], sleeves["elbow"], sleeves["cuff"][side]]
    hold = self.data["hold"]
    for place, key in enumerate(hole):
      self.places[piece][self.index[key]] = (place / count, 0.0)

    for row in range(1, rows + 1):
      turn = tangents[row - 1].rotation_difference(tangents[row])
      up = turn @ up
      across = turn @ across
      place = armPlace(row)
      if place <= 1:
        share = girths[0] + (girths[1] - girths[0]) * place
      else:
        share = girths[1] + (girths[2] - girths[1]) * (place - 1) / (end - 1)
      blend = min(1, row / (sleeveBlendRows + 1))
      radius = (holeGirth + (share * self.armGirth - holeGirth) * blend) / (2 * math.pi)
      weights = form.limbWeights("arm", side, min(max(place, 0.25), 1.9))
      pin = hold["sleeve"][0] + (hold["sleeve"][1] - hold["sleeve"][0]) * row / rows
      for spot in range(count):
        angle = 2 * math.pi * spot / count
        round_ = centres[row] + (up * math.cos(angle) + across * math.sin(angle)) * radius
        carried = holeCut[spot] + centres[row] - start
        point = form.standOff(carried.lerp(round_, blend), self.clearance)
        nearby = form.surfaceWeights(point)
        mixed = {name: nearby.get(name, 0) * (1 - blend) + weights.get(name, 0) * blend for name in {*nearby, *weights}}
        self.add((piece, row, spot), point, point, pin, mixed)
        self.places[piece][self.index[(piece, row, spot)]] = (spot / count, row / rows)

    def key(row, spot):
      return hole[spot % count] if row == 0 else (piece, row, spot % count)

    for row in range(rows):
      for spot in range(count):
        self.faces.append([self.index[key(*corner)] for corner in ((row, spot), (row, spot + 1), (row + 1, spot + 1), (row + 1, spot))])
        self.pieces.append(piece)
        self.inStrip.append(False)

  def foldsOf(self, piece):
    return folds.readFolds(self.data["folds"][piece])

  def piece(self, piece):
    return folds.Piece(self.pieceGirths(piece), self.lengths[piece])

  def pieceGirths(self, piece):
    """The girth of a piece at even steps down it."""
    if piece == "bodice":
      return [self.ringGirths[self.yokeRows]] * 2 + [self.ringGirths[self.waistRow]]
    if piece == "skirt":
      return [self.ringGirths[row] for row in range(self.waistRow, self.rows + 1)]
    sleeves = self.data["sleeves"]
    return [sleeves["upper"] * self.armGirth, sleeves["elbow"] * self.armGirth, sleeves["cuff"][piece[-1]] * self.armGirth]


def smoothedWeights(weightsPerVertex, faces, steps):
  """Bone weights as a table, each vertex drawn toward its neighbours so that no crease comes from the skinning."""
  names = sorted({name for weights in weightsPerVertex for name in weights})
  table = numpy.zeros((len(weightsPerVertex), len(names)))
  for index, weights in enumerate(weightsPerVertex):
    for name, weight in weights.items():
      table[index, names.index(name)] = weight
  faces = numpy.asarray(faces)
  starts = numpy.concatenate([faces.reshape(-1), numpy.roll(faces, -1, axis=1).reshape(-1)])
  ends = numpy.concatenate([numpy.roll(faces, -1, axis=1).reshape(-1), faces.reshape(-1)])
  uses = numpy.bincount(starts, minlength=len(table))[:, None]
  for step in range(steps):
    around = numpy.zeros_like(table)
    for column in range(table.shape[1]):
      around[:, column] = numpy.bincount(starts, weights=table[ends, column], minlength=len(table))
    table = (table + around / uses) / 2
  return names, table / table.sum(axis=1, keepdims=True)


def finePlaces(pattern, refinement, piece):
  """(u, v) on a piece for every fine vertex, NaN off the piece; u is carried as a point on a circle so that it wraps."""
  coarse = numpy.full((len(pattern.cut), 3), numpy.nan)
  for vertex, (turn, down) in pattern.places[piece].items():
    coarse[vertex] = (math.cos(2 * math.pi * turn), math.sin(2 * math.pi * turn), down)
  fine = refinement.linear(coarse)
  return numpy.arctan2(fine[:, 1], fine[:, 0]) / (2 * math.pi) % 1.0, fine[:, 2]


def trunkPlaces(pattern, refinement):
  """Every fine vertex's place round the coat and down it, 0 at the shoulders, 1 at the waist, 2 at the hem; NaN on the sleeves."""
  turn, down = finePlaces(pattern, refinement, "bodice")
  below, further = finePlaces(pattern, refinement, "skirt")
  return numpy.where(numpy.isnan(down), below, turn), numpy.where(numpy.isnan(down), further + 1, down)


def sleeveGrounds(pattern, refinement):
  """The ground of every fine vertex on the sleeves, one for each quarter round the arm; below 0 on the trunk."""
  ground = numpy.full(refinement.count, -1)
  for number, piece in enumerate(("sleeveL", "sleeveR")):
    turn, down = finePlaces(pattern, refinement, piece)
    on = ~numpy.isnan(down) & (down > 0)
    ground[on] = len(drawing.grounds) + number * drawing.sleeveSides + numpy.floor((turn[on] + 0.5 / drawing.sleeveSides) % 1.0 * drawing.sleeveSides).astype(int)
  return ground


def carveFolds(pattern, refinement):
  """The depth of the designed folds per fine vertex."""
  depth = numpy.zeros(refinement.count)
  for piece in pattern.places:
    u, v = finePlaces(pattern, refinement, piece)
    on = ~numpy.isnan(v)
    pieceDepth, dark = folds.carve(u[on], v[on], pattern.piece(piece), pattern.foldsOf(piece))
    if pattern.data["panels"][piece]:
      pieceDepth = pieceDepth + folds.panels(u[on], v[on], pattern.piece(piece), pattern.data["panels"][piece]) * settling(piece, v[on])
    shared = depth[on] != 0
    depth[on] = numpy.where(shared, (depth[on] + pieceDepth) / 2, pieceDepth)
  return depth


def settling(piece, v):
  """How far the panels have formed at a place: none on the shoulders, the armhole and the waist, all a little below."""
  rise = numpy.clip(v / panelRise[piece.rstrip("LR")], 0.0, 1.0)
  if piece == "bodice":
    return rise * numpy.clip((1 - v) / 0.08, 0.0, 1.0)
  return rise


def facePaints(pattern, refinement):
  """The paint of every fine face: the front strip, the cuff bands and the cloth itself."""
  data = pattern.data
  pieces = numpy.array(refinement.ofFaces(numpy.array(pattern.pieces)))
  paints = numpy.full(len(refinement.faces), data["paint"], dtype=object)
  if "strip" in data["front"]:
    paints[refinement.ofFaces(numpy.array(pattern.inStrip))] = data["front"]["strip"]["paint"]
  for band in data["sleeves"]["bands"]:
    for side in ("L", "R"):
      piece = f"sleeve{side}"
      u, v = finePlaces(pattern, refinement, piece)
      middle = (1 - v[refinement.faces].mean(axis=1)) * pattern.lengths[piece] / pattern.armGirth
      paints[(pieces == piece) & (middle >= band["from"]) & (middle < band["to"])] = band["paint"]
  return list(paints)


def surfacesOf(pattern, refinement):
  """The coat's pieces as surfaces that folds and flaps can be laid on."""
  pieces = numpy.array(refinement.ofFaces(numpy.array(pattern.pieces)))
  surfaces = {}
  for name in pattern.places:
    u, v = finePlaces(pattern, refinement, name)
    surfaces[name] = riders.Surface(u, v, refinement.faces[pieces == name], pattern.piece(name))
  return surfaces


def foldRoom(form, points, thickness):
  """How deep a fold can go at each point before it meets the body."""
  distances = numpy.array([form.tree.find_nearest(point)[3] for point in points])
  return numpy.maximum(distances - thickness - skinMargin, 0.0)


def coveredSkin(form, pattern, shown, refinement):
  """The body's vertices a closed coat covers for good: the trunk under its cloth, clear of its edges, and the arms up to
  near the cuffs."""
  points = [vertex.co.copy() for vertex in shown.data.vertices]
  faces = [tuple(polygon.vertices) for polygon in shown.data.polygons]
  tree = BVHTree.FromPolygons(points, faces)
  finest = refinement.levels[-1]
  onEdge = numpy.nonzero(finest.openBorder)[0]
  edges = KDTree(len(onEdge))
  coarsePoints = [points[index] for index in onEdge]
  for index, point in enumerate(coarsePoints):
    edges.insert(point, index)
  edges.balance()
  hidden = set()
  for index, part in enumerate(form.parts):
    point = form.points[index]
    if part in ("trunk", "neck"):
      place, normal, faceIndex, distance = tree.find_nearest(point)
      if distance < coverReach and edges.find(place)[2] > edgeMargin:
        hidden.add(index)
    elif part in ("arm.L", "arm.R"):
      side = part[-1]
      end = min(pattern.data["sleeves"]["end"][side], 2.0)
      if (point - form.limbPoint("arm", side, end)).dot(form.limbDirection("arm", side, end)) < -cuffMargin:
        hidden.add(index)
  return hidden


def trimToShown(shown, pattern, refinement, parts):
  """Cuts away what another garment covers for good: keeps the bodice within a distance round from the front centre and
  the sleeves beyond a place down them."""
  pieces = numpy.array(refinement.ofFaces(numpy.array(pattern.pieces)))
  keep = numpy.zeros(len(refinement.faces), dtype=bool)
  for name in pattern.places:
    u, v = finePlaces(pattern, refinement, name)
    if name == "bodice":
      wanted = numpy.abs((u + 0.5) % 1.0 - 0.5) < parts["bodiceWithin"]
    elif name == "skirt":
      wanted = numpy.zeros(len(u), dtype=bool)
    else:
      wanted = v > parts["sleeveFrom"]
    keep |= (pieces == name) & wanted[refinement.faces].all(axis=1)
  work = bmesh.new()
  work.from_mesh(shown.data)
  work.faces.ensure_lookup_table()
  bmesh.ops.delete(work, geom=[work.faces[index] for index in numpy.nonzero(~keep)[0]], context="FACES_ONLY")
  work.to_mesh(shown.data)
  work.free()


def islandsOf(garment):
  """A number for every face, the same for all faces that hang together."""
  together = list(range(len(garment.data.vertices)))

  def root(vertex):
    while together[vertex] != vertex:
      together[vertex] = together[together[vertex]]
      vertex = together[vertex]
    return vertex

  for polygon in garment.data.polygons:
    for vertex in polygon.vertices[1:]:
      together[root(vertex)] = root(polygon.vertices[0])
  return [root(polygon.vertices[0]) for polygon in garment.data.polygons]


class CoatSurface:
  """The coat as shown: the coarse cloth rounded, with the designed folds cut into it."""

  def __init__(self, coarse, shown):
    faces = numpy.array([tuple(polygon.vertices) for polygon in coarse.data.polygons])
    self.refinement = Refinement(faces, len(coarse.data.vertices), refinementSteps, numpy.array(coarse["creases"]).reshape(-1, 2))
    self.depth = numpy.array(shown["foldDepth"])
    self.cut = riders.stored(shown)
    self.riders = riders.stored(shown["drawn"])

  def points(self, coarsePoints):
    """The shown coat and what is drawn on it."""
    points = foldedPoints(self.refinement, self.depth, coarsePoints)
    outward = normals(points, self.refinement.faces)
    return self.cut.points(points, outward), self.riders.points(points, outward)


def foldedPoints(refinement, depth, coarsePoints):
  points = refinement.smooth(coarsePoints)
  return points - normals(points, refinement.faces) * depth[:, None]


def cutCoat(form, rig, data, paintColors, colliders):
  """A loose coat: a coarse cloth that is simulated, and the shown coat that rides on it."""
  pattern = CoatPattern(form, data)
  coarse = garments.garmentObject(rig, f"{data['name']}.cloth", pattern.cut, pattern.faces, True)
  coarse.hide_render = True
  coarse.display_type = "WIRE"
  coarse.shape_key_add(name="cut")
  worn = coarse.shape_key_add(name="worn")
  for index, point in enumerate(pattern.worn):
    worn.data[index].co = point
  worn.value = 1.0
  names, table = smoothedWeights(pattern.weights, pattern.faces, weightSmoothing)
  pattern.skinning = garments.weightRows(names, table)
  garments.skin(coarse, rig, pattern.skinning)
  pin = coarse.vertex_groups.new(name="pin")
  for index, weight in enumerate(pattern.pins):
    if weight > 0:
      pin.add([index], weight, "REPLACE")

  faces = [tuple(polygon.vertices) for polygon in coarse.data.polygons]
  seams = pattern.shoulderSeams()
  coarse["creases"] = [vertex for pair in seams for vertex in pair]
  refinement = Refinement(faces, len(pattern.cut), refinementSteps, seams)
  depth = carveFolds(pattern, refinement)
  depth = numpy.minimum(depth, foldRoom(form, refinement.smooth(numpy.array([tuple(point) for point in pattern.worn])), data["thickness"]))
  shownPoints = foldedPoints(refinement, depth, numpy.array([tuple(point) for point in pattern.worn]))
  mesh = drawing.CutMesh(refinement.faces, refinement.count)
  if "drawing" in data:
    slots, bias = drawing.drawOn(mesh, shownPoints, *trunkPlaces(pattern, refinement), sleeveGrounds(pattern, refinement), data["drawing"])
  cut = riders.mixed(mesh.mixes)
  shown = garments.garmentObject(rig, data["name"], cut.ofVertices(shownPoints), mesh.faces, True)
  shown["foldDepth"] = [float(value) for value in depth]
  cut.store(shown)
  paints = facePaints(pattern, refinement)
  garments.paintFaces(shown, rig, paintColors, [paints[source] for source in mesh.sources])
  if "drawing" in data:
    shown.data.attributes.new("shadeBias", "FLOAT", "FACE").data.foreach_set("value", bias)
  if "lean" in data:
    garments.leanToLight(shown, data["lean"])
  covered = set() if "opening" in data["front"] else coveredSkin(form, pattern, shown, refinement)
  if "shown" in data:
    if "cloth" in data:
      raise ValueError(f"{data['name']}: cloth that is simulated is shown whole")
    trimToShown(shown, pattern, refinement, data["shown"])
  fineTable = refinement.linear(table)
  garments.skin(shown, rig, garments.weightRows(names, cut.ofVertices(fineTable)))
  drawn = riders.draw(rig, shown, surfacesOf(pattern, refinement), data, shownPoints, normals(shownPoints, refinement.faces),
    lambda laid: garments.weightRows(names, laid.ofVertices(fineTable)), paintColors)
  shown["drawn"] = drawn
  if "cloth" in data:
    cloth.clothe(coarse, [shown, drawn], data["cloth"], colliders)
  if "drawing" in data:
    drawing.groundNormals(shown, slots)
    drawing.wholeGrounds(drawn, islandsOf(drawn))
  garments.thicken(shown, data["thickness"], garments.liningSlot(shown, rig, paintColors, data["lining"]))
  return pattern, covered
