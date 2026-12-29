import dataclasses
import numpy
from . import bySize, faceMoves, meshData, skinDecal
from .drawnFace import alongPath, curved, outward
from .shape import smoothStep

stationSpacing = 0.03
lift = 0.0008
faintest = 0.05
# The lines of an eye, along its own opening from the nose outward: how far along, and how thick there.
lashTail = (0.14, 0.045)
lashAlong = (0.0, 0.06, 0.16, 0.3, 0.55, 0.8, 0.9, 0.95, 1.0)
lashThickness = (0.012, 0.034, 0.045, 0.043, 0.047, 0.05, 0.046, 0.032, 0.0)
lowerAlong = (0.0, 0.1, 0.35, 0.6, 0.75, 0.88, 1.0)
lowerThickness = (0.0, 0.004, 0.01, 0.016, 0.03, 0.045, 0.0)
foldShares = (0.05, 0.97)
foldAlong = (0.0, 0.12, 0.3, 0.55, 0.8, 1.0)
foldAbove = (0.1, 0.07, 0.055, 0.065, 0.07, 0.07)
foldThickness = (0.0, 0.028, 0.026, 0.02, 0.018, 0.0)
shadowAlong = (0.0, 0.1, 0.4, 0.8, 1.0)
shadowDepth = (0.02, 0.07, 0.07, 0.065, 0.02)
lidOverlap = 0.006
eyeStations = 40
cornerReach, cornerPoint = 0.08, 0.03
evening = 10
eyeward = 0.003
# From where along the brow, in half eye distances from the middle, it can come down on the lid, and from where it does so fully.
settles = (0.4, 1.0)
bearing = 3
# What carries a face seen small: the least width in pixels, how much heavier it grows than the head shrinks, and which edge stays in place.
browSmall = {"least": 2.6, "grow": 0.65, "holds": "middle"}
lashSmall = {"least": 2.0, "grow": 0.8, "holds": "lower"}
droppedSmall = {"least": 0.0, "grow": 0.0, "holds": "middle"}


@dataclasses.dataclass
class Strip:
  """One ribbon: its two edges, how a place on them comes to lie on the head, which way it faces (along the skin when None, or the camera), how far above the skin, what it moves with, how it changes with size, between which shares of its length it is straight in depth, and the direction of the light that lights it."""
  paint: str
  upper: object
  lower: object
  onSkin: object
  facing: object = None
  raised: float = 1.0
  tiedTo: object = None
  small: dict = dataclasses.field(default_factory=lambda: droppedSmall)
  straight: object = None
  litFrom: object = None
  name: str = ""


def featurePoints(figure):
  """The rows of points of brows, eyes and mouth where this person's sliders put them."""
  return faceMoves.moved(figure.drawn["points"], {name: figure.who.sliders.get(name, 0.0) for name in faceMoves.moves})


def build(figure, plain):
  """What is drawn on the face: brows, lash lines, the mouth, nostrils and creases, each a thin shape on the skin that moves with it. Marks are given on the plain head; the skin says where they lie on this person's, and there they are drawn, so that a stroke stays even whatever the sliders did. Brows and eyes lie where the sliders put them."""
  sliders, own = figure.who.sliders, figure.own
  points = featurePoints(figure)
  brows = layMarks(figure, "brows", mirroredStrips(Strip("brow", *stationed(points["browUpper"], points["browLower"]), own.fromAround, small=browSmall)) + browEnds(points["browUpper"], points["browLower"], sliders["lineBrowEnds"], own))
  strips = eyeStrips(points["eyeUpper"][:, [0, 2]], points["eyeLower"][:, [0, 2]], sliders["lidLine"], sliders["lowerLidLine"], own, [figure.topology.lidMargin(side) for side in ("L", "R")])
  throat = []
  for mark in figure.drawn["marks"]:
    amount = sliders[mark["amount"]] if "amount" in mark else 1.0
    if amount < 0.0:
      raise ValueError(f"{figure.who.name}: {mark['amount']} is {amount}; what is drawn cannot be less than nothing")
    if amount >= faintest:
      fromSide = mark.get("view") == "side"
      edges = edgesOf(plain, own, mark, amount, fromSide)
      if fromSide:
        edges = [numpy.insert(edge, 0, 1.0, axis=1) for edge in edges]
      onSkin = own.fromSide if fromSide else own.onSkin
      laid = throat if mark.get("view") == "throat" else strips
      laid += mirroredStrips(Strip(mark["paint"], *edges, onSkin, mark.get("faces"), mark.get("lift", 1.0), tieOf(mark, edges), mark.get("small", droppedSmall), mark.get("straight"), mark.get("litFrom"), mark["name"]), mark["mirror"])
  ink = layMarks(figure, "ink", strips)
  if throat:
    layMarks(figure, "throat", throat, onHead=False)
  return ink, (brows, onLids(brows, points, sliders["lidLine"], own))


