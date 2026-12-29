import json
import bpy
from mathutils import Vector
from common.paints import (bandMapProperty, contourProperty, deepProperty, farProperty, linearFromHex, normalMapUVProperty,
  planeMapProperty, skullAxisAttributes, unshadowedProperty)
from . import clothFolds, compositing, inkLines, lightStates
from .nodeGraphs import Graph, emptiedTree, requiredCollection, socketByIdentifier
from .rooms import paintedName

keyName = "picture.key"
edgeSourceName = "picture.edgeSource"
lookProperty = "picture.look"
keyProperty = "pictureKeyDirection"
skinKeyProperty = "pictureSkinKeyDirection"
edgeProperty = "pictureEdgeSource"
sizeProperty = "picturePixelsPerMetre"
flatProperty = "pictureFlatCamera"
# In pixels of the picture as it is, whatever its size: a thinner ribbon would show as dots.
thinnestStroke = 0.6
pictureSizeProperty = "picturePictureSize"
farBelow = 700.0
lampProperty = "pictureHandLight"
lampAmountProperty = "pictureHandLightAmount"
lampReach = 0.3
lampAloneProperty = "pictureLampAlone"
# In metres: as far as this skin before the lamp takes no other light, in shots that ask for it.
lampAloneReach = 0.36
# Brighter than any paint, so that what the light burns stays bright under every grade.
burntColor = (2.0, 2.0, 2.1, 1.0)
harderProperty = "pictureHarderCut"
# A mesh may shift its paint's number by less than this without meeting the next paint's.
partApart = 0.25
duskProperty = "dusk"
toneMapProperty = "toneMap"
contourHere = "pictureContour"
toneAttribute = "tone"
# What a face's tone attribute says: 1 and 2 choose which dark it takes when the light leaves it, 3 to 5 hold in any light.
faceTones = {1: ("shade", "dusk"), 2: ("shade", "deep"), 3: ("any", "shade"), 4: ("any", "dusk"), 5: ("any", "deep")}
drawnNormalsProperty = "drawnNormals"
drawnNormalAttributes = ("drawnNormal0", "drawnNormal1", "drawnNormal2")
bandProperty = "pictureEyeBand"
starProperty = "pictureStarLight"
starAmountProperty = "pictureStarLightAmount"
goneProperty = "pictureGoneBeyond"
goneDepthProperty = "pictureGoneDepth"
# Far enough below anything that a camera looking along the line's own direction, which divides by nearly nothing, still finds nobody beyond it.
nothingGone = -1.0e7
beatProperty = "pictureBeat"
# In metres: how far into a figure the line of light burns, more or less by its torn edge. The paint there is so bright that no grade brings it under what glows.
burnWidth = 0.022
burningColor = (14.0, 14.0, 14.6, 1.0)
passes = {"figure": "COLOR", "form": "COLOR", "litPaint": "COLOR", "shadePaint": "COLOR", "roughCut": "COLOR", "edgeLight": "VALUE", "bare": "VALUE", "asDrawn": "VALUE", "isSkin": "VALUE", "spark": "VALUE", "contour": "VALUE"}


