import numpy
from . import skinDecal
from .drawnFace import outward

# The upper teeth as one white strip, in half eye distances: its upper and its lower edge, each as (how far above the mouth's line, how far behind it).
# The upper edge lies deeper, and both do toward the corners, or lips that draw back would let the teeth through.
edges = ((0.34, 0.32), (-0.11, 0.16))
deeperAtCorners = 0.1
reach = 0.96
stations = 25


def build(figure):
  """What an open mouth shows: the upper teeth as one light shape that stays with the skull, and a dark inside. Returns the teeth."""
  own = figure.own
  rim = own.places[figure.topology.mouthRim()]
  rim = rim[numpy.argsort(rim[:, 0])]
  across = numpy.linspace(rim[0, 0], rim[-1, 0], stations) * reach
  forward, up = (numpy.interp(across, rim[:, 0], rim[:, axis]) for axis in (1, 2))
  deeper = deeperAtCorners * (across / numpy.abs(across).max()) ** 2
  rows = [numpy.stack([across, forward - behind - deeper, up + height], axis=1) for height, behind in edges]
  points = own.origin + numpy.concatenate(rows) * outward * own.unit
  faces = [(index, index + stations, index + stations + 1, index + 1) for index in range(stations - 1)]
  item = skinDecal.meshObject(f"{figure.who.name}.teeth", points, faces, [figure.paint("teeth")], figure.collections(), figure.rig)
  item["ink"] = "none"
  item.vertex_groups.new(name="head").add(list(range(len(points))), 1.0, "REPLACE")
  figure.paintFaces(figure.topology.faceIndices[figure.topology.enclosed(figure.topology.mouthRim())], "mouthInside")
  return item
