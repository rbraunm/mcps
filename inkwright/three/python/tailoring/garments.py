import bmesh
import bpy
import numpy
from mathutils import Vector
from common import paints
from . import bodyForm

madeHere = "tailoring"
hiddenSkin = "tailoring.hidden"
drawnProperty = "drawnNormals"


def undress(rig):
  """Removes everything an earlier dressing put on a person."""
  who = bodyForm.personName(rig)
  for item in list(bpy.data.objects):
    if item.get(madeHere) and (item.parent == rig or item.name == f"{who}.floor"):
      mesh = item.data
      bpy.data.objects.remove(item)
      if mesh.users == 0:
        bpy.data.meshes.remove(mesh)
  body = bodyForm.bodyOf(rig)
  modifier = body.modifiers.get(hiddenSkin)
  if modifier:
    body.modifiers.remove(modifier)
  group = body.vertex_groups.get(hiddenSkin)
  if group:
    body.vertex_groups.remove(group)


def garmentObject(rig, garmentName, points, faces, smooth):
  """A new mesh object <who>.<garment name> under the rig, in the rig's space, its faces turned outward."""
  name = f"{bodyForm.personName(rig)}.{garmentName}"
  if name in bpy.data.objects:
    raise ValueError(f"{name} exists already")
  mesh = bpy.data.meshes.new(name)
  mesh.from_pydata([tuple(point) for point in points], [], [tuple(face) for face in faces])
  work = bmesh.new()
  work.from_mesh(mesh)
  bmesh.ops.recalc_face_normals(work, faces=work.faces)
  middle = sum((vertex.co for vertex in work.verts), Vector()) / len(work.verts)
  if sum((face.calc_center_median() - middle).dot(face.normal) * face.calc_area() for face in work.faces) < 0:
    bmesh.ops.reverse_faces(work, faces=work.faces)
  work.to_mesh(mesh)
  work.free()
  for polygon in mesh.polygons:
    polygon.use_smooth = smooth
  garment = bpy.data.objects.new(name, mesh)
  garment[madeHere] = True
  garment.parent = rig
  rig.users_collection[0].objects.link(garment)
  return garment


def garmentNamed(rig, garmentName):
  name = f"{bodyForm.personName(rig)}.{garmentName}"
  garment = bpy.data.objects.get(name)
  if garment is None:
    raise LookupError(f"{name} is not worn yet; a thing worn over it comes after it in the costume")
  return garment


def trunkReach(form):
  """How far from the middle a garment at rest is still on the trunk and not on an arm."""
  return form.joint("upperarm01.L")[0].x + 0.02


def belowKnee(weights, share):
  """A share of what goes with the thigh handed to the shin, so that what is on the lower leg does not bend at the knee."""
  moved = {}
  for name, weight in weights.items():
    stem, dot, side = name.partition(".")
    given = share * weight if stem.startswith("upperleg") else 0.0
    if weight > given:
      moved[name] = moved.get(name, 0) + weight - given
    if given:
      moved[f"lowerleg01.{side}"] = moved.get(f"lowerleg01.{side}", 0) + given
  return moved


def weightRows(names, table):
  """A weight table as the four strongest bones per vertex."""
  rows = []
  for values in table:
    strongest = numpy.argsort(-values)[:4]
    kept = values[strongest].sum()
    rows.append({names[column]: values[column] / kept for column in strongest if values[column] > 1e-4})
  return rows


def skin(garment, rig, weightsPerVertex):
  """Bone weights per vertex and the armature modifier that moves them."""
  groups = {}
  for index, weights in enumerate(weightsPerVertex):
    for boneName, weight in weights.items():
      if boneName not in groups:
        groups[boneName] = garment.vertex_groups.new(name=boneName)
      groups[boneName].add([index], weight, "REPLACE")
  modifier = garment.modifiers.new("Armature", "ARMATURE")
  modifier.object = rig
  return modifier


def paintOf(rig, paintColors, paintName):
  """The material of one of a costume's paints. A paint that is drawn is lit or black by whole grounds of its garment."""
  colors = paintColors[paintName]
  material = paints.paintMaterial(bodyForm.personName(rig), paintName, colors["lit"], colors["shade"])
  if colors.get("drawn"):
    material[drawnProperty] = 1
  return material


def paintFaces(garment, rig, paintColors, paintPerFace):
  """Gives each face the paint it names; paintColors maps a paint's name to its lit and shade colours."""
  slots = {}
  for polygon, paintName in zip(garment.data.polygons, paintPerFace, strict=True):
    if paintName not in slots:
      garment.data.materials.append(paintOf(rig, paintColors, paintName))
      slots[paintName] = len(slots)
    polygon.material_index = slots[paintName]


def leanToLight(garment, lean):
  """Turns a whole garment toward the light (above 0) or from it, for cloth that is drawn lighter or darker than it stands."""
  bias = garment.data.attributes.new("shadeBias", "FLOAT", "POINT")
  bias.data.foreach_set("value", [lean] * len(garment.data.vertices))


def inkEdges(garment, vertexPairs):
  """Marks the edges between the given vertex pairs as lines to draw."""
  wanted = {frozenset(pair) for pair in vertexPairs}
  marks = garment.data.attributes.get("freestyle_edge") or garment.data.attributes.new("freestyle_edge", "BOOLEAN", "EDGE")
  for edge in garment.data.edges:
    if frozenset(edge.vertices) in wanted:
      marks.data[edge.index].value = True
      wanted.discard(frozenset(edge.vertices))
  if wanted:
    raise ValueError(f"{garment.name}: {len(wanted)} inked edges are not edges of the mesh")


def liningSlot(garment, rig, paintColors, paintName):
  """Adds the paint of a garment's inside as its last material slot."""
  garment.data.materials.append(paintOf(rig, paintColors, paintName))
  return len(garment.data.materials) - 1


def thicken(garment, thickness, lining=0):
  """Gives cloth its thickness, inward; lining is the material slot of the inside, 0 for the outside's own paints."""
  modifier = garment.modifiers.new("Thickness", "SOLIDIFY")
  modifier.thickness = thickness
  modifier.offset = -1
  modifier.use_rim = True
  modifier.material_offset = lining
  return modifier


def hideSkin(rig, hiddenVertices):
  """Hides the body's skin where close clothes cover it."""
  body = bodyForm.bodyOf(rig)
  group = body.vertex_groups.new(name=hiddenSkin)
  group.add(sorted(hiddenVertices), 1.0, "REPLACE")
  modifier = body.modifiers.new(hiddenSkin, "MASK")
  modifier.vertex_group = hiddenSkin
  modifier.invert_vertex_group = True
