import bpy
from common.paints import linearFromHex
from . import celLook
from .nodeGraphs import Graph, emptiedTree

outlineProperty = "ink"
innerProperty = "inkInner"
innerAmounts = {"full": 1.0, "outline": 0.0, "none": -1.0}
markAttribute = "freestyle_edge"
partAttribute = "paintPart"
strokeName = "picture.stroke"
# Line widths are in units of a 960th of the picture's longer side.
drawnWidth = 960.0


def strokes(item, inkData):
  """Marks which lines the object gets (its custom property ink: full; outline for none inside its outline; none), and turns its marked edges into ink strokes that swell and taper."""
  wanted = item.get(outlineProperty, "full")
  if wanted not in innerAmounts:
    raise ValueError(f"{item.name}: the custom property {outlineProperty} is {wanted!r}; it is one of {', '.join(innerAmounts)}")
  item[innerProperty] = innerAmounts[wanted]
  if item.type != "MESH" or wanted == "none":
    return
  mesh = item.data
  marks = mesh.attributes.get(markAttribute)
  if marks is None:
    return
  marked = [False] * len(mesh.edges)
  marks.data.foreach_get("value", marked)
  if not any(marked):
    return
  parts = [slot.material["part"] if slot.material is not None and "part" in slot.material else 0.0 for slot in item.material_slots]
  if partAttribute in mesh.attributes:
    mesh.attributes.remove(mesh.attributes[partAttribute])
  mesh.attributes.new(partAttribute, "FLOAT", "FACE").data.foreach_set("value", [parts[polygon.material_index] for polygon in mesh.polygons])
  modifier = item.modifiers.new(strokeName, "NODES")
  modifier.node_group = strokeGroup(inkData)


def strokeMaterial(inkData):
  material = bpy.data.materials.get(strokeName) or bpy.data.materials.new(strokeName)
  if material.node_tree is None:
    material.use_nodes = True
  graph = Graph(emptiedTree(material))
  part = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=partAttribute).outputs["Fac"]
  color = (*linearFromHex(inkData["colour"]), 1.0)
  celLook.writeFigure(graph, 1.0, 0.0, part, color, color)
  return material


def lineWidth(graph, inkData, pixelsPerMetre):
  """How wide a line is drawn on something that size on the screen."""
  return graph.math("MINIMUM", graph.math("MAXIMUM", graph.math("MULTIPLY", pixelsPerMetre, inkData["metres"]), inkData["thinnest"]), inkData["heaviest"])