def look(scene, lightData):
  """Turns every paint.* material into two flat tones with one clean edge, and sets up key light, ink lines and the finishing of the frame."""
  scene[lookProperty] = json.dumps(lightData)
  scene[keyProperty] = (0.0, 0.0, 1.0)
  scene[skinKeyProperty] = (0.0, 0.0, 1.0)
  scene[edgeProperty] = (0.0, 0.0, 0.0)
  scene[sizeProperty] = 1000.0
  scene[flatProperty] = 0.0
  scene[pictureSizeProperty] = 1.0
  scene[lampProperty] = (0.0, 0.0, 0.0)
  scene[lampAmountProperty] = 0.0
  scene[lampAloneProperty] = 0.0
  scene[starProperty] = (0.0, 0.0, 0.0)
  scene[starAmountProperty] = 0.0
  scene[goneProperty] = nothingGone
  scene[goneDepthProperty] = 0.0
  scene[beatProperty] = 0.0
  scene[bandProperty] = 0.0
  scene[harderProperty] = 0.0
  renderSettings(scene, lightData["ground"])
  ones = lightStates.ones(scene)
  control = lightStates.control(scene)
  painted = requiredCollection(paintedName)
  materials = sorted((material for material in bpy.data.materials if material.name.startswith("paint.")), key=lambda material: material.name)
  amounts = {}
  for number, material in enumerate(materials):
    amounts[material.name] = lightData["folds"]["amounts"].get(material.name.rsplit(".", 1)[1], 0.0)
    material["part"] = (number + 1) * partApart
  giveContours(scene, materials)
  for material in materials:
    celMaterial(material, lightData, amounts[material.name])
  inkLines.strokeMaterial(lightData["ink"])
  for item in scene.objects:
    if not usesPaint(item):
      continue
    if item.name not in painted.objects:
      painted.objects.link(item)
    clothFolds.cleared(item)
    if item.type == "MESH" and any(amounts.get(slot.material.name, 0.0) > 0.0 for slot in item.material_slots if slot.material is not None):
      clothFolds.foldable(item, lightData["folds"])
    inkLines.strokes(item, lightData["ink"])
  keyLight(ones, painted)
  edgeSource(ones, lightData["edge"])
  viewLayer = scene.view_layers[0]
  for name in passes:
    if name in viewLayer.aovs:
      viewLayer.aovs.remove(viewLayer.aovs[name])
  # EEVEE mixes up its passes unless all colour passes are registered before any value pass.
  for name, kind in sorted(passes.items(), key=lambda entry: entry[1]):
    made = viewLayer.aovs.add()
    made.name = name
    made.type = kind
  compositing.setUp(scene, control, lightData)


def giveContours(scene, materials):
  """The heavy contour a paint asks for goes round the whole mesh it is on: other paints of that mesh, such as a mouth's inside, lie within it."""
  for material in materials:
    material[contourHere] = float(material.get(contourProperty, 0.0))
  for item in scene.objects:
    if usesPaint(item):
      worn = [slot.material for slot in item.material_slots if slot.material in materials]
      widest = max(material[contourHere] for material in worn)
      for material in worn:
        material[contourHere] = widest


def lookData(scene):
  if lookProperty not in scene:
    raise RuntimeError("picture.look has not been called on this scene")
  return json.loads(scene[lookProperty])


def renderSettings(scene, ground):
  render = scene.render
  render.engine = "BLENDER_EEVEE"
  render.fps = 24
  render.fps_base = 1.0
  render.use_motion_blur = False
  render.use_freestyle = False
  render.film_transparent = False
  render.filter_size = 1.1
  render.image_settings.file_format = "PNG"
  render.image_settings.color_mode = "RGB"
  render.dither_intensity = 0.0
  scene.view_settings.view_transform = "Standard"
  scene.view_settings.look = "None"
  scene.eevee.taa_render_samples = 16
  scene.eevee.use_raytracing = False
  scene.eevee.use_fast_gi = False
  world = bpy.data.worlds.get("picture.ground") or bpy.data.worlds.new("picture.ground")
  if world.node_tree is None:
    world.use_nodes = True
  tree = world.node_tree
  tree.nodes.clear()
  graph = Graph(tree)
  # The ground colour is seen by the camera only; it must not light anything, or every cut would move.
  seen = graph.node("ShaderNodeLightPath").outputs["Is Camera Ray"]
  background = graph.node("ShaderNodeBackground")
  background.inputs["Color"].default_value = (*linearFromHex(ground), 1.0)
  graph.feed(background.inputs["Strength"], seen)
  graph.feed(graph.node("ShaderNodeOutputWorld").inputs["Surface"], background.outputs[0])
  scene.world = world


def usesPaint(item):
  return item.type in ("MESH", "CURVE", "CURVES") and any(
    slot.material is not None and slot.material.name.startswith("paint.") for slot in item.material_slots)


