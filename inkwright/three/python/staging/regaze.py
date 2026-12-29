"""Keys the eyes of a simulated scene again from its shot data, without simulating anew: regaze.py <shot data name> <target .blend>"""
import sys
import bpy
from mathutils import Vector

from common.workFolders import readData
from staging.gazing import keyGaze


def main():
  shotName, target = sys.argv[sys.argv.index("--") + 1:][:2]
  scene = bpy.context.scene
  shot = readData("shots", shotName)
  for who, person in shot["people"].items():
    rig = bpy.data.objects[f"{who}.rig"]
    looks = sorted(person["face"]["looks"], key=lambda look: look["frame"])
    for frame in range(shot["frames"][0], shot["frames"][1] + 1):
      spot = [look for look in looks if look["frame"] <= frame][-1]["at"]
      scene.frame_set(frame)
      if isinstance(spot, dict):
        other = bpy.data.objects[f"{spot['who']}.rig"]
        spot = other.matrix_world @ other.pose.bones[spot["bone"]].head + Vector(spot.get("offset", (0.0, 0.0, 0.0)))
      keyGaze(scene, rig, frame, Vector(spot))
  bpy.ops.wm.save_as_mainfile(filepath=target)
  print("REGAZED", target)


main()
