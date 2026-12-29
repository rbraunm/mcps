import numpy
from . import meshData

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
  figure.paintFaces(figure.topology.faceIndices[figure.topology.enclosed(figure.topology.mouthRim())], "mouthInside")
