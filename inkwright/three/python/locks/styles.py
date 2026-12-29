import copy
from common import workFolders

personSliders = ("length", "volume", "clump", "mess")
personParts = ("style", "strand", "paints", "locks", "cuts") + personSliders
cutParameters = ("from", "tip", "outer", "inner", "paint", "bias", "detail")
cutDefaults = {"paint": "dark", "bias": -1.0, "detail": 0.0}
sliderRange = (0.2, 3.0)


def hairOf(personHair):
  """A person's head of hair in full: the style's locks under the strand's nature, moved by the person's sliders."""
  unknown = set(personHair) - set(personParts)
  if unknown:
    raise ValueError(f"hair data has unknown parts {sorted(unknown)}")
  for slider in personSliders:
    if not sliderRange[0] <= personHair[slider] <= sliderRange[1]:
      raise ValueError(f"hair slider {slider} is {personHair[slider]}, outside {sliderRange[0]} to {sliderRange[1]}")
  style = workFolders.readData("hair", f"style.{personHair['style']}")
  strand = workFolders.readData("hair", f"strand.{personHair['strand']}")
  hair = {
    "paints": personHair["paints"],
    "cap": {**style["cap"], "lift": style["cap"]["lift"] * personHair["volume"]},
    "swing": style["swing"],
    "defaults": {**style["defaults"], **strand["defaults"]},
    "locks": [],
    "cuts": [cut for entry in style["cuts"] + personHair["cuts"] for cut in cutsOf(entry)],
  }
  hair["defaults"] = scaled(hair["defaults"], personHair)
  for entry in style["locks"] + personHair["locks"]:
    entry = scaled(copy.deepcopy(entry), personHair)
    if "to" in entry:
      entry["to"] = scaled(entry["to"], personHair)
    if entry.get("count", 1) > 1:
      entry["count"] = max(2, round(entry["count"] / personHair["clump"]))
    entry["jitter"] = {name: [part * personHair["mess"] for part in reach] if isinstance(reach, list) else reach * personHair["mess"] for name, reach in entry.get("jitter", {}).items()}
    hair["locks"].append(entry)
  return hair


def cutsOf(entry):
  unknown = set(entry) - {"name", "mirror"} - set(cutParameters)
  missing = set(cutParameters) - set(entry) - set(cutDefaults)
  if unknown or missing:
    raise ValueError(f"cut {entry.get('name')}: unknown {sorted(unknown)}, missing {sorted(missing)}")
  cut = {**cutDefaults, **entry}
  if not entry.get("mirror", False):
    return [cut]
  other = {**cut, "name": f"{entry['name']}.mirror"}
  for end in ("from", "tip"):
    other[end] = [-cut[end][0], cut[end][1]]
  for side in ("outer", "inner"):
    other[side] = [cut[side][0], -cut[side][1]]
  return [cut, other]


def scaled(values, personHair):
  values = dict(values)
  for name, scale in (("ride", "volume"), ("width", "clump")):
    if name in values:
      values[name] *= personHair[scale]
  if "tip" in values:
    azimuth, elevation, reach = values["tip"]
    values["tip"] = [azimuth, elevation, 1.0 + (reach - 1.0) * personHair["length"]]
  return values
