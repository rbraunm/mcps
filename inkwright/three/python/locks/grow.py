import bpy
from mathutils import Matrix
from common import paints
from locks import detail, guides, styles
from locks.lockMesh import LockMesh
from locks.scalp import Scalp

headBone = "head"
headHeight = 3.0
swingSettings = ("looseLength", "frequency", "damping", "sag", "drag")


def grow(rig, personHair):
  """Builds <who>.hair on the rig's head from the person's hair data: a raised cap over the scalp and one solid two-toned lock per guide."""
  who = rig.name.removesuffix(".rig")
  hairData = styles.hairOf(personHair)
  if headBone not in rig.data.bones:
    raise ValueError(f"{rig.name} has no bone {headBone}")
  scalp = Scalp(rig)
  lockMesh = LockMesh()
  lockMesh.addCap(scalp, hairData["cap"])
  for lockIndex, specification in enumerate(guides.lockSpecifications(hairData)):
    lockMesh.addLock(lockIndex, guides.Guide(specification, scalp, hairData["cap"]["lift"]))
  lockMesh.addCuts(hairData["cuts"], scalp, hairData["cap"]["lift"])
  removeHair(who)
  mesh = bpy.data.meshes.new(f"{who}.hair")
  mesh.from_pydata(lockMesh.points, [], lockMesh.polygons)
  paintNames = list(hairData["paints"])
  for paintName in paintNames:
    paint = hairData["paints"][paintName]
    mesh.materials.append(paints.paintMaterial(who, paintName, paint["lit"], paint["shade"]))
  mesh.polygons.foreach_set("material_index", [paintNames.index(paintName) for paintName in lockMesh.polygonPaints])
  mesh.shade_smooth()
  mesh.attributes.new("shadeBias", "FLOAT", "POINT").data.foreach_set("value", lockMesh.biases)
  mesh.attributes.new("lock", "INT", "POINT").data.foreach_set("value", lockMesh.locks)
  mesh.attributes.new("lockNode", "INT", "POINT").data.foreach_set("value", lockMesh.nodes)
  mesh.attributes.new("drawn", "BOOLEAN", "POINT").data.foreach_set("value", lockMesh.drawn)
  mesh.attributes.new(detail.detailAttribute, "FLOAT", "POINT").data.foreach_set("value", lockMesh.details)
  mesh.update()
  hair = bpy.data.objects.new(f"{who}.hair", mesh)
  hair["swing"] = {name: float(hairData["swing"][name]) for name in swingSettings}
  hair["ink"] = "outline"
  detail.fade(hair, scalp.centre, headHeight * scalp.radius)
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
