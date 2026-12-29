import math
import struct
import bpy
import numpy
from common import workFolders

stepsPerFrame = 4
pinnedNodes = 2
stiffFrequency = 10.0
gustAttack = 0.15
flutterFrequency = 3.1
flutterDepth = 0.5
goldenAngle = 2.399963
floorMargin = 0.01
lagLimit = 0.6
cacheModifier = "swing"


def swing(rig, firstFrame, lastFrame, gusts=(), floorHeight=0.0):
  """Bakes how <who>.hair lags, bends and settles behind the head over a frame range, into a point cache the hair plays."""
  who = rig.name.removesuffix(".rig")
  hair = bpy.data.objects.get(f"{who}.hair")
  if hair is None:
    raise ValueError(f"{who} has no hair to swing")
  if lastFrame <= firstFrame:
    raise ValueError(f"frames {firstFrame} to {lastFrame} are no range")
  for gust in gusts:
    unknown = set(gust) - {"frame", "frames", "direction", "speed"}
    if unknown:
      raise ValueError(f"gust has unknown parameters {sorted(unknown)}")
  settings = hair["swing"]
  scene = bpy.context.scene
  cacheName = scene.get("cacheName")
  if not cacheName:
    raise ValueError("the scene has no custom property cacheName to name its cache folder")
  mesh = hair.data
  pointCount = len(mesh.vertices)
  rest = numpy.empty(pointCount * 3)
  mesh.vertices.foreach_get("co", rest)
  rest = rest.reshape(-1, 3)
  lockOf = numpy.empty(pointCount, dtype=numpy.int32)
  nodeOf = numpy.empty(pointCount, dtype=numpy.int32)
  mesh.attributes["lock"].data.foreach_get("value", lockOf)
  mesh.attributes["lockNode"].data.foreach_get("value", nodeOf)
  drawn = numpy.empty(pointCount, dtype=bool)
  mesh.attributes["drawn"].data.foreach_get("value", drawn)
  inLock = lockOf >= 0
  spines = inLock & ~drawn
  lockCount = int(lockOf.max()) + 1
  nodeCount = int(nodeOf.max()) + 1
  restNodes = numpy.zeros((lockCount, nodeCount, 3))
  members = numpy.zeros((lockCount, nodeCount, 1))
  numpy.add.at(restNodes, (lockOf[spines], nodeOf[spines]), rest[spines])
  numpy.add.at(members, (lockOf[spines], nodeOf[spines]), 1.0)
  restNodes /= members
  cap = rest[~inLock & ~drawn]
  skullCentre = (cap.min(axis=0) + cap.max(axis=0)) / 2
  skullAxes = (cap.max(axis=0) - cap.min(axis=0)) / 2
  radius = skullAxes[0]
  shallowest = numpy.minimum(1.0, numpy.linalg.norm((restNodes - skullCentre) / skullAxes, axis=2, keepdims=True))
  strides = numpy.linalg.norm(restNodes[:, 1:] - restNodes[:, :-1], axis=2)
  alongs = numpy.concatenate([numpy.zeros((lockCount, 1)), numpy.cumsum(strides, axis=1)], axis=1)
  loose = numpy.clip(alongs / (settings["looseLength"] * radius), 0.0, 1.0)[:, :, None]
  pull = (2 * math.pi * stiffFrequency ** (1.0 - loose) * settings["frequency"] ** loose) ** 2
  resistance = 2 * settings["damping"] * numpy.sqrt(pull)
  phases = (numpy.arange(lockCount) * goldenAngle)[:, None, None]
  timeStep = 1.0 / (scene.render.fps * stepsPerFrame)

  def headAt(frame):
    scene.frame_set(frame)
    return numpy.array(hair.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world)

  def goalsUnder(head):
    turn = head[:3, :3]
    goals = restNodes @ turn.T + head[:3, 3]
    down = numpy.array((0.0, 0.0, -1.0))
    headDown = turn @ down
    headDown /= numpy.linalg.norm(headDown)
    return goals + (down - headDown) * settings["sag"] * loose * loose * alongs[:, :, None]

  head = headAt(firstFrame)
  goals = goalsUnder(head)
  places = goals.copy()
  speeds = numpy.zeros_like(places)
  samples = [rest.astype(numpy.float32)]
  for frame in range(firstFrame + 1, lastFrame + 1):
    earlierGoals = goals
    head = headAt(frame)
    goals = goalsUnder(head)
    for step in range(1, stepsPerFrame + 1):
      share = step / stepsPerFrame
      moment = (frame - 1 + share) / scene.render.fps
      aims = earlierGoals + (goals - earlierGoals) * share
      push = pull * (aims - places) - resistance * speeds
      for gust in gusts:
        passed = (frame - 1 + share - gust["frame"]) / gust["frames"]
        if 0.0 <= passed <= 1.0:
          strength = passed / gustAttack if passed < gustAttack else (1.0 - passed) / (1.0 - gustAttack)
          flutter = 1.0 + flutterDepth * numpy.sin(2 * math.pi * flutterFrequency * moment + phases)
          wind = numpy.array(gust["direction"], dtype=float)
          wind *= gust["speed"] * strength / numpy.linalg.norm(wind)
          push += settings["drag"] * loose * flutter * (wind - speeds)
      speeds += push * timeStep
      moved = places + speeds * timeStep
      moved[:, :pinnedNodes] = aims[:, :pinnedNodes]
      for node in range(pinnedNodes, nodeCount):
        local = (moved[:, node] - head[:3, 3]) @ head[:3, :3]
        scaled = (local - skullCentre) / skullAxes
        depth = numpy.linalg.norm(scaled, axis=1, keepdims=True)
        local = numpy.where(depth < shallowest[:, node], skullCentre + scaled / numpy.maximum(depth, 1e-9) * shallowest[:, node] * skullAxes, local)
        moved[:, node] = local @ head[:3, :3].T + head[:3, 3]
        moved[:, node, 2] = numpy.maximum(moved[:, node, 2], floorHeight + floorMargin)
        link = moved[:, node] - moved[:, node - 1]
        moved[:, node] = moved[:, node - 1] + link / numpy.linalg.norm(link, axis=1, keepdims=True) * strides[:, node - 1, None]
      offsets = moved - aims
      offsets[:, 1:-1] = (offsets[:, :-2] + 2 * offsets[:, 1:-1] + offsets[:, 2:]) / 4
      offsets *= numpy.minimum(1.0, lagLimit * alongs[:, :, None] / numpy.maximum(numpy.linalg.norm(offsets, axis=2, keepdims=True), 1e-9))
      moved = aims + offsets
      speeds = (moved - places) / timeStep
      places = moved
    localNodes = (places - head[:3, 3]) @ numpy.linalg.inv(head[:3, :3]).T
    samples.append(pointsOn(localNodes, restNodes, rest, lockOf, nodeOf, inLock))
  folder = workFolders.workFolder("cache") / cacheName / who
  folder.mkdir(parents=True, exist_ok=True)
  cachePath = folder / "hair.pc2"
  with open(cachePath, "wb") as cacheFile:
    cacheFile.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, pointCount, float(firstFrame), 1.0, len(samples)))
    for sample in samples:
      cacheFile.write(sample.tobytes())
  modifier = hair.modifiers.get(cacheModifier) or hair.modifiers.new(cacheModifier, "MESH_CACHE")
  hair.modifiers.move(hair.modifiers.find(cacheModifier), 0)
  modifier.cache_format = "PC2"
  modifier.filepath = str(cachePath)
  modifier.frame_start = firstFrame
  modifier.interpolation = "NONE"
  modifier.time_mode = "FRAME"
  modifier.play_mode = "SCENE"
  modifier.deform_mode = "OVERWRITE"
  return cachePath


