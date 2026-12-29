import math
from common.paints import linearFromHex
from .nodeGraphs import requiredCollection

fullName = "picture.inkFull"
outlineName = "picture.inkOutline"
outlineProperty = "ink"


def sort(item):
  """Puts a painted object with the fully inked ones, or, when its custom property ink is "outline", with those that get only their outer outline and marked edges."""
  wanted = item.get(outlineProperty, "full")
  if wanted not in ("full", "outline"):
    raise ValueError(f"{item.name}: the custom property {outlineProperty} is {wanted!r}; it is full or outline")
  chosen, other = (fullName, outlineName) if wanted == "full" else (outlineName, fullName)
  if item.name not in requiredCollection(chosen).objects:
    requiredCollection(chosen).objects.link(item)
  if item.name in requiredCollection(other).objects:
    requiredCollection(other).objects.unlink(item)


def setUp(scene, inkData):
  """Freestyle lines as their own render pass: silhouette, open borders, creases, paint borders and marked edges; outline-only objects get their contour and marked edges."""
  scene.render.use_freestyle = True
  scene.render.line_thickness_mode = "RELATIVE"
  settings = scene.view_layers[0].freestyle_settings
  settings.as_render_pass = True
  settings.mode = "EDITOR"
  settings.use_smoothness = True
  settings.use_culling = True
  settings.crease_angle = math.radians(inkData["creaseAngle"])
  for existing in list(settings.linesets):
    settings.linesets.remove(existing)
  full = lineset(settings, fullName, inkData)
  full.select_silhouette = True
  full.select_border = True
  full.select_crease = True
  full.select_edge_mark = True
  full.select_material_boundary = True
  outline = lineset(settings, outlineName, inkData)
  outline.select_contour = True
  outline.select_edge_mark = True


def lineset(settings, name, inkData):
  made = settings.linesets.new(name)
  made.select_by_visibility = True
  made.visibility = "VISIBLE"
  made.select_by_edge_types = True
  made.edge_type_combination = "OR"
  for kind in ("silhouette", "border", "crease", "edge_mark", "material_boundary", "contour", "external_contour", "ridge_valley", "suggestive_contour"):
    setattr(made, f"select_{kind}", False)
  made.select_by_collection = True
  made.collection = requiredCollection(name)
  made.collection_negation = "INCLUSIVE"
  made.select_by_face_marks = False
  made.select_by_image_border = True
  style = made.linestyle
  style.name = name
  style.color = linearFromHex(inkData["colour"])
  style.alpha = 1.0
  style.thickness = inkData["thickness"]
  thinning = style.thickness_modifiers.new("far", "DISTANCE_FROM_CAMERA")
  thinning.blend = "MIX"
  thinning.influence = 1.0
  thinning.mapping = "LINEAR"
  thinning.range_min = inkData["near"]
  thinning.range_max = inkData["far"]
  thinning.value_min = inkData["thickness"]
  thinning.value_max = inkData["farThickness"]
  style.thickness_position = "CENTER"
  style.use_chaining = True
  style.chaining = "PLAIN"
  style.use_same_object = False
  style.caps = "ROUND"
  return made