def onLids(brows, points, weight, own):
  """Where the drawn brows lie when they rest on the upper lash line as far as the outer corner, as one wedge; the inner ends stay, the skin under them too."""
  lid = curved(points["eyeUpper"][:, [0, 2]])
  lash = numpy.concatenate([lid, lid[-1:] + lashTail]) + (0.0, max(lashThickness) * weight)
  low = points["browLower"]
  settled = meshData.readCoordinates(brows.data)
  across = numpy.abs((settled[:, 0] - own.origin[0]) / own.unit)
  gap = numpy.interp(across, low[:, 0], low[:, 2]) - numpy.interp(across, lash[:, 0], lash[:, 1])
  # It slides down as it is: the ridge it leaves stands before the lid it comes to, and pressed onto the lid it would wrinkle.
  settled[:, 2] -= gap * smoothStep(*settles, across) * own.unit
  return settled


def tieOf(mark, edges):
  """What of the skin a mark moves with when it is not the skin under it: the skin a little above its middle line, or for a mark tied as one its first point."""
  if "tiedAbove" not in mark:
    return None
  middle = (edges[0] + edges[1]) / 2.0 + mark["tiedAbove"]
  return numpy.repeat(middle[:1], len(middle), axis=0) if mark.get("tiedAsOne", False) else middle


def browEnds(upper, lower, amount, own):
  """The brow's frayed ends, grown out of its own shape: strands that run on past the outer tip, and two that curl up beside the thick inner end."""
  if amount < faintest:
    return []
  middle = (upper + lower) / 2.0
  thick = numpy.linalg.norm(upper[1] - lower[1])
  outer = middle[-1] - middle[-3]
  outer /= numpy.linalg.norm(outer)
  rise = numpy.array([0.0, 0.0, 1.0])
  strands = [([edge[-4] * 0.8 + middle[-4] * 0.2, edge[-2] * 0.8 + middle[-2] * 0.2, middle[-1] + (outer * reach + rise * lean) * thick], width)
    for edge, reach, lean, width in ((upper, 0.35, 0.28, 0.2), (middle, 0.62, 0.0, 0.22), (lower, 0.3, -0.24, 0.24))]
  inward = numpy.array([-1.0, 0.0, 0.0])
  strands.append(([upper[2], upper[1], upper[0] + inward * thick * 0.02 + rise * thick * 0.26], 0.22))
  strips = []
  for path, width in strands:
    edges = lineEdges(own, curved(path), width * thick * numpy.sqrt(amount), (0.25, 0.75), (1.0, 1.0))
    strips += mirroredStrips(Strip("brow", *edges, own.fromAround, raised=1.3))
  # The fold of the frown comes down beside the brow's root and runs into its lower corner: one dark shape.
  fold = [upper[0] + (rise * 0.62 - inward * 0.3) * thick, upper[0] + (rise * 0.16 + inward * 0.3) * thick,
    (upper[0] + lower[0]) / 2.0 + (inward * 0.38 + rise * 0.05) * thick, lower[0] + (inward * 0.22 + rise * 0.02) * thick, lower[2]]
  edges = lineEdges(own, curved(fold), 0.4 * thick * numpy.sqrt(amount), (0.45, 0.0), (0.5, 0.9, 1.1, 1.3, 1.0))
  return strips + mirroredStrips(Strip("brow", *edges, own.fromAround, raised=1.3))


