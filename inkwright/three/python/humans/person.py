import dataclasses
from common import workFolders
from . import bodySliders, sliders

personKeys = ("name", "style", "base", "heritage", "individual", "condition", "marks", "changes", "faces")
baseKeys = ("sex", "age", "height", "stature", "muscle", "weight", "proportions")
layerKeys = ("sliders", "targets", "paints")


@dataclasses.dataclass
class Person:
  name: str
  base: dict
  race: dict
  sliders: dict
  targets: dict
  paints: dict
  condition: dict
  marks: list
  changes: list
  faces: dict
  drawnHead: str


def requireKeys(data, keys, what):
  missing = [key for key in keys if key not in data]
  if missing:
    raise KeyError(f"{what} lacks {missing}")


def resolve(personData):
  """The person with the layers of its data (style, heritage, individual) added up."""
  requireKeys(personData, personKeys, "the person's data")
  name = personData["name"]
  requireKeys(personData["base"], baseKeys, f"the base of {name}")
  style = workFolders.readData("people", f"style.{personData['style']}")
  heritage = workFolders.readData("people", f"heritage.{personData['heritage']}")
  requireKeys(style, ("drawnHead",), f"the style {personData['style']}")
  requireKeys(heritage, ("race",), f"heritage {personData['heritage']}")
  sliderValues = dict(sliders.features)
  targetWeights = {}
  paints = {}
  for what, layer in (("the style", style), ("the heritage", heritage), (f"the individual layer of {name}", personData["individual"])):
    requireKeys(layer, layerKeys, what)
    for preset, weight in layer.get("presets", {}).items():
      for slider, value in workFolders.readData("people", f"preset.{preset}")["sliders"].items():
        if not sliders.known(slider):
          raise KeyError(f"the preset {preset} names the slider {slider!r}")
        sliderValues[slider] = sliderValues.get(slider, 0.0) + value * weight
    for slider, value in layer["sliders"].items():
      if not sliders.known(slider):
        raise KeyError(f"{what} names the slider {slider!r}; the sliders are {sorted(bodySliders.sided) + sorted(bodySliders.unsided) + sorted(sliders.features)}")
      sliderValues[slider] = sliderValues.get(slider, 0.0) + value
    for target, weight in layer["targets"].items():
      targetWeights[target] = targetWeights.get(target, 0.0) + weight
    paints.update(layer["paints"])
  paints["skinShade"] = {"lit": paints["skin"]["shade"], "shade": paints["skin"]["shade"]}
  paints["skinLight"] = {"lit": paints["skinLight"]["lit"], "shade": paints["skin"]["lit"], "unshadowed": True}
  requireKeys(personData["condition"], ("dials",), f"the condition of {name}")
  return Person(name, personData["base"], heritage["race"], sliderValues, targetWeights, paints,
    personData["condition"], personData["marks"], personData["changes"], personData["faces"], style["drawnHead"])


def varied(who, change):
  """The person with a dial's end applied: base values replaced, slider values and target weights added."""
  requireKeys(change, ("base", "sliders", "targets", "paints", "hair"), f"a dial's end of {who.name}")
  sliderValues = dict(who.sliders)
  for slider, value in change["sliders"].items():
    if not sliders.known(slider):
      raise KeyError(f"a dial of {who.name} names the slider {slider!r}")
    sliderValues[slider] = sliderValues.get(slider, 0.0) + value
  targetWeights = dict(who.targets)
  for target, weight in change["targets"].items():
    targetWeights[target] = targetWeights.get(target, 0.0) + weight
  return dataclasses.replace(who, base={**who.base, **change["base"]}, sliders=sliderValues, targets=targetWeights)
