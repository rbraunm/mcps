import pathlib
import bpy
from bpy_extras.object_utils import world_to_camera_view
from . import celLook, compositing, lightStates

heldName = "picture.held"
whiteLightName = "picture.whiteLight"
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
      aimLightEdge(scene)
      scene.render.filepath = str(folder / f"{frame:04d}.png")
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
  painted = bpy.data.collections.get(celLook.paintedName)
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
      if painted is not None and item.name in painted.objects:
        painted.objects.link(copy)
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


def aimLightEdge(scene):
  """Tells the finishing where on the screen the light of the light edge is."""
  depsgraph = bpy.context.evaluated_depsgraph_get()
  source = scene.objects[celLook.edgeSourceName]
  whiteLight = scene.objects.get(whiteLightName)
  if whiteLight is not None and lightStates.control(scene).evaluated_get(depsgraph)["whiteLight"] > 0.5:
    source = whiteLight
  place = world_to_camera_view(scene, scene.camera, source.evaluated_get(depsgraph).matrix_world.translation)
  scale = scene.render.resolution_percentage / 100.0
  nodes = bpy.data.node_groups[compositing.treeName].nodes
  nodes["edgeSourceX"].outputs[0].default_value = place.x * scene.render.resolution_x * scale
  nodes["edgeSourceY"].outputs[0].default_value = place.y * scene.render.resolution_y * scale
  # A source behind the camera projects mirrored through the middle of the frame, so the edge then faces away from that point.
  nodes["edgeToward"].outputs[0].default_value = 1.0 if place.z > 0.0 else -1.0
  nodes["edgeWidth"].outputs[0].default_value = scene["picture.edgeWidth"] * scene.render.resolution_y * scale / 540.0
