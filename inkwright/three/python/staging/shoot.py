"""Shoots frames of a staged scene: the room, simulated clothes and hair, the look, light states on their frames.

Run in Blender on a staged scene: shoot.py <shot data name> <place data name> <frames folder> <frames, such as 1-45 or 1,67,79>
"""
import pathlib
import sys
import time
import bpy

import locks
import picture
import tailoring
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


def main():
  shotName, placeName, folder, frameText = sys.argv[sys.argv.index("--") + 1:][:4]
  frames = framesOf(frameText)
  shot = readData("shots", shotName)
  place = merged(readData("place", placeName), readData("place", f"{placeName}Picture"))
  scene = bpy.context.scene
  picture.room(place)
  bpy.data.objects["room.chair"].parent = bpy.data.objects["thing.chair"]
  firstFrame = shot["frames"][0] - shot["leadIn"]
  for who in shot["people"]:
    rig = bpy.data.objects[f"{who}.rig"]
    started = time.time()
    tailoring.simulate(rig, firstFrame, max(frames))
    print(f"SIMULATED {who} clothes frames {firstFrame} to {max(frames)} in {time.time() - started:.0f} s", flush=True)
    started = time.time()
    locks.swing(rig, firstFrame, max(frames))
    print(f"SWUNG {who} hair in {time.time() - started:.0f} s", flush=True)
  picture.look(scene, place["look"])
  for key in shot["lights"]:
    picture.lightState(scene, place["look"], key["state"], key["frame"])
  started = time.time()
  picture.renderFrames(scene, frames, pathlib.Path(folder))
  print(f"SHOT {len(frames)} frames in {time.time() - started:.0f} s into {folder}", flush=True)


main()
