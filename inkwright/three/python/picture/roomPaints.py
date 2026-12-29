import bpy
from common.paints import linearFromHex
from .nodeGraphs import Graph, drive, emptiedTree, socketByIdentifier

gouacheName = "picture.gouache"
bandStarts = (0.03, 0.12, 0.4)
bandLevels = (0.14, 0.42, 1.0)


def color(hexColor):
  return (*linearFromHex(hexColor), 1.0)


def freshMaterial(name):
  existing = bpy.data.materials.get(name)
  if existing is not None:
    bpy.data.materials.remove(existing)
  material = bpy.data.materials.new(name)
  if material.node_tree is None:
    material.use_nodes = True
  return material, Graph(emptiedTree(material))


def finish(graph, colorSocket):
  emission = graph.node("ShaderNodeEmission")
  graph.feed(emission.inputs["Color"], colorSocket)
  output = graph.node("ShaderNodeOutputMaterial")
  graph.feed(output.inputs["Surface"], emission.outputs[0])


def gouacheGroup():
  """The light arriving on a surface as three ragged bands from the dark colour to the lit one, tinted by the light's own colour."""
  existing = bpy.data.node_groups.get(gouacheName)
  if existing is not None:
    bpy.data.node_groups.remove(existing)
  group = bpy.data.node_groups.new(gouacheName, "ShaderNodeTree")
  for name, kind in (("Dark", "NodeSocketColor"), ("Lit", "NodeSocketColor"), ("Ragged", "NodeSocketFloat")):
    group.interface.new_socket(name, in_out="INPUT", socket_type=kind)
  group.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
  group.interface.new_socket("Light", in_out="OUTPUT", socket_type="NodeSocketColor")
  group.interface.new_socket("Band", in_out="OUTPUT", socket_type="NodeSocketFloat")
  graph = Graph(group)
  given = graph.node("NodeGroupInput")
  diffuse = graph.node("ShaderNodeBsdfDiffuse")
  diffuse.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
  light = graph.node("ShaderNodeShaderToRGB")
  graph.feed(light.inputs[0], diffuse.outputs[0])
  parts = graph.node("ShaderNodeSeparateColor")
  graph.feed(parts.inputs[0], light.outputs[0])
  brightness = graph.math("MAXIMUM", graph.math("MAXIMUM", parts.outputs[0], parts.outputs[1]), parts.outputs[2])
  tint = graph.vectorMath("SCALE", light.outputs[0], scale=graph.math("DIVIDE", 1.0, graph.math("MAXIMUM", brightness, 0.00001)))
  jitter = graph.math("POWER", 2.0, graph.math("MULTIPLY", graph.math("SUBTRACT", given.outputs["Ragged"], 0.5), 2.4))
  jittered = graph.math("MULTIPLY", brightness, jitter)
  band = graph.math("MULTIPLY", graph.math("GREATER_THAN", jittered, bandStarts[0]), bandLevels[0])
  for index in range(1, len(bandStarts)):
    step = graph.math("MULTIPLY", graph.math("GREATER_THAN", jittered, bandStarts[index]), bandLevels[index] - bandLevels[index - 1])
    band = graph.math("ADD", band, step)
  lit = graph.mixColor(1.0, given.outputs["Lit"], tint, blend="MULTIPLY")
  result = graph.node("NodeGroupOutput")
  graph.feed(result.inputs["Color"], graph.mixColor(band, given.outputs["Dark"], lit))
  graph.feed(result.inputs["Light"], light.outputs[0])
  graph.feed(result.inputs["Band"], band)
  return group


def gouache(graph, dark, lit, ragged):
  node = graph.node("ShaderNodeGroup")
  node.node_tree = bpy.data.node_groups[gouacheName]
  graph.feed(node.inputs["Dark"], dark)
  graph.feed(node.inputs["Lit"], lit)
  graph.feed(node.inputs["Ragged"], ragged)
  return node.outputs


def metres(graph):
  return graph.node("ShaderNodeUVMap").outputs[0]


