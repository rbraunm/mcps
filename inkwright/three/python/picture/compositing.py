import bpy
from common.paints import linearFromHex
from .nodeGraphs import Graph, drive

treeName = "picture.finish"
flareSlots = 4


def setUp(scene, control, lightData):
  """The finishing of a frame: bloom from real lights, light edge on the figures, ink lines, stars of light, the drained grade, film grain."""
  group = bpy.data.node_groups.get(treeName) or bpy.data.node_groups.new(treeName, "CompositorNodeTree")
  group.nodes.clear()
  group.interface.clear()
  group.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
  scene.compositing_node_group = group
  scene["picture.edgeWidth"] = float(lightData["edge"]["width"])
  scene.render.use_compositing = True
  graph = Graph(group)
  layers = graph.node("CompositorNodeRLayers")
  layers.scene = scene
  image = bloomed(graph, layers.outputs["Image"], lightData["bloom"])
  image = lightEdge(graph, image, layers.outputs["Depth"], layers.outputs["figure"], lightData["edge"])
  inked = graph.node("CompositorNodeAlphaOver")
  graph.feed(inked.inputs["Background"], image)
  graph.feed(inked.inputs["Foreground"], layers.outputs["Freestyle"])
  image = inked.outputs[0]
  for slot in range(flareSlots):
    image = flare(graph, image, slot, lightData["flare"])
  image = drained(graph, group, control, image, layers.outputs["figure"], lightData["drained"])
  image = grained(graph, image, lightData["grain"])
  output = graph.node("NodeGroupOutput")
  graph.feed(output.inputs[0], image)


def bloomed(graph, image, bloomData):
  """A glow round whatever is brighter than the threshold: only things that give light are painted that bright."""
  glare = graph.node("CompositorNodeGlare")
  graph.feed(glare.inputs["Image"], image)
  glare.inputs["Type"].default_value = "Bloom"
  glare.inputs["Threshold"].default_value = bloomData["threshold"]
  glare.inputs["Strength"].default_value = bloomData["strength"]
  glare.inputs["Size"].default_value = bloomData["size"]
  return glare.outputs["Image"]


def lightEdge(graph, image, depth, figure, edgeData):
  """A thin line of light inside every figure edge that faces the light's place on the screen; the frame's aim says where that is and how hard the light."""
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  source = graph.combine(graph.value("edgeSourceX", 0.0), graph.value("edgeSourceY", 0.0), 0.0)
  toward = graph.vectorMath("NORMALIZE", graph.vectorMath("SUBTRACT", source, coordinates.outputs["Pixel"]))
  reach = graph.math("MULTIPLY", graph.value("edgeWidth", edgeData["width"]), graph.value("edgeToward", 1.0))
  # Displace shows at each pixel the picture from the other side of the vector, hence the minus.
  offset = graph.vectorMath("SCALE", toward, scale=graph.math("MULTIPLY", reach, -1.0))
  beyond = graph.node("CompositorNodeDisplace")
  graph.feed(beyond.inputs["Image"], depth)
  graph.feed(beyond.inputs["Displacement"], offset)
  step = graph.math("SUBTRACT", beyond.outputs[0], depth)
  facing = graph.math("GREATER_THAN", step, graph.math("MULTIPLY", depth, edgeData["step"]))
  mask = graph.math("MULTIPLY", facing, figure)
  smooth = graph.node("CompositorNodeAntiAliasing")
  graph.feed(smooth.inputs["Image"], mask)
  hard = graph.value("edgeHard", 0.0)
  color = graph.mixColor(hard, (*linearFromHex(edgeData["colour"]), 1.0), (*linearFromHex(edgeData["hardColour"]), 1.0))
  strength = graph.mixValue(hard, edgeData["strength"], edgeData["hardStrength"])
  return graph.mixColor(graph.math("MULTIPLY", smooth.outputs[0], strength), image, color)


def flare(graph, image, slot, flareData):
  """A drawn star of light with a soft glow, where the frame's aim puts it: a hard four-pointed star, shorter points between, a round core."""
  center = graph.combine(graph.value(f"flare{slot}X", 0.0), graph.value(f"flare{slot}Y", 0.0), 0.0)
  size = graph.math("MAXIMUM", graph.value(f"flare{slot}Size", 1.0), 0.001)
  strength = graph.value(f"flare{slot}Strength", 0.0)
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  away = graph.vectorMath("SCALE", graph.vectorMath("SUBTRACT", coordinates.outputs["Pixel"], center), scale=graph.math("DIVIDE", 1.0, size))
  parts = graph.separate(away)
  x, y = graph.math("ABSOLUTE", parts[0]), graph.math("ABSOLUTE", parts[1])
  distance = graph.math("ADD", graph.math("MULTIPLY", x, x), graph.math("MULTIPLY", y, y))
  glow = graph.math("MULTIPLY", graph.math("EXPONENT", graph.math("MULTIPLY", distance, -flareData["glowTightness"])), flareData["glow"])
  long = graph.math("LESS_THAN", graph.math("ADD", graph.math("SQRT", x), graph.math("SQRT", y)), 1.0)
  slantX = graph.math("ABSOLUTE", graph.math("MULTIPLY", graph.math("ADD", parts[0], parts[1]), 0.7071))
  slantY = graph.math("ABSOLUTE", graph.math("MULTIPLY", graph.math("SUBTRACT", parts[0], parts[1]), 0.7071))
  short = graph.math("LESS_THAN", graph.math("ADD", graph.math("SQRT", slantX), graph.math("SQRT", slantY)), flareData["shortPoints"])
  core = graph.math("LESS_THAN", distance, flareData["core"] ** 2)
  star = graph.math("MAXIMUM", graph.math("MAXIMUM", long, short), core)
  color = (*linearFromHex(flareData["colour"]), 1.0)
  glowing = graph.mixColor(graph.math("MULTIPLY", glow, strength), image, color, blend="ADD")
  return graph.mixColor(graph.math("MULTIPLY", star, graph.math("MINIMUM", strength, 1.0)), glowing, color)


def drained(graph, group, control, image, figure, drainedData):
  """The drained grade: the place loses most of its colour, the figures less, and all of it turns cold."""
  amount = graph.value("drain", 0.0)
  drive(group, 'nodes["drain"].outputs[0].default_value', "amount", {"amount": (control, '["drain"]')})
  left = graph.mixValue(figure, drainedData["saturation"], drainedData["figureSaturation"])
  saturation = graph.node("CompositorNodeHueSat")
  graph.feed(saturation.inputs["Image"], image)
  graph.feed(saturation.inputs["Saturation"], graph.mixValue(amount, 1.0, left))
  tint = graph.mixColor(amount, (1.0, 1.0, 1.0, 1.0), (*linearFromHex(drainedData["tint"]), 1.0))
  return graph.mixColor(1.0, saturation.outputs[0], tint, blend="MULTIPLY")


def grained(graph, image, amount):
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  time = graph.node("CompositorNodeSceneTime")
  speckle = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="4D")
  graph.feed(speckle.inputs["Vector"], coordinates.outputs["Pixel"])
  graph.feed(speckle.inputs["W"], time.outputs["Frame"])
  soft = graph.node("CompositorNodeBlur")
  graph.feed(soft.inputs["Image"], speckle.outputs["Value"])
  graph.feed(soft.inputs["Size"], (0.6, 0.6))
  centered = graph.math("MULTIPLY", graph.math("SUBTRACT", soft.outputs[0], 0.5), amount)
  return graph.mixColor(1.0, image, centered, blend="ADD")
