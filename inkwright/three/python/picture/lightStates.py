import bpy
from .nodeGraphs import requiredCollection

controlName = "picture.light"
onesName = "ones"
stateControls = {"candle": 1.0, "whiteLight": 0.0, "drain": 0.0}


def ones(scene):
  return requiredCollection(onesName, scene.collection)


def control(scene):
  """The object whose custom properties candle, whiteLight and drain (0 to 1, keyable) steer every light of the picture."""
  item = bpy.data.objects.get(controlName)
  if item is None:
    item = bpy.data.objects.new(controlName, None)
    ones(scene).objects.link(item)
    for name, value in stateControls.items():
      item[name] = value
      item.id_properties_ui(name).update(min=0.0, max=1.0)
  return item


def lightState(scene, lightData, state, frame=None):
  """Sets the light state by name; with a frame, keys it there to hold until the next key."""
  item = control(scene)
  values = lightData["states"][state]
  for name in stateControls:
    item[name] = float(values[name])
    if frame is not None:
      item.keyframe_insert(f'["{name}"]', frame=frame)
  if frame is not None:
    for curve in animationCurves(item):
      for point in curve.keyframe_points:
        if point.co.x == frame:
          point.interpolation = "CONSTANT"


def animationCurves(item):
  animation = item.animation_data
  for layer in animation.action.layers:
    for strip in layer.strips:
      yield from strip.channelbag(animation.action_slot).fcurves
