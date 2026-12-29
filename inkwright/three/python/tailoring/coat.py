import math
from mathutils import Vector
from . import cloth
from . import garments
from . import loops

hangParts = ("trunk", "leg.L", "leg.R")
slab = 0.03
bowColumns = 3
sleeveBlendRows = 3
beltBlend = (1.0, 0.6, 0.25)


class CoatCut:
  """A coat cut as pieces on one grid, columns round the body from the front centre and rows from the shoulders
  down, with its sleeves and collar sewn on. cut is the cloth as cut, worn is how it is put on the body."""

  def __init__(self, form, data):
    self.form = form
    self.data = data
    self.cell = data["cellSize"]
    self.clearance = data["clearance"]
    self.index = {}
    self.cut = []
    self.worn = []
    self.pins = []
    self.weightFrom = []
    self.faces = []
    self.pieces = []
    self.paints = []
    self.inked = []
    self.measure()
    self.placeRings()
    self.placeTop()
    self.buildBody()
    for side in ("L", "R"):
      self.buildSleeve(side)
    self.buildCollar()

  def measure(self):
    form = self.form
    data = self.data
    joint = form.joint("upperarm01.L")[0]
    top = form.tree.ray_cast(joint, Vector((0, 0, 1)))[0]
    if top is None:
      raise RuntimeError("the shoulder joint is not inside the body")
    self.tip = form.standOff(Vector((joint.x + data["shoulderExtension"], joint.y, top.z + self.clearance)), self.clearance, True)
    self.chestHeight = self.tip.z - data["armholeDepth"]
    self.waistHeight = form.along(data["waist"]["level"]).z
    self.hemHeight = form.along(data["hem"]["level"]).z
    if not self.chestHeight > self.waistHeight > self.hemHeight:
      raise ValueError(f"chest {self.chestHeight:.3f}, waist {self.waistHeight:.3f} and hem {self.hemHeight:.3f} are out of order")
    chestGirth = loops.perimeter(self.outline(self.chestHeight, [])) + data["chest"]["ease"]
    self.quarter = round(chestGirth / self.cell / 4)
    self.columns = 4 * self.quarter
    self.columnWidth = chestGirth / self.columns
    half = max(1, round(data["armholeWidth"] / self.columnWidth / 2))
    self.yokeRows = round(data["armholeDepth"] / self.cell)
    self.lowRows = round((self.chestHeight - self.hemHeight) / self.cell)
    self.rows = self.yokeRows + self.lowRows
    self.frontEdgeL = self.quarter - half
    self.backEdgeL = self.quarter + half
    self.backEdgeR = 3 * self.quarter - half
    self.frontEdgeR = 3 * self.quarter + half

    neck = data["neck"]
    level = form.along(neck["level"])
    side = form.tree.ray_cast(Vector((1, level.y, level.z)), Vector((-1, 0, 0)))[0]
    front = form.tree.ray_cast(Vector((0, -1, level.z - neck["frontDrop"])), Vector((0, 1, 0)))[0]
    back = form.tree.ray_cast(Vector((0, 1, level.z)), Vector((0, -1, 0)))[0]
    if side is None or front is None or back is None:
      raise RuntimeError(f"no neck at the height {level.z:.3f}")
    self.neckSide = side + Vector((neck["ease"], 0, 0))
    self.neckFront = front + Vector((0, -neck["ease"], 0))
    self.neckBack = back + Vector((0, neck["ease"], 0))
    steps = 64
    ring = [self.neckPoint(2 * math.pi * step / steps) for step in range(steps)]
    neckGirth = sum((first - second).length for first, second in zip(ring, ring[1:] + ring[:1]))
    self.neckColumns = max(2, round(neckGirth / 4 / self.columnWidth))
    self.shoulderColumns = self.frontEdgeL - self.neckColumns
    if self.shoulderColumns < 2:
      raise ValueError(f"the shoulder seam has {self.shoulderColumns} columns; the cells are too large for this neck and armhole")

    front = data["front"]
    if "opening" in front:
      self.gap = round(front["opening"] / 2 / self.columnWidth)
      self.closedRow = -1
      if self.gap >= self.neckColumns:
        raise ValueError("the front opening is wider than the neck")
    else:
      self.gap = 0
      closedHeight = form.along(front["closedTo"]).z
      self.closedRow = min(self.rows, self.yokeRows + round((self.chestHeight - closedHeight) / self.rowDrop()))
    self.stripColumns = max(1, round(front["strip"]["width"] / 2 / self.columnWidth)) if "strip" in front else 0

  def rowDrop(self):
    return (self.chestHeight - self.hemHeight) / self.lowRows

  def rowHeight(self, row):
    return self.chestHeight - (row - self.yokeRows) * self.rowDrop()

  def easeAt(self, height):
    data = self.data
    if height >= self.waistHeight:
      fraction = (self.chestHeight - height) / (self.chestHeight - self.waistHeight)
      return data["chest"]["ease"] + (data["waist"]["ease"] - data["chest"]["ease"]) * fraction
    fraction = (self.waistHeight - height) / (self.waistHeight - self.hemHeight)
    return data["waist"]["ease"] + (data["hem"]["ease"] - data["waist"]["ease"]) * fraction

  def outline(self, height, carried):
    return loops.convexLoop(self.form.slabPoints(height - slab / 2, height + slab / 2, hangParts) + carried)

  def placeRings(self):
    """The rings from the chest down: the cut hangs from the widest of the body above, the belt draws the worn in."""
    self.rings = {}
    self.wornRings = {}
    self.beltRows = []
    belt = self.data.get("belt")
    beltHeight = self.form.along(belt["level"]).z if belt else None
    carried = []
    for row in range(self.yokeRows, self.rows + 1):
      height = self.rowHeight(row)
      carried = self.outline(height, carried)
      girth = loops.perimeter(carried) + self.easeAt(height)
      self.rings[row] = loops.ringOfGirth(carried, girth, self.columns, self.clearance)
      if belt and abs(height - beltHeight) <= belt["width"] / 2:
        self.beltRows.append(row)
    if belt and not self.beltRows:
      raise ValueError("no row of the coat lies under the belt")
    for row in range(self.yokeRows + 1, self.rows + 1):
      distance = min((abs(row - beltRow) for beltRow in self.beltRows), default=len(beltBlend))
      if distance < len(beltBlend):
        local = self.outline(self.rowHeight(row), [])
        drawn = loops.ringOfGirth(local, loops.perimeter(local) + belt["ease"], self.columns, 0.0)
        share = beltBlend[distance]
        self.wornRings[row] = [(cutX + (x - cutX) * share, cutY + (y - cutY) * share) for (cutX, cutY), (x, y) in zip(self.rings[row], drawn)]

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
      self.top[column] = self.form.standOff(point, self.clearance, True)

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

  def add(self, key, cut, worn, pin, weightFrom=None):
    self.index[key] = len(self.cut)
    self.cut.append(cut)
    self.worn.append(worn)
    self.pins.append(pin)
    self.weightFrom.append(weightFrom)
    return self.index[key]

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
    bow = self.data["armholeBow"] * math.sin(math.pi * fraction)
    if column <= self.frontEdgeL:
      point.y -= bow * max(0, 1 - (self.frontEdgeL - column) / bowColumns)
    elif column <= self.backEdgeR:
      point.y += bow * max(0, 1 - min(column - self.backEdgeL, self.backEdgeR - column) / bowColumns)
    else:
      point.y -= bow * max(0, 1 - (column - self.frontEdgeR) / bowColumns)
    point = self.form.standOff(point, self.clearance, row < self.data["pinnedRows"])
    return point, point

  def buildBody(self):
    pinnedRows = self.data["pinnedRows"]
    for row in range(self.rows + 1):
      for column in range(self.columns + 1):
        if not any(self.cellExists(cellRow, cellColumn) for cellRow in (row - 1, row) for cellColumn in (column - 1, column)):
          continue
        key = self.canonical(row, column)
        if key in self.index:
          continue
        cut, worn = self.bodyPoint(row, column)
        pin = 1.0 if row < pinnedRows or row in self.beltRows else 0.5 if row == pinnedRows else 0.0
        self.add(key, cut, worn, pin)
    paint = self.data["paint"]
    for row in range(self.rows):
      for column in range(self.columns):
        if not self.cellExists(row, column):
          continue
        self.faces.append([self.index[self.canonical(*place)] for place in ((row, column), (row + 1, column), (row + 1, column + 1), (row, column + 1))])
        self.pieces.append("frontLeft" if column < self.quarter else "back" if column < 3 * self.quarter else "frontRight")
        inStrip = column < self.stripColumns or column >= self.columns - self.stripColumns
        self.paints.append(self.data["front"]["strip"]["paint"] if inStrip else paint)
    if self.stripColumns:
      for row in range(self.rows):
        for column in (self.stripColumns, self.columns - self.stripColumns):
          self.ink(self.canonical(row, column), self.canonical(row + 1, column))

  def ink(self, firstKey, secondKey):
    self.inked.append((self.index[firstKey], self.index[secondKey]))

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
    elbow = form.joint(f"lowerarm01.{side}")[0]
    stem, fraction = sleeves["end"]
    end = form.along([f"{stem}.{side}", fraction])
    lengths = [(elbow - start).length, (end - elbow).length]
    rows = round(sum(lengths) / self.cell)

    def centre(row):
      travelled = sum(lengths) * row / rows
      if travelled <= lengths[0]:
        return start.lerp(elbow, travelled / lengths[0])
      return elbow.lerp(end, (travelled - lengths[0]) / lengths[1])

    centres = [centre(row) for row in range(rows + 1)]
    tangents = [(centres[min(row + 1, rows)] - centres[max(row - 1, 0)]).normalized() for row in range(rows + 1)]
    up = holeCut[0] - start
    up = (up - tangents[0] * up.dot(tangents[0])).normalized()
    across = tangents[0].cross(up)
    frontMiddle = holeCut[self.yokeRows // 2 + 1] - start
    if across.dot(frontMiddle) < 0:
      across = -across
    holeGirth = sum((first - second).length for first, second in zip(holeCut, holeCut[1:] + holeCut[:1]))
    trim = sleeves.get("trim")
    trimRows = max(1, round(trim["width"] / (sum(lengths) / rows))) if trim else 0

    for row in range(1, rows + 1):
      turn = tangents[row - 1].rotation_difference(tangents[row])
      up = turn @ up
      across = turn @ across
      along = row / rows
      girth = sleeves["upperGirth"] + (sleeves["cuffGirth"] - sleeves["upperGirth"]) * along
      blend = min(1, row / (sleeveBlendRows + 1))
      radius = (holeGirth + (girth - holeGirth) * blend) / (2 * math.pi)
      for place in range(count):
        angle = 2 * math.pi * place / count
        round_ = centres[row] + (up * math.cos(angle) + across * math.sin(angle)) * radius
        carried = holeCut[place] + centres[row] - start
        point = form.standOff(carried.lerp(round_, blend), self.clearance)
        self.add(("sleeve", side, row, place), point, point, 0.0)

    def key(row, place):
      return hole[place % count] if row == 0 else ("sleeve", side, row, place % count)

    for row in range(rows):
      for place in range(count):
        self.faces.append([self.index[key(*corner)] for corner in ((row, place), (row, place + 1), (row + 1, place + 1), (row + 1, place))])
        inTrim = row >= rows - trimRows
        self.pieces.append(f"cuff{side}" if inTrim else f"sleeve{side}")
        self.paints.append(trim["paint"] if inTrim else self.data["paint"])
    for place in range(count):
      self.ink(key(0, place), key(0, place + 1))
      if trimRows:
        self.ink(key(rows - trimRows, place), key(rows - trimRows, place + 1))

  def necklineKeys(self):
    seam = self.shoulderColumns
    keys = [self.canonical(0, column) for column in range(self.gap, self.frontEdgeL - seam + 1)]
    keys += [self.canonical(0, column) for column in range(self.backEdgeL + seam + 1, self.backEdgeR - seam + 1)]
    keys += [self.canonical(0, column) for column in range(self.frontEdgeR + seam + 1, self.columns - self.gap + 1)]
    return keys

  def buildCollar(self):
    collar = self.data["collar"]
    neckline = self.necklineKeys()
    rows = max(1, round(collar["height"] / self.cell))
    rise = collar["height"] / rows
    for place, baseKey in enumerate(neckline):
      base = self.index[baseKey]
      for row in range(1, rows + 1):
        point = self.form.standOff(self.cut[base] + Vector((0, 0, rise * row)), collar["clearance"])
        self.add(("collar", row, place), point, point, 1.0, base)

    def key(row, place):
      return neckline[place] if row == 0 else ("collar", row, place)

    for place in range(len(neckline) - 1):
      for row in range(rows):
        self.faces.append([self.index[key(*corner)] for corner in ((row, place), (row, place + 1), (row + 1, place + 1), (row + 1, place))])
        self.pieces.append("collar")
        self.paints.append(collar["paint"])
      self.ink(key(0, place), key(0, place + 1))


def cutCoat(form, rig, data, paintColors, colliders):
  """A loose coat: cut, sewn, put on, and given to the cloth simulation."""
  pattern = CoatCut(form, data)
  garment = garments.garmentObject(rig, data["name"], pattern.cut, pattern.faces, False)
  garment.shape_key_add(name="cut")
  worn = garment.shape_key_add(name="worn")
  for index, point in enumerate(pattern.worn):
    worn.data[index].co = point
  worn.value = 1.0
  weights = [form.surfaceWeights(pattern.worn[index if source is None else source]) for index, source in enumerate(pattern.weightFrom)]
  garments.skin(garment, rig, weights)
  pin = garment.vertex_groups.new(name="pin")
  for index, weight in enumerate(pattern.pins):
    if weight > 0:
      pin.add([index], weight, "REPLACE")
  garments.paintFaces(garment, rig, paintColors, pattern.paints)
  garments.inkEdges(garment, pattern.inked)
  pieceNames = sorted(set(pattern.pieces))
  pieceOfFace = garment.data.attributes.new("piece", "INT", "FACE")
  for index, piece in enumerate(pattern.pieces):
    pieceOfFace.data[index].value = pieceNames.index(piece)
  garment["pieces"] = pieceNames
  cloth.clothe(garment, data["cloth"], colliders)
  garments.thicken(garment, data["thickness"], True)
  return garment