def strokeGroup(inkData):
  group = bpy.data.node_groups.get(strokeName) or bpy.data.node_groups.new(strokeName, "GeometryNodeTree")
  group.nodes.clear()
  group.interface.clear()
  group.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
  group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
  graph = Graph(group)
  given = graph.node("NodeGroupInput").outputs[0]
  marked = graph.node("GeometryNodeInputNamedAttribute", data_type="BOOLEAN")
  marked.inputs["Name"].default_value = markAttribute
  part = graph.node("GeometryNodeInputNamedAttribute", data_type="FLOAT")
  part.inputs["Name"].default_value = partAttribute
  known = graph.node("GeometryNodeCaptureAttribute", domain="EDGE")
  known.capture_items.new("BOOLEAN", "marked")
  known.capture_items.new("FLOAT", "part")
  graph.feed(known.inputs["Geometry"], given)
  graph.feed(known.inputs["marked"], marked.outputs["Attribute"])
  graph.feed(known.inputs["part"], part.outputs["Attribute"])
  # A stroke must not take the mesh's attributes along: it would carry them per point, and joining would then turn the mesh's own from faces to points.
  bare = graph.node("GeometryNodeRemoveAttribute")
  graph.feed(bare.inputs["Geometry"], known.outputs["Geometry"])
  bare.inputs["Pattern Mode"].default_value = "Wildcard"
  bare.inputs["Name"].default_value = "*"
  chains = graph.node("GeometryNodeMeshToCurve")
  graph.feed(chains.inputs["Mesh"], bare.outputs[0])
  graph.feed(chains.inputs["Selection"], known.outputs["marked"])
  position = graph.node("GeometryNodeInputPosition").outputs[0]
  evened = graph.node("GeometryNodeBlurAttribute", data_type="FLOAT_VECTOR")
  graph.feed(evened.inputs["Value"], position)
  evened.inputs["Iterations"].default_value = 2
  moved = graph.node("GeometryNodeSetPosition")
  graph.feed(moved.inputs["Geometry"], chains.outputs[0])
  camera = graph.node("GeometryNodeInputActiveCamera").outputs[0]
  placed = graph.node("GeometryNodeObjectInfo", transform_space="RELATIVE")
  graph.feed(placed.inputs["Object"], camera)
  lens = graph.node("GeometryNodeCameraInfo")
  graph.feed(lens.inputs["Camera"], camera)
  # A stroke lies on the skin; a few millimetres toward the eye keep the skin from swallowing it.
  toEye = graph.vectorMath("NORMALIZE", graph.vectorMath("SUBTRACT", placed.outputs["Location"], position))
  graph.feed(moved.inputs["Position"], graph.vectorMath("ADD", evened.outputs[0], graph.vectorMath("SCALE", toEye, scale=inkData["lift"])))
  sensor = graph.separate(lens.outputs["Sensor"])[0]
  distance = graph.vectorMath("DISTANCE", placed.outputs["Location"], position)
  shown = graph.node("GeometryNodeSwitch", input_type="FLOAT")
  graph.feed(shown.inputs["Switch"], lens.outputs["Is Orthographic"])
  graph.feed(shown.inputs["False"], graph.math("DIVIDE", graph.math("MULTIPLY", distance, sensor), lens.outputs["Focal Length"]))
  graph.feed(shown.inputs["True"], lens.outputs["Orthographic Scale"])
  pixelsPerMetre = graph.math("DIVIDE", drawnWidth, shown.outputs[0])
  wide = graph.math("MULTIPLY", lineWidth(graph, inkData, pixelsPerMetre), inkData["inner"])
  parameter = graph.node("GeometryNodeSplineParameter")
  swell = graph.math("MULTIPLY", graph.math("POWER", graph.math("SINE", graph.math("MULTIPLY", parameter.outputs["Factor"], 3.14159265)), 0.6), 1.15)
  longOnScreen = graph.math("MULTIPLY", graph.node("GeometryNodeSplineLength").outputs["Length"], pixelsPerMetre)
  kept = graph.math("DIVIDE", graph.math("SUBTRACT", longOnScreen, inkData["shortest"]), inkData["shortest"], clamp=True)
  radius = graph.math("DIVIDE", graph.math("MULTIPLY", graph.math("MULTIPLY", wide, 0.5), graph.math("MULTIPLY", swell, kept)), pixelsPerMetre)
  round = graph.node("GeometryNodeCurvePrimitiveCircle", mode="RADIUS")
  round.inputs["Resolution"].default_value = 5
  round.inputs["Radius"].default_value = 1.0
  tubes = graph.node("GeometryNodeCurveToMesh")
  graph.feed(tubes.inputs["Curve"], moved.outputs[0])
  graph.feed(tubes.inputs["Profile Curve"], round.outputs["Curve"])
  graph.feed(tubes.inputs["Scale"], radius)
  inked = graph.node("GeometryNodeSetMaterial")
  painted = graph.node("GeometryNodeStoreNamedAttribute", data_type="FLOAT", domain="FACE")
  graph.feed(painted.inputs["Geometry"], tubes.outputs[0])
  painted.inputs["Name"].default_value = partAttribute
  graph.feed(painted.inputs["Value"], known.outputs["part"])
  graph.feed(inked.inputs["Geometry"], painted.outputs[0])
  inked.inputs["Material"].default_value = bpy.data.materials[strokeName]
  joined = graph.node("GeometryNodeJoinGeometry")
  graph.feed(joined.inputs[0], inked.outputs[0])
  graph.feed(joined.inputs[0], given)
  graph.feed(graph.node("NodeGroupOutput").inputs[0], joined.outputs[0])
  return group
