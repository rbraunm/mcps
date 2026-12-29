import numpy
from . import meshData
from .topology import edgeKey

teethGroups = ("helper-upper-teeth", "helper-lower-teeth")
shownGroup = "shown"
helperMask = "Hide helpers"


def build(figure):
  """What an open mouth shows: the teeth as one light shape each, and a dark inside."""
  body = figure.body
  mesh = body.data
  groups = figure.shape.groups
  teeth = numpy.concatenate([groups[name] for name in teethGroups])
  shown = body.vertex_groups.new(name=shownGroup)
  shown.add([int(index) for index in numpy.concatenate([groups["body"], teeth])], 1.0, "REPLACE")
  body.modifiers[helperMask].vertex_group = shownGroup
  isTooth = numpy.zeros(len(mesh.vertices), dtype=bool)
  isTooth[teeth] = True
  figure.paintFaces(numpy.nonzero(isTooth[meshData.readPolygons(mesh)].all(axis=1))[0], "teeth")
  figure.paintFaces(figure.topology.faceIndices[insideOfMouth(figure.topology)], "mouthInside")


def insideOfMouth(topology):
  """Skin faces behind the edge where the lips meet: the smaller of the two parts that edge divides the skin into."""
  rim = topology.mouthRim()
  rimEdges = {edgeKey(vertex, rim[(index + 1) % len(rim)]) for index, vertex in enumerate(rim)}
  parts = []
  for seed in topology.edgeFaces[next(iter(rimEdges))]:
    part = {seed}
    frontier = [seed]
    while frontier and len(part) < len(topology.polygons) // 2:
      face = frontier.pop()
      polygon = topology.polygons[face].tolist()
      for corner in range(4):
        edge = edgeKey(polygon[corner], polygon[(corner + 1) % 4])
        if edge in rimEdges:
          continue
        for neighbour in topology.edgeFaces[edge]:
          if neighbour not in part:
            part.add(neighbour)
            frontier.append(neighbour)
    parts.append(part)
  inside = min(parts, key=len)
  if len(inside) >= len(topology.polygons) // 2:
    raise ValueError("the edge where the lips meet does not close off the inside of the mouth")
  return sorted(inside)
