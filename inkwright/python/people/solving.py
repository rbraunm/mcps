"""From what a pose means to where every joint of a person is: x to the right of the stage, y down, z away from the viewer,
the ground at 0. Bones keep their length and joints their limits; what cannot be is refused and says by how much."""
import math
import re

import numpy

from artwork.curves import DrawingError
from people.model import Hand, forced

up = numpy.array([0.0, -1.0, 0.0])
sides = ("left", "right")
straightest = 0.995
swivels = numpy.radians(numpy.arange(0, 360, 5))
facings = {"viewer": 0, "right": 90, "away": 180, "left": -90}
placePattern = re.compile(r"\A([A-Za-z]+)(?:\+(-?[\d.]+),(-?[\d.]+),(-?[\d.]+))?\Z")
ways = {"forward": (1, 0, 0), "back": (-1, 0, 0), "up": (0.3, 1, 0), "down": (0.5, -1, 0), "left": (0, 0, 1), "right": (0, 0, -1)}
spread = 14


class Unreachable(DrawingError):
  pass


def unit(vector):
  return vector / numpy.linalg.norm(vector)


def turned(axis, angle):
  """The matrix of a turn about an axis, an angle in degrees, clockwise seen along the axis."""
  x, y, z = unit(axis)
  cross = numpy.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
  radians = math.radians(angle)
  return numpy.eye(3) + math.sin(radians) * cross + (1 - math.cos(radians)) * cross @ cross


def frameOf(angle):
  """Forward, up and left of one who faces an angle from the viewer to the right, as rows."""
  radians = math.radians(angle)
  return numpy.array([[math.sin(radians), 0, -math.cos(radians)], up, [math.cos(radians), 0, math.sin(radians)]])


def angleBetween(first, second):
  return math.degrees(math.acos(numpy.clip(unit(first) @ unit(second), -1, 1)))


def within(what, value, low, high):
  if not low - 1e-6 <= value <= high + 1e-6:
    over = low - value if value < low else value - high
    raise Unreachable(f"{what} would be {value:.0f} degrees, {over:.0f} more than it goes ({low:g} to {high:g})")


