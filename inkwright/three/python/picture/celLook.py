import json
import math
import bpy
from mathutils import Vector
from common.paints import linearFromHex
from . import compositing, inkLines, lightStates
from .nodeGraphs import Graph, emptiedTree, requiredCollection, socketByIdentifier
from .rooms import paintedName

keyName = "picture.key"
edgeSourceName = "picture.edgeSource"
figureAOV = "figure"
lookProperty = "picture.look"
restAttribute = "restPosition"
fallAttribute = "fall"
armBones = ("clavicle", "shoulder", "upperarm", "lowerarm", "wrist", "finger", "metacarpal")


def look(scene, lightData):
  """Turns every paint.* material into two flat tones with one hard edge, and sets up key light, ink lines and the finishing of the frame."""
  scene[lookProperty] = json.dumps(lightData)
  renderSettings(scene, lightData["ground"])
  ones = lightStates.ones(scene)
  control = lightStates.control(scene)
  painted = requiredCollection(paintedName)
  foldData = lightData["folds"]
  folded = set()
  for material in bpy.data.materials:
    if material.name.startswith("paint."):
      amount = foldData["amounts"].get(material.name.rsplit(".", 1)[1], 0.0)
      celMaterial(material, lightData["key"]["cut"], amount, foldData)
      if amount > 0.0:
        folded.add(material.name)
  for item in scene.objects:
    if not usesPaint(item):
      continue
    if item.name not in painted.objects:
      painted.objects.link(item)
    inkLines.sort(item)
    if item.type == "MESH" and any(slot.material is not None and slot.material.name in folded for slot in item.material_slots):
      foldable(item)
  keyLight(ones, painted)
  edgeSource(ones, lightData["edge"])
  viewLayer = scene.view_layers[0]
  viewLayer.use_pass_z = True
  if figureAOV not in viewLayer.aovs:
    aov = viewLayer.aovs.add()
    aov.name = figureAOV
    aov.type = "VALUE"
  inkLines.setUp(scene, lightData["ink"])
  compositing.setUp(scene, control, lightData)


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


def celMaterial(material, cut, folds, foldData):
  tree = emptiedTree(material)
  graph = Graph(tree)
  diffuse = graph.node("ShaderNodeBsdfDiffuse")
  diffuse.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
  light = graph.node("ShaderNodeShaderToRGB")
  tree.links.new(diffuse.outputs[0], light.inputs[0])
  brightness = graph.node("ShaderNodeRGBToBW")
  tree.links.new(light.outputs[0], brightness.inputs[0])
  bias = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="shadeBias")
  biased = graph.math("ADD", brightness.outputs[0], socketByIdentifier(bias.outputs, "Fac"))
  if folds > 0.0:
    biased = graph.math("ADD", biased, graph.math("MULTIPLY", shards(graph, foldData), 2.0 * foldData["depth"] * folds))
  lit = graph.math("GREATER_THAN", biased, cut)
  color = graph.mixColor(lit, (*linearFromHex(material["shade"]), 1.0), (*linearFromHex(material["lit"]), 1.0))
  emission = graph.node("ShaderNodeEmission")
  tree.links.new(color, emission.inputs["Color"])
  output = graph.node("ShaderNodeOutputMaterial")
  tree.links.new(emission.outputs[0], output.inputs["Surface"])
  mark = graph.node("ShaderNodeOutputAOV", aov_name=figureAOV)
  mark.inputs["Value"].default_value = 1.0
  material.use_backface_culling = False


def shards(graph, foldData):
  """A value from -0.5 to 0.5 per long flat-sided shard of cloth, lying along the cloth's fall: near the shadow's edge single shards go dark or light, so the edge is cut in wedges."""
  rest = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=restAttribute).outputs["Vector"]
  fall = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=fallAttribute).outputs["Vector"]
  across, along = 1.0 / foldData["width"], 1.0 / foldData["length"]
  down = graph.vectorMath("DOT_PRODUCT", rest, fall)
  flattened = graph.vectorMath("ADD", graph.vectorMath("SCALE", rest, scale=across),
    graph.vectorMath("SCALE", fall, scale=graph.math("MULTIPLY", down, along - across)))
  cells = graph.node("ShaderNodeTexVoronoi", voronoi_dimensions="3D", feature="F1")
  graph.feed(cells.inputs["Vector"], flattened)
  cells.inputs["Scale"].default_value = 1.0
  cells.inputs["Randomness"].default_value = 1.0
  value = graph.node("ShaderNodeRGBToBW")
  graph.feed(value.inputs[0], cells.outputs["Color"])
  return graph.math("SUBTRACT", value.outputs[0], 0.5)


def foldable(item):
  """Gives a cloth mesh what the shards need: smooth normals, each point's place at rest, and the direction its cloth falls in (along the arm on a sleeve, down elsewhere)."""
  mesh = item.data
  mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
  for name in (restAttribute, fallAttribute):
    if name in mesh.attributes:
      mesh.attributes.remove(mesh.attributes[name])
  positions = [0.0] * (3 * len(mesh.vertices))
  mesh.vertices.foreach_get("co", positions)
  mesh.attributes.new(restAttribute, "FLOAT_VECTOR", "POINT").data.foreach_set("vector", positions)
  rig = item.parent if item.parent is not None and item.parent.type == "ARMATURE" else None
  directions = {}
  if rig is not None:
    toItem = (item.matrix_world.inverted() @ rig.matrix_world).to_3x3()
    for group in item.vertex_groups:
      bone = rig.data.bones.get(group.name)
      if bone is not None and bone.name.startswith(armBones):
        directions[group.index] = tuple((toItem @ (bone.tail_local - bone.head_local)).normalized())
  falls = []
  for vertex in mesh.vertices:
    strongest = max(vertex.groups, key=lambda element: element.weight, default=None)
    falls.extend(directions.get(strongest.group, (0.0, 0.0, -1.0)) if strongest is not None else (0.0, 0.0, -1.0))
  mesh.attributes.new(fallAttribute, "FLOAT_VECTOR", "POINT").data.foreach_set("vector", falls)
  mesh.update()


def keyLight(ones, painted):
  light = bpy.data.objects.get(keyName)
  if light is None:
    light = bpy.data.objects.new(keyName, bpy.data.lights.new(keyName, "SUN"))
    ones.objects.link(light)
  # A white diffuse surface facing a sun of energy pi reads exactly 1, so the cut is a cosine.
  light.data.energy = math.pi
  light.data.color = (1.0, 1.0, 1.0)
  light.data.angle = 0.0
  light.data.use_shadow = True
  light.data.use_shadow_jitter = False
  light.data.shadow_filter_radius = 0.5
  light.light_linking.receiver_collection = painted
  light.light_linking.blocker_collection = painted
  return light


def aimKey(scene):
  """Turns the key light to the direction the look data gives for the camera in use: its own entry, or the key's general one."""
  keyData = lookData(scene)["key"]
  camera = scene.camera
  entry = keyData["byCamera"].get(camera.name, keyData)
  direction = Vector(entry["from"])
  if entry["space"] == "camera":
    direction = camera.matrix_world.to_3x3() @ direction
  elif entry["space"] != "world":
    raise ValueError(f"the key light's space is {entry['space']!r}; it is world or camera")
  scene.objects[keyName].rotation_euler = direction.to_track_quat("Z", "Y").to_euler()


def edgeSource(ones, edgeData):
  source = bpy.data.objects.get(edgeSourceName)
  if source is None:
    source = bpy.data.objects.new(edgeSourceName, None)
    ones.objects.link(source)
    source.location = edgeData["source"]
  return source
