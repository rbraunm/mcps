import numpy


class Subdivision:
  """One Catmull-Clark step on a mesh of quads as plain index work, so it can be run on every simulated frame. Open
  borders and creases (pairs of vertices) stay curves of their own; where one ends or several meet is a corner."""

  def __init__(self, faces, vertexCount, creases):
    faces = numpy.asarray(faces, dtype=numpy.int64)
    if faces.ndim != 2 or faces.shape[1] != 4:
      raise ValueError("only quads are subdivided")
    self.faces = faces
    self.vertexCount = vertexCount
    starts = faces.reshape(-1)
    ends = numpy.roll(faces, -1, axis=1).reshape(-1)
    pairs = numpy.sort(numpy.stack([starts, ends], axis=1), axis=1)
    self.edges, edgeOfCorner, uses = numpy.unique(pairs, axis=0, return_inverse=True, return_counts=True)
    edgeOfCorner = edgeOfCorner.reshape(-1, 4)
    if uses.max() > 2:
      raise ValueError("an edge has more than two faces")
    self.edgeOfCorner = edgeOfCorner
    self.isBorder = uses == 1
    self.openBorder = numpy.zeros(vertexCount + len(self.edges) + len(faces), dtype=bool)
    self.openBorder[self.edges[self.isBorder].reshape(-1)] = True
    self.openBorder[vertexCount + numpy.nonzero(self.isBorder)[0]] = True
    keys = self.edges[:, 0] * vertexCount + self.edges[:, 1]
    wanted = numpy.sort(numpy.asarray(creases, dtype=numpy.int64).reshape(-1, 2), axis=1)
    wantedKeys = wanted[:, 0] * vertexCount + wanted[:, 1]
    found = numpy.minimum(numpy.searchsorted(keys, wantedKeys), len(keys) - 1)
    if (keys[found] != wantedKeys).any():
      raise ValueError("a crease is not an edge of the mesh")
    self.isBorder[found] = True
    middles = vertexCount + found
    self.fineCreases = numpy.concatenate([numpy.stack([wanted[:, 0], middles], axis=1), numpy.stack([middles, wanted[:, 1]], axis=1)])
    borderEdges = self.edges[self.isBorder]
    self.onBorder = numpy.zeros(vertexCount, dtype=bool)
    self.onBorder[borderEdges.reshape(-1)] = True
    self.faceUses = numpy.bincount(starts, minlength=vertexCount).astype(numpy.float64)
    self.edgeUses = numpy.bincount(self.edges.reshape(-1), minlength=vertexCount).astype(numpy.float64)
    if (self.faceUses == 0).any():
      raise ValueError("a vertex has no face")
    self.borderEdges = borderEdges
    borderUses = numpy.bincount(borderEdges.reshape(-1), minlength=vertexCount)
    self.isCorner = self.onBorder & ((self.faceUses == 1) | (borderUses != 2))
    edgeStart = vertexCount
    faceStart = vertexCount + len(self.edges)
    faceIndex = faceStart + numpy.arange(len(faces))
    corner = faces.reshape(-1)
    following = edgeStart + edgeOfCorner.reshape(-1)
    preceding = edgeStart + numpy.roll(edgeOfCorner, 1, axis=1).reshape(-1)
    self.fineFaces = numpy.stack([corner, following, numpy.repeat(faceIndex, 4), preceding], axis=1)
    self.fineCount = faceStart + len(faces)

  def gathered(self, index, values, count):
    total = numpy.zeros((count, values.shape[1]))
    for column in range(values.shape[1]):
      total[:, column] = numpy.bincount(index, weights=values[:, column], minlength=count)
    return total

  def linear(self, values):
    """Values on the finer mesh, halfway between their neighbours."""
    return numpy.concatenate([values, values[self.edges].mean(axis=1), values[self.faces].mean(axis=1)])

  def smooth(self, points):
    """Points on the finer mesh, rounded; open borders stay curves of their own and their corners stay."""
    facePoints = points[self.faces].mean(axis=1)
    middles = points[self.edges].mean(axis=1)
    aroundEdge = self.gathered(self.edgeOfCorner.reshape(-1), numpy.repeat(facePoints, 4, axis=0), len(self.edges))
    edgePoints = numpy.where(self.isBorder[:, None], middles, middles / 2 + aroundEdge / 4)
    faceMean = self.gathered(self.faces.reshape(-1), numpy.repeat(facePoints, 4, axis=0), self.vertexCount) / self.faceUses[:, None]
    edgeMean = self.gathered(self.edges.reshape(-1), numpy.repeat(middles, 2, axis=0), self.vertexCount) / self.edgeUses[:, None]
    count = self.edgeUses[:, None]
    inner = (faceMean + 2 * edgeMean + (count - 3) * points) / count
    borderMean = self.gathered(self.borderEdges.reshape(-1), numpy.repeat(points[self.borderEdges].mean(axis=1), 2, axis=0), self.vertexCount) / 2
    moved = numpy.where(self.onBorder[:, None], points / 2 + borderMean / 2, inner)
    moved = numpy.where(self.isCorner[:, None], points, moved)
    return numpy.concatenate([moved, edgePoints, facePoints])


class Refinement:
  """Some Catmull-Clark steps in a row."""

  def __init__(self, faces, vertexCount, steps, creases):
    self.levels = []
    for step in range(steps):
      level = Subdivision(faces, vertexCount, creases)
      creases = level.fineCreases
      self.levels.append(level)
      faces, vertexCount = level.fineFaces, level.fineCount
    self.faces = faces
    self.count = vertexCount

  def linear(self, values):
    for level in self.levels:
      values = level.linear(values)
    return values

  def smooth(self, points):
    for level in self.levels:
      points = level.smooth(points)
    return points

  def ofFaces(self, values):
    for level in self.levels:
      values = numpy.repeat(values, 4, axis=0)
    return values


def normals(points, faces):
  """Unit vertex normals of a quad mesh."""
  across = numpy.cross(points[faces[:, 2]] - points[faces[:, 0]], points[faces[:, 3]] - points[faces[:, 1]])
  total = numpy.zeros_like(points)
  for corner in range(4):
    for axis in range(3):
      total[:, axis] += numpy.bincount(faces[:, corner], weights=across[:, axis], minlength=len(points))
  return total / numpy.maximum(numpy.linalg.norm(total, axis=1, keepdims=True), 1e-12)
