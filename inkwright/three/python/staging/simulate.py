"""Simulates the clothes and swings the hair of a staged scene over its frames, and saves the scene for shooting.

Run in Blender on a staged scene: simulate.py <shot data name> <last frame> <target .blend>
"""
import sys
import time
import bpy

import locks
import tailoring
from common.workFolders import readData


def gustsOn(shot, who, thing):
  """The gusts that move a person's clothes or hair."""
  return [{name: value for name, value in gust.items() if name not in ("reaches", "moves")} for gust in shot["gusts"] if who in gust["reaches"] and thing in gust["moves"]]


def main():
  shotName, lastFrame, target = sys.argv[sys.argv.index("--") + 1:][:3]
  shot = readData("shots", shotName)
  firstFrame = shot["frames"][0] - shot["leadIn"]
  for who in shot["people"]:
    rig = bpy.data.objects[f"{who}.rig"]
    clothesGusts, hairGusts = gustsOn(shot, who, "clothes"), gustsOn(shot, who, "hair")
    started = time.time()
    tailoring.simulate(rig, firstFrame, int(lastFrame), gusts=clothesGusts)
    print(f"SIMULATED {who} clothes frames {firstFrame} to {lastFrame} in {time.time() - started:.0f} s", flush=True)
    started = time.time()
    locks.swing(rig, firstFrame, int(lastFrame), gusts=hairGusts)
    print(f"SWUNG {who} hair in {time.time() - started:.0f} s", flush=True)
  bpy.ops.wm.save_as_mainfile(filepath=target)
  print("SAVED", target, flush=True)


main()
