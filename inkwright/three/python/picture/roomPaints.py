import bpy
from common.paints import linearFromHex
from .nodeGraphs import Graph, drive, emptiedTree, socketByIdentifier

gouacheName = "picture.gouache"
bandStarts = (0.03, 0.12, 0.4)
groundLevel = 0.012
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


def lightOn(graph):
  """The light arriving on a surface: how bright, and its colour."""
  diffuse = graph.node("ShaderNodeBsdfDiffuse")
  diffuse.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
  light = graph.node("ShaderNodeShaderToRGB")
  graph.feed(light.inputs[0], diffuse.outputs[0])
  parts = graph.node("ShaderNodeSeparateColor")
  graph.feed(parts.inputs[0], light.outputs[0])
  brightness = graph.math("MAXIMUM", graph.math("MAXIMUM", parts.outputs[0], parts.outputs[1]), parts.outputs[2])
  return brightness, graph.vectorMath("SCALE", light.outputs[0], scale=graph.math("DIVIDE", 1.0, graph.math("MAXIMUM", brightness, 0.00001)))


def paintedLight(graph, brightness, brush):
  """How far the paint is worked up from its night colour to its lit one: the brush leaves the light in strokes, most of all where it is weak."""
  reached = graph.math("POWER", graph.math("DIVIDE", brightness, bandStarts[2]), 0.6)
  broken = graph.math("MULTIPLY", graph.math("SUBTRACT", brush, 0.5), 0.9)
  held = graph.math("MULTIPLY", graph.math("SUBTRACT", 1.2, graph.math("MINIMUM", reached, 1.2)), broken)
  return graph.math("MINIMUM", graph.math("MULTIPLY", reached, graph.math("ADD", 1.0, held)), 1.6)


def stone(name, paint, image, corner, size, reflection=None, cracking=False, shadowed=False):
  """A painted face of stone under the room's lights. The image holds tone, brush, black and pale edges; corner and size say where it lies on the UV map, in metres.

  reflection is what a wet floor mirrors, the window: plane (its Y), center, sill, width, height, panes, bar.
  shadowed is for the floor under rooms.groundLight: its paint goes black where that light does not reach.
  cracking adds cracks that spread from the point (crackX, crackY) as far as crackRadius, three values an effect sets.
  """
  material, graph = freshMaterial(name)
  vector = metres(graph)
  mapped = graph.vectorMath("DIVIDE", graph.vectorMath("SUBTRACT", vector, (*corner, 0.0)), (*size, 1.0))
  picturing = graph.node("ShaderNodeTexImage", image=image, extension="MIRROR", interpolation="Linear")
  graph.feed(picturing.inputs["Vector"], mapped)
  parts = graph.node("ShaderNodeSeparateColor")
  graph.feed(parts.inputs[0], picturing.outputs["Color"])
  tone, brush, black = parts.outputs[0], parts.outputs[1], parts.outputs[2]
  pale = picturing.outputs["Alpha"]
  brightness, tint = lightOn(graph)
  worked = paintedLight(graph, brightness, brush)
  weight = graph.math("ADD", graph.math("MULTIPLY", graph.math("MULTIPLY", tone, tone), 2.6), 0.14)
  night = graph.vectorMath("SCALE", color(paint["dark"])[:3], scale=weight)
  if shadowed:
    night = graph.vectorMath("SCALE", night, scale=graph.mixValue(graph.math("GREATER_THAN", brightness, groundLevel * 0.6), 0.12, 1.0))
  lit = graph.vectorMath("SCALE", graph.vectorMath("MULTIPLY", tint, color(paint["lit"])[:3]), scale=graph.math("MULTIPLY", worked, graph.math("ADD", graph.math("MULTIPLY", tone, 0.9), 0.4)))
  result = graph.vectorMath("ADD", night, graph.vectorMath("SCALE", lit, scale=worked))
  edged = graph.vectorMath("SCALE", graph.vectorMath("ADD", color(paint["edge"])[:3], graph.vectorMath("SCALE", tint, scale=graph.math("MULTIPLY", worked, 0.35))), scale=graph.math("MULTIPLY", pale, 0.9))
  result = graph.vectorMath("ADD", result, edged)
  if cracking:
    broken, lip = cracks(graph, vector)
    result = graph.vectorMath("SCALE", result, scale=graph.math("ADD", 1.0, graph.math("MULTIPLY", lip, 1.6)))
    black = graph.math("MAXIMUM", black, broken)
  result = graph.mixColor(black, result, color(paint["line"]))
  if reflection is not None:
    wet = graph.math("MULTIPLY", mirrored(graph, vector, tone, reflection), graph.math("SUBTRACT", 1.0, graph.math("MULTIPLY", black, 0.85)))
    result = graph.vectorMath("ADD", result, graph.vectorMath("SCALE", color(paint["sheen"])[:3], scale=wet))
  finish(graph, result)
  return material


