import bpy
from . import brows, changes, condition, eyes, faceControls, lines, makehuman, marks, meshData, mouthParts, person, shading, shaping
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
  shape = shaping.shapeOf(who, baseCoordinates, meshData.readGroups(body), polygons)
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
  figure = Figure(who, rig, body, shape, topology, None, [])
  figure.bodySlot("skin")
  changes.apply(who, rig, body)
  figure.skin = Skin(figure.coordinates(), topology.polygons)
  eyesObject = eyes.build(figure)
  eyes.lidLines(figure)
  brows.build(figure)
  lines.mouth(figure)
  lines.creases(figure)
  mouthParts.build(figure)
  shading.smoothNormals(figure)
  shading.shadowShapes(figure)
  marks.build(figure)
  faceControls.build(figure, eyesObject)
  condition.build(figure, baseCoordinates)
  return rig
