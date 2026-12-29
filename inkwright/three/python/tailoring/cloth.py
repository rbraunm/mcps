import bpy
from . import bodyForm
from . import garments

floorHalfWidth = 30.0


def collidersOf(rig):
  """The collection of the things a person's cloth collides with."""
  name = f"tailoring.colliders.{bodyForm.personName(rig)}"
  collection = bpy.data.collections.get(name)
  if collection is None:
    collection = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(collection)
  return collection


def collide(item, settings):
  item.modifiers.new("Collision", "COLLISION")
  item.collision.thickness_outer = settings["thickness"]
  item.collision.thickness_inner = settings["thickness"]
  item.collision.cloth_friction = settings["friction"]
  item.collision.damping = settings["damping"]
  item.collision.use_normal = settings["pushOutward"]
  item.hide_render = True
  item.display_type = "WIRE"


def bodyCollider(form, rig, settings):
  """The body's visible surface as the thing cloth collides with, moved by the body's own weights, and the ground under
  it. The hands are left out: a hanging hand would catch in a skirt and lift it."""
  polygons = [polygon for polygon in form.polygons if not any(form.parts[index] in ("hand.L", "hand.R") for index in polygon)]
  used = sorted({index for polygon in polygons for index in polygon})
  place = {index: position for position, index in enumerate(used)}
  item = garments.garmentObject(rig, "collider", [form.points[index] for index in used], [[place[index] for index in polygon] for polygon in polygons], True)
  garments.skin(item, rig, [form.weights[index] for index in used])
  collide(item, settings)
  collection = collidersOf(rig)
  collection.objects.link(item)
  collection.objects.link(floor(rig, settings))
  return item


def floorName(rig):
  return f"{bodyForm.personName(rig)}.floor"


def floor(rig, settings):
  """The ground a person's cloth lands on: an unseen plane at height 0 of the world, one per person."""
  name = floorName(rig)
  mesh = bpy.data.meshes.new(name)
  corners = [(-floorHalfWidth, -floorHalfWidth, 0), (floorHalfWidth, -floorHalfWidth, 0), (floorHalfWidth, floorHalfWidth, 0), (-floorHalfWidth, floorHalfWidth, 0)]
  mesh.from_pydata(corners, [], [(0, 1, 2, 3)])
  item = bpy.data.objects.new(name, mesh)
  item[garments.madeHere] = True
  rig.users_collection[0].objects.link(item)
  collide(item, settings)
  return item


def clothe(garment, shownItems, settings, colliders):
  """Makes a garment cloth, and gives the meshes that show it the places their finished frames play back from."""
  garment["cloth"] = settings
  garment["colliders"] = colliders
  garment["shown"] = shownItems[0]
  for item in shownItems:
    cache = item.modifiers.new("Cache", "MESH_CACHE")
    cache.cache_format = "PC2"
    cache.deform_mode = "OVERWRITE"
    cache.interpolation = "NONE"
    cache.time_mode = "FRAME"
    cache.play_mode = "SCENE"
    cache.show_viewport = False
    cache.show_render = False


def startCloth(garment):
  """A fresh cloth modifier, straight after the armature: the cut shape is the cloth at rest, the pin group holds it."""
  settings = garment["cloth"].to_dict()
  colliders = garment["colliders"]
  modifier = garment.modifiers.new("Cloth", "CLOTH")
  garment.modifiers.move(len(garment.modifiers) - 1, garment.modifiers.find("Armature") + 1)
  cloth = modifier.settings
  cloth.quality = settings["quality"]
  cloth.mass = settings["mass"]
  cloth.air_damping = settings["airDamping"]
  cloth.effector_weights.gravity = settings["weight"]
  cloth.bending_model = "ANGULAR"
  cloth.tension_stiffness = settings["tension"]
  cloth.compression_stiffness = settings["compression"]
  cloth.shear_stiffness = settings["shear"]
  cloth.bending_stiffness = settings["bending"]
  cloth.tension_damping = settings["damping"]
  cloth.compression_damping = settings["damping"]
  cloth.shear_damping = settings["damping"]
  cloth.bending_damping = settings["bendingDamping"]
  cloth.vertex_group_mass = "pin"
  cloth.pin_stiffness = settings["pinStiffness"]
  cloth.rest_shape_key = garment.data.shape_keys.key_blocks["cut"]
  collision = modifier.collision_settings
  collision.use_collision = True
  collision.collection = colliders
  collision.distance_min = settings["distance"]
  collision.collision_quality = settings["collisionQuality"]
  collision.friction = settings["friction"]
  collision.use_self_collision = settings["selfCollision"]
  collision.self_distance_min = settings["selfDistance"]
  collision.self_friction = settings["friction"]
  return modifier


def clothGarments(rig):
  return [item for item in bpy.data.objects if item.parent == rig and item.get(garments.madeHere) and "cloth" in item]
