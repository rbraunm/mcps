"""Poses a person on the shared skeleton from a few controls: where the hips, hands and feet are and how the trunk turns."""
import math
from mathutils import Matrix, Vector

spineBones = ("spine05", "spine04", "spine03", "spine02", "spine01")
neckShares = (("neck01", 0.2), ("neck02", 0.4), ("neck03", 0.6), ("head", 1.0))
fingerBends = (70.0, 85.0, 60.0)
thumbBends = (25.0, 35.0, 50.0)
limbTargets = ("handL", "handR", "footL", "footR")


def turning(angles):
  """Rotation in figure space from degrees: pitch forward, roll to the person's left, yaw to the person's left."""
  pitch, roll, yaw = (math.radians(angle) for angle in angles)
  return Matrix.Rotation(yaw, 3, "Z") @ Matrix.Rotation(pitch, 3, "X") @ Matrix.Rotation(roll, 3, "Y")


def hipsTurning(angles):
  """As turning, with a fourth angle: a twist about the body's own length, made first, so a lying body can roll."""
  pitch, roll, yaw, twist = angles
  return turning((pitch, roll, yaw)) @ Matrix.Rotation(math.radians(twist), 3, "Z")


def placed(rotation, position):
  matrix = rotation.to_4x4()
  matrix.translation = position
  return matrix


def placeMatrix(place):
  x, y, heading = place
  return Matrix.Translation((x, y, 0.0)) @ Matrix.Rotation(math.radians(heading), 4, "Z")


