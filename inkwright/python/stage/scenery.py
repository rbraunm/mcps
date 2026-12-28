"""What is round the people of a stage, as balls and flat faces in its space, and the picture of it from an eye with the people in it."""
import dataclasses
import math

import cv2
import numba
import numpy

from artwork.library import lit as inLight
from stage.burning import burnt
from stage.changing import styled
from stage.painted import paint

nearest = 0.3
sharper = 1.5
beyond = 100
stringColour = numpy.array([0.93, 0.9, 0.82], numpy.float32)
ink = numpy.array([0.055, 0.05, 0.07], numpy.float32)

dimmest, brightest, tonesBehind = 0.04, 0.3, 4
# A place is painted, not inked: where one of its things ends before another the line is its own colour, so much darker.
seamDark = 0.55
# How much the brush leaves a painted face lighter and darker, in patches so many head lengths across, small ones and large ones.
grain, patches, patchesFrom = 0.11, (1.7, 7.0), 12.0

def rgbOf(colour):
  return numpy.array([int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5)], numpy.float32)


@dataclasses.dataclass
class Scene:
  """What is there on one frame. Each colour has an own number; flat ones are as they are in any light, shining ones spread it too, inked ones get an
  outline, lined ones a thin line in their own dark where they end or bend, brushed ones are the painted place: in the colour of the light, lighter and darker in
  patches, sinking into shade where the light does not reach. far faces go with the eye, veils are painted over what lies behind them: (triangles, colour, how much)."""
  balls: list = dataclasses.field(default_factory=list)
  corners: list = dataclasses.field(default_factory=list)
  colours: list = dataclasses.field(default_factory=lambda: [numpy.zeros(3, numpy.float32)])
  shining: list = dataclasses.field(default_factory=lambda: [False])
  inked: list = dataclasses.field(default_factory=lambda: [False])
  flat: list = dataclasses.field(default_factory=lambda: [False])
  lined: list = dataclasses.field(default_factory=lambda: [False])
  brushed: list = dataclasses.field(default_factory=lambda: [False])
  far: list = dataclasses.field(default_factory=list)
  veils: list = dataclasses.field(default_factory=list)
  # Soft lights: where, how far they reach, their colour and how strong.
  lights: list = dataclasses.field(default_factory=list)
  # Beams: from where to where, how thick at both, their colour, whether they begin as a point.
  beams: list = dataclasses.field(default_factory=list)
  # Hairlines, from where to where.
  strings: list = dataclasses.field(default_factory=list)
  # Living fires (burning.py), and where what is laid in was so many seconds ago.
  fires: list = dataclasses.field(default_factory=list)
  before: object = None
  # A place drawn in layers, where its pictures lie, and which of them are gone, black, light or grey.
  painted: object = None
  # How far the place steps back, and the first colour of what does not belong to it.
  back: tuple = (0, 0)
  frame: int = 0
  # The sky as angles above the horizon and their colours.
  sky: list = dataclasses.field(default_factory=list)
  eye: object = None
  # Which way whoever holds the thing that is laid in stands.
  faces: object = None
  # While it is set, what is laid in turns out black, light or grey.
  style: str | None = None

  def copied(self):
    return Scene(**{field.name: list(getattr(self, field.name)) for field in dataclasses.fields(self) if field.name not in ("style", "eye", "faces", "before", "frame", "painted", "back")})

  def colour(self, colour, shines=False, inked=True, flat=False, lined=False, brushed=False):
    colour = rgbOf(colour) if isinstance(colour, str) else numpy.asarray(colour, numpy.float32)
    if self.style == "light":
      colour, shines = colour * 0 + 1, True
    elif self.style:
      colour, shines = styled(colour[None], self.style)[0], shines and self.style != "black"
    self.colours.append(colour)
    self.shining.append(shines)
    self.inked.append(inked)
    self.flat.append(flat or shines)
    self.lined.append(lined)
    self.brushed.append(brushed and not shines and not self.style)
    return len(self.colours) - 1

  def ball(self, places, radii, number):
    places = numpy.atleast_2d(places)
    self.balls.append(numpy.column_stack([places, numpy.broadcast_to(radii, len(places)), numpy.full(len(places), number)]))

  def face(self, points, number):
    points = numpy.asarray(points, float)
    for index in range(1, len(points) - 1):
      self.corners.append(numpy.array([[*points[0], *points[index], *points[index + 1], number]]))


