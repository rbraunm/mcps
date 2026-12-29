"""A walk as keys, one a drawing: feet planted in the world, rolling from heel to toe, the body falling onto each step and rising over it."""
import math

from mathutils import Vector

from staging.figure import placeMatrix

ballLength = 0.14
footRoll = ((0.0, -18.0), (0.16, 0.0), (0.58, 0.0), (1.0, 38.0))
swingRoll = ((0.0, 38.0), (0.2, 48.0), (0.6, 6.0), (1.0, -18.0))
hipsHeight = ((0.0, -0.055), (0.2, -0.075), (0.6, -0.02), (1.0, -0.055))


def along(points, portion):
  for (start, first), (end, last) in zip(points, points[1:]):
    if portion <= end:
      return first + (last - first) * (portion - start) / (end - start)
  return points[-1][1]


def footOn(point, roll, lift, forward):
  """The ankle over a foot that rolls about its ball when the heel is up."""
  risen = math.radians(max(roll, 0.0))
  return point + forward * (ballLength * (1 - math.cos(risen))) + Vector((0.0, 0.0, lift + ballLength * math.sin(risen) + (0.02 if roll < 0 else 0.0)))


def walkKeys(figure, walk):
  """Keys of a walk: from standing at "from" by "steps" steps of "step" metres; ends in the stride with the front foot just down."""
  heading, steps, perStep = walk["heading"], walk["steps"], walk["framesPerStep"]
  origin = Vector((*walk["from"], 0.0))
  turn = placeMatrix((0.0, 0.0, heading))
  forward, left = turn @ Vector((0.0, -1.0, 0.0)), turn @ Vector((1.0, 0.0, 0.0))
  stride, apart, swing = walk["step"], walk["feetApart"], walk["armSwing"]
  ankle = {side: figure.rest[f"foot.{side}"].translation.z for side in "LR"}
  sideOf = lambda step: walk["firstFoot"] if step % 2 == 0 else ("L" if walk["firstFoot"] == "R" else "R")
  signs = {"L": 1.0, "R": -1.0}

  def plant(step):
    side = sideOf(step)
    ahead = 0.0 if step < 0 else stride * (step + 1)
    return origin + forward * ahead + left * (signs[side] * apart) + Vector((0.0, 0.0, ankle[side]))

  keys = []
  for frame in range(walk["frame"], walk["frame"] + steps * perStep + 1, 2):
    passed = min((frame - walk["frame"]) / perStep, steps - 1e-6)
    step = int(passed)
    portion = passed - step
    moving, standing = sideOf(step), sideOf(step + 1)
    bodyAt = lambda time: 0.0 if time <= 0 else stride * (time - 0.5) if time >= 1 else stride * 0.5 * time * time
    body = origin + forward * bodyAt(passed)
    start, end = plant(step - 2), plant(step)
    firstStep = step == 0
    swingRolled = along(((0.0, 0.0), (0.25, 40.0), (0.65, 6.0), (1.0, -18.0)) if firstStep else swingRoll, portion)
    share = portion * portion * (3 - 2 * portion)
    movingFoot = footOn(start.lerp(end, share), swingRolled, walk["lift"] * math.sin(math.pi * portion), forward)
    stanceRolled = along(((0.0, 0.0), (0.58, 0.0), (1.0, 38.0)) if firstStep else footRoll, portion)
    standingFoot = footOn(plant(step - 1), stanceRolled, 0.0, forward)
    toward = math.cos(math.pi * portion) * (portion if firstStep else 1.0)
    reaching = {moving: toward, standing: -toward}
    controls = {
      "place": [body.x, body.y, heading],
      "hips": [signs[standing] * 0.022 * math.sin(math.pi * portion), -0.02, along(hipsHeight, portion)],
      "hipsTurn": [walk["lean"] * 0.4, 0.0, -signs[moving] * 6.0 * -toward, 0.0],
      "spine": [walk["lean"], 0.0, signs[moving] * 9.0 * -toward],
      f"footTurn{moving}": [swingRolled, 0.0, 0.0],
      f"footTurn{standing}": [stanceRolled, 0.0, 0.0],
    }
    for side in "LR":
      out, height = walk["hands"]
      controls[f"hand{side}"] = [signs[side] * out, -0.05 - swing * reaching[side], height + 0.25 * swing * abs(reaching[side])]
    keys.append({"frame": frame, "pose": walk["pose"], "ease": "linear", "with": controls,
      f"foot{moving}World": list(movingFoot), f"foot{standing}World": list(standingFoot)})
  return keys
