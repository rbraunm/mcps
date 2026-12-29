import numpy
from . import bodySliders, drawnFace, eyes, makehuman, sliders
from .shape import Shape, scaleUniform


def shapeOf(who, shared, finishLike=None):
  """The base mesh's coordinates shaped into the person: build, MakeHuman targets, body sliders, the person's height and the feet on the ground (or the same finish as another shape of this person), then the head: the drawn face, then the sliders."""
  groups = shared.groups
  coordinates = shared.baseCoordinates.copy()
  makehuman.addTargets(coordinates, makehuman.macroTargets(who.base, who.race))
  crownAboveNeck = coordinates[groups["body"], 2].max() - coordinates[groups["joint-neck"], 2].mean()
  makehuman.addTargets(coordinates, who.targets)
  shape = Shape(coordinates, groups, shared.polygons)
  for name, (slider, furthest) in bodySliders.sided.items():
    for side in sliders.sides:
      value = who.sliders.get(name, 0.0) + who.sliders.get(f"{name}.{side}", 0.0)
      sliders.requireReach(who.name, name, value, furthest)
      if value != 0.0:
        shape.apply(slider(shape, value, side))
  for name, (slider, furthest) in bodySliders.unsided.items():
    value = who.sliders.get(name, 0.0)
    sliders.requireReach(who.name, name, value, furthest)
    if value != 0.0:
      shape.apply(slider(shape, value))
  if finishLike is None:
    sole = shape.coordinates[groups["body"], 2].min()
    factor = who.base["height"] / (shape.center("joint-neck")[2] - sole + crownAboveNeck)
    shape.finish = [scaleUniform(factor), sliders.moved(numpy.ones(len(coordinates)), (0.0, 0.0, -sole * factor))]
  else:
    shape.finish = finishLike.finish
  for operation in shape.finish:
    shape.apply(operation)
  if who.face:
    shape.apply(drawnFace.warp(shape, shared, who.face))
  for name, slider in sliders.registry.items():
    value = who.sliders.get(name, 0.0)
    sliders.requireReach(who.name, name, value, sliders.reach)
    if value != 0.0:
      shape.apply(slider(shape, value))
  shape.apply(eyes.lidsOffBalls(shape))
  return shape
