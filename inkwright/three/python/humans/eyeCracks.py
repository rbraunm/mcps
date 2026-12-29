import numpy
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt
from . import skinDecal
from .drawnFace import curved

control = "cracks"
# The net of fine cracks over the white of an eye, in half eye distances: how far its cells lie apart, how thick its lines are, and how many are left out.
cellWidth, cellHeight = 0.075, 0.055
thinnest, thickest = 0.004, 0.011
missing = 0.1
margin = 0.08
seed = 7


def build(figure, points):
  """Cracks in the whites of the eyes, for people whose named faces ask for them: nothing at rest, drawn in as the rig's control says. Returns the object, or None."""
  if not any(control in face for face in figure.who.faces.values()):
    return None
  opening = numpy.concatenate([curved(points[name][:, [0, 2]]) for name in ("eyeUpper", "eyeLower")])
  low, high = opening.min(axis=0) - margin, opening.max(axis=0) + margin
  random = numpy.random.default_rng(seed)
  thin, full, faces = [], [], []
  for side in (1.0, -1.0):
    for start, end in net(low, high, random):
      if random.random() < missing:
        continue
      widths = random.uniform(thinnest, thickest, 2) / 2.0
      along = (end - start) / numpy.linalg.norm(end - start)
      across = numpy.array([-along[1], along[0]])
      first = len(thin)
      for place, width in ((start, widths[0]), (end, widths[1])):
        for sign in (1.0, -1.0):
          for made, share in ((thin, 0.0), (full, 1.0)):
            made.append(figure.own.onBall((place + across * width * sign * share) * (side, 1.0), above=1.35)[0])
      faces.append((first, first + 1, first + 3, first + 2))
  item = skinDecal.meshObject(f"{figure.who.name}.{control}", thin, faces, [figure.paint("ink")], figure.collections(), figure.rig)
  item["ink"] = "none"
  item.vertex_groups.new(name="head").add(list(range(len(thin))), 1.0, "REPLACE")
  item.shape_key_add(name="Basis")
  return item, full


def net(low, high, random):
  """The borders between the cells round unevenly scattered points."""
  counts = numpy.ceil((high - low) / (cellWidth, cellHeight)).astype(int)
  seeds = [low + (numpy.array([column + 0.5 * (row % 2), row]) + random.uniform(-0.42, 0.42, 2)) * (cellWidth, cellHeight)
    for row in range(counts[1] + 1) for column in range(counts[0] + 1)]
  corners, _, triangles, *_ = delaunay_2d_cdt([Vector(place) for place in seeds], [], [], 0, 1e-6)
  corners = numpy.array(corners)
  beside = {}
  for triangle in triangles:
    middle = circumcentre(*corners[list(triangle)])
    for one, other in zip(triangle, (*triangle[1:], triangle[0])):
      beside.setdefault((min(one, other), max(one, other)), []).append(middle)
  for middles in beside.values():
    if len(middles) == 2 and all((low <= middle).all() and (middle <= high).all() for middle in middles) and numpy.linalg.norm(middles[0] - middles[1]) > 1e-4:
      yield middles


def circumcentre(first, second, third):
  matrix = 2.0 * numpy.array([second - first, third - first])
  if abs(numpy.linalg.det(matrix)) < 1e-9:
    return (first + second + third) / 3.0
  return numpy.linalg.solve(matrix, [second @ second - first @ first, third @ third - first @ first])
