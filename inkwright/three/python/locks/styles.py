from common import workFolders

personSliders = ("length", "volume")
personParts = ("style", "strand", "paints") + personSliders
sliderRange = (0.2, 3.0)


def hairOf(personHair):
  """A person's head of hair in full: the style's drawn locks with the strand's nature, and the person's paints and sliders."""
  unknown = set(personHair) - set(personParts)
  if unknown:
    raise ValueError(f"hair data has unknown parts {sorted(unknown)}")
  for slider in personSliders:
    if not sliderRange[0] <= personHair[slider] <= sliderRange[1]:
      raise ValueError(f"hair slider {slider} is {personHair[slider]}, outside {sliderRange[0]} to {sliderRange[1]}")
  style = workFolders.readData("hair", f"style.{personHair['style']}")
  strand = workFolders.readData("hair", f"strand.{personHair['strand']}")
  volume = personHair["volume"]
  return {
    "paints": personHair["paints"],
    "cap": {**style["cap"], "lift": style["cap"]["lift"] * volume, "swell": [part * volume for part in style["cap"]["swell"]]},
    "swing": style["swing"],
    "step": style["step"],
    "clearance": style["clearance"],
    "length": personHair["length"],
    "volume": volume,
    "defaults": {**strand["defaults"], **style["defaults"]},
    "locks": style["locks"],
  }
