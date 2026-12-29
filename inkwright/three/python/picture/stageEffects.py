import math
import random
import bmesh
import bpy
from mathutils import Vector, noise
from common.paints import linearFromHex, paintMaterial
from . import celLook, inkLines, lightStates, roomPaints, rooms
from .nodeGraphs import drive, requiredCollection

flarePrefix = "picture.flare."
lineName = "picture.lineOfLight"
dustPrefix = "picture.dust."
dustPart = 0.99
ownPrefixes = (flarePrefix, lineName, dustPrefix)


def effects(scene, effectsData):
  """Builds the scene's effects from their data, all moving on every frame: the white light held in a hand, stars of light, stone cracking with dust, a line of light opening in the air, a gust."""
  ones = lightStates.ones(scene)
  control = lightStates.control(scene)
  for item in [item for item in bpy.data.objects if item.name.startswith(ownPrefixes)]:
    bpy.data.objects.remove(item)
  heldLight(scene, ones, control, effectsData["whiteLight"])
  for name, starData in effectsData["stars"].items():
    star = starObject(scene, ones, name, starData)
    if "keys" in starData:
      lightStates.keyed(star, '["amount"]', starData["keys"])
    else:
      drive(star, '["amount"]', "whiteLight", {"whiteLight": (control, '["whiteLight"]')})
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


def starObject(scene, ones, name, starData):
  star = bpy.data.objects.new(f"{flarePrefix}{name}", None)
  ones.objects.link(star)
  star["amount"] = 0.0
  star["size"] = float(starData["size"])
  star["hidden"] = bool(starData["hidden"])
  onBone(scene, star, starData)
  return star


def heldLight(scene, ones, control, lightData):
  """Puts the room's white light and its star in the hand that holds it."""
  light = scene.objects[rooms.whiteLightName]
  onBone(scene, light, lightData)
  star = starObject(scene, ones, "hand", lightData)
  drive(star, '["amount"]', "whiteLight", {"whiteLight": (control, '["whiteLight"]')})


def impact(scene, ones, control, impactData):
  """The floor cracks round a point on a frame, and puffs of dust burst out, rise and thin away."""
  frame, until = impactData["frame"], impactData["until"]
  tree = bpy.data.materials["room.flagstone"].node_tree
  tree.nodes["crackX"].outputs[0].default_value = impactData["at"][0]
  tree.nodes["crackY"].outputs[0].default_value = impactData["at"][1]
  drive(tree, 'nodes["crackRadius"].outputs[0].default_value', f"crack * {impactData['radius']}", {"crack": (control, '["crack"]')})
  lightStates.keyed(control, '["crack"]', [(frame - 1, 0.0), (frame, 0.45), (frame + 3, 1.0)])
  dustData = impactData["dust"]
  paint = paintMaterial("room", "dust", dustData["lit"], dustData["shade"])
  paint["part"] = dustPart
  celLook.celMaterial(paint, celLook.lookData(scene), 0.0)
  painted = requiredCollection(rooms.paintedName)
  chance = random.Random(impactData["frame"])
  for index in range(dustData["puffs"]):
    puff = puffObject(f"{dustPrefix}{index}", paint, chance)
    ones.objects.link(puff)
    painted.objects.link(puff)
    puff[inkLines.innerProperty] = 0.0
    turn = chance.uniform(0.0, 2.0 * math.pi)
    start = frame + index % 3
    size = chance.uniform(0.6, 1.0) * dustData["size"]
    near = Vector((impactData["at"][0] + 0.3 * math.cos(turn), impactData["at"][1] + 0.3 * math.sin(turn), 0.08))
    far = Vector((impactData["at"][0] + chance.uniform(0.8, 1.25) * math.cos(turn), impactData["at"][1] + chance.uniform(0.8, 1.25) * math.sin(turn), chance.uniform(0.25, 0.6)))
    middle = start + (until - start) * 0.3
    lightStates.keyed(puff, "location", [(start, near), (middle, near.lerp(far, 0.7)), (until, far)])
    flat = Vector((1.0, 1.0, 0.72))
    lightStates.keyed(puff, "scale", [(start - 1, flat * 0.0), (start + 2, flat * size), (middle, flat * size * 0.85), (until, flat * 0.0)])


def puffObject(name, paint, chance):
  """A lumpy ball: a puff of dust as a drawn cloud shape."""
  mesh = bpy.data.meshes.new(name)
  shape = bmesh.new()
  bmesh.ops.create_icosphere(shape, subdivisions=3, radius=1.0)
  shift = Vector((chance.uniform(0.0, 50.0), chance.uniform(0.0, 50.0), chance.uniform(0.0, 50.0)))
  for vertex in shape.verts:
    vertex.co *= 1.0 + 0.35 * noise.noise(vertex.co * 1.6 + shift)
  for face in shape.faces:
    face.smooth = True
  shape.to_mesh(mesh)
  shape.free()
  mesh.materials.append(paint)
  return bpy.data.objects.new(name, mesh)


def lineOfLight(scene, ones, control, lineData):
  """A standing line of white light that opens to a width and closes again, and lights the room from where it stands."""
  height, width = lineData["height"], lineData["width"]
  mesh = bpy.data.meshes.new(lineName)
  mesh.from_pydata([(-0.5, 0.0, 0.0), (0.5, 0.0, 0.0), (0.5, 0.0, height), (-0.5, 0.0, height)], [], [(0, 1, 2, 3)])
  mesh.materials.append(roomPaints.glowing(lineName, lineData["colour"], lineData["brightness"]))
  line = bpy.data.objects.new(lineName, mesh)
  ones.objects.link(line)
  line.location = (lineData["at"][0], lineData["at"][1], 0.0)
  line.rotation_euler.z = math.radians(lineData["heading"])
  line.visible_shadow = False
  variables = {"line": (control, '["line"]')}
  drive(line, "scale", f"line * {width}", variables, index=0)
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
