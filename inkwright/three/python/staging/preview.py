"""Layout preview of a staged scene: people in flat colours in a room of grey blocks, held on twos, as small frames.

Run in Blender on a staged scene: preview.py <place data name> <frames folder> <frames, such as 1-343 or 1-343/6 or 1,67> [x,y,z of an eye, x,y,z it looks at, lens]
"""
import pathlib
import sys
import bpy
from mathutils import Vector

from common import renderLock
from common.workFolders import readData

personColours = ((0.45, 0.07, 0.08, 1.0), (0.33, 0.2, 0.12, 1.0), (0.2, 0.3, 0.45, 1.0))


def block(name, size, center, colour):
  bpy.ops.mesh.primitive_cube_add(size=1.0, location=center)
  item = bpy.context.active_object
  item.name = f"block.{name}"
  item.scale = size
  item.color = colour
  return item


def blockRoom(place):
  width, depth, height = place["width"], place["depth"], place["height"]
  stone = (0.25, 0.26, 0.3, 1.0)
  wood = (0.4, 0.28, 0.15, 1.0)
  block("floor", (width, depth, 0.1), (0.0, 0.0, -0.05), (0.2, 0.21, 0.25, 1.0))
  block("wallBack", (width, 0.1, height), (0.0, depth / 2 + 0.05, height / 2), stone)
  block("wallLeft", (0.1, depth, height), (-width / 2 - 0.05, 0.0, height / 2), stone)
  block("wallRight", (0.1, depth, height), (width / 2 + 0.05, 0.0, height / 2), stone)
  window = place["window"]
  block("window", (window["width"], 0.04, window["height"]), (window["centerX"], depth / 2 - 0.02, window["sill"] + window["height"] / 2), (0.45, 0.6, 0.9, 1.0))
  table = place["table"]
  block("table", (table["top"][0], table["top"][1], 0.06), (table["center"][0], table["center"][1], table["height"] - 0.03), wood)
  chair = place["chair"]
  seat = block("chairSeat", (0.45, 0.45, 0.05), (0.0, 0.0, chair["seat"] - 0.025), wood)
  back = block("chairBack", (0.45, 0.05, chair["back"] - chair["seat"]), (0.0, 0.2, (chair["back"] + chair["seat"]) / 2), wood)
  seat.parent = back.parent = bpy.data.objects["thing.chair"]


def framesOf(text):
  span, _, step = text.partition("/")
  frames = []
  for part in span.split(","):
    first, _, last = part.partition("-")
    frames.extend(range(int(first), int(last or first) + 1, int(step or 1)))
  return frames


def main():
  arguments = sys.argv[sys.argv.index("--") + 1:]
  placeName, folder = arguments[:2]
  frames = framesOf(arguments[2])
  scene = bpy.context.scene
  blockRoom(readData("place", placeName))
  rigs = sorted(item.name for item in scene.objects if item.type == "ARMATURE")
  for index, rigName in enumerate(rigs):
    for child in bpy.data.objects[rigName].children_recursive:
      child.color = personColours[index % len(personColours)]
  sampled = {}
  for frame in frames:
    scene.frame_set(frame)
    sampled[frame] = (scene.camera.name, scene.camera.matrix_world.copy(), scene.camera.data.lens)
  if len(arguments) > 3:
    eye, aim = (Vector([float(value) for value in text.split(",")]) for text in arguments[3:5])
    matrix = (aim - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4()
    matrix.translation = eye
    sampled = {frame: (scene.camera.name, matrix, float(arguments[5])) for frame in frames}
  for marker in scene.timeline_markers:
    marker.camera = None
  for item in scene.objects:
    if item.type == "CAMERA":
      item.animation_data_clear()
      item.data.animation_data_clear()
  scene.render.engine = "BLENDER_WORKBENCH"
  scene.render.resolution_x, scene.render.resolution_y = 480, 270
  scene.render.image_settings.file_format = "PNG"
  scene.display.shading.light = "STUDIO"
  scene.display.shading.color_type = "OBJECT"
  scene.display.shading.show_shadows = True
  scene.display.shading.show_object_outline = True
  scene.world = bpy.data.worlds.new("previewWorld")
  scene.world.color = (0.02, 0.02, 0.03)
  firstFrame = scene.frame_start
  for frame in frames:
    scene.frame_set(firstFrame + ((frame - firstFrame) // 2) * 2)
    cameraName, matrix, lens = sampled[frame]
    camera = bpy.data.objects[cameraName]
    scene.camera = camera
    camera.matrix_world = matrix
    camera.data.lens = lens
    scene.render.filepath = str(pathlib.Path(folder) / f"{frame:04d}.png")
    with renderLock.rendering():
      bpy.ops.render.render(write_still=True)
  print("PREVIEWED", len(frames), "frames into", folder)


main()