def celMaterial(material, lightData, folds):
  """Writes what the finishing cuts into two tones: how far the light is above the cut, the drawn folds, which paint it is, and both of its colours.

  The surface itself renders cut as each sample finds it: rough, but right where two paints share a pixel; the finishing keeps it there and draws the rest anew.
  """
  tree = emptiedTree(material)
  graph = Graph(tree)
  drawn = planeMapProperty in material
  # A drawn face takes no thrown shadows, so a shot may light it from elsewhere than the cloth.
  toward = viewLayerValue(graph, skinKeyProperty if drawn or material.get(unshadowedProperty, 0) else keyProperty, "Vector")
  if folds > 0.0:
    normal = clothFolds.softNormal(graph)
  elif drawn:
    normal, deep = planeNormal(graph, material[planeMapProperty], material[normalMapUVProperty])
  else:
    normal = graph.node("ShaderNodeNewGeometry").outputs["Normal"]
  told = normal
  if material.get(drawnNormalsProperty, 0):
    told, light = areaLight(graph, toward)
  else:
    facing = graph.vectorMath("DOT_PRODUCT", normal, toward)
    light = facing if drawn or material.get(unshadowedProperty, 0) else graph.math("MINIMUM", facing, shadowed(graph, toward))
  bias = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="shadeBias")
  above = graph.math("SUBTRACT", graph.math("ADD", light, socketByIdentifier(bias.outputs, "Fac")), lightData["key"]["cut"])
  if not drawn:
    # A shot may ask for more black on hair and cloth than its light gives; a drawn face keeps its planes.
    above = graph.math("SUBTRACT", above, viewLayerValue(graph, harderProperty, "Fac"))
  paintName = material.name.rsplit(".", 1)[1]
  if paintName not in lightData["neverBurnt"]:
    above, burnt, closeness = besideLamp(graph, told, above, paintName in lightData["lampSkins"])
  if bandMapProperty in material:
    # In a shot with the band its edge is the only edge of shadow on the face.
    banded = viewLayerValue(graph, bandProperty, "Fac")
    shaded = graph.math("SUBTRACT", 5.0, graph.math("MULTIPLY", band(graph, material[bandMapProperty], material[normalMapUVProperty]), 10.0))
    above = graph.mixValue(banded, above, shaded)
  fold = clothFolds.folds(graph, lightData["folds"], folds) if folds > 0.0 else 0.0
  source = graph.node("ShaderNodeAttribute", attribute_type="VIEW_LAYER", attribute_name=edgeProperty).outputs["Vector"]
  place = graph.node("ShaderNodeNewGeometry").outputs["Position"]
  toEdgeLight = graph.vectorMath("NORMALIZE", graph.vectorMath("SUBTRACT", source, place))
  written = graph.node("ShaderNodeOutputAOV", aov_name="edgeLight")
  # A drawn edge of light breaks off here and there, so what counts is not only how far a place is turned to the light.
  broken = graph.math("MULTIPLY", graph.math("SUBTRACT", graph.noise(place, 2.6, detail=0.0), 0.5), lightData["edge"]["breaks"])
  graph.feed(written.inputs["Value"], graph.math("ADD", graph.vectorMath("DOT_PRODUCT", graph.node("ShaderNodeNewGeometry").outputs["Normal"], toEdgeLight), broken))
  colors = [(*linearFromHex(material[tone]), 1.0) for tone in ("lit", "shade")]
  dim = lightData["starLit"].get(material.name.rsplit(".", 1)[1])
  if dim is not None:
    # Dull until the star it carries shines on it; then its own colour, on the sides turned to the star.
    byStar = besideStar(graph, normal, dim["reach"])
    colors = [graph.mixColor(byStar, (*linearFromHex(dim[tone]), 1.0), colors[0]) for tone in ("lit", "shade")]
  colors = darkerTones(graph, material, colors)
  if bandMapProperty in material:
    colors[1] = graph.mixColor(banded, colors[1], (*linearFromHex(material.get(duskProperty, material[deepProperty])), 1.0))
  if paintName not in lightData["neverBurnt"] and paintName not in lightData["neverPale"]:
    # What is right at the light is pale all over, its turned-away sides too, up to one hard edge.
    near = graph.math("GREATER_THAN", closeness, 0.42)
    colors = [graph.mixColor(graph.math("MULTIPLY", near, share), tone, burntColor) for tone, share in zip(colors, (0.4, 0.13))]
    colors[0] = graph.mixColor(burnt, colors[0], burntColor)
  if drawn:
    colors = [graph.mixColor(deep, tone, (*linearFromHex(material[deepProperty]), 1.0)) for tone in colors]
  if farProperty in material:
    colors = [graph.mixColor(graph.math("LESS_THAN", pixelsPerMetre(graph), farBelow), tone, (*linearFromHex(material[farProperty]), 1.0)) for tone in colors]
  # A mesh may shift its paint's number, so that a line is drawn where two parts of one skin meet.
  shift = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="partShift")
  # Drawn areas have the borders they were given; only what the light finds on a surface needs its edge evened.
  written = graph.node("ShaderNodeOutputAOV", aov_name="isSkin")
  written.inputs["Value"].default_value = 1.0 if material.name.rsplit(".", 1)[1] in lightData["edge"]["skins"] else 0.0
  # How wide, in metres, the line is that parts this paint from everything else, where it is wider than others.
  written = graph.node("ShaderNodeOutputAOV", aov_name="contour")
  written.inputs["Value"].default_value = material[contourHere]
  written = graph.node("ShaderNodeOutputAOV", aov_name="asDrawn")
  written.inputs["Value"].default_value = 1.0 if drawn or material.get(drawnNormalsProperty, 0) or material.get(unshadowedProperty, 0) else 0.0
  writeFigure(graph, above, fold, graph.math("ADD", material["part"], socketByIdentifier(shift.outputs, "Fac")), *colors)
  material.use_backface_culling = False


