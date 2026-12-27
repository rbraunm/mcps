"""Looks made of several parts at once, written into a shot or a track as its ordinary colour settings, looks and effects.

anime1988: hand-painted cels shot on 35 mm film and shown on television in the late 1980s. The drawing is held on twos
where it is a clip's; its colours are deep and full; the darks go down to a black that is a trace blue, the lights roll off
into a warm cream; what is bright glows warm, as light shone through the cel from behind does, and is rimmed red where it
passed through the film; the lines are a little soft; the grain shows; red and blue part a hair at the edges; and the picture
weaves a little in the gate.
cel1986: a photographed cel of the middle 1980s, by what one such picture measures: every edge a little soft, a fine grain, alike
in dark and light and gone in pure black and white, and nothing else, for its colours are the paint's, its blacks stay black, and no light runs
over the lines in front of it.
celGlow: what fire and light throw on the painted ground behind them there: for a copy of their layer that lies under it, so that
the drawing keeps its own colours. The glow has the drawing's colours, half as bright at its edge, a tenth a twentieth of the height out.
dreamy: a soft veil of light. memory: nearly grey, warm and soft, darker towards the corners. moonlit: a day picture taken for
night, blue and dim. bleached: silver left in the print, little colour, hard darks and lights."""
from fractions import Fraction

from videoEdit import layerEffects
from videoEdit.keyframes import Driven, isDriven
from videoEdit.timelineModel import Curves, Vignette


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


def cel1986(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  owner.look = owner.look.model_copy(update={"blur": part(timeline.height / 1900)})
  owner.effects = [effect for effect in owner.effects if effect.kind not in ("filmGrain", "celGrain")] + [layerEffects.usual("celGrain", size,
    {"amount": part(0.19)})]


def celGlow(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  owner.effects = [effect for effect in owner.effects if effect.kind != "halation"] + [layerEffects.usual("halation", size, {"amount": part(amount),
    "threshold": Fraction(3, 10), "radius": Fraction(round(timeline.height * radius), 1080)}, {"colour": "#FFFFFF"}) for amount, radius in ((1, 16), (0.3, 50))]
  owner.blend = "screen"


def dreamy(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  owner.effects = [effect for effect in owner.effects if effect.kind != "softness"] + [layerEffects.usual("softness", size,
    {"amount": part(0.6), "radius": Fraction(timeline.height, 30)})]
  owner.colour = owner.colour.model_copy(update={"saturation": 1 - part(0.08), "exposure": part(0.12)})


def withVignette(owner, amount):
  owner.look = owner.look.model_copy(update={"vignette": Vignette(amount=amount, radius=Fraction(4, 5), softness=Fraction(3, 5))})


def memory(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  owner.colour = owner.colour.model_copy(update={"saturation": 1 - part(0.78), "warmth": part(0.12),
    "curves": curveOf([(0, round(22 * k)), (128, 128 + round(8 * k)), (255, 255 - round(10 * k))], round(4 * k), round(16 * k))})
  owner.effects = [effect for effect in owner.effects if effect.kind not in ("softness", "filmGrain")] + [layerEffects.usual("softness", size,
    {"amount": part(0.55), "radius": Fraction(timeline.height, 40)}), layerEffects.usual("filmGrain", size, {"amount": part(0.3)})]
  withVignette(owner, part(0.35))


def moonlit(timeline, owner, strength):
  k = float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  owner.colour = owner.colour.model_copy(update={"saturation": 1 - part(0.45), "warmth": -part(0.9), "exposure": -part(1.1),
    "curves": curveOf([(0, 0), (128, 128 - round(18 * k)), (255, 255 - round(28 * k))], round(10 * k), 0)})
  withVignette(owner, part(0.4))


def bleached(timeline, owner, strength):
  size, k = (timeline.width, timeline.height), float(strength)
  part = lambda level: Fraction(round(1000 * level * k), 1000)
  owner.colour = owner.colour.model_copy(update={"saturation": 1 - part(0.55), "contrast": 1 + part(0.18),
    "curves": curveOf([(0, 0), (64, 64 - round(14 * k)), (190, 190 + round(14 * k)), (255, 255)], 0, 0)})
  owner.effects = [effect for effect in owner.effects if effect.kind != "filmGrain"] + [layerEffects.usual("filmGrain", size, {"amount": part(0.6)})]


looks = {"anime1988": anime1988, "cel1986": cel1986, "celGlow": celGlow, "dreamy": dreamy, "memory": memory, "moonlit": moonlit, "bleached": bleached}