def stretched(graph, vector, scale):
  mapping = graph.node("ShaderNodeMapping")
  graph.feed(mapping.inputs["Vector"], vector)
  mapping.inputs["Scale"].default_value = scale
  return mapping.outputs[0]


def brushed(graph, vector):
  """A value per brush dab: flat-sided cells longer than high, over a slow drift, so the edge of a band of light is cut in angles."""
  dabs = graph.node("ShaderNodeTexVoronoi", voronoi_dimensions="2D", feature="F1")
  graph.feed(dabs.inputs["Vector"], stretched(graph, vector, (3.2, 8.5, 1.0)))
  dabs.inputs["Scale"].default_value = 1.0
  dabs.inputs["Randomness"].default_value = 1.0
  dab = graph.node("ShaderNodeRGBToBW")
  graph.feed(dab.inputs[0], dabs.outputs["Color"])
  drift = graph.noise(vector, 0.8, detail=2.0, roughness=0.5, dimensions="2D")
  return graph.math("ADD", graph.math("MULTIPLY", dab.outputs[0], 0.5), graph.math("MULTIPLY", drift, 0.5))


def blocks(graph, vector, length, height):
  wobble = graph.node("ShaderNodeTexNoise", noise_dimensions="2D")
  graph.feed(wobble.inputs["Vector"], vector)
  wobble.inputs["Scale"].default_value = 0.9
  wobble.inputs["Detail"].default_value = 3.0
  offset = graph.vectorMath("SCALE", graph.vectorMath("SUBTRACT", wobble.outputs["Color"], (0.5, 0.5, 0.5)), scale=0.1)
  brick = graph.node("ShaderNodeTexBrick", offset=0.5, offset_frequency=2, squash=1.0)
  graph.feed(brick.inputs["Vector"], graph.vectorMath("ADD", vector, offset))
  brick.inputs["Color1"].default_value = (0.0, 0.0, 0.0, 1.0)
  brick.inputs["Color2"].default_value = (1.0, 1.0, 1.0, 1.0)
  brick.inputs["Mortar"].default_value = (0.5, 0.5, 0.5, 1.0)
  brick.inputs["Scale"].default_value = 1.0
  pressure = graph.noise(vector, 2.3, detail=2.0, roughness=0.6, dimensions="2D")
  graph.feed(brick.inputs["Mortar Size"], graph.math("ADD", graph.math("MULTIPLY", pressure, 0.02), 0.002))
  brick.inputs["Mortar Smooth"].default_value = 0.0
  brick.inputs["Bias"].default_value = 0.0
  brick.inputs["Brick Width"].default_value = length
  brick.inputs["Row Height"].default_value = height
  tone = graph.node("ShaderNodeRGBToBW")
  graph.feed(tone.inputs[0], brick.outputs["Color"])
  return tone.outputs[0], socketByIdentifier(brick.outputs, "Fac")


def toned(graph, colorValue, tone):
  return graph.mixColor(1.0, colorValue, tone, blend="MULTIPLY")


def runsDown(graph, vector, fromHeight, length):
  """Dark runs hanging from a height, pointed at their lower ends."""
  parts = graph.separate(vector)
  below = graph.math("DIVIDE", graph.math("SUBTRACT", fromHeight, parts[1]), length, clamp=True)
  streaks = graph.noise(stretched(graph, vector, (4.5, 0.4, 1.0)), 1.0, detail=2.0, roughness=0.6, dimensions="2D")
  hanging = graph.math("GREATER_THAN", streaks, graph.math("ADD", graph.math("MULTIPLY", below, 0.42), 0.36))
  return graph.math("MULTIPLY", hanging, graph.math("LESS_THAN", parts[1], fromHeight))


