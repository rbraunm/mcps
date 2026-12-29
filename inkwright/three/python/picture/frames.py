import json
import math
import pathlib
import bpy
import numpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
from common import renderLock
from common.paints import linearFromHex
from . import celLook, compositing, inkLines, lightStates, plates, rooms, stageEffects

heldName = "picture.held"
personPrefix = "person."
shapedTypes = ("MESH", "CURVE", "SURFACE", "FONT", "META")


def renderFrames(scene, frames, folder):
  """Renders the frames as PNG; people (collections person.*) show their state at the odd frame, everything else moves on every frame."""
  folder = pathlib.Path(folder)
  folder.mkdir(parents=True, exist_ok=True)
  for frame in sorted(frames):
    heldFrame = frame if frame % 2 == 1 else frame - 1
    held, lights = None, None
    if heldFrame != frame:
      if scene.frame_current != heldFrame:
        scene.frame_set(heldFrame)
      held, lights = holdPeople(scene), carriedLights(scene)
    try:
      scene.frame_set(frame)
      aim(scene, lights)
      scene.render.filepath = str(folder / f"{frame:04d}.png")
      people = [collection for collection in bpy.data.collections if collection.name.startswith((personPrefix, heldName))]
      with plates.behind(scene, celLook.lookData(scene), people), renderLock.rendering():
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
  sharedCollections = [bpy.data.collections[name] for name in (rooms.paintedName,)]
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
      copy[inkLines.innerProperty] = item[inkLines.innerProperty] if inkLines.innerProperty in item else 1.0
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


def showForCamera(scene):
  """Things made for one camera only are left out of every other camera's pictures, and furniture out of those whose painted background takes its place."""
  for item in scene.objects:
    if rooms.onlyCameraProperty in item:
      item.hide_render = item[rooms.onlyCameraProperty] != scene.camera.name
    elif rooms.notCamerasProperty in item:
      item.hide_render = scene.camera.name in json.loads(item[rooms.notCamerasProperty])


def carriedLights(scene):
  """Where the stars of light are that people carry, by name; taken on the frame that shows the people."""
  depsgraph = bpy.context.evaluated_depsgraph_get()
  places = {}
  for item in scene.objects:
    if item.name.startswith(stageEffects.flarePrefix):
      follows = item.get(stageEffects.followsProperty)
      places[item.name] = stageEffects.middleOfPaint(scene.objects[follows], item[stageEffects.paintProperty], depsgraph) if follows else item.evaluated_get(depsgraph).matrix_world.translation.copy()
  return places


def aim(scene, lights=None):
  """Sets what depends on the camera and the frame: the key light's direction, the light edge's source, the stars of light at the places given or, when people are not held, where they are now."""
  depsgraph = bpy.context.evaluated_depsgraph_get()
  lights = carriedLights(scene) if lights is None else lights
  showForCamera(scene)
  aimSizes(scene)
  aimPeople(scene, depsgraph)
  aimLightEdge(scene, depsgraph)
  aimFlares(scene, depsgraph, lights)
  aimHandLight(scene, depsgraph, lights)
  rooms.aimGround(scene)
  rooms.aimCandle(scene)
  lightStates.control(scene)["candleHere"] = celLook.lookData(scene)["candleHere"].get(scene.camera.name, 1.0)
  lightStates.control(scene).update_tag()
  celLook.aimKey(scene)


def aimSizes(scene):
  """How large this picture is beside the 960 wide one its drawing is sized for, and how many of those pixels a metre covers at one metre."""
  longer = max(scene.render.resolution_x, scene.render.resolution_y) * scene.render.resolution_percentage / 100.0
  camera = scene.camera.data
  nodes = bpy.data.node_groups[compositing.treeName].nodes
  nodes["pictureSize"].outputs[0].default_value = longer / inkLines.drawnWidth
  flat = camera.type == "ORTHO"
  nodes["perspective"].outputs[0].default_value = 0.0 if flat else 1.0
  nodes["focal"].outputs[0].default_value = inkLines.drawnWidth / camera.ortho_scale if flat else camera.lens / camera.sensor_width * inkLines.drawnWidth
  scene[celLook.pictureSizeProperty] = longer / inkLines.drawnWidth
  scene[celLook.flatProperty] = 1.0 if flat else 0.0
  scene[celLook.sizeProperty] = nodes["focal"].outputs[0].default_value


