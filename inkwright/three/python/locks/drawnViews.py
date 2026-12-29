import math
from locks.cameraNodes import CameraNodes

modifierName = "views"
fromAttribute = "seenFrom"
toAttribute = "seenTo"
everywhere = (-180.0, 180.0)


def choose(hair, centre):
  """Hair is drawn anew for the front and for the side of a head: each lock shows only while the active camera stands within its azimuths, as seen from the head."""
  nodes = CameraNodes(hair, modifierName)
  toward = nodes.node("ShaderNodeVectorMath", {0: nodes.place, 1: tuple(centre)}, operation="SUBTRACT").outputs["Vector"]
  x, y, _ = nodes.node("ShaderNodeSeparateXYZ", {0: toward}).outputs
  azimuth = nodes.math("MULTIPLY", nodes.math("ARCTAN2", x, nodes.math("MULTIPLY", y, -1.0)), 180.0 / math.pi)
  before = nodes.math("LESS_THAN", azimuth, nodes.attribute(fromAttribute))
  beyond = nodes.math("GREATER_THAN", azimuth, nodes.attribute(toAttribute))
  hidden = nodes.math("MAXIMUM", before, beyond)
  nodes.finish(hair, nodes.node("GeometryNodeDeleteGeometry", {"Geometry": nodes.source, "Selection": hidden}, domain="FACE").outputs[0], modifierName)
