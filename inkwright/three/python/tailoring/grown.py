import math
import bmesh
from mathutils import Vector
from . import bodyForm
import numpy
from . import drawing
from . import folds
from . import garments
from . import riders

sidedParts = ("arm", "hand", "leg", "foot")
limbs = {"arm": ("arm", "hand"), "hand": ("arm", "hand"), "leg": ("leg", "foot"), "foot": ("leg", "foot")}
levelParts = {"trunk", "neck", "head", "leg.L", "leg.R", "foot.L", "foot.R"}
skinMargin = 0.012


def partNames(parts):
  names = set()
  for part in parts:
    names.update((f"{part}.L", f"{part}.R") if part in sidedParts else (part,))
  return names


def cutPlanes(form, cuts):
  """Each cut as (point, normal toward what is cut away, the parts it applies to): a level cuts trunk and legs
  at a height, a limb cut goes across both arms or both legs."""
  planes = []
  for cut in cuts:
    if "level" in cut:
      keep = cut["keep"]
      if keep not in ("above", "below"):
        raise ValueError(f"a level cut keeps above or below, not {keep!r}")
      planes.append((form.along(cut["level"]), Vector((0, 0, 1 if keep == "below" else -1)), levelParts))
    elif "limb" in cut:
      keep = cut["keep"]
      if keep not in ("before", "beyond"):
        raise ValueError(f"a limb cut keeps before or beyond, not {keep!r}")
      stem, fraction = cut["limb"]
      for side in ("L", "R"):
        boneName = f"{stem}.{side}"
        head, tail = form.joint(boneName)
        direction = (tail - head).normalized()
        limb = limbs[bodyForm.partOfBone(boneName).partition(".")[0]]
        planes.append((head.lerp(tail, fraction), direction if keep == "before" else -direction, {f"{part}.{side}" for part in limb}))
    else:
      raise ValueError(f"a cut is a level or a limb: {cut!r}")
  return planes


def openFront(form, work, opening):
  """Cuts a V out of the front: from nothing at its bottom to its width at its top."""
  bottom = form.along(opening["bottom"])
  top = form.along(opening["top"])
  rise = top.z - bottom.z
  halfWidth = opening["width"] / 2
  for side in (1, -1):
    geometry = list(work.verts) + list(work.edges) + list(work.faces)
    bmesh.ops.bisect_plane(work, geom=geometry, dist=1e-5, plane_co=bottom, plane_no=Vector((side * rise, 0, -halfWidth)), clear_outer=False, clear_inner=False)
  inside = []
  for face in work.faces:
    middle = face.calc_center_median()
    if middle.y < bottom.y and middle.z > bottom.z and abs(middle.x) < halfWidth * (middle.z - bottom.z) / rise:
      inside.append(face)
  bmesh.ops.delete(work, geom=inside, context="FACES")


def bloused(form, blouse, height):
  """How far cloth swells over the edge it is tucked into: nothing at the top, most near the bottom, drawn in at the end."""
  top = form.along(blouse["top"]).z
  bottom = form.along(blouse["bottom"]).z
  share = min(max((top - height) / (top - bottom), 0.0), 1.0)
  return blouse["depth"] * form.limbGirth("leg", "L", 1.0) * (share / 0.7 if share < 0.7 else (1 - share) / 0.3 * 1.25 - 0.25)


def legSurfaces(form, points, faces):
  """Trousers as two pieces to draw on: u round each leg from its front toward the person's left, v from the waist to the end."""
  top = max(point.z for point in points)
  bottom = min(point.z for point in points)
  surfaces = {}
  for side, sign in (("L", 1), ("R", -1)):
    hip, knee, ankle = (form.joint(f"{stem}.{side}")[0] for stem in ("upperleg01", "lowerleg01", "foot"))
    u, v = [], []
    for point in points:
      if point.z > knee.z:
        middle = knee.lerp(hip, min((point.z - knee.z) / (hip.z - knee.z), 1.0))
      else:
        middle = knee.lerp(ankle, (knee.z - point.z) / (knee.z - ankle.z))
      u.append(math.atan2(point.x - middle.x, middle.y - point.y) / (2 * math.pi))
      v.append((top - point.z) / (top - bottom))
    own = [face for face in faces if all(points[corner].x * sign > -1e-4 for corner in face)]
    parts = [tuple(face) if len(face) <= 4 else (face[0], face[index], face[index + 1]) for face in own for index in (range(1, len(face) - 1) if len(face) > 4 else (0,))]
    piece = folds.Piece([form.limbGirth("leg", side, place) for place in (0.5, 0.75, 1.0)], top - bottom)
    surfaces[f"leg{side}"] = riders.Surface(numpy.array(u), numpy.array(v), parts, piece)
  return surfaces


