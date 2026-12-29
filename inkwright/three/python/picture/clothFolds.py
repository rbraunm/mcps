import math
import bpy
import numpy
from mathutils import Vector
from .nodeGraphs import Graph, socketByIdentifier

restAttribute = "restPosition"
fallAttribute = "fall"
outwardAttribute = "restNormal"
softAttribute = "softNormal"
pullAttribute = "pullOffset"
pullTraitAttribute = "pullTrait"
groupName = "picture.softNormals"
armBones = ("clavicle", "shoulder", "upperarm", "lowerarm", "wrist", "finger", "metacarpal")


def cleared(item):
  """Takes off what an earlier look put on the object."""
  for modifier in [modifier for modifier in item.modifiers if modifier.name.startswith("picture.")]:
    item.modifiers.remove(modifier)


def foldable(item, foldData):
  """Gives a cloth mesh what the drawn folds need: each point's place at rest, the direction its cloth falls in (along the arm on a sleeve, down elsewhere), its place beside the nearest point that pulls the cloth, and normals evened out on every frame."""
  mesh = item.data
  mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
  positions = numpy.empty(3 * len(mesh.vertices))
  mesh.vertices.foreach_get("co", positions)
  positions = positions.reshape(-1, 3)
  outward = numpy.empty(3 * len(mesh.vertices))
  mesh.vertices.foreach_get("normal", outward)
  falls = numpy.tile((0.0, 0.0, -1.0), (len(positions), 1))
  corners = numpy.empty(len(mesh.loops), dtype=numpy.int64)
  mesh.loops.foreach_get("vertex_index", corners)
  offsets, traits = numpy.full((len(corners), 3), 9.0), numpy.zeros((len(corners), 3))
  if item.parent is not None and item.parent.type == "ARMATURE":
    toItem = item.matrix_world.inverted() @ item.parent.matrix_world
    bones = item.parent.data.bones
    directions = {group.index: (toItem.to_3x3() @ (bones[group.name].tail_local - bones[group.name].head_local)).normalized()
      for group in item.vertex_groups if group.name in bones and group.name.startswith(armBones)}
    for vertex in mesh.vertices:
      strongest = max(vertex.groups, key=lambda element: element.weight, default=None)
      if strongest is not None and strongest.group in directions:
        falls[vertex.index] = directions[strongest.group]
    paintNames = {slot.material.name.rsplit(".", 1)[1] for slot in item.material_slots}
    pulls = [pull for pull in foldData["pulls"] if paintNames & set(pull["paints"])]
    centers = numpy.empty(3 * len(mesh.polygons))
    mesh.polygons.foreach_get("center", centers)
    sizes = numpy.empty(len(mesh.polygons), dtype=numpy.int64)
    mesh.polygons.foreach_get("loop_total", sizes)
    offsets, traits = besidePulls(positions[corners], numpy.repeat(centers.reshape(-1, 3), sizes, axis=0), pulls, bones, toItem)
  for name, domain, values in ((restAttribute, "POINT", positions), (fallAttribute, "POINT", falls), (outwardAttribute, "POINT", outward),
      (pullAttribute, "CORNER", offsets), (pullTraitAttribute, "CORNER", traits)):
    if name in mesh.attributes:
      mesh.attributes.remove(mesh.attributes[name])
    mesh.attributes.new(name, "FLOAT_VECTOR", domain).data.foreach_set("vector", values.ravel())
  mesh.update()
  modifier = item.modifiers.new(groupName, "NODES")
  modifier.node_group = softGroup(foldData["evening"])


