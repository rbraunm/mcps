"""How each kind of mark becomes shapes."""
import dataclasses
import math
import zlib

import numpy
from scipy.spatial import cKDTree

from artwork.curves import DrawingError
from landscapes import trees
from landscapes.fittedStrokes import strokeShapes
from landscapes.outlines import broken, brushed, curvedThrough, evenly, outwards, torn, wander
from landscapes.recipes import spaced
from landscapes.shapes import Group, ShapeList

towardsLight = numpy.array([0.75, -0.66])


def rgbOf(colour):
  return numpy.array([int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5)])


class Builder:
  """Works out one landscape's shapes. What a mark draws by chance hangs on its own name and seed alone, so a change to
  one mark leaves every other as it was."""

  def __init__(self, landscape, fits, outlinesOf):
    self.landscape, self.shapes, self.fits, self.outlinesFor = landscape, ShapeList(), fits, outlinesOf
    self.washes = []
    self.clipOutlines = []
    left, top, width, height = landscape.frame
    self.middle = numpy.array([left + width / 2, top + height / 2])
    self.eye = self.middle if landscape.eye is None else numpy.array(landscape.eye.at)
    for part in landscape.parts:
      if not part.hidden:
        self.buildPart(part)

  def buildPart(self, part):
    self.part, self.areas, self.areaColours, self.moves, self.clipOf = part, {}, {}, {}, {}
    self.plane = planeOf(part.depth)
    self.shift, self.scale, self.pivot = numpy.array(part.shift), part.scale, numpy.array(part.pivot)
    self.shapes.grade = part.grade
    for mark in part.marks:
      if mark.hidden and mark.kind not in ("area", "fitted", "built"):
        continue
      self.random = numpy.random.default_rng([zlib.crc32(f"{part.id}.{mark.id}".encode()), mark.seed])
      self.mark = mark
      clip = self.clipFor(mark.within)
      group = Group(mark.soft * part.scale, mark.light, mark.opacity, clip if mark.soft else -1, part.id, mark.magnified)
      if group != self.shapes.groups[-1]:
        self.shapes.groups.append(group)
      self.shapes.markNames.append((part.id, mark.id))
      self.shapes.shownBy.append(mark.shownBy)
      self.shapes.setting(marks=len(self.shapes.markNames) - 1, steps=part.on, drifts=part.drift, paperTone=self.landscape.paper, clips=-1 if mark.soft else clip,
        **self.brushOf(mark.brush))
      try:
        rules[mark.kind](self, mark)
      except DrawingError as error:
        raise DrawingError(f"{part.id}.{mark.id}: {error}") from error

  def clipFor(self, name):
    if name is None:
      return -1
    if name not in self.clipOf:
      self.clipOf[name] = len(self.clipOutlines)
      self.clipOutlines.append((self.outlinesOf(name), self.plane, self.part.drift))
    return self.clipOf[name]

  def outlinesOf(self, name):
    if name not in self.areas:
      raise DrawingError(f"{self.part.id} has no area {name} before this mark; it has {', '.join(self.areas) or 'none'}")
    return self.areas[name]

  def brushOf(self, brush):
    return {} if brush is None else {"brushTone": brush.strength, "brushTurns": math.radians(brush.turn), "brushSizes": brush.size}

  def moved(self, points):
    return (points - self.pivot) * self.scale + self.pivot + self.shift

  def nearness(self, places):
    return numpy.maximum(self.plane[0] + places[..., 0] * self.plane[1] + places[..., 1] * self.plane[2], 1e-5)

  def standing(self, places):
    """The plane of depth of things that stand upright at places: all of each as far away as its foot."""
    planes = numpy.zeros((len(places), 3))
    planes[:, 0] = self.nearness(places)
    return planes

  def colour(self, name):
    """How shapes are given a colour of the palette: flat, or by the wash it is."""
    if name not in self.landscape.palette:
      raise DrawingError(f"the palette has no colour {name}; it has {', '.join(self.landscape.palette)}")
    value = self.landscape.palette[name]
    if isinstance(value, str):
      return rgbOf(value), {"washes": -1}
    return numpy.array([rgbOf(colour) for colour in value.rows[0]]).mean(axis=0), {"washes": self.washOf(name)}

  def washOf(self, name):
    """Which of the washes painted with is one of the palette in the light of this part."""
    wanted = name, self.part.grade
    if wanted not in self.washes:
      self.washes.append(wanted)
    return self.washes.index(wanted)

  def colourAt(self, name, places):
    """A colour of the palette for each place."""
    value = self.landscape.palette.get(name)
    if value is None or isinstance(value, str):
      return numpy.broadcast_to(self.colour(name)[0], (len(places), 3)).copy()
    field = numpy.array([[rgbOf(colour) for colour in row] for row in value.rows])
    left, top, right, bottom = value.box
    across = ((places[:, 0] - left) / (right - left) * (field.shape[1] - 1)).clip(0, field.shape[1] - 1.001)
    down = ((places[:, 1] - top) / (bottom - top) * (field.shape[0] - 1)).clip(0, field.shape[0] - 1.001)
    i, j = across.astype(int), down.astype(int)
    across, down = (across - i)[:, None], (down - j)[:, None]
    return ((field[j, i] * (1 - across) + field[j, i + 1] * across) * (1 - down) + (field[j + 1, i] * (1 - across)
      + field[j + 1, i + 1] * across) * down)

  def varied(self, colours, vary, clumps=None):
    """Colours each a little lighter or darker and warmer or colder."""
    count = len(colours)
    tone = self.random.standard_normal(count) if clumps is None else clumps
    return (colours * (1 + vary * tone)[:, None] * (1 + vary * 0.4 * self.random.standard_normal((count, 3)))).clip(0, 1)


def planeOf(depth):
  """Nearness, which is one over depth, as a + b x + c y: it changes evenly over the picture of any plane."""
  if isinstance(depth, (int, float)):
    return numpy.array([1 / depth, 0.0, 0.0])
  places = numpy.array([[x, y] for x, y, _ in depth], float)
  near = numpy.array([1 / away for _, _, away in depth])
  if len(places) == 2:
    way = places[1] - places[0]
    slope = way * (near[1] - near[0]) / (way @ way)
    return numpy.array([near[0] - slope @ places[0], *slope])
  return numpy.linalg.solve(numpy.column_stack([numpy.ones(3), places]), near)


def drawBuilt(builder, mark):
  eye = builder.landscape.eye
  colour, paint = builder.colour(mark.colour)
  builder.areas[mark.id], builder.areaColours[mark.id] = [], mark.colour
  for face in mark.faces:
    corners = numpy.array(spaced(face))
    near = 1 / corners[:, 2]
    points = numpy.array(eye.at) + numpy.stack([corners[:, 0], eye.height - corners[:, 1]], axis=1) * near[:, None]
    # Over the picture of a flat face nearness is a + b x + c y exactly; one seen edge on has no room for more than a.
    flat = numpy.column_stack([numpy.ones(len(points)), points - points[0]])
    plane = numpy.linalg.lstsq(flat, near, rcond=1e-9)[0]
    plane[0] -= plane[1:] @ points[0]
    if mark.edge is not None:
      points = edged(evenly(points, stepFor(mark.edge, 4), True), mark.edge, builder.random)
    builder.areas[mark.id].append(points)
    if not mark.hidden:
      # Each corner twice, so that one behind the camera can be cut to both its edges.
      builder.shapes.add(numpy.repeat(points, 2, axis=0)[None], colour, planesOfDepth=plane, **paint)


def stepFor(edge, plain):
  return plain if edge is None else max(1.5, min(5, edge.size / 4))


