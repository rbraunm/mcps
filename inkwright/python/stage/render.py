"""Solid things seen by an eye: triangles with a colour, lit or black, foremost first, with ink where one thing ends before another."""
import math

import cv2
import numba
import numpy

from stage import cloth as folds
from stage.drawn import Drawn, towards

sharper = 2
nearest = 0.15


def coloured(text):
  return numpy.array([int(text[start:start + 2], 16) for start in (1, 3, 5)], numpy.float32)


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
    self.target, self.spread, self.aside = numpy.asarray(target, float), spread, aside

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
    self.places, self.normals, self.faces, self.colours, self.owners, self.glows, self.cloth = [], [], [], [], [], [], []
    self.count = 0
    self.heads, self.people = [], []
    # Lines too thin to be bodies with ink round them; whoever lays the picture together draws them.
    self.strings = []

  def add(self, places, faces, normals, colour, owner, glows=False, cloth=None):
    self.places.append(places)
    self.normals.append(normals)
    self.cloth.append(numpy.zeros((len(places), 4)) if cloth is None else cloth)
    self.faces.append(faces + self.count)
    self.count += len(places)
    colour = numpy.asarray(colour, numpy.float32)
    self.colours.append(colour if colour.ndim == 2 else numpy.repeat(colour[None], len(faces), axis=0))
    self.owners.append(numpy.full(len(faces), owner, numpy.int32))
    self.glows.append(numpy.full(len(faces), float(glows), numpy.float32))

  def cornersOf(self, first, last):
    """The triangles of the owners from first to before last."""
    held = [faces for faces, owners in zip(self.faces, self.owners) if len(owners) and first <= owners[0] < last]
    return numpy.concatenate(self.places)[numpy.concatenate(held)] if held else numpy.zeros((0, 3, 3))

  def picture(self, eye, width, height, light, colour=(255, 255, 255), dark=0.75, shade=(1, 1, 1), unseen=()):
    """RGBA and how far away each pixel is, in heads; nothing there is 0 alpha and infinitely far. unseen: owners that are left out of it, because they are drawn otherwise."""
    wide, high = width * sharper, height * sharper
    kept = [index for index, owners in enumerate(self.owners) if len(owners) and int(owners[0]) not in unseen]
    if not kept:
      return numpy.zeros((height, width, 4), numpy.uint8), numpy.full((height, width), numpy.inf, numpy.float32)
    places, normals, faces = numpy.concatenate(self.places), numpy.concatenate(self.normals), numpy.concatenate([self.faces[index] for index in kept])
    seen = eye.seen(places, wide, high)
    toLight = numpy.asarray(light, float) / numpy.linalg.norm(light)
    lit = normals @ toLight
    for one in self.people:
      own, middle = normals[one["from"]:one["to"]], places[one["from"]:one["to"]].mean(0)
      lit[one["from"]:one["to"]] = own @ towards(toLight, eye.position - middle, own, 0.52)
    for head in self.heads:
      own = normals[head["from"]:head["to"]]
      lit[head["from"]:head["to"]] = own @ towards(toLight, eye.position - head["root"], own, 0.35)
    depths, which, shine = numpy.full((high, wide), numpy.inf, numpy.float32), numpy.full((high, wide), -1, numpy.int32), numpy.zeros((high, wide), numpy.float32)
    shares = numpy.zeros((high, wide, 2), numpy.float32)
    fill(seen, lit, faces, depths, which, shine, shares)
    owners, colours, glows = (numpy.concatenate([held[index] for index in kept]) for held in (self.owners, self.colours, self.glows))
    tint = numpy.asarray(colour, numpy.float32) / 255
    # A face shows its nose and its jaw before its own cheek, but not every step of a skin seen from the side.
    steps, joined = numpy.full(len(owners), 0.16, numpy.float32), owners.copy()
    for head in self.heads:
      joined[owners == head["neck"]] = head["owner"]
      cap, first, last = head["hair"]
      ofHair = (owners == cap) | (owners >= first) & (owners < last)
      joined[ofHair], steps[ofHair] = cap, 9
      steps[joined == head["owner"]] = max(0.045, 4 * abs(float((head["root"] - eye.position) @ eye.matrix[2])) / eye.focal(high))
    edges = linesOf(which, joined, depths, steps, eye, toLight)
    dim = numpy.asarray(shade, numpy.float32) * (1 - dark)
    drawn = Drawn(eye, seen, which, depths, shine, owners, colours, glows, tint, 1 - dark, numpy.asarray(shade, numpy.float32))
    if self.heads:
      corners = places[faces]
      flat = numpy.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
      flat *= numpy.where((flat * normals[faces].sum(1)).sum(1) < 0, -1, 1)[:, None]
      flat /= numpy.maximum(numpy.linalg.norm(flat, axis=1), 1e-9)[:, None]
      for head in self.heads:
        drawn.head(head, toLight, flat)
    if self.people:
      drawn.skins([owner for one in self.people for owner in one["skins"]])
      folds.lay(which, faces, shares, shine, numpy.concatenate(self.cloth), colours, glows, tint, max(0.1, 0.45 * (1 - dark)), folds.ends, folds.slivers, folds.wedges, drawn.paint, drawn.painted)
    return mixed(which, shine, depths, edges, colours, glows, drawn.paint, drawn.painted, tint, dim, width, height)


