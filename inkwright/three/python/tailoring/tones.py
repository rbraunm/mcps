import bpy
import numpy
from . import drawing

deadBand = 0.12
decided = 9.0
leastQuarter = 0.4
leastDrawn = 0.1
facingBand = 0.08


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


def towardCamera(rig, camera):
  if camera.data.type == "ORTHO":
    return numpy.array(camera.matrix_world.to_3x3().normalized().col[2])
  return numpy.array((camera.matrix_world.translation - rig.matrix_world @ rig.pose.bones["root"].head).normalized())


def foremost(facing, limbs, last):
  """For every ground the quarter of its limb that is turned most to the camera; the last one holds until another is
  clearly ahead of it. A ground that is no quarter has itself."""
  chosen = numpy.arange(len(limbs))
  for limb in set(limbs[limbs >= 0].tolist()):
    own = numpy.nonzero(limbs == limb)[0]
    best = own[facing[own].argmax()]
    if last is not None and facing[best] < facing[last[own[0]]] + facingBand:
      best = last[own[0]]
    chosen[own] = best
  return chosen


def edgeless(lit, turned, limbs, front):
  """The tones without the strips a drawing never has along an outline: a quarter of a limb that is turned so far away
  that only its rim shows takes the tone of the foremost quarter, and a drawn ground turned away does not darken."""
  return numpy.where(turned, numpy.where(limbs < 0, True, lit[front]), lit)


def settleTones(rig, firstFrame, lastFrame, lightAt):
  """Decides for every frame which grounds of a person's drawn garments are lit, once the clothes are simulated and the
  light is known. lightAt(frame) sets the scene's camera for the frame and gives the direction to the light in the
  world, the cut below which a ground is black and a name for the shot. A ground changes only when the light has passed
  the cut by the dead band; a new shot starts afresh. Returns how often a ground that faces the camera changed, and how
  often it would have by the light alone."""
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
  states = {}
  shotBefore = None
  changes = 0
  bareChanges = 0
  for frame in range(firstFrame, lastFrame + 1):
    scene.frame_set(frame)
    toward, cut, shot = lightAt(frame)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    view = towardCamera(rig, scene.camera.evaluated_get(depsgraph))
    for garment in clothes:
      directions = groundDirections(garment, depsgraph)
      limbs = numpy.array(garment["limbs"])
      above = directions @ numpy.array(toward) - cut
      facing = directions @ view
      beyond = numpy.where(limbs < 0, leastDrawn, leastQuarter) - facing
      bare, lit, turned, front = above > 0, above > 0, beyond > 0, None
      if shot == shotBefore:
        bareLast, litLast, turnedLast, front = states[garment.name]
        lit = numpy.where(numpy.abs(above) > deadBand, lit, litLast)
        turned = numpy.where(numpy.abs(beyond) > facingBand, turned, turnedLast)
        bareChanges += int(((bare != bareLast) & (facing > 0)).sum())
      front = foremost(facing, limbs, front)
      states[garment.name] = bare, lit, turned, front
      tones = numpy.where(edgeless(lit, turned, limbs, front), decided, -decided)
      if shot == shotBefore:
        changes += int(((tones != rows[garment.name][-1]) & (facing > 0)).sum())
      rows[garment.name].append(tones)
    shotBefore = shot
  for garment in clothes:
    drawing.writeTones(garment, firstFrame, numpy.array(rows[garment.name]))
  for modifier in later:
    modifier.show_viewport = True
  scene.frame_set(before)
  return changes, bareChanges