def tangents(nodes):
  along = numpy.empty_like(nodes)
  along[:, 1:-1] = nodes[:, 2:] - nodes[:, :-2]
  along[:, 0] = nodes[:, 1] - nodes[:, 0]
  along[:, -1] = nodes[:, -1] - nodes[:, -2]
  return along / numpy.linalg.norm(along, axis=2, keepdims=True)


def pointsOn(nodes, restNodes, rest, lockOf, nodeOf, inLock):
  """The mesh's points when every section rides its node, turned the least way from the node's resting direction to its present one."""
  before = tangents(restNodes)
  after = tangents(nodes)
  axis = numpy.cross(before, after)
  cosine = numpy.sum(before * after, axis=2)[:, :, None, None]
  skew = numpy.zeros(axis.shape[:2] + (3, 3))
  skew[:, :, 0, 1] = -axis[:, :, 2]
  skew[:, :, 0, 2] = axis[:, :, 1]
  skew[:, :, 1, 0] = axis[:, :, 2]
  skew[:, :, 1, 2] = -axis[:, :, 0]
  skew[:, :, 2, 0] = -axis[:, :, 1]
  skew[:, :, 2, 1] = axis[:, :, 0]
  turns = numpy.eye(3) + skew + skew @ skew / (1.0 + numpy.maximum(cosine, -0.999))
  points = rest.copy()
  locks = lockOf[inLock]
  sections = nodeOf[inLock]
  offsets = rest[inLock] - restNodes[locks, sections]
  points[inLock] = nodes[locks, sections] + numpy.einsum("pij,pj->pi", turns[locks, sections], offsets)
  return points.astype(numpy.float32)
