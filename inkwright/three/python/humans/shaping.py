import numpy
from . import eyes, makehuman, sliders
from .shape import Shape, scaleUniform


def shapeOf(who, baseCoordinates, groups, polygons, finishLike=None):
  """The base mesh's coordinates shaped into the person: build, MakeHuman targets, sliders, then height and feet on the ground (or the same finish as another shape of this person)."""
  coordinates = baseCoordinates.copy()
  makehuman.addTargets(coordinates, makehuman.macroTargets(who.base, who.race))
  makehuman.addTargets(coordinates, who.targets)
  shape = Shape(coordinates, groups, polygons)
  for name, value in who.sliders.items():
    if name not in sliders.features and abs(value) > sliders.reach:
      raise ValueError(f"{who.name}: the slider {name} at {value} is beyond its reach of {sliders.reach}")
  for name, slider in sliders.sided.items():
    for side in sliders.sides:
      value = who.sliders.get(name, 0.0) + who.sliders.get(f"{name}.{side}", 0.0)
      if value != 0.0:
        shape.apply(slider(shape, value, side))
  for name, slider in sliders.registry.items():
    value = who.sliders.get(name, 0.0)
    if value != 0.0:
      shape.apply(slider(shape, value))
  shape.apply(eyes.lidsOffBalls(shape))
  if finishLike is not None:
    for operation in finishLike.finish:
      shape.apply(operation)
    return shape
  heights = shape.coordinates[groups["body"], 2]
  toHeight = scaleUniform(who.base["height"] / (heights.max() - heights.min()))
  shape.apply(toHeight)
  toGround = sliders.moved(numpy.ones(len(coordinates)), (0.0, 0.0, -shape.coordinates[groups["body"], 2].min()))
  shape.apply(toGround)
  shape.finish = [toHeight, toGround]
  return shape