class Figure:
  def __init__(self, rig, missing):
    self.rig = rig
    self.missing = set(missing)
    self.rest = {bone.name: bone.matrix_local.copy() for bone in rig.data.bones}
    self.parents = {bone.name: bone.parent.name if bone.parent else None for bone in rig.data.bones}
    self.overreaches = []
    self.lastTurns = {}
    for poseBone in rig.pose.bones:
      poseBone.rotation_mode = "QUATERNION"

  def restControls(self, place):
    controls = {"place": list(place), "hips": [0.0, 0.0, 0.0], "hipsTurn": [0.0, 0.0, 0.0, 0.0], "spine": [0.0, 0.0, 0.0], "neck": [0.0, 0.0, 0.0]}
    world = placeMatrix(place)
    for side, sign in (("L", 1.0), ("R", -1.0)):
      controls[f"hand{side}"] = list(world @ self.rest[f"wrist.{side}"].translation)
      controls[f"foot{side}"] = list(world @ self.rest[f"foot.{side}"].translation)
      controls[f"elbow{side}"] = [0.2 * sign, 1.0, 0.0]
      controls[f"knee{side}"] = [0.0, -1.0, 0.0]
      controls[f"footTurn{side}"] = [0.0, 0.0, 0.0]
      controls[f"wrist{side}"] = [0.0, 0.0, 0.0]
      controls[f"forearmTwist{side}"] = 0.0
      controls[f"shrug{side}"] = [0.0, 0.0, 0.0]
      controls[f"fingers{side}"] = 0.0
      controls[f"thumb{side}"] = 0.0
    return controls

  def worldTargets(self, controls):
    """Hand and foot targets of a pose, given in figure space, as world points for the pose's own place."""
    world = placeMatrix(controls["place"])
    ankleHeight = {side: self.rest[f"foot.{side}"].translation.z for side in "LR"}
    targets = {}
    for side, sign in (("L", 1.0), ("R", -1.0)):
      hand = controls[f"hand{side}"]
      targets[f"hand{side}"] = list(world @ (self.hanging(side, sign) if hand == "hang" else Vector(hand)))
      x, y, lift = controls[f"foot{side}"]
      targets[f"foot{side}"] = list(world @ Vector((x, y, ankleHeight[side] + lift)))
    return targets

  def hanging(self, side, sign):
    """Where the wrist is when the arm hangs at the side, in figure space."""
    shoulder = self.rest[f"upperarm01.{side}"].translation
    elbow = self.rest[f"lowerarm01.{side}"].translation
    wrist = self.rest[f"wrist.{side}"].translation
    reach = (elbow - shoulder).length + (wrist - elbow).length
    return shoulder + Vector((sign * 0.155 * reach, -0.04, -0.97 * reach))

  def matrixOf(self, pose, name):
    if name in pose:
      return pose[name]
    parent = self.parents[name]
    if parent is None:
      return self.rest[name]
    return self.matrixOf(pose, parent) @ self.rest[parent].inverted() @ self.rest[name]

  def carried(self, pose, name, turn):
    pose[name] = placed(turn @ self.rest[name].to_3x3(), self.matrixOf(pose, name).translation)

  def solveLimb(self, pose, frame, label, startName, middleName, endName, target, parentTurn, poleHint):
    start = self.matrixOf(pose, startName).translation
    upperRest = self.rest[middleName].translation - self.rest[startName].translation
    lowerRest = self.rest[endName].translation - self.rest[middleName].translation
    upperLength, lowerLength = upperRest.length, lowerRest.length
    reach = target - start
    distance = reach.length
    longest = upperLength + lowerLength - 0.002
    shortest = abs(upperLength - lowerLength) + 0.002
    if distance > longest or distance < shortest:
      self.overreaches.append((frame, label, round(distance - longest if distance > longest else distance - shortest, 3)))
      distance = min(max(distance, shortest), longest)
    along = reach.normalized()
    pole = parentTurn @ Vector(poleHint)
    sideways = pole - pole.dot(along) * along
    if sideways.length < 1e-5:
      raise ValueError(f"frame {frame} {label}: the bend hint {poleHint} points along the limb")
    sideways.normalize()
    cosine = (upperLength ** 2 + distance ** 2 - lowerLength ** 2) / (2 * upperLength * distance)
    cosine = min(max(cosine, -1.0), 1.0)
    middle = start + along * (upperLength * cosine) + sideways * (upperLength * math.sqrt(1 - cosine ** 2))
    end = start + along * distance
    upperTurn = (parentTurn @ upperRest).rotation_difference(middle - start).to_matrix() @ parentTurn
    lowerTurn = (upperTurn @ lowerRest).rotation_difference(end - middle).to_matrix() @ upperTurn
    pose[startName] = placed(upperTurn @ self.rest[startName].to_3x3(), start)
    pose[middleName] = placed(lowerTurn @ self.rest[middleName].to_3x3(), middle)
    return lowerTurn, end

  def solve(self, controls, frame):
    """Armature-space matrices of the controlled bones, and local turns of the fingers."""
    pose = {}
    fingers = {}
    toFigure = placeMatrix(controls["place"]).inverted()
    hipsTurn = hipsTurning(controls["hipsTurn"])
    pose["root"] = placed(hipsTurn @ self.rest["root"].to_3x3(), self.rest["root"].translation + Vector(controls["hips"]))
    for index, name in enumerate(spineBones):
      share = (index + 1) / len(spineBones)
      self.carried(pose, name, hipsTurn @ turning([angle * share for angle in controls["spine"]]))
    chestTurn = hipsTurn @ turning(controls["spine"])
    for name, share in neckShares:
      self.carried(pose, name, chestTurn @ turning([angle * share for angle in controls["neck"]]))
    for side in "LR":
      self.carried(pose, f"clavicle.{side}", chestTurn @ turning(controls[f"shrug{side}"]))
      target = toFigure @ Vector(controls[f"hand{side}"])
      lowerTurn, wristPoint = self.solveLimb(pose, frame, f"hand{side}", f"upperarm01.{side}", f"lowerarm01.{side}", f"wrist.{side}", target, chestTurn, controls[f"elbow{side}"])
      forearm = wristPoint - pose[f"lowerarm01.{side}"].translation
      handTurn = Matrix.Rotation(math.radians(controls[f"forearmTwist{side}"]), 3, forearm.normalized()) @ lowerTurn
      self.carried(pose, f"lowerarm02.{side}", handTurn)
      bend, sideways, twist = (math.radians(angle) for angle in controls[f"wrist{side}"])
      local = Matrix.Rotation(twist, 3, "Y") @ Matrix.Rotation(bend, 3, "X") @ Matrix.Rotation(sideways, 3, "Z")
      pose[f"wrist.{side}"] = placed(handTurn @ self.rest[f"wrist.{side}"].to_3x3() @ local, wristPoint)
      if f"hand.{side}" not in self.missing:
        for finger in range(1, 6):
          curl = controls[f"thumb{side}"] if finger == 1 else controls[f"fingers{side}"]
          for joint, bend in enumerate(thumbBends if finger == 1 else fingerBends, start=1):
            fingers[f"finger{finger}-{joint}.{side}"] = curl * bend
      target = toFigure @ Vector(controls[f"foot{side}"])
      lowerTurn, anklePoint = self.solveLimb(pose, frame, f"foot{side}", f"upperleg01.{side}", f"lowerleg01.{side}", f"foot.{side}", target, hipsTurn, controls[f"knee{side}"])
      footTurn = controls[f"footTurn{side}"]
      pose[f"foot.{side}"] = placed((lowerTurn if footTurn == "shin" else turning(footTurn)) @ self.rest[f"foot.{side}"].to_3x3(), anklePoint)
    return pose, fingers

  def key(self, controls, frame):
    pose, fingers = self.solve(controls, frame)
    x, y, heading = controls["place"]
    self.rig.location = (x, y, 0.0)
    self.rig.rotation_euler = (0.0, 0.0, math.radians(heading))
    self.rig.keyframe_insert("location", frame=frame)
    self.rig.keyframe_insert("rotation_euler", frame=frame)
    for name in sorted(pose, key=lambda bone: self.depth(bone)):
      parent = self.parents[name]
      if parent is None:
        basis = self.rest[name].inverted() @ pose[name]
      else:
        basis = (self.matrixOf(pose, parent) @ self.rest[parent].inverted() @ self.rest[name]).inverted() @ pose[name]
      poseBone = self.rig.pose.bones[name]
      self.keyTurn(poseBone, basis.to_quaternion(), frame)
      if parent is None:
        poseBone.location = basis.translation
        poseBone.keyframe_insert("location", frame=frame)
    for name, degrees in fingers.items():
      self.keyTurn(self.rig.pose.bones[name], Matrix.Rotation(math.radians(degrees), 3, "X").to_quaternion(), frame)

  def keyTurn(self, poseBone, turn, frame):
    last = self.lastTurns.get(poseBone.name)
    if last is not None and last.dot(turn) < 0:
      turn.negate()
    self.lastTurns[poseBone.name] = turn.copy()
    poseBone.rotation_quaternion = turn
    poseBone.keyframe_insert("rotation_quaternion", frame=frame)

  def depth(self, name):
    count = 0
    while self.parents[name] is not None:
      name = self.parents[name]
      count += 1
    return count
