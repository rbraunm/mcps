import numpy
from . import skinDecal
from .drawnFace import alongPath

stationSpacing = 0.05
curveSteps = 8
lift = 0.0004
bothSides = (1.0, -1.0)


def build(figure, drawn):
  """What is drawn on the face: brows, lash lines, the mouth, nostrils and creases, each a thin shape on the skin that moves with it."""
  for objectName, isWanted in (("brows", lambda mark: mark["paint"] == "brow"), ("ink", lambda mark: mark["paint"] != "brow")):
    marks = [mark for mark in drawn.face["marks"] if isWanted(mark)]
    strips = [strip for mark in marks for strip in stripsOf(figure, mark)]
    layMarks(figure, drawn, objectName, strips)


def stripsOf(figure, mark):
  """A mark as (paint, upper edge, lower edge) in the drawing's front view, both edges with the same number of stations."""
  if "line" in mark:
    path = curved(mark["line"]) if mark.get("curved", True) else numpy.array(mark["line"], dtype=float)
    upper, lower = lineEdges(path, mark["width"], mark["taper"])
  else:
    edges = [curved(mark[edge]) if mark.get("curved", False) else numpy.array(mark[edge], dtype=float) for edge in ("upper", "lower")]
    count = stationCount(max(edges, key=pathLength))
    shares = numpy.linspace(0.0, 1.0, count)
    upper, lower = (alongPath(edge, shares) for edge in edges)
  if mark["paint"] == "brow":
    upper, lower = setBrow(figure.who.sliders, upper, lower)
  for side in (bothSides if mark["mirror"] else (1.0,)):
    yield mark["paint"], upper * (side, 1.0), lower * (side, 1.0)


def setBrow(sliders, upper, lower):
  middle = (upper[:, [0]].mean() + lower[:, [0]].mean()) / 2.0
  length = 1.0 + sliders["browLength"]

  def placed(edge, thicker):
    along = edge[:, 0] - middle
    rise = sliders["browGap"] + sliders["browSlant"] * along + thicker * sliders["browThickness"] / 2.0
    return numpy.stack([middle + along * length, edge[:, 1] + rise], axis=1)
  return placed(upper, 1.0), placed(lower, -1.0)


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


def lineEdges(path, width, taper):
  """Both edges of a stroke that swells to its width and thins to nothing over the given share of its length at each end."""
  shares = numpy.linspace(0.0, 1.0, stationCount(path) * 2)
  points = alongPath(path, shares)
  along = numpy.gradient(points, axis=0)
  along /= numpy.linalg.norm(along, axis=1)[:, None]
  across = numpy.stack([-along[:, 1], along[:, 0]], axis=1)
  thickness = numpy.ones(len(shares))
  for share, amount in ((shares, taper[0]), (1.0 - shares, taper[1])):
    if amount > 0.0:
      thickness *= numpy.sqrt(numpy.clip(share / amount, 0.02, 1.0))
  half = across * (width / 2.0 * thickness)[:, None]
  return points + half, points - half


def layMarks(figure, drawn, objectName, strips):
  """One object of all the strips: laid on the drawing's own head and carried by the skin to the person's."""
  points = []
  faces = []
  facePaints = []
  for paint, upper, lower in strips:
    rows = max(1, int(numpy.ceil(numpy.linalg.norm(upper - lower, axis=1).max() / stationSpacing)))
    start = len(points)
    for high, low in zip(upper, lower):
      for row in range(rows + 1):
        across, up = high + (low - high) * row / rows
        point, normal = drawn.fromFront(across, up)
        points.append(point + normal * lift)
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
