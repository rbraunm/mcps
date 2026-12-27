"""Looks made of several parts at once, written into a shot or a track as its ordinary colour settings, looks and effects.

anime1988: hand-painted cels shot on 35 mm film and shown on television in the late 1980s. The drawing is held on twos
where it is a clip's; its colours are full and a little warm, with blacks that are not quite black and a trace blue and whites that roll
off; the light of what is bright spreads softly and rims red where it passed through the film; the grain is there but fine; red and
blue part a hair at the edges; and the picture weaves a little in the gate."""
from fractions import Fraction

from videoEdit import layerEffects
from videoEdit.keyframes import Driven, isDriven
from videoEdit.timelineModel import Curves


def curveOf(points, blueUp):
  straight = [[Fraction(0), Fraction(0)], [Fraction(255), Fraction(255)]]
  return Curves(master=[[Fraction(x), Fraction(y)] for x, y in points], red=straight, green=straight, blue=[[Fraction(0), Fraction(blueUp)], [Fraction(255), Fraction(255 - blueUp)]], smooth=True)


def anime1988(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  colour = owner.colour
  owner.colour = colour.model_copy(update={"saturation": 1 + part(0.04), "warmth": part(0.1),
    "curves": curveOf([(0, round(12 * k)), (64, 64 + round(3 * k)), (128, 128 + round(4 * k)), (200, 200 + round(3 * k)),
      (255, 255 - round(9 * k))], round(7 * k))})
  high = timeline.height
  made = [layerEffects.usual("softness", size, {"amount": part(0.38), "radius": Fraction(high, 80)}),
    layerEffects.usual("halation", size, {"amount": part(0.14), "threshold": Fraction(3, 5), "radius": Fraction(high, 90)}),
    layerEffects.usual("aberration", size, {"amount": part(high / 1000)}),
    layerEffects.usual("filmGrain", size, {"amount": part(0.26), "size": Fraction(high, 480), "colour": Fraction(3, 10)})]
  owner.effects = [effect for effect in owner.effects if effect.kind not in {other.kind for other in made}] + made
  if hasattr(owner, "transform"):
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
