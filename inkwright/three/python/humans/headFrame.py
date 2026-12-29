import bpy
import numpy
from common import paints

nodesName = "headFrame"
# Places on the reference head, in half eye distances (across, forward, up): four points of the skull that no expression moves.
skullPlaces = {"skullLeft": (2.3, -2.2, 1.6), "skullRight": (-2.3, -2.2, 1.6), "skullTop": (0.0, -2.2, 3.4), "skullBack": (0.0, -5.4, 0.6)}


def build(figure):
  """Says on every vertex how the skull is turned now, for shadow planes that must hold to the skull and not to skin an expression pulls."""
  mesh = figure.body.data
  coordinates = figure.coordinates()
  own = figure.own
  for name, place in skullPlaces.items():
    candidates = figure.topology.polygons.ravel()
    chosen = candidates[numpy.linalg.norm(own.places[candidates] - place, axis=1).argmin()]
    marks = numpy.zeros(len(coordinates), dtype=bool)
    marks[chosen] = True
    mesh.attributes.new(name, "BOOLEAN", "POINT").data.foreach_set("value", marks)
  modifier = figure.body.modifiers.new(nodesName, "NODES")
  modifier.node_group = nodes()
  figure.body.modifiers.move(len(figure.body.modifiers) - 1, figure.body.modifiers.find("Armature") + 1)


def axesOf(figure):
  """The skull's three axes at rest as rows, made the same way as the nodes make them of the posed skull."""
  mesh = figure.body.data
  coordinates = figure.coordinates()
  places = []
  for name in skullPlaces:
    marks = numpy.empty(len(coordinates), dtype=bool)
    mesh.attributes[name].data.foreach_get("value", marks)
    places.append(coordinates[marks].mean(axis=0))
  left, right, top, back = places
  across = (left - right) / numpy.linalg.norm(left - right)
  rise = top - back
  up = rise - across * (rise @ across)
  up /= numpy.linalg.norm(up)
  return numpy.array([across, up, numpy.cross(across, up)])


def nodes():
  group = bpy.data.node_groups.get(nodesName)
  if group is not None:
    return group
  group = bpy.data.node_groups.new(nodesName, "GeometryNodeTree")
  group.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
  group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
  given = group.nodes.new("NodeGroupInput").outputs[0]
  position = group.nodes.new("GeometryNodeInputPosition").outputs[0]

  def place(name):
    marked = group.nodes.new("GeometryNodeInputNamedAttribute")
    marked.data_type = "BOOLEAN"
    marked.inputs["Name"].default_value = name
    found = group.nodes.new("GeometryNodeAttributeStatistic")
    found.data_type, found.domain = "FLOAT_VECTOR", "POINT"
    group.links.new(given, found.inputs["Geometry"])
    group.links.new(next(socket for socket in marked.outputs if socket.enabled), found.inputs["Selection"])
    group.links.new(position, next(socket for socket in found.inputs if socket.name == "Attribute" and socket.enabled))
    return next(socket for socket in found.outputs if socket.name == "Mean" and socket.enabled)

  def calculated(operation, first, second=None):
    node = group.nodes.new("ShaderNodeVectorMath")
    node.operation = operation
    group.links.new(first, node.inputs[0])
    if second is not None:
      group.links.new(second, node.inputs[3] if operation == "SCALE" else node.inputs[1])
    return node.outputs["Value"] if operation == "DOT_PRODUCT" else node.outputs[0]

  left, right, top, back = (place(name) for name in skullPlaces)
  across = calculated("NORMALIZE", calculated("SUBTRACT", left, right))
  rise = calculated("SUBTRACT", top, back)
  up = calculated("NORMALIZE", calculated("SUBTRACT", rise, calculated("SCALE", across, calculated("DOT_PRODUCT", rise, across))))
  geometry = given
  for name, axis in zip(paints.skullAxisAttributes, (across, up, calculated("CROSS_PRODUCT", across, up))):
    stored = group.nodes.new("GeometryNodeStoreNamedAttribute")
    stored.data_type, stored.domain = "FLOAT_VECTOR", "POINT"
    stored.inputs["Name"].default_value = name
    group.links.new(geometry, stored.inputs["Geometry"])
    group.links.new(axis, next(socket for socket in stored.inputs if socket.name == "Value" and socket.enabled))
    geometry = stored.outputs[0]
  group.links.new(geometry, group.nodes.new("NodeGroupOutput").inputs[0])
  return group
