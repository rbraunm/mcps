import numpy
from . import faceMoves, skinDecal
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


def build(figure, plain, own):
  """What is drawn on the face: brows, lash lines, the mouth, nostrils and creases, each a thin shape on the skin that moves with it. Marks are given on the plain head; the skin says where they lie on this person's, and there they are drawn, so that a stroke stays even whatever the sliders did. Brows and eyes lie where the sliders put them."""
  sliders = figure.who.sliders
  points = faceMoves.moved(figure.drawn["points"], {name: sliders.get(name, 0.0) for name in faceMoves.moves})
  layMarks(figure, "brows", mirroredStrips("brow", *stationed(points["browUpper"], points["browLower"]), own.fromAround))
  strips = eyeStrips(points["eyeUpper"][:, [0, 2]], points["eyeLower"][:, [0, 2]], sliders["lidLine"], own)
  for mark in figure.drawn["marks"]:
    amount = sliders[mark["amount"]] if "amount" in mark else 1.0
    if amount < 0.0:
      raise ValueError(f"{figure.who.name}: {mark['amount']} is {amount}; what is drawn cannot be less than nothing")
    if amount >= faintest:
      fromSide = mark.get("view") == "side"
      edges = edgesOf(plain, own, mark, amount, fromSide)
      if fromSide:
        edges = [numpy.insert(edge, 0, 1.0, axis=1) for edge in edges]
      strips += mirroredStrips(mark["paint"], *edges, own.fromSide if fromSide else own.onSkin, mark["mirror"], mark.get("faces"), mark.get("lift", 1.0))
  layMarks(figure, "ink", strips)


def eyeStrips(upperLid, lowerLid, weight, own):
  """The lines of the eye, drawn along this person's own opening: the heavy upper lash line running out past the corner, the thin lower one, and the fold of the lid."""
  upperLid, lowerLid = curved(upperLid), curved(lowerLid)
  lash = alongPath(numpy.concatenate([upperLid, upperLid[-1:] + lashTail]), lashShares)
  strips = [stationed(lash + numpy.outer(lashThickness, (0.0, weight)), lash - (0.0, lidOverlap)),
    lineEdges(own, lowerLid - (0.0, lidOverlap / 2.0), 0.028, (0.35, 0.2)),
    lineEdges(own, alongPath(upperLid, numpy.linspace(0.12, 1.0, 12)) + (0.02, 0.07 + 0.05 * weight), 0.018, (0.4, 0.4))]
  # The lash line hangs on the lid's edge as a whole; tied to the skin it covers, it would stretch over the eye when the lid comes down.
  edges = [alongPath(lash, numpy.linspace(0.0, 1.0, len(strips[0][0]))) + (0.0, lidOverlap / 2.0), None, None]
  return [strip for (upper, lower), edge in zip(strips, edges) for strip in mirroredStrips("ink", upper, lower, own.onSkin, tiedTo=edge)]


def edgesOf(plain, own, mark, amount, fromSide):
  """The upper and lower edge of a mark on the person's own head, drawn this heavily (a line below 1 is shorter as well as thinner); places are in the front view (across, up), in the side view (forward, up) when the mark says so, or in space (across, forward, up)."""
  if "line" in mark:
    path = curved(mark["line"]) if mark["curved"] else numpy.array(mark["line"], dtype=float)
    path = alongPath(path, numpy.linspace(0.0, min(1.0, amount), 2 * stationCount(path)))
    return lineEdges(own, carried(plain, own, path, fromSide), mark["width"] * numpy.sqrt(amount), mark["taper"])
  upper, lower = (carried(plain, own, edge, fromSide) for edge in stationed(*(numpy.array(mark[edge], dtype=float) for edge in ("upper", "lower"))))
  return lower + (upper - lower) * amount, lower


def carried(plain, own, path, fromSide):
  """A path on the plain head as the skin carries it to the person's, evened out, in the same view."""
  places = [plain.fromSide(numpy.array([1.0, *place])) if fromSide else plain.onSkin(place) for place in path]
  binding = plain.skin.bind([point for point, _ in places], plain.coordinates)
  moved = (binding.follow(own.coordinates) - own.origin) / own.unit * outward
  for _ in range(evening):
    moved[1:-1] = (moved[:-2] + 2.0 * moved[1:-1] + moved[2:]) / 4.0
  return moved[:, 1:] if fromSide else moved if path.shape[1] == 3 else moved[:, [0, 2]]


def stationed(upper, lower):
  shares = numpy.linspace(0.0, 1.0, stationCount(max((upper, lower), key=pathLength)))
  return alongPath(upper, shares), alongPath(lower, shares)


def mirroredStrips(paint, upper, lower, onSkin, mirror=True, facing=None, raised=1.0, tiedTo=None):
  turned = numpy.ones(upper.shape[1])
  turned[0] = -1.0
  sides = (numpy.ones(upper.shape[1]), turned) if mirror else (numpy.ones(upper.shape[1]),)
  return [(paint, upper * side, lower * side, onSkin, facing, raised, None if tiedTo is None else tiedTo * side) for side in sides]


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


def layMarks(figure, objectName, strips):
  """One object of all the strips, tied to the skin."""
  points = []
  ties = []
  faces = []
  facePaints = []
  for paint, upper, lower, onSkin, facing, raised, tiedTo in strips:
    rows = max(1, int(numpy.ceil(numpy.linalg.norm(upper - lower, axis=1).max() / stationSpacing)))
    start = len(points)
    for station, (high, low) in enumerate(zip(upper, lower)):
      places = [onSkin(high + (low - high) * row / rows) for row in range(rows + 1)]
      row = [point + normal * lift * raised for point, normal in places]
      if facing is not None:
        # A ribbon that faces the front is seen edge on, and so not at all, from the side, and no crease of the skin swallows it.
        axis, foremost = (1, min(point[1] for point in row)) if facing == "front" else (0, max((point[0] for point in row), key=abs))
        row = [numpy.where(numpy.arange(3) == axis, foremost, point) for point in row]
      points += row
      ties += row if tiedTo is None else [onSkin(tiedTo[station])[0]] * len(row)
    for station in range(len(upper) - 1):
      for row in range(rows):
        corner = start + station * (rows + 1) + row
        faces.append((corner, corner + 1, corner + rows + 2, corner + rows + 1))
        facePaints.append(paint)
  binding = figure.skin.bind(ties, figure.coordinates())
  paintNames = sorted(set(facePaints))
  item = skinDecal.meshObject(f"{figure.who.name}.{objectName}", points, faces, [figure.paint(name) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(paint) for paint in facePaints])
  item["ink"] = "none"
  item.vertex_groups.new(name="head").add(list(range(len(points))), 1.0, "REPLACE")
  figure.followers.append((item, binding))
