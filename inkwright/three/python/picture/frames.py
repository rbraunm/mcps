import math
import pathlib
import bpy
from bpy_extras.object_utils import world_to_camera_view
from common import renderLock
from . import celLook, compositing, inkLines, lightStates, rooms, stageEffects

heldName = "picture.held"
personPrefix = "person."
shapedTypes = ("MESH", "CURVE", "SURFACE", "FONT", "META")


def renderFrames(scene, frames, folder):
  """Renders the frames as PNG; people (collections person.*) show their state at the odd frame, everything else moves on every frame."""
  folder = pathlib.Path(folder)
  folder.mkdir(parents=True, exist_ok=True)
  for frame in sorted(frames):
    heldFrame = frame if frame % 2 == 1 else frame - 1
    held = None
    if heldFrame != frame:
      if scene.frame_current != heldFrame:
        scene.frame_set(heldFrame)
      held = holdPeople(scene)
    try:
      scene.frame_set(frame)
      aim(scene)
      scene.render.filepath = str(folder / f"{frame:04d}.png")
      with renderLock.rendering():
        bpy.ops.render.render(write_still=True)
    finally:
      if held is not None:
        releasePeople(held)


def holdPeople(scene):
  """Replaces every person with unmoving copies of its shapes as they are now."""
  depsgraph = bpy.context.evaluated_depsgraph_get()
  depsgraph.update()
  heldCollection = bpy.data.collections.new(heldName)
  scene.collection.children.link(heldCollection)
  sharedCollections = [bpy.data.collections[name] for name in (rooms.paintedName, inkLines.fullName, inkLines.outlineName)]
  hidden = []
  for collection in bpy.data.collections:
    if not collection.name.startswith(personPrefix) or collection.hide_render:
      continue
    for item in collection.all_objects:
      if item.type not in shapedTypes:
        if item.type in ("CURVES", "POINTCLOUD", "VOLUME", "GREASEPENCIL"):
          raise TypeError(f"{item.name} is a {item.type} object; a person's shapes must be meshes or curves to be held on twos")
        continue
      evaluated = item.evaluated_get(depsgraph)
      if evaluated.hide_render:
        continue
      mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=depsgraph)
      copy = bpy.data.objects.new(f"{item.name}.held", mesh)
      copy.matrix_world = evaluated.matrix_world.copy()
      copy.visible_shadow = item.visible_shadow
      copy.visible_camera = item.visible_camera
      heldCollection.objects.link(copy)
      for shared in sharedCollections:
        if item.name in shared.objects:
          shared.objects.link(copy)
    collection.hide_render = True
    hidden.append(collection)
  return heldCollection, hidden


def releasePeople(held):
  heldCollection, hidden = held
  for collection in hidden:
    collection.hide_render = False
  for copy in list(heldCollection.objects):
    mesh = copy.data
    bpy.data.objects.remove(copy)
    bpy.data.meshes.remove(mesh)
  bpy.data.collections.remove(heldCollection)


def aim(scene):
  """Sets what depends on the camera and the frame: the key light's direction, the light edge's source, the stars of light."""
  depsgraph = bpy.context.evaluated_depsgraph_get()
  celLook.aimKey(scene)
  aimLightEdge(scene, depsgraph)
  aimFlares(scene, depsgraph)


def aimLightEdge(scene, depsgraph):
  """The light edge turns toward the window's light, or toward a hard light (the white light, the line of light) while one is more than half on."""
  control = lightStates.control(scene).evaluated_get(depsgraph)
  source, hard = scene.objects[celLook.edgeSourceName], 0.0
  for name, amount in ((rooms.whiteLightName, control["whiteLight"]), (stageEffects.lineName, control["line"])):
    item = scene.objects.get(name)
    if item is not None and amount > 0.5 and amount > hard:
      source, hard = item, amount
  place = world_to_camera_view(scene, scene.camera, source.evaluated_get(depsgraph).matrix_world.translation)
  scale = scene.render.resolution_percentage / 100.0
  nodes = bpy.data.node_groups[compositing.treeName].nodes
  nodes["edgeSourceX"].outputs[0].default_value = place.x * scene.render.resolution_x * scale
  nodes["edgeSourceY"].outputs[0].default_value = place.y * scene.render.resolution_y * scale
  # A source behind the camera projects mirrored through the middle of the frame, so the edge then faces away from that point.
  nodes["edgeToward"].outputs[0].default_value = 1.0 if place.z > 0.0 else -1.0
  nodes["edgeWidth"].outputs[0].default_value = scene["picture.edgeWidth"] * scene.render.resolution_y * scale / 540.0
  nodes["edgeHard"].outputs[0].default_value = hard


def aimFlares(scene, depsgraph):
  """Gives each star of light its place, size and strength on the screen; a star whose object says hidden goes out behind anything that stands before it."""
  flares = sorted((item for item in scene.objects if item.name.startswith(stageEffects.flarePrefix)), key=lambda item: item.name)
  if len(flares) > compositing.flareSlots:
    raise ValueError(f"{len(flares)} stars of light, the finishing has room for {compositing.flareSlots}")
  camera = scene.camera
  eye = camera.matrix_world.translation
  scale = scene.render.resolution_percentage / 100.0
  width, height = scene.render.resolution_x * scale, scene.render.resolution_y * scale
  focal = camera.data.lens / camera.data.sensor_width * width
  nodes = bpy.data.node_groups[compositing.treeName].nodes
  for slot in range(compositing.flareSlots):
    strength = 0.0
    if slot < len(flares):
      item = flares[slot].evaluated_get(depsgraph)
      position = item.matrix_world.translation
      place = world_to_camera_view(scene, camera, position)
      if place.z > 0.0:
        strength = item["amount"]
        toward = position - eye
        if item["hidden"] and strength > 0.0 and scene.ray_cast(depsgraph, eye, toward.normalized(), distance=toward.length - 0.015)[0]:
          strength = 0.0
        twinkle = 1.0 + 0.12 * math.sin(scene.frame_current * 2.4 + slot)
        nodes[f"flare{slot}X"].outputs[0].default_value = place.x * width
        nodes[f"flare{slot}Y"].outputs[0].default_value = place.y * height
        nodes[f"flare{slot}Size"].outputs[0].default_value = item["size"] * focal / place.z * twinkle
    nodes[f"flare{slot}Strength"].outputs[0].default_value = strength
