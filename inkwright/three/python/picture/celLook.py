import math
import bpy
from mathutils import Vector
from common.paints import linearFromHex
from . import compositing, inkLines, lightStates
from .nodeGraphs import Graph, emptiedTree, requiredCollection

keyName = "picture.key"
edgeSourceName = "picture.edgeSource"
paintedName = "picture.painted"
figureAOV = "figure"


def look(scene, lightData):
  """Turns every paint.* material into two flat tones with one hard edge, and sets up key light, ink lines and the finishing of the frame."""
  renderSettings(scene)
  ones = lightStates.ones(scene)
  control = lightStates.control(scene)
  painted = requiredCollection(paintedName)
  for material in bpy.data.materials:
    if material.name.startswith("paint."):
      celMaterial(material, lightData["key"]["cut"])
  for item in scene.objects:
    if usesPaint(item) and item.name not in painted.objects:
      painted.objects.link(item)
  keyLight(ones, painted, lightData["key"])
  edgeSource(ones, lightData["edge"])
  viewLayer = scene.view_layers[0]
  viewLayer.use_pass_z = True
  if figureAOV not in viewLayer.aovs:
    aov = viewLayer.aovs.add()
    aov.name = figureAOV
    aov.type = "VALUE"
  inkLines.setUp(scene, painted, lightData["ink"])
  compositing.setUp(scene, control, lightData)


def renderSettings(scene):
  render = scene.render
  render.engine = "BLENDER_EEVEE"
  render.fps = 24
  render.fps_base = 1.0
  render.use_motion_blur = False
  render.film_transparent = False
  render.filter_size = 1.1
  render.image_settings.file_format = "PNG"
  render.image_settings.color_mode = "RGB"
  scene.view_settings.view_transform = "Standard"
  scene.view_settings.look = "None"
  scene.eevee.taa_render_samples = 16
  scene.eevee.use_raytracing = False
  scene.eevee.use_fast_gi = False
  world = bpy.data.worlds.get("picture.night") or bpy.data.worlds.new("picture.night")
  if world.node_tree is None:
    world.use_nodes = True
  background = world.node_tree.nodes["Background"]
  background.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
  background.inputs["Strength"].default_value = 0.0
  scene.world = world


def usesPaint(item):
  return item.type in ("MESH", "CURVE", "CURVES") and any(
    slot.material is not None and slot.material.name.startswith("paint.") for slot in item.material_slots)


def celMaterial(material, cut):
  tree = emptiedTree(material)
  graph = Graph(tree)
  diffuse = graph.node("ShaderNodeBsdfDiffuse")
  diffuse.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
  light = graph.node("ShaderNodeShaderToRGB")
  tree.links.new(diffuse.outputs[0], light.inputs[0])
  brightness = graph.node("ShaderNodeRGBToBW")
  tree.links.new(light.outputs[0], brightness.inputs[0])
  bias = graph.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name="shadeBias")
  biased = graph.math("ADD", brightness.outputs[0], bias.outputs[2])
  lit = graph.math("GREATER_THAN", biased, cut)
  color = graph.mixColor(lit, (*linearFromHex(material["shade"]), 1.0), (*linearFromHex(material["lit"]), 1.0))
  emission = graph.node("ShaderNodeEmission")
  tree.links.new(color, emission.inputs["Color"])
  output = graph.node("ShaderNodeOutputMaterial")
  tree.links.new(emission.outputs[0], output.inputs["Surface"])
  mark = graph.node("ShaderNodeOutputAOV", aov_name=figureAOV)
  mark.inputs["Value"].default_value = 1.0
  material.use_backface_culling = False


def keyLight(ones, painted, keyData):
  light = bpy.data.objects.get(keyName)
  if light is None:
    light = bpy.data.objects.new(keyName, bpy.data.lights.new(keyName, "SUN"))
    ones.objects.link(light)
    light.rotation_euler = Vector(keyData["from"]).to_track_quat("Z", "Y").to_euler()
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


def edgeSource(ones, edgeData):
  source = bpy.data.objects.get(edgeSourceName)
  if source is None:
    source = bpy.data.objects.new(edgeSourceName, None)
    ones.objects.link(source)
    source.location = edgeData["source"]
  return source
