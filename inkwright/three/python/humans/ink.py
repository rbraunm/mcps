import numpy
from . import bySize, faceMoves, skinDecal
from .drawnFace import alongPath, curved, outward

stationSpacing = 0.05
lift = 0.0008
faintest = 0.05
lashTail = (0.16, 0.04)
lashShares = (0.0, 0.1, 0.22, 0.38, 0.55, 0.72, 0.85, 0.93, 1.0)
lashThickness = (0.006, 0.022, 0.038, 0.048, 0.05, 0.05, 0.045, 0.028, 0.0)
lidOverlap = 0.016
thinnest = 0.12
evening = 4
# What carries a face seen small: the least width in pixels, how much heavier it grows than the head shrinks, and which edge stays in place.
browSmall = {"least": 2.6, "grow": 0.65, "holds": "middle"}
lashSmall = {"least": 2.0, "grow": 0.8, "holds": "lower"}
droppedSmall = {"least": 0.0, "grow": 0.0, "holds": "middle"}


def build(figure, plain):
  """What is drawn on the face: brows, lash lines, the mouth, nostrils and creases, each a thin shape on the skin that moves with it. Marks are given on the plain head; the skin says where they lie on this person's, and there they are drawn, so that a stroke stays even whatever the sliders did. Brows and eyes lie where the sliders put them."""
  sliders, own = figure.who.sliders, figure.own
  points = faceMoves.moved(figure.drawn["points"], {name: sliders.get(name, 0.0) for name in faceMoves.moves})
  layMarks(figure, "brows", mirroredStrips("brow", *stationed(points["browUpper"], points["browLower"]), own.fromAround, small=browSmall))
  strips = eyeStrips(points["eyeUpper"][:, [0, 2]], points["eyeLower"][:, [0, 2]], sliders["lidLine"], own, [figure.topology.lidMargin(side) for side in ("L", "R")])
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
      laid = throat if mark.get("view") == "throat" else strips
      laid += mirroredStrips(mark["paint"], *edges, own.fromSide if fromSide else own.onSkin, mark["mirror"], mark.get("faces"), mark.get("lift", 1.0), tieOf(mark, edges), mark.get("small", droppedSmall))
  layMarks(figure, "ink", strips)
  if throat:
    layMarks(figure, "throat", throat, onHead=False)


def tieOf(mark, edges):
  """What of the skin a mark moves with when it is not the skin under it: the skin a little above its middle line, or for a mark tied as one its first point."""
  if "tiedAbove" not in mark:
    return None
  middle = (edges[0] + edges[1]) / 2.0 + mark["tiedAbove"]
  return numpy.repeat(middle[:1], len(middle), axis=0) if mark.get("tiedAsOne", False) else middle


def eyeStrips(upperLid, lowerLid, weight, own, margins):
  """The lines of the eye, drawn along this person's own opening: the heavy upper lash line running out past the corner, the thin lower one, and the fold of the lid."""
  upperLid, lowerLid = curved(upperLid), curved(lowerLid)
  lash = alongPath(numpy.concatenate([upperLid, upperLid[-1:] + lashTail]), lashShares)
  strips = [stationed(lash + numpy.outer(lashThickness, (0.0, weight)), lash - (0.0, lidOverlap)),
    lineEdges(own, lowerLid - (0.0, lidOverlap / 2.0), 0.028, (0.35, 0.2)),
    lineEdges(own, alongPath(upperLid, numpy.linspace(0.12, 1.0, 12)) + (0.02, 0.07 + 0.05 * weight), 0.018, (0.4, 0.4))]
  # The lash line hangs on the lid's edge as a whole; tied to the skin it covers, it would stretch over the eye when the lid comes down.
  hanging = alongPath(lash, numpy.linspace(0.0, 1.0, len(strips[0][0])))
  made = []
  for side, margin in zip((1.0, -1.0), margins):
    for index, (upper, lower) in enumerate(strips):
      ties = LidTies(own, margin, hanging) if index == 0 else None
      made += mirroredStrips("ink", upper * (side, 1.0), lower * (side, 1.0), own.onSkin, mirror=False, tiedTo=ties, small=lashSmall if index == 0 else droppedSmall)
  return made


class LidTies:
  """Points held by the edge of an upper lid: per point two neighbouring vertices of the lid's margin and the share of the second."""

  def __init__(self, own, margin, path):
    flat = numpy.abs(own.places[margin][:, [0]]), own.places[margin][:, [2]]
    edge = numpy.concatenate(flat, axis=1)
    starts, ends = edge, numpy.roll(edge, -1, axis=0)
    self.held = []
    for point in path:
      along = ends - starts
      shares = numpy.clip(((point - starts) * along).sum(axis=1) / (along * along).sum(axis=1), 0.0, 1.0)
      nearest = numpy.linalg.norm(starts + along * shares[:, None] - point, axis=1).argmin()
      self.held.append((margin[nearest], margin[(nearest + 1) % len(margin)], shares[nearest]))


