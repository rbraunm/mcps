import struct
import time
import bpy
import numpy
from common import workFolders
from . import cloth

leadInProperty = "leadIn"


def cacheFile(garment):
  who, dot, garmentName = garment.name.partition(".")
  folder = workFolders.workFolder("cache") / who
  folder.mkdir(exist_ok=True)
  return folder / f"{garmentName}.pc2"


def run(clothes, frames):
  """Simulates the garments over consecutive frames; returns each garment's vertex positions per frame."""
  scene = bpy.context.scene
  shown = {}
  for garment in clothes:
    stale = garment.modifiers.get("Cloth")
    if stale:
      garment.modifiers.remove(stale)
    modifier = cloth.startCloth(garment)
    modifier.point_cache.frame_start = frames[0]
    modifier.point_cache.frame_end = frames[-1]
    if modifier.point_cache.frame_start != frames[0]:
      raise RuntimeError(f"the cloth cache cannot start at frame {frames[0]}")
    for other in garment.modifiers:
      shown[garment.name, other.name] = other.show_viewport
      other.show_viewport = other.type in ("ARMATURE", "CLOTH")
  positions = {garment.name: [] for garment in clothes}
  try:
    for frame in frames:
      scene.frame_set(frame)
      depsgraph = bpy.context.evaluated_depsgraph_get()
      for garment in clothes:
        vertices = garment.evaluated_get(depsgraph).data.vertices
        if len(vertices) != len(garment.data.vertices):
          raise RuntimeError(f"{garment.name}: the simulated mesh has {len(vertices)} vertices, the garment {len(garment.data.vertices)}")
        flat = numpy.empty(len(vertices) * 3, dtype=numpy.float32)
        vertices.foreach_get("co", flat)
        if not numpy.isfinite(flat).all():
          raise RuntimeError(f"{garment.name}: the cloth blew up at frame {frame}")
        positions[garment.name].append(flat)
  finally:
    for garment in clothes:
      garment.modifiers.remove(garment.modifiers["Cloth"])
      for other in garment.modifiers:
        other.show_viewport = shown[garment.name, other.name]
  return positions


def settle(rig, frameCount):
  """Lets the cloth hang on the body at rest and keeps the hung shape as the way it is worn."""
  scene = bpy.context.scene
  clothes = cloth.clothGarments(rig)
  frameBefore = scene.frame_current
  positionBefore = rig.data.pose_position
  rig.data.pose_position = "REST"
  try:
    positions = run(clothes, list(range(frameCount + 1)))
  finally:
    rig.data.pose_position = positionBefore
    scene.frame_set(frameBefore)
  for garment in clothes:
    garment.data.shape_keys.key_blocks["worn"].data.foreach_set("co", positions[garment.name][-1])
    garment.data.update()


def simulate(rig, firstFrame, lastFrame):
  """Simulates a person's cloth over the frames and bakes it to the cache folder. The rig's leadIn property is the
  number of frames before the first in which its animation comes out of the rest pose; the cloth starts there.
  Returns the seconds one simulated frame cost."""
  scene = bpy.context.scene
  clothes = cloth.clothGarments(rig)
  if not clothes:
    raise LookupError(f"{rig.name} wears no cloth")
  if leadInProperty not in rig:
    raise KeyError(f"{rig.name} has no {leadInProperty}: the frames before the first in which it leaves the rest pose")
  leadIn = rig[leadInProperty]
  frameBefore = scene.frame_current
  started = time.perf_counter()
  try:
    positions = run(clothes, list(range(firstFrame - leadIn, lastFrame + 1)))
  finally:
    scene.frame_set(frameBefore)
  secondsPerFrame = (time.perf_counter() - started) / (lastFrame - firstFrame + 1 + leadIn)
  for garment in clothes:
    kept = positions[garment.name][leadIn:]
    path = cacheFile(garment)
    with open(path, "wb") as cacheOut:
      cacheOut.write(struct.pack("<12siiffi", b"POINTCACHE2", 1, len(garment.data.vertices), 0.0, 1.0, len(kept)))
      for flat in kept:
        cacheOut.write(flat.tobytes())
    cache = garment.modifiers["Cache"]
    cache.filepath = str(path)
    cache.frame_start = firstFrame
    cache.show_viewport = True
    cache.show_render = True
  return secondsPerFrame
