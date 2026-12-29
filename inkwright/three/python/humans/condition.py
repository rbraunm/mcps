import json
import numpy
from . import meshData, person, shaping

prefix = "dial."


def build(figure, baseCoordinates):
  """Condition dials: custom properties dial.<name> (0 to 1) on the rig; each moves the body's shape smoothly between its low end and the person as built, and tells the picture and the hair what goes with it."""
  who, rig, body, shape = figure.who, figure.rig, figure.body, figure.shape
  basis = meshData.readCoordinates(body.data)
  for name, dial in who.condition["dials"].items():
    person.requireKeys(dial, ("value", "low"), f"the dial {name} of {who.name}")
    lowShape = shaping.shapeOf(person.varied(who, dial["low"]), baseCoordinates, shape.groups, shape.polygons, finishLike=shape)
    posed = basis + (lowShape.coordinates - shape.coordinates)
    control = prefix + name
    rig[control] = float(dial["value"])
    rig.id_properties_ui(control).update(min=0.0, max=1.0)
    followed = [(follower, meshData.readCoordinates(follower.data) + binding.follow(posed) - binding.follow(basis)) for follower, binding in figure.followers]
    for item, coordinates in [(body, posed)] + followed:
      if item.data.shape_keys is None:
        item.shape_key_add(name="Basis")
      key = item.shape_key_add(name=f"{control}.low")
      key.data.foreach_set("co", numpy.ascontiguousarray(coordinates).reshape(-1))
      fallingWith(key.driver_add("value"), rig, control)
    for paintName, colors in dial["low"]["paints"].items():
      material = figure.paint(paintName)
      material["dial"] = name
      material["litLow"] = colors["lit"]
      material["shadeLow"] = colors["shade"]
    rig[f"{control}.hair"] = json.dumps(dial["low"]["hair"])


def fallingWith(curve, rig, control):
  """Drives the curve's property with 1 minus the rig's property, by the curve's own polynomial instead of a scripted expression."""
  driver = curve.driver
  driver.type = "AVERAGE"
  variable = driver.variables.new()
  variable.name = "dial"
  variable.type = "SINGLE_PROP"
  variable.targets[0].id = rig
  variable.targets[0].data_path = f'["{control}"]'
  for modifier in list(curve.modifiers):
    curve.modifiers.remove(modifier)
  polynomial = curve.modifiers.new("GENERATOR")
  polynomial.mode = "POLYNOMIAL"
  polynomial.poly_order = 1
  polynomial.coefficients = (1.0, -1.0)
