import math
from common.paints import linearFromHex

linesetName = "picture.ink"


def setUp(scene, painted, inkData):
  """Freestyle lines on the painted objects: silhouette, open borders, creases, paint borders and marked edges, as their own render pass."""
  scene.render.use_freestyle = True
  scene.render.line_thickness_mode = "RELATIVE"
  settings = scene.view_layers[0].freestyle_settings
  settings.as_render_pass = True
  settings.mode = "EDITOR"
  settings.use_smoothness = True
  settings.use_culling = True
  settings.crease_angle = math.radians(inkData["creaseAngle"])
  for lineset in list(settings.linesets):
    settings.linesets.remove(lineset)
  lineset = settings.linesets.new(linesetName)
  lineset.select_by_visibility = True
  lineset.visibility = "VISIBLE"
  lineset.select_by_edge_types = True
  lineset.edge_type_combination = "OR"
  lineset.select_silhouette = True
  lineset.select_border = True
  lineset.select_crease = True
  lineset.select_edge_mark = True
  lineset.select_material_boundary = True
  lineset.select_contour = False
  lineset.select_external_contour = False
  lineset.select_ridge_valley = False
  lineset.select_suggestive_contour = False
  lineset.select_by_collection = True
  lineset.collection = painted
  lineset.collection_negation = "INCLUSIVE"
  lineset.select_by_face_marks = False
  lineset.select_by_image_border = True
  style = lineset.linestyle
  style.name = linesetName
  style.color = linearFromHex(inkData["colour"])
  style.alpha = 1.0
  style.thickness = inkData["thickness"]
  style.thickness_position = "CENTER"
  style.use_chaining = True
  style.chaining = "PLAIN"
  style.use_same_object = False
  style.caps = "ROUND"