def mirrored(graph, vector, tone, window):
  """How much of the bright window a wet floor shows at each point: the eye's ray thrown back up to the window, scattered into level strokes by the unevenness of the stone."""
  geometry = graph.node("ShaderNodeNewGeometry")
  toEye = graph.separate(geometry.outputs["Incoming"])
  place = graph.separate(geometry.outputs["Position"])
  onward = graph.math("MAXIMUM", graph.math("MULTIPLY", toEye[1], -1.0), 0.0001)
  steps = graph.math("DIVIDE", graph.math("SUBTRACT", window["plane"], place[1]), onward)
  strokes = graph.noise(stretched(graph, vector, (1.6, 26.0, 1.0)), 1.0, detail=3.0, roughness=0.65, dimensions="2D")
  shifts = graph.noise(stretched(graph, vector, (1.1, 15.0, 1.0)), 1.0, detail=2.0, roughness=0.6, dimensions="2D")
  x = graph.math("SUBTRACT", graph.math("SUBTRACT", place[0], graph.math("MULTIPLY", toEye[0], steps)), window["center"])
  x = graph.math("ABSOLUTE", graph.math("ADD", x, graph.math("MULTIPLY", graph.math("SUBTRACT", shifts, 0.5), 0.9)))
  z = graph.math("ADD", graph.math("MULTIPLY", toEye[2], steps), graph.math("MULTIPLY", graph.math("SUBTRACT", strokes, 0.5), 0.8))
  # The image has no outline: toward its sides the stone breaks it up more and more.
  aside = graph.math("DIVIDE", graph.math("SUBTRACT", window["width"] * 0.62, x), window["width"] * 0.42, clamp=True)
  inside = graph.math("MULTIPLY", aside, graph.math("GREATER_THAN", x, window["bar"] * 1.1))
  inside = graph.math("MULTIPLY", inside, graph.math("MULTIPLY", graph.math("GREATER_THAN", z, window["sill"]), graph.math("LESS_THAN", z, window["sill"] + window["height"])))
  puddles = graph.noise(stretched(graph, vector, (0.9, 1.7, 1.0)), 1.0, detail=3.0, roughness=0.6, dimensions="2D")
  ashore = graph.math("ADD", 0.25, graph.math("MULTIPLY", graph.math("SUBTRACT", 1.0, graph.math("DIVIDE", graph.math("SUBTRACT", window["plane"], place[1]), 6.0), clamp=True), 1.1))
  damp = graph.math("ADD", graph.math("MULTIPLY", strokes, 0.75), graph.math("ADD", graph.math("MULTIPLY", tone, 0.35), graph.math("MULTIPLY", puddles, 0.7)))
  broken = graph.math("MULTIPLY", graph.math("SUBTRACT", graph.math("ADD", damp, graph.math("MULTIPLY", aside, 0.3)), 1.09), 4.5, clamp=True)
  shown = graph.math("MULTIPLY", graph.math("MULTIPLY", inside, ashore), graph.math("ADD", graph.math("MULTIPLY", broken, 0.31), 0.03))
  # The line of light stands in the room, so its image lies nearer; three values an effect sets say where and how far open it is.
  opened = graph.value("lineOpen", 0.0)
  nearer = graph.math("DIVIDE", graph.math("SUBTRACT", graph.value("lineY", 0.0), place[1]), onward)
  beside = graph.math("SUBTRACT", graph.math("SUBTRACT", place[0], graph.math("MULTIPLY", toEye[0], nearer)), graph.value("lineX", 0.0))
  beside = graph.math("ABSOLUTE", graph.math("ADD", beside, graph.math("MULTIPLY", graph.math("SUBTRACT", strokes, 0.5), 0.5)))
  line = graph.math("MULTIPLY", graph.math("LESS_THAN", beside, graph.math("MULTIPLY", opened, 0.16)), graph.math("GREATER_THAN", nearer, 0.0))
  # Wet stone mirrors most where the eye skims over it, little where it looks down on it.
  skimming = graph.math("MINIMUM", graph.math("MULTIPLY", graph.math("POWER", graph.math("SUBTRACT", 1.0, toEye[2]), 3.0), 2.4), 1.0)
  return graph.math("MULTIPLY", skimming, graph.math("MAXIMUM", shown, graph.math("MULTIPLY", line, 2.5)))


