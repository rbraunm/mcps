import math
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc
from . import folds
from . import garments

foldLift = 0.004
liftPerFold = 0.0003
gatheredAway = 0.45
gatheredFrom = 0.85
flapAcross = 4
flapAlong = 4


class Surface:
  """A piece of a garment that shapes can be laid on: u and v for every vertex of the garment, the faces (three or four
  corners) that belong to the piece, and the piece's measures."""

  def __init__(self, u, v, faces, piece):
    self.v = v
    self.piece = piece
    self.faces = faces
    self.laid = numpy.stack([numpy.cos(2 * math.pi * u), numpy.sin(2 * math.pi * u), 2 * v], axis=1)
    used = sorted({corner for face in faces for corner in face})
    place = {corner: index for index, corner in enumerate(used)}
    self.tree = BVHTree.FromPolygons([Vector(self.laid[index]) for index in used], [tuple(place[corner] for corner in face) for face in faces])

  def under(self, u, v):
    """The face under a place and the place's shares of its corners, always as four."""
    spot = Vector((math.cos(2 * math.pi * u), math.sin(2 * math.pi * u), 2 * v))
    location, normal, faceIndex, distance = self.tree.find_nearest(spot)
    corners = [int(corner) for corner in self.faces[faceIndex]]
    shares = list(poly_3d_calc([Vector(self.laid[corner]) for corner in corners], location))
    return corners + corners[:1] * (4 - len(corners)), shares + [0.0] * (4 - len(corners))