def eyeStrips(upperLid, lowerLid, weight, lowerWeight, own, margins):
  """The lines of the eye, drawn along this person's own opening: the heavy upper lash line running out past the corner, the lower one that thickens toward it, the fold of the lid, and the shadow the lid throws on the ball."""
  upperLid, lowerLid = curved(upperLid), curved(lowerLid)
  shares = numpy.linspace(0.0, 1.0, eyeStations)

  def along(ends, values, scale=1.0):
    return numpy.stack([numpy.zeros(eyeStations), numpy.interp(shares, ends, values) * scale], axis=1)

  lash = alongPath(numpy.concatenate([upperLid, upperLid[-1:] + lashTail]), shares)
  lower = alongPath(numpy.concatenate([lowerLid, lowerLid[-1:] + lashTail]), shares)
  fold = alongPath(upperLid, numpy.linspace(*foldShares, eyeStations)) + along(foldAlong, foldAbove) + along(lashAlong, lashThickness, weight)
  upper = alongPath(upperLid, shares)
  shadow = upper - along(shadowAlong, shadowDepth)
  shadow[:, 1] = numpy.maximum(shadow[:, 1], numpy.interp(shadow[:, 0], lowerLid[:, 0], lowerLid[:, 1]))
  strips = [("ink", lash + along(lashAlong, lashThickness, weight), lash - (0.0, lidOverlap), own.onSkin, lashSmall, 1.6),
    ("ink", lower + (0.0, lidOverlap), lower - along(lowerAlong, lowerThickness, lowerWeight), own.onSkin, droppedSmall, 1.4),
    ("ink", fold + along(foldAlong, foldThickness, 0.5), fold - along(foldAlong, foldThickness, 0.5), own.onSkin, droppedSmall, 1.0),
    ("eyeShade", upper + (0.0, 0.03), shadow, own.onBall, droppedSmall, 0.0),
    ("eyeCorner", *cornerOf(upperLid, lowerLid), own.onBall, droppedSmall, 0.0)]
  # The lash line hangs on the lid's edge as a whole; tied to the skin it covers, it would stretch over the eye when the lid comes down. The shadow's lower edge stays with the lower lid, or it would come out under a shut eye.
  made = []
  for side, margin in zip((1.0, -1.0), margins):
    for index, (paint, above, below, onSkin, small, raised) in enumerate(strips):
      ties = {0: LidTies(own, margin, lash), 3: LidTies(own, margin, upper, below=numpy.stack([shadow[:, 0], numpy.interp(shadow[:, 0], lowerLid[:, 0], lowerLid[:, 1])], axis=1))}.get(index)
      made.append(Strip(paint, above * (side, 1.0), below * (side, 1.0), onSkin, raised=raised, tiedTo=ties, small=small))
  return made


def cornerOf(upperLid, lowerLid):
  """The flesh in the inner corner, ending in a point on the white."""
  ends = [numpy.concatenate([path[:1], alongPath(path, numpy.linspace(0.0, share, 8))[1:]]) for path, share in ((upperLid, cornerReach * 0.6), (lowerLid, cornerReach))]
  tip = (ends[0][-1] + ends[1][-1]) / 2.0 + (cornerPoint, 0.0)
  return numpy.concatenate([ends[0], tip[None]]), numpy.concatenate([ends[1], tip[None]])


class LidTies:
  """Points held by the edge of a lid: per station, for its upper edge and for the rest, two neighbouring vertices of the lid's margin and the share of the second."""

  def __init__(self, own, margin, path, below=None):
    self.top = self.along(own, margin, path)
    self.rest = self.top if below is None else self.along(own, margin, below)

  @staticmethod
  def along(own, margin, path):
    flat = numpy.abs(own.places[margin][:, [0]]), own.places[margin][:, [2]]
    edge = numpy.concatenate(flat, axis=1)
    starts, ends = edge, numpy.roll(edge, -1, axis=0)
    held = []
    for point in path:
      along = ends - starts
      shares = numpy.clip(((point - starts) * along).sum(axis=1) / (along * along).sum(axis=1), 0.0, 1.0)
      nearest = numpy.linalg.norm(starts + along * shares[:, None] - point, axis=1).argmin()
      held.append((margin[nearest], margin[(nearest + 1) % len(margin)], shares[nearest]))
    return held


def edgesOf(plain, own, mark, amount, fromSide):
  """The upper and lower edge of a mark on the person's own head, drawn this heavily (a line below 1 is shorter as well as thinner); places are in the front view (across, up), in the side view (forward, up) when the mark says so, on the throat seen from the front and then kept in space, because the chin of another head may hide it, or in space (across, forward, up)."""
  if mark.get("view") == "throat":
    mark = {**mark, **{part: inSpace(plain, mark[part]) for part in ("line", "upper", "lower") if part in mark}}
  if "line" in mark:
    path = curved(mark["line"]) if mark["curved"] else numpy.array(mark["line"], dtype=float)
    path = alongPath(path, numpy.linspace(0.0, min(1.0, amount), 2 * stationCount(path)))
    path, width, swell = carried(plain, own, path, fromSide), mark["width"] * numpy.sqrt(amount), mark.get("swell", (1.0, 1.0))
    return lineEdges(own, path, width, mark["taper"], swell)
  upper, lower = (carried(plain, own, edge, fromSide) for edge in stationed(*(numpy.array(mark[edge], dtype=float) for edge in ("upper", "lower"))))
  return lower + (upper - lower) * amount, lower


