import numpy
from .drawnFace import alongPath, curved, farAway, lengthShares, mirrored, outward, spread
from .shape import smoothStep
from .skinDecal import Skin

# A mouth torn open toward the person's left, seen from the front, in half eye distances: from the shut corner to the open end.
# The shut corner hangs low, because on a bowed head the line of a mouth curves up round the jaw and would seem to smile.
upper = [[-0.68, -2.47], [-0.53, -2.24], [-0.3, -2.08], [-0.08, -2.04], [0.13, -2.09]]
lower = [[-0.68, -2.47], [-0.5, -2.52], [-0.28, -2.56], [-0.08, -2.6], [0.05, -2.64], [0.13, -2.09]]
teethFrom, teethDeep, teethHidden = -0.48, 0.2, 0.08
teethBehind = 0.05
insideBack = 0.4
lineWidth = 0.8
# Where the shadow area of the upper lip ends at rest (across, up); it is drawn in under the line, or it would swell above a raised lip.
lipTop = ((-0.6, -2.08), (-0.25, -1.96), (0.0, -1.99), (0.25, -1.96), (0.6, -2.08))
underLine = 0.03
# The dark shape under the lower lip: how far it goes along with the torn mouth, and how much narrower it gets.
underLipMoves, underLipNarrows = (-0.24, -0.3), 0.85
underLipLift = {"underLip": 0.02, "underLipEdge": 0.015}
middle = (0.0, -2.2)
carriedTo, stillFrom = 0.75, 1.35


def skinShift(figure, side):
  """How far the skin moves when the mouth's rim takes the torn outline toward a side; it follows smoothly, held by the landmarks around."""
  own, anchors = figure.own, figure.shared.anchors
  turned = numpy.array([side, 1.0, 1.0])
  rim = figure.topology.mouthRim()
  places = own.places[rim] * turned
  heights = figure.shared.baseCoordinates[rim][:, 2]
  first, last = places[:, 0].argmin(), places[:, 0].argmax()
  count = len(rim)
  ways = [[(first + step) % count for step in range((last - first) % count + 1)], [(first - step) % count for step in range((first - last) % count + 1)]]
  ways.sort(key=lambda way: -heights[way].mean())
  torn = places.copy()
  order = places[:, 0].argsort()
  for way, outline in zip(ways, (curved(upper), numpy.concatenate([curved(lower[:-1]), numpy.array(lower[-1:])]))):
    flat = alongPath(outline, lengthShares(places[way][:, [0, 2]]))
    torn[way, 0], torn[way, 2] = flat[:, 0], flat[:, 1]
    torn[way, 1] = numpy.interp(flat[:, 0], places[order, 0], places[order, 1])
  still = (anchors.places(figure.shape.coordinates) - own.origin) / own.unit * outward
  still = still[[feature != "mouth" for feature in anchors.features]]
  still = numpy.concatenate([still, still * mirrored])
  tops = numpy.array([own.fromFront(*place)[0] for place in lipTop])
  tops = (tops - own.origin) / own.unit * outward
  drawnIn = alongPath(curved(upper), numpy.linspace(0.06, 0.94, len(tops))) + (0.0, underLine)
  drawnIn = numpy.stack([drawnIn[:, 0], numpy.interp(drawnIn[:, 0], places[order, 0], places[order, 1]) + 0.01, drawnIn[:, 1]], axis=1)
  every = own.places * turned
  reach = 1.0 - smoothStep(carriedTo, stillFrom, numpy.linalg.norm(every[:, [0, 2]] - middle, axis=1))
  near = numpy.nonzero((reach > 0.0) & (every[:, 1] > -1.2))[0]
  shift = numpy.zeros_like(every)
  shift[near] = spread(numpy.concatenate([places, tops, still]), numpy.concatenate([torn - places, drawnIn - tops, numpy.zeros_like(still)]), every[near]) * reach[near, None]
  # The dark inside draws back, so that it stands behind the teeth.
  inside = numpy.setdiff1d(figure.topology.polygons[figure.topology.enclosed(rim)], rim)
  shift[inside, 1] -= insideBack
  return shift * turned * outward * own.unit