class Riders:
  """Shapes that lie on a garment and go where it goes: each vertex rides on one face, lifted off it by a little. A
  fold's vertices also know the two ends of their row across it and how far apart those are at rest: where the cloth
  under a fold is gathered the fold narrows and is gone, so that bunched cloth is not striped."""

  def __init__(self, corners, shares, lifts, ends, breadths):
    self.corners = numpy.asarray(corners, dtype=numpy.int64).reshape(-1, 4)
    self.shares = numpy.asarray(shares, dtype=float).reshape(-1, 4, 1)
    self.lifts = numpy.asarray(lifts, dtype=float).reshape(-1, 1)
    self.ends = numpy.asarray(ends, dtype=numpy.int64).reshape(-1, 2)
    self.breadths = numpy.asarray(breadths, dtype=float).reshape(-1, 1)

  def laid(self, garmentPoints, garmentNormals):
    normals = (garmentNormals[self.corners] * self.shares).sum(axis=1)
    return self.ofVertices(garmentPoints) + normals * self.lifts

  def breadth(self, points):
    return numpy.linalg.norm(points[self.ends[:, 0]] - points[self.ends[:, 1]], axis=1, keepdims=True)

  def rest(self, garmentPoints, garmentNormals):
    """Takes the garment as it is cut as the measure of a fold's full breadth."""
    points = self.laid(garmentPoints, garmentNormals)
    self.breadths = self.breadth(points)
    return points

  def points(self, garmentPoints, garmentNormals):
    points = self.laid(garmentPoints, garmentNormals)
    spread = self.breadth(points) / numpy.maximum(self.breadths, 1e-6)
    shown = numpy.where(self.breadths > 1e-6, numpy.clip((spread - gatheredAway) / (gatheredFrom - gatheredAway), 0.0, 1.0), 1.0)
    middles = points[(self.ends[:, 0] + self.ends[:, 1]) // 2]
    return middles + (points - middles) * shown

  def ofVertices(self, table):
    return (table[self.corners] * self.shares).sum(axis=1)

  def store(self, item):
    item["corners"] = [int(corner) for corner in self.corners.reshape(-1)]
    item["shares"] = [float(share) for share in self.shares.reshape(-1)]
    item["lifts"] = [float(lift) for lift in self.lifts.reshape(-1)]
    item["ends"] = [int(end) for end in self.ends.reshape(-1)]
    item["breadths"] = [float(breadth) for breadth in self.breadths.reshape(-1)]


def mixed(mixes):
  """Vertices that lie in a garment's own surface, each a mix of up to four of its vertices."""
  corners, shares = [], []
  for mix in mixes:
    if len(mix) > 4:
      raise ValueError(f"a vertex is a mix of {len(mix)} others; four are the most")
    spare = 4 - len(mix)
    corners.append([*mix, *[next(iter(mix))] * spare])
    shares.append([*mix.values(), *[0.0] * spare])
  return Riders(corners, shares, [0.0] * len(mixes), [(index, index) for index in range(len(mixes))], [0.0] * len(mixes))


def stored(item):
  return Riders(item["corners"], item["shares"], item["lifts"], item["ends"], item["breadths"])


def flapPlaces(flap):
  """A flap between two lines of places with the same number of points: hinged on the inner, lifted toward the outer."""
  inner = numpy.array(flap["inner"], dtype=float)
  outer = numpy.array(flap["outer"], dtype=float)
  if inner.shape != outer.shape:
    raise ValueError("a flap's inner and outer lines have the same number of points")
  steps = (len(inner) - 1) * flapAlong + 1
  along = numpy.linspace(0, len(inner) - 1, steps)
  places = []
  for at in along:
    first = min(int(at), len(inner) - 2)
    share = at - first
    ends = [line[first] * (1 - share) + line[first + 1] * share for line in (inner, outer)]
    for rung in range(flapAcross + 1):
      out = rung / flapAcross
      u, v = ends[0] * (1 - out) + ends[1] * out
      places.append((u, v, flap["lift"] * min(1.0, 0.25 + 1.5 * out)))
  across = flapAcross + 1
  faces = [(step * across + rung, step * across + rung + 1, (step + 1) * across + rung + 1, (step + 1) * across + rung)
           for step in range(steps - 1) for rung in range(flapAcross)]
  return places, faces


def draw(rig, garment, surfaces, data, points, normals, weights, paintColors):
  """Lays a garment's folds and flaps on it as the object <garment>.drawn; weights are its bone weights per vertex."""
  onGarment, faces, paints, biases, inked = lay(surfaces, data)
  name = garment.name.partition(".")[2]
  drawn = garments.garmentObject(rig, f"{name}.drawn", onGarment.rest(points, normals), faces, True)
  onGarment.store(drawn)
  drawn.data.attributes.new("shadeBias", "FLOAT", "POINT").data.foreach_set("value", biases)
  garments.inkEdges(drawn, inked)
  garments.skin(drawn, rig, weights(onGarment))
  garments.paintFaces(drawn, rig, paintColors, paints)
  return drawn


def lay(surfaces, data):
  """Lays what a garment's data draws on it: the shapes of folds, a later one over an earlier, and flaps. Returns the riders, their faces, the
  paint of each face, how far each vertex is turned from the light, and the edges to ink."""
  corners, shares, lifts, ends, faces, paints, biases, inked = [], [], [], [], [], [], [], []

  def place(surface, places, newFaces, paint, bias, across):
    biases.extend([bias] * len(places))
    first = len(corners)
    for index in range(first, first + len(places)):
      row = first + (index - first) // across * across
      ends.append((row, row + across - 1))
    faces.extend(tuple(first + corner for corner in face) for face in newFaces)
    paints.extend([paint] * len(newFaces))
    for u, v, lift in places:
      under, part = surface.under(u, v)
      corners.append(under)
      shares.append(part)
      lifts.append(lift)

  for piece, surface in surfaces.items():
    for order, fold in enumerate(folds.readFolds(data["folds"][piece])):
      places, foldFaces, across = folds.drawn(fold, surface.piece)
      black = fold.tone == 0
      place(surface, [(u, v, foldLift + liftPerFold * order) for u, v in places], foldFaces, data["folds"]["paint"] if black else data["paint"], fold.tone, across)
  for flap in data["flaps"]:
    sides = (1, -1) if flap["mirror"] else (1,)
    for side in sides:
      turned = {**flap, **{line: [[u * side, v] for u, v in flap[line]] for line in ("inner", "outer")}}
      places, flapFaces = flapPlaces(turned)
      first = len(corners)
      place(surfaces[flap["piece"]], places, flapFaces, flap["paint"], 0.0, 1)
      across = flapAcross + 1
      rows = len(places) // across
      rim = [first + rung for rung in range(across)] + [first + row * across + flapAcross for row in range(1, rows)] + [first + (rows - 1) * across + rung for rung in range(flapAcross - 1, -1, -1)]
      inked.extend(zip(rim, rim[1:]))
  return Riders(corners, shares, lifts, ends, [0.0] * len(corners)), faces, paints, biases, inked