def darkerTones(graph, material, colors):
  """The lit and the dark colour of each place, where a paint has more tones than two: a map or the mesh's faces say which dark a place takes when it is dark, and where it is dark in any light."""
  hexOf = lambda tone: (*linearFromHex(material[tone]), 1.0)
  lit, dark = colors
  if toneMapProperty in material:
    picturing = graph.node("ShaderNodeTexImage", image=material[toneMapProperty], interpolation="Linear", extension="EXTEND")
    graph.feed(picturing.inputs["Vector"], graph.node("ShaderNodeUVMap", uv_map=material[normalMapUVProperty]).outputs[0])
    parts = graph.node("ShaderNodeSeparateColor")
    graph.feed(parts.inputs[0], picturing.outputs["Color"])
    isDusk, isDeep, isShade = (graph.math("GREATER_THAN", part, 0.5) for part in parts.outputs)
    dark = graph.mixColor(isDeep, graph.mixColor(isDusk, dark, hexOf(duskProperty)), hexOf(deepProperty))
    lit = graph.mixColor(isShade, lit, dark)
  elif duskProperty in material or deepProperty in material:
    told = socketByIdentifier(graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=toneAttribute).outputs, "Fac")
    for number, (when, tone) in faceTones.items():
      if tone not in material:
        continue
      isIt = graph.math("COMPARE", told, float(number), 0.25)
      dark = graph.mixColor(isIt, dark, hexOf(tone))
      if when == "any":
        lit = graph.mixColor(isIt, lit, hexOf(tone))
  return [lit, dark]


def areaLight(graph, toward):
  """For a mesh divided into drawn areas, each lit or dark as a whole: every face carries three directions of its area, and the one turned farthest from the light decides. Gives the first of them, and the light. No shadow is thrown on it, or the areas would be cut."""
  directions = []
  for name in drawnNormalAttributes:
    turned = graph.node("ShaderNodeVectorTransform", vector_type="NORMAL", convert_from="OBJECT", convert_to="WORLD")
    graph.feed(turned.inputs[0], graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=name).outputs["Vector"])
    directions.append(graph.vectorMath("NORMALIZE", turned.outputs[0]))
  first, second, third = (graph.vectorMath("DOT_PRODUCT", direction, toward) for direction in directions)
  return directions[0], graph.math("MINIMUM", first, graph.math("MINIMUM", second, third))


