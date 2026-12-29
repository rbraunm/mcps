import dataclasses
from common import workFolders
from . import sliders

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
  requireKeys(heritage, ("race",), f"heritage {personData['heritage']}")
  sliderValues = dict(sliders.features)
  targetWeights = {}
  paints = {}
  for what, layer in (("the style", style), ("the heritage", heritage), (f"the individual layer of {name}", personData["individual"])):
    requireKeys(layer, layerKeys, what)
    for slider, value in layer["sliders"].items():
      if slider not in sliders.registry and slider not in sliders.features:
        raise KeyError(f"{what} names the slider {slider!r}; the sliders are {sorted(sliders.registry) + sorted(sliders.features)}")
      sliderValues[slider] = sliderValues.get(slider, 0.0) + value
    for target, weight in layer["targets"].items():
      targetWeights[target] = targetWeights.get(target, 0.0) + weight
    paints.update(layer["paints"])
  return Person(name, personData["base"], heritage["race"], sliderValues, targetWeights, paints,
    personData["condition"], personData["marks"], personData["changes"], personData["faces"])