def edged(points, edge, random):
  if edge is None:
    return points
  if edge.rule == "torn":
    return torn(points, random, edge.size, edge.turn)
  return (broken if edge.rule == "broken" else brushed)(points, random, edge.size)


def drawArea(builder, mark):
  outlines = []
  for outline in mark.outlines:
    points = builder.moved(curvedThrough(outline, True, mark.curved, stepFor(mark.edge, 4)))
    points = edged(points, mark.edge, builder.random)
    outlines.append(points)
  builder.areas[mark.id], builder.areaColours[mark.id] = outlines, mark.colour
  if mark.hidden:
    return
  colour, paint = builder.colour(mark.colour)
  for points in outlines:
    builder.shapes.add(points[None], colour, planesOfDepth=builder.plane, **paint)


def drawDrawn(builder, mark):
  """The lowest layer's outlines are also the area others may be kept within or stand around."""
  drawn = [(layer.colour, [edged(builder.moved(curvedThrough(outline, True, mark.curved,
    stepFor(layer.edge, 24))), layer.edge, builder.random) for outline in builder.outlinesFor(layer)]) for layer in mark.layers]
  builder.areas[mark.id], builder.areaColours[mark.id] = drawn[0][1], mark.layers[0].colour
  for name, outlines in drawn:
    builder.areas[f"{mark.id}.{name}"] = outlines
  if mark.hidden:
    return
  root = None if mark.root is None else builder.moved(numpy.array(mark.root, float))
  top = min(outline[:, 1].min() for _, outlines in drawn for outline in outlines)
  own = {"planesOfDepth": builder.plane if root is None else builder.standing(root[None])[0], "stirs": mark.stir * builder.scale}
  if root is not None:
    own |= {"roots": root, "swings": math.radians(mark.sway)}
  liftOf = lambda points: None if root is None else (((root[1] - points[:, 1]) / (root[1] - top)).clip(0, 1) ** 1.4)[None]
  builder.moves[mark.id] = own, liftOf
  layers = [(name, outlines, {}) for name, outlines in drawn]
  if mark.halo is not None:
    layers.insert(0, (mark.halo.colour, drawn[0][1], {"clips": -1, "paperTone": 0}))
    ownGroup = builder.shapes.groups[-1]
    builder.shapes.groups.append(Group(mark.halo.reach * builder.scale, True, mark.halo.amount, -1, builder.part.id, mark.magnified))
  for index, (name, outlines, particular) in enumerate(layers):
    if mark.halo is not None and index == 1:
      builder.shapes.groups.append(dataclasses.replace(ownGroup))
    colour, paint = builder.colour(name)
    for outline in outlines:
      builder.shapes.add(outline[None], colour, lifts=liftOf(outline), **own, **paint, **particular)


def strewn(builder, outlines, spacing):
  """Places at chance within outlines, about one to a square of spacing, each some way from the next."""
  found = []
  for outline in outlines:
    low, high = outline.min(axis=0), outline.max(axis=0)
    columns, rows = (numpy.maximum((high - low) / spacing, 1)).astype(int) + 1
    grid = numpy.stack(numpy.meshgrid(numpy.arange(columns), numpy.arange(rows)), axis=-1).reshape(-1, 2)
    places = low + (grid + builder.random.uniform(0.05, 0.95, grid.shape)) * spacing
    found.append(places[inside(outline, places)])
  return numpy.concatenate(found)


def inside(outline, places):
  crossings = numpy.zeros(len(places), bool)
  for one, two in zip(outline, numpy.roll(outline, -1, axis=0)):
    if one[1] == two[1]:
      continue
    between = (one[1] > places[:, 1]) != (two[1] > places[:, 1])
    crossings ^= between & (places[:, 0] < (two[0] - one[0]) * (places[:, 1] - one[1]) / (two[1] - one[1]) + one[0])
  return crossings


def drawStrokes(builder, mark):
  places = strewn(builder, builder.outlinesOf(mark.over), 100 / math.sqrt(mark.density))
  if not len(places):
    return
  random, count = builder.random, len(places)
  size = builder.nearness(places) / builder.nearness(places).max()
  turns = numpy.radians(mark.turn + random.normal(0, mark.spread, count))
  length, breadth = mark.length * random.uniform(0.5, 1.4, count) * size, mark.breadth * random.uniform(0.6, 1.4, count) * size
  share = numpy.linspace(0, 1, 9)
  body = numpy.minimum(numpy.minimum(share * 7, (1 - share) * 4), 1) ** 0.6
  rough = 1 + mark.dry * random.uniform(-1, 0.6, (count, 2, 9))
  along = (share - 0.5) * length[:, None]
  sides = body * breadth[:, None, None] / 2 * rough
  bow = random.normal(0, 0.05, count)[:, None] * length[:, None] * (4 * share * (1 - share))
  x, y = numpy.concatenate([along, along[:, ::-1]], axis=1), numpy.concatenate([bow - sides[:, 0], (bow + sides[:, 1])[:, ::-1]], axis=1)
  points = turned(numpy.stack([x, y], axis=2), turns) + places[:, None]
  names = random.integers(0, len(mark.colours), count)
  colours = numpy.array([builder.colourAt(name, places) for name in mark.colours])[names, numpy.arange(count)]
  far = numpy.argsort(places[:, 1])
  builder.shapes.add(points[far], builder.varied(colours, mark.vary)[far], planesOfDepth=builder.standing(places)[far])


def turned(points, angles):
  cosine, sine = numpy.cos(angles)[:, None], numpy.sin(angles)[:, None]
  return numpy.stack([points[..., 0] * cosine - points[..., 1] * sine, points[..., 0] * sine + points[..., 1] * cosine], axis=-1)


def rootsAlong(builder, points, closed, spacing):
  """Places along a line at an even share of its length, spaced by how near the line is there, and their way outwards."""
  close = evenly(points, 1.5, closed)
  if closed:
    close = numpy.concatenate([close, close[:1]])
  steps = numpy.hypot(*(close[1:] - close[:-1]).T)
  counted = numpy.concatenate([[0], numpy.cumsum(steps / numpy.maximum(spacing * builder.nearness(close[:-1]), 0.35))])
  wanted = numpy.arange(0.5, counted[-1]) + builder.random.uniform(-0.45, 0.45, max(int(counted[-1] + 0.5), 0))
  if not len(wanted):
    return numpy.zeros((0, 2)), numpy.zeros((0, 2))
  wanted.sort()
  places = numpy.stack([numpy.interp(wanted, counted, close[:, axis]) for axis in (0, 1)], axis=1)
  ways = numpy.stack([numpy.interp(wanted, counted, smoothWays[:, axis]) for smoothWays in [outwardSmooth(close, closed)] for axis in
    (0, 1)], axis=1)
  return places, ways


def outwardSmooth(points, closed):
  ways = outwards(points, closed)
  kernel = numpy.ones(9) / 9
  padded = numpy.concatenate([ways[-4:], ways, ways[:4]]) if closed else numpy.pad(ways, ((4, 4), (0, 0)), mode="edge")
  return numpy.stack([numpy.convolve(padded[:, axis], kernel, mode="valid") for axis in (0, 1)], axis=1)


