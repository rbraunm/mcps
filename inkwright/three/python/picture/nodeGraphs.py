import bpy


def socketByIdentifier(sockets, identifier):
  for socket in sockets:
    if socket.identifier == identifier:
      return socket
  raise KeyError(f"no socket {identifier!r} among {[socket.identifier for socket in sockets]}")


class Graph:
  """Builds a node tree with one call per node; an operand is a socket to link or a value to set."""

  def __init__(self, tree):
    self.tree = tree

  def node(self, kind, **settings):
    node = self.tree.nodes.new(kind)
    for name, value in settings.items():
      setattr(node, name, value)
    return node

  def feed(self, socket, source):
    if isinstance(source, bpy.types.NodeSocket):
      self.tree.links.new(source, socket)
    else:
      socket.default_value = source

  def math(self, operation, *operands, clamp=False):
    node = self.node("ShaderNodeMath", operation=operation, use_clamp=clamp)
    for socket, operand in zip(node.inputs, operands):
      self.feed(socket, operand)
    return node.outputs[0]

  def vectorMath(self, operation, *operands, scale=None):
    node = self.node("ShaderNodeVectorMath", operation=operation)
    for socket, operand in zip(node.inputs, operands):
      self.feed(socket, operand)
    if scale is not None:
      self.feed(socketByIdentifier(node.inputs, "Scale"), scale)
    return node.outputs[1] if operation in ("LENGTH", "DISTANCE", "DOT_PRODUCT") else node.outputs[0]

  def mixColor(self, factor, first, second, blend="MIX", clamp=False):
    node = self.node("ShaderNodeMix", data_type="RGBA", blend_type=blend, clamp_result=clamp)
    self.feed(socketByIdentifier(node.inputs, "Factor_Float"), factor)
    self.feed(socketByIdentifier(node.inputs, "A_Color"), first)
    self.feed(socketByIdentifier(node.inputs, "B_Color"), second)
    return socketByIdentifier(node.outputs, "Result_Color")

  def mixValue(self, factor, first, second):
    node = self.node("ShaderNodeMix", data_type="FLOAT")
    self.feed(socketByIdentifier(node.inputs, "Factor_Float"), factor)
    self.feed(socketByIdentifier(node.inputs, "A_Float"), first)
    self.feed(socketByIdentifier(node.inputs, "B_Float"), second)
    return socketByIdentifier(node.outputs, "Result_Float")

  def combine(self, x, y, z):
    node = self.node("ShaderNodeCombineXYZ")
    for socket, operand in zip(node.inputs, (x, y, z)):
      self.feed(socket, operand)
    return node.outputs[0]

  def separate(self, vector):
    node = self.node("ShaderNodeSeparateXYZ")
    self.feed(node.inputs[0], vector)
    return node.outputs

  def noise(self, vector, scale, detail=2.0, roughness=0.5, dimensions="3D", w=None):
    node = self.node("ShaderNodeTexNoise", noise_dimensions=dimensions)
    self.feed(node.inputs["Vector"], vector)
    self.feed(node.inputs["Scale"], scale)
    self.feed(node.inputs["Detail"], detail)
    self.feed(node.inputs["Roughness"], roughness)
    if w is not None:
      self.feed(node.inputs["W"], w)
    return node.outputs[0]

  def value(self, name, number):
    node = self.node("ShaderNodeValue", name=name)
    node.outputs[0].default_value = number
    return node.outputs[0]


def drive(owner, path, expression, variables, index=None):
  """A driver on owner.path; variables maps a name to (object, data path). The expression stays simple arithmetic so Blender runs it without script permission."""
  if index is None:
    owner.driver_remove(path)
    curve = owner.driver_add(path)
  else:
    owner.driver_remove(path, index)
    curve = owner.driver_add(path, index)
  driver = curve.driver
  driver.type = "SCRIPTED"
  for name, (target, dataPath) in variables.items():
    variable = driver.variables.new()
    variable.name = name
    variable.type = "SINGLE_PROP"
    variable.targets[0].id = target
    variable.targets[0].data_path = dataPath
  driver.expression = expression
  return curve


def emptiedTree(material):
  tree = material.node_tree
  if tree is None:
    raise RuntimeError(f"material {material.name} has no node tree")
  tree.nodes.clear()
  return tree


def requiredCollection(name, parent=None):
  """The collection of that name, made (and linked under parent) when it does not exist yet."""
  collection = bpy.data.collections.get(name)
  if collection is None:
    collection = bpy.data.collections.new(name)
    if parent is not None:
      parent.children.link(collection)
  return collection
