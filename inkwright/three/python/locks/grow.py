import bpy
from mathutils import Matrix
from common import paints
from locks import drawnViews, guides, smallHead, styles
from locks.lockMesh import LockMesh
from locks.scalp import Scalp

headBone = "head"
headHeight = 3.0
swingSettings = ("looseLength", "frequency", "damping", "sag", "drag")


def grow(rig, personHair):
  """Builds <who>.hair on the rig's head from the person's hair data: a raised cap over the scalp and one solid two-toned lock per guide; the head's roundness, not each lock, decides where its light ends."""
  who = rig.name.removesuffix(".rig")
  hairData = styles.hairOf(personHair)
  if headBone not in rig.data.bones:
    raise ValueError(f"{rig.name} has no bone {headBone}")
  scalp = Scalp(rig)
  lockMesh = LockMesh()
  lockMesh.addCap(scalp, hairData["cap"])
  drawnLocks = guides.locksOf(hairData, scalp)
  for guide in drawnLocks:
    lockMesh.addLock(guide)
  removeHair(who)
  mesh = bpy.data.meshes.new(f"{who}.hair")
  mesh.from_pydata(lockMesh.points, [], lockMesh.polygons)
  paintNames = list(hairData["paints"])
  for paintName in paintNames:
    paint = hairData["paints"][paintName]
    mesh.materials.append(paints.paintMaterial(who, paintName, paint["lit"], paint["shade"]))
  mesh.polygons.foreach_set("material_index", [paintNames.index(paintName) for paintName in lockMesh.polygonPaints])
  mesh.shade_smooth()
  mesh.normals_split_custom_set_from_vertices([(point - scalp.centre).normalized() for point in lockMesh.points])
  mesh.attributes.new(smallHead.paintAttribute, "FLOAT", "FACE").data.foreach_set("value", [0.0 if name is None else paintNames.index(name) + 1.0 for name in lockMesh.smallPaints])
  for index, name in enumerate((drawnViews.fromAttribute, drawnViews.toAttribute)):
    mesh.attributes.new(name, "FLOAT", "FACE").data.foreach_set("value", [view[index] for view in lockMesh.views])
  mesh.attributes.new("partShift", "FLOAT", "FACE").data.foreach_set("value", lockMesh.partShifts)
  mesh.attributes.new("freestyle_edge", "BOOLEAN", "EDGE").data.foreach_set("value", [tuple(sorted(edge.vertices)) in lockMesh.strokes for edge in mesh.edges])
  mesh.attributes.new("shadeBias", "FLOAT", "POINT").data.foreach_set("value", lockMesh.biases)
  mesh.attributes.new("lock", "INT", "POINT").data.foreach_set("value", lockMesh.locks)
  mesh.attributes.new("lockNode", "INT", "POINT").data.foreach_set("value", lockMesh.nodes)
  mesh.update()
  hair = bpy.data.objects.new(f"{who}.hair", mesh)
  hair["swing"] = {name: float(hairData["swing"][name]) for name in swingSettings}
  groups = sorted({guide.group for guide in drawnLocks})
  hair["groups"] = [groups.index(guide.group) for guide in drawnLocks]
  hair["ink"] = "outline"
  hair.visible_shadow = False
  drawnViews.choose(hair, scalp.centre)
  smallHead.simplify(hair, scalp.centre, headHeight * scalp.radius, paintNames)
  for collection in rig.users_collection:
    collection.objects.link(hair)
  bone = rig.data.bones[headBone]
  hair.parent = rig
  hair.parent_type = "BONE"
  hair.parent_bone = headBone
  hair.matrix_parent_inverse = (bone.matrix_local @ Matrix.Translation((0.0, bone.length, 0.0))).inverted()
  return hair


def removeHair(who):
  hair = bpy.data.objects.get(f"{who}.hair")
  if hair is not None:
    mesh = hair.data
    bpy.data.objects.remove(hair)
    bpy.data.meshes.remove(mesh)
