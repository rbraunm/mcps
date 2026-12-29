import functools
import gzip
import json
import pathlib
import numpy
import bl_ext.user_default.mpfb as mpfb
from bl_ext.user_default.mpfb.services.humanservice import HumanService
from bl_ext.user_default.mpfb.services.targetservice import TargetService

rigName = "default_no_toes"
metresPerUnit = 0.1
sexes = {"male": 1.0, "female": 0.0}
youngestYears, youngYears, oldestYears = 1.0, 25.0, 90.0


def dataFolder():
  return pathlib.Path(mpfb.__file__).parent / "data"


@functools.cache
def target(name):
  """Vertex indices and their offsets (metres, Blender axes) of the MakeHuman target <name>."""
  path = dataFolder() / "targets" / f"{name}.target.gz"
  if not path.is_file():
    raise FileNotFoundError(f"MakeHuman target {name!r} does not exist ({path})")
  indices = []
  offsets = []
  with gzip.open(path, "rt", encoding="utf-8") as targetFile:
    for line in targetFile:
      fields = line.split()
      if not fields or fields[0].startswith(("#", '"')):
        continue
      indices.append(int(fields[0]))
      offsets.append((float(fields[1]), -float(fields[3]), float(fields[2])))
  return numpy.array(indices, dtype=numpy.int64), numpy.array(offsets).reshape(-1, 3) * metresPerUnit


def sidedNames(name):
  """A target name with ? for the side stands for both sides."""
  return [name.replace("?", side) for side in ("l", "r")] if "?" in name else [name]


def addTargets(coordinates, weights):
  for name, weight in weights.items():
    for sidedName in sidedNames(name):
      indices, offsets = target(sidedName)
      coordinates[indices] += offsets * weight


def ageParameter(years):
  if not youngestYears <= years <= oldestYears:
    raise ValueError(f"age {years} is outside {youngestYears} to {oldestYears} years")
  if years < youngYears:
    return (years - youngestYears) / (youngYears - youngestYears) * 0.5
  return 0.5 + (years - youngYears) / (oldestYears - youngYears) * 0.5


def macroTargets(base, race):
  if base["sex"] not in sexes:
    raise ValueError(f"sex {base['sex']!r} is not one of {sorted(sexes)}")
  macros = TargetService.get_default_macro_info_dict()
  macros["gender"] = sexes[base["sex"]]
  macros["age"] = ageParameter(base["age"])
  for name in ("muscle", "weight", "proportions"):
    if not 0.0 <= base[name] <= 1.0:
      raise ValueError(f"base {name} {base[name]} is outside 0 to 1")
    macros[name] = base[name]
  if not 0.0 <= base["stature"] <= 1.0:
    raise ValueError(f"base stature {base['stature']} is outside 0 to 1")
  macros["height"] = base["stature"]
  if base["sex"] == "female":
    for name, macro in (("cup", "cupsize"), ("firmness", "firmness")):
      if not 0.0 <= base[name] <= 1.0:
        raise ValueError(f"base {name} {base[name]} is outside 0 to 1")
      macros[macro] = base[name]
  if set(race) != {"asian", "caucasian", "african"} or abs(sum(race.values()) - 1.0) > 1e-6:
    raise ValueError(f"race mix {race} must give asian, caucasian and african weights that sum to 1")
  macros["race"] = dict(race)
  return {name: weight for name, weight in TargetService.calculate_target_stack_from_macro_info_dict(macros)}


@functools.cache
def rigDefinition(name):
  with open(dataFolder() / "rigs" / "standard" / f"rig.{name}.json", encoding="utf-8") as rigFile:
    return json.load(rigFile)


@functools.cache
def defaultWeights():
  with open(dataFolder() / "rigs" / "standard" / "weights.default.json", encoding="utf-8") as weightsFile:
    return json.load(weightsFile)["weights"]


def boneFamily(root):
  """The bone and everything below it in the full default skeleton, which the weights are painted for."""
  definition = rigDefinition("default")
  if root not in definition:
    raise KeyError(f"the default skeleton has no bone {root!r}")
  family = {root}
  grown = True
  while grown:
    grown = False
    for name, bone in definition.items():
      if name not in family and bone["parent"] in family:
        family.add(name)
        grown = True
  return family


def boneMask(vertexCount, bones):
  """Per vertex, the summed skin weight of the bones."""
  weights = defaultWeights()
  mask = numpy.zeros(vertexCount)
  for bone in bones:
    if bone in weights:
      pairs = numpy.array(weights[bone]).reshape(-1, 2)
      mask[pairs[:, 0].astype(numpy.int64)] += pairs[:, 1]
  return mask


def createBody():
  """The unshaped base mesh with its vertex groups, helpers masked, in metres."""
  body = HumanService.create_human(mask_helpers=True, detailed_helpers=True, extra_vertex_groups=True, feet_on_ground=False, scale=metresPerUnit)
  body.shape_key_clear()
  return body


def addRig(body):
  return HumanService.add_builtin_rig(body, rigName, import_weights=True)