def triangles(points):
  """A flat face, which may be hollow at places, in triangles."""
  whole = sum(numpy.cross(points[index - 1], points[index]) for index in range(len(points)))
  side = lambda one, two, three: numpy.cross(points[two] - points[one], points[three] - points[one]) @ whole
  left, made = list(range(len(points))), []
  while len(left) > 3:
    around = [(left[index - 1], left[index], left[(index + 1) % len(left)]) for index in range(len(left))]
    ears = (index for index, (one, two, three) in enumerate(around) if side(one, two, three) > 1e-9 and not any(
      min(side(one, two, other), side(two, three, other), side(three, one, other)) >= 0 for other in left if other not in (one, two, three)))
    index = next(ears, None)
    index = min(range(len(left)), key=lambda index: abs(side(*around[index]))) if index is None else index
    made.append(around[index])
    left.pop(index)
  return points[numpy.array([*made, tuple(left)])]


@dataclasses.dataclass
class View:
  """The eye: where it is, its rows right, down and ahead, how many picture heights lie a head apart one head off, and where in the picture it looks."""
  spot: numpy.ndarray
  rows: numpy.ndarray
  zoom: float
  middle: tuple = (0.5, 0.5)


def viewed(scene, view, width, height, light, sky, air, people, away):
  """The picture, colours from 0 to 1. light is (direction toward it, colour, how dark it is without); people is their picture with its
  alpha, away how far each pixel of it is: whoever is nearer covers the other."""
  wide, high = round(width * sharper), round(height * sharper)
  owners, depths = numpy.zeros((high, wide), numpy.int32), numpy.full((high, wide), 1e12, numpy.float32)
  lit = numpy.zeros((high, wide), numpy.float32)
  scale, middle = view.zoom * high, numpy.array([view.middle[0] * wide, view.middle[1] * high])
  toward, colour, dark, shade, pools = light
  direction = view.rows @ (numpy.asarray(toward, float) / numpy.linalg.norm(toward))
  for corners, spot, out in ((scene.far, 0, beyond), (scene.corners, view.spot, 1)):
    if corners:
      corners = numpy.concatenate(corners)
      places = (corners[:, :9].reshape(-1, 3) - spot) @ view.rows.T * out
      fillFaces(places.reshape(-1, 3, 3), corners[:, 9].astype(numpy.int32), scale, middle, owners, depths, lit, direction, nearest)
  if scene.balls:
    balls = numpy.concatenate(scene.balls)
    places = (balls[:, :3] - view.spot) @ view.rows.T
    inFront = places[:, 2] > nearest + balls[:, 3] * 0.2
    fillBalls(places[inFront], balls[inFront, 3], balls[inFront, 4].astype(numpy.int32), scale, middle, owners, depths, lit, direction)
  picture, shining = numpy.empty((high, wide, 3), numpy.float32), numpy.array(scene.shining)
  colour = numpy.asarray(colour, numpy.float32)
  bright, dim = 0.45 + 0.55 * colour, 0.82 + 0.18 * colour
  tones = numpy.array([bright, dim * (1 - dark * 0.75) * (1 + shade) / 2, dim * (1 - dark) * shade], numpy.float32)
  # The sky by how high above the horizon a row of the picture looks.
  rise = (numpy.arange(high) - middle[1]) / scale
  above = ((view.rows[1][1] * rise + view.rows[2][1]) * 2.2).clip(0, 1).astype(numpy.float32)
  # The painted place stands in the light of the shot as a drawing does: its light colours in the colour of the light, its dark ones in that of the dark side.
  colours = numpy.stack([inLight(own, colour, shade * (1 - dark)).astype(numpy.float32) if isPainted else own for own, isPainted in zip(scene.colours, scene.brushed)])
  compose(picture, owners, depths, cv2.blur(lit, (5, 5)), colours, numpy.array(scene.flat), tones, sky[1], sky[0], above, air or 0.0)
  reach, lamp, among = pools
  burning = [lamp] if lamp is not None else [*(fire.foot for fire in scene.fires), *(spot for spot, _, _, _ in scene.lights)] or [among]
  pools = numpy.array([(*spot, reach) for spot in burning] if reach is not None else [], numpy.float32).reshape(-1, 4)
  brushed(picture, owners, depths, numpy.array(scene.brushed), view.rows.astype(numpy.float32), view.spot.astype(numpy.float32), scale, middle.astype(numpy.float32), pools,
    (shade * (1 - dark) / numpy.maximum(colour, 1e-3)).clip(0, 1).astype(numpy.float32))
  placeLines(picture, owners, depths, lit, numpy.array(scene.lined), high / 540)
  if scene.sky:
    skyward(picture, owners, scene.sky, view, scale, middle)
  if scene.painted:
    paint(picture, depths, scene.painted[0], scene.painted[1], view, scale, middle, scene.painted[2], scene.frame)
  for corners, colour, much in scene.veils:
    where, before = numpy.zeros(owners.shape, numpy.int32), depths.copy()
    fillFaces(((corners.reshape(-1, 3) - view.spot) @ view.rows.T).reshape(-1, 3, 3), numpy.ones(len(corners), numpy.int32), scale, middle, where, before, lit.copy(), direction, nearest)
    picture += (colour - picture) * (where > 0)[..., None] * much
  edges, seams = numpy.zeros(owners.shape, numpy.uint8), numpy.zeros(owners.shape, bool)
  inked = numpy.array(scene.inked)[owners]
  # Things are drawn as the people are, with ink round them; the place itself is paint.
  drawn = owners >= scene.back[1]
  for there, here in (((slice(1, None), slice(None)), (slice(None, -1), slice(None))), ((slice(None), slice(1, None)), (slice(None), slice(None, -1)))):
    apart = ((owners[there] != owners[here]) | (numpy.abs(depths[there] - depths[here]) > 0.24 + 0.012 * numpy.minimum(depths[there], depths[here]))) & (inked[there] | inked[here])
    edges[here] |= apart & (drawn[there] | drawn[here])
    seams[here] |= apart & ~(drawn[there] | drawn[here])
  edges = cv2.dilate(edges, numpy.ones((2, 2), numpy.uint8))
  picture[seams] *= seamDark
  picture[edges > 0] = ink
  if scene.back[0]:
    picture = steppedBack(picture, scene.back[0], owners >= scene.back[1])
  cover = people[..., 3:].astype(numpy.float32) / 255 * (away < cv2.resize(depths, (width, height), interpolation=cv2.INTER_NEAREST) + 0.02)[..., None]
  small = lambda whole: cv2.resize(whole, (width, height), interpolation=cv2.INTER_AREA)
  glow = small(picture * (shining[owners] & (edges == 0))[..., None]) * (1 - cover)
  picture = small(picture.clip(0, 1)) * (1 - cover) + people[..., :3].astype(numpy.float32) / 255 * cover
  foremost = numpy.minimum(cv2.resize(depths, (width, height), interpolation=cv2.INTER_NEAREST), numpy.where(people[..., 3] > 0, away, 1e12))
  for spot, reach, held, much in scene.lights:
    x, y, z = view.rows @ (spot - view.spot)
    if z > nearest:
      down, across = numpy.ogrid[:height, :width]
      off = numpy.hypot(across - (view.middle[0] * width + x / z * view.zoom * height), down - (view.middle[1] * height + y / z * view.zoom * height)) / (reach / z * view.zoom * height)
      # Full in its middle and soft at its edge; who stands before it stays dark against it, with a little of it over him.
      light = (1 - (off - 0.25).clip(0, 0.75) / 0.75) ** 2 * much * numpy.where(foremost < z - 0.6, 0.18, 1)
      picture = 1 - (1 - picture) * (1 - light[..., None] * held)
  if glow.any():
    # Light spreads softly, so a small picture of it is enough.
    glow = cv2.resize(glow, (width // 4, height // 4), interpolation=cv2.INTER_AREA)
    glow = cv2.GaussianBlur(glow, (0, 0), height * 0.018 / 4) * 0.7 + cv2.GaussianBlur(glow, (0, 0), height * 0.07 / 4) * 0.55
    picture = 1 - (1 - picture) * (1 - cv2.resize(glow, (width, height)).clip(0, 1))
  for start, end in scene.strings:
    picture = hairline(picture, view, foremost, start, end)
  if scene.fires:
    picture = burnt(picture, scene.fires, view, foremost, scene.frame)
  for told in scene.beams:
    picture = beamed(picture, view, foremost, *told)
  return picture, cv2.resize(owners, (width, height), interpolation=cv2.INTER_NEAREST) * (cover[..., 0] < 0.5)


def skyward(picture, owners, sky, view, scale, middle):
  """Paints the sky where nothing stands before it, by how far above the horizon each pixel looks."""
  rows, columns = numpy.nonzero(owners == 0)
  aside, down = (columns - middle[0]) / scale, (rows - middle[1]) / scale
  up = (view.rows[0][1] * aside + view.rows[1][1] * down + view.rows[2][1]) / numpy.sqrt(aside ** 2 + down ** 2 + 1)
  above, (angles, colours) = numpy.arcsin(up.clip(-1, 1)), sky
  picture[rows, columns] = numpy.column_stack([numpy.interp(above, angles, colours[:, band]) for band in range(3)])


def steppedBack(picture, share, stays):
  """A place behind people who are to be looked at: fewer tones, all of them dim and nearer to the one colour it has as a whole, and its edges a little soft."""
  bright = picture @ numpy.array([0.3, 0.59, 0.11], numpy.float32)
  dim = dimmest + (brightest - dimmest) * numpy.round(bright.clip(0, 1) * (tonesBehind - 1)) / (tonesBehind - 1)
  dimmed = picture * (dim / numpy.maximum(bright, 0.02))[..., None]
  # What is pale has no say in which colour the place has.
  strong = picture.max(2) - picture.min(2) + 1e-3
  whole = (picture * strong[..., None]).sum((0, 1)) / strong.sum()
  dimmed = (dimmed * 0.3 + dim[..., None] * whole / (whole @ numpy.array([0.3, 0.59, 0.11], numpy.float32)) * 0.7).clip(0, 1)
  behind = cv2.GaussianBlur((picture + (dimmed - picture) * share).astype(numpy.float32), (0, 0), 0.0016 * share * len(picture))
  return numpy.where(stays[..., None], picture, behind)


def hairline(picture, view, foremost, start, end):
  height, width = picture.shape[:2]
  spots = (start + (end - start) * numpy.linspace(0, 1, 60)[:, None] - view.spot) @ view.rows.T
  spots = spots[spots[:, 2] > nearest]
  if len(spots) < 2:
    return picture
  seen = numpy.column_stack([view.middle[0] * width + spots[:, 0] / spots[:, 2] * view.zoom * height, view.middle[1] * height + spots[:, 1] / spots[:, 2] * view.zoom * height])
  drawn = numpy.zeros((height, width), numpy.uint8)
  for (one, two), away in zip(zip(seen, seen[1:]), spots[:, 2]):
    column, row = (one + two) / 2
    if 0 <= column < width and 0 <= row < height and away < foremost[int(row), int(column)] + 0.25:
      cv2.line(drawn, tuple(int(place * 16) for place in one), tuple(int(place * 16) for place in two), 255, 1, cv2.LINE_AA, 4)
  return picture + (stringColour - picture) * (drawn[..., None] / 255 * 0.75).astype(numpy.float32)


def beamed(picture, view, foremost, start, end, first, last, colour, isPointed):
  """A round beam: a bright core with a soft edge, smaller the farther off it is."""
  height, width = picture.shape[:2]
  ends = numpy.array([view.rows @ (spot - view.spot) for spot in (start, end)])
  far = float(numpy.linalg.norm(end - start))
  if ends[:, 2].max() <= nearest or not far:
    return picture
  # What lies near is large, so the spots on it lie closer there.
  shares = numpy.concatenate([[0], numpy.geomspace(min(0.05, 0.1 / far), 1, 400)])
  thick = first + (last - first) * shares
  if isPointed:
    thick = thick * ((shares * far + 0.1) / (first * 6)).clip(0, 1) ** 0.8
  spots = ends[0] + (ends[1] - ends[0]) * shares[:, None]
  inFront = spots[:, 2] > nearest
  spots, thick, scale = spots[inFront], thick[inFront], view.zoom * height
  seen = numpy.column_stack([view.middle[0] * width + spots[:, 0] / spots[:, 2] * scale, view.middle[1] * height + spots[:, 1] / spots[:, 2] * scale, numpy.maximum(thick / spots[:, 2] * scale, 0.7)])
  off, depth = numpy.full((height, width), 1e9, numpy.float32), numpy.full((height, width), 1e9, numpy.float32)
  offBeam(seen, spots[:, 2], off, depth)
  light = (1 - ((off - 0.6) / 0.6).clip(0, 1)) ** 1.5 + 0.4 * (1 - (off / 2.6).clip(0, 1)) ** 2
  light = light.clip(0, 1) * (foremost >= depth - 0.6)
  core = (1 - (off / 0.8).clip(0, 1))[..., None]
  return picture + (colour + (1 - colour) * core - picture) * light[..., None].astype(numpy.float32)


@numba.njit(cache=True, nogil=True)
def offBeam(seen, away, off, depth):
  """For each pixel how many of its half thicknesses it lies off a beam, and how far away the beam is there."""
  rows, columns = off.shape
  for index in range(len(seen) - 1):
    x0, y0, r0 = seen[index]
    x1, y1, r1 = seen[index + 1]
    reach = 2.6 * max(r0, r1)
    if (x1 - x0) ** 2 + (y1 - y0) ** 2 < 0.09 and index % 8 and index < len(seen) - 2:
      continue
    way = max((x1 - x0) ** 2 + (y1 - y0) ** 2, 1e-9)
    for row in range(max(0, int(min(y0, y1) - reach)), min(rows, int(max(y0, y1) + reach) + 1)):
      for column in range(max(0, int(min(x0, x1) - reach)), min(columns, int(max(x0, x1) + reach) + 1)):
        along = min(max(((column - x0) * (x1 - x0) + (row - y0) * (y1 - y0)) / way, 0.0), 1.0)
        aside = math.hypot(column - x0 - along * (x1 - x0), row - y0 - along * (y1 - y0)) / (r0 + (r1 - r0) * along)
        if aside < off[row, column]:
          off[row, column], depth[row, column] = aside, away[index]


@numba.njit(cache=True, nogil=True)
def placeLines(picture, owners, depths, lit, lined, unit):
  """Thin lines on what stands round the people: where one thing ends before another and where a wall turns. They fade with the distance, and are no black but
  the dark of what they lie on, so that the people's own stay the strongest."""
  rows, columns = owners.shape
  drawn = numpy.zeros((rows, columns), numpy.float32)
  for row in range(1, rows - 1):
    for column in range(1, columns - 1):
      here = owners[row, column]
      for down, aside in ((1, 0), (0, 1)):
        there = owners[row + down, column + aside]
        if not (lined[here] or lined[there]):
          continue
        one, two = depths[row, column], depths[row + down, column + aside]
        near = min(one, two)
        if near > 400 or not lined[here if one <= two else there]:
          continue
        if abs(one - two) > 0.5 + 0.03 * near or lined[here] and lined[there] and abs(lit[row, column] - lit[row + down, column + aside]) > 0.12:
          much = min(1 - seamDark, 1.05 - near / 380)
          thick = unit * (0.7 if near < 60 else 0.45)
          for y in range(max(0, int(row - thick + 0.5)), min(rows, int(row + thick + 0.5) + 1)):
            for x in range(max(0, int(column - thick + 0.5)), min(columns, int(column + thick + 0.5) + 1)):
              drawn[y, x] = max(drawn[y, x], much)
  for row in range(rows):
    for column in range(columns):
      if drawn[row, column] > 0:
        for band in range(3):
          picture[row, column, band] *= 1 - drawn[row, column]


@numba.njit(cache=True, nogil=True)
def compose(picture, owners, depths, lit, colours, flat, tones, low, top, above, air):
  """Each pixel in the light, the half shade or the shadow, fading into the horizon with its distance."""
  rows, columns = owners.shape
  for row in range(rows):
    for column in range(columns):
      owner = owners[row, column]
      if owner == 0:
        for band in range(3):
          picture[row, column, band] = low[band] * (1 - above[row]) + top[band] * above[row]
        continue
      tone = 0 if lit[row, column] > 0.12 else 1 if lit[row, column] > -0.3 else 2
      far = 1 - math.exp(-(depths[row, column] / air) ** 1.4) if air and not flat[owner] else 0.0
      for band in range(3):
        value = colours[owner, band] if flat[owner] else colours[owner, band] * tones[tone, band]
        picture[row, column, band] = value + (low[band] - value) * far


@numba.njit(cache=True, nogil=True)
def patchAt(x, y, z):
  """A number from 0 to 1 for each place in space, changing smoothly from one whole place to the next."""
  left, low, near = math.floor(x), math.floor(y), math.floor(z)
  a, b, c = x - left, y - low, z - near
  a, b, c = a * a * (3 - 2 * a), b * b * (3 - 2 * b), c * c * (3 - 2 * c)
  told = 0.0
  for i in range(2):
    for j in range(2):
      for k in range(2):
        held = (int(left + i) * 374761393 + int(low + j) * 668265263 + int(near + k) * 1274126177) & 0x7fffffff
        held = ((held ^ (held >> 13)) * 1103515245) & 0x7fffffff
        told += ((held ^ (held >> 16)) & 0xffff) / 65535.0 * (a if i else 1 - a) * (b if j else 1 - b) * (c if k else 1 - c)
  return told


@numba.njit(cache=True, nogil=True)
def brushed(picture, owners, depths, painted, rows, spot, scale, middle, pools, floor):
  """The place as paint: each face a little lighter and darker in patches that lie on it and stay there when the eye moves, and, where the light has places it
  reaches from (pools: x, y, z and how far), sinking to its shade beyond them."""
  high, wide = owners.shape
  for row in range(high):
    for column in range(wide):
      owner = owners[row, column]
      if not painted[owner]:
        continue
      aside, down, away = (column + 0.5 - middle[0]) / scale * depths[row, column], (row + 0.5 - middle[1]) / scale * depths[row, column], depths[row, column]
      x = spot[0] + aside * rows[0, 0] + down * rows[1, 0] + away * rows[2, 0]
      y = spot[1] + aside * rows[0, 1] + down * rows[1, 1] + away * rows[2, 1]
      z = spot[2] + aside * rows[0, 2] + down * rows[1, 2] + away * rows[2, 2]
      # Farther off the patches are larger, so that they stay patches of a brush and do not turn to dust; between two sizes one goes over into the other.
      level = math.log2(max(away / patchesFrom, 1.0))
      size, share = 2.0 ** math.floor(level), level - math.floor(level)
      small, large = patches[0] * size, patches[1] * size
      told = 0.6 * ((1 - share) * patchAt(x / small, y / small, z / small) + share * patchAt(x / small / 2, y / small / 2, z / small / 2))
      told += 0.4 * ((1 - share) * patchAt(x / large + 31.7, y / large, z / large) + share * patchAt(x / large / 2 + 31.7, y / large / 2, z / large / 2))
      much = 1 + grain * (told - 0.5) * 2
      reached = 1.0 if len(pools) == 0 else 0.0
      for index in range(len(pools)):
        off = math.sqrt((x - pools[index, 0]) ** 2 + (y - pools[index, 1]) ** 2 + (z - pools[index, 2]) ** 2) / pools[index, 3]
        share = 1.0 if off < 0.35 else 0.0 if off > 1 else 1 - (off - 0.35) / 0.65
        reached = max(reached, share * share * (3 - 2 * share))
      for band in range(3):
        picture[row, column, band] *= much * (floor[band] + (1 - floor[band]) * reached)


@numba.njit(cache=True, nogil=True)
def fillBalls(places, radii, numbers, scale, middle, owners, depths, lit, direction):
  rows, columns = owners.shape
  for index in range(len(places)):
    z = places[index, 2]
    size = scale / z
    x, y, radius = middle[0] + places[index, 0] * size, middle[1] + places[index, 1] * size, radii[index]
    reach = radius * size
    for row in range(max(0, int(y - reach)), min(rows, int(y + reach) + 2)):
      down = (row + 0.5 - y) / size
      for column in range(max(0, int(x - reach)), min(columns, int(x + reach) + 2)):
        aside = (column + 0.5 - x) / size
        rest = radius * radius - aside * aside - down * down
        if rest > 0:
          near = math.sqrt(rest)
          if z - near < depths[row, column]:
            depths[row, column] = z - near
            owners[row, column] = numbers[index]
            lit[row, column] = (aside * direction[0] + down * direction[1] - near * direction[2]) / radius


@numba.njit(cache=True, nogil=True)
def fillFaces(corners, numbers, scale, middle, owners, depths, lit, direction, near):
  """Three-cornered faces seen from both sides, cut where they pass the eye."""
  rows, columns = owners.shape
  held, cut = numpy.empty((4, 3)), numpy.empty((4, 2))
  for index in range(len(corners)):
    count = 0
    for corner in range(3):
      one, two = corners[index, corner], corners[index, (corner + 1) % 3]
      if one[2] >= near:
        held[count] = one
        count += 1
      if (one[2] >= near) != (two[2] >= near):
        held[count] = one + (two - one) * ((near - one[2]) / (two[2] - one[2]))
        count += 1
    if count < 3:
      continue
    first, second = corners[index, 1] - corners[index, 0], corners[index, 2] - corners[index, 0]
    normal = numpy.array([first[1] * second[2] - first[2] * second[1], first[2] * second[0] - first[0] * second[2], first[0] * second[1] - first[1] * second[0]])
    length = math.sqrt((normal ** 2).sum())
    if length < 1e-9:
      continue
    normal /= length
    distance = (normal * corners[index, 0]).sum()
    # The side that is seen is the one turned to the eye.
    side = 1.0 if distance < 0 else -1.0
    shade = side * (normal * direction).sum()
    for corner in range(count):
      cut[corner, 0] = middle[0] + held[corner, 0] / held[corner, 2] * scale
      cut[corner, 1] = middle[1] + held[corner, 1] / held[corner, 2] * scale
    top, bottom = cut[:count, 1].min(), cut[:count, 1].max()
    for row in range(max(0, int(math.ceil(top - 0.5))), min(rows, int(math.floor(bottom - 0.5)) + 1)):
      y, left, right = row + 0.5, 1e18, -1e18
      for corner in range(count):
        x0, y0, x1, y1 = cut[corner, 0], cut[corner, 1], cut[(corner + 1) % count, 0], cut[(corner + 1) % count, 1]
        if (y0 <= y) != (y1 <= y):
          x = x0 + (x1 - x0) * (y - y0) / (y1 - y0)
          left, right = min(left, x), max(right, x)
      for column in range(max(0, int(math.ceil(left - 0.5))), min(columns, int(math.floor(right - 0.5)) + 1)):
        ray = normal[0] * (column + 0.5 - middle[0]) / scale + normal[1] * (y - middle[1]) / scale + normal[2]
        if abs(ray) < 1e-12:
          continue
        depth = distance / ray
        if near * 0.5 < depth < depths[row, column]:
          depths[row, column] = depth
          owners[row, column] = numbers[index]
          lit[row, column] = shade
