import math
import numpy
from . import skinDecal

segments = 24
whiteReach = math.radians(105.0)
whiteRings = 7
irisLift = 0.0002
smallIris = 0.62


lidClearance = 0.0003


def ballOf(coordinates, groups, side):
  """Center and radius of the eyeball that fits the socket."""
  helper = coordinates[groups[f"helper-{side}-eye"]]
  return coordinates[groups[f"joint-{side}-eye"]].mean(axis=0), (helper[:, 0].max() - helper[:, 0].min()) / 2.0


def lidsOffBalls(shape):
  """Keeps the skin of the lids outside the eyeballs, whatever the sliders did to the opening."""
  balls = [ballOf(shape.coordinates, shape.groups, side) for side in ("l", "r")]
  skin = shape.groups["body"]

  def operation(coordinates):
    moved = coordinates.copy()
    for center, radius in balls:
      spokes = moved[skin] - center
      distances = numpy.linalg.norm(spokes, axis=1)
      inside = distances < radius + lidClearance
      moved[skin[inside]] = center + spokes[inside] / distances[inside, None] * (radius + lidClearance)
    return moved
  return operation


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
      faces.append((start, start + 1 + segment, start + 1 + following))
      bands.append("pupil")
      for ring in range(ringCount - 1):
        low = start + 1 + ring * segments
        high = low + segments
        faces.append((low + segment, high + segment, high + following, low + following))
        bands.append(("iris", "irisRim", "eyeWhite")[min(ring, 2)])
    count = len(vertices) - start
    normals += [forward.tolist()] * count
    groups[bone.name] = list(range(start, start + count))
  paintNames = ["eyeWhite", "iris", "irisRim", "pupil"]
  item = skinDecal.meshObject(f"{figure.who.name}.eyes", vertices, faces, [figure.paint(name) for name in paintNames], figure.collections(), figure.rig)
  item.data.polygons.foreach_set("material_index", [paintNames.index(band) for band in bands])
  item.data.normals_split_custom_set_from_vertices(normals)
  for boneName, members in groups.items():
    item.vertex_groups.new(name=boneName).add(members, 1.0, "REPLACE")
  item.shape_key_add(name="Basis")
  key = item.shape_key_add(name="irisSmall")
  key.data.foreach_set("co", numpy.asarray(smallVertices).reshape(-1))
  return item


def lidLines(figure):
  """The upper lid as one firm dark line: the skin along the lid's edge takes the lid paint, thinner toward the nose, and the lower lid's outer part gets an ink line."""
  coordinates = figure.coordinates()
  polygons = figure.topology.polygons
  thickness = figure.who.sliders["lidLine"]
  painted = []
  marked = []
  for side in ("L", "R"):
    margin = figure.topology.lidMargin(side)
    marginCoordinates = coordinates[margin]
    reach = numpy.abs(marginCoordinates[:, 0])
    inner = marginCoordinates[reach.argmin()]
    outer = marginCoordinates[reach.argmax()]
    width = abs(outer[0] - inner[0])
    slope = (outer[2] - inner[2]) / (outer[0] - inner[0])
    away = distanceAlongSkin(figure.topology, coordinates, margin, thickness * 1.5)
    near = numpy.array(sorted(away))
    isNear = numpy.zeros(len(coordinates), dtype=bool)
    isNear[near] = True
    farthest = numpy.full(len(coordinates), numpy.inf)
    farthest[near] = [away[vertex] for vertex in near]
    for face in numpy.nonzero(isNear[polygons].all(axis=1))[0]:
      center = coordinates[polygons[face]].mean(axis=0)
      along = abs(center[0] - inner[0]) / width
      lidHeight = inner[2] + slope * (center[0] - inner[0])
      if center[2] < lidHeight - 0.0002:
        continue
      taper = 0.35 + 0.65 * min(1.0, along / 0.4)
      if farthest[polygons[face]].max() <= thickness * taper:
        painted.append(face)
    for index, vertex in enumerate(margin):
      following = margin[(index + 1) % len(margin)]
      middle = (coordinates[vertex] + coordinates[following]) / 2.0
      along = abs(middle[0] - inner[0]) / width
      if middle[2] < inner[2] + slope * (middle[0] - inner[0]) - 0.0002 and along > 0.45:
        marked.append((vertex, following))
  figure.paintFaces(figure.topology.faceIndices[painted], "lidLine")
  figure.markEdges(marked)


def distanceAlongSkin(topology, coordinates, sources, limit):
  """Shortest way along the mesh's edges from the sources, for vertices within the limit."""
  distance = {vertex: 0.0 for vertex in sources}
  frontier = list(sources)
  while frontier:
    reached = []
    for vertex in frontier:
      for neighbour in topology.neighbours[vertex]:
        length = distance[vertex] + float(numpy.linalg.norm(coordinates[neighbour] - coordinates[vertex]))
        if length <= limit and length < distance.get(neighbour, numpy.inf):
          distance[neighbour] = length
          reached.append(neighbour)
    frontier = reached
  return distance
