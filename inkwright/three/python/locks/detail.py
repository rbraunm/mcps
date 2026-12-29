import bpy

detailModifier = "detail"
detailAttribute = "detail"


def fade(hair, centre, height):
  """Leaves out the drawn cuts whose detail is above the share of the picture's height that the head fills in the active camera."""
  groupName = f"{hair.name}.{detailModifier}"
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
    for index, value in enumerate(inputs):
      if isinstance(value, bpy.types.NodeSocket):
        tree.links.new(value, made.inputs[index])
      elif value is not None:
        made.inputs[index].default_value = value
    return made

  camera = node("GeometryNodeInputActiveCamera").outputs[0]
  lens = node("GeometryNodeCameraInfo", (camera,)).outputs
  place = node("GeometryNodeObjectInfo", (camera,), transform_space="RELATIVE").outputs["Location"]
  distance = node("ShaderNodeVectorMath", (place, tuple(centre)), operation="DISTANCE").outputs["Value"]
  away = node("GeometryNodeSwitch", (lens["Is Orthographic"], distance, 1.0), input_type="FLOAT").outputs[0]
  magnified = node("FunctionNodeSeparateMatrix", (lens["Projection Matrix"],)).outputs["Column 2 Row 2"]
  tall = node("ShaderNodeMath", (magnified, height / 2.0), operation="MULTIPLY").outputs[0]
  share = node("ShaderNodeMath", (tall, away), operation="DIVIDE").outputs[0]
  detail = node("GeometryNodeInputNamedAttribute", (detailAttribute,), data_type="FLOAT").outputs[0]
  tooFine = node("FunctionNodeCompare", (detail, share), data_type="FLOAT", operation="GREATER_THAN").outputs[0]
  source = node("NodeGroupInput").outputs[0]
  kept = node("GeometryNodeDeleteGeometry", (source, tooFine), domain="POINT").outputs[0]
  node("NodeGroupOutput", (kept,))
  hair.modifiers.new(detailModifier, "NODES").node_group = tree
