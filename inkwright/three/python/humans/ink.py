import numpy
from . import faceMoves, skinDecal
from .drawnFace import alongPath, outward

stationSpacing = 0.05
curveSteps = 8
lift = 0.0004
faintest = 0.05


def build(figure, plain, own):
  """What is drawn on the face: brows, lash lines, the mouth, nostrils and creases, each a thin shape on the skin that moves with it. All but the brows are drawn on the plain head and carried by the skin; the brows lie where this person's sliders put them."""
  sliders = figure.who.sliders
  points = faceMoves.moved(figure.drawn["points"], {name: sliders.get(name, 0.0) for name in faceMoves.moves})
  layMarks(figure, own, "brows", mirroredStrips("brow", *stationed(points["browUpper"], points["browLower"])), own.fromAround)
  strips = []
  for mark in figure.drawn["marks"]:
    amount = sliders[mark["amount"]] if "amount" in mark else 1.0
    if amount < 0.0:
      raise ValueError(f"{figure.who.name}: {mark['amount']} is {amount}; what is drawn cannot be less than nothing")
    if amount >= faintest:
      strips += mirroredStrips(mark["paint"], *edgesOf(plain, mark, amount), mark["mirror"], mark.get("facesFront", False))
  layMarks(figure, plain, "ink", strips, plain.onSkin)


def edgesOf(drawn, mark, amount):
  """The upper and lower edge of a mark, drawn this heavily (a line below 1 is shorter as well as thinner); places are in the front view (across, up) or in space (across, forward, up)."""
  if "line" in mark:
    path = curved(mark["line"]) if mark["curved"] else numpy.array(mark["line"], dtype=float)
    path = alongPath(path, numpy.linspace(0.0, min(1.0, amount), stationCount(path)))
    return lineEdges(drawn, path, mark["width"] * numpy.sqrt(amount), mark["taper"])
  upper, lower = stationed(*(numpy.array(mark[edge], dtype=float) for edge in ("upper", "lower")))
  return lower + (upper - lower) * amount, lower


def stationed(upper, lower):
  shares = numpy.linspace(0.0, 1.0, stationCount(max((upper, lower), key=pathLength)))
  return alongPath(upper, shares), alongPath(lower, shares)


def mirroredStrips(paint, upper, lower, mirror=True, facesFront=False):
  turned = numpy.ones(upper.shape[1])
  turned[0] = -1.0
  return [(paint, upper, lower, facesFront)] + ([(paint, upper * turned, lower * turned, facesFront)] if mirror else [])


def pathLength(points):
  return numpy.linalg.norm(numpy.diff(points, axis=0), axis=1).sum()


def stationCount(path):
  return max(2, int(numpy.ceil(pathLength(path) / stationSpacing)) + 1)


def curved(points):
  """A smooth curve through the points."""
  points = numpy.array(points, dtype=float)
  padded = numpy.concatenate([[2.0 * points[0] - points[1]], points, [2.0 * points[-1] - points[-2]]])
  pieces = []
  for before, start, end, after in zip(padded[:-3], padded[1:-2], padded[2:-1], padded[3:]):
    for step in range(curveSteps):
      share = step / curveSteps
      pieces.append(0.5 * (2.0 * start + (end - before) * share + (2.0 * before - 5.0 * start + 4.0 * end - after) * share ** 2
        + (3.0 * start - before - 3.0 * end + after) * share ** 3))
  return numpy.array(pieces + [points[-1]])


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
      thickness *= numpy.sqrt(numpy.clip(share / amount, 0.02, 1.0))
  half = across * (width / 2.0 * thickness)[:, None]
  return points + half, points - half


def layMarks(figure, drawn, objectName, strips, onSkin):
  """One object of all the strips: laid on the drawing's own head and carried by the skin to the person's."""
  points = []
  faces = []
  facePaints = []
  for paint, upper, lower, facesFront in strips:
    rows = max(1, int(numpy.ceil(numpy.linalg.norm(upper - lower, axis=1).max() / stationSpacing)))
    start = len(points)
    for high, low in zip(upper, lower):
      places = [onSkin(high + (low - high) * row / rows) for row in range(rows + 1)]
      row = [point + normal * lift for point, normal in places]
      if facesFront:
        # A ribbon that faces the front is seen edge on, and so not at all, from the side, where the line it stands for is the head's own outline.
        foremost = min(point[1] for point in row)
        row = [numpy.array([point[0], foremost, point[2]]) for point in row]
      points += row
    for station in range(len(upper) - 1):
      for row in range(rows):
        corner = start + station * (rows + 1) + row
        faces.append((corner, corner + 1, corner + rows + 2, corner + rows + 1))
        facePaints.append(paint)
  binding = drawn.skin.bind(points, drawn.coordinates)
  vertices = binding.follow(figure.coordinates())
  paintNames = sorted(set(facePaints))
  item = skinDecal.meshObject(f"{figure.who.name}.{objectName}", vertices, faces, [figure.paint(name) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(paint) for paint in facePaints])
  item["ink"] = "none"
  item.vertex_groups.new(name="head").add(list(range(len(vertices))), 1.0, "REPLACE")
  figure.followers.append((item, binding))
