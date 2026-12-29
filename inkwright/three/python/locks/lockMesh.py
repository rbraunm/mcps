import math
from mathutils import Matrix
from mathutils.bvhtree import BVHTree
from locks import guides
from locks.scalp import direction

litParts = 8
darkParts = 5
cutLength = 30
cutWidth = 5
cutHeight = 0.04
cutReach = 4.0
bodyDepth = 0.45
bridgeLimit = 0.25
darkRoot = math.radians(225)
slimmest = math.radians(4)


class LockMesh:
  """Points and faces of the cap and of every lock, with what each point belongs to."""

  def __init__(self):
    self.points = []
    self.polygons = []
    self.polygonPaints = []
    self.biases = []
    self.locks = []
    self.nodes = []
    self.drawn = []
    self.details = []
    self.spines = []

  def addCap(self, scalp, cap):
    """The body of the hair: the scalp's own faces raised off the skin, in its paint above, in the under paint near the hairline from an azimuth on."""
    first = len(self.points)
    for point in scalp.points:
      outward = (point - scalp.centre).normalized()
      self.points.append(scalp.centre + outward * scalp.massDistance(outward, cap["lift"]))
      self.biases.append(cap["bias"])
      self.locks.append(-1)
      self.nodes.append(0)
      self.drawn.append(False)
      self.details.append(0.0)
    for polygon in scalp.polygons:
      self.polygons.append(tuple(first + index for index in polygon))
      corners = [scalp.points[index] - scalp.centre for index in polygon]
      height = sum(scalp.heightOf(scalp.points[index]) for index in polygon) / len(polygon)
      azimuth = max(abs(math.degrees(math.atan2(corner.x, -corner.y))) for corner in corners)
      under = height < cap["underHeight"] and azimuth > cap["underAzimuth"]
      self.polygonPaints.append(cap["underPaint"] if under else cap["paint"])

  def addLock(self, lockIndex, guide):
    """A solid swept along the guide: all in the lock's paint at the root, then its inner side and a band up its under edge in the dark one."""
    self.spines.append(guide.points)
    first = len(self.points)
    ringSize = litParts + darkParts
    rings = guides.nodeCount - 1
    band = math.acos(1.0 - 2.0 * guide.dark)
    for node in range(rings):
      share = guide.darks[node]
      darkFrom = darkRoot + (math.pi - band - darkRoot) * share
      darkTo = darkRoot + slimmest + (2.0 * math.pi - guide.rim - darkRoot - slimmest) * share
      for place in range(ringSize):
        angle = darkTo - 2.0 * math.pi + (darkFrom - darkTo + 2.0 * math.pi) * place / litParts if place <= litParts else darkFrom + (darkTo - darkFrom) * (place - litParts) / darkParts
        aside = guide.acrosses[node] * (-math.cos(angle) * guide.under * guide.halfWidths[node])
        self.points.append(guide.points[node] + aside + guide.faces[node] * (math.sin(angle) * guide.thicknesses[node]))
        self.nodes.append(node)
    self.points.append(guide.points[rings])
    self.nodes.append(rings)
    count = rings * ringSize + 1
    self.biases += [guide.bias] * count
    self.locks += [lockIndex] * count
    self.drawn += [False] * count
    self.details += [0.0] * count
    tip = first + count - 1
    for node in range(rings):
      near = first + node * ringSize
      for place in range(ringSize):
        following = (place + 1) % ringSize
        corners = (near + place, near + following, near + ringSize + following, near + ringSize + place) if node < rings - 1 else (near + place, near + following, tip)
        self.polygons.append(corners if guide.under > 0 else corners[::-1])
        self.polygonPaints.append(guide.paint if place < litParts or guide.darks[node] == 0.0 else guide.darkPaint)
    root = tuple(first + place for place in range(ringSize))
    self.polygons.append(root[::-1] if guide.under > 0 else root)
    self.polygonPaints.append(guide.paint)

  def addCuts(self, cuts, scalp, lift):
    """Draws each cut as a blade of dark paint lying on the hair below its free tips: the area between two curves with the same ends. It swings with the one lock that carries most of it."""
    onBody = [(point - scalp.centre).length < scalp.massDistance((point - scalp.centre).normalized(), lift) + bodyDepth * scalp.radius for point in self.points]
    body = [polygon for polygon in self.polygons if all(onBody[index] for index in polygon)]
    tree = BVHTree.FromPolygons(self.points, body)
    owners = [self.locks[polygon[0]] for polygon in body]
    for cut in cuts:
      self.addCut(cut, scalp, tree, owners)

  def addCut(self, cut, scalp, tree, owners):
    start, end = direction(*cut["from"]), direction(*cut["tip"])
    pole = start.cross(end).normalized()
    length = start.angle(end)
    first = len(self.points)
    outwards, heights, under = [], [], []
    for along in range(cutLength + 1):
      share = along / cutLength
      edges = [curve(share, length, cut[side]) for side in ("outer", "inner")]
      for across in range(cutWidth + 1):
        ahead, aside = (edges[0][axis] + (edges[1][axis] - edges[0][axis]) * across / cutWidth for axis in range(2))
        onPath = Matrix.Rotation(ahead, 3, pole) @ start
        outward = onPath * math.cos(aside) + pole * math.sin(aside)
        point, _, polygon, _ = tree.ray_cast(scalp.centre + outward * (cutReach * scalp.radius), -outward)
        if point is None:
          raise ValueError(f"cut {cut['name']} leaves the hair")
        under.append(owners[polygon])
        outwards.append(outward)
        heights.append((point - scalp.centre).length)
        self.biases.append(cut["bias"])
        self.drawn.append(True)
        self.details.append(cut["detail"])
    for outward, height in zip(outwards, bridged(heights, bridgeLimit * scalp.radius), strict=True):
      self.points.append(scalp.centre + outward * (height + cutHeight * scalp.radius))
    row = cutWidth + 1
    carrier = max(sorted(set(under)), key=under.count)
    self.locks += [carrier] * len(under)
    for along in range(cutLength + 1):
      middle = self.points[first + along * row + row // 2]
      self.nodes += [0 if carrier < 0 else min(range(guides.nodeCount), key=lambda node: (self.spines[carrier][node] - middle).length)] * row
    for along in range(cutLength):
      for across in range(cutWidth):
        corner = first + along * row + across
        self.polygons.append((corner, corner + 1, corner + row + 1, corner + row))
        self.polygonPaints.append(cut["paint"])


def curve(share, length, handle):
  """A point of the quadratic curve from the cut's start to its end: radians along the cut and to its left."""
  bend = 2.0 * share * (1.0 - share)
  return bend * handle[0] * length + share * share * length, bend * math.radians(handle[1])


def bridged(heights, limit):
  """The heights of a cut's grid without the dips where it crosses from lock to lock."""
  row = cutWidth + 1
  rows = len(heights) // row
  def near(values, along, across, reach=1):
    return [values[a * row + b] for a in range(max(0, along - reach), min(rows, along + reach + 1)) for b in range(max(0, across - reach), min(row, across + reach + 1))]
  raised = [max(near(heights, along, across, 2)) for along in range(rows) for across in range(row)]
  for _ in range(4):
    raised = [sum(values) / len(values) for values in (near(raised, along, across) for along in range(rows) for across in range(row))]
  return [min(max(smoothed, height), height + limit) for smoothed, height in zip(raised, heights)]
