import bpy


class CameraNodes:
  """A geometry node tree for a head of hair, with what the active camera sees of the head: from where, and how large."""

  def __init__(self, hair, name):
    treeName = f"{hair.name}.{name}"
    earlier = bpy.data.node_groups.get(treeName)
    if earlier is not None:
      bpy.data.node_groups.remove(earlier)
    self.tree = bpy.data.node_groups.new(treeName, "GeometryNodeTree")
    self.tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    self.tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    self.source = self.node("NodeGroupInput").outputs[0]
    self.camera = self.node("GeometryNodeInputActiveCamera").outputs[0]
    self.place = self.node("GeometryNodeObjectInfo", {"Object": self.camera}, transform_space="RELATIVE").outputs["Location"]

  def node(self, kind, inputs=(), **settings):
    made = self.tree.nodes.new(kind)
    for name, value in settings.items():
      setattr(made, name, value)
    for name, value in dict(inputs).items():
      if isinstance(value, bpy.types.NodeSocket):
        self.tree.links.new(value, made.inputs[name])
      else:
        made.inputs[name].default_value = value
    return made

  def math(self, operation, *values):
    return self.node("ShaderNodeMath", dict(enumerate(values)), operation=operation).outputs[0]

  def attribute(self, name):
    return self.node("GeometryNodeInputNamedAttribute", {"Name": name}, data_type="FLOAT").outputs["Attribute"]

  def finish(self, hair, geometry, modifierName):
    self.node("NodeGroupOutput", {0: geometry})
    hair.modifiers.new(modifierName, "NODES").node_group = self.tree
