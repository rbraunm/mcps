import bpy
from . import changes, condition, drawnFace, eyes, faceControls, ink, makehuman, marks, meshData, mouthParts, person, planes, shading, shaping
from .figure import Figure
from .skinDecal import Skin
from .topology import Topology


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
  groups = meshData.readGroups(body)
  topology = Topology(polygons, groups["body"], baseCoordinates)
  shared = drawnFace.SharedHead(baseCoordinates, groups, polygons, topology)
  shape = shaping.shapeOf(who, shared)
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
  figure = Figure(who, rig, body, shape, topology, shared, None, [])
  figure.bodySlot("skin")
  changes.apply(who, rig, body)
  figure.skin = Skin(figure.coordinates(), topology.polygons)
  eyesObject = eyes.build(figure)
  drawn = drawnFace.DrawnHead(shared, who.drawing)
  ink.build(figure, drawn)
  mouthParts.build(figure)
  shading.smoothNormals(figure)
  planes.build(figure, drawn)
  marks.build(figure)
  faceControls.build(figure, eyesObject)
  condition.build(figure)
  makehuman.keepTargets()
  return rig