def besidePulls(positions, centers, pulls, bones, toItem):
  """For each corner the pull nearest to its face's middle: the way from it in parts of its reach, and (a number of its own, whether there is one, its reach)."""
  offsets, traits = numpy.full_like(positions, 9.0), numpy.zeros_like(positions)
  nearest = numpy.full(len(positions), 1.3)
  for number, pull in enumerate(pulls):
    for side in ((".L", 1.0), (".R", -1.0)):
      bone = bones[pull["bone"] + side[0]] if pull["bone"] + side[0] in bones else bones[pull["bone"]]
      shift = pull["shift"]
      place = numpy.array(toItem @ (bone.head_local + Vector((shift[0] * side[1], shift[1], shift[2]))))
      distance = numpy.linalg.norm(centers - place, axis=1) / pull["reach"]
      closer = distance < nearest
      nearest[closer] = distance[closer]
      offsets[closer] = (positions[closer] - place) / pull["reach"]
      traits[closer] = (number * 2.0 + side[1], 1.0, pull["reach"])
  return offsets, traits


def softGroup(rounds):
  existing = bpy.data.node_groups.get(groupName)
  if existing is not None and existing["rounds"] == rounds:
    return existing
  group = existing or bpy.data.node_groups.new(groupName, "GeometryNodeTree")
  group["rounds"] = rounds
  group.nodes.clear()
  group.interface.clear()
  group.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
  group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
  graph = Graph(group)
  evened = graph.node("GeometryNodeBlurAttribute", data_type="FLOAT_VECTOR")
  graph.feed(evened.inputs["Value"], graph.node("GeometryNodeInputNormal").outputs["Normal"])
  evened.inputs["Iterations"].default_value = rounds
  stored = graph.node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="POINT")
  graph.feed(stored.inputs["Geometry"], graph.node("NodeGroupInput").outputs[0])
  stored.inputs["Name"].default_value = softAttribute
  graph.feed(stored.inputs["Value"], graph.vectorMath("NORMALIZE", evened.outputs[0]))
  graph.feed(graph.node("NodeGroupOutput").inputs[0], stored.outputs[0])
  return group


def softNormal(graph):
  soft = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=softAttribute)
  turned = graph.node("ShaderNodeVectorTransform", vector_type="NORMAL", convert_from="OBJECT", convert_to="WORLD")
  graph.feed(turned.inputs[0], soft.outputs["Vector"])
  return graph.vectorMath("NORMALIZE", turned.outputs[0])


def readVector(graph, name):
  return graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=name).outputs["Vector"]


def folds(graph, foldData, amount):
  """The drawn folds, as an amount of dark taken from the light: fans of points where something pulls the cloth, and long wedges that lengthen or cut the edge of a shadow that is there."""
  fall = graph.vectorMath("NORMALIZE", readVector(graph, fallAttribute))
  sideways = graph.vectorMath("NORMALIZE", graph.vectorMath("CROSS_PRODUCT", fall, readVector(graph, outwardAttribute)))
  dark = graph.math("MAXIMUM", fans(graph, foldData, fall, sideways), wedges(graph, foldData, fall, sideways))
  return graph.math("MULTIPLY", dark, amount)