class Body:
  """A person in one pose: joints by name, and the frames (forward, up, left as rows) of stage, pelvis, chest and head."""

  def __init__(self, person, pose):
    self.person = person
    self.pose, self.shrug, self.lift = forced(pose, person.limits)
    self.joints, self.frames = {}, {}
    self.stand()
    self.holdTrunk()
    self.turnHead()
    for side in sorted(sides, key=lambda side: self.leansOn(side)):
      self.reach(side)
    if self.pose.tips or self.pose.rolls or self.pose.lifts:
      self.layDown()

  def layDown(self):
    """Tips the whole of him and lets him down until he touches the ground."""
    stage = self.frames["stage"]
    whole = turned(numpy.cross(up, stage[2]), self.pose.rolls) @ turned(numpy.cross(up, stage[0]), -self.pose.tips)
    about = self.joints["pelvis"] * (1, 0, 1)
    self.joints = {name: whole @ (spot - about) + about for name, spot in self.joints.items()}
    self.frames = {name: frame if name == "stage" else frame @ whole.T for name, frame in self.frames.items()}
    reach = {"pelvis": 0.42, "loin": 0.4, "neck": 0.4, "head": 0.5, "leftShoulder": 0.32, "rightShoulder": 0.32}
    lowest = max(spot[1] + reach.get(name, 0.14) for name, spot in self.joints.items())
    middle = self.joints["pelvis"] * (1, 0, 1) - about if abs(self.pose.tips) > 45 else 0
    self.joints = {name: spot - (0, lowest + self.pose.lifts, 0) - middle for name, spot in self.joints.items()}

  def stand(self):
    person, pose, bones = self.person, self.pose, self.person.bones
    facing = facings[pose.facing] if isinstance(pose.facing, str) else pose.facing
    self.facing = facing
    stage = self.frames["stage"] = frameOf(facing)
    within("the hips' turn from the way he faces", pose.hips, -person.limits.hipTurn, person.limits.hipTurn)
    level = frameOf(facing + pose.hips)
    ankles = {}
    for side in sides:
      foot = pose.feet.get(side)
      outward = 1 if side == "left" else -1
      at = foot.at if foot and foot.at else (0, outward * bones.hip * 1.15)
      toes = foot.toes if foot and foot.toes is not None else pose.hips * 0.6 + outward * spread
      way = frameOf(facing + toes)[0]
      lift, high = (foot.heel, foot.up) if foot else (0, 0)
      # A lifted heel turns the foot about its ball, which stays where it stood.
      ball = stage[0] * at[0] + stage[2] * at[1] + way * bones.foot + up * (high + 0.1)
      tilt = turned(numpy.cross(up, way), lift)
      ankles[side] = ball + tilt @ (-way * bones.foot + up * (bones.ankle - 0.1))
      self.joints |= {f"{side}Ankle": ankles[side], f"{side}Ball": ball, f"{side}Heel": ball + tilt @ (-way * (bones.foot + bones.heel) + up * 0.06),
        f"{side}Toe": ball + way * bones.toes - up * 0.02}
      self.frames[f"{side}Foot"] = numpy.array([way, up, numpy.cross(up, way)])
    lean = turned(numpy.cross(up, stage[0]), pose.lean[0] * 0.35) @ turned(numpy.cross(up, stage[2]), pose.lean[1] * 0.35)
    pelvis = self.frames["pelvis"] = level @ lean.T
    middle = (ankles["left"] + ankles["right"]) / 2 + stage[0] * pose.pelvis.forward + stage[2] * pose.pelvis.left
    longest, heights = (bones.thigh + bones.shin) * straightest, []
    for side in sides:
      offset = pelvis[2] * bones.hip * (1 if side == "left" else -1)
      aside = math.hypot(*(middle + offset - ankles[side])[[0, 2]])
      if aside > longest:
        raise Unreachable(f"the {side} foot stands {aside - longest:.2f} heads too far from the hip for the leg")
      heights.append(math.sqrt(longest ** 2 - aside ** 2) - ankles[side][1] + offset[1])
    if pose.pelvis.height is not None and pose.pelvis.height > min(heights):
      raise Unreachable(f"the hips would be {pose.pelvis.height - min(heights):.2f} heads higher than the legs allow")
    middle[1] = -(pose.pelvis.height if pose.pelvis.height is not None else min(heights) - pose.pelvis.sink)
    self.joints["pelvis"] = middle
    for side in sides:
      hip = self.joints[f"{side}Hip"] = middle + pelvis[2] * bones.hip * (1 if side == "left" else -1)
      foot = self.frames[f"{side}Foot"][0]
      self.joints[f"{side}Knee"] = self.hinge(f"{side} knee", hip, ankles[side], bones.thigh, bones.shin, foot + pelvis[0] * 0.5,
        person.limits.knee)

  def holdTrunk(self):
    person, pose, bones = self.person, self.pose, self.person.bones
    stage, limits = self.frames["stage"], person.limits
    within("the lean of the trunk", abs(pose.lean[0]), 0, limits.lean)
    within("the lean of the trunk aside", abs(pose.lean[1]), 0, limits.leanAside)
    within("the arch of the back", pose.arch, -limits.curl, limits.arch)
    within("the bend of the back aside", pose.bend, -limits.bend, limits.bend)
    within("the twist of the chest", pose.twist, -limits.twist, limits.twist)

    def leaned(forward, aside):
      return turned(numpy.cross(up, stage[0]), forward) @ turned(numpy.cross(up, stage[2]), aside)
    # An arched back bends where the chest looks, not where the action goes.
    level = frameOf(self.facing + pose.hips + pose.twist)
    whole = leaned(*pose.lean)
    arch = lambda share: turned(numpy.cross(whole @ up, whole @ level[2]), -share * pose.bend) @ turned(numpy.cross(whole @ up, whole @ level[0]), share * pose.arch)
    lower, upper = arch(0.5) @ whole, arch(-0.5) @ whole
    self.joints["loin"] = self.joints["pelvis"] + lower @ up * bones.loin
    self.joints["neck"] = self.joints["loin"] + upper @ up * bones.chest
    chest = self.frames["chest"] = level @ upper.T
    self.frames["waist"] = frameOf(self.facing + pose.hips + pose.twist / 2) @ lower.T
    down, out = bones.shoulder
    for side in sides:
      self.joints[f"{side}Shoulder"] = self.joints["neck"] - chest[1] * down + chest[2] * out * (1 if side == "left" else -1)

  def turnHead(self):
    chest, bones, limits = self.frames["chest"], self.person.bones, self.person.limits
    way = unit(self.lookedAt())
    if self.lift:
      # A head thrown back takes the look with it.
      level = unit(way - up * (way @ up))
      raised = min(85, math.degrees(math.asin(way @ up)) + self.lift)
      way = level * math.cos(math.radians(raised)) + up * math.sin(math.radians(raised))
    ahead, high, left = chest @ way
    rise = math.degrees(math.asin(numpy.clip(high, -1, 1)))
    turn = math.degrees(math.atan2(left, ahead)) if math.hypot(ahead, left) > 0.05 else 0
    within("the head's turn from the chest", turn, -limits.headTurn, limits.headTurn)
    within("the head's lift from the chest", rise, -limits.headDown, limits.headUp)
    level = turned(chest[1], turn) @ chest[0]
    within("the neck", self.pose.neck, -limits.neckBack, limits.neckForward)
    neck = turned(numpy.cross(level, chest[1]), rise * 0.45 - 14 - self.pose.neck) @ chest[1]
    self.joints["skull"] = self.joints["neck"] + neck * bones.neck
    aside = unit(numpy.cross(turned(numpy.cross(level, chest[1]), rise) @ chest[1], way))
    head = numpy.array([way, numpy.cross(way, aside), aside])
    self.frames["head"] = head @ turned(way, -self.pose.tilt).T
    self.joints["head"] = self.joints["skull"] + self.frames["head"][1] * 0.42 + self.frames["head"][0] * 0.14
    self.joints["face"] = self.joints["skull"] + self.frames["head"][1] * 0.24 + self.frames["head"][0] * 0.42

  def lookedAt(self):
    look, stage = self.pose.look, self.frames["stage"]
    if not isinstance(look, str):
      return numpy.array(look) @ stage
    if look == "viewer":
      return numpy.array([0.0, 0.0, -1.0])
    if look in ways:
      return numpy.array(ways[look]) @ stage
    raise DrawingError(f"he looks viewer, {', '.join(ways)} or along [forward, up, left], not {look!r}")

  def leansOn(self, side):
    """Whether a hand is placed by the other one, which then has to be there first."""
    hand = self.pose.hands.get(side)
    return hand is not None and (hand.elbow == "behind" or isinstance(hand.at, str) and hand.at.partition("+")[0] in ("otherHand", f"{other(side)}Hand"))

  def place(self, side, at):
    """Where a place of the stage or of the body lies."""
    if not isinstance(at, str):
      return numpy.array(at) @ self.frames["stage"]
    found = placePattern.match(at)
    chest, joints, outward = self.frames["chest"], self.joints, 1 if side == "left" else -1
    names = {"head": joints["head"], "face": joints["face"], "chest": joints["neck"] - chest[1] * 0.8 + chest[0] * 0.5,
      "belly": joints["loin"] - chest[1] * 0.3 + chest[0] * 0.42, "shoulder": joints[f"{side}Shoulder"],
      "otherShoulder": joints[f"{other(side)}Shoulder"], "hip": joints[f"{side}Hip"], "knee": joints[f"{side}Knee"],
      **{name[0].lower() + name[1:]: joint for name, joint in joints.items()}}
    if f"{other(side)}Wrist" in joints:
      names["otherHand"] = names[f"{other(side)}Hand"] = self.middleOf(other(side))
    if not found or found[1] not in names:
      raise DrawingError(f"there is no place {at!r}; the {side} hand knows {', '.join(sorted(names))}, with +forward,up,out after it")
    offset = numpy.array([float(number or 0) for number in found.groups()[1:]]) * (1, 1, outward)
    return names[found[1]] + offset @ chest

  def middleOf(self, side):
    return self.joints[f"{side}Wrist"] + self.frames[f"{side}Hand"][0] * self.person.bones.hand / 2

  def reach(self, side):
    bones, limits, chest = self.person.bones, self.person.limits, self.frames["chest"]
    outward = 1 if side == "left" else -1
    hand = self.pose.hands.get(side) or Hand()
    rest, length = self.joints[f"{side}Shoulder"], bones.upperArm + bones.forearm
    goal = None if hand.at is None else self.place(side, hand.at)
    along = numpy.zeros(3)
    # A place is meant for the middle of the hand; which way that lies from the wrist is known once the elbow is.
    for _ in range(1 if goal is None else 3):
      if goal is not None:
        gap = goal - along * bones.hand / 2 - rest
        toward, share = unit(gap), numpy.linalg.norm(gap) / length
      elif hand.toward is not None:
        toward, share = unit(numpy.array(hand.toward, float) @ self.frames["stage"]), hand.stretch
      else:
        toward, share = unit(self.frames["stage"][0] * 0.12 - up + chest[2] * outward * 0.22), 0.97
      ahead, high, out = chest @ toward * (1, 1, outward)
      # A raised arm takes the collarbone and the blade with it, whatever its reach; forward and back the shoulder gives when it has to.
      raised = max(0, high) * max(0.5, min(1, share))
      give = limits.shoulderGives * (chest[1] * 1.4 * raised - chest[2] * outward * 0.35 * raised + chest[0] * numpy.clip(ahead, -0.5, 1)
        * numpy.clip(share * 2 - 1, 0, 1) * 0.8)
      # Force draws the shoulders up to the jaw.
      shoulder = rest + give + chest[1] * 0.24 * min(1.4, self.shrug)
      wrist = rest + gap if goal is not None else shoulder + toward * length * min(share, straightest)
      elbow = self.elbowOf(side, shoulder, wrist, hand.elbow)
      along = unit(wrist - elbow)
    self.joints |= {f"{side}Shoulder": shoulder, f"{side}Elbow": elbow, f"{side}Wrist": wrist}
    across = numpy.cross(along, unit(elbow - shoulder))
    flat = unit(across) if numpy.linalg.norm(across) > 0.05 else unit(numpy.cross(along, chest[0] + chest[1] * 0.3))
    self.frames[f"{side}Hand"] = numpy.array([along, numpy.cross(flat, along), flat])

  def circle(self, what, start, end, first, second, most):
    """The middle, radius and axis of the circle an elbow or a knee can lie on between two ends."""
    gap = end - start
    distance = numpy.linalg.norm(gap)
    if distance > (first + second) * 1.0001:
      raise Unreachable(f"the {what} is {distance - first - second:.2f} heads short of reaching")
    nearest = math.sqrt(first ** 2 + second ** 2 + 2 * first * second * math.cos(math.radians(most)))
    if distance < nearest - 1e-6:
      raise Unreachable(f"the {what} cannot bend that far: its ends are {nearest - distance:.2f} heads too near one another")
    axis = gap / distance
    along = (first ** 2 - second ** 2 + distance ** 2) / (2 * distance)
    return start + axis * along, math.sqrt(max(0, first ** 2 - along ** 2)), axis

  def hinge(self, what, start, end, first, second, hint, most):
    middle, radius, axis = self.circle(what, start, end, first, second, most)
    aside = hint - axis * (hint @ axis)
    return middle + unit(aside) * radius

  def elbowOf(self, side, shoulder, wrist, hint):
    """The elbow lies on its circle where the shoulder lets it, outside the trunk, and as near as can be to where it is meant."""
    bones, limits, chest, volumes = self.person.bones, self.person.limits, self.frames["chest"], self.person.volumes
    outward = 1 if side == "left" else -1
    middle, radius, axis = self.circle(f"{side} arm", shoulder, wrist, bones.upperArm, bones.forearm, limits.elbow)
    stage, away = self.frames["stage"], chest[2] * outward
    meant = numpy.array(hint, float) @ stage if not isinstance(hint, str) else {"down": -up - chest[0] * 0.25 + away * 0.35, "up": up + away * 0.3,
      "out": away, "in": chest[0] * 0.3 - away, "back": -stage[0], "forward": stage[0], "behind": -stage[0]}[hint]
    first = unit(numpy.cross(axis, up if abs(axis @ up) < 0.95 else chest[0]))
    second = numpy.cross(axis, first)
    aside = first[None] * numpy.cos(swivels)[:, None] + second[None] * numpy.sin(swivels)[:, None]
    elbows = middle + aside * radius
    cost = 1 - aside @ unit(meant)
    if hint == "behind":
      ahead = self.middleOf(other(side)) if f"{other(side)}Wrist" in self.joints else wrist + stage[0]
      line = unit(wrist - ahead)
      along = (elbows - wrist) / bones.forearm
      # Straight behind the hand, and rather a little above the line than under it.
      cost = 2 * (1 - along @ line) + 1.5 * numpy.maximum(0, along @ -up) + 0.5 * numpy.maximum(0, along @ up - 0.2)
    upper = (elbows - shoulder) / bones.upperArm @ chest.T * (1, 1, outward)
    back = -math.sin(math.radians(limits.armBack)) + 0.4 * numpy.clip(upper[:, 1] / 0.7, 0, 1)
    across = -math.sin(math.radians(limits.armAcross)) + 0.3 * numpy.clip(-upper[:, 0] / 0.4, 0, 1)
    beyond = numpy.maximum(0, back - upper[:, 0]) + numpy.maximum(0, across - upper[:, 2])
    ribs = numpy.array([max(row[2] for row in volumes.trunk), bones.chest * 0.7, max(row[1] for row in volumes.trunk)]) + 0.08
    centre = self.joints["loin"] + chest[1] * 0.5
    inside = numpy.zeros(len(elbows))
    for share in (0.6, 1.0, 1.3, 1.6):
      points = shoulder + (elbows - shoulder) * share if share <= 1 else elbows + (wrist - elbows) * (share - 1)
      inside = numpy.maximum(inside, 1 - numpy.linalg.norm((points - centre) @ chest.T / ribs, axis=1))
    best = int(numpy.argmin(cost + 30 * beyond + 8 * inside))
    if beyond[best] > 0.05:
      raise Unreachable(f"the {side} shoulder does not turn that far: the upper arm is {math.degrees(math.asin(min(1, beyond[best]))):.0f} degrees beyond it")
    return elbows[best]


def other(side):
  return "right" if side == "left" else "left"
