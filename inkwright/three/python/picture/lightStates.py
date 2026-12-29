import bpy
from .nodeGraphs import requiredCollection

controlName = "picture.light"
onesName = "ones"
stateControls = {"candle": 1.0, "whiteLight": 0.0, "drain": 0.0}
effectControls = {"gust": 0.0, "crack": 0.0, "line": 0.0}
# How much of the candle's light a camera shows; the frame's aim sets it.
aimedControls = {"candleHere": 1.0}


def ones(scene):
  return requiredCollection(onesName, scene.collection)


def control(scene):
  """The object whose custom properties (0 to 1, keyable) steer every light and effect of the picture: candle, whiteLight and drain are the light state; gust, crack and line are the effects."""
  item = bpy.data.objects.get(controlName)
  if item is None:
    item = bpy.data.objects.new(controlName, None)
    ones(scene).objects.link(item)
  for name, value in {**stateControls, **effectControls, **aimedControls}.items():
    if name not in item:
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
    paths = [f'["{name}"]' for name in stateControls]
    for curve in animationCurves(item):
      for point in curve.keyframe_points:
        if curve.data_path in paths and point.co.x == frame:
          point.interpolation = "CONSTANT"


def keyed(item, path, keys):
  """Keys a property of an object from (frame, value) pairs, in straight lines between them, replacing what was keyed on it before."""
  if item.animation_data is not None and item.animation_data.action is not None:
    for curve in list(animationCurves(item)):
      if curve.data_path == path:
        for point in reversed(list(curve.keyframe_points)):
          curve.keyframe_points.remove(point)
  for frame, value in keys:
    setValue(item, path, value)
    item.keyframe_insert(path, frame=frame)
  for curve in animationCurves(item):
    if curve.data_path == path:
      for point in curve.keyframe_points:
        point.interpolation = "LINEAR"


def setValue(item, path, value):
  if path.startswith('["'):
    item[path[2:-2]] = float(value)
  else:
    setattr(item, path, value)


def animationCurves(item):
  animation = item.animation_data
  for layer in animation.action.layers:
    for strip in layer.strips:
      yield from strip.channelbag(animation.action_slot).fcurves