def fans(graph, foldData, fall, sideways):
  """Round each pull a small dark mass from which pointed spikes of unequal length and width go out."""
  offset = readVector(graph, pullAttribute)
  number, counts, reach = graph.separate(readVector(graph, pullTraitAttribute))
  across, along = graph.vectorMath("DOT_PRODUCT", offset, sideways), graph.vectorMath("DOT_PRODUCT", offset, fall)
  distance = graph.vectorMath("LENGTH", graph.combine(across, along, 0.0))
  turn = graph.math("MULTIPLY", graph.math("ADD", graph.math("DIVIDE", graph.math("ARCTAN2", across, along), 2.0 * math.pi), 0.5), foldData["spikes"])
  spike = graph.math("FLOOR", turn)
  chance = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="2D")
  graph.feed(chance.inputs["Vector"], graph.combine(spike, graph.math("ROUND", number), 0.0))
  chances = graph.node("ShaderNodeSeparateColor")
  graph.feed(chances.inputs[0], chance.outputs["Color"])
  length = graph.math("ADD", graph.math("MULTIPLY", graph.math("MULTIPLY", chances.outputs[0], chances.outputs[0]), 0.8), 0.2)
  width = graph.math("ADD", graph.math("MULTIPLY", chances.outputs[1], 0.55), 0.5)
  middle = graph.math("ADD", graph.math("MULTIPLY", graph.math("SUBTRACT", chances.outputs[2], 0.5), 0.3), 0.5)
  aside = graph.math("ABSOLUTE", graph.math("SUBTRACT", graph.math("FRACT", turn), middle))
  within = graph.math("SUBTRACT", graph.math("MULTIPLY", graph.math("SUBTRACT", 1.0, graph.math("DIVIDE", distance, length)), graph.math("MULTIPLY", width, 0.5)), aside)
  metres = graph.math("MULTIPLY", graph.math("MULTIPLY", within, 2.0 * math.pi / foldData["spikes"]), graph.math("MULTIPLY", distance, reach))
  core = graph.math("MULTIPLY", graph.math("SUBTRACT", foldData["core"], distance), reach)
  inside = graph.math("ADD", graph.math("DIVIDE", graph.math("MAXIMUM", metres, core), foldData["softness"]), 0.5, clamp=True)
  return graph.math("MULTIPLY", graph.math("MULTIPLY", inside, counts), foldData["pullDepth"])


def wedges(graph, foldData, fall, sideways):
  """Long pointed wedges along the cloth's fall, one to a cell, some rooted above and some below, each with its own lean and width; some are light and cut into the dark. They are too shallow to stand alone in full light."""
  rest = readVector(graph, restAttribute)
  across, along = 1.0 / foldData["spacing"], 1.0 / foldData["length"]
  down = graph.vectorMath("DOT_PRODUCT", rest, fall)
  flattened = graph.vectorMath("ADD", graph.vectorMath("SCALE", rest, scale=across),
    graph.vectorMath("SCALE", fall, scale=graph.math("MULTIPLY", down, along - across)))
  cells = graph.node("ShaderNodeTexVoronoi", voronoi_dimensions="3D", feature="F1")
  graph.feed(cells.inputs["Vector"], flattened)
  cells.inputs["Scale"].default_value = 1.0
  cells.inputs["Randomness"].default_value = 0.8
  chances = graph.node("ShaderNodeSeparateColor")
  graph.feed(chances.inputs[0], cells.outputs["Color"])
  place = graph.vectorMath("SUBTRACT", flattened, cells.outputs["Position"])
  height = graph.vectorMath("DOT_PRODUCT", place, fall)
  lean = graph.math("MULTIPLY", graph.math("MULTIPLY", graph.math("SUBTRACT", chances.outputs[1], 0.5), height), 2.0 * foldData["lean"])
  distance = graph.math("ABSOLUTE", graph.math("SUBTRACT", graph.vectorMath("DOT_PRODUCT", place, sideways), lean))
  rooted = graph.mixValue(graph.math("GREATER_THAN", chances.outputs[0], foldData["rootedAbove"]), 1.0, -1.0)
  along = graph.math("MULTIPLY", height, rooted)
  taper = graph.math("MINIMUM", graph.math("SUBTRACT", 0.5, along), graph.math("MULTIPLY", graph.math("ADD", 0.5, along), 4.0))
  width = graph.math("MULTIPLY", graph.math("MULTIPLY", taper, foldData["width"]), graph.math("ADD", chances.outputs[1], 0.4))
  inside = graph.math("DIVIDE", graph.math("MULTIPLY", graph.math("SUBTRACT", width, distance), foldData["spacing"]), foldData["softness"], clamp=True)
  signed = graph.mixValue(graph.math("GREATER_THAN", chances.outputs[2], foldData["light"]), -1.0, 1.0)
  return graph.math("MULTIPLY", graph.math("MULTIPLY", inside, signed), foldData["depth"])
