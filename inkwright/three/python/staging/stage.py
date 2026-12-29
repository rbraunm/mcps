"""Builds a scene file from shot data: the people in their built form, their performances keyed, cameras and cuts.

Run in Blender: stage.py <shot data name> <target .blend> [suffix of the built files, such as .dressed]
"""
import pathlib
import random
import sys
import bpy
from mathutils import Vector

from common.workFolders import readData, workFolder
from staging.figure import Figure, turning
from staging.performance import Performance, blended, eased


def loadPerson(who, build):
  path = workFolder("build") / f"{build}.blend"
  if not path.is_file():
    raise FileNotFoundError(f"no built person at {path}")
  with bpy.data.libraries.load(str(path), link=False) as (source, target):
    target.objects = list(source.objects)
  collection = bpy.data.collections.new(f"person.{who}")
  bpy.context.scene.collection.children.link(collection)
  for item in target.objects:
    collection.objects.link(item)
  rig = bpy.data.objects.get(f"{who}.rig")
  if rig is None or rig.type != "ARMATURE":
    raise ValueError(f"{path} holds no armature named {who}.rig")
  return rig


def keyPeople(scene, data, buildSuffix):
  firstFrame, lastFrame = data["frames"]
  leadIn = data["leadIn"]
  for who, person in data["people"].items():
    rig = loadPerson(who, person["build"] + buildSuffix)
    figure = Figure(rig, rig.get("missing", []))
    performance = Performance(figure, person["poses"], person["keys"], firstFrame, leadIn, person["breath"])
    for frame in range(firstFrame - leadIn, lastFrame + 1):
      figure.key(performance.controlsAt(frame), frame)
    rig["leadIn"] = leadIn
    worst = {}
    for frame, label, excess in figure.overreaches:
      if frame >= firstFrame and abs(excess) >= 0.01:
        first, last, most = worst.get(label, (frame, frame, 0.0))
        worst[label] = (min(first, frame), max(last, frame), max(most, excess, key=abs))
    for label, (first, last, most) in sorted(worst.items()):
      print(f"OVERREACH {who} {label} within frames {first} to {last}, at most {most} m")


def pointOf(scene, spot, frame):
  if isinstance(spot, list):
    return Vector(spot)
  scene.frame_set(frame)
  rig = bpy.data.objects[f"{spot['who']}.rig"]
  return rig.matrix_world @ rig.pose.bones[spot["bone"]].head + Vector(spot.get("offset", (0.0, 0.0, 0.0)))


def keyCameras(scene, data):
  firstFrame, lastFrame = data["frames"]
  cuts = sorted(data["cuts"], key=lambda cut: cut["frame"])
  for name, camera in data["cameras"].items():
    item = bpy.data.objects.new(f"camera.{name}", bpy.data.cameras.new(f"camera.{name}"))
    scene.collection.objects.link(item)
    item.rotation_mode = "QUATERNION"
    item.data.sensor_width = 36.0
    item.data.clip_start = 0.05
    keys = sorted(camera["keys"], key=lambda key: key["frame"])
    resolved = [(key["frame"], pointOf(scene, key["at"], key["frame"]), pointOf(scene, key["lookAt"], key["frame"]), key["lens"], key.get("ease", "inOut")) for key in keys]
    live = [frame for index, cut in enumerate(cuts) if cut["camera"] == name for frame in range(cut["frame"], cuts[index + 1]["frame"] if index + 1 < len(cuts) else lastFrame + 1)]
    lastTurn = None
    for frame in live:
      earlier = max((entry for entry in resolved if entry[0] <= frame), key=lambda entry: entry[0], default=resolved[0])
      later = min((entry for entry in resolved if entry[0] > frame), key=lambda entry: entry[0], default=None)
      if later is None:
        at, lookAt, lens = earlier[1], earlier[2], earlier[3]
      else:
        share = eased(later[4], (frame - earlier[0]) / (later[0] - earlier[0]))
        at, lookAt, lens = earlier[1].lerp(later[1], share), earlier[2].lerp(later[2], share), blended(earlier[3], later[3], share)
      for shake in camera.get("shakes", ()):
        passed = frame - shake["frame"]
        if 0 <= passed < shake["frames"]:
          jolt = random.Random(f"{name}/{frame}")
          size = shake["size"] * (1 - passed / shake["frames"])
          offset = Vector((jolt.uniform(-size, size), 0.0, jolt.uniform(-size, size)))
          at, lookAt = at + offset, lookAt - offset
      turn = (lookAt - at).to_track_quat("-Z", "Y")
      if lastTurn is not None and lastTurn.dot(turn) < 0:
        turn.negate()
      lastTurn = turn.copy()
      item.location = at
      item.rotation_quaternion = turn
      item.data.lens = lens
      item.keyframe_insert("location", frame=frame)
      item.keyframe_insert("rotation_quaternion", frame=frame)
      item.data.keyframe_insert("lens", frame=frame)
  for cut in cuts:
    marker = scene.timeline_markers.new(cut["camera"], frame=cut["frame"])
    marker.camera = bpy.data.objects[f"camera.{cut['camera']}"]


def keyThings(scene, data):
  """An empty thing.<name> per moved thing; whoever builds the room hangs its object on it."""
  for name, thing in data["things"].items():
    item = bpy.data.objects.new(f"thing.{name}", None)
    scene.collection.objects.link(item)
    item.rotation_mode = "QUATERNION"
    for key in thing["keys"]:
      item.location = key["at"]
      item.rotation_quaternion = turning(key["turn"]).to_quaternion()
      item.keyframe_insert("location", frame=key["frame"])
      item.keyframe_insert("rotation_quaternion", frame=key["frame"])


def main():
  arguments = sys.argv[sys.argv.index("--") + 1:]
  shotName, target = arguments[:2]
  buildSuffix = arguments[2] if len(arguments) > 2 else ""
  data = readData("shots", shotName)
  bpy.ops.wm.read_factory_settings(use_empty=True)
  scene = bpy.context.scene
  scene.render.fps = 24
  scene.frame_start, scene.frame_end = data["frames"]
  scene["cacheName"] = pathlib.Path(target).stem
  keyPeople(scene, data, buildSuffix)
  keyCameras(scene, data)
  keyThings(scene, data)
  scene.frame_set(data["frames"][0])
  bpy.ops.wm.save_as_mainfile(filepath=target)
  print("STAGED", target)


main()
