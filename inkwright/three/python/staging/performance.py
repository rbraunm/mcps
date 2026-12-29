"""A person's performance: named poses, keys on frames, eases between them, parts arriving at different times."""
import bisect
import math

from staging.figure import limbTargets
from staging.walking import walkKeys


def eased(kind, portion):
  if kind == "linear":
    return portion
  if kind == "inOut":
    return portion * portion * (3 - 2 * portion)
  if kind == "in":
    return portion * portion
  if kind == "out":
    return 1 - (1 - portion) ** 2
  if kind == "hard":
    return 1 - (1 - portion) ** 4
  if kind == "over":
    back = 1.70158
    return 1 + (back + 1) * (portion - 1) ** 3 + back * (portion - 1) ** 2
  raise ValueError(f"unknown ease {kind!r}")


def blended(earlier, later, share):
  if isinstance(later, str) or isinstance(earlier, str):
    return later if share >= 1 else earlier
  if isinstance(later, (int, float)):
    return earlier + (later - earlier) * share
  return [a + (b - a) * share for a, b in zip(earlier, later, strict=True)]


def resolvedPose(poses, name, seen=()):
  if name not in poses:
    raise KeyError(f"no pose named {name!r}")
  if name in seen:
    raise ValueError(f"pose {name!r} is built from itself")
  pose = poses[name]
  base = resolvedPose(poses, pose["from"], seen + (name,)) if "from" in pose else {}
  return {**base, **{control: value for control, value in pose.items() if control != "from"}}


class Performance:
  def __init__(self, figure, poses, keys, firstFrame, leadIn, breath):
    if not keys:
      raise ValueError("a performance needs at least one key")
    self.figure = figure
    self.firstFrame = firstFrame
    self.leadIn = leadIn
    self.breath = breath
    required = set(figure.restControls((0.0, 0.0, 0.0)))
    self.timeline = {control: [] for control in required}
    drawn = [drawing for key in keys for drawing in (walkKeys(figure, {**key["walk"], "frame": key["frame"]}) if "walk" in key else [key])]
    for key in sorted(drawn, key=lambda entry: entry["frame"]):
      authored = {**resolvedPose(poses, key["pose"]), **key.get("with", {})}
      missing = required - set(authored)
      unknown = set(authored) - required
      if missing or unknown:
        raise ValueError(f"pose {key['pose']!r} at frame {key['frame']}: missing {sorted(missing)}, unknown {sorted(unknown)}")
      controls = {**authored, **figure.worldTargets(authored)}
      for target in limbTargets:
        if f"{target}World" in key:
          controls[target] = list(key[f"{target}World"])
      delays = key.get("delay", {})
      for control in required:
        self.timeline[control].append((key["frame"] + delays.get(control, 0), controls[control], key.get("ease", "inOut")))
    for control, entries in self.timeline.items():
      entries.sort(key=lambda entry: entry[0])
    self.firstControls = self.breathing(self.controlsOn(firstFrame), firstFrame)
    self.restControls = figure.restControls(self.firstControls["place"])

  def controlsOn(self, frame):
    controls = {}
    for control, entries in self.timeline.items():
      frames = [entry[0] for entry in entries]
      index = bisect.bisect_right(frames, frame)
      if index == 0:
        controls[control] = entries[0][1]
      elif index == len(entries):
        controls[control] = entries[-1][1]
      else:
        earlier, later = entries[index - 1], entries[index]
        portion = (frame - earlier[0]) / (later[0] - earlier[0])
        controls[control] = blended(earlier[1], later[1], eased(later[2], portion))
    return controls

  def controlsAt(self, frame):
    """Controls on a frame; before the first frame the person goes from the rest pose into the first pose and settles."""
    if frame >= self.firstFrame:
      return self.breathing(self.controlsOn(frame), frame)
    settle = 12
    portion = (frame - (self.firstFrame - self.leadIn)) / (self.leadIn - settle)
    share = eased("inOut", min(max(portion, 0.0), 1.0))
    return {control: blended(self.restControls[control], value, share) for control, value in self.firstControls.items()}

  def breathing(self, controls, frame):
    """The chest rising and falling: frames to a breath and degrees of the spine, so a held pose is never dead."""
    swell = math.sin(2 * math.pi * (frame + self.breath["offset"]) / self.breath["frames"])
    pitch, roll, yaw = controls["spine"]
    breathed = dict(controls)
    breathed["spine"] = [pitch - self.breath["degrees"] * swell, roll, yaw]
    for side in "LR":
      x, y, z = controls[f"hand{side}"]
      breathed[f"hand{side}"] = [x, y, z + 0.004 * self.breath["degrees"] * swell]
    return breathed
