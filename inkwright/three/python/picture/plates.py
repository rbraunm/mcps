"""A background shot through a camera of its own: a man seen through a long lens before a room seen through a wide one, as a painter would lay them out."""
import contextlib
import os
import bpy
from mathutils import Vector
from common import renderLock
from common.paints import linearFromHex
from common.workFolders import workFolder
from . import compositing

cameraName = "picture.plateCamera"
imageName = "picture.plate"
roomPrefix = "room."
otherPrefixes = ("picture.dust.", "picture.chip.", "picture.ember.", "picture.lineOfLight")


def plateOf(scene, lookData):
  return lookData["plates"].get(scene.camera.name)


@contextlib.contextmanager
def behind(scene, lookData, peopleCollections):
  """While it lasts the finishing has the room as the shot's plate camera sees it now, and the room itself is out of the picture; a shot without a plate stays as it is."""
  data = plateOf(scene, lookData)
  nodes = bpy.data.node_groups[compositing.treeName].nodes
  nodes["plateShown"].outputs[0].default_value = 0.0 if data is None else 1.0
  if data is None:
    yield
    return
  nodes["plateMiddle"].outputs[0].default_value, nodes["plateContrast"].outputs[0].default_value = data["middle"], data["contrast"]
  for name, amount in zip(("Red", "Green", "Blue"), linearFromHex(data["tint"])):
    nodes[f"plate{name}"].outputs[0].default_value = amount
  with hidden([item for item in scene.objects if item.name.startswith(otherPrefixes)], peopleCollections):
    nodes["plate"].image = shot(scene, data)
  try:
    with hidden([item for item in scene.objects if item.name.startswith(roomPrefix)], []):
      yield
  finally:
    plateFile().unlink()


def plateFile():
  return workFolder("tmp") / f"plate.{os.getpid()}.exr"


@contextlib.contextmanager
def hidden(items, collections):
  put = [item for item in [*items, *collections] if not item.hide_render]
  for item in put:
    item.hide_render = True
  try:
    yield
  finally:
    for item in put:
      item.hide_render = False


def shot(scene, data):
  """The room alone through the plate camera, unfinished, as an image."""
  name, path = imageName, str(plateFile())
  shown, render, settings = scene.camera, scene.render, scene.render.image_settings
  camera = plateCamera(scene, data)
  markers = [marker for marker in scene.timeline_markers if marker.camera is shown]
  before = render.filepath, render.use_compositing, settings.file_format, settings.color_mode
  try:
    scene.camera = camera
    # A render takes its camera from the timeline's markers, not from the scene.
    for marker in markers:
      marker.camera = camera
    render.filepath, render.use_compositing = path, False
    settings.file_format, settings.color_mode = "OPEN_EXR", "RGB"
    with renderLock.rendering():
      bpy.ops.render.render(write_still=True)
  finally:
    scene.camera = shown
    for marker in markers:
      marker.camera = shown
    render.filepath, render.use_compositing, settings.file_format, settings.color_mode = before
  image = bpy.data.images.get(name)
  if image is None:
    image = bpy.data.images.load(path)
    image.name = name
  else:
    image.reload()
  return image


def plateCamera(scene, data):
  camera = bpy.data.objects.get(cameraName)
  if camera is None:
    camera = bpy.data.objects.new(cameraName, bpy.data.cameras.new(cameraName))
    scene.collection.objects.link(camera)
  camera.data.lens = data["lens"]
  camera.data.shift_x, camera.data.shift_y = data["shift"]
  camera.location = data["at"]
  camera.rotation_euler = Vector(data["toward"]).to_track_quat("-Z", "Y").to_euler()
  return camera