def drawGrass(builder, mark):
  if (mark.along is not None) + (mark.around is not None) + (mark.over is not None) != 1:
    raise DrawingError("grass is rooted along a line, around an area or over one: give one of along, around and over")
  spacing = mark.length * mark.breadth * 0.85 / mark.density
  sets = []
  if mark.along is not None:
    places, _ = rootsAlong(builder, builder.moved(curvedThrough(mark.along, False, True)), False, spacing)
    sets.append((places, numpy.ones(len(places), bool)))
  elif mark.around is not None:
    for outline in builder.outlinesOf(mark.around):
      places, ways = rootsAlong(builder, outline, True, spacing)
      lean = numpy.array([math.cos(math.radians(mark.lean)), math.sin(math.radians(mark.lean))])
      facing = ways @ lean
      sets.append((places[facing > -0.05], numpy.ones(int((facing > -0.05).sum()), bool)))
      if mark.under is not None:
        sets.append((places[facing < 0.05], numpy.zeros(int((facing < 0.05).sum()), bool)))
  else:
    places = numpy.concatenate([strewnFar(builder, outline, mark.length * 1.5 / math.sqrt(mark.density)) for outline in
      builder.outlinesOf(mark.over)])
    many = builder.random.integers(4, 9, len(places))
    spread = numpy.repeat(places, many, axis=0)
    spread[:, 0] += builder.random.normal(0, 1, len(spread)) * mark.length * 0.28 * builder.nearness(spread)
    spread[:, 1] += builder.random.normal(0, 1, len(spread)) * mark.length * 0.04 * builder.nearness(spread)
    sets.append((spread, numpy.ones(len(spread), bool)))
  places, own = (numpy.concatenate(parts) for parts in zip(*sets))
  if not len(places):
    return
  addBlades(builder, mark, places, own)


def addBlades(builder, mark, places, own):
  random, count = builder.random, len(places)
  near = builder.nearness(places)
  # Neighbours in a clump lean and grow alike: chance values on a lattice as wide as a clump, joined smoothly.
  lattice = (places[:, 0] + places[:, 1] * 0.7) / (mark.length * 0.75 * mark.clump * near)
  first = numpy.floor(lattice).astype(int)
  offset = lattice - first
  heights = numpy.random.default_rng([mark.seed, 7]).random(4096)
  middle = 1 - numpy.abs(offset * 2 - 1)
  height = heights[first % 4096]
  lengths = mark.length * near * (0.25 + 0.95 * middle ** 0.8 * (0.35 + 0.65 * height)) * random.uniform(0.75, 1.15, count)
  turns = numpy.radians(mark.lean + (offset - 0.5) * mark.fan * 1.6 + (heights[(first * 3 + 11) % 4096] - 0.5) * mark.fan * 1.5
    + random.normal(0, mark.fan * 0.3, count))
  breadths = numpy.maximum(mark.length * near * mark.breadth, 0.8) * random.uniform(0.7, 1.3, count)
  share = numpy.array([0.0, 0.35, 0.7])
  bend = random.normal(0.16, 0.12, count) * numpy.where(numpy.cos(turns) >= 0, 1, -1)
  # A blade: up one side, the tip, down the other, bowed over by its own weight.
  along = numpy.concatenate([share, [1.0], share[::-1]])
  sides = numpy.concatenate([[-0.5, -0.46, -0.27], [0.0], [0.27, 0.46, 0.5]])
  x = along * lengths[:, None]
  y = sides * breadths[:, None] + bend[:, None] * lengths[:, None] * along ** 2
  points = turned(numpy.stack([x - 0.12 * lengths[:, None], y], axis=2), turns) + places[:, None]
  colours = builder.colourAt(mark.colour, places)
  if mark.under is not None:
    colours[~own] = builder.colourAt(mark.under, places[~own])
  tones = (heights[(first * 5 + 3) % 4096] - 0.5) * 2 + random.normal(0, 0.4, count)
  colours = builder.varied(colours, mark.vary, tones)
  windward = numpy.radians(builder.landscape.wind.towards)
  away = (windward - turns + numpy.pi) % (2 * numpy.pi) - numpy.pi
  order = numpy.argsort(places[:, 1], kind="stable")
  sheens = {} if mark.sheen is None else {"sheens": builder.colourAt(mark.sheen, places)[order], "sheenShare": (0.55 * own + 0.0)[order]}
  builder.shapes.add(points[order], colours[order], lifts=along ** 1.3, planesOfDepth=builder.standing(places)[order],
    roots=places[order], swings=(numpy.clip(away, -1.2, 1.2) * 0.75 / mark.stiff)[order], lags=random.uniform(0, 0.12, count) + 0.05,
    phases=(heights[first % 4096] + random.uniform(0, 0.15, count))[order], **sheens)


def wanderOver(random, across, down):
  """Smooth unevenness over a plane, about -1 to 1, one swell to a unit."""
  lattice = random.uniform(-1, 1, (64, 64))
  i, j = numpy.floor(across).astype(int), numpy.floor(down).astype(int)
  u, v = across - i, down - j
  u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
  held = lambda right, below: lattice[(j + below) & 63, (i + right) & 63]
  return (held(0, 0) * (1 - u) + held(1, 0) * u) * (1 - v) + (held(0, 1) * (1 - u) + held(1, 1) * u) * v


bladeShare = numpy.array([0, 0.22, 0.5, 0.78, 1.0, 0.78, 0.5, 0.22, 0])
bladeSide = numpy.array([-0.35, -0.5, -0.42, -0.2, 0, 0.16, 0.36, 0.5, 0.35])


def drawSward(builder, mark):
  random, perBundle = builder.random, 6
  feet = numpy.concatenate([strewnFar(builder, outline, mark.length * 0.42 / math.sqrt(mark.density)) for outline in
    builder.outlinesOf(mark.over)])
  feet = feet[numpy.argsort(feet[:, 1], kind="stable")]
  near = builder.nearness(feet)
  # A mass lies along the wind and is drawn out by it; both ways it shrinks with distance.
  along, away = (feet[:, 0] - builder.middle[0]) / near / mark.patch, numpy.log(near) / 0.16
  swell = wanderOver(random, along + away * 0.35, away) + 0.45 * wanderOver(random, along * 2.7 + away, away * 2.1)
  isLit = swell > numpy.quantile(swell, 1 - mark.lit)
  tall = mark.length * near * random.uniform(0.7, 1.2, len(feet))
  spread = (numpy.arange(perBundle) + 0.5) / perBundle * 2 - 1
  foot, blade = numpy.repeat(numpy.arange(len(feet)), perBundle), numpy.tile(spread, len(feet))
  count = len(foot)
  lengths = tall[foot] * (1 - 0.42 * numpy.abs(blade + 0.15) ** 1.3) * random.uniform(0.72, 1.12, count)
  turns = numpy.radians(mark.lean - blade * mark.fan + random.normal(0, 4, count))
  places = feet[foot] + numpy.stack([blade * tall[foot] * 0.22, random.uniform(-0.02, 0.05, count) * tall[foot]], axis=1)
  bow, broad = random.uniform(0.1, 0.34, count)[:, None], mark.breadth * random.uniform(0.75, 1.25, count)[:, None]
  points = turned(numpy.stack([numpy.broadcast_to(bladeShare, (count, 9)), bow * bladeShare ** 2 + bladeSide * broad], axis=2)
    * lengths[:, None, None], turns) + places[:, None]
  colours = numpy.where(isLit[foot, None], builder.colourAt(mark.colour, places), builder.colourAt(mark.dark, places))
  if mark.tip is not None:
    tips = (random.random(len(feet)) < mark.tips)[foot] & isLit[foot] & (numpy.arange(count) % perBundle == 3)
    colours[tips] = builder.colourAt(mark.tip, places)[tips]
  windward = numpy.radians(builder.landscape.wind.towards)
  turning = (windward - turns + numpy.pi) % (2 * numpy.pi) - numpy.pi
  builder.shapes.add(points, builder.varied(colours, mark.vary, random.standard_normal(len(feet))[foot]), lifts=bladeShare ** 1.3,
    planesOfDepth=builder.standing(places), roots=places, swings=numpy.clip(turning, -1.2, 1.2) * 0.6 / mark.stiff,
    lags=random.uniform(0.05, 0.17, count), phases=(random.random(len(feet))[foot] + random.uniform(0, 0.12, count)))


