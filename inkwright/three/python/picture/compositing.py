import bpy
from common.paints import linearFromHex
from .nodeGraphs import Graph, drive, socketByIdentifier

treeName = "picture.finish"


def setUp(scene, control, lightData):
  """The finishing of a frame: light edge on the figures, ink lines over it, the drained grade, film grain."""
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
  image = layers.outputs["Image"]
  image = lightEdge(graph, group, control, image, layers.outputs["Depth"], layers.outputs["figure"], lightData["edge"])
  inked = graph.node("CompositorNodeAlphaOver")
  graph.feed(inked.inputs["Background"], image)
  graph.feed(inked.inputs["Foreground"], layers.outputs["Freestyle"])
  image = drained(graph, group, control, inked.outputs[0], lightData["drained"])
  image = grained(graph, image, lightData["grain"])
  output = graph.node("NodeGroupOutput")
  graph.feed(output.inputs[0], image)


def lightEdge(graph, group, control, image, depth, figure, edgeData):
  """A thin line of light inside every figure edge that faces the light's place on the screen."""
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
  whiteLight = graph.value("whiteLight", 0.0)
  drive(group, 'nodes["whiteLight"].outputs[0].default_value', "amount", {"amount": (control, '["whiteLight"]')})
  color = graph.mixColor(whiteLight, (*linearFromHex(edgeData["colour"]), 1.0), (*linearFromHex(edgeData["whiteLightColour"]), 1.0))
  strength = graph.mixValue(whiteLight, edgeData["strength"], edgeData["whiteLightStrength"])
  return graph.mixColor(graph.math("MULTIPLY", smooth.outputs[0], strength), image, color)


def drained(graph, group, control, image, drainedData):
  amount = graph.value("drain", 0.0)
  drive(group, 'nodes["drain"].outputs[0].default_value', "amount", {"amount": (control, '["drain"]')})
  saturation = graph.node("CompositorNodeHueSat")
  graph.feed(saturation.inputs["Image"], image)
  graph.feed(saturation.inputs["Saturation"], graph.mixValue(amount, 1.0, drainedData["saturation"]))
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
