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
    id=f"{first.pose.id} > {second.pose.id}", feet=(first if share < 0.5 else second).pose.feet)
  bones = body.person.bones
  frames = body.frames = {name: turnedToward(first.frames[name], second.frames[name], share) for name in first.frames}
  straight = lambda name: first.joints[name] * (1 - share) + second.joints[name] * share
  joints = body.joints = {side + name: straight(side + name) for side in sides for name in ("Ankle", "Ball", "Heel", "Toe")}
  joints["pelvis"] = straight("pelvis")
  longest = (bones.thigh + bones.shin) * straightest
  for side in sides:
    offset = frames["pelvis"][2] * bones.hip * (1 if side == "left" else -1)
    gap = joints["pelvis"] + offset - joints[f"{side}Ankle"]
    room = max(0, longest ** 2 - gap[0] ** 2 - gap[2] ** 2) ** 0.5
    joints["pelvis"][1] += max(0, -room - gap[1])
  for side in sides:
    hip = joints[f"{side}Hip"] = joints["pelvis"] + frames["pelvis"][2] * bones.hip * (1 if side == "left" else -1)
    joints[f"{side}Knee"] = body.hinge(f"{side} knee", hip, joints[f"{side}Ankle"], bones.thigh, bones.shin,
      frames[f"{side}Foot"][0] + frames["pelvis"][0] * 0.5, body.person.limits.knee)
  chest = frames["chest"]
  local = lambda start, end, frame: tuple(body_.frames[frame] @ (body_.joints[end] - body_.joints[start]) for body_ in (first, second))
  joints["loin"] = joints["pelvis"] + frames["waist"][1] * bones.loin
  joints["neck"] = joints["loin"] + chest[1] * bones.chest
  joints["skull"] = joints["neck"] + swung(*local("neck", "skull", "chest"), share) @ chest * bones.neck
  for name in ("head", "face"):
    joints[name] = joints["skull"] + local("skull", name, "head")[0] @ frames["head"]
  for side in sides:
    start, end = local("neck", f"{side}Shoulder", "chest")
    joints[f"{side}Shoulder"] = joints["neck"] + (start * (1 - share) + end * share) @ chest
    joints[f"{side}Elbow"] = joints[f"{side}Shoulder"] + swung(*local(f"{side}Shoulder", f"{side}Elbow", "chest"), share) @ chest * bones.upperArm
    joints[f"{side}Wrist"] = joints[f"{side}Elbow"] + swung(*local(f"{side}Elbow", f"{side}Wrist", "chest"), share) @ chest * bones.forearm
    along = unit(joints[f"{side}Wrist"] - joints[f"{side}Elbow"])
    across = frames[f"{side}Hand"][1]
    across = unit(across - along * (across @ along))
    frames[f"{side}Hand"] = numpy.array([along, across, numpy.cross(along, across)])
  return body
