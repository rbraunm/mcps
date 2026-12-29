"""The body below the jaw as drawings have it: named poses for the fingers, flat planes along the fingers and the palm, large shadow shapes on the rest."""
import math
import numpy
from mathutils import Matrix, Vector
from . import bodySliders, makehuman
from .shape import smoothStep

planeSharpness = 3.0
palmRounds, bodyRounds = 14, 16
# Neighbours must differ by more than the picture's part step, and the ramp from the palm must stay under it from one pixel to the next.
partShifts = {1: 0.024, 2: 0.009, 3: -0.009, 4: 0.009, 5: -0.009}
# Per finger from the thumb to the little one: the bends of its three joints toward the palm, then how far its root turns toward the thumb, in degrees.
poses = {
  "flat": ((0, 0, 0, 0), (0, 2, 2, -4), (0, 2, 2, 0), (0, 2, 2, 5), (0, 2, 2, 10)),
  "relaxed": ((10, 6, 10, 0), (10, 21, 12, -15), (13, 23, 14, 0), (16, 26, 15, 8), (20, 28, 16, 17)),
  "palm": ((-6, 4, 14, 0), (6, 24, 20, -2), (14, 26, 22, 0), (22, 26, 22, 3), (26, 28, 24, 6)),
  "offered": ((-20, 6, 24, 0), (-2, 34, 16, 1), (2, 38, 18, -3), (8, 41, 19, -8), (17, 44, 21, -14)),
  "reach": ((-8, 4, 22, 0), (-4, 28, 24, 6), (2, 22, 20, 1), (6, 28, 24, -3), (6, 32, 26, -9)),
  "fist": ((8, 24, 30, 0), (27, 98, 58, -11), (31, 100, 60, 0), (35, 102, 60, 7), (39, 100, 60, 14)),
}


def drawingControl(side, pose):
  """The rig's property that says how much of what is drawn for a pose shows on a hand."""
  return f"hand.{side}.{pose}"


class HandBones:
  """The turning axes of a hand's finger joints on the rig at rest."""

  def __init__(self, rig, side):
    self.rig = rig
    self.side = side
    rest = lambda name: numpy.array(rig.data.bones[f"{name}.{side}"].head_local)
    tip = lambda name: numpy.array(rig.data.bones[f"{name}.{side}"].tail_local)
    wrist = rest("wrist")
    out = (rest("finger3-1") + rest("finger4-1")) / 2.0 - wrist
    across = rest("finger2-1") - rest("finger5-1")
    back = numpy.cross(out, across)
    if back @ (rest("finger3-2") - (rest("finger3-1") + tip("finger3-3")) / 2.0) < 0.0:
      back = -back
    self.back = back / numpy.linalg.norm(back)
    self.across = across / numpy.linalg.norm(across)
    self.little = rest("finger5-1")
    self.rest, self.tip = rest, tip

  def turning(self, finger, joint, bend, spread):
    """The joint's local turn for a bend toward the palm and a turn toward the thumb."""
    name = f"finger{finger}-{joint}"
    start, end = self.rest(name), self.tip(name)
    along = (end - start) / numpy.linalg.norm(end - start)
    inward = -self.back if finger != 1 else self.little - self.tip("finger1-3")
    axis = numpy.cross(along, inward)
    spreadAxis = numpy.cross(along, self.across)
    turn = Matrix.Rotation(math.radians(bend), 3, Vector(axis)) @ Matrix.Rotation(math.radians(spread), 3, Vector(spreadAxis))
    own = self.rig.data.bones[f"{name}.{self.side}"].matrix_local.to_3x3()
    return (own.inverted() @ turn @ own).to_quaternion()


def applyHand(rig, side, pose, frame=None):
  """Sets the fingers of one hand to a named pose, or to five fingers' angles as in poses, and keys them when a frame is given."""
  drawings = {control: 0.0 for control in rig.keys() if control.startswith(f"hand.{side}.")}
  if isinstance(pose, str):
    if pose not in poses:
      raise KeyError(f"there is no hand pose {pose!r}; the poses are {sorted(poses)}")
    if drawingControl(side, pose) in drawings:
      drawings[drawingControl(side, pose)] = 1.0
    pose = poses[pose]
  for control, amount in drawings.items():
    rig[control] = amount
    if frame is not None:
      rig.keyframe_insert(f'["{control}"]', frame=frame)
  bones = HandBones(rig, side)
  for finger, (*bends, spread) in enumerate(pose, start=1):
    for joint, bend in enumerate(bends, start=1):
      bone = rig.pose.bones[f"finger{finger}-{joint}.{side}"]
      bone.rotation_mode = "QUATERNION"
      bone.rotation_quaternion = bones.turning(finger, joint, bend, spread if joint == 1 else 0.0)
      if frame is not None:
        bone.keyframe_insert("rotation_quaternion", frame=frame)


