"""Solid things seen by an eye: triangles with a colour, lit or black, foremost first, with ink where one thing ends before another."""
import math

import cv2
import numba
import numpy

sharper = 2
nearest = 0.15
ink = numpy.array([14, 12, 18], numpy.float32)


class Eye:
  """Where the eye stands, which way it looks and how much it takes in; a place on the stage becomes a place in the picture."""

  def __init__(self, position, target, spread, roll=0.0, aside=0.0):
    self.position = numpy.asarray(position, float)
    ahead = numpy.asarray(target, float) - self.position
    ahead /= numpy.linalg.norm(ahead)
    level = numpy.cross(numpy.array([0.0, 1.0, 0.0]), ahead)
    level /= max(1e-6, numpy.linalg.norm(level))
    high = numpy.cross(ahead, level)
    turn = math.radians(roll)
    # Rows: to the picture's right, up, and away.
    self.matrix = numpy.array([level * math.cos(turn) + high * math.sin(turn), high * math.cos(turn) - level * math.sin(turn), ahead])
    self.spread, self.aside = spread, aside

  def focal(self, height):
    return height / 2 / math.tan(math.radians(self.spread) / 2)

  def seen(self, places, width, height):
    """Pixels right and down and how far away, for places in rows."""
    local = (numpy.atleast_2d(places) - self.position) @ self.matrix.T
    focal, away = self.focal(height), numpy.maximum(local[:, 2], nearest)
    return numpy.column_stack([width * (0.5 + self.aside) + local[:, 0] * focal / away, height / 2 - local[:, 1] * focal / away, local[:, 2]])


class Solids:
  """Collects what stands on the stage; each has a colour and belongs to an owner, between whom ink is drawn."""

  def __init__(self):
    self.places, self.normals, self.faces, self.colours, self.owners, self.glows = [], [], [], [], [], []
    self.count = 0

  def add(self, places, faces, normals, colour, owner, glows=False):
    self.places.append(places)
    self.normals.append(normals)
    self.faces.append(faces + self.count)
    self.count += len(places)
    self.colours.append(numpy.repeat(numpy.asarray(colour, numpy.float32)[None], len(faces), axis=0))
    self.owners.append(numpy.full(len(faces), owner, numpy.int32))
    self.glows.append(numpy.full(len(faces), glows))

  def picture(self, eye, width, height, light, colour=(255, 255, 255), dark=0.75):
    """RGBA and how far away each pixel is, in heads; nothing there is 0 alpha and infinitely far."""
    wide, high = width * sharper, height * sharper
    if not self.places:
      return numpy.zeros((height, width, 4), numpy.uint8), numpy.full((height, width), numpy.inf, numpy.float32)
    places, normals, faces = numpy.concatenate(self.places), numpy.concatenate(self.normals), numpy.concatenate(self.faces)
    seen = eye.seen(places, wide, high)
    toLight = numpy.asarray(light, float) / numpy.linalg.norm(light)
    lit = normals @ toLight
    depths, which, shine = numpy.full((high, wide), numpy.inf, numpy.float32), numpy.full((high, wide), -1, numpy.int32), numpy.zeros((high, wide), numpy.float32)
    fill(seen, lit, faces, depths, which, shine)
    there = which >= 0
    face = numpy.where(there, which, 0)
    colours, owners, glows = numpy.concatenate(self.colours), numpy.concatenate(self.owners), numpy.concatenate(self.glows)
    tone = numpy.where((shine > 0.12) | glows[face], 1.0, 1 - dark).astype(numpy.float32)
    shown = colours[face] * tone[..., None]
    shown = numpy.where((tone == 1)[..., None] & ~glows[face][..., None], shown * (numpy.asarray(colour, numpy.float32) / 255), shown)
    owner = numpy.where(there, owners[face], -1)
    edges = edgesOf(owner, depths, eye.focal(high))
    thick = max(1, round(high / 720 * 1.6))
    if thick > 1:
      edges = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (thick, thick)))
    shown[edges > 0] = ink
    alpha = (there | (edges > 0)).astype(numpy.float32)
    picture = cv2.resize(numpy.dstack([shown * alpha[..., None], alpha * 255]), (width, height), interpolation=cv2.INTER_AREA)
    cover = numpy.maximum(picture[..., 3:] / 255, 1e-3)
    picture[..., :3] /= cover
    return picture.clip(0, 255).astype(numpy.uint8), cv2.erode(depths, numpy.ones((sharper, sharper), numpy.uint8))[::sharper, ::sharper]


