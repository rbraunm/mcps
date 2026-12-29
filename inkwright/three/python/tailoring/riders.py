import math
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc
from . import folds
from . import garments

foldLift = 0.004
liftPerFold = 0.0003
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
  """Vertices that go where a garment goes: each rides on one face, lifted off it by a little."""

  def __init__(self, corners, shares, lifts):
    self.corners = numpy.asarray(corners, dtype=numpy.int64).reshape(-1, 4)
    self.shares = numpy.asarray(shares, dtype=float).reshape(-1, 4, 1)
    self.lifts = numpy.asarray(lifts, dtype=float).reshape(-1, 1)

  def points(self, garmentPoints, garmentNormals):
    normals = (garmentNormals[self.corners] * self.shares).sum(axis=1)
    return self.ofVertices(garmentPoints) + normals * self.lifts

  def ofVertices(self, table):
    return (table[self.corners] * self.shares).sum(axis=1)

  def store(self, item):
    item["corners"] = [int(corner) for corner in self.corners.reshape(-1)]
    item["shares"] = [float(share) for share in self.shares.reshape(-1)]
    item["lifts"] = [float(lift) for lift in self.lifts.reshape(-1)]


def mixed(mixes):
  """Vertices that lie in a garment's own surface, each a mix of up to four of its vertices."""
  corners, shares = [], []
  for mix in mixes:
    if len(mix) > 4:
      raise ValueError(f"a vertex is a mix of {len(mix)} others; four are the most")
    spare = 4 - len(mix)
    corners.append([*mix, *[next(iter(mix))] * spare])
    shares.append([*mix.values(), *[0.0] * spare])
  return Riders(corners, shares, [0.0] * len(mixes))


def stored(item):
  return Riders(item["corners"], item["shares"], item["lifts"])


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
  onGarment, faces, paints, inked = lay(surfaces, data)
  name = garment.name.partition(".")[2]
  drawn = garments.garmentObject(rig, f"{name}.drawn", onGarment.points(points, normals), faces, True)
  onGarment.store(drawn)
  garments.inkEdges(drawn, inked)
  garments.skin(drawn, rig, weights(onGarment))
  garments.paintFaces(drawn, rig, paintColors, paints)
  return drawn


def lay(surfaces, data):
  """Lays what a garment's data draws on it: the shapes of folds, a later one over an earlier, and flaps. Returns the riders, their faces, the
  paint of each face and the edges to ink."""
  corners, shares, lifts, faces, paints, inked = [], [], [], [], [], []

  def place(surface, places, newFaces, paint):
    first = len(corners)
    faces.extend(tuple(first + corner for corner in face) for face in newFaces)
    paints.extend([paint] * len(newFaces))
    for u, v, lift in places:
      under, part = surface.under(u, v)
      corners.append(under)
      shares.append(part)
      lifts.append(lift)

  for piece, surface in surfaces.items():
    for order, fold in enumerate(folds.readFolds(data["folds"][piece])):
      places, foldFaces = folds.drawn(fold, surface.piece)
      place(surface, [(u, v, foldLift + liftPerFold * order) for u, v in places], foldFaces, data["folds"]["paint"])
  for flap in data["flaps"]:
    sides = (1, -1) if flap["mirror"] else (1,)
    for side in sides:
      turned = {**flap, **{line: [[u * side, v] for u, v in flap[line]] for line in ("inner", "outer")}}
      places, flapFaces = flapPlaces(turned)
      first = len(corners)
      place(surfaces[flap["piece"]], places, flapFaces, flap["paint"])
      across = flapAcross + 1
      rows = len(places) // across
      rim = [first + rung for rung in range(across)] + [first + row * across + flapAcross for row in range(1, rows)] + [first + (rows - 1) * across + rung for rung in range(flapAcross - 1, -1, -1)]
      inked.extend(zip(rim, rim[1:]))
  return Riders(corners, shares, lifts), faces, paints, inked
