import json
import numpy
import bpy
from . import eyeCracks, makehuman, meshData

prefix = "face."
unitSides = ("left", "right")
controls = {
  "blink": {"eye-?-closure": 1.0},
  "eyesWide": {"eye-?-opened-up": 1.0},
  "squint": {"eye-?-slit": 1.0},
  "browDown": {"eyebrows-?-down": 1.0},
  "browUp": {"eyebrows-?-up": 1.0},
  "browInnerUp": {"eyebrows-?-inner-up": 1.0},
  "browOuterUp": {"eyebrows-?-extern-up": 1.0},
  "mouthOpen": {"mouth-open": 1.0},
  "smile": {"mouth-corner-puller": 1.0},
  "frown": {"mouth-depression": 1.0},
  "grimace": {"mouth-retraction": 1.0, "mouth-upward-retraction": 0.6},
  "lipPress": {"mouth-compression": 1.0},
  "pout": {"mouth-protusion": 1.0},
  "sneer": {"nose-?-elevation": 1.0, "mouth-elevation": 0.5},
}
browOnLid = "browOnLid"
ownControls = {"iris": 0.0, "gaze": 0.0, eyeCracks.control: 0.0, browOnLid: 0.0}
controlMaximum = 1.5
gazeDistance = 2.0
# The ball under the drawn eye is wider than a real one, so it turns this much less for the iris to go as far.
eyeTurn = 0.62


def build(figure, eyesObject, brows, cracks):
  """Face controls as custom properties face.<control> on the rig, each driving a shape of the body and of what lies on its skin."""
  rig, body, shape, who = figure.rig, figure.body, figure.shape, figure.who
  basis = meshData.readCoordinates(body.data)
  body.shape_key_add(name="Basis")
  for follower, _ in figure.followers:
    follower.shape_key_add(name="Basis")
  for control, recipe in controls.items():
    start = shape.start.copy()
    for unit, gain in recipe.items():
      for sidedUnit in ([unit.replace("?", side) for side in unitSides] if "?" in unit else [unit]):
        makehuman.addTargets(start, {f"expression/units/{race}/{sidedUnit}": gain * share for race, share in who.race.items() if share > 0.0})
    posed = basis + (shape.replay(start) - shape.coordinates)
    addControl(rig, control)
    addDrivenKey(body, rig, control, posed)
    for follower, binding in figure.followers:
      shift = binding.follow(posed) - binding.follow(basis)
      if numpy.abs(shift).max() > 1e-6:
        addDrivenKey(follower, rig, control, meshData.readCoordinates(follower.data) + shift)
  for control in ownControls:
    addControl(rig, control)
  drive(eyesObject.data.shape_keys.key_blocks["irisSmall"].driver_add("value"), rig, "iris")
  brow, settled = brows
  addDrivenKey(brow, rig, browOnLid, settled)
  if cracks is not None:
    item, full = cracks
    addDrivenKey(item, rig, eyeCracks.control, numpy.array(full))
  gaze = bpy.data.objects.new(f"{who.name}.gaze", None)
  gaze.empty_display_size = 0.05
  for collection in figure.collections():
    collection.objects.link(gaze)
  gaze.parent = rig
  eyes = [rig.data.bones[f"eye.{side}"] for side in ("L", "R")]
  between = (eyes[0].head_local + eyes[1].head_local) / 2.0
  forward = (eyes[0].tail_local - eyes[0].head_local).normalized()
  gaze.location = between + forward * gazeDistance
  for side in ("L", "R"):
    constraint = rig.pose.bones[f"eye.{side}"].constraints.new("DAMPED_TRACK")
    constraint.name = "gaze"
    constraint.target = gaze
    constraint.track_axis = "TRACK_Y"
    drive(rig.driver_add(f'pose.bones["eye.{side}"].constraints["gaze"].influence'), rig, "gaze", eyeTurn)
  rig["faces"] = json.dumps(who.faces)
  for name, values in who.faces.items():
    unknown = [control for control in values if control not in controls and control not in ownControls]
    if unknown:
      raise KeyError(f"{who.name}: the face {name!r} names the controls {unknown}; the controls are {sorted(controls) + sorted(ownControls)}")


def addControl(rig, control):
  name = prefix + control
  rig[name] = 0.0
  rig.id_properties_ui(name).update(min=0.0, max=controlMaximum, soft_min=0.0, soft_max=1.0)


def addDrivenKey(item, rig, control, coordinates):
  key = item.shape_key_add(name=prefix + control)
  key.data.foreach_set("co", numpy.ascontiguousarray(coordinates).reshape(-1))
  key.slider_max = controlMaximum
  drive(key.driver_add("value"), rig, control)


def drive(curve, rig, control, share=1.0):
  """Makes the curve's property follow the rig's control without a scripted expression, which Blender would refuse to run in a file it does not trust."""
  driver = curve.driver
  driver.type = "AVERAGE"
  variable = driver.variables.new()
  variable.name = "control"
  variable.type = "SINGLE_PROP"
  variable.targets[0].id = rig
  variable.targets[0].data_path = f'["{prefix}{control}"]'
  if share != 1.0:
    for modifier in list(curve.modifiers):
      curve.modifiers.remove(modifier)
    scaled = curve.modifiers.new("GENERATOR")
    scaled.mode, scaled.poly_order, scaled.coefficients = "POLYNOMIAL", 1, (0.0, share)


def applyFace(rig, name, frame=None):
  """Sets the rig's face controls to the named face of the person's file; with a frame, keys them there."""
  faces = json.loads(rig["faces"])
  if name not in faces:
    raise KeyError(f"{rig.name} has no face {name!r}; its faces are {sorted(faces)}")
  for control in [*controls, *(control for control in ownControls if control != "gaze")]:
    rig[prefix + control] = float(faces[name].get(control, 0.0))
    if frame is not None:
      rig.keyframe_insert(f'["{prefix}{control}"]', frame=frame)
  if "gaze" in faces[name]:
    rig[prefix + "gaze"] = float(faces[name]["gaze"])
    if frame is not None:
      rig.keyframe_insert(f'["{prefix}gaze"]', frame=frame)
