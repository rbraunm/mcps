import math
import random
from mathutils import Matrix
from locks.scalp import direction

nodeCount = 24
settlingPasses = 3
rootHandle = 0.58
tipHandle = 0.34
sinkSpan = 0.6
curlStart = 0.5
skinGap = 0.05
openSpan = 0.35
lockParameters = ("from", "tip", "arc", "turn", "width", "thickness", "roll", "ride", "hook", "kick", "curl", "wave", "notch", "point", "base", "dark", "open", "rim", "darkPole", "under", "bias", "paint", "darkPaint")
fanParameters = ("name", "to", "count", "jitter", "seed", "mirror", "fork")
forkParameters = ("aside", "along", "reach", "width", "hook", "kick")


def lockSpecifications(hairData):
  """Every lock of a head of hair as a flat set of parameters; fans, jitter, mirrors and forks are spread out here."""
  specifications = []
  for entry in hairData["locks"]:
    unknown = set(entry) - set(lockParameters) - set(fanParameters)
    if unknown:
      raise ValueError(f"lock {entry.get('name')}: unknown parameters {sorted(unknown)}")
    first = {**hairData["defaults"], **{name: entry[name] for name in lockParameters if name in entry}}
    missing = [name for name in lockParameters if name not in first]
    if missing:
      raise ValueError(f"lock {entry['name']}: no value for {missing}")
    last = {**first, **entry.get("to", {})}
    count = entry.get("count", 1)
    for index in range(count):
      share = index / (count - 1) if count > 1 else 0.0
      for mirrored in (False, True) if entry.get("mirror", False) else (False,):
        name = f"{entry['name']}.{index}" + (".mirror" if mirrored else "")
        specification = {parameter: between(first[parameter], last[parameter], share) for parameter in lockParameters}
        scatter(specification, entry.get("jitter", {}), random.Random(f"{name}/{entry.get('seed', 0)}"))
        if mirrored:
          specification["tip"][0] = -specification["tip"][0]
          specification["from"][0] = -specification["from"][0]
          for parameter in ("turn", "hook", "wave", "roll", "under"):
            specification[parameter] = -specification[parameter]
        specification["name"] = name
        specifications.append(specification)
        for forkIndex, tine in enumerate(entry.get("fork", [])):
          specifications.append(forked(specification, tine, mirrored, f"{name}.fork{forkIndex}"))
  return specifications


def forked(specification, tine, mirrored, name):
  """A further tip of the same clump: the parent's lock from the same root to a tip moved aside (degrees across the flow) and along it."""
  unknown = set(tine) - set(forkParameters)
  if unknown:
    raise ValueError(f"{name}: unknown parameters {sorted(unknown)}")
  child = dict(specification)
  child["name"] = name
  child["aside"] = tine.get("aside", 0.0) * (-1 if mirrored else 1)
  child["along"] = tine.get("along", 0.0)
  child["tip"] = specification["tip"][:2] + [specification["tip"][2] * tine.get("reach", 1.0)]
  child["width"] = specification["width"] * tine.get("width", 1.0)
  child["hook"] = specification["hook"] + tine.get("hook", 0.0) * (-1 if mirrored else 1)
  child["kick"] = specification["kick"] + tine.get("kick", 0.0)
  return child


def between(first, last, share):
  if isinstance(first, str):
    return first
  if isinstance(first, list):
    return [between(firstPart, lastPart, share) for firstPart, lastPart in zip(first, last, strict=True)]
  return first + (last - first) * share


def scatter(specification, jitter, chance):
  for parameter, reach in jitter.items():
    if isinstance(reach, list):
      specification[parameter] = [value + chance.uniform(-part, part) for value, part in zip(specification[parameter], reach, strict=True)]
    elif parameter == "width":
      specification[parameter] *= 1.0 + chance.uniform(-reach, reach)
    else:
      specification[parameter] += chance.uniform(-reach, reach)


def smooth(share):
  share = min(1.0, max(0.0, share))
  return share * share * (3.0 - 2.0 * share)


def evenly(start, startHandle, endHandle, end):
  """A cubic curve as nodeCount points at even distances along it."""
  fine = [start * (1 - t) ** 3 + startHandle * (3 * t * (1 - t) ** 2) + endHandle * (3 * t * t * (1 - t)) + end * t ** 3 for t in (index / 100 for index in range(101))]
  lengths = [0.0]
  for near, far in zip(fine, fine[1:]):
    lengths.append(lengths[-1] + (far - near).length)
  points = []
  index = 0
  for node in range(nodeCount):
    wanted = lengths[-1] * node / (nodeCount - 1)
    while index < 99 and lengths[index + 1] < wanted:
      index += 1
    points.append(fine[index].lerp(fine[index + 1], (wanted - lengths[index]) / (lengths[index + 1] - lengths[index])))
  return points


def curled(points, across, bend):
  """The curve with its last part turned over by the bend about the axis across it (positive: away from the head), ends kept where they are."""
  steps = len(points) - 1
  bent = [points[0]]
  for node in range(steps):
    turn = Matrix.Rotation(-bend * smooth((node / steps - curlStart) / (1.0 - curlStart)), 3, across)
    bent.append(bent[-1] + turn @ (points[node + 1] - points[node]))
  missed = points[-1] - bent[-1]
  return [point + missed * (node / steps) ** 2 for node, point in enumerate(bent)]


