from locks import guides

section = ((-1.0, 0.0), (-0.5, 0.7), (0.5, 0.7), (1.0, 0.0), (0.5, -0.3), (-0.5, -0.3))
seams = (0, 3)
undersides = (4, 5)
undersideBias = -1.0


class LockMesh:
  """Points and faces of the cap and of every lock, with what each point belongs to."""

  def __init__(self):
    self.points = []
    self.polygons = []
    self.polygonPaints = []
    self.biases = []
    self.locks = []
    self.nodes = []
    self.onSeam = []

  def addCap(self, scalp, lift, paint):
    rings = ringsFromEdge(scalp.polygons, len(scalp.points))
    first = len(self.points)
    for point, normal, ring in zip(scalp.points, scalp.normals, rings):
      rise = min(1.0, 0.15 + 0.45 * ring)
      self.points.append(point + normal * (lift * scalp.radius * rise))
      self.biases.append(0.0)
      self.locks.append(-1)
      self.nodes.append(0)
      self.onSeam.append(False)
    for polygon in scalp.polygons:
      self.polygons.append(tuple(first + index for index in polygon))
      self.polygonPaints.append(paint)

  def addLock(self, lockIndex, guide):
    first = len(self.points)
    ringSize = len(section)
    rings = guides.nodeCount - 1
    for node in range(rings):
      for place, (aside, above) in enumerate(section):
        self.points.append(guide.points[node] + guide.acrosses[node] * (aside * guide.halfWidths[node]) + guide.faces[node] * (above * guide.thicknesses[node]))
        self.biases.append(undersideBias if place in undersides else guide.bias)
        self.locks.append(lockIndex)
        self.nodes.append(node)
        self.onSeam.append(place in seams)
    tip = len(self.points)
    self.points.append(guide.points[rings])
    self.biases.append(guide.bias)
    self.locks.append(lockIndex)
    self.nodes.append(rings)
    self.onSeam.append(True)
    polygons = [tuple(first + place for place in reversed(range(ringSize)))]
    for node in range(rings - 1):
      near = first + node * ringSize
      far = near + ringSize
      for place in range(ringSize):
        following = (place + 1) % ringSize
        polygons.append((near + place, near + following, far + following, far + place))
    last = first + (rings - 1) * ringSize
    for place in range(ringSize):
      polygons.append((last + place, last + (place + 1) % ringSize, tip))
    self.polygons += polygons
    self.polygonPaints += [guide.paint] * len(polygons)


def ringsFromEdge(polygons, pointCount):
  """For every point of an open surface, how many edges it is from the surface's boundary."""
  uses = {}
  neighbours = [set() for _ in range(pointCount)]
  for polygon in polygons:
    for index, following in zip(polygon, polygon[1:] + polygon[:1]):
      edge = (min(index, following), max(index, following))
      uses[edge] = uses.get(edge, 0) + 1
      neighbours[index].add(following)
      neighbours[following].add(index)
  rings = [None] * pointCount
  front = {index for edge, count in uses.items() if count == 1 for index in edge}
  ring = 0
  while front:
    for index in front:
      rings[index] = ring
    front = {neighbour for index in front for neighbour in neighbours[index] if rings[neighbour] is None}
    ring += 1
  unreached = rings.count(None)
  if unreached:
    raise ValueError(f"{unreached} points of the scalp are on no face")
  return rings