def viewLayerValue(graph, name, socket):
  return socketByIdentifier(graph.node("ShaderNodeAttribute", attribute_type="VIEW_LAYER", attribute_name=name).outputs, socket)


def pixelsPerMetre(graph):
  """How many pixels of a 960 wide picture a metre covers here."""
  depth = graph.mixValue(viewLayerValue(graph, flatProperty, "Fac"), graph.node("ShaderNodeCameraData").outputs["View Z Depth"], 1.0)
  return graph.math("DIVIDE", viewLayerValue(graph, sizeProperty, "Fac"), depth)


def besideLamp(graph, normal, above, isSkin):
  """The small light held in a hand lights what is within its reach and turned to it, and burns the paint pale close by. In a shot that asks for it the lamp alone lights the skin round it, which stays its own colour, only pale where it is lit."""
  way = graph.vectorMath("SUBTRACT", viewLayerValue(graph, lampProperty, "Vector"), graph.node("ShaderNodeNewGeometry").outputs["Position"])
  distance = graph.vectorMath("LENGTH", way)
  amount = viewLayerValue(graph, lampAmountProperty, "Fac")
  facing = graph.math("SUBTRACT", graph.vectorMath("DOT_PRODUCT", normal, graph.vectorMath("NORMALIZE", way)), 0.15)
  beyond = graph.math("MULTIPLY", graph.math("MAXIMUM", graph.math("SUBTRACT", distance, graph.math("MULTIPLY", amount, lampReach)), 0.0), 8.0)
  lit = graph.math("SUBTRACT", graph.math("SUBTRACT", facing, beyond), graph.math("MULTIPLY", graph.math("LESS_THAN", amount, 0.02), 9.0))
  closeness = graph.math("MULTIPLY", graph.math("SUBTRACT", 1.0, graph.math("DIVIDE", distance, lampReach * 0.8), clamp=True), amount)
  isLit = graph.math("GREATER_THAN", lit, 0.0)
  brighter, burnt = graph.math("MAXIMUM", above, lit), graph.math("MULTIPLY", closeness, isLit)
  if not isSkin:
    return brighter, burnt, closeness
  alone = viewLayerValue(graph, lampAloneProperty, "Fac")
  here = graph.math("MULTIPLY", alone, graph.math("MULTIPLY", graph.math("LESS_THAN", distance, lampAloneReach), graph.math("GREATER_THAN", amount, 0.02)))
  byLamp = graph.math("SUBTRACT", lit, 0.12)
  return (graph.mixValue(here, brighter, byLamp), graph.mixValue(here, burnt, graph.math("MULTIPLY", graph.math("GREATER_THAN", byLamp, 0.0), 0.3)),
    graph.math("MULTIPLY", closeness, graph.math("SUBTRACT", 1.0, here)))


def besideStar(graph, normal, reach):
  way = graph.vectorMath("SUBTRACT", viewLayerValue(graph, starProperty, "Vector"), graph.node("ShaderNodeNewGeometry").outputs["Position"])
  near = graph.math("LESS_THAN", graph.vectorMath("LENGTH", way), graph.math("MULTIPLY", viewLayerValue(graph, starAmountProperty, "Fac"), reach))
  return graph.math("MULTIPLY", near, graph.math("GREATER_THAN", graph.vectorMath("DOT_PRODUCT", normal, graph.vectorMath("NORMALIZE", way)), 0.2))


def shadowed(graph, toward):
  """Below zero where something stands between the surface and the light."""
  # Lit straight on whatever its slope, a surface shows nothing but whether something stands between it and the light.
  diffuse = graph.node("ShaderNodeBsdfDiffuse")
  diffuse.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
  graph.feed(diffuse.inputs["Normal"], toward)
  arriving = graph.node("ShaderNodeShaderToRGB")
  graph.feed(arriving.inputs[0], diffuse.outputs[0])
  reached = graph.node("ShaderNodeRGBToBW")
  graph.feed(reached.inputs[0], arriving.outputs[0])
  return graph.math("SUBTRACT", graph.math("MULTIPLY", reached.outputs[0], 2.0), 1.0)


