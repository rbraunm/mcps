"""A person put into a pose he is known in, by its name, or done the other way round."""
import re

from artwork.curves import DrawingError
from people.model import merged
from people.solving import Body


def mirrored(pose):
  """The pose done the other way round: left is right."""
  other = {"left": "right", "right": "left"}
  turned_ = lambda way: way if way is None or isinstance(way, str) else (way[0], way[1], -way[2])
  place = lambda at: re.sub("left|right", lambda found: other[found[0]], at) if isinstance(at, str) else turned_(at)
  return pose.model_copy(update={"hips": -pose.hips, "twist": -pose.twist, "bend": -pose.bend, "lean": (pose.lean[0], -pose.lean[1]), "tilt": -pose.tilt, "rolls": -pose.rolls,
    "look": turned_(pose.look), "pelvis": pose.pelvis.model_copy(update={"left": -pose.pelvis.left}),
    "feet": {other[side]: foot.model_copy(update={"at": foot.at and (foot.at[0], -foot.at[1]), "toes": None if foot.toes is None else -foot.toes}) for side, foot in pose.feet.items()},
    "hands": {other[side]: hand.model_copy(update={"at": place(hand.at), "toward": turned_(hand.toward), "elbow": turned_(hand.elbow)}) for side, hand in pose.hands.items()}})


def bodyIn(person, everyone, who, pose, facing=0, isMirrored=False):
  """His body in a pose of his own or of those everyone knows."""
  known = {each.id: each for each in [*everyone.poses, *person.poses]}
  if pose not in known:
    raise DrawingError(f"{who} knows no pose {pose}; there are {', '.join(known)}")
  try:
    whole = merged(known[pose], known)
    return Body(person, (mirrored(whole) if isMirrored else whole).model_copy(update={"facing": facing}))
  except (ValueError, DrawingError) as error:
    raise DrawingError(f"{who}, {pose}: {error}") from error


def builtAs(person, other):
  """The person with the build of another."""
  return person.model_copy(update={"bones": other.bones, "limits": other.limits, "volumes": other.volumes, "built": None})
