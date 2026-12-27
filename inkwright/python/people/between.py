"""The body on its way from one pose to the next: bones turn on arcs and keep their length, feet go straight."""
import types

import numpy

from people.seeing import turnedToward
from people.solving import Body, sides, straightest, unit


def swung(first, second, share):
  """A direction between two, on the arc from one to the other."""
  first, second = unit(first), unit(second)
  angle = numpy.arccos(numpy.clip(first @ second, -1, 1))
  if angle < 1e-4:
    return second
  return (numpy.sin((1 - share) * angle) * first + numpy.sin(share * angle) * second) / numpy.sin(angle)


def between(first, second, share):
  body = Body.__new__(Body)
  body.person, body.pose = first.person, types.SimpleNamespace(hands=(first if share < 0.5 else second).pose.hands,
    id=f"{first.pose.id} > {second.pose.id}", feet=(first if share < 0.5 else second).pose.feet, eye=first.pose.eye, neck=0)
  body.facing = first.facing + ((second.facing - first.facing + 180) % 360 - 180) * share
  bones = body.person.bones
  frames = body.frames = {name: turnedToward(first.frames[name], second.frames[name], share) for name in first.frames}
  straight = lambda name: first.joints[name] * (1 - share) + second.joints[name] * share
  joints = body.joints = {side + name: straight(side + name) for side in sides for name in ("Ankle", "Ball", "Heel", "Toe")}
  joints["pelvis"] = straight("pelvis")
  chest = frames["chest"]
  local = lambda start, end, frame: tuple(body_.frames[frame] @ (body_.joints[end] - body_.joints[start]) for body_ in (first, second))
  outward = {"left": 1, "right": -1}
  if first.pose.tips or second.pose.tips:
    # One who falls or lies does not stand on his feet: his legs swing from the hips.
    for side in sides:
      joints[f"{side}Hip"] = joints["pelvis"] + frames["pelvis"][2] * bones.hip * outward[side]
      joints[f"{side}Knee"] = joints[f"{side}Hip"] + swung(*local(f"{side}Hip", f"{side}Knee", "pelvis"), share) @ frames["pelvis"] * bones.thigh
      ankle = joints[f"{side}Ankle"] = joints[f"{side}Knee"] + swung(*local(f"{side}Knee", f"{side}Ankle", "pelvis"), share) @ frames["pelvis"] * bones.shin
      for name in ("Ball", "Heel", "Toe"):
        joints[side + name] = ankle + (first.joints[side + name] - first.joints[f"{side}Ankle"]) @ first.frames[f"{side}Foot"].T @ frames[f"{side}Foot"]
  else:
    longest = (bones.thigh + bones.shin) * straightest
    for side in sides:
      gap = joints["pelvis"] + frames["pelvis"][2] * bones.hip * outward[side] - joints[f"{side}Ankle"]
      room = max(0, longest ** 2 - gap[0] ** 2 - gap[2] ** 2) ** 0.5
      joints["pelvis"][1] += max(0, -room - gap[1])
    for side in sides:
      hip = joints[f"{side}Hip"] = joints["pelvis"] + frames["pelvis"][2] * bones.hip * outward[side]
      joints[f"{side}Knee"] = body.hinge(f"{side} knee", hip, joints[f"{side}Ankle"], bones.thigh, bones.shin, frames[f"{side}Foot"][0] + frames["pelvis"][0] * 0.5, body.person.limits.knee)
  joints["loin"] = joints["pelvis"] + frames["waist"][1] * bones.loin
  joints["neck"] = joints["loin"] + chest[1] * bones.chest
  joints["skull"] = joints["neck"] + swung(*local("neck", "skull", "chest"), share) @ chest * bones.neck
  for name in ("head", "face"):
    joints[name] = joints["skull"] + local("skull", name, "head")[0] @ frames["head"]
  for side in sides:
    start, end = local("neck", f"{side}Shoulder", "chest")
    joints[f"{side}Shoulder"] = joints["neck"] + (start * (1 - share) + end * share) @ chest
    hand = second.pose.hands.get(side)
    if hand is not None and hand.way != "straight":
      byTheWay(body, first, second, side, hand.way, share)
    else:
      joints[f"{side}Elbow"] = joints[f"{side}Shoulder"] + swung(*local(f"{side}Shoulder", f"{side}Elbow", "chest"), share) @ chest * bones.upperArm
      joints[f"{side}Wrist"] = joints[f"{side}Elbow"] + swung(*local(f"{side}Elbow", f"{side}Wrist", "chest"), share) @ chest * bones.forearm
    along = unit(joints[f"{side}Wrist"] - joints[f"{side}Elbow"])
    across = frames[f"{side}Hand"][1]
    across = unit(across - along * (across @ along))
    frames[f"{side}Hand"] = numpy.array([along, across, numpy.cross(along, across)])
  return body


# Where a hand passes half way, from the shoulder: forward, up and out, and where the elbow then points.
passages = {"pastEar": ((0.25, 0.62, 0.12), "out"), "low": ((0.25, -0.75, 0.1), "back"), "wide": ((0.3, 0.1, 1.5), "out")}


def byTheWay(body, first, second, side, way, share):
  """The hand goes through the passage of its way: the way there and on from there are each half."""
  joints, chest, bones, outward = body.joints, body.frames["chest"], body.person.bones, 1 if side == "left" else -1
  ends = [one.frames["chest"] @ (one.joints[f"{side}Wrist"] - one.joints[f"{side}Shoulder"]) for one in (first, second)]
  spot, elbow = passages[way]
  middle = numpy.array(spot) * (1, 1, outward)
  # A curve through the passage in the middle.
  bend = 2 * middle - (ends[0] + ends[1]) / 2
  local = ends[0] * (1 - share) ** 2 + bend * 2 * share * (1 - share) + ends[1] * share ** 2
  length, most = numpy.linalg.norm(local), (bones.upperArm + bones.forearm) * straightest
  least = ((bones.upperArm ** 2 + bones.forearm ** 2 + 2 * bones.upperArm * bones.forearm * numpy.cos(numpy.radians(body.person.limits.elbow))) ** 0.5) * 1.001
  local = local * min(1, most / length) * max(1, least / length)
  shoulder = joints[f"{side}Shoulder"]
  joints[f"{side}Wrist"] = shoulder + local @ chest
  joints[f"{side}Elbow"] = body.elbowOf(side, shoulder, joints[f"{side}Wrist"], elbow)