def aimPeople(scene, depsgraph):
  """How the scene's light colours the people now: the amounts of the light states mixed as far as each is on, or the camera's own."""
  peopleData = celLook.lookData(scene)["people"]
  control = lightStates.control(scene).evaluated_get(depsgraph)
  own = {}
  amounts = numpy.array(lightAmounts(peopleData["candle"]))
  for name, state in (("whiteLight", "whiteLight"), ("drain", "drained")):
    if control[name] > 0.0:
      amounts += (numpy.array(lightAmounts(peopleData[state])) - amounts) * control[name]
  nodes = bpy.data.node_groups[compositing.treeName].nodes
  nodes["placeBrightness"].outputs[0].default_value = celLook.lookData(scene)["placeBrightness"].get(scene.camera.name, 1.0)
  nodes["placeDrains"].outputs[0].default_value = celLook.lookData(scene)["drained"]["byCamera"].get(scene.camera.name, 1.0)
  nodes["glowHere"].outputs[0].default_value = celLook.lookData(scene)["bloom"]["byCamera"].get(scene.camera.name, 1.0)
  blackest = celLook.lookData(scene)["blackest"]
  nodes["blackest"].outputs[0].default_value = linearFromHex(blackest["byCamera"].get(scene.camera.name, blackest["general"]))[1]
  if scene.camera.name in peopleData["byCamera"]:
    own = peopleData["byCamera"][scene.camera.name]
    amounts = lightAmounts(own)
  skin = lightAmounts(own["skin"]) if "skin" in own else amounts
  hair = lightAmounts(own["hair"]) if "hair" in own else amounts
  darkSkin = lightAmounts(own["skin"]["dark"]) if "dark" in own.get("skin", {}) else skin
  for part, values in (("people", amounts), ("hair", hair), ("skin", skin), ("darkSkin", darkSkin)):
    for name, amount in zip(compositing.lightAmounts, values):
      nodes[f"{part}{name}"].outputs[0].default_value = amount
  floor = own.get("skin", {}).get("floor", "#000000")
  for name, place in (("Red", 1), ("Green", 3), ("Blue", 5)):
    nodes[f"skinFloor{name}"].outputs[0].default_value = int(floor[place:place + 2], 16) / 255.0
  rise = own.get("skin", {}).get("rise", {"at": [0.0, 0.0], "right": 0.0, "down": 0.0})
  nodes["skinRiseRight"].outputs[0].default_value = rise["right"]
  nodes["skinRiseUp"].outputs[0].default_value = -rise["down"]
  nodes["skinRiseFrom"].outputs[0].default_value = 1.0 - rise["at"][0] * rise["right"] + (1.0 - rise["at"][1]) * rise["down"]


def lightAmounts(entry):
  return [entry["saturation"], entry["evenness"], *(entry["brightness"] * int(entry["tint"][place:place + 2], 16) / 255.0 for place in (1, 3, 5))]


