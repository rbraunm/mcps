import math
import random
import bpy
from mathutils import Vector
from common.paints import linearFromHex, paintMaterial
from . import celLook, drawnShapes, inkLines, lightStates, roomPaints, rooms
from .nodeGraphs import drive, requiredCollection

flarePrefix = "picture.flare."
lineName = "picture.lineOfLight"
followsProperty = "follows"
paintProperty = "paintFollowed"
ownPrefixes = (flarePrefix, lineName, "picture.dust.", "picture.chip.", "picture.ember.")
ownParts = {"dust": 0.04, "chip": 0.1}


def effects(scene, effectsData):
  """Builds the scene's effects from their data: the white light held in a hand and its embers, stars of light on whatever has a shining paint, stone breaking with dust and chips, a line of light opening in the air, a gust."""
  ones = lightStates.ones(scene)
  control = lightStates.control(scene)
  for item in [item for item in bpy.data.objects if item.name.startswith(ownPrefixes)]:
    bpy.data.objects.remove(item)
  heldLight(scene, ones, effectsData["whiteLight"])
  for paintName, starData in effectsData["shiningPaints"].items():
    for item in [item for item in scene.objects if hasPaint(item, paintName)]:
      star = starObject(ones, item.name, starData)
      star[followsProperty], star[paintProperty] = item.name, paintName
      lightStates.keyed(star, '["amount"]', starData["keys"])
      print("STAR", item.name, paintName, flush=True)
  embers(scene, ones, effectsData["embers"])
  impact(scene, ones, control, effectsData["impact"])
  lineOfLight(scene, ones, control, effectsData["lineOfLight"])
  lightStates.keyed(control, '["gust"]', effectsData["gust"]["keys"])


def onBone(scene, item, held):
  """Hangs an object on a bone of a rig; its place is given from the bone's far end, in the bone's own axes."""
  rig = scene.objects[held["rig"]]
  if held["bone"] not in rig.data.bones:
    raise KeyError(f"{rig.name} has no bone {held['bone']!r}")
  item.parent = rig
  item.parent_type = "BONE"
  item.parent_bone = held["bone"]
  item.location = held["offset"]
  item.rotation_euler = (0.0, 0.0, 0.0)


def beforePalm(scene, held, place):
  """A place before the palm, between the fingers, as an offset from the far end of the wrist bone in its axes."""
  bones, side = scene.objects[held["rig"]].data.bones, held["side"]
  wrist = bones[f"wrist.{side}"]
  first, last, thumb = (bones[f"finger{finger}.{side}"] for finger in ("2-1", "5-1", "1-3"))
  out = (first.head_local - wrist.head_local).cross(last.head_local - wrist.head_local).normalized()
  if out.dot(thumb.tail_local - wrist.head_local) < 0.0:
    out = -out
  knuckles = (first.head_local + last.head_local) / 2.0
  forward = (knuckles - wrist.head_local).normalized()
  towardIndex = (first.head_local - last.head_local).normalized()
  place = knuckles + out * place["before"] + forward * place["beyond"] + towardIndex * place["aside"]
  return wrist.matrix_local.inverted() @ place - Vector((0.0, wrist.length, 0.0))


def hasPaint(item, paintName):
  return item.type == "MESH" and any(
    slot.material is not None and slot.material.name.startswith("paint.") and slot.material.name.rsplit(".", 1)[1] == paintName for slot in item.material_slots)


def middleOfPaint(item, paintName, depsgraph):
  """The middle, in the world, of the part of an object that has the paint of that name."""
  evaluated = item.evaluated_get(depsgraph)
  mesh = evaluated.data
  chosen = [index for index, slot in enumerate(evaluated.material_slots) if slot.material.name.rsplit(".", 1)[1] == paintName]
  corners = {vertex for polygon in mesh.polygons if polygon.material_index == chosen[0] for vertex in polygon.vertices}
  return evaluated.matrix_world @ (sum((mesh.vertices[vertex].co for vertex in corners), Vector()) / len(corners))


def starObject(ones, name, starData):
  star = bpy.data.objects.new(f"{flarePrefix}{name}", None)
  ones.objects.link(star)
  star["amount"] = 0.0
  star["lamp"] = 0.0
  star["size"] = float(starData["size"])
  star["hidden"] = bool(starData["hidden"])
  star["clear"] = float(starData["clear"])
  return star


