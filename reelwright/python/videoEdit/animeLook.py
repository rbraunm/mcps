"""Looks made of several parts at once, written into a shot or a track as its ordinary colour settings, looks and effects.

anime1988: hand-painted cels shot on 35 mm film and shown on television in the late 1980s. The drawing is held on twos
where it is a clip's; its colours are deep and full; the darks go down to a black that is a trace blue, the lights roll off
into a warm cream; what is bright glows warm, as light shone through the cel from behind does, and is rimmed red where it
passed through the film; the lines are a little soft; the grain shows; red and blue part a hair at the edges; and the picture
weaves a little in the gate."""
from fractions import Fraction

from videoEdit import layerEffects
from videoEdit.keyframes import Driven, isDriven
from videoEdit.timelineModel import Curves


def curveOf(points, blueUp, blueDown):
  straight = [[Fraction(0), Fraction(0)], [Fraction(255), Fraction(255)]]
  return Curves(master=[[Fraction(x), Fraction(y)] for x, y in points], red=straight, green=straight, blue=[[Fraction(0), Fraction(blueUp)], [Fraction(255), Fraction(255 - blueDown)]], smooth=True)


def anime1988(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  colour = owner.colour
  owner.colour = colour.model_copy(update={"saturation": 1 + part(0.17), "warmth": part(0.05),
    "curves": curveOf([(0, round(7 * k)), (40, 40 - round(12 * k)), (110, 110 - round(5 * k)), (190, 190 + round(5 * k)),
      (255, 255 - round(4 * k))], round(9 * k), round(22 * k))})
  high = timeline.height
  made = [layerEffects.usual("softness", size, {"amount": part(0.16), "radius": Fraction(high, 110)}),
    layerEffects.usual("halation", size, {"amount": part(0.1), "threshold": Fraction(3, 5), "radius": Fraction(high, 90)}),
    layerEffects.usual("halation", size, {"amount": part(0.22), "threshold": Fraction(9, 10), "radius": Fraction(high, 24)}, {"colour": "#FFC890"}),
    layerEffects.usual("aberration", size, {"amount": part(high / 900)}),
    layerEffects.usual("filmGrain", size, {"amount": part(0.42), "size": Fraction(high, 400)})]
  owner.effects = [effect for effect in owner.effects if effect.kind not in {other.kind for other in made}] + made
  if hasattr(owner, "transform") and not owner.isAdjustment:
    if owner.activeTake.showsMedia and owner.step == 1 and not any(take.synced for take in owner.takes):
      owner.step = 2
    # The weave of a gate: a slow wander under a pixel of a small frame, and nothing that the eye can count.
    for name, seed, far in (("positionX", 3, high / 700), ("positionY", 8, high / 500)):
      held = owner.value(name)
      if not isDriven(held):
        owner.setValue(name, Driven(expression=f"value + {far * k:.3f} * (noise(time * 5, {seed}) + noise(time * 11, {seed + 1}) / 2)", base=held))
    scale = owner.value("scale")
    if scale == 1:
      owner.setValue("scale", 1 + Fraction(1, 100))


def dreamy(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  owner.effects = [effect for effect in owner.effects if effect.kind != "softness"] + [layerEffects.usual("softness", size,
    {"amount": part(0.6), "radius": Fraction(timeline.height, 30)})]
  owner.colour = owner.colour.model_copy(update={"saturation": 1 - part(0.08), "exposure": part(0.12)})


looks = {"anime1988": anime1988, "dreamy": dreamy}
