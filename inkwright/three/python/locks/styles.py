import copy
from common import workFolders

personSliders = ("length", "volume", "clump", "mess")
personParts = ("style", "strand", "paints", "locks") + personSliders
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


def scaled(values, personHair):
  scales = {"length": personHair["length"], "rise": personHair["volume"], "width": personHair["clump"]}
  return {name: value * scales[name] if name in scales else value for name, value in values.items()}
