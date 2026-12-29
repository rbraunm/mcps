import contextlib
import struct
import time
import bpy
import numpy
from mathutils import Vector
from common import workFolders
from . import cloth
from .coat import CoatSurface

cacheNameProperty = "cacheName"
windPerSpeed = 24000.0
gustNoise = 0.3


def cacheFile(scene, garment):
  """Where a garment's simulated frames are kept: one folder per scene, named by the scene's cacheName property."""
  if cacheNameProperty not in scene:
    raise KeyError(f"the scene has no {cacheNameProperty} property to name its folder of cloth caches")
  who, dot, garmentName = garment.name.partition(".")
  folder = workFolders.workFolder("cache") / scene[cacheNameProperty] / who
  folder.mkdir(parents=True, exist_ok=True)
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
    hung = positions[garment.name][-1]
    garment.data.shape_keys.key_blocks["worn"].data.foreach_set("co", hung)
    garment.data.update()
    shown = garment["shown"]
    surface = CoatSurface(garment, shown)
    for item, points in zip(surface.items, surface.points(hung.reshape(-1, 3))):
      item.data.vertices.foreach_set("co", points.reshape(-1))
      item.data.update()


@contextlib.contextmanager
def blowing(rig, gusts):
  """Wind for the length of a simulation: each gust is full within two frames of its first and gone after its last. It
  blows only on the lee side of the hips: on the other side it would press the cloth through the legs."""
  made = []
  try:
    for gust in gusts:
      wind = bpy.data.objects.new("tailoring.gust", None)
      bpy.context.scene.collection.objects.link(wind)
      made.append(wind)
      wind.rotation_euler = Vector(gust["direction"]).to_track_quat("Z", "Y").to_euler()
      if wind.field is None:
        with bpy.context.temp_override(object=wind, active_object=wind):
          bpy.ops.object.forcefield_toggle()
      wind.field.type = "WIND"
      wind.field.z_direction = "POSITIVE"
      hips = wind.constraints.new("COPY_LOCATION")
      hips.target = rig
      hips.subtarget = "root"
      wind.field.noise = gustNoise * gust["speed"] * windPerSpeed
      first, last = gust["frame"], gust["frame"] + gust["frames"]
      for frame, share in ((first, 0.0), (first + 2, 1.0), (first + 0.6 * gust["frames"], 0.8), (last, 0.0)):
        wind.field.strength = share * gust["speed"] * windPerSpeed
        wind.field.keyframe_insert("strength", frame=frame)
    yield
  finally:
    for wind in made:
      bpy.data.objects.remove(wind)


def simulate(rig, firstFrame, lastFrame, gusts=()):
  """Simulates a person's cloth over the frames, from its hung shape on the first, and bakes what is shown of it to the
  scene's cache folder. A gust has a first frame, a number of frames, a direction in the world and a speed in metres a
  second. Returns the seconds one frame cost."""
  scene = bpy.context.scene
  clothes = cloth.clothGarments(rig)
  if not clothes:
    raise LookupError(f"{rig.name} wears no cloth")
  frameBefore = scene.frame_current
  started = time.perf_counter()
  try:
    with blowing(rig, gusts):
      positions = run(clothes, list(range(firstFrame, lastFrame + 1)))
  finally:
    scene.frame_set(frameBefore)
  for garment in clothes:
    shown = garment["shown"]
    surface = CoatSurface(garment, shown)
    items = surface.items
    files = [open(cacheFile(scene, item), "wb") for item in items]
    try:
      for item, cacheOut in zip(items, files):
        cacheOut.write(struct.pack("<12siiffi", b"POINTCACHE2", 1, len(item.data.vertices), 0.0, 1.0, len(positions[garment.name])))
      for flat in positions[garment.name]:
        for points, cacheOut in zip(surface.points(flat.reshape(-1, 3)), files):
          cacheOut.write(points.astype(numpy.float32).tobytes())
    finally:
      for cacheOut in files:
        cacheOut.close()
    for item in items:
      cache = item.modifiers["Cache"]
      cache.filepath = str(cacheFile(scene, item))
      cache.frame_start = firstFrame
      cache.show_viewport = True
      cache.show_render = True
  return (time.perf_counter() - started) / (lastFrame - firstFrame + 1)
