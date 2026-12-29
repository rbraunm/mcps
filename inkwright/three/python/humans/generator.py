import numpy
import bpy
from . import changes, makehuman, meshData, person, skin, sliders
from .shape import Shape, displace, scaleUniform


def shapeOf(who, baseCoordinates, groups, polygons):
  """The base mesh's coordinates shaped into the person: build, MakeHuman targets, sliders, height, feet on the ground."""
  coordinates = baseCoordinates.copy()
  makehuman.addTargets(coordinates, makehuman.macroTargets(who.base, who.race))
  makehuman.addTargets(coordinates, who.targets)
  shape = Shape(coordinates, groups, polygons)
  for name, slider in sliders.registry.items():
    value = who.sliders.get(name, 0.0)
    if value != 0.0:
      shape.apply(slider(shape, value))
  heights = shape.coordinates[groups["body"], 2]
  shape.apply(scaleUniform(who.base["height"] / (heights.max() - heights.min())))
  everywhere = numpy.ones(len(coordinates))
  shape.apply(displace(everywhere, (0.0, 0.0, -shape.coordinates[groups["body"], 2].min())))
  return shape


def build(personData):
  """Builds the person the data describes into the open scene and returns its rig."""
  who = person.resolve(personData)
  for name in (f"{who.name}.rig", f"{who.name}.body"):
    if name in bpy.data.objects:
      raise ValueError(f"the scene already has {name}")
  body = makehuman.createBody()
  mesh = body.data
  shape = shapeOf(who, meshData.readCoordinates(mesh), meshData.readGroups(body), meshData.readPolygons(mesh))
  meshData.writeCoordinates(mesh, shape.coordinates)
  rig = makehuman.addRig(body)
  rig.name = rig.data.name = f"{who.name}.rig"
  body.name = mesh.name = f"{who.name}.body"
  collection = bpy.data.collections.new(f"person.{who.name}")
  bpy.context.scene.collection.children.link(collection)
  for part in (rig, body):
    for other in list(part.users_collection):
      other.objects.unlink(part)
    collection.objects.link(part)
  skin.paint(who, body)
  changes.apply(who, rig, body)
  return rig
