import numpy
import bpy
from . import brows, changes, eyes, lines, makehuman, meshData, person, shading, sliders
from .figure import Figure
from .skinDecal import Skin
from .topology import Topology
from .shape import Shape, scaleUniform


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
  shape.apply(eyes.lidsOffBalls(shape))
  heights = shape.coordinates[groups["body"], 2]
  shape.apply(scaleUniform(who.base["height"] / (heights.max() - heights.min())))
  shape.apply(sliders.moved(numpy.ones(len(coordinates)), (0.0, 0.0, -shape.coordinates[groups["body"], 2].min())))
  return shape


def build(personData):
  """Builds the person the data describes into the open scene and returns its rig."""
  who = person.resolve(personData)
  for name in (f"{who.name}.rig", f"{who.name}.body"):
    if name in bpy.data.objects:
      raise ValueError(f"the scene already has {name}")
  body = makehuman.createBody()
  mesh = body.data
  baseCoordinates = meshData.readCoordinates(mesh)
  polygons = meshData.readPolygons(mesh)
  shape = shapeOf(who, baseCoordinates, meshData.readGroups(body), polygons)
  topology = Topology(polygons, shape.groups["body"], baseCoordinates)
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
  figure = Figure(who, rig, body, shape, topology, Skin(shape.coordinates, topology.polygons), [])
  figure.bodySlot("skin")
  changes.apply(who, rig, body)
  eyes.build(figure)
  eyes.lidLines(figure)
  brows.build(figure)
  lines.mouth(figure)
  shading.smoothNormals(figure)
  shading.shadowShapes(figure)
  return rig
