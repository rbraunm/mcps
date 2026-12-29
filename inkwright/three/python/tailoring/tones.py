import bpy
import numpy
from . import drawing

deadBand = 0.12
decided = 9.0


def drawnGarments(rig):
  return [item for item in bpy.data.objects if item.parent == rig and "grounds" in item]


def groundDirections(garment, depsgraph):
  """The present direction of every ground of a garment, in the world."""
  mesh = garment.evaluated_get(depsgraph).data
  directions = numpy.zeros((garment["grounds"], 3))
  for slot in range(drawing.slotCount):
    grounds = numpy.empty(len(mesh.polygons), dtype=numpy.int32)
    normals = numpy.empty(len(mesh.polygons) * 3, dtype=numpy.float32)
    mesh.attributes[f"ground{slot}"].data.foreach_get("value", grounds)
    mesh.attributes[f"drawnNormal{slot}"].data.foreach_get("vector", normals)
    found, first = numpy.unique(grounds, return_index=True)
    for ground, face in zip(found, first):
      if ground >= 0:
        directions[ground] = normals.reshape(-1, 3)[face]
  return directions @ numpy.array(garment.matrix_world.to_3x3().normalized()).T


def settleTones(rig, firstFrame, lastFrame, lightAt):
  """Decides for every frame which grounds of a person's drawn garments are lit, once the clothes are simulated and the
  light is known. lightAt(frame) gives the direction to the light in the world, the cut below which a ground is black
  and a name for the shot. A ground changes only when the light has passed the cut by the dead band; a new shot starts
  afresh. Returns how often a ground changed, and how often it would have without the band."""
  scene = bpy.context.scene
  before = scene.frame_current
  clothes = drawnGarments(rig)
  # What another modifier joins to a garment later would turn its values per face into values per vertex.
  later = [modifier for garment in clothes for modifier in list(garment.modifiers)[garment.modifiers.find("Grounds") + 1:] if modifier.show_viewport]
  for modifier in later:
    modifier.show_viewport = False
  for garment in clothes:
    drawing.writeTones(garment, firstFrame, numpy.zeros((1, garment["grounds"])))
  rows = {garment.name: [] for garment in clothes}
  bare = {}
  shotBefore = None
  changes = 0
  bareChanges = 0
  for frame in range(firstFrame, lastFrame + 1):
    scene.frame_set(frame)
    toward, cut, shot = lightAt(frame)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for garment in clothes:
      above = groundDirections(garment, depsgraph) @ numpy.array(toward) - cut
      lit = above > 0
      if shot == shotBefore:
        last = rows[garment.name][-1] > 0
        settled = numpy.where(numpy.abs(above) > deadBand, lit, last)
        changes += int((settled != last).sum())
        bareChanges += int((lit != bare[garment.name]).sum())
      else:
        settled = lit
      bare[garment.name] = lit
      rows[garment.name].append(numpy.where(settled, decided, -decided))
    shotBefore = shot
  for garment in clothes:
    drawing.writeTones(garment, firstFrame, numpy.array(rows[garment.name]))
  for modifier in later:
    modifier.show_viewport = True
  scene.frame_set(before)
  return changes, bareChanges
