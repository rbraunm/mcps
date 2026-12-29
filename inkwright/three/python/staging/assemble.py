"""Dresses built bodies: hair and clothes from each person's data, saved beside the body as <who>.dressed.blend.

Run in Blender: assemble.py <who> [<who> ...]
"""
import sys
import bpy

import locks
import tailoring
from common.workFolders import readData, workFolder


def main():
  for who in sys.argv[sys.argv.index("--") + 1:]:
    bpy.ops.wm.open_mainfile(filepath=str(workFolder("build") / f"{who}.blend"))
    rig = bpy.data.objects[f"{who}.rig"]
    locks.grow(rig, readData("hair", who))
    tailoring.dress(rig, readData("costumes", who))
    target = workFolder("build") / f"{who}.dressed.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(target))
    print("ASSEMBLED", target, sorted(item.name for item in bpy.data.objects))


main()