def cracks(graph, vector):
  """Broken lines that run out from the point they spread from, bent and forked, thinner outward, with a few crossing between them; and the pale lips beside them."""
  center = graph.combine(graph.value("crackX", 0.0), graph.value("crackY", 0.0), 0.0)
  reach = graph.math("MAXIMUM", graph.value("crackRadius", 0.0), 0.0001)
  bend = graph.node("ShaderNodeTexNoise", noise_dimensions="2D")
  graph.feed(bend.inputs["Vector"], vector)
  bend.inputs["Scale"].default_value = 5.0
  bend.inputs["Detail"].default_value = 3.0
  bent = graph.vectorMath("SCALE", graph.vectorMath("SUBTRACT", bend.outputs["Color"], (0.5, 0.5, 0.5)), scale=0.16)
  x, y, _ = graph.separate(graph.vectorMath("SUBTRACT", graph.vectorMath("ADD", vector, bent), center))
  distance = graph.vectorMath("LENGTH", graph.combine(x, y, 0.0))
  turned = graph.math("ADD", graph.math("DIVIDE", graph.math("ARCTAN2", y, x), 6.2831853), 0.5)
  drawn = lip = 0.0
  for number, (rays, wide, share, begins) in enumerate(((9.0, 0.06, 1.0, 0.0), (15.0, 0.026, 0.7, 0.18))):
    along = graph.math("MULTIPLY", turned, rays)
    chance = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="2D")
    graph.feed(chance.inputs["Vector"], graph.combine(graph.math("FLOOR", along), number, 0.0))
    chances = graph.node("ShaderNodeSeparateColor")
    graph.feed(chances.inputs[0], chance.outputs["Color"])
    middle = graph.math("ADD", graph.math("MULTIPLY", chances.outputs[0], 0.6), 0.2)
    aside = graph.math("MULTIPLY", graph.math("ABSOLUTE", graph.math("SUBTRACT", graph.math("FRACT", along), middle)), graph.math("MULTIPLY", distance, 6.2831853 / rays))
    length = graph.math("MULTIPLY", reach, graph.math("MULTIPLY", graph.math("ADD", graph.math("MULTIPLY", chances.outputs[1], 0.7), 0.3), share))
    thin = graph.math("MULTIPLY", graph.math("SUBTRACT", 1.0, graph.math("DIVIDE", distance, length)), wide)
    outside = graph.math("GREATER_THAN", distance, graph.math("MULTIPLY", reach, begins))
    drawn = graph.math("MAXIMUM", drawn, graph.math("MULTIPLY", graph.math("LESS_THAN", aside, graph.math("MULTIPLY", thin, 0.5)), outside))
    lip = graph.math("MAXIMUM", lip, graph.math("MULTIPLY", graph.math("LESS_THAN", aside, graph.math("MULTIPLY", thin, 0.95)), outside))
    if number == 0:
      ring = graph.math("MULTIPLY", length, graph.math("ADD", graph.math("MULTIPLY", chances.outputs[2], 0.45), 0.12))
      crossing = graph.math("LESS_THAN", graph.math("ABSOLUTE", graph.math("SUBTRACT", distance, ring)), 0.007)
      drawn = graph.math("MAXIMUM", drawn, graph.math("MULTIPLY", crossing, graph.math("GREATER_THAN", reach, 0.01)))
  return drawn, lip


def tornLight(name, hexColor, strength, width, height):
  """A standing slit of light: pointed at the top, its edges torn anew on every second frame; the value open says how far it is open."""
  material, graph = freshMaterial(name)
  x, z, _ = graph.separate(metres(graph))
  frame = graph.value("frame", 0.0)
  drive(material.node_tree, 'nodes["frame"].outputs[0].default_value', "frame", {})
  beat = graph.math("FLOOR", graph.math("DIVIDE", graph.math("ADD", frame, 1.0), 2.0))
  opened = graph.value("open", 0.0)
  side = graph.math("MULTIPLY", graph.math("SIGN", x), 7.0)
  torn = graph.noise(graph.combine(side, z, graph.math("MULTIPLY", beat, 3.1)), 9.0, detail=4.0, roughness=0.75)
  up = graph.math("DIVIDE", z, height)
  profile = graph.math("MULTIPLY", graph.math("SUBTRACT", 1.0, graph.math("POWER", up, 3.0)), graph.math("SUBTRACT", 1.5, graph.math("MULTIPLY", up, 0.5)))
  half = graph.math("MULTIPLY", graph.math("MULTIPLY", opened, width * 0.5), graph.math("MULTIPLY", profile, graph.math("ADD", graph.math("MULTIPLY", torn, 1.6), 0.2)))
  emission = graph.node("ShaderNodeEmission")
  emission.inputs["Color"].default_value = color(hexColor)
  emission.inputs["Strength"].default_value = strength
  whole = graph.node("ShaderNodeMixShader")
  graph.feed(whole.inputs[0], graph.math("LESS_THAN", graph.math("ABSOLUTE", x), half))
  graph.feed(whole.inputs[1], graph.node("ShaderNodeBsdfTransparent").outputs[0])
  graph.feed(whole.inputs[2], emission.outputs[0])
  graph.feed(graph.node("ShaderNodeOutputMaterial").inputs["Surface"], whole.outputs[0])
  return material


