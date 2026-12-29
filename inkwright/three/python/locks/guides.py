import math
import random
from mathutils import Matrix, Vector

nodeCount = 12
flickStart = 0.6
riseSpan = 0.3
rootDepth = 0.12
lockParameters = ("root", "heading", "lift", "length", "width", "thickness", "rise", "curl", "flick", "sweep", "droop", "lay", "twist", "notch", "point", "tick", "bias", "paint")
mirroredParameters = ("heading", "sweep", "twist")
fanParameters = ("name", "to", "count", "jitter", "seed", "mirror")
worldDown = Vector((0.0, 0.0, -1.0))


def lockSpecifications(hairData):
  """Every lock of a head of hair as a flat set of parameters; fans, jitter and mirrors are spread out here."""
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
        chance = random.Random(f"{name}/{entry.get('seed', 0)}")
        scatter(specification, entry.get("jitter", {}), chance)
        if mirrored:
          specification["root"] = [-specification["root"][0], specification["root"][1]]
          for parameter in mirroredParameters:
            specification[parameter] = -specification[parameter]
        specification["tick"] = chance.random() < specification["tick"]
        specification["name"] = name
        specifications.append(specification)
  return specifications


def between(first, last, share):
  if isinstance(first, str):
    return first
  if isinstance(first, list):
    return [between(firstPart, lastPart, share) for firstPart, lastPart in zip(first, last, strict=True)]
  return first + (last - first) * share


def scatter(specification, jitter, chance):
  for parameter, reach in jitter.items():
    if parameter == "root":
      azimuth, height = specification["root"]
      specification["root"] = [azimuth + chance.uniform(-reach[0], reach[0]), min(1.0, max(0.0, height + chance.uniform(-reach[1], reach[1])))]
    elif parameter in ("length", "width", "rise"):
      specification[parameter] *= 1.0 + chance.uniform(-reach, reach)
    else:
      specification[parameter] += chance.uniform(-reach, reach)


def taper(share, notch, point):
  """The share of its full width a lock has along its length: whole to the notch, then narrowing to the point."""
  if share <= notch:
    return 1.0
  return 1.0 - ((share - notch) / (1.0 - notch)) ** point


class Guide:
  """One lock's centre line at rest in the rig's space, with the frame and the size of its section at every node."""

  def __init__(self, specification, scalp):
    self.name = specification["name"]
    self.paint = specification["paint"]
    self.bias = specification["bias"]
    self.tick = specification["tick"]
    point, normal, down, side = scalp.root(*specification["root"])
    point = point - normal * (rootDepth * scalp.radius)
    heading = math.radians(specification["heading"])
    lift = math.radians(specification["lift"])
    flat = math.cos(heading) * down + math.sin(heading) * side
    tangent = (math.cos(lift) * flat + math.sin(lift) * normal).normalized()
    face = (math.cos(lift) * normal - math.sin(lift) * flat).normalized()
    across = tangent.cross(face)
    steps = nodeCount - 1
    stride = specification["length"] * scalp.radius / steps
    width = specification["width"] * scalp.radius
    self.points = []
    self.faces = []
    self.acrosses = []
    self.halfWidths = []
    self.thicknesses = []
    for node in range(nodeCount):
      share = node / steps
      size = taper(share, specification["notch"], specification["point"])
      self.points.append(point.copy())
      self.faces.append(face.copy())
      self.acrosses.append(across.copy())
      self.halfWidths.append(width * size / 2)
      self.thicknesses.append(width * specification["thickness"] * size)
      if node == steps:
        break
      middle = (node + 0.5) / steps
      curl = specification["curl"] / steps
      if middle > flickStart:
        curl += specification["flick"] / (steps * (1.0 - flickStart))
      turns = [
        Matrix.Rotation(math.radians(curl), 3, across),
        Matrix.Rotation(math.radians(specification["sweep"] / steps), 3, face),
        Matrix.Rotation(math.radians(specification["twist"] / steps), 3, tangent),
      ]
      for turn in turns:
        tangent, face, across = turn @ tangent, turn @ face, turn @ across
      fall = tangent.cross(worldDown)
      if fall.length > 1e-6:
        angle = min(math.radians(abs(specification["droop"]) / steps), tangent.angle(worldDown) if specification["droop"] > 0 else tangent.angle(-worldDown))
        turn = Matrix.Rotation(math.copysign(angle, specification["droop"]), 3, fall.normalized())
        tangent, face, across = turn @ tangent, turn @ face, turn @ across
      outward = (point - scalp.centre).normalized()
      leaving = tangent.dot(outward)
      settle = outward.cross(tangent)
      if leaving > 0 and settle.length > 1e-6:
        turn = Matrix.Rotation(min(math.radians(specification["lay"] / steps), math.asin(min(1.0, leaving))), 3, settle.normalized())
        tangent, face, across = turn @ tangent, turn @ face, turn @ across
      tangent.normalize()
      following = point + tangent * stride
      outward = following - scalp.centre
      skin = scalp.skinDistance(outward.normalized())
      if skin is not None:
        swell = min(1.0, (node + 1) / steps / riseSpan)
        floor = skin + specification["rise"] * scalp.radius * swell * swell * (3.0 - 2.0 * swell)
        if outward.length < floor:
          following = scalp.centre + outward.normalized() * floor
          tangent = (following - point).normalized()
          face = outward.normalized()
      across = tangent.cross(face).normalized()
      face = across.cross(tangent)
      point = following
