import math
import numpy
from mathutils import Vector
from . import cloth
from . import folds
from . import garments
from . import loops
from .subdivision import Refinement, normals

hangParts = ("trunk", "leg.L", "leg.R")
slab = 0.03
bowColumns = 3
sleeveBlendRows = 3
refinementSteps = 2
weightSmoothing = 4
legShareAtHem = 0.6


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
    self.lengths = {}
    self.measure()
    self.placeRings()
    self.placeTop()
    self.buildBody()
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
    if "opening" in front:
      self.gap = round(front["opening"] * chestGirth / 2 / self.columnWidth)
      self.closedRow = -1
      if self.gap >= self.neckColumns:
        raise ValueError("the front opening is wider than the neck")
    else:
      self.gap = 0
      self.closedRow = self.waistRow + round(self.skirtRows * front["closedTo"])

  def measureNeck(self):
    form = self.form
    neck = self.data["neck"]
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
    self.neckColumns = max(2, round(self.neckGirth / 4 / self.columnWidth))
    self.shoulderColumns = self.frontEdgeL - self.neckColumns
    if self.shoulderColumns < 2:
      raise ValueError(f"the shoulder seam has {self.shoulderColumns} columns; the cells are too large for this neck and armhole")

  def rowHeight(self, row):
    if row <= self.waistRow:
      return self.chestHeight + (self.waistHeight - self.chestHeight) * (row - self.yokeRows) / self.trunkRows
    return self.waistHeight + (self.hemHeight - self.waistHeight) * (row - self.waistRow) / self.skirtRows

  def outline(self, height, carried):
    return loops.convexLoop(self.form.slabPoints(height - slab / 2, height + slab / 2, hangParts) + carried)

  def placeRings(self):
    """The rings from the chest down. The skirt widens evenly from the waist to the hem, clear of the hips."""
    data = self.data
    self.rings = {}
    self.wornRings = {}
    self.ringGirths = {}
    hipGirth = max(loops.perimeter(self.outline(self.waistHeight - step * 0.02, [])) for step in range(1, 16))
    waistBody = loops.perimeter(self.outline(self.waistHeight, []))
    waistGirth = waistBody * (1 + data["waist"]["ease"])
    hemGirth = hipGirth * data["hem"]["fullness"]
    carried = []
    for row in range(self.yokeRows, self.rows + 1):
      height = self.rowHeight(row)
      if row <= self.waistRow:
        share = (row - self.yokeRows) / self.trunkRows
        body = self.outline(height, [])
        ease = data["chest"]["ease"] + (data["waist"]["ease"] - data["chest"]["ease"]) * share
        carried = body
        girth = loops.perimeter(body) * (1 + ease)
      else:
        share = (row - self.waistRow) / self.skirtRows
        carried = self.outline(height, carried)
        least = loops.perimeter(carried) + 2 * math.pi * self.clearance * 1.05
        girth = max(waistGirth + (hemGirth - waistGirth) * share, least)
      self.ringGirths[row] = girth
      self.rings[row] = loops.ringOfGirth(carried, girth, self.columns, self.clearance)
    self.beltRows = []
    if "belt" in data:
      self.beltRows = [self.waistRow]
      body = self.outline(self.waistHeight, [])
      drawn = loops.ringOfGirth(body, waistBody * (1 + data["belt"]["ease"]), self.columns, 0.0)
      self.wornRings[self.waistRow] = drawn

  def neckPoint(self, angle):
    """The neckline: angle 0 is the front centre, a quarter turn the left side, a half turn the back."""
    forward = math.cos(angle)
    toward = self.neckFront if forward >= 0 else self.neckBack
    return Vector((
      self.neckSide.x * math.sin(angle),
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
    for step in range(self.neckColumns + 1):
      self.top[step] = self.neckPoint(math.pi / 2 * step / self.neckColumns)
      self.top[self.frontEdgeR + seam + step] = self.neckPoint(math.pi * 1.5 + math.pi / 2 * step / self.neckColumns)
    for step in range(2 * self.neckColumns + 1):
      self.top[self.backEdgeL + seam + step] = self.neckPoint(math.pi / 2 + math.pi * step / (2 * self.neckColumns))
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
    if column < self.gap or column >= self.columns - self.gap:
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
    x, y = rings[row][column % self.columns]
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

  def skirtWeights(self, row, point):
    """The skirt goes with the hips at the waist and partly with the nearer leg at the hem."""
    share = (row - self.waistRow) / self.skirtRows
    hips = self.form.levelWeights(self.waistHeight, ("trunk",))
    if share <= 0:
      return hips
    knee = self.form.joint("lowerleg01.L")[0]
    toLeft = min(max(0.5 + point.x / (2 * knee.x), 0.0), 1.0)
    height = max(point.z, self.form.joint("foot.L")[0].z)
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
          weights = self.form.surfaceWeights(worn) if row < self.waistRow else self.skirtWeights(row, worn)
          self.add(key, cut, worn, pin, weights)
        vertex = self.index[key]
        turn = column / self.columns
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

  def pieceGirth(self, piece):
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


def weightRows(names, table):
  """A weight table as the four strongest bones per vertex."""
  rows = []
  for values in table:
    strongest = numpy.argsort(-values)[:4]
    kept = values[strongest].sum()
    rows.append({names[column]: values[column] / kept for column in strongest if values[column] > 1e-4})
  return rows


def finePlaces(pattern, refinement, piece):
  """(u, v) on a piece for every fine vertex, NaN off the piece; u is carried as a point on a circle so that it wraps."""
  coarse = numpy.full((len(pattern.cut), 3), numpy.nan)
  for vertex, (turn, down) in pattern.places[piece].items():
    coarse[vertex] = (math.cos(2 * math.pi * turn), math.sin(2 * math.pi * turn), down)
  fine = refinement.linear(coarse)
  return numpy.arctan2(fine[:, 1], fine[:, 0]) / (2 * math.pi) % 1.0, fine[:, 2]


def carveFolds(pattern, refinement):
  """The depth of the designed folds and the darkness in them, per fine vertex."""
  depth = numpy.zeros(refinement.count)
  bias = numpy.zeros(refinement.count)
  data = pattern.data["folds"]
  for piece in pattern.places:
    u, v = finePlaces(pattern, refinement, piece)
    on = ~numpy.isnan(v)
    entries = folds.readFolds(data["sleeve" if piece.startswith("sleeve") else piece])
    if piece == "skirt":
      entries += folds.pleats(**data["pleats"])
    steps = pattern.pieceGirth(piece)
    girth = numpy.interp(v[on], numpy.linspace(0, 1, len(steps)), steps)
    pieceDepth, pieceBias = folds.carve(u[on], v[on], girth, pattern.lengths[piece], entries)
    depth[on] = numpy.maximum(depth[on], pieceDepth)
    bias[on] = numpy.minimum(bias[on], pieceBias)
  return depth, bias


def facePaints(pattern, refinement):
  """The paint of every fine face: the front strip, the cuff bands and the cloth itself."""
  data = pattern.data
  pieces = numpy.array(refinement.ofFaces(numpy.array(pattern.pieces)))
  paints = numpy.full(len(refinement.faces), data["paint"], dtype=object)
  strip = data["front"].get("strip")
  if strip:
    for piece in ("bodice", "skirt"):
      u, v = finePlaces(pattern, refinement, piece)
      steps = pattern.pieceGirth(piece)
      width = strip["width"] * pattern.ringGirths[pattern.waistRow] / numpy.interp(v, numpy.linspace(0, 1, len(steps)), steps)
      signed = (u + 0.5) % 1.0 - 0.5
      middle = numpy.abs(signed[refinement.faces]).mean(axis=1)
      paints[(pieces == piece) & (middle < width[refinement.faces].mean(axis=1) / 2)] = strip["paint"]
  for band in data["sleeves"]["bands"]:
    for side in ("L", "R"):
      piece = f"sleeve{side}"
      u, v = finePlaces(pattern, refinement, piece)
      middle = (1 - v[refinement.faces].mean(axis=1)) * pattern.lengths[piece] / pattern.armGirth
      paints[(pieces == piece) & (middle >= band["from"]) & (middle < band["to"])] = band["paint"]
  return list(paints)


class CoatSurface:
  """The coat as shown: the coarse cloth rounded, with the designed folds cut into it."""

  def __init__(self, coarse, shown):
    faces = numpy.array([tuple(polygon.vertices) for polygon in coarse.data.polygons])
    self.refinement = Refinement(faces, len(coarse.data.vertices), refinementSteps)
    self.depth = numpy.empty(len(shown.data.vertices))
    shown.data.attributes["foldDepth"].data.foreach_get("value", self.depth)

  def points(self, coarsePoints):
    return foldedPoints(self.refinement, self.depth, coarsePoints)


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
  garments.skin(coarse, rig, weightRows(names, table))
  pin = coarse.vertex_groups.new(name="pin")
  for index, weight in enumerate(pattern.pins):
    if weight > 0:
      pin.add([index], weight, "REPLACE")

  faces = [tuple(polygon.vertices) for polygon in coarse.data.polygons]
  refinement = Refinement(faces, len(pattern.cut), refinementSteps)
  depth, bias = carveFolds(pattern, refinement)
  shownPoints = foldedPoints(refinement, depth, numpy.array([tuple(point) for point in pattern.worn]))
  shown = garments.garmentObject(rig, data["name"], shownPoints, refinement.faces, True)
  shown.data.attributes.new("foldDepth", "FLOAT", "POINT").data.foreach_set("value", depth)
  shown.data.attributes.new("shadeBias", "FLOAT", "POINT").data.foreach_set("value", bias)
  garments.skin(shown, rig, weightRows(names, refinement.linear(table)))
  garments.paintFaces(shown, rig, paintColors, facePaints(pattern, refinement))
  cloth.clothe(coarse, shown, data["cloth"], colliders)
  garments.thicken(shown, data["thickness"], garments.liningSlot(shown, rig, paintColors, data["lining"]))
  return pattern, shown
