import numpy
from . import makehuman
from .shape import displace, scaleAbout


def targetRecipe(positive, negative):
  """A slider made of MakeHuman targets: one recipe for values above zero, one for values below."""
  def slider(shape, value):
    recipe = positive if value > 0 else negative
    weights = {name: gain * abs(value) for name, gain in recipe.items()}

    def operation(coordinates):
      shaped = coordinates.copy()
      makehuman.addTargets(shaped, weights)
      return shaped
    return operation
  return slider


def headSize(shape, value):
  mask = makehuman.boneMask(len(shape.coordinates), makehuman.boneFamily("head"))
  return scaleAbout(mask, shape.center("joint-head"), 1.0 + value)


def shoulderWidth(shape, value):
  count = len(shape.coordinates)
  left = makehuman.boneMask(count, makehuman.boneFamily("clavicle.L"))
  right = makehuman.boneMask(count, makehuman.boneFamily("clavicle.R"))
  reach = value * shape.center("joint-l-shoulder")[0]
  step = (left - right)[:, None] * numpy.array([reach, 0.0, 0.0])
  return lambda coordinates: coordinates + step


registry = {
  "faceLength": targetRecipe({"head/head-rectangular": 1.0, "chin/chin-height-incr": 0.5}, {"head/head-round": 1.0, "chin/chin-height-decr": 0.5}),
  "jawWidth": targetRecipe({"head/head-square": 1.0, "chin/chin-bones-incr": 0.5}, {"head/head-triangular": 1.0, "chin/chin-bones-decr": 0.5}),
  "chinWidth": targetRecipe({"chin/chin-width-incr": 1.0}, {"chin/chin-width-decr": 1.0}),
  "chinForward": targetRecipe({"chin/chin-prominent-incr": 1.0}, {"chin/chin-prominent-decr": 1.0}),
  "cheekbone": targetRecipe({"cheek/?-cheek-bones-incr": 1.0}, {"cheek/?-cheek-bones-decr": 1.0}),
  "cheekHollow": targetRecipe({"cheek/?-cheek-volume-decr": 1.0, "cheek/?-cheek-inner-decr": 0.5}, {"cheek/?-cheek-volume-incr": 1.0, "cheek/?-cheek-inner-incr": 0.5}),
  "browRidge": targetRecipe({"eyebrows/eyebrows-trans-forward": 1.0, "eyebrows/eyebrows-trans-down": 0.6}, {"eyebrows/eyebrows-trans-backward": 1.0, "eyebrows/eyebrows-trans-up": 0.6}),
  "eyeNarrow": targetRecipe({"eyes/?-eye-height1-decr": 1.0, "eyes/?-eye-height2-decr": 1.0, "eyes/?-eye-height3-decr": 1.0}, {"eyes/?-eye-height1-incr": 1.0, "eyes/?-eye-height2-incr": 1.0, "eyes/?-eye-height3-incr": 1.0}),
  "eyeSize": targetRecipe({"eyes/?-eye-scale-incr": 1.0}, {"eyes/?-eye-scale-decr": 1.0}),
  "eyeSlant": targetRecipe({"eyes/?-eye-corner2-up": 1.0}, {"eyes/?-eye-corner2-down": 1.0}),
  "noseLength": targetRecipe({"nose/nose-scale-vert-incr": 1.0}, {"nose/nose-scale-vert-decr": 1.0}),
  "noseStraight": targetRecipe({"nose/nose-hump-decr": 0.5, "nose/nose-greek-incr": 1.0}, {"nose/nose-hump-incr": 0.5, "nose/nose-greek-decr": 1.0}),
  "noseWidth": targetRecipe({"nose/nose-scale-horiz-incr": 1.0}, {"nose/nose-scale-horiz-decr": 1.0}),
  "noseForward": targetRecipe({"nose/nose-scale-depth-incr": 1.0}, {"nose/nose-scale-depth-decr": 1.0}),
  "mouthWidth": targetRecipe({"mouth/mouth-scale-horiz-incr": 1.0}, {"mouth/mouth-scale-horiz-decr": 1.0}),
  "lipFullness": targetRecipe(
    {"mouth/mouth-upperlip-volume-incr": 1.0, "mouth/mouth-lowerlip-volume-incr": 1.0, "mouth/mouth-upperlip-height-incr": 0.5, "mouth/mouth-lowerlip-height-incr": 0.5},
    {"mouth/mouth-upperlip-volume-decr": 1.0, "mouth/mouth-lowerlip-volume-decr": 1.0, "mouth/mouth-upperlip-height-decr": 0.5, "mouth/mouth-lowerlip-height-decr": 0.5}),
  "neckWidth": targetRecipe({"neck/neck-scale-horiz-incr": 1.0, "neck/neck-scale-depth-incr": 1.0}, {"neck/neck-scale-horiz-decr": 1.0, "neck/neck-scale-depth-decr": 1.0}),
  "chestTaper": targetRecipe({"torso/torso-vshape-incr": 1.0}, {"torso/torso-vshape-decr": 1.0}),
  "headSize": headSize,
  "shoulderWidth": shoulderWidth,
}

features = {
  "irisSize": 0.36,
  "irisRim": 0.16,
  "pupilSize": 0.36,
  "lidLine": 0.0022,
  "browThickness": 0.2,
  "browGap": 0.14,
  "browSlant": 0.1,
  "browArch": 0.04,
  "browLength": 1.3,
}