@numba.njit(cache=True, nogil=True)
def fill(seen, lit, faces, depths, which, shine):
  rows, columns = depths.shape
  for index in range(len(faces)):
    a, b, c = faces[index]
    if seen[a, 2] < nearest or seen[b, 2] < nearest or seen[c, 2] < nearest:
      continue
    ax, ay, bx, by, cx, cy = seen[a, 0], seen[a, 1], seen[b, 0], seen[b, 1], seen[c, 0], seen[c, 1]
    area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    if abs(area) < 1e-9:
      continue
    left, right = max(0, int(math.floor(min(ax, bx, cx)))), min(columns - 1, int(math.ceil(max(ax, bx, cx))))
    top, bottom = max(0, int(math.floor(min(ay, by, cy)))), min(rows - 1, int(math.ceil(max(ay, by, cy))))
    za, zb, zc = 1 / seen[a, 2], 1 / seen[b, 2], 1 / seen[c, 2]
    for row in range(top, bottom + 1):
      y = row + 0.5
      for column in range(left, right + 1):
        x = column + 0.5
        u = ((bx - x) * (cy - y) - (by - y) * (cx - x)) / area
        v = ((cx - x) * (ay - y) - (cy - y) * (ax - x)) / area
        w = 1 - u - v
        if u >= 0 and v >= 0 and w >= 0:
          near = u * za + v * zb + w * zc
          depth = 1 / near
          if depth < depths[row, column]:
            depths[row, column] = depth
            which[row, column] = index
            shine[row, column] = (u * za * lit[a] + v * zb * lit[b] + w * zc * lit[c]) * depth


@numba.njit(cache=True, nogil=True)
def edgesOf(owner, depths, focal):
  """Where one thing ends before another, or a thing before a farther part of itself."""
  rows, columns = owner.shape
  edges = numpy.zeros((rows, columns), numpy.uint8)
  for row in range(rows - 1):
    for column in range(columns - 1):
      here = owner[row, column]
      for down, aside in ((1, 0), (0, 1)):
        there = owner[row + down, column + aside]
        if here != there:
          edges[row, column] = 1
        elif here >= 0 and abs(depths[row, column] - depths[row + down, column + aside]) > 0.16:
          edges[row, column] = 1
  return edges


def loft(centres, first, second, segments=12):
  """Rings round a line of centres, each with two half axes, joined to a skin, with the way each spot of it looks."""
  angles = numpy.linspace(0, 2 * math.pi, segments, endpoint=False)
  along, across = numpy.cos(angles)[None, :, None], numpy.sin(angles)[None, :, None]
  places = centres[:, None] + first[:, None] * along + second[:, None] * across
  square = lambda axes: axes / numpy.maximum((axes ** 2).sum(1), 1e-6)[:, None]
  normals = square(first)[:, None] * along + square(second)[:, None] * across
  normals = normals.reshape(-1, 3)
  return places.reshape(-1, 3), gridFaces(len(centres), segments), normals / numpy.maximum(numpy.linalg.norm(normals, axis=1), 1e-9)[:, None]


gridKnown = {}


def gridFaces(rings, segments, closed=True):
  if (rings, segments, closed) not in gridKnown:
    gridKnown[rings, segments, closed] = numpy.array([face for ring in range(rings - 1) for index in range(segments if closed else segments - 1)
      for a, b in [(ring * segments + index, ring * segments + (index + 1) % segments)] for face in ((a, b, a + segments), (b, b + segments, a + segments))], numpy.int64)
  return gridKnown[rings, segments, closed]


def tube(start, end, profile, segments=12, flat=1.0, wide=None):
  """A limb: thick as its profile says at shares of its length, with round ends; flat presses it together across wide."""
  way = end - start
  length = max(1e-6, numpy.linalg.norm(way))
  way = way / length
  wide = numpy.array([0.0, 0.0, 1.0]) if wide is None else wide
  aside = wide - way * (wide @ way)
  if numpy.linalg.norm(aside) < 0.1:
    aside = numpy.array([1.0, 0, 0]) - way * way[0]
  aside = aside / numpy.linalg.norm(aside)
  other = numpy.cross(way, aside)
  shares, widths = numpy.array(profile, float).T
  inner = numpy.unique(numpy.concatenate([shares, [0.5]]))
  radii = numpy.interp(inner, shares, widths)
  caps = numpy.array([0.0, 0.5, 0.85])
  first, last = radii[0], radii[-1]
  spots = numpy.concatenate([-first * numpy.sqrt(1 - caps ** 2), inner * length, (last * numpy.sqrt(1 - caps ** 2))[::-1] + length])
  sizes = numpy.concatenate([first * caps, radii, (last * caps)[::-1]])
  centres = start + way * spots[:, None]
  return loft(centres, aside * sizes[:, None], other * (sizes * flat)[:, None], segments)