def glowing(name, hexColor, strength):
  """A surface that gives light: painted brighter than white, so the finishing lets it bloom."""
  material, graph = freshMaterial(name)
  emission = graph.node("ShaderNodeEmission")
  emission.inputs["Color"].default_value = color(hexColor)
  emission.inputs["Strength"].default_value = strength
  graph.feed(graph.node("ShaderNodeOutputMaterial").inputs["Surface"], emission.outputs[0])
  written = graph.node("ShaderNodeOutputAOV", aov_name="spark")
  written.inputs["Value"].default_value = 1.0
  return material


def wood(name, paint, boardWidth):
  """Old boards along the U direction: a tone per board, a black gap with a pale worn edge beside it, long grain, and the light laid on in strokes."""
  material, graph = freshMaterial(name)
  vector = metres(graph)
  wavering = graph.math("MULTIPLY", graph.math("SUBTRACT", graph.noise(vector, 3.0, detail=2.0, dimensions="2D"), 0.5), 0.02)
  across = graph.math("DIVIDE", graph.math("ADD", graph.separate(vector)[1], wavering), boardWidth)
  beside = graph.math("FRACT", across)
  gap = graph.math("LESS_THAN", beside, 0.05)
  worn = graph.math("MULTIPLY", graph.math("LESS_THAN", beside, 0.11), graph.math("GREATER_THAN", graph.noise(vector, 9.0, detail=2.0, dimensions="2D"), 0.48))
  boardTone = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="1D")
  graph.feed(boardTone.inputs["W"], graph.math("FLOOR", across))
  grain = graph.noise(stretched(graph, vector, (1.6, 55.0, 1.0)), 1.0, detail=3.0, roughness=0.6, dimensions="2D")
  grainLine = graph.math("MULTIPLY", graph.math("SUBTRACT", grain, 0.58), 14.0, clamp=True)
  tone = graph.math("ADD", graph.math("ADD", graph.math("MULTIPLY", boardTone.outputs["Value"], 0.35), graph.math("MULTIPLY", grain, 0.7)), 0.35)
  brightness, tint = lightOn(graph)
  worked = paintedLight(graph, brightness, grain)
  night = graph.vectorMath("SCALE", color(paint["dark"])[:3], scale=tone)
  lit = graph.vectorMath("SCALE", graph.vectorMath("MULTIPLY", tint, color(paint["lit"])[:3]), scale=graph.math("MULTIPLY", tone, graph.math("MINIMUM", graph.math("MULTIPLY", worked, worked), 1.0)))
  result = graph.vectorMath("SCALE", graph.vectorMath("ADD", night, lit), scale=graph.math("ADD", 1.0, graph.math("MULTIPLY", worn, 0.9)))
  black = graph.math("MAXIMUM", gap, graph.math("MULTIPLY", grainLine, 0.6))
  finish(graph, graph.mixColor(black, result, color(paint["line"])))
  return material


def plain(name, paint):
  material, graph = freshMaterial(name)
  finish(graph, gouache(graph, color(paint["dark"]), color(paint["lit"]), brushed(graph, metres(graph)))["Color"])
  return material