def aimHandLight(scene, depsgraph, lights):
  """Tells the materials where the light held in the hand and the star a thing carries are and how strong, and beyond which place the line of light has swallowed what was there."""
  star = scene.objects.get(f"{stageEffects.flarePrefix}hand")
  if star is not None:
    now = star.evaluated_get(depsgraph)
    scene[celLook.lampProperty] = tuple(lights[star.name])
    scene[celLook.lampAmountProperty] = float(now["lamp"])
  scene[celLook.lampAloneProperty] = 1.0 if scene.camera.name in celLook.lookData(scene)["lampAlone"] else 0.0
  for item in scene.objects:
    if stageEffects.followsProperty in item:
      scene[celLook.starProperty] = tuple(lights[item.name])
      scene[celLook.starAmountProperty] = float(item.evaluated_get(depsgraph)["amount"])
  line = scene.objects.get(stageEffects.lineName)
  opened = lightStates.control(scene).evaluated_get(depsgraph)["line"]
  scene[celLook.goneProperty] = line.location.x + line["edge"] if line is not None and opened > 0.0 else celLook.nothingGone
  scene[celLook.goneDepthProperty] = line.location.y if line is not None else 0.0
  scene[celLook.beatProperty] = float((scene.frame_current + 1) // 2)


def aimLightEdge(scene, depsgraph):
  """The light edge turns toward the window's light, or toward a hard light (the white light, the line of light) while one is more than half on."""
  control = lightStates.control(scene).evaluated_get(depsgraph)
  source, hard = scene.objects[celLook.edgeSourceName], 0.0
  for name, amount in ((rooms.whiteLightName, control["whiteLight"]), (stageEffects.lineName, control["line"])):
    item = scene.objects.get(name)
    if item is not None and amount > 0.5 and amount > hard:
      source, hard = item, amount
  position = source.evaluated_get(depsgraph).matrix_world.translation
  edgeData = celLook.lookData(scene)["edge"]
  own = edgeData["byCamera"].get(scene.camera.name, edgeData["hard" if hard > 0.0 else "soft"])
  if own.get("source") == "hand":
    position = scene.objects[rooms.whiteLightName].evaluated_get(depsgraph).matrix_world.translation + Vector((0.0, 0.0, own["lifted"]))
  elif "source" in own:
    position = Vector(own["source"])
  scene[celLook.edgeProperty] = tuple(position)
  place = world_to_camera_view(scene, scene.camera, position)
  scale = scene.render.resolution_percentage / 100.0
  nodes = bpy.data.node_groups[compositing.treeName].nodes
  nodes["edgeSourceX"].outputs[0].default_value = place.x * scene.render.resolution_x * scale
  nodes["edgeSourceY"].outputs[0].default_value = place.y * scene.render.resolution_y * scale
  # A source behind the camera projects mirrored through the middle of the frame, so the edge then faces away from that point.
  nodes["edgeToward"].outputs[0].default_value = 1.0 if place.z > 0.0 else -1.0
  nodes["edgeHard"].outputs[0].default_value = hard
  nodes["edgeWidth"].outputs[0].default_value = own["width"]
  nodes["edgeStrength"].outputs[0].default_value = own["strength"]
  nodes["edgeOnLocks"].outputs[0].default_value = own["onLocks"]
  nodes["edgeOnCloth"].outputs[0].default_value = own["onCloth"]
  nodes["edgeStep"].outputs[0].default_value = own.get("step", edgeData["step"])


def aimFlares(scene, depsgraph, lights):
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
  flareData = celLook.lookData(scene)["flare"]
  glow = flareData["byCamera"].get(camera.name, flareData["general"])
  for slot in range(compositing.flareSlots):
    strength = 0.0
    nodes[f"flare{slot}Glow"].outputs[0].default_value = 0.0
    nodes[f"flare{slot}Tightness"].outputs[0].default_value = glow["tightness"]
    nodes[f"flare{slot}Hidden"].outputs[0].default_value = 0.0 if glow["overFingers"] else 1.0
    if slot < len(flares):
      item = flares[slot].evaluated_get(depsgraph)
      position = lights[item.name]
      place = world_to_camera_view(scene, camera, position)
      if place.z > 0.0:
        strength = item["amount"]
        nodes[f"flare{slot}Glow"].outputs[0].default_value = max(item["amount"], item["lamp"] * 0.6) * glow["strength"]
        toward = position - eye
        if item["hidden"] and strength > 0.0 and scene.ray_cast(depsgraph, eye, toward.normalized(), distance=toward.length - item["clear"])[0]:
          strength = 0.0
        twinkle = 1.0 + 0.12 * math.sin(scene.frame_current * 2.4 + slot)
        nodes[f"flare{slot}X"].outputs[0].default_value = place.x * width
        nodes[f"flare{slot}Y"].outputs[0].default_value = place.y * height
        nodes[f"flare{slot}Size"].outputs[0].default_value = item["size"] * focal / place.z * glow["size"] * twinkle * (0.35 + 0.65 * strength)
        nodes[f"flare{slot}Near"].outputs[0].default_value = 1.0 / (place.z - 0.012)
    nodes[f"flare{slot}Strength"].outputs[0].default_value = strength