def planeNormal(graph, image, uvName):
  """The normals of a face's drawn shadow planes, and where its map says the third, deep tone lies. They are told along three axes of the skull that the mesh carries posed: they turn with the head and stay when a mouth or a lid moves the skin. Where the map tells no plane the mesh's own normal counts. Such a paint takes no thrown shadows: its shadows are the drawn ones."""
  picturing = graph.node("ShaderNodeTexImage", image=image, interpolation="Linear", extension="EXTEND")
  graph.feed(picturing.inputs["Vector"], graph.node("ShaderNodeUVMap", uv_map=uvName).outputs[0])
  shares = graph.separate(graph.vectorMath("SUBTRACT", graph.vectorMath("SCALE", picturing.outputs["Color"], scale=2.0), (1.0, 1.0, 1.0)))
  told = (0.0, 0.0, 0.0)
  for name, share in zip(skullAxisAttributes, shares):
    axis = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=name).outputs["Vector"]
    told = graph.vectorMath("ADD", told, graph.vectorMath("SCALE", axis, scale=share))
  turned = graph.node("ShaderNodeVectorTransform", vector_type="VECTOR", convert_from="OBJECT", convert_to="WORLD")
  graph.feed(turned.inputs[0], told)
  isPlane = graph.math("GREATER_THAN", graph.vectorMath("LENGTH", told), 0.5)
  own = graph.node("ShaderNodeNewGeometry").outputs["Normal"]
  normal = graph.vectorMath("ADD", graph.vectorMath("SCALE", graph.vectorMath("NORMALIZE", turned.outputs[0]), scale=isPlane),
    graph.vectorMath("SCALE", own, scale=graph.math("SUBTRACT", 1.0, isPlane)))
  return normal, graph.math("LESS_THAN", picturing.outputs["Alpha"], 0.5)


def band(graph, image, uvName):
  """Where a face's map draws the band of shadow that lies over the eyes when the light comes from below."""
  picturing = graph.node("ShaderNodeTexImage", image=image, interpolation="Linear", extension="EXTEND")
  graph.feed(picturing.inputs["Vector"], graph.node("ShaderNodeUVMap", uv_map=uvName).outputs[0])
  return graph.math("GREATER_THAN", picturing.outputs["Color"], 0.5)


