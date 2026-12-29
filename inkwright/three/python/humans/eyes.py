import math
import numpy
from . import skinDecal

segments = 24
whiteReach = math.radians(78.0)
whiteRings = 7
irisLift = 0.0002
smallIris = 0.62
lightPlace = 9
lightReach = 0.6
lidClearance = 0.0005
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


def unitVector(vector):
  return vector / numpy.linalg.norm(vector)


def build(figure):
  """Drawn eyes: a white ball in each socket with a flat iris, its dark rim and a pupil, turning with the eye bones."""
  sliders = figure.who.sliders
  vertices = []
  smallVertices = []
  faces = []
  bands = []
  normals = []
  groups = {}
  coordinates = figure.coordinates()
  for side, helper in (("L", "l"), ("R", "r")):
    bone = figure.rig.data.bones[f"eye.{side}"]
    center = numpy.array(bone.head_local)
    forward = numpy.array(bone.tail_local - bone.head_local)
    forward /= numpy.linalg.norm(forward)
    across = numpy.cross(forward, (0.0, 0.0, 1.0))
    across /= numpy.linalg.norm(across)
    up = numpy.cross(across, forward)
    _, radius = ballOf(coordinates, figure.shape.groups, helper)
    iris = math.asin(sliders["irisSize"])
    rim = iris * (1.0 + sliders["irisRim"])
    pupil = iris * sliders["pupilSize"]
    whiteAngles = [rim + (whiteReach - rim) * step / whiteRings for step in range(1, whiteRings + 1)]
    start = len(vertices)

    def ball(angles):
      points = [center + forward * (radius + irisLift)]
      for angle in angles:
        lift = irisLift if angle <= rim * 1.0001 else 0.0
        for segment in range(segments):
          turn = 2.0 * math.pi * segment / segments
          points.append(center + (radius + lift) * (forward * math.cos(angle) + (across * math.cos(turn) + up * math.sin(turn)) * math.sin(angle)))
      return points

    vertices += ball([pupil, iris, rim] + whiteAngles)
    smallVertices += ball([pupil * smallIris, iris * smallIris, rim * smallIris] + whiteAngles)
    ringCount = 3 + whiteRings
    for segment in range(segments):
      following = (segment + 1) % segments
      faces.append((start, start + 1 + following, start + 1 + segment))
      bands.append("pupil")
      for ring in range(ringCount - 1):
        low = start + 1 + ring * segments
        high = low + segments
        faces.append((low + segment, low + following, high + following, high + segment))
        bands.append(("iris", "irisRim", "eyeWhite")[min(ring, 2)])
    turn = 2.0 * math.pi * lightPlace / segments
    # The light in the eye sits on the same side of both, as one lamp would make it.
    toLight = numpy.array([math.cos(turn), 0.0, math.sin(turn)])
    dot = [center + (radius + 2.0 * irisLift) * unitVector(forward * math.cos(iris) + toLight * math.sin(iris) * lightReach + spoke * math.sin(iris) * sliders["eyeLight"])
      for spoke in [numpy.array([math.cos(angle), 0.0, math.sin(angle)]) for angle in numpy.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)]]
    faces.append(tuple(range(len(vertices), len(vertices) + segments)))
    bands.append("eyeLight")
    vertices += dot
    smallVertices += dot
    count = len(vertices) - start
    normals += [forward.tolist()] * count
    groups[bone.name] = list(range(start, start + count))
  paintNames = ["eyeWhite", "iris", "irisRim", "pupil", "eyeLight"]
  item = skinDecal.meshObject(f"{figure.who.name}.eyes", vertices, faces, [figure.paint(name) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(band) for band in bands])
  item.data.normals_split_custom_set_from_vertices(normals)
  for boneName, members in groups.items():
    item.vertex_groups.new(name=boneName).add(members, 1.0, "REPLACE")
  item.shape_key_add(name="Basis")
  key = item.shape_key_add(name="irisSmall")
  key.value = 0.0
  key.data.foreach_set("co", numpy.asarray(smallVertices).reshape(-1))
  return item