def edgesOf(plain, own, mark, amount, fromSide):
  """The upper and lower edge of a mark on the person's own head, drawn this heavily (a line below 1 is shorter as well as thinner); places are in the front view (across, up), in the side view (forward, up) when the mark says so, on the throat seen from the front and then kept in space, because the chin of another head may hide it, or in space (across, forward, up)."""
  if mark.get("view") == "throat":
    mark = {**mark, **{part: inSpace(plain, mark[part]) for part in ("line", "upper", "lower") if part in mark}}
  if "line" in mark:
    path = curved(mark["line"]) if mark["curved"] else numpy.array(mark["line"], dtype=float)
    path = alongPath(path, numpy.linspace(0.0, min(1.0, amount), 2 * stationCount(path)))
    return lineEdges(own, carried(plain, own, path, fromSide), mark["width"] * numpy.sqrt(amount), mark["taper"])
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


def mirroredStrips(paint, upper, lower, onSkin, mirror=True, facing=None, raised=1.0, tiedTo=None, small=droppedSmall):
  turned = numpy.ones(upper.shape[1])
  turned[0] = -1.0
  sides = (numpy.ones(upper.shape[1]), turned) if mirror else (numpy.ones(upper.shape[1]),)
  return [(paint, upper * side, lower * side, onSkin, facing, raised, tiedTo * side if isinstance(tiedTo, numpy.ndarray) else tiedTo, small) for side in sides]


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


def lineEdges(drawn, path, width, taper):
  """Both edges of a stroke that swells to its width and thins to nothing over the given share of its length at each end."""
  shares = numpy.linspace(0.0, 1.0, stationCount(path) * 2)
  points = alongPath(path, shares)
  along = numpy.gradient(points, axis=0)
  along /= numpy.linalg.norm(along, axis=1)[:, None]
  if points.shape[1] == 2:
    across = numpy.stack([-along[:, 1], along[:, 0]], axis=1)
  else:
    across = numpy.cross([drawn.onSkin(point)[1] * outward for point in points], along)
    across /= numpy.linalg.norm(across, axis=1)[:, None]
  thickness = numpy.ones(len(shares))
  for share, amount in ((shares, taper[0]), (1.0 - shares, taper[1])):
    if amount > 0.0:
      thickness *= numpy.sqrt(numpy.clip(share / amount, thinnest, 1.0))
  half = across * (width / 2.0 * thickness)[:, None]
  return points + half, points - half


def layMarks(figure, objectName, strips, onHead=True):
  """One object of all the strips, tied to the skin; what is not on the head bends with the body."""
  points, ties, faces, facePaints = [], [], [], []
  held = {}
  widths, holds, leasts, growths = [], [], [], []
  for paint, upper, lower, onSkin, facing, raised, tiedTo, small in strips:
    rows = max(1, int(numpy.ceil(numpy.linalg.norm(upper - lower, axis=1).max() / stationSpacing)))
    shares = numpy.linspace(0.0, 1.0, rows + 1)
    found = [[onSkin(high + (low - high) * share) for share in shares] for high, low in zip(upper, lower)]
    places, outwards = (numpy.array([[each[part] for each in row] for row in found]) for part in (0, 1))
    if facing is None:
      outwards = evened(outwards)
      outwards /= numpy.linalg.norm(outwards, axis=2)[:, :, None]
    else:
      # A ribbon that faces the front is seen edge on, and so not at all, from the side, and no crease of the skin swallows it.
      axis, sign = (1, -1.0) if facing == "front" else (0, numpy.sign(places[0, 0, 0]))
      places[:, :, axis] = sign * (sign * places[:, :, axis]).max(axis=1)[:, None]
      outwards = numpy.eye(3)[axis] * sign
    start, across = len(points), rows + 1
    points += (places + outwards * lift * raised).reshape(-1, 3).tolist()
    fullWidth = numpy.linalg.norm(places[:, 0] - places[:, -1], axis=1).max()
    for station in range(len(upper)):
      first, last = start + station * across, start + station * across + rows
      holds += [{"middle": (first, last), "lower": (last, last)}[small["holds"]]] * across
    widths += [fullWidth] * (len(upper) * across)
    leasts += [small["least"]] * (len(upper) * across)
    growths += [small["grow"]] * (len(upper) * across)
    if isinstance(tiedTo, LidTies):
      held.update({start + index * across + row: tie for index, tie in enumerate(tiedTo.held) for row in range(across)})
    ties += (places if tiedTo is None or isinstance(tiedTo, LidTies) else numpy.repeat([[onSkin(place)[0]] for place in tiedTo], across, axis=1)).reshape(-1, 3).tolist()
    for station in range(len(upper) - 1):
      for row in range(rows):
        corner = start + station * across + row
        faces.append((corner, corner + 1, corner + across + 1, corner + across))
        facePaints.append(paint)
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
  bySize.build(item, widths, holds, leasts, growths)