@numba.njit(cache=True, nogil=True)
def mixed(which, shine, depths, edges, colours, glows, paint, painted, tint, dim, width, height):
  """The picture at its own size: each pixel the mean of its samples, lit in the colour of the light or black, or ink."""
  picture, away = numpy.zeros((height, width, 4), numpy.uint8), numpy.full((height, width), numpy.inf, numpy.float32)
  for row in range(height):
    for column in range(width):
      red, green, blue, count, near = 0.0, 0.0, 0.0, 0, numpy.inf
      for y in range(row * sharper, (row + 1) * sharper):
        for x in range(column * sharper, (column + 1) * sharper):
          index = which[y, x]
          if edges[y, x]:
            red, green, blue, count = red + 14, green + 12, blue + 18, count + 1
          elif painted[y, x]:
            red, green, blue, count = red + paint[y, x, 0], green + paint[y, x, 1], blue + paint[y, x, 2], count + 1
          elif index >= 0:
            if glows[index] >= 1:
              one, two, three = 1.0, 1.0, 1.0
            elif shine[y, x] > 0.12:
              one, two, three = tint[0], tint[1], tint[2]
            else:
              one, two, three = max(dim[0], glows[index]), max(dim[1], glows[index]), max(dim[2], glows[index])
            red, green, blue, count = red + colours[index, 0] * one, green + colours[index, 1] * two, blue + colours[index, 2] * three, count + 1
          if depths[y, x] < near:
            near = depths[y, x]
      if count:
        picture[row, column, 0], picture[row, column, 1], picture[row, column, 2] = int(red / count), int(green / count), int(blue / count)
        picture[row, column, 3] = int(255 * count / (sharper * sharper))
      away[row, column] = near
  return picture, away


def awayAt(places, faces, eye, width, height):
  """Only how far away what stands foremost is, for a quick look."""
  depths, which, shine = numpy.full((height, width), numpy.inf, numpy.float32), numpy.full((height, width), -1, numpy.int32), numpy.zeros((height, width), numpy.float32)
  fill(eye.seen(places, width, height), numpy.zeros(len(places)), faces, depths, which, shine, numpy.zeros((height, width, 2), numpy.float32))
  return depths


@numba.njit(cache=True, nogil=True)
def fill(seen, lit, faces, depths, which, shine, shares):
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
            shares[row, column, 0], shares[row, column, 1] = u * za * depth, v * zb * depth
            shine[row, column] = (u * za * lit[a] + v * zb * lit[b] + w * zc * lit[c]) * depth


def linesOf(which, owners, depths, steps, eye, toLight):
  """Ink where one thing ends before another, or a thing before a farther part of itself, as a pen draws it: heavier round a figure than in it
  and on the side away from the light, heavier on what is large, swelling as it goes and running out where the step behind it ends."""
  rows, columns = which.shape
  there = cv2.GaussianBlur((which >= 0).astype(numpy.float32), (0, 0), 3 * rows / 720)
  aside, down = cv2.Sobel(there, cv2.CV_32F, 1, 0), cv2.Sobel(there, cv2.CV_32F, 0, 1)
  steep = numpy.maximum(numpy.hypot(aside, down), 1e-6)
  way = eye.matrix @ toLight
  away = ((aside * way[0] - down * way[1]) / steep).astype(numpy.float32)
  edges = numpy.zeros((rows, columns), numpy.uint8)
  drawLines(which, owners, depths, steps, away, eye.matrix, eye.position, eye.focal(rows), columns * (0.5 + eye.aside), edges)
  return edges


@numba.njit(cache=True, nogil=True)
def drawLines(which, owners, depths, steps, away, matrix, position, focal, middle, edges):
  rows, columns = which.shape
  usual = rows / 720
  for row in range(rows - 1):
    for column in range(columns - 1):
      index = which[row, column]
      here = owners[index] if index >= 0 else -1
      for down, aside in ((1, 0), (0, 1)):
        other = which[row + down, column + aside]
        there = owners[other] if other >= 0 else -1
        step = abs(depths[row, column] - depths[row + down, column + aside]) if index >= 0 and other >= 0 else numpy.inf
        if here == there and (here < 0 or step <= steps[index]):
          continue
        near = min(depths[row, column], depths[row + down, column + aside])
        x, y = (column - middle) / focal * near, (rows / 2 - row) / focal * near
        spot = position + matrix[0] * x + matrix[1] * y + matrix[2] * near
        thick = 2.5 * usual * (1 + 0.6 * away[row, column]) if index < 0 or other < 0 else 1.7 * usual * (1 if here != there else min(1.0, 0.5 + step - steps[index]))
        thick *= min(1.9, max(0.6, (focal / near / (rows * 0.11)) ** 0.4)) * (1 + 0.2 * (math.sin(2.3 * spot[0] + 1.1 * spot[1]) + math.sin(2.9 * spot[1] - 1.7 * spot[2] + 1)))
        thick = max(thick, 0.55 * usual)
        for y in range(max(0, int(row - thick)), min(rows, int(row + thick) + 2)):
          for x in range(max(0, int(column - thick)), min(columns, int(column + thick) + 2)):
            if (y - row) ** 2 + (x - column) ** 2 <= thick * thick:
              edges[y, x] = 1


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


def shaped(places, faces, outward):
  """The way each spot looks, from the shape itself; outward says which side is out."""
  corner = places[faces]
  flat = numpy.cross(corner[:, 1] - corner[:, 0], corner[:, 2] - corner[:, 0])
  normals = numpy.zeros_like(places)
  for index in range(3):
    numpy.add.at(normals, faces[:, index], flat)
  normals *= numpy.where((normals * outward).sum(1) < 0, -1, 1)[:, None]
  return normals / numpy.maximum(numpy.linalg.norm(normals, axis=1), 1e-9)[:, None]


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