class Guide:
  """One lock's centre line at rest in the rig's space, with the frame and the size of its section at every node."""

  def __init__(self, specification, scalp, lift):
    self.name = specification["name"]
    self.paint = specification["paint"]
    self.darkPaint = specification["darkPaint"]
    self.dark = specification["dark"]
    self.rim = math.radians(specification["rim"])
    self.bias = specification["bias"]
    steps = nodeCount - 1
    shares = [node / steps for node in range(nodeCount)]
    radius = scalp.radius
    tipAzimuth, tipElevation, tipReach = specification["tip"]
    toTip = direction(tipAzimuth, tipElevation)
    source = direction(*specification["from"])
    axis = toTip.cross(source)
    if axis.length < 1e-4:
      raise ValueError(f"lock {self.name}: its tip lies on the point it flows from or straight opposite")
    axis = Matrix.Rotation(math.radians(specification["turn"]), 3, toTip) @ axis.normalized()
    arc = math.radians(specification["arc"]) if specification["arc"] else toTip.angle(source)
    toRoot = Matrix.Rotation(arc, 3, axis) @ toTip
    if "aside" in specification:
      turn = Matrix.Rotation(math.radians(specification["aside"]), 3, toRoot)
      toTip = turn @ toTip
      axis = turn @ axis
      arc += math.radians(specification["along"])
      toTip = Matrix.Rotation(-arc, 3, axis) @ toRoot
    root = scalp.centre + toRoot * (scalp.massDistance(toRoot, lift) - specification["width"] * specification["thickness"] * radius * 0.5)
    tip = scalp.centre + toTip * (tipReach * radius)
    setting = (toTip - toRoot * toTip.dot(toRoot)).normalized()
    leaving = Matrix.Rotation(math.radians(specification["wave"]), 3, toRoot) @ setting
    chord = tip - root
    ahead = chord.normalized()
    outward = (toTip - ahead * toTip.dot(ahead)).normalized()
    leftward = outward.cross(ahead)
    kick, hook = math.radians(specification["kick"]), math.radians(specification["hook"])
    arriving = math.cos(kick) * (math.cos(hook) * ahead + math.sin(hook) * leftward) + math.sin(kick) * outward
    points = curled(evenly(root, root + leaving * (chord.length * rootHandle), tip - arriving * (chord.length * tipHandle), tip), leftward, math.radians(specification["curl"]))
    for node in range(1, steps):
      share = shares[node]
      away = points[node] - scalp.centre
      towards = away.normalized()
      sunk = specification["width"] * specification["thickness"] * 0.5 * (1.0 - smooth(share / sinkSpan))
      body = scalp.massDistance(towards, lift)
      floor = max(body + (specification["ride"] * smooth(share / sinkSpan) - sunk) * radius, scalp.massDistance(towards, 0.0) + skinGap * radius)
      if away.length < floor:
        points[node] = scalp.centre + towards * floor
    for _ in range(settlingPasses):
      points[1:-1] = [(points[node - 1] + points[node] * 2.0 + points[node + 1]) / 4.0 for node in range(1, steps)]
    self.points = points
    self.faces = []
    self.acrosses = []
    self.halfWidths = []
    self.thicknesses = []
    self.darks = []
    tangents = [(points[min(steps, node + 1)] - points[max(0, node - 1)]).normalized() for node in range(nodeCount)]
    face = toRoot
    for node, tangent in enumerate(tangents):
      if node:
        face = tangents[node - 1].rotation_difference(tangent) @ face
      face = (face - tangent * face.dot(tangent)).normalized()
      share = shares[node]
      turned = Matrix.Rotation(math.radians(specification["roll"]) * smooth(share), 3, tangent) @ face
      size = profile(share, specification)
      self.faces.append(turned)
      self.acrosses.append(tangent.cross(turned))
      self.halfWidths.append(specification["width"] * radius * size / 2.0)
      self.thicknesses.append(specification["width"] * radius * specification["thickness"] * size / 2.0)
      self.darks.append(smooth((share - specification["open"]) / openSpan) if specification["open"] > 0 else 1.0)
    middle = nodeCount * 2 // 3
    if specification["under"]:
      self.under = math.copysign(1.0, specification["under"])
    else:
      poleAzimuth, poleElevation = specification["darkPole"]
      pole = scalp.centre + direction(math.copysign(poleAzimuth, tipAzimuth), poleElevation) * (tipReach * radius)
      self.under = math.copysign(1.0, self.acrosses[middle].dot(pole - points[middle]))


def profile(share, specification):
  """The share of its full width a lock has along its length: from the base out to the notch, then narrowing to the point."""
  notch = specification["notch"]
  if share <= notch:
    return specification["base"] + (1.0 - specification["base"]) * smooth(share / notch)
  return (1.0 - (share - notch) / (1.0 - notch)) ** specification["point"]
