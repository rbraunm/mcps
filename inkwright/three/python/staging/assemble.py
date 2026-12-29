"""Dresses built bodies: hair and clothes from each person's data, saved beside the body as <who>.dressed.blend.

Run in Blender: assemble.py [--to folder] <who> [<who> ...]
"""
import pathlib
import sys
import bpy

import locks
import tailoring
from common.workFolders import readData, workFolder


def main():
  arguments = sys.argv[sys.argv.index("--") + 1:]
  targetFolder = workFolder("build")
  if arguments[0] == "--to":
    targetFolder, arguments = pathlib.Path(arguments[1]), arguments[2:]
  for who in arguments:
    bpy.ops.wm.open_mainfile(filepath=str(workFolder("build") / f"{who}.blend"))
    rig = bpy.data.objects[f"{who}.rig"]
    locks.grow(rig, readData("hair", who))
    tailoring.dress(rig, readData("costumes", who))
    target = targetFolder / f"{who}.dressed.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(target))
    print("ASSEMBLED", target, sorted(item.name for item in bpy.data.objects))


main()