def stone(name, paint, blockLength, courseHeight, top=None, sill=None, cracking=False):
  """Dressed stone in courses, or flagstones: a tone per block, drawn joints, light in bands cut by the brush.

  top is the wall's height: the wall darkens upward and dark runs hang from its top. sill is (centre, height, half width): runs hang under it.
  cracking adds cracks that spread from the point (crackX, crackY) as far as crackRadius, three values an effect sets.
  """
  material, graph = freshMaterial(name)
  vector = metres(graph)
  dab = brushed(graph, vector)
  blockTone, joint = blocks(graph, vector, blockLength, courseHeight)
  mottle = graph.noise(vector, 1.3, detail=3.0, roughness=0.6, dimensions="2D")
  tone = graph.math("ADD", graph.math("MULTIPLY", blockTone, 0.55), graph.math("MULTIPLY", mottle, 0.35))
  tone = graph.math("ADD", tone, 0.5)
  if top is not None:
    height = graph.math("ADD", graph.separate(vector)[1], graph.math("MULTIPLY", graph.math("SUBTRACT", dab, 0.5), 0.7))
    for share, dim in ((0.55, 0.72), (0.8, 0.6)):
      tone = graph.math("MULTIPLY", tone, graph.mixValue(graph.math("GREATER_THAN", height, top * share), 1.0, dim))
    tone = graph.math("MULTIPLY", tone, graph.mixValue(runsDown(graph, vector, top, 2.4), 1.0, 0.4))
  if sill is not None:
    center, sillHeight, halfWidth = sill
    under = graph.math("LESS_THAN", graph.math("ABSOLUTE", graph.math("SUBTRACT", graph.separate(vector)[0], center)), halfWidth)
    runs = graph.math("MULTIPLY", runsDown(graph, vector, sillHeight, sillHeight), under)
    tone = graph.math("MULTIPLY", tone, graph.mixValue(runs, 1.0, 0.4))
  painted = gouache(graph, toned(graph, color(paint["dark"]), tone), toned(graph, color(paint["lit"]), tone), dab)
  result = painted["Color"]
  if "sheen" in paint:
    parts = graph.node("ShaderNodeSeparateColor")
    graph.feed(parts.inputs[0], painted["Light"])
    cold = graph.math("GREATER_THAN", parts.outputs[2], graph.math("MULTIPLY", parts.outputs[0], 1.2))
    bright = graph.math("GREATER_THAN", painted["Band"], 0.3)
    streaks = graph.noise(stretched(graph, vector, (2.4, 0.33, 1.0)), 1.0, detail=4.0, roughness=0.7, dimensions="2D")
    wet = graph.math("MULTIPLY", graph.math("GREATER_THAN", streaks, 0.56), graph.math("MULTIPLY", cold, bright))
    result = graph.mixColor(graph.math("MULTIPLY", wet, 0.6), result, color(paint["sheen"]))
  drawn = graph.math("MULTIPLY", joint, 0.92)
  if cracking:
    drawn = graph.math("MAXIMUM", drawn, cracks(graph, vector))
  finish(graph, graph.mixColor(drawn, result, color(paint["line"])))
  return material


def cracks(graph, vector):
  """Broken lines between shards of stone, heavier toward the point they spread from, inside a ragged reach."""
  center = graph.combine(graph.value("crackX", 0.0), graph.value("crackY", 0.0), 0.0)
  reach = graph.value("crackRadius", 0.0)
  ragged = graph.noise(vector, 2.6, detail=2.0, roughness=0.6, dimensions="2D")
  distance = graph.math("MULTIPLY", graph.vectorMath("DISTANCE", vector, center), graph.math("ADD", graph.math("MULTIPLY", ragged, 0.7), 0.65))
  near = graph.math("SUBTRACT", 1.0, graph.math("DIVIDE", distance, graph.math("MAXIMUM", reach, 0.0001)), clamp=True)
  bend = graph.node("ShaderNodeTexNoise", noise_dimensions="2D")
  graph.feed(bend.inputs["Vector"], vector)
  bend.inputs["Scale"].default_value = 1.5
  bent = graph.vectorMath("ADD", vector, graph.vectorMath("SCALE", bend.outputs["Color"], scale=0.25))
  shardsOfStone = graph.node("ShaderNodeTexVoronoi", voronoi_dimensions="2D", feature="DISTANCE_TO_EDGE")
  graph.feed(shardsOfStone.inputs["Vector"], bent)
  shardsOfStone.inputs["Scale"].default_value = 3.0
  shardsOfStone.inputs["Randomness"].default_value = 1.0
  width = graph.math("ADD", graph.math("MULTIPLY", near, 0.06), 0.012)
  line = graph.math("LESS_THAN", shardsOfStone.outputs["Distance"], width)
  return graph.math("MULTIPLY", line, graph.math("GREATER_THAN", near, 0.0))