leafSide = numpy.array([[0, 0], [0.1, 0.13], [0.24, 0.27], [0.42, 0.32], [0.6, 0.27], [0.78, 0.15], [0.9, 0.06], [1.0, 0.0]])
leafOutline = numpy.concatenate([leafSide, leafSide[-2:0:-1] * [1, -1]])
petalOutline = numpy.array([[0.04, -0.05], [0.2, -0.17], [0.48, -0.36], [0.78, -0.37], [0.97, -0.22], [0.99, -0.07], [0.93, 0.01], [1.0, 0.1],
  [0.95, 0.25], [0.76, 0.37], [0.46, 0.34], [0.2, 0.17], [0.04, 0.05]])


def leaves(random, places, turns, sizes, broad=1.0):
  """Pointed leaves, each bent to a side and seen a little from its own side."""
  count = len(places)
  points = numpy.repeat(leafOutline[None], count, axis=0)
  upper = points[..., 1] > 0
  points[..., 1] *= numpy.where(upper, random.uniform(0.7, 1.2, count)[:, None], random.uniform(0.45, 1.1, count)[:, None]) * broad
  points[..., 1] += random.normal(0, 0.24, count)[:, None] * points[..., 0] ** 2
  points *= sizes[:, None, None]
  return turned(points, turns) + places[:, None], numpy.repeat(leafOutline[None, :, 0], count, axis=0)


class Shrub:
  """What the parts of one bush share: how high each stands on it, and how it sways."""

  def __init__(self, builder, mark):
    self.builder, self.mark, self.random = builder, mark, builder.random
    self.outline = builder.moved(curvedThrough(mark.outline, True, True))
    self.root, self.leaf = builder.moved(numpy.array(mark.root)), mark.leaf * builder.scale
    self.tall = self.root[1] - self.outline[:, 1].min()
    if self.tall <= 0:
      raise DrawingError("a bush stands above its root")
    low, high = self.outline.min(axis=0), self.outline.max(axis=0)
    self.middle, self.half = (low + high) / 2, (high - low) / 2
    self.sway = {"roots": self.root, "swings": 0.16 / mark.stiff, "planesOfDepth": builder.standing(self.root[None])[0]}

  def lift(self, places):
    return ((self.root[1] - places[..., 1]) / self.tall).clip(0, 1.3) ** 1.4

  def add(self, points, colours, **values):
    self.builder.shapes.add(points, colours, lifts=self.lift(points), **self.sway, **values)

  def addLeaves(self, places, turns, sizes, colours, broad=1.0, flutter=0.3):
    points, along = leaves(self.random, places, turns, sizes, broad)
    count = len(places)
    self.builder.shapes.add(points, colours, lifts=numpy.repeat(self.lift(places)[:, None], points.shape[1], axis=1),
      leafLifts=along, leafRoots=places, leafSwings=self.random.uniform(0.5, 1, count) * flutter / self.mark.stiff,
      phases=self.random.random(count), **self.sway)

  def shining(self, places):
    """How far a place of the bush is turned to the light, from about -1 to 1."""
    return ((places - self.middle) / self.half) @ towardsLight


def drawBush(builder, mark):
  bush = Shrub(builder, mark)
  random, leaf = builder.random, bush.leaf
  core = bush.outline - outwards(bush.outline) * leaf * 0.45
  colour, paint = builder.colour(mark.dark)
  bush.add(brushed(core, random, leaf * 0.45)[None], colour, **paint)
  dark = lambda places: builder.colourAt(mark.dark, places)
  if mark.twigs:
    addTwigs(bush, dark)
  addSprigs(bush, dark)
  hidden = strewn(builder, [core], leaf * 0.8)
  hidden = hidden[random.random(len(hidden)) < 0.75]
  addClusters(bush, hidden, dark(hidden) * 0.66 + builder.colourAt(mark.lit, hidden) * 0.34, 0.9)
  # Lit leaves come in patches, more of them where the light falls.
  nodes = strewn(builder, [core], leaf * 1.15)
  patch = numpy.sin(nodes[:, 0] / leaf * 0.8 + mark.seed) * numpy.cos(nodes[:, 1] / leaf * 0.9 + mark.seed * 2)
  chosen = numpy.argsort(-(bush.shining(nodes) * 0.55 + patch * 0.35 + random.normal(0, 0.35, len(nodes))))[:round(len(nodes) * mark.litShare)]
  nodes = nodes[chosen][numpy.argsort(nodes[chosen, 1])]
  addClusters(bush, nodes, builder.colourAt(mark.lit, nodes) * (0.94 + 0.1 * bush.shining(nodes))[:, None], 1.0)
  if mark.flowers or mark.buds:
    if mark.petal is None or mark.heart is None:
      raise DrawingError("a bush with flowers names the colours of petal and heart")
    addFlowers(bush)


def addTwigs(bush, dark):
  """Long thin twigs that reach out of a bush, a few small leaves along each and a bud at the end."""
  random, mark, leaf = bush.random, bush.mark, bush.leaf
  heads, ways = rootsAlong(bush.builder, bush.outline, True, leaf / bush.builder.nearness(bush.root))
  chosen = numpy.flatnonzero(ways[:, 1] < 0.15)
  chosen = chosen[random.permutation(len(chosen))[:mark.twigs]]
  count = len(chosen)
  turns = numpy.arctan2(ways[chosen, 1] - 0.8, ways[chosen, 0]) + random.normal(0, 0.3, count)
  length, bow = leaf * random.uniform(2.4, 4.6, count), random.normal(0, 0.16, count)
  share = numpy.linspace(0, 1, 7)
  line = turned(numpy.stack([share * length[:, None], bow[:, None] * length[:, None] * share ** 2], axis=2), turns) + (heads[chosen]
    - ways[chosen] * leaf)[:, None]
  way = line[:, 1:] - line[:, :-1]
  way = numpy.concatenate([way, way[:, -1:]], axis=1)
  side = numpy.stack([-way[..., 1], way[..., 0]], axis=2) / numpy.hypot(way[..., 0], way[..., 1])[..., None]
  thick = leaf * 0.05 * (1.2 - share)[None, :, None]
  bush.add(numpy.concatenate([line - side * thick, (line + side * thick)[:, ::-1]], axis=1), dark(heads[chosen]))
  along = numpy.arctan2(way[..., 1], way[..., 0])
  for place in (3, 4, 5):
    for hand in (-1, 1):
      some = random.random(count) < 0.75
      bush.addLeaves(line[some, place], (along[:, place] + hand * random.uniform(0.5, 1.0, count))[some], leaf * random.uniform(0.4, 0.8,
        some.sum()), dark(line[some, place]))
  if mark.petal is None:
    return
  addBlossoms(bush, line[:, -1], leaf * random.uniform(0.2, 0.3, count), 3)


def addSprigs(bush, dark):
  """The rim of a bush: twigs that grow out and up from it, each with leaves on both sides and one at its end."""
  random, leaf = bush.random, bush.leaf
  heads, ways = rootsAlong(bush.builder, bush.outline, True, leaf * 1.2 / bush.builder.nearness(bush.root))
  keep = (ways[:, 1] < 0.5) & (random.random(len(heads)) < 0.88)
  heads, ways = heads[keep], ways[keep]
  count = len(heads)
  grown = ways + [0, -0.55]
  grown /= numpy.hypot(*grown.T)[:, None]
  turns = numpy.arctan2(grown[:, 1], grown[:, 0]) + random.normal(0, 0.3, count)
  grown = numpy.stack([numpy.cos(turns), numpy.sin(turns)], axis=1)
  feet, reach = heads - ways * leaf * 0.7, leaf * random.uniform(0.35, 1.0, count) * random.choice([0.8, 1.2, 1.8], count)
  tips = feet + grown * reach[:, None]
  side = numpy.stack([-grown[:, 1], grown[:, 0]], axis=1) * leaf * 0.035
  bush.add(numpy.stack([feet - side * 1.5, tips - side, tips + side, feet + side * 1.5], axis=1), dark(feet))
  for share, spread, size in ((1.0, 0.0, 1.0), (0.93, 0.95, 0.85), (0.93, -0.95, 0.85), (0.5, 0.8, 0.95), (0.5, -0.8, 0.95)):
    some = random.random(count) < 0.93
    places = (feet + grown * (reach * share)[:, None])[some]
    bush.addLeaves(places, (turns + spread + random.normal(0, 0.2, count))[some], leaf * size * random.uniform(0.7, 1.2, some.sum()), dark(places))


