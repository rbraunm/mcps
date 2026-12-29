import math
import numpy
from . import skinDecal

segments = 48
whiteReach = math.radians(78.0)
whiteRings = 9
smallIris = 0.62
lidClearance = 0.0008
# What lies on the ball, from the white outward, each this far above the one below: the lid's shadow (drawn with the lids), then the iris.
shadowLift = 0.00012
irisLift = 0.0002
layerLift = 0.00005
layerRings = 5
socketDepth = 0.6


def ballOf(coordinates, groups, side):
  """Center and radius of the eyeball that fits the socket."""
  helper = coordinates[groups[f"helper-{side}-eye"]]
  return coordinates[groups[f"joint-{side}-eye"]].mean(axis=0), (helper[:, 0].max() - helper[:, 0].min()) / 2.0


def lidsOffBalls(shape, sockets):
  """Keeps the skin of the lids outside the eyeballs, whatever the sliders did to the opening, and the inside of the sockets deep in them, where no opening shows it."""
  balls = [ballOf(shape.coordinates, shape.groups, side) for side in ("l", "r")]
  inSocket = numpy.zeros(len(shape.coordinates), dtype=bool)
  for socket in sockets:
    inSocket[socket] = True
  skin = shape.groups["body"]
  skin = skin[~inSocket[skin]]

  def operation(coordinates):
    moved = coordinates.copy()
    for (center, radius), socket in zip(balls, sockets):
      spokes = moved[skin] - center
      distances = numpy.linalg.norm(spokes, axis=1)
      inside = distances < radius + lidClearance
      moved[skin[inside]] = center + spokes[inside] / distances[inside, None] * (radius + lidClearance)
      spokes = moved[socket] - center
      distances = numpy.linalg.norm(spokes, axis=1)[:, None]
      moved[socket] = center + spokes / distances * numpy.minimum(distances, socketDepth * radius)
    return moved
  return operation


def disc(across, up, center=(0.0, 0.0), above=-math.inf):
  """A round shape on the iris, in shares of its radius; cut off below a height."""
  turns = numpy.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
  points = numpy.stack([center[0] + across * numpy.cos(turns), center[1] + up * numpy.sin(turns)], axis=1)
  points[:, 1] = numpy.maximum(points[:, 1], above)
  return points


def irisLayers(sliders):
  """The iris as it is drawn, from below upward: the dark ring, the light colour, the darker upper part the lid shades, a light on each side of the pupil, the pupil."""
  inner = 1.0 / (1.0 + sliders["irisRim"])
  light = sliders["eyeLight"]
  yield "irisRim", disc(1.0, 1.0)
  yield "iris", disc(inner, inner)
  yield "irisDark", disc(inner, inner, above=0.1)
  yield "irisRim", disc(inner, inner, above=0.6)
  for side in (-1.0, 1.0):
    wedge = numpy.array([[0.3, 0.3], [0.52, 0.34], [0.72, 0.3], [0.88, 0.12], [0.86, -0.08], [0.72, 0.02], [0.52, 0.04], [0.32, -0.04]])
    yield "eyeLight", ((wedge - (0.58, 0.13)) * (light if side < 0.0 else light * 0.8) + (0.58, 0.13)) * (side * inner, inner)
  yield "pupil", disc(sliders["pupilSize"] * 0.96, sliders["pupilSize"] * 1.06, (0.0, 0.08))


def build(figure):
  """Drawn eyes: the white as part of a wide ball that fits the opening and stays, and the layers of the iris lying on it, sliding over it with the eye bones."""
  sliders = figure.who.sliders
  layers = list(irisLayers(sliders))
  eyeball = figure.drawn["eyeball"]
  look = (numpy.array(eyeball["look"]) - (eyeball["place"][0], eyeball["place"][2])) / eyeball["radius"]
  vertices, smallVertices, faces, paints, normals, whites, groups = [], [], [], [], [], [], {}
  coordinates = figure.coordinates()
  for side, helper in (("L", "l"), ("R", "r")):
    bone = figure.rig.data.bones[f"eye.{side}"]
    center = numpy.array(bone.head_local)
    forward = numpy.array(bone.tail_local - bone.head_local)
    forward /= numpy.linalg.norm(forward)
    across = numpy.cross((0.0, 0.0, 1.0), forward)
    across /= numpy.linalg.norm(across)
    up = numpy.cross(forward, across)
    _, radius = ballOf(coordinates, figure.shape.groups, helper)
    start = len(vertices)

    def onBall(places, lift):
      """Points given in the eye's front view, in shares of the ball's radius."""
      out = numpy.sqrt(1.0 - (places ** 2).sum(axis=1))
      return center + (radius + lift) * (numpy.outer(places[:, 0], across) + numpy.outer(places[:, 1], up) + numpy.outer(out, forward))

    rings = [disc(share, share) for share in numpy.sin(numpy.linspace(0.0, whiteReach, whiteRings + 1)[1:])]
    white = numpy.concatenate([onBall(numpy.zeros((1, 2)), 0.0)] + [onBall(ring, 0.0) for ring in rings]).tolist()
    vertices += white
    smallVertices += white
    for segment in range(segments):
      following = (segment + 1) % segments
      faces.append((start, start + 1 + segment, start + 1 + following))
      for ring in range(whiteRings - 1):
        low = start + 1 + ring * segments
        faces.append((low + segment, low + segments + segment, low + segments + following, low + following))
    paints += ["eyeWhite"] * (segments * whiteRings)
    size = sliders["irisSize"] * (1.0 + sliders["irisRim"])
    irisStart = len(vertices)
    middle = look * (1.0 if side == "L" else -1.0, 1.0)
    for number, (paint, shape) in enumerate(layers):
      lift = irisLift + number * layerLift
      filled = [shape.mean(axis=0)[None]] + [shape.mean(axis=0) + (shape - shape.mean(axis=0)) * share for share in numpy.linspace(0.0, 1.0, layerRings + 1)[1:]]
      first, around = len(vertices), len(shape)
      for made, scale in ((vertices, size), (smallVertices, size * smallIris)):
        made += onBall(numpy.concatenate(filled) * scale + middle, lift).tolist()
      for corner in range(around):
        following = (corner + 1) % around
        faces.append((first, first + 1 + corner, first + 1 + following))
        for ring in range(layerRings - 1):
          low = first + 1 + ring * around
          faces.append((low + corner, low + around + corner, low + around + following, low + following))
      paints += [paint] * (around * layerRings)
    count = len(vertices) - start
    normals += [forward.tolist()] * count
    groups[bone.name] = list(range(irisStart, start + count))
    whites += range(start, irisStart)
  paintNames = sorted(set(paints))
  item = skinDecal.meshObject(f"{figure.who.name}.eyes", vertices, faces, [figure.paint(name) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(paint) for paint in paints])
  item.data.normals_split_custom_set_from_vertices(normals)
  item["ink"] = "none"
  for boneName, members in groups.items():
    item.vertex_groups.new(name=boneName).add(members, 1.0, "REPLACE")
  item.vertex_groups.new(name="head").add(whites, 1.0, "REPLACE")
  item.shape_key_add(name="Basis")
  key = item.shape_key_add(name="irisSmall")
  key.value = 0.0
  key.data.foreach_set("co", numpy.asarray(smallVertices).reshape(-1))
  return item
