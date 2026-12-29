"""Shoots a model sheet's views of a staged and simulated person, one camera a frame, each at its own size.

Run in Blender on a simulated scene: sheet.py <shot data name> <look data name> <frames folder>
"""
import pathlib
import sys
import bpy

import picture
from common.workFolders import readData


def main():
  shotName, lookName, folder = sys.argv[sys.argv.index("--") + 1:][:3]
  shot = readData("shots", shotName)
  scene = bpy.context.scene
  picture.look(scene, readData("place", lookName)["look"])
  for cut in shot["cuts"]:
    width, height = shot["cameras"][cut["camera"]]["size"]
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = width, height, 100
    picture.renderFrames(scene, [cut["frame"]], pathlib.Path(folder))
  print("SHEET", len(shot["cuts"]), "views into", folder, flush=True)


main()
