import math
from locks import guides
from locks.drawnViews import everywhere

litParts = 6
darkParts = 4
underParts = 4
underShare = 0.35
rootShare = 0.3
# Where across a lock its fine lines run, and from where to where along it.
strokePlaces = (2, 4, 3)
strokeSpans = ((0.35, 0.75), (0.5, 0.85), (0.25, 0.6))
shiftSpan = 0.22
goldenShare = 0.61803
# How much of the swell the body under the locks takes part in.
bodyShare = 0.3


class LockMesh:
  """Points and faces of the cap and of every lock, with what each point belongs to."""

  def __init__(self):
    self.points = []
    self.polygons = []
    self.polygonPaints = []
    self.biases = []
    self.locks = []
    self.nodes = []
    self.lockCount = 0
    self.partShifts = []
    self.smallPaints = []
    self.views = []
    self.strokes = set()

  def addCap(self, scalp, cap):
    """The body of the hair: the scalp's own faces raised off the skin, in its paint above, in the under paint near the hairline from an azimuth on."""
    first = len(self.points)
    for point in scalp.points:
      outward = (point - scalp.centre).normalized()
      self.points.append(scalp.centre + outward * scalp.flowDistance(outward, cap["lift"], [part * bodyShare for part in cap["swell"]]))
      self.biases.append(cap["bias"])
      self.locks.append(-1)
      self.nodes.append(0)
    for polygon in scalp.polygons:
      self.polygons.append(tuple(first + index for index in polygon))
      corners = [scalp.points[index] - scalp.centre for index in polygon]
      height = sum(scalp.heightOf(scalp.points[index]) for index in polygon) / len(polygon)
      azimuth = max(abs(math.degrees(math.atan2(corner.x, -corner.y))) for corner in corners)
      under = height < cap["underHeight"] and azimuth > cap["underAzimuth"]
      self.polygonPaints.append(cap["underPaint"] if under else cap["paint"])
      self.partShifts.append(0.0)
      self.smallPaints.append(None)
      self.views.append(everywhere)

  def addLock(self, guide):
    """A solid between the lock's two edges: rounded on top, in its paint up to the border and in the dark one beyond, dark and flat below."""
    lockIndex = self.lockCount
    self.lockCount += 1
    first = len(self.points)
    ringSize = litParts + darkParts + underParts
    rings = guides.nodeCount - 1
    for node in range(rings):
      outer, inner, top = guide.outers[node], guide.inners[node], guide.tops[node]
      border = 1.0 - guide.darks[node]
      shares = [border * place / litParts for place in range(litParts)] + [border + (1.0 - border) * place / darkParts for place in range(darkParts + 1)]
      self.points += [outer.lerp(inner, share) + top * (4.0 * share * (1.0 - share)) for share in shares]
      for place in range(1, underParts):
        share = 1.0 - place / underParts
        self.points.append(outer.lerp(inner, share) - top * (4.0 * share * (1.0 - share) * underShare))
      self.nodes += [node] * ringSize
    self.points.append(guide.points[rings])
    self.nodes.append(rings)
    count = rings * ringSize + 1
    self.biases += [guide.bias] * count
    self.locks += [lockIndex] * count
    tip = first + count - 1
    shift = shiftSpan * (lockIndex * goldenShare % 1.0)
    plain = max(guide.darks) == 0.0
    for stroke in range(guide.strokes):
      place = strokePlaces[(stroke + lockIndex) % len(strokePlaces)]
      begins, ends = strokeSpans[(stroke + lockIndex) % len(strokeSpans)]
      chain = [first + node * ringSize + place for node in range(round(begins * rings), round(ends * rings))]
      self.strokes.update(zip(chain, chain[1:]))
    for node in range(rings):
      near = first + node * ringSize
      for place in range(ringSize):
        following = (place + 1) % ringSize
        corners = (near + place, near + following, near + ringSize + following, near + ringSize + place) if node < rings - 1 else (near + place, near + following, tip)
        self.polygons.append(corners[::-1] if guide.flipped else corners)
        lit = place < litParts or place == ringSize - 1 or plain or place >= litParts + darkParts and node < rootShare * rings
        self.polygonPaints.append(guide.paint if lit else guide.darkPaint)
        self.partShifts.append(shift if self.polygonPaints[-1] == guide.darkPaint else 0.0)
        self.smallPaints.append(guide.smallPaint)
        self.views.append(guide.seen)
