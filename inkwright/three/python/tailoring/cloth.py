import bpy
from . import bodyForm
from . import garments

floorName = "tailoring.floor"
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
  item.collision.use_normal = settings.get("useNormal", False)
  item.collision.use_culling = settings.get("useCulling", False)
  item.hide_render = True
  item.display_type = "WIRE"


def bodyCollider(form, rig, settings):
  """The body's visible surface as the thing cloth collides with, moved by the body's own weights."""
  used = sorted({index for polygon in form.polygons for index in polygon})
  place = {index: position for position, index in enumerate(used)}
  item = garments.garmentObject(rig, "collider", [form.points[index] for index in used], [[place[index] for index in polygon] for polygon in form.polygons], True)
  garments.skin(item, rig, [form.weights[index] for index in used])
  collide(item, settings)
  collection = collidersOf(rig)
  collection.objects.link(item)
  ground = floor(settings)
  if ground.name not in collection.objects:
    collection.objects.link(ground)
  return item


def floor(settings):
  """The ground everybody's cloth lands on: one unseen plane at height 0."""
  item = bpy.data.objects.get(floorName)
  if item is None:
    mesh = bpy.data.meshes.new(floorName)
    corners = [(-floorHalfWidth, -floorHalfWidth, 0), (floorHalfWidth, -floorHalfWidth, 0), (floorHalfWidth, floorHalfWidth, 0), (-floorHalfWidth, floorHalfWidth, 0)]
    mesh.from_pydata(corners, [], [(0, 1, 2, 3)])
    item = bpy.data.objects.new(floorName, mesh)
    bpy.context.scene.collection.objects.link(item)
    collide(item, settings)
  return item


def clothe(garment, settings, colliders):
  """Gives a garment what it needs to be cloth: the settings, and the place its simulated frames play back from."""
  garment["cloth"] = settings
  garment["colliders"] = colliders
  cache = garment.modifiers.new("Cache", "MESH_CACHE")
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