def smoke(name, hexColor):
  """Thin smoke: more of it than not lets the room through, least where the ribbon is young."""
  material, graph = freshMaterial(name)
  up = graph.separate(metres(graph))[1]
  emission = graph.node("ShaderNodeEmission")
  emission.inputs["Color"].default_value = color(hexColor)
  thin = graph.node("ShaderNodeMixShader")
  graph.feed(thin.inputs[0], graph.math("SUBTRACT", 0.75, graph.math("MULTIPLY", up, 0.45)))
  graph.feed(thin.inputs[1], graph.node("ShaderNodeBsdfTransparent").outputs[0])
  graph.feed(thin.inputs[2], emission.outputs[0])
  graph.feed(graph.node("ShaderNodeOutputMaterial").inputs["Surface"], thin.outputs[0])
  material.surface_render_method = "BLENDED"
  return material


def wax(name, paint):
  """A candle in two flat tones, whatever the light, warmed when its flame lights it."""
  material, graph = freshMaterial(name)
  facing = graph.vectorMath("DOT_PRODUCT", graph.node("ShaderNodeNewGeometry").outputs["Normal"], (-0.62, -0.62, 0.48))
  toned = graph.mixColor(graph.math("GREATER_THAN", facing, 0.45), color(paint["shade"]), color(paint["dark"]))
  brightness, tint = lightOn(graph)
  warm = graph.vectorMath("SCALE", graph.vectorMath("MULTIPLY", tint, color(paint["lit"])[:3]), scale=paintedLight(graph, brightness, 0.5))
  finish(graph, graph.vectorMath("ADD", toned, warm))
  return material


def flat(name, hexColor):
  material, graph = freshMaterial(name)
  finish(graph, color(hexColor))
  return material


def nightSky(name, paint, rainFall):
  """The night behind the window: torn cloud over a sky that pales downward, and rain in long thin strokes that fall on every frame."""
  material, graph = freshMaterial(name)
  vector = metres(graph)
  parts = graph.separate(vector)
  cloud = graph.noise(stretched(graph, vector, (0.5, 1.5, 1.0)), 1.0, detail=6.0, roughness=0.62, dimensions="2D")
  strokes = graph.noise(stretched(graph, vector, (3.0, 14.0, 1.0)), 1.0, detail=2.0, roughness=0.6, dimensions="2D")
  torn = graph.math("MULTIPLY", graph.math("SUBTRACT", graph.math("ADD", cloud, graph.math("MULTIPLY", strokes, 0.16)), 0.54), 7.0, clamp=True)
  low = graph.math("SUBTRACT", 1.0, graph.math("DIVIDE", graph.math("SUBTRACT", parts[1], 0.6), 3.2), clamp=True)
  sky = graph.mixColor(graph.math("ADD", graph.math("MULTIPLY", torn, 0.6), graph.math("MULTIPLY", low, 0.35), clamp=True), color(paint["dark"]), color(paint["lit"]))
  frame = graph.value("frame", 0.0)
  drive(material.node_tree, 'nodes["frame"].outputs[0].default_value', "frame", {})
  rain = 0.0
  for apart, long, speed, strength in ((0.047, 1.1, 1.0, 0.75), (0.021, 0.7, 0.75, 0.16)):
    across = graph.math("DIVIDE", graph.math("ADD", parts[0], long), apart)
    chance = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="1D")
    graph.feed(chance.inputs["W"], graph.math("FLOOR", across))
    chances = graph.node("ShaderNodeSeparateColor")
    graph.feed(chances.inputs[0], chance.outputs["Color"])
    middle = graph.math("ADD", graph.math("MULTIPLY", chances.outputs[0], 0.6), 0.2)
    thin = graph.math("LESS_THAN", graph.math("ABSOLUTE", graph.math("SUBTRACT", graph.math("FRACT", across), middle)), 0.0028 / apart)
    fallen = graph.math("ADD", graph.math("DIVIDE", graph.math("ADD", parts[1], graph.math("MULTIPLY", frame, rainFall * speed)), long), chances.outputs[1])
    along = graph.math("FRACT", fallen)
    drop = graph.math("LESS_THAN", along, graph.math("ADD", graph.math("MULTIPLY", chances.outputs[2], 0.45), 0.12))
    rain = graph.math("MAXIMUM", rain, graph.math("MULTIPLY", graph.math("MULTIPLY", thin, drop), graph.math("MULTIPLY", graph.math("ADD", chances.outputs[0], 0.35), strength)))
  finish(graph, graph.mixColor(rain, sky, color(paint["rain"])))
  return material


def flame(name, paint):
  material, graph = freshMaterial(name)
  weight = graph.node("ShaderNodeLayerWeight")
  weight.inputs["Blend"].default_value = 0.35
  core = graph.math("LESS_THAN", weight.outputs["Facing"], 0.45)
  finish(graph, graph.mixColor(core, color(paint["edge"]), color(paint["core"])))
  return material