def heldLight(scene, ones, lightData):
  """Puts the room's white light and its star in the hand that holds it."""
  held = {"rig": lightData["rig"], "bone": f"wrist.{lightData['side']}", "offset": (0.0, 0.0, 0.0), "size": lightData["size"], "hidden": False, "clear": 0.0}
  onBone(scene, scene.objects[rooms.whiteLightName], held)
  star = starObject(ones, "hand", held)
  onBone(scene, star, held)
  lightStates.keyed(star, '["amount"]', lightData["keys"])
  lightStates.keyed(star, '["lamp"]', lightData["lampKeys"])
  # Each place holds from its frame to the next one's.
  offsets = [(place["frame"], beforePalm(scene, lightData, place)) for place in lightData["places"]]
  steps = [step for (first, offset), (following, _) in zip(offsets, offsets[1:]) for step in ((first, offset), (following - 1, offset))] + [offsets[-1]]
  for item in (scene.objects[rooms.whiteLightName], star):
    lightStates.keyed(item, "location", steps)


def embers(scene, ones, emberData):
  """Sparks that leave the hand one after another when its light goes out, each from where the hand is then, and drift up."""
  current = scene.frame_current
  chance = random.Random(emberData["frame"])
  paint = roomPaints.glowing("picture.ember", emberData["colour"], emberData["brightness"])
  for index in range(emberData["count"]):
    mesh = drawnShapes.chipMesh(f"picture.ember.{index}", paint, chance)
    ember = bpy.data.objects.new(mesh.name, mesh)
    ones.objects.link(ember)
    ember.visible_shadow = False
    first = emberData["frame"] + int(emberData["during"] * (index / emberData["count"]) ** 1.5)
    scene.frame_set(first)
    start = scene.objects[rooms.whiteLightName].evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.translation.copy()
    last = first + chance.randint(9, emberData["frames"])
    away = Vector((chance.uniform(-1.0, 1.0), chance.uniform(-0.4, 0.4), chance.uniform(0.2, 0.9))) * emberData["spread"]
    sway = chance.uniform(0.0, 6.0)
    size = chance.uniform(0.5, 1.0) * emberData["size"]
    places, sizes = [], [(first - 1, Vector((0.0, 0.0, 0.0)))]
    for frame in range(first, last + 1):
      along = (frame - first) / (last - first)
      places.append((frame, start + away * (1.0 - (1.0 - along) ** 2) + Vector((0.02 * math.sin(sway + frame * 0.6), 0.0, 0.0))))
      sizes.append((frame, Vector((1.0, 1.0, 1.0)) * size * (1.0 - along) ** 0.5 * (0.75 + 0.25 * math.sin(frame * 2.1 + sway))))
    lightStates.keyed(ember, "location", places)
    lightStates.keyed(ember, "scale", sizes)
  scene.frame_set(current)


def effectPaint(scene, name, paintData):
  paint = paintMaterial("room", name, paintData["lit"], paintData["shade"])
  paint["part"] = ownParts[name]
  paint[celLook.contourHere] = 0.0
  celLook.celMaterial(paint, celLook.lookData(scene), 0.0)
  return paint


def impact(scene, ones, control, impactData):
  """The floor breaks round a point on a frame: cracks run out, chips fly and stay where they fall, drawn dust rolls away."""
  frame, place = impactData["frame"], impactData["at"]
  tree = bpy.data.materials["room.flagstoneOf.floor"].node_tree
  tree.nodes["crackX"].outputs[0].default_value = place[0]
  tree.nodes["crackY"].outputs[0].default_value = place[1]
  drive(tree, 'nodes["crackRadius"].outputs[0].default_value', f"crack * {impactData['radius']}", {"crack": (control, '["crack"]')})
  lightStates.keyed(control, '["crack"]', [(frame - 1, 0.0), (frame, 0.45), (frame + 3, 1.0)])
  painted = requiredCollection(rooms.paintedName)
  chance = random.Random(frame)
  chips(scene, ones, painted, impactData, chance)
  dust(scene, ones, painted, impactData, chance)


def flightClearOf(clear, place, chance):
  """A direction, a speed and a rise for a chip that does not come down where a hand will lie: clear tells places as (x, y, how far to keep away)."""
  while True:
    turn, speed, rise = chance.uniform(0.0, 2.0 * math.pi), chance.uniform(0.5, 1.7), chance.uniform(1.6, 3.4)
    far = speed * 2.0 * rise / 9.8
    x, y = place[0] + (0.35 + far) * math.cos(turn), place[1] + 0.3 * math.sin(turn) + far * math.sin(turn)
    if all(math.hypot(x - other[0], y - other[1]) > other[2] for other in clear):
      return turn, speed, rise