def writeFigure(graph, above, fold, part, lit, shade):
  position = graph.node("ShaderNodeNewGeometry").outputs["Position"]
  torn = graph.noise(graph.vectorMath("ADD", position, graph.combine(0.0, 0.0, graph.math("MULTIPLY", viewLayerValue(graph, beatProperty, "Fac"), 3.1))), 11.0, detail=3.0, roughness=0.7)
  # Seen from the eye: where the look through this place meets the line of light's own depth, so that figure and light meet in the picture however deep he stands.
  place, toEye = graph.separate(position), graph.separate(graph.node("ShaderNodeNewGeometry").outputs["Incoming"])
  away = graph.math("DIVIDE", graph.math("SUBTRACT", viewLayerValue(graph, goneDepthProperty, "Fac"), place[1]), graph.math("MINIMUM", toEye[1], -0.0001))
  seenAt = graph.math("ADD", place[0], graph.math("MULTIPLY", toEye[0], away))
  inFront = graph.math("SUBTRACT", seenAt, viewLayerValue(graph, goneProperty, "Fac"))
  burning = graph.math("LESS_THAN", inFront, graph.math("MULTIPLY", graph.math("ADD", graph.math("MULTIPLY", torn, 1.6), 0.2), burnWidth))
  lit, shade = (graph.mixColor(burning, tone, burningColor) for tone in (lit, shade))
  nearness = graph.math("DIVIDE", 1.0, graph.node("ShaderNodeCameraData").outputs["View Z Depth"])
  inner = graph.node("ShaderNodeAttribute", attribute_type="OBJECT", attribute_name=inkLines.innerProperty)
  cut = graph.mixColor(graph.math("GREATER_THAN", graph.math("SUBTRACT", above, fold), 0.0), shade, lit)
  for name, value in (("form", graph.combine(above, fold, part)), ("litPaint", lit), ("shadePaint", shade), ("roughCut", cut),
      ("figure", graph.combine(1.0, nearness, socketByIdentifier(inner.outputs, "Fac")))):
    written = graph.node("ShaderNodeOutputAOV", aov_name=name)
    graph.feed(written.inputs["Color"], value)
  written = graph.node("ShaderNodeOutputAOV", aov_name="bare")
  graph.feed(written.inputs["Value"], graph.math("LESS_THAN", socketByIdentifier(inner.outputs, "Fac"), -0.5))
  emission = graph.node("ShaderNodeEmission")
  graph.feed(emission.inputs["Color"], cut)
  # What has gone through the line of light is not there any more.
  here = graph.node("ShaderNodeMixShader")
  there = graph.math("GREATER_THAN", inFront, 0.0)
  # A drawn ribbon says how wide it is; one too thin for the picture is left out whole, or it would show as dots.
  width = socketByIdentifier(graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="strokeWidth").outputs, "Fac")
  tooThin = graph.math("MULTIPLY", graph.math("GREATER_THAN", width, 0.0), graph.math("LESS_THAN", graph.math("MULTIPLY", graph.math("MULTIPLY", width, pixelsPerMetre(graph)), viewLayerValue(graph, pictureSizeProperty, "Fac")), thinnestStroke))
  graph.feed(here.inputs[0], graph.math("MULTIPLY", there, graph.math("SUBTRACT", 1.0, tooThin)))
  graph.feed(here.inputs[1], graph.node("ShaderNodeBsdfTransparent").outputs[0])
  graph.feed(here.inputs[2], emission.outputs[0])
  graph.feed(graph.node("ShaderNodeOutputMaterial").inputs["Surface"], here.outputs[0])


def keyLight(ones, painted):
  light = bpy.data.objects.get(keyName)
  if light is None:
    light = bpy.data.objects.new(keyName, bpy.data.lights.new(keyName, "SUN"))
    ones.objects.link(light)
  # A white diffuse surface facing a sun of energy pi reads exactly 1.
  light.data.energy = 3.14159265
  light.data.color = (1.0, 1.0, 1.0)
  light.data.angle = 0.0
  light.data.use_shadow = True
  light.data.use_shadow_jitter = False
  light.data.shadow_filter_radius = 1.0
  light.light_linking.receiver_collection = painted
  light.light_linking.blocker_collection = painted
  return light


def aimKey(scene):
  """Turns the key light to the direction the look data gives for the camera in use: its own entry, or the key's general one; the entry's skinFrom is another direction for drawn skin."""
  keyData = lookData(scene)["key"]
  entry = keyData["byCamera"].get(scene.camera.name, keyData)
  scene[bandProperty] = float(entry.get("eyeBand", 0.0))
  scene[harderProperty] = float(entry.get("harder", 0.0))
  pointKey(scene, directionOf(scene, entry, entry["from"]))
  if "skinFrom" in entry:
    scene[skinKeyProperty] = tuple(directionOf(scene, entry, entry["skinFrom"]))


def directionOf(scene, entry, told):
  direction = Vector(told).normalized()
  if entry["space"] == "camera":
    return scene.camera.matrix_world.to_3x3().normalized() @ direction
  if entry["space"] != "world":
    raise ValueError(f"the key light's space is {entry['space']!r}; it is world or camera")
  return direction


def pointKey(scene, direction):
  """Turns the key light toward a world direction, for the shadows it throws and for the materials that ask where it is."""
  scene.objects[keyName].rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
  scene[keyProperty] = scene[skinKeyProperty] = tuple(direction.normalized())
  scene.update_tag()


def edgeSource(ones, edgeData):
  source = bpy.data.objects.get(edgeSourceName)
  if source is None:
    source = bpy.data.objects.new(edgeSourceName, None)
    ones.objects.link(source)
  source.location = edgeData["soft"]["source"]
  return source