def addClusters(bush, nodes, colours, size):
  """Leaves that hang about nodes as a hand of them does: the outer ones long, the ones towards the eye foreshortened."""
  random, leaf = bush.random, bush.leaf
  for turn, long, broad in ((-25, 0.85, 0.9), (205, 0.85, 0.9), (30, 1.0, 1.0), (150, 1.0, 1.0), (75, 0.85, 1.25), (108, 0.8, 1.25)):
    some = random.random(len(nodes)) < 0.72
    count = int(some.sum())
    turns = numpy.radians(turn + random.normal(0, 14, count))
    bush.addLeaves(nodes[some], turns, leaf * size * long * random.uniform(0.75, 1.15, count),
      bush.builder.varied(colours[some], 0.06), broad)


def addFlowers(bush):
  random, mark, builder = bush.random, bush.mark, bush.builder
  flowers = numpy.array(mark.flowers, float).reshape(-1, 3)
  places, sizes = builder.moved(flowers[:, :2]), flowers[:, 2] * builder.scale / 2
  addBlossoms(bush, places, sizes, 5)
  if mark.buds:
    rim, ways = rootsAlong(builder, bush.outline, True, bush.leaf / builder.nearness(bush.root))
    picked = rim[ways[:, 1] < 0.2]
    picked = picked[random.permutation(len(picked))[:mark.buds]]
    addBlossoms(bush, picked, bush.leaf * random.uniform(0.2, 0.32, len(picked)), 3)


def addBlossoms(bush, places, sizes, petals):
  random, mark, builder, count = bush.random, bush.mark, bush.builder, len(places)
  petal, heart = builder.colourAt(mark.petal, places), builder.colourAt(mark.heart, places)
  turns, flat, tilt = random.uniform(0, 2 * numpy.pi, count), random.uniform(0.74, 0.98, count), random.uniform(-0.7, 0.7, count)
  lifts, phases = bush.lift(places), random.random(count)

  def lay(points, colours, own):
    points = turned(points, turns)
    points[..., 1] *= flat[:, None]
    builder.shapes.add(turned(points * sizes[:, None, None], tilt) + places[:, None], colours, lifts=numpy.repeat(lifts[:, None],
      points.shape[1], axis=1), leafLifts=numpy.ones(points.shape[1]), leafRoots=places + [0, 2] * sizes[:, None],
      leafSwings=numpy.full(count, 0.12 / mark.stiff), phases=phases, **bush.sway)
  for index in range(petals):
    angle = numpy.full(count, index * 2 * numpy.pi / 5) + random.normal(0, 0.05, count)
    points = petalOutline[None] * numpy.stack([random.uniform(0.92, 1.06, count), random.uniform(0.94, 1.08, count)], axis=1)[:, None]
    tone = builder.varied(petal, 0.045)
    lay(turned(points, angle), tone, index)
    lay(turned(points * [0.55, 0.42], angle), tone * [0.97, 0.8, 0.86], index)
  if petals < 5:
    return
  ring = numpy.arange(14)
  jag = 0.17 + 0.075 * (ring % 2) + random.uniform(-0.02, 0.03, (count, 14))
  lay(numpy.stack([numpy.cos(ring / 7 * numpy.pi) * jag, numpy.sin(ring / 7 * numpy.pi) * jag], axis=2), heart, 0)
  dot = numpy.stack([numpy.cos(numpy.arange(6) / 3 * numpy.pi), numpy.sin(numpy.arange(6) / 3 * numpy.pi)], axis=1) * 0.045
  for angle in (0.3, 1.7, 2.9, 4.1, 5.4):
    lay(numpy.repeat((dot + 0.11 * numpy.array([math.cos(angle), math.sin(angle)]))[None], count, axis=0), heart * [0.86, 0.55, 0.25], 0)


def drawStone(builder, mark):
  """A boulder: its outline, a shaded side parted from the lit one by a broken ridge, planes turned half away, and cracks."""
  random, scale = builder.random, builder.scale
  at = builder.moved(numpy.array(mark.at))
  size = numpy.array([mark.width / 2, mark.height]) * scale
  angles = numpy.linspace(numpy.pi, 2 * numpy.pi, 10) + numpy.concatenate([[0], random.normal(0, 0.09, 8), [0]])
  bulk = 1 + numpy.concatenate([[0], random.normal(0, 0.06, 8), [0]])
  crown = numpy.stack([numpy.sign(numpy.cos(angles)) * numpy.abs(numpy.cos(angles)) ** 0.85 * bulk, numpy.sin(angles) * bulk
    / 1.02], axis=1)
  foot = numpy.array([[0.6, 0.035], [0.1, 0.02], [-0.5, 0.04]])
  plane = {"planesOfDepth": builder.standing(at[None])[0]}
  laid = lambda points: numpy.asarray(points) * size + at
  outline = laid(numpy.concatenate([crown, foot]))
  builder.areas[mark.id], builder.areaColours[mark.id] = [outline], mark.lit
  (lit, litPaint), (shade, shadePaint), (crack, crackPaint) = (builder.colour(name) for name in (mark.lit, mark.shade, mark.crack))
  builder.shapes.add(outline[None], lit, **plane, **litPaint)
  index = 3 + round(mark.ridge * 3)
  top = crown[index]
  half = lit * 0.8 + shade * 0.2
  corner = min(index + 2, 8)
  turnedAway = numpy.concatenate([crown[corner:], [[0.62, 0.02], [0.5, -0.2]], [crown[corner] * [0.82, 0.62]]])
  builder.shapes.add(laid(turnedAway)[None], half, **plane)
  ridge = top + numpy.array([[-0.04, 0.16], [0.09, 0.27], [-0.02, 0.5], [-0.16, 0.72]]) + random.normal(0, 0.025, (4, 2))
  shaded = numpy.concatenate([crown[:index + 1], ridge, [[ridge[-1][0] - 0.02, 0.03]], foot[2:]])
  builder.shapes.add(laid(shaded)[None], shade, **plane, **shadePaint)
  lines = []
  for start, way in ((ridge[1], [0.3, 0.05]), (ridge[2], [0.36, 0.12]), (top * [1, 0.93], [0.42, 0.16]), (ridge[1], [-0.4, 0.16]),
      (ridge[2], [-0.3, 0.2]), (crown[index - 2] * 0.9, [0.18, 0.3])):
    way = numpy.array(way) * random.uniform(0.6, 1.2)
    middle = start + way * 0.45 + [0, random.uniform(-0.05, 0.05)]
    thick = random.uniform(0.012, 0.05)
    lines.append(laid([start, middle - [0, thick], start + way, middle + [0, thick]]))
  builder.shapes.add(numpy.array(lines), numpy.array([shade] * 3 + [crack] * 3), **plane)