def legGrounds(garment, surfaces):
  """A ground for every face of trousers: the quarter of the leg it is on."""
  corners = [tuple(polygon.vertices) for polygon in garment.data.polygons]
  middles = numpy.array([garment.data.polygons[index].center[0] for index in range(len(corners))])
  grounds = []
  for face, middle in zip(corners, middles):
    leg = "legL" if middle > 0 else "legR"
    around = surfaces[leg].laid[list(face)].mean(axis=0)
    turn = math.atan2(around[1], around[0]) / (2 * math.pi)
    grounds.append((0 if leg == "legL" else drawing.quarters) + math.floor((turn + 0.5 / drawing.quarters) % 1.0 * drawing.quarters))
  return grounds


def grow(form, rig, garmentData, paintColors):
  """A close garment: the body's own surface over some parts, cut clean, moved outward. Returns it and the skin it hides."""
  covered = partNames(garmentData["parts"])
  planes = cutPlanes(form, garmentData["cuts"])
  work = bmesh.new()
  origin = work.verts.layers.int.new("origin")
  vertexOf = {}
  for polygon in form.polygons:
    if all(form.parts[index] in covered for index in polygon):
      for index in polygon:
        if index not in vertexOf:
          vertexOf[index] = work.verts.new(form.points[index])
          vertexOf[index][origin] = index
      work.faces.new([vertexOf[index] for index in polygon])
  if not work.faces:
    raise ValueError(f"{garmentData['name']}: no part of the body is covered by {sorted(covered)}")
  for point, normal, parts in planes:
    faces = [face for face in work.faces if all(form.parts[vertex[origin]] in parts for vertex in face.verts)]
    geometry = set(faces)
    for face in faces:
      geometry.update(face.edges)
      geometry.update(face.verts)
    bmesh.ops.bisect_plane(work, geom=list(geometry), dist=1e-5, plane_co=point, plane_no=normal, clear_outer=True, clear_inner=False)
  if "opening" in garmentData:
    openFront(form, work, garmentData["opening"])
  loose = [vertex for vertex in work.verts if not vertex.link_faces]
  bmesh.ops.delete(work, geom=loose, context="VERTS")
  work.normal_update()
  work.verts.ensure_lookup_table()
  weights = [form.surfaceWeights(vertex.co) for vertex in work.verts]
  offset = garmentData["offset"]
  bulges = [0.0] * len(weights)
  if "blouse" in garmentData:
    blouse = garmentData["blouse"]
    bulges = [bloused(form, blouse, vertex.co.z) for vertex in work.verts]
    knee, end = form.along(blouse["top"]).z, form.along(blouse["bottom"]).z
    weights = [garments.belowKnee(own, min(max((knee - vertex.co.z) / (knee - end), 0.0), 1.0)) for own, vertex in zip(weights, work.verts)]
  points = [vertex.co + vertex.normal * (offset + bulge) for vertex, bulge in zip(work.verts, bulges)]
  faces = [[vertex.index for vertex in face.verts] for face in work.faces]
  work.free()

  garment = garments.garmentObject(rig, garmentData["name"], points, faces, True)
  garments.skin(garment, rig, weights)
  garments.paintFaces(garment, rig, paintColors, [garmentData["paint"]] * len(faces))
  if "folds" in garmentData:
    legs = garmentData["folds"]["legL"]
    mirrored = [{**entry, "start": [-entry["start"][0], entry["start"][1]], "end": [-entry["end"][0], entry["end"][1]], "bow": -entry["bow"]} for entry in legs]
    data = {"paint": garmentData["paint"], "flaps": [], "folds": {"paint": garmentData["folds"]["paint"], "legL": legs, "legR": mirrored}}
    names = sorted({name for own in weights for name in own})
    table = numpy.array([[own.get(name, 0.0) for name in names] for own in weights])
    riders.draw(rig, garment, legSurfaces(form, points, faces), data, numpy.array([tuple(point) for point in points]),
      numpy.array([tuple(vertex.normal) for vertex in garment.data.vertices]), lambda laid: garments.weightRows(names, laid.ofVertices(table)), paintColors)
  if "lean" in garmentData:
    garments.leanToLight(garment, garmentData["lean"])
  if paintColors[garmentData["paint"]].get("drawn"):
    drawing.wholeGrounds(garment, legGrounds(garment, legSurfaces(form, points, faces)), 2 * drawing.quarters)
  garments.thicken(garment, garmentData["thickness"])

  hidden = set()
  for index, part in enumerate(form.parts):
    if part in covered and form.visible[index]:
      point = form.points[index]
      if all((planePoint - point).dot(normal) > skinMargin for planePoint, normal, parts in planes if part in parts):
        hidden.add(index)
  return garment, hidden
