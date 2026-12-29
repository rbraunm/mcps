import bpy
import numpy

nodesName = "drawnBySize"
drawnWidth = 960.0
# Pixels a metre covers, in a picture 960 wide, from which on a face is drawn as it is measured; below it is drawn simpler.
fullSize = 1300.0
# How far (as a cosine) a side may be turned to the camera before its stroke begins to fade, and where it is gone.
fadesFrom, goneAt = 0.2, 0.42
outlineGrowth = 0.9
indexAttributes = ("heldFirst", "heldLast", "twin", "before", "after")
attributes = ("fullWidth", "leastWidth", "growth", "aside", "nearOnly", "side", "towardEye", *indexAttributes)


def build(item, ribbons):
  """Draws ribbons for the size the camera shows them at: those that carry the face grow heavier than the head shrinks, down to a least width in pixels, away from the place that holds them; the others only say how thin they have become, and the picture leaves them out. A stroke that has a twin on the other side of the face fades when its own side is turned to the camera: there the edge between light and shade says it, and grows on the side turned away, where it is an outline; one that is only an outline shows on that side alone, and one that the turned head hides shows on the near side alone. A stroke may turn its whole width to the camera, as a pen draws it, and then lies a little toward the eye."""
  mesh = item.data
  for name, values in ribbons.items():
    mesh.attributes.new(name, "INT" if name in indexAttributes else "FLOAT", "POINT").data.foreach_set("value", numpy.asarray(values))
  item.modifiers.new(nodesName, "NODES").node_group = nodes()


def nodes():
  group = bpy.data.node_groups.get(nodesName)
  if group is not None:
    return group
  group = bpy.data.node_groups.new(nodesName, "GeometryNodeTree")
  group.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
  group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

  def node(kind, **settings):
    made = group.nodes.new(kind)
    for name, value in settings.items():
      setattr(made, name, value)
    return made

  def feed(socket, source):
    if isinstance(source, bpy.types.NodeSocket):
      group.links.new(source, socket)
    else:
      socket.default_value = source

  def shown(sockets, name):
    return next(socket for socket in sockets if socket.name == name and socket.enabled)

  def math(operation, *operands, clamp=False):
    made = node("ShaderNodeMath", operation=operation, use_clamp=clamp)
    for socket, operand in zip(made.inputs, operands):
      feed(socket, operand)
    return made.outputs[0]

  def vector(operation, first, second, scale=None):
    made = node("ShaderNodeVectorMath", operation=operation)
    feed(made.inputs[0], first)
    if second is not None:
      feed(made.inputs[1], second)
    if scale is not None:
      feed(shown(made.inputs, "Scale"), scale)
    return made.outputs["Value"] if operation in ("DISTANCE", "DOT_PRODUCT", "LENGTH") else made.outputs[0]

  def named(name, kind="FLOAT"):
    made = node("GeometryNodeInputNamedAttribute", data_type=kind)
    made.inputs["Name"].default_value = name
    return shown(made.outputs, "Attribute")

  given = node("NodeGroupInput").outputs[0]
  position = node("GeometryNodeInputPosition").outputs[0]

  def placeOf(index):
    made = node("GeometryNodeSampleIndex", data_type="FLOAT_VECTOR", domain="POINT")
    feed(made.inputs["Geometry"], given)
    feed(shown(made.inputs, "Value"), position)
    feed(made.inputs["Index"], index)
    return shown(made.outputs, "Value")

  camera = node("GeometryNodeInputActiveCamera").outputs[0]
  placed = node("GeometryNodeObjectInfo", transform_space="RELATIVE")
  feed(placed.inputs["Object"], camera)
  lens = node("GeometryNodeCameraInfo")
  feed(lens.inputs["Camera"], camera)
  sensor = node("ShaderNodeSeparateXYZ")
  feed(sensor.inputs[0], lens.outputs["Sensor"])
  across = node("GeometryNodeSwitch", input_type="FLOAT")
  feed(across.inputs["Switch"], lens.outputs["Is Orthographic"])
  feed(across.inputs["False"], math("DIVIDE", math("MULTIPLY", vector("DISTANCE", placed.outputs["Location"], position), sensor.outputs[0]), lens.outputs["Focal Length"]))
  feed(across.inputs["True"], lens.outputs["Orthographic Scale"])
  pixelsPerMetre = math("DIVIDE", drawnWidth, across.outputs[0])

  smallness = math("SUBTRACT", 1.0, math("DIVIDE", pixelsPerMetre, fullSize), clamp=True)
  width = named("fullWidth")
  grown = math("MULTIPLY", width, math("ADD", 1.0, math("MULTIPLY", named("growth"), smallness)))
  least = math("DIVIDE", math("MULTIPLY", named("leastWidth"), math("MULTIPLY", smallness, 2.0, clamp=True)), pixelsPerMetre)
  index = node("GeometryNodeInputIndex").outputs[0]
  twin = named("twin", "INT")
  apart = vector("NORMALIZE", vector("SUBTRACT", position, placeOf(twin)), None)
  toCamera = vector("NORMALIZE", vector("SUBTRACT", placed.outputs["Location"], position), None)
  turned = math("MULTIPLY", math("SUBTRACT", 1.0, math("COMPARE", twin, index, 0.5)), vector("DOT_PRODUCT", apart, toCamera))
  fading = math("DIVIDE", math("SUBTRACT", goneAt, turned), goneAt - fadesFrom, clamp=True)
  outline = math("DIVIDE", math("SUBTRACT", math("MULTIPLY", turned, -1.0), fadesFrom), goneAt - fadesFrom, clamp=True)
  aside = named("aside")
  nearOnly = named("nearOnly")
  shownShare = math("ADD", math("ADD", math("MULTIPLY", aside, outline), math("MULTIPLY", nearOnly, math("SUBTRACT", 1.0, outline))),
    math("MULTIPLY", math("SUBTRACT", math("SUBTRACT", 1.0, aside), nearOnly), math("ADD", fading, math("MULTIPLY", outline, outlineGrowth))))
  drawn = math("MULTIPLY", math("MAXIMUM", grown, least), math("MAXIMUM", shownShare, 0.001))
  held = vector("SCALE", vector("ADD", placeOf(named("heldFirst", "INT")), placeOf(named("heldLast", "INT"))), None, 0.5)
  moved = node("GeometryNodeSetPosition")
  feed(moved.inputs["Geometry"], given)
  ratio = math("DIVIDE", drawn, width)
  spoke = vector("SUBTRACT", position, held)
  side = named("side")
  along = vector("SUBTRACT", placeOf(named("after", "INT")), placeOf(named("before", "INT")))
  wide = vector("SCALE", vector("NORMALIZE", vector("CROSS_PRODUCT", along, toCamera), None), None, math("MULTIPLY", side, vector("LENGTH", spoke, None)))
  onSkin = math("COMPARE", side, 0.0, 0.5)
  spread = vector("ADD", vector("SCALE", spoke, None, onSkin), wide)
  feed(moved.inputs["Position"], vector("ADD", vector("ADD", held, vector("SCALE", spread, None, ratio)), vector("SCALE", toCamera, None, named("towardEye"))))
  stored = node("GeometryNodeStoreNamedAttribute", data_type="FLOAT", domain="POINT")
  stored.inputs["Name"].default_value = "strokeWidth"
  feed(stored.inputs["Geometry"], moved.outputs[0])
  feed(shown(stored.inputs, "Value"), drawn)
  feed(node("NodeGroupOutput").inputs[0], stored.outputs[0])
  return group
