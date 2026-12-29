"""Shoots frames of a staged and simulated scene: the room, the look, light states on their frames.

Run in Blender on a simulated scene: shoot.py <shot data name> <place data name> <frames folder> <frames, such as 1-45 or 1,67,79> [size, such as 1920x1080]
"""
import pathlib
import sys
import time
import bpy

import picture
from common.workFolders import readData


def merged(base, extra):
  result = dict(base)
  for key, value in extra.items():
    result[key] = merged(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else value
  return result


def framesOf(text):
  frames = []
  for part in text.split(","):
    first, _, last = part.partition("-")
    frames.extend(range(int(first), int(last or first) + 1))
  return frames


def keyLights(scene, look, keys):
  """Light states on their frames; a key with "over" arrives over that many frames, the others at once."""
  control = picture.lightStates.control(scene)
  held = look["states"][keys[0]["state"]]
  for key in keys:
    arriving = look["states"][key["state"]]
    for frame, values in ((key["frame"] - (0 if "over" in key else 1), held), (key["frame"] + key.get("over", 0), arriving)):
      for name, value in values.items():
        control[name] = float(value)
        control.keyframe_insert(f'["{name}"]', frame=frame)
    held = arriving
  for curve in picture.lightStates.animationCurves(control):
    for point in curve.keyframe_points:
      point.interpolation = "LINEAR"


def hidePeople(shot):
  """A person whose data has "until" is out of the picture after that frame."""
  for who, person in shot["people"].items():
    if "until" not in person:
      continue
    for item in list(bpy.data.collections[f"person.{who}"].objects):
      if item.hide_render:
        continue
      for frame, hidden in ((person["until"], False), (person["until"] + 1, True)):
        item.hide_render = hidden
        item.keyframe_insert("hide_render", frame=frame)


def main():
  arguments = sys.argv[sys.argv.index("--") + 1:]
  shotName, placeName, folder, frameText = arguments[:4]
  frames = framesOf(frameText)
  shot = readData("shots", shotName)
  place = merged(readData("place", placeName), readData("place", f"{placeName}Picture"))
  scene = bpy.context.scene
  picture.room(place)
  bpy.data.objects["room.chair"].parent = bpy.data.objects["thing.chair"]
  picture.look(scene, place["look"])
  picture.effects(scene, place["effects"])
  width, height = (int(side) for side in arguments[4].split("x")) if len(arguments) > 4 else shot["size"]
  scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = width, height, 100
  keyLights(scene, place["look"], shot["lights"])
  hidePeople(shot)
  started = time.time()
  picture.renderFrames(scene, frames, pathlib.Path(folder))
  print(f"SHOT {len(frames)} frames in {time.time() - started:.0f} s into {folder}", flush=True)


main()
