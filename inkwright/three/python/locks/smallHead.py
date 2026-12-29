import bpy

modifierName = "small"
paintAttribute = "smallPaint"
shiftAttribute = "partShift"
# Below this share of the picture's height the head shows no dark sides on its locks.
smallShare = 0.16


def simplify(hair, centre, height, paintNames):
  """Where the head is small in the active camera, faces whose smallPaint names a paint (its slot, from 1) take that paint, so that only the big shapes stay."""
  groupName = f"{hair.name}.{modifierName}"
  tree = bpy.data.node_groups.get(groupName)
  if tree is not None:
    bpy.data.node_groups.remove(tree)
  tree = bpy.data.node_groups.new(groupName, "GeometryNodeTree")
  tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
  tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

  def node(kind, inputs=(), **settings):
    made = tree.nodes.new(kind)
    for name, value in settings.items():
      setattr(made, name, value)
    for name, value in dict(inputs).items():
      if isinstance(value, bpy.types.NodeSocket):
        tree.links.new(value, made.inputs[name])
      else:
        made.inputs[name].default_value = value
    return made

  camera = node("GeometryNodeInputActiveCamera").outputs[0]
  lens = node("GeometryNodeCameraInfo", {"Camera": camera}).outputs
  place = node("GeometryNodeObjectInfo", {"Object": camera}, transform_space="RELATIVE").outputs["Location"]
  distance = node("ShaderNodeVectorMath", {0: place, 1: tuple(centre)}, operation="DISTANCE").outputs["Value"]
  away = node("GeometryNodeSwitch", {"Switch": lens["Is Orthographic"], "False": distance, "True": 1.0}, input_type="FLOAT").outputs[0]
  magnified = node("FunctionNodeSeparateMatrix", {0: lens["Projection Matrix"]}).outputs["Column 2 Row 2"]
  tall = node("ShaderNodeMath", {0: magnified, 1: height / 2.0}, operation="MULTIPLY").outputs[0]
  share = node("ShaderNodeMath", {0: tall, 1: away}, operation="DIVIDE").outputs[0]
  small = node("ShaderNodeMath", {0: share, 1: smallShare}, operation="LESS_THAN").outputs[0]
  wanted = node("GeometryNodeInputNamedAttribute", {"Name": paintAttribute}, data_type="FLOAT").outputs["Attribute"]
  chosen = node("ShaderNodeMath", {0: wanted, 1: small}, operation="MULTIPLY").outputs[0]
  shown = node("NodeGroupInput").outputs[0]
  for index, _ in enumerate(paintNames):
    takes = node("ShaderNodeMath", {0: chosen, 1: index + 1.0, 2: 0.1}, operation="COMPARE").outputs[0]
    painted = node("GeometryNodeSetMaterial", {"Geometry": shown, "Selection": takes, "Material": hair.data.materials[index]}).outputs[0]
    shown = node("GeometryNodeStoreNamedAttribute", {"Geometry": painted, "Selection": takes, "Name": shiftAttribute, "Value": 0.0}, data_type="FLOAT", domain="FACE").outputs[0]
  node("NodeGroupOutput", {0: shown})
  hair.modifiers.new(modifierName, "NODES").node_group = tree