def fingerParts(figure):
  """Gives each finger its own part number, growing softly from nothing at its root, so the picture draws a line where two fingers lie side by side."""
  mesh = figure.body.data
  shift = numpy.zeros(len(mesh.vertices))
  for side in bodySliders.sideLetters:
    hand = bodySliders.Hand(figure.shape, side)
    for finger in (bodySliders.thumb, *bodySliders.fingers):
      own, beyond, along, _, _ = hand.piece(finger, 1)
      shift += (beyond + own * smoothStep(0.0, 1.0, along)) * partShifts[finger]
  mesh.attributes.new("partShift", "FLOAT", "POINT").data.foreach_set("value", shift)


def evened(figure, normals, rounds):
  """Vertex normals averaged with their neighbours' this many times."""
  edges = numpy.array(sorted(figure.topology.edgeFaces), dtype=numpy.int64)
  for _ in range(rounds):
    gathered = normals.copy()
    numpy.add.at(gathered, edges[:, 0], normals[edges[:, 1]])
    numpy.add.at(gathered, edges[:, 1], normals[edges[:, 0]])
    normals = gathered / numpy.maximum(numpy.linalg.norm(gathered, axis=1), 1e-9)[:, None]
  return normals


def drawnNormals(figure):
  """Evens the normals of trunk and limbs, so the shadow runs in large sure shapes, and turns those of the hands toward the nearest of a finger's or the palm's few flat sides, so light and shade part along straight lines."""
  mesh = figure.body.data
  corners = numpy.empty(len(mesh.loops) * 3)
  mesh.corner_normals.foreach_get("vector", corners)
  corners = corners.reshape(-1, 3)
  vertices = numpy.empty(len(mesh.loops), dtype=numpy.int32)
  mesh.loops.foreach_get("vertex_index", vertices)
  plain = numpy.empty(len(mesh.vertices) * 3)
  mesh.vertices.foreach_get("normal", plain)
  plain = plain.reshape(-1, 3)
  palmNormals, bodyNormals = evened(figure, plain, palmRounds), evened(figure, plain, bodyRounds)
  aside = sum(makehuman.boneMask(len(plain), makehuman.boneFamily(root)) for root in ("neck01", "wrist.L", "wrist.R", "foot.L", "foot.R"))
  share = 1.0 - numpy.clip(aside, 0.0, 1.0)[vertices][:, None]
  corners = corners * (1.0 - share) + bodyNormals[vertices] * share
  corners /= numpy.linalg.norm(corners, axis=1)[:, None]
  for side in bodySliders.sideLetters:
    value = figure.who.sliders.get("handPlanes", 0.0) + figure.who.sliders.get(f"handPlanes.{side}", 0.0)
    if value <= 0.0:
      continue
    hand = bodySliders.Hand(figure.shape, side)
    share = numpy.clip(hand.palm * value, 0.0, 1.0)[vertices][:, None]
    corners = corners * (1.0 - share) + palmNormals[vertices] * share
    corners /= numpy.linalg.norm(corners, axis=1)[:, None]
    for weights, axes in hand.solids():
      weights = numpy.clip(weights * value, 0.0, 1.0)
      touched = numpy.nonzero(weights[vertices] > 0.01)[0]
      own = corners[touched] @ axes.T
      flat = numpy.sign(own) * numpy.abs(own) ** planeSharpness
      flat = flat / numpy.linalg.norm(flat, axis=1)[:, None] @ axes
      share = weights[vertices[touched]][:, None]
      mixed = corners[touched] * (1.0 - share) + flat * share
      corners[touched] = mixed / numpy.linalg.norm(mixed, axis=1)[:, None]
  mesh.normals_split_custom_set(corners.tolist())