def inSpace(plain, path):
  """Places of the front view as places in space on the plain head."""
  points = [plain.fromFront(*place)[0] for place in alongPath(path, numpy.linspace(0.0, 1.0, stationCount(numpy.array(path))))]
  return (numpy.array(points) - plain.origin) / plain.unit * outward


def carried(plain, own, path, fromSide):
  """A path on the plain head as the skin carries it to the person's, evened out, in the same view."""
  places = [plain.fromSide(numpy.array([1.0, *place])) if fromSide else plain.onSkin(place) for place in path]
  binding = plain.skin.bind([point for point, _ in places], plain.coordinates)
  moved = (binding.follow(own.coordinates) - own.origin) / own.unit * outward
  moved = evened(moved)
  return moved[:, 1:] if fromSide else moved if path.shape[1] == 3 else moved[:, [0, 2]]


def stationed(upper, lower):
  shares = numpy.linspace(0.0, 1.0, stationCount(max((upper, lower), key=pathLength)))
  return alongPath(upper, shares), alongPath(lower, shares)


def mirroredStrips(strip, mirror=True):
  turned = numpy.ones(strip.upper.shape[1])
  turned[0] = -1.0
  other = dataclasses.replace(strip, upper=strip.upper * turned, lower=strip.lower * turned, tiedTo=None if strip.tiedTo is None else strip.tiedTo * turned)
  return [strip, other] if mirror else [strip]


def evened(rows):
  """The rows with every one but the ends drawn toward its neighbours a few times."""
  rows = numpy.array(rows, dtype=float)
  for _ in range(evening):
    rows[1:-1] = (rows[:-2] + 2.0 * rows[1:-1] + rows[2:]) / 4.0
  return rows


def pathLength(points):
  return numpy.linalg.norm(numpy.diff(points, axis=0), axis=1).sum()


def stationCount(path):
  return max(2, int(numpy.ceil(pathLength(path) / stationSpacing)) + 1)


def lineEdges(drawn, path, width, taper, swell):
  """Both edges of a stroke lying on the skin."""
  points = alongPath(path, numpy.linspace(0.0, 1.0, stationCount(path) * 2))
  along = numpy.gradient(points, axis=0)
  along /= numpy.linalg.norm(along, axis=1)[:, None]
  if points.shape[1] == 2:
    across = numpy.stack([-along[:, 1], along[:, 0]], axis=1)
  else:
    across = numpy.cross([drawn.onSkin(point)[1] * outward for point in points], along)
    across /= numpy.linalg.norm(across, axis=1)[:, None]
  half = across * (width / 2.0 * pressure(len(points), taper, swell))[:, None]
  return points + half, points - half


def pressure(count, taper, swell):
  """How thick a stroke is along it: swelling as told at even steps, thinned to a point over the given share of its length at each end."""
  shares = numpy.linspace(0.0, 1.0, count)
  thickness = numpy.interp(shares, numpy.linspace(0.0, 1.0, len(swell)), swell)
  for share, amount in ((shares, taper[0]), (1.0 - shares, taper[1])):
    if amount > 0.0:
      thickness *= numpy.sin(numpy.clip(share / amount, 0.0, 1.0) * numpy.pi / 2.0)
  return thickness


