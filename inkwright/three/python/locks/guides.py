from mathutils import Vector
from mathutils.bvhtree import BVHTree
from locks.scalp import direction, eased

nodeCount = 26
lockParameters = ("name", "paint", "darkPaint", "knots", "thickness", "ride", "lift", "bias", "mirror", "group", "turned", "strokes", "grows", "smallPaint", "seen")
asDrawn = "as drawn"
# A lock higher than this above another (head radii) stands off it and is not lain on.
lyingReach = 0.25
settlingPasses = 3
rootDepth = 0.12
rootSpan = 0.3
rootPoint = 0.14
# A lock wider than this (head radii) bulges no further, or it would come up through the locks lying over it.
widestBulge = 0.45


class Guide:
  """One drawn lock at rest in the rig's space: at every node its outer edge, its inner edge, how much of it between them is dark, and which way its top faces."""

  def __init__(self, entry, hairData, scalp, order, mirrored):
    unknown = set(entry) - set(lockParameters)
    if unknown:
      raise ValueError(f"lock {entry.get('name')}: unknown parameters {sorted(unknown)}")
    settings = {**hairData["defaults"], **entry}
    missing = [name for name in lockParameters if name not in settings]
    if missing:
      raise ValueError(f"lock {entry.get('name')}: no value for {missing}")
    self.name = settings["name"] + (".mirror" if mirrored else "")
    self.group = settings["group"] + (".mirror" if mirrored else "")
    self.paint = settings["paint"]
    self.darkPaint = settings["darkPaint"]
    self.bias = settings["bias"]
    self.strokes = settings["strokes"]
    begins, ends = settings["seen"]
    self.seen = (-ends, -begins) if mirrored else (begins, ends)
    self.smallPaint = None if settings["smallPaint"] == asDrawn else settings["smallPaint"] or self.paint
    side = -1.0 if mirrored else 1.0

    def placed(place):
      azimuth, elevation, reach = place
      return direction(side * azimuth, elevation) * (1.0 + (reach - 1.0) * hairData["volume"])

    knots = settings["knots"]
    if len(knots) < 3:
      raise ValueError(f"lock {self.name}: {len(knots)} knots are no curve")
    outers, inners = lengthened(through([placed(knot[0]) for knot in knots]), through([placed(knot[1]) for knot in knots]), 1.0 + (hairData["length"] - 1.0) * settings["grows"])
    darks = through([Vector((knot[2], 0.0, 0.0)) for knot in knots])
    self.outers, self.inners, self.darks, self.tops, self.points = [], [], [], [], []
    for node, (outer, inner, dark) in enumerate(zip(outers, inners, darks, strict=True)):
      share = node / (nodeCount - 1)
      raised = settings["ride"] + settings["lift"] * share * share + order - rootDepth * (1.0 - eased(share / rootSpan))
      outer, inner = (edge + edge.normalized() * raised for edge in (outer, inner))
      slack = 0.5 * (1.0 - eased(share / rootPoint))
      outer, inner = outer.lerp(inner, slack), inner.lerp(outer, slack)
      self.outers.append(scalp.centre + outer * scalp.radius)
      self.inners.append(scalp.centre + inner * scalp.radius)
      self.darks.append(min(1.0, max(0.0, dark.x)))
      self.points.append((self.outers[-1] + self.inners[-1]) / 2.0)
    facing = (self.points[nodeCount // 4] - scalp.centre) * (-1.0 if settings["turned"] else 1.0)
    turns = []
    for node in range(nodeCount):
      along = self.points[min(nodeCount - 1, node + 1)] - self.points[max(0, node - 1)]
      across = self.inners[node] - self.outers[node]
      top = across.cross(along)
      # Where a lock has no width, at its root and its tip, its top faces as it does beside it.
      if top.length < 1e-9:
        top = facing.copy()
      turns.append(top.dot(facing))
      if top.dot(facing) < 0:
        top.negate()
      top.normalize()
      facing = top
      self.tops.append(top * (min(across.length, widestBulge * scalp.radius) * settings["thickness"]))
    self.flipped = turns[nodeCount // 4] < 0


def lengthened(outers, inners, length):
  """The two edges of a lock grown longer or cut shorter: its middle line ends earlier or later on the same curve, and it still narrows to its point there."""
  middles = [(outer + inner) / 2.0 for outer, inner in zip(outers, inners, strict=True)]
  grownOuters, grownInners = [], []
  for node, (outer, inner) in enumerate(zip(outers, inners, strict=True)):
    where = node * length
    before = min(nodeCount - 2, int(where))
    middle = middles[before] + (middles[before + 1] - middles[before]) * (where - before)
    half = (inner - outer) / 2.0
    grownOuters.append(middle - half)
    grownInners.append(middle + half)
  return grownOuters, grownInners


def through(places):
  """A smooth curve through the places, as nodeCount points evenly spread between the first and the last."""
  last = len(places) - 1
  slopes = [(places[min(last, index + 1)] - places[max(0, index - 1)]) / (min(last, index + 1) - max(0, index - 1)) for index in range(last + 1)]
  points = []
  for node in range(nodeCount):
    where = last * node / (nodeCount - 1)
    index = min(last - 1, int(where))
    t = where - index
    points.append(places[index] * (2 * t ** 3 - 3 * t ** 2 + 1) + slopes[index] * (t ** 3 - 2 * t ** 2 + t) + places[index + 1] * (3 * t ** 2 - 2 * t ** 3) + slopes[index + 1] * (t ** 3 - t ** 2))
  return points


def locksOf(hairData, scalp):
  """Every lock of a head of hair; a later one lies over an earlier one."""
  guides = []
  for index, entry in enumerate(hairData["locks"]):
    order = hairData["step"] * index
    for mirrored in (False, True) if entry.get("mirror", hairData["defaults"].get("mirror")) else (False,):
      guides.append(Guide(entry, hairData, scalp, order, mirrored))
  if hairData["clearance"]:
    stack(guides, scalp, hairData["clearance"] * scalp.radius)
  return guides


def stack(guides, scalp, clearance):
  """Lifts every lock clear of the earlier ones it lies on, so that none of another paint comes up through it; locks never seen together do not touch."""
  lying = []
  for guide in guides:
    raises = []
    for outer, inner, top in zip(guide.outers, guide.inners, guide.tops, strict=True):
      needed = 0.0
      for place in (outer, outer.lerp(inner, 0.25), outer.lerp(inner, 0.5), outer.lerp(inner, 0.75), inner):
        away = place - scalp.centre
        outward = away.normalized()
        reach = lyingReach * scalp.radius
        for earlier, tree in lying:
          sameSheet = earlier.paint == guide.paint and max(guide.darks) == 0.0
          if sameSheet or earlier.seen[1] <= guide.seen[0] or guide.seen[1] <= earlier.seen[0]:
            continue
          point, _, _, _ = tree.ray_cast(scalp.centre + outward * (away.length + reach), -outward, reach + clearance)
          if point is not None:
            needed = max(needed, (point - scalp.centre).length + clearance - away.length)
      raises.append(needed)
    raises = [max(raises[max(0, node - 2):node + 3]) for node in range(nodeCount)]
    for _ in range(settlingPasses):
      raises = [sum(raises[max(0, node - 1):node + 2]) / len(raises[max(0, node - 1):node + 2]) for node in range(nodeCount)]
    for edges in (guide.outers, guide.inners, guide.points):
      for node, raised in enumerate(raises):
        edges[node] = edges[node] + (edges[node] - scalp.centre).normalized() * raised
    surface = [place for outer, inner, top in zip(guide.outers, guide.inners, guide.tops, strict=True) for place in (outer, outer.lerp(inner, 0.25) + top * 0.75, outer.lerp(inner, 0.5) + top, outer.lerp(inner, 0.75) + top * 0.75, inner)]
    faces = [(row * 5 + place, row * 5 + place + 1, row * 5 + place + 6, row * 5 + place + 5) for row in range(nodeCount - 1) for place in range(4)]
    lying.append((guide, BVHTree.FromPolygons(surface, faces)))