def lipDepth(figure, across, side):
  """How far forward the lips lie at places across the mouth, told from the open side's view."""
  places = figure.own.places[figure.topology.mouthRim()] * (side, 1.0, 1.0)
  order = places[:, 0].argsort()
  return numpy.interp(across, places[order, 0], places[order, 1])


def line(figure, posed, resting, coordinates, side):
  """The drawn mouth's line laid along the torn upper lip, and the dark shape under the lower lip beside it; the ticks at the corners go."""
  own = figure.own
  outline = curved(upper)
  for vertices in figure.strokes["mouth"]:
    places = (coordinates[vertices] - own.origin) / own.unit * outward
    pairs = places.reshape(-1, 2, 3)
    stations = len(pairs)
    middles = pairs.mean(axis=1)
    thickness = numpy.linalg.norm(pairs[:, 0] - pairs[:, 1], axis=1) / 2.0 * lineWidth
    if middles[0, 0] * side > middles[-1, 0] * side:
      path = alongPath(outline[::-1], numpy.linspace(0.0, 1.0, stations))
    else:
      path = alongPath(outline, numpy.linspace(0.0, 1.0, stations))
    along = numpy.gradient(path, axis=0)
    across = numpy.stack([-along[:, 1], along[:, 0]], axis=1) / numpy.linalg.norm(along, axis=1)[:, None]
    forward = lipDepth(figure, path[:, 0], side) + 0.02
    for row, sign in ((0, 1.0), (1, -1.0)):
      spot = path + across * (thickness * sign)[:, None]
      pairs[:, row] = numpy.stack([spot[:, 0] * side, forward, spot[:, 1]], axis=1)
    coordinates[vertices] = own.origin + pairs.reshape(-1, 3) * outward * own.unit
  skin = Skin(posed, figure.topology.polygons)
  for mark in ("underLip", "underLipEdge"):
    for vertices in figure.strokes[mark]:
      places = (coordinates[vertices] - own.origin) / own.unit * outward
      rest = (resting[vertices] - own.origin) / own.unit * outward
      for index, place in enumerate(rest):
        spot = numpy.array([(place[0] * underLipNarrows + underLipMoves[0]) * side, farAway, place[2] + underLipMoves[1]])
        point, _ = skin.project(own.origin + spot * outward * own.unit, (0.0, 1.0, 0.0))
        places[index] = (point - own.origin) / own.unit * outward
      # It faces the front as one flat shape, so the lip's bulge cannot cut into it.
      places[:, 1] = places[:, 1].max() + underLipLift[mark]
      coordinates[vertices] = own.origin + places * outward * own.unit
  for tick in ("mouthDrop", "mouthEnds"):
    for vertices in figure.strokes.get(tick, []):
      coordinates[vertices] = coordinates[vertices].mean(axis=0)
  return coordinates


def teeth(figure, item, side):
  """The strip of the upper teeth as a white band along the torn mouth's upper lip."""
  own = figure.own
  points = numpy.empty(len(item.data.vertices) * 3)
  item.data.vertices.foreach_get("co", points)
  places = (points.reshape(-1, 3) - own.origin) / own.unit * outward
  stations = len(places) // 2
  outline = curved(upper)
  across = numpy.linspace(teethFrom, upper[-1][0] - 0.01, stations)[::1 if side > 0.0 else -1]
  edge = numpy.interp(across, outline[:, 0], outline[:, 1])
  for row, height in ((places[:stations], teethHidden), (places[stations:], -teethDeep)):
    row[:, 1] = lipDepth(figure, across, side) - teethBehind
    row[:, 0], row[:, 2] = across * side, edge + height
  return own.origin + places * outward * own.unit