def layMarks(figure, objectName, strips, onHead=True):
  """One object of all the strips, tied to the skin; what is not on the head bends with the body."""
  points, ties, faces, facePaints = [], [], [], []
  held = {}
  ribbons = {name: [] for name in bySize.attributes}
  normals = []
  for strip in strips:
    upper, lower, onSkin, tiedTo, small = strip.upper, strip.lower, strip.onSkin, strip.tiedTo, strip.small
    toCamera = strip.facing == "camera"
    rows = 1 if toCamera else max(1, int(numpy.ceil(numpy.linalg.norm(upper - lower, axis=1).max() / stationSpacing)))
    shares = numpy.linspace(0.0, 1.0, rows + 1)
    found = [[onSkin(high + (low - high) * share) for share in shares] for high, low in zip(upper, lower)]
    places, outwards = (numpy.array([[each[part] for each in row] for row in found]) for part in (0, 1))
    if toCamera:
      # Its width turns with the line's own direction, so every small wave of the skin would show at its edges.
      places = evened(evened(places))
    if strip.facing is None or toCamera:
      outwards = evened(outwards)
      outwards /= numpy.linalg.norm(outwards, axis=2)[:, :, None]
    else:
      # A ribbon that faces the front is seen edge on, and so not at all, from the side, and no crease of the skin swallows it.
      axis, sign = (1, -1.0) if strip.facing == "front" else (0, numpy.sign(places[0, 0, 0]))
      depth = sign * (sign * places[:, :, axis]).max(axis=1)
      if strip.straight is not None:
        first, last = (int(round(share * (len(depth) - 1))) for share in strip.straight)
        depth[first:last + 1] = numpy.linspace(depth[first], depth[last], last + 1 - first)
      places[:, :, axis] = depth[:, None]
      outwards = numpy.eye(3)[axis] * sign
    start, across = len(points), rows + 1
    points += (places + outwards * lift * strip.raised).reshape(-1, 3).tolist()
    fullWidth = numpy.linalg.norm(places[:, 0] - places[:, -1], axis=1).max()
    stations = len(upper)
    count = stations * across
    if strip.name:
      figure.strokes.setdefault(strip.name, []).append(range(start, start + count))
    for station in range(stations):
      first, last = start + station * across, start + station * across + rows
      ribbons["heldFirst"] += [{"middle": first, "lower": last}[small["holds"]]] * across
      ribbons["heldLast"] += [last] * across
      ribbons["before"] += [start + max(station - bearing, 0) * across] * across
      ribbons["after"] += [start + min(station + bearing, stations - 1) * across] * across
      ribbons["side"] += [1.0, -1.0] if toCamera else [0.0] * across
    other = 0 if not (small.get("fades", False) or small.get("nearOnly", False)) else count if places[0, 0, 0] > 0.0 else -count
    ribbons["twin"] += [index + other for index in range(start, start + count)]
    for name, value in (("fullWidth", fullWidth), ("leastWidth", small["least"]), ("growth", small["grow"]), ("aside", 1.0 if small.get("aside", False) else 0.0), ("nearOnly", 1.0 if small.get("nearOnly", False) else 0.0), ("towardEye", eyeward * strip.raised if toCamera else 0.0)):
      ribbons[name] += [value] * count
    lit = numpy.array((0.0, 0.0, 1.0) if strip.litFrom is None else strip.litFrom) * (numpy.sign(places[0, 0, 0]), 1.0, 1.0) * outward
    normals += [(lit / numpy.linalg.norm(lit)).tolist()] * count
    if isinstance(tiedTo, LidTies):
      held.update({start + index * across + row: (tiedTo.top if row == 0 else tiedTo.rest)[index] for index in range(len(upper)) for row in range(across)})
    ties += (places if tiedTo is None or isinstance(tiedTo, LidTies) else numpy.repeat([[onSkin(place)[0]] for place in tiedTo], across, axis=1)).reshape(-1, 3).tolist()
    # Seen from behind, a face's light direction would count reversed; a mirrored ribbon runs the other way round.
    facesOut = numpy.cross(places[:-1, -1] - places[:-1, 0], places[1:, 0] - places[:-1, 0]).sum(axis=0) @ numpy.broadcast_to(outwards, places.shape).sum(axis=(0, 1))
    winding = 1 if facesOut > 0.0 else -1
    for station in range(len(upper) - 1):
      for row in range(rows):
        corner = start + station * across + row
        faces.append((corner, corner + 1, corner + across + 1, corner + across)[::winding])
        facePaints.append(strip.paint)
  binding = figure.skin.bind(ties, figure.coordinates())
  for index, (first, second, share) in held.items():
    third = next(vertex for vertex in figure.topology.neighbours[first] if vertex != second)
    binding.corners[index], binding.weights[index], binding.heights[index] = (first, second, third), (1.0 - share, share, 0.0), 0.0
  paintNames = sorted(set(facePaints))
  item = skinDecal.meshObject(f"{figure.who.name}.{objectName}", points, faces, [figure.paint(name) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(paint) for paint in facePaints])
  item["ink"] = "none"
  if onHead:
    item.vertex_groups.new(name="head").add(list(range(len(points))), 1.0, "REPLACE")
    figure.followers.append((item, binding))
  else:
    figure.carry(item, points)
  item.data.normals_split_custom_set_from_vertices(normals)
  bySize.build(item, ribbons)
  return item