def glowing(name, hexColor, strength):
  """A surface that gives light: painted brighter than white, so the finishing lets it bloom."""
  material, graph = freshMaterial(name)
  emission = graph.node("ShaderNodeEmission")
  emission.inputs["Color"].default_value = color(hexColor)
  emission.inputs["Strength"].default_value = strength
  graph.feed(graph.node("ShaderNodeOutputMaterial").inputs["Surface"], emission.outputs[0])
  return material


def wood(name, paint, boardWidth):
  """Boards along the U direction: a tone per board, a drawn line between boards, grain as fine dark streaks."""
  material, graph = freshMaterial(name)
  vector = metres(graph)
  across = graph.math("DIVIDE", graph.separate(vector)[1], boardWidth)
  board = graph.math("FLOOR", across)
  edge = graph.math("LESS_THAN", graph.math("FRACT", across), 0.07)
  boardTone = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="1D")
  graph.feed(boardTone.inputs["W"], board)
  grain = graph.noise(stretched(graph, vector, (1.3, 70.0, 1.0)), 1.0, detail=2.0, roughness=0.5, dimensions="2D")
  grainLine = graph.math("GREATER_THAN", grain, 0.66)
  tone = graph.math("ADD", graph.math("MULTIPLY", boardTone.outputs["Value"], 0.45), 0.7)
  tone = graph.math("MULTIPLY", tone, graph.mixValue(grainLine, 1.0, 0.6))
  painted = gouache(graph, toned(graph, color(paint["dark"]), tone), toned(graph, color(paint["lit"]), tone), brushed(graph, vector))
  finish(graph, graph.mixColor(graph.math("MULTIPLY", edge, 0.85), painted["Color"], color(paint["line"])))
  return material


def plain(name, paint):
  material, graph = freshMaterial(name)
  finish(graph, gouache(graph, color(paint["dark"]), color(paint["lit"]), brushed(graph, metres(graph)))["Color"])
  return material


def flat(name, hexColor):
  material, graph = freshMaterial(name)
  finish(graph, color(hexColor))
  return material


def nightSky(name, paint, rainFall):
  """The night behind the window: torn cloud layers and falling rain streaks, moving on every frame."""
  material, graph = freshMaterial(name)
  vector = metres(graph)
  cloud = graph.noise(stretched(graph, vector, (0.3, 1.2, 1.0)), 1.0, detail=4.0, roughness=0.65, dimensions="2D")
  sky = graph.mixColor(graph.math("MULTIPLY", graph.math("GREATER_THAN", cloud, 0.56), 0.45), color(paint["dark"]), color(paint["lit"]))
  frame = graph.value("frame", 0.0)
  drive(material.node_tree, 'nodes["frame"].outputs[0].default_value', "frame", {})
  parts = graph.separate(vector)
  fallen = graph.math("ADD", parts[1], graph.math("MULTIPLY", frame, rainFall))
  streaks = graph.noise(stretched(graph, graph.combine(parts[0], fallen, 0.0), (95.0, 2.6, 1.0)), 1.0, detail=1.0, roughness=0.4, dimensions="2D")
  rain = graph.math("GREATER_THAN", streaks, 0.69)
  finish(graph, graph.mixColor(graph.math("MULTIPLY", rain, 0.8), sky, color(paint["rain"])))
  return material


def flame(name, paint):
  material, graph = freshMaterial(name)
  weight = graph.node("ShaderNodeLayerWeight")
  weight.inputs["Blend"].default_value = 0.35
  core = graph.math("LESS_THAN", weight.outputs["Facing"], 0.45)
  finish(graph, graph.mixColor(core, color(paint["edge"]), color(paint["core"])))
  return material