def chips(scene, ones, painted, impactData, chance):
  chipData, frame, place = impactData["chips"], impactData["frame"], impactData["at"]
  paint = effectPaint(scene, "chip", chipData)
  for index in range(chipData["count"]):
    mesh = drawnShapes.chipMesh(f"picture.chip.{index}", paint, chance)
    chip = bpy.data.objects.new(mesh.name, mesh)
    ones.objects.link(chip)
    painted.objects.link(chip)
    chip[inkLines.innerProperty] = 1.0
    size = chipData["size"] * (1.0 if index < 3 else chance.uniform(0.2, 0.8) ** 1.5)
    chip.scale = (size, size, size)
    turn, speed, rise = flightClearOf(chipData["clear"], place, chance)
    start = Vector((place[0] + 0.35 * math.cos(turn), place[1] + 0.3 * math.sin(turn), 0.02))
    flight = 2.0 * rise / 9.8
    # Whole turns about the level axes, so that each lands lying on its flat side.
    level = 2.0 * math.pi / flight
    spin = Vector((level * chance.choice((-1, 0, 1)), level * chance.choice((-1, 1)), chance.uniform(-9, 9)))
    lying = -min(vertex.co.z for vertex in mesh.vertices) * size
    places, turns = [(frame - 1, Vector((start.x, start.y, -0.3)))], [(frame - 1, Vector((0.0, 0.0, 0.0)))]
    for step in range(int(flight * 24.0) + 2):
      time = min(step / 24.0, flight)
      places.append((frame + step, start + Vector((math.cos(turn) * speed * time, math.sin(turn) * speed * time, rise * time - 4.9 * time * time - 0.02 + lying))))
      turns.append((frame + step, spin * time))
    lightStates.keyed(chip, "location", places)
    lightStates.keyed(chip, "rotation_euler", turns)


def dust(scene, ones, painted, impactData, chance):
  """Each cloud is a row of drawings, a new one every second frame."""
  dustData = impactData["dust"]
  paint = effectPaint(scene, "dust", dustData)
  for number, cloud in enumerate(dustData["clouds"]):
    shape = [chance.random() for _ in range(6)]
    first, last = impactData["frame"] + cloud["later"], impactData["until"]
    way = -1.0 if cloud["toLeft"] else 1.0
    for frame in range(first, last, 2):
      life = (frame - first + 1) / (last - first)
      mesh = drawnShapes.dustDrawing(f"picture.dust.{number}.{frame}", paint, life, shape)
      drawing = bpy.data.objects.new(mesh.name, mesh)
      ones.objects.link(drawing)
      painted.objects.link(drawing)
      drawing[inkLines.innerProperty] = 0.0
      drawing.visible_shadow = False
      drawing.scale = (way * cloud["size"], 1.0, cloud["size"])
      drawing.location = (cloud["at"][0] + way * 0.45 * life, cloud["at"][1], 0.0)
      for hidden, when in ((True, frame - 1), (False, frame), (True, frame + 2)):
        drawing.hide_render = hidden
        drawing.keyframe_insert("hide_render", frame=when)


def lineOfLight(scene, ones, control, lineData):
  """A tall slit of white light with torn edges that opens to a width and closes again, and lights the room from where it stands. What passes through it is gone."""
  height, width = lineData["height"], lineData["width"]
  half = 2.0 * width
  mesh = bpy.data.meshes.new(lineName)
  mesh.from_pydata([(-half, 0.0, 0.0), (half, 0.0, 0.0), (half, 0.0, height), (-half, 0.0, height)], [], [(0, 1, 2, 3)])
  layer = mesh.uv_layers.new(name="UVMap")
  for loop in mesh.loops:
    corner = mesh.vertices[loop.vertex_index].co
    layer.data[loop.index].uv = (corner.x, corner.z)
  material = roomPaints.tornLight(lineName, lineData["colour"], lineData["brightness"], width, height)
  mesh.materials.append(material)
  line = bpy.data.objects.new(lineName, mesh)
  ones.objects.link(line)
  line.location = (lineData["at"][0], lineData["at"][1], 0.0)
  line.rotation_euler.z = math.radians(lineData["heading"])
  line.visible_shadow = False
  line["edge"] = 0.75 * width
  variables = {"line": (control, '["line"]')}
  drive(material.node_tree, 'nodes["open"].outputs[0].default_value', "line", variables)
  floor = bpy.data.materials["room.flagstoneOf.floor"].node_tree
  floor.nodes["lineX"].outputs[0].default_value = lineData["at"][0]
  floor.nodes["lineY"].outputs[0].default_value = lineData["at"][1]
  drive(floor, 'nodes["lineOpen"].outputs[0].default_value', f"line * {width}", variables)
  data = bpy.data.lights.new(f"{lineName}.light", "POINT")
  data.color = linearFromHex(lineData["colour"])
  data.shadow_soft_size = 0.02
  data.use_shadow_jitter = False
  drive(data, "energy", f"{rooms.reachPower(lineData['reach'])} * line", variables)
  light = bpy.data.objects.new(f"{lineName}.light", data)
  ones.objects.link(light)
  light.parent = line
  light.location = (0.0, -0.12, height * 0.55)
  light.light_linking.receiver_collection = bpy.data.collections["room"]
  lightStates.keyed(control, '["line"]', lineData["keys"])