def drawCrowns(builder, mark):
  if (mark.along is not None) + (mark.around is not None) + (mark.over is not None) != 1:
    raise DrawingError("crowns stand along a line, around an area or over one: give one of along, around and over")
  spacing = mark.height * 0.42 / mark.density
  if mark.along is not None:
    places, _ = rootsAlong(builder, builder.moved(curvedThrough(mark.along, False, True)), False, spacing)
  elif mark.around is not None:
    found = [rootsAlong(builder, outline, True, spacing) for outline in builder.outlinesOf(mark.around)]
    places = numpy.concatenate([places[ways[:, 1] > 0.25] for places, ways in found])
    places[:, 1] += mark.height * builder.nearness(places) * 0.5
  else:
    places = numpy.concatenate([strewnFar(builder, outline, spacing * 1.6) for outline in builder.outlinesOf(mark.over)])
  if not len(places):
    return
  places = places[numpy.argsort(places[:, 1])]
  random, count = builder.random, len(places)
  near = builder.nearness(places)
  heights = mark.height * near * random.uniform(0.6, 1.25, count) * (1 + 0.35 * numpy.sin(places[:, 0] / (mark.height * near * 4) + mark.seed))
  conifer = random.random(count) < mark.conifers
  colours = builder.varied(builder.colourAt(mark.colour, places), mark.vary)
  planes, drop = builder.standing(places), mark.drop * near
  lit = None if mark.lit is None else builder.varied(builder.colourAt(mark.lit, places), mark.vary)
  steps = numpy.linspace(numpy.pi, 2 * numpy.pi, 15)
  bump = 1 + 0.13 * numpy.cos(steps[None] * random.integers(5, 9, count)[:, None] + random.uniform(0, 6, count)[:, None])
  broad = random.uniform(0.5, 0.85, count)[:, None]
  domes = numpy.stack([numpy.cos(steps) * bump * broad, numpy.sin(steps) * bump * 0.85], axis=2)
  domes = numpy.concatenate([domes, domes[:, -1:] * [1, 0], domes[:, :1] * [1, 0]], axis=1)
  share = numpy.repeat(numpy.linspace(1, 0.06, 6), 2)[:-1]
  side = numpy.stack([share * 0.3 * numpy.where(numpy.arange(11) % 2, 0.62, 1.0), numpy.repeat(numpy.linspace(0, -0.93, 6), 2)[1:]], axis=1)
  spire = numpy.concatenate([[[0.3, 0.0]], side, [[0, -1.12]], (side * [-1, 1])[::-1], [[-0.3, 0.0]]]) * 1.35
  spires = spire[None] * (1 + random.normal(0, 0.05, (count, len(spire), 1)))
  far = numpy.arange(count)
  # Rows from the far ones to the near ones, so that every tree stands before those behind it.
  for row in numpy.array_split(far, max(1, count // 60)):
    for shapes, those, feet in ((domes, row[~conifer[row]], [-2, -1]), (spires, row[conifer[row]], [0, -1])):
      if len(those):
        points = shapes[those] * heights[those, None, None]
        points[:, feet, 1] = drop[those, None]
        builder.shapes.add(points + places[those, None], colours[those], planesOfDepth=planes[those])
        if lit is not None:
          caps = shapes[those] * [0.72, 0.6] + [0.14, -0.3] if feet[0] < 0 else shapes[those] * [0.5, 0.82] + [0.09, -0.28]
          builder.shapes.add(caps * heights[those, None, None] + places[those, None], lit[those], planesOfDepth=planes[those])


def strewnFar(builder, outline, spacing):
  """Places strewn within an outline of the ground, as close as they come to look by how far away they are."""
  low, high = outline.min(axis=0), outline.max(axis=0)
  made, y = [], low[1]
  while y < high[1]:
    near = float(builder.nearness(numpy.array([(low[0] + high[0]) / 2, y])))
    apart = max(spacing * near, 2.0)
    x = numpy.arange(low[0], high[0], apart)
    made.append(numpy.stack([x + builder.random.uniform(-0.45, 0.45, len(x)) * apart, y + builder.random.uniform(-0.3, 0.3, len(x)) * apart], axis=1))
    y += apart * 0.55
  places = numpy.concatenate(made)
  return places[inside(outline, places)]


def drawLine(builder, mark):
  random = builder.random
  colour, paint = builder.colour(mark.colour)
  if mark.on is not None and mark.on not in builder.moves:
    raise DrawingError(f"{builder.part.id}.{mark.id} is on {mark.on}, which is no drawn thing")
  own, liftOf = builder.moves.get(mark.on, ({"planesOfDepth": builder.plane}, lambda points: None))
  for outline in mark.along:
    points = builder.moved(curvedThrough(outline, False, mark.curved, max(3.0, mark.width)))
    if len(points) < 3:
      points = evenly(points, numpy.hypot(*(points[-1] - points[0])) / 6, False)
    share = numpy.linspace(0, 1, len(points))
    ends = 1 - mark.taper * numpy.abs(share * 2 - 1) ** 3
    half = mark.width * builder.scale / 2 * ends * (1 + mark.uneven * 0.5 * wander(random, len(points), 2.5, False))
    side = outwards(points, False)
    drift = side * (wander(random, len(points), 4, False) * mark.uneven * mark.width * builder.scale * 0.25)[:, None]
    stroke = numpy.concatenate([points + drift - side * half[:, None], (points + drift + side * half[:, None])[::-1]])
    builder.shapes.add(stroke[None], colour, lifts=liftOf(stroke), **own, **paint)


def drawTree(builder, mark):
  foot = builder.moved(numpy.array(mark.at, float))
  addTree(builder, mark, foot, mark.height * builder.scale, mark.breadth * builder.scale, mark.lean, builder.standing(foot[None])[0])


def addTree(builder, mark, foot, height, breadth, lean, plane):
  random = builder.random
  tree = trees.Tree(random, foot, height, breadth, lean, mark.spread, mark.generations, mark.boughs, mark.clear, mark.droop)
  bark = builder.colourAt(mark.bark, foot[None])[0]
  lit = None if mark.lit is None else builder.colourAt(mark.lit, foot[None])[0]
  sway = {"roots": foot, "swings": 0.035 / mark.stiff, "planesOfDepth": plane, "phases": float(random.random())}
  lift = lambda points: ((foot[1] - points[..., 1]) / height).clip(0, 1.2) ** 1.6
  if breadth > 40 * (height / 1400) and mark.generations > 1:
    flare = trees.roots(random, foot, breadth, 6)
    builder.shapes.add(trees.limbs(flare, numpy.full(6, breadth * 0.42), 0.1), bark * 0.92, **sway)
  for order, (lines, breadths, tip) in reversed(list(enumerate(tree.orders))):
    points = trees.limbs(lines, breadths, tip)
    if order == 0 and breadth > 24:
      points = trees.rugged(random, points, breadth * 0.05)
    tone = bark if lit is None or order < 2 else bark * 0.75 + lit * 0.25
    own = {**sway, "leafRoots": lines[:, 0], "leafSwings": random.uniform(0.3, 1, len(lines)) * 0.03 * order / mark.stiff,
      "phases": random.random(len(lines))}
    along = numpy.concatenate([numpy.linspace(0, 1, trees.spots), numpy.linspace(1, 0, trees.spots)])
    builder.shapes.add(points, builder.varied(numpy.repeat(tone[None], len(lines), axis=0), 0.05), lifts=lift(points), leafLifts=along, **own)
    if lit is not None and order < 3:
      strips = trees.litSides(lines, breadths, tip, towardsLight, mark.litShare)
      builder.shapes.add(strips, builder.varied(numpy.repeat(lit[None], len(lines), axis=0), 0.05), lifts=lift(strips), leafLifts=along, **own)
  trunk, breadths, tip = tree.orders[0]
  if breadth > 24:
    for name, count, lighter in ((mark.fleck, 46, 1.0), (mark.lit, 26, 0.9)):
      if name is not None:
        shapes, across = trees.flecks(random, trunk[0], breadth, tip, count, breadth * 0.55)
        builder.shapes.add(shapes, builder.varied(numpy.repeat(builder.colourAt(name, foot[None]) * lighter, count, axis=0), 0.08), lifts=lift(shapes), **sway)
  if mark.leaf is not None:
    addFoliage(builder, mark, tree, lift, sway)


def addFoliage(builder, mark, tree, lift, sway):
  """Leaves about the ends of the last twigs, lighter towards the light."""
  random = builder.random
  lines = tree.orders[-1][0]
  many = 5
  places = numpy.repeat(lines[:, -2:].reshape(-1, 2), many, axis=0)
  size = mark.leafSize * builder.scale
  places = places + random.normal(0, size * 1.3, places.shape)
  low, high = places.min(axis=0), places.max(axis=0)
  shining = ((places - (low + high) / 2) / numpy.maximum((high - low) / 2, 1)) @ towardsLight
  colours = builder.varied(builder.colourAt(mark.leaf, places) * (1 + 0.22 * shining)[:, None], 0.09)
  order = numpy.argsort(shining + random.normal(0, 0.3, len(places)))
  places, colours = places[order], colours[order]
  points, along = leaves(random, places, random.uniform(0, 2 * numpy.pi, len(places)), size * random.uniform(0.7, 1.4, len(places)), 1.1)
  builder.shapes.add(points, colours, lifts=numpy.repeat(lift(places)[:, None], points.shape[1], axis=1), leafLifts=along,
    **{**sway, "leafRoots": places, "leafSwings": random.uniform(0.2, 0.5, len(places)) / mark.stiff, "phases": random.random(len(places))})


def drawTrees(builder, mark):
  random = builder.random
  line = builder.moved(curvedThrough(mark.along, False, True))
  steps = numpy.concatenate([[0], numpy.cumsum(numpy.hypot(*(line[1:] - line[:-1]).T))])
  at = (numpy.arange(mark.count) + random.uniform(0.1, 0.9, mark.count)) / mark.count * steps[-1]
  feet = numpy.stack([numpy.interp(at, steps, line[:, axis]) for axis in (0, 1)], axis=1)
  feet[:, 1] += random.normal(0, mark.height * 0.012, mark.count) * builder.nearness(feet)
  feet = feet[numpy.argsort(feet[:, 1])]
  near = builder.nearness(feet)
  grownBy = near * (1 + mark.vary * random.uniform(-1, 1, mark.count))
  for foot, size, plane, isFir in zip(feet, grownBy, builder.standing(feet), random.random(mark.count) < mark.firs):
    height, breadth = mark.height * size, mark.breadth * size * random.uniform(0.75, 1.3)
    if isFir:
      addFir(builder, foot, height, height * 0.42, mark.bark, mark.lit, mark.stiff, plane)
    else:
      addTree(builder, mark, foot, height, breadth, mark.lean + random.normal(0, 3.5), plane)


def drawFir(builder, mark):
  foot = builder.moved(numpy.array(mark.at, float))
  addFir(builder, foot, mark.height * builder.scale, mark.breadth * builder.scale, mark.colour, mark.lit, mark.stiff,
    builder.standing(foot[None])[0])


def addFir(builder, foot, height, breadth, colour, lit, stiff, plane):
  random = builder.random
  tone = builder.colourAt(colour, foot[None])[0]
  sway = {"roots": foot, "swings": 0.03 / stiff, "planesOfDepth": plane, "phases": float(random.random())}
  lift = lambda points: ((foot[1] - points[..., 1]) / height).clip(0, 1.2) ** 1.6
  stem = numpy.array([[-0.016, 0], [-0.008, -0.6], [0.008, -0.6], [0.016, 0]]) * height + foot
  builder.shapes.add(stem[None], tone * 0.7, lifts=lift(stem)[None], **sway)
  boughs = trees.firBoughs(random, foot, height, breadth)
  builder.shapes.add(boughs, builder.varied(numpy.repeat(tone[None], len(boughs), axis=0), 0.06), lifts=lift(boughs), **sway)
  if lit is not None:
    tops = foot + (boughs - foot) * [0.86, 1] + [0, -height * 0.012]
    tops = tops[1::2] * 0.45 + tops[1::2].mean(axis=1, keepdims=True) * 0.55 + [breadth * 0.05, 0]
    builder.shapes.add(tops, builder.varied(numpy.repeat(builder.colourAt(lit, foot[None]), len(tops), axis=0), 0.08), lifts=lift(tops), **sway)


def drawMasonry(builder, mark):
  """Stones laid row by row: each fills its place but for the joint, its corners knocked off by chance."""
  random, places, sizes = builder.random, [], []
  for outline in builder.outlinesOf(mark.over):
    low, high = outline.min(axis=0), outline.max(axis=0)
    y = low[1]
    while y < high[1]:
      x = low[0] - random.random() * mark.size
      near = builder.nearness(numpy.array([low[0], y])[None])[0]
      tall = max(mark.size * mark.flat * near * random.uniform(1 - mark.uneven * 0.5, 1 + mark.uneven * 0.5), 1.5)
      row = []
      while x < high[0]:
        near = builder.nearness(numpy.array([[x, y]]))[0]
        wide = max(mark.size * near * random.uniform(1 - mark.uneven, 1 + mark.uneven), 2.0)
        row.append((x + wide / 2, y + tall / 2, wide, tall))
        x += wide
      row = numpy.array(row)
      row = row[inside(outline, row[:, :2])]
      places.append(row[:, :2])
      sizes.append(row[:, 2:])
      y += tall
  places, sizes = numpy.concatenate(places), numpy.concatenate(sizes)
  count = len(places)
  if not count:
    return
  corner = numpy.array([[-1, -0.35], [-0.72, -0.92], [0.05, -1], [0.74, -0.9], [1, -0.3], [0.96, 0.45], [0.66, 0.95], [-0.1, 1], [-0.75, 0.92], [-1, 0.4]])
  shape = corner * (1 + random.normal(0, 0.12 * (0.4 + mark.uneven), (count, 10, 2))) * (1 - mark.joint)
  points = shape * sizes[:, None] / 2 + places[:, None]
  planes = numpy.repeat(builder.plane[None], count, axis=0)
  tones = random.standard_normal(count)
  base = builder.colourAt(mark.stone, places)
  builder.shapes.add(points, builder.varied(base if mark.shade is None else builder.colourAt(mark.shade, places), mark.vary, tones), planesOfDepth=planes)
  if mark.shade is not None:
    upper = (shape * [0.94, 0.8] + [0.03, -0.13]) * sizes[:, None] / 2 + places[:, None]
    builder.shapes.add(upper, builder.varied(base, mark.vary, tones), planesOfDepth=planes)
  if mark.lit is not None:
    some = random.random(count) < 0.8
    cap = numpy.array([[-0.8, -0.55], [-0.6, -0.86], [0.05, -0.93], [0.7, -0.84], [0.93, -0.3], [0.75, -0.02], [0.45, -0.42], [-0.1, -0.38], [-0.45, -0.6]])
    caps = cap * (1 + random.normal(0, 0.12, (count, 9, 2))) * (1 - mark.joint) * sizes[:, None] / 2 + places[:, None]
    builder.shapes.add(caps[some], builder.varied(builder.colourAt(mark.lit, places), mark.vary, tones)[some], planesOfDepth=planes[some])


def drawRim(builder, mark):
  """Strips along the runs of each outline that face the light, thin at both ends."""
  light = numpy.array([math.cos(math.radians(mark.turn)), math.sin(math.radians(mark.turn))])
  colour, paint = builder.colour(mark.colour)
  width = mark.width * builder.scale
  # It moves as the thing does whose edge it is.
  own, liftOf = builder.moves.get(mark.of.partition(".")[0], ({"planesOfDepth": builder.plane}, lambda points: None))
  for outline in builder.outlinesOf(mark.of):
    line = evenly(outline, max(1.0, width * 0.5), True)
    if len(line) < 8:
      continue
    facing = (outwardSmooth(line, True) @ light - 0.12).clip(0, 1) ** 0.6
    # Where an outline runs in to a hole and back there is no edge.
    beside = cKDTree(line).query_pairs(0.3, output_type="ndarray")
    apart = numpy.abs(beside[:, 0] - beside[:, 1])
    facing[beside[numpy.minimum(apart, len(line) - apart) > 3].ravel()] = 0
    begin = int(facing.argmin())
    line, facing = numpy.roll(line, -begin, axis=0), numpy.roll(facing, -begin)
    ways = outwardSmooth(line, True)
    ends = numpy.flatnonzero(numpy.diff(numpy.concatenate([[0], facing > 0, [0]]).astype(int)))
    for first, last in zip(ends[::2], ends[1::2]):
      if last - first < 4 or (last - first) * width * 0.5 < mark.least:
        continue
      share = numpy.linspace(0, 1, last - first)
      deep = facing[first:last] * width * numpy.minimum(numpy.minimum(share, 1 - share) * 5, 1)
      outer = line[first:last]
      points = numpy.concatenate([outer, (outer - ways[first:last] * deep[:, None])[::-1]])
      builder.shapes.add(points[None], colour, lifts=liftOf(points), **own, **paint)


def drawLitter(builder, mark):
  random = builder.random
  places = numpy.concatenate([strewnFar(builder, outline, 10 * mark.size / math.sqrt(mark.density) / 3) for outline in builder.outlinesOf(mark.over)])
  places = places[numpy.argsort(places[:, 1])]
  count = len(places)
  near = builder.nearness(places)
  points, _ = leaves(random, numpy.zeros((count, 2)), random.uniform(0, 2 * numpy.pi, count), mark.size * near * random.uniform(0.6, 1.4, count), 1.5)
  points = points * [1, mark.flat] + places[:, None]
  names = random.integers(0, len(mark.colours), count)
  colours = numpy.array([builder.colourAt(name, places) for name in mark.colours])[names, numpy.arange(count)]
  builder.shapes.add(points, builder.varied(colours, mark.vary), planesOfDepth=builder.standing(places))


def drawGlow(builder, mark):
  """Rings that together fall off as light does; the smaller they are the more of them lie on one another."""
  at, reach = builder.moved(numpy.array(mark.at, float)), mark.reach * builder.scale
  around = numpy.linspace(0, 2 * numpy.pi, 41)[:-1]
  ring = numpy.stack([numpy.cos(around), numpy.sin(around) * mark.flat], axis=1)
  sizes = numpy.linspace(1, 0.04, 22)
  colour = builder.colourAt(mark.colour, at[None])[0]
  colours = numpy.concatenate([numpy.repeat(colour[None], len(sizes), axis=0), (0.02 + 0.1 * (1 - sizes) ** 1.5)[:, None]], axis=1)
  builder.shapes.add(ring[None] * sizes[:, None, None] * reach + at, colours, planesOfDepth=builder.standing(at[None])[0],
    flickers=mark.flicker, phases=builder.random.random(), paperTone=0)


def drawCrystals(builder, mark):
  random = builder.random
  places, _ = rootsAlong(builder, builder.moved(curvedThrough(mark.along, False, True)), False, mark.height * mark.breadth * 1.3 / mark.density)
  count = len(places)
  if not count:
    return
  near = builder.nearness(places)
  tall = mark.height * near * random.uniform(0.3, 1.1, count) ** 1.3
  order = numpy.argsort(-tall)
  places, tall, near = places[order], tall[order], near[order]
  turns = numpy.radians(mark.turn + random.normal(0, mark.fan * 0.6, count))
  wide = tall * mark.breadth * random.uniform(0.7, 1.35, count)
  ridge = random.uniform(-0.12, 0.2, count)
  planes = builder.standing(places)

  def laid(corners):
    points = numpy.stack([numpy.stack([numpy.broadcast_to(along, count) * tall, numpy.broadcast_to(across, count) * wide], axis=1) for along, across in corners], axis=1)
    return turned(points, turns) + places[:, None]
  tip, left, right = (1.0, ridge * 0.4), (random.uniform(0.7, 0.85, count), -0.5), (random.uniform(0.62, 0.8, count), 0.5)
  middle = (random.uniform(0.6, 0.72, count), ridge)
  foot = -0.05
  lit, shade, edge = (builder.varied(builder.colourAt(name, places), 0.06) for name in (mark.lit, mark.shade, mark.edge))
  glint = {"planesOfDepth": planes, "blinks": 0.0}
  builder.shapes.add(laid([(foot, -0.42), left, tip, middle, (foot, ridge)]), shade, **glint)
  builder.shapes.add(laid([(foot, ridge), middle, tip, right, (foot, 0.42)]), lit, **glint)
  builder.shapes.add(laid([(0.1, ridge - 0.03), (middle[0], ridge - 0.05), (1.0, ridge * 0.4), (middle[0], ridge + 0.05)]), edge, **glint)


def drawRipples(builder, mark):
  random = builder.random
  places = numpy.concatenate([strewnFar(builder, outline, mark.length * 0.9 / math.sqrt(mark.density)) for outline in builder.outlinesOf(mark.over)])
  count = len(places)
  near = builder.nearness(places)
  share = numpy.linspace(0, 1, 7)
  body = numpy.sin(share * numpy.pi) ** 0.7
  length, breadth = mark.length * near * random.uniform(0.4, 1.5, count), mark.breadth * near * random.uniform(0.6, 1.4, count)
  wave = random.normal(0, 0.35, (count, 7)) * breadth[:, None]
  x = (share - 0.5) * length[:, None]
  points = numpy.concatenate([numpy.stack([x, wave - body * breadth[:, None] / 2], axis=2), numpy.stack([x, wave + body * breadth[:, None] / 2],
    axis=2)[:, ::-1]], axis=1) + places[:, None]
  names = random.integers(0, len(mark.colours), count)
  colours = numpy.array([builder.colourAt(name, places) for name in mark.colours])[names, numpy.arange(count)]
  builder.shapes.add(points, builder.varied(colours, mark.vary), planesOfDepth=builder.standing(places), blinks=mark.restless, phases=random.random(count))


def drawFitted(builder, mark):
  outline = curvedThrough(mark.outline, True, mark.curved)
  builder.areas[mark.id], builder.areaColours[mark.id] = [builder.moved(outline)], None
  if mark.hidden:
    return
  points, radii, colours, whole = builder.fits(mark, outline)
  builder.shapes.add(builder.moved(outline)[None], whole, planesOfDepth=builder.plane)
  strokes = strokeShapes(points, radii, builder.random, mark.dry)
  builder.shapes.add(builder.moved(strokes), colours, planesOfDepth=builder.plane)


rules = {"area": drawArea, "sward": drawSward, "built": drawBuilt, "drawn": drawDrawn, "strokes": drawStrokes, "grass": drawGrass, "bush": drawBush, "stone": drawStone, "crowns": drawCrowns,
  "line": drawLine, "tree": drawTree, "trees": drawTrees, "fir": drawFir, "masonry": drawMasonry, "rim": drawRim, "litter": drawLitter, "glow": drawGlow,
  "crystals": drawCrystals, "ripples": drawRipples, "fitted": drawFitted}
