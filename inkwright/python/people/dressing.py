"""A clothed person as a drawing: each piece of cloth is drawn whole first, a line round it and inside that its colour where the light does not fall,
or black where it has none, and what the light leaves on it is a few long shapes with corners laid on that. Every shape is a path of few knots, so whoever
does not like one moves its knots."""
import math
import random

import cv2
import numpy

from artwork.curves import DrawingError
from artwork.evaluation import placing
from people.seeing import seenFrom, turnedToward
from people.solving import sides, unit

ink = "ink"
darkest = 0.3
rimWidth = 0.042
# How broad the line round a piece of cloth is, in head lengths.
line = 0.022
pleats = 12


def lerp(first, second, share):
  return numpy.asarray(first) * (1 - share) + numpy.asarray(second) * share


def shadeOf(aside, toViewer):
  """Where across a round thing the light ends: never so far out that nothing is left of it, nor so far in that more than half is lit."""
  across = numpy.linspace(1, -1, 201)
  lit = across * aside + numpy.sqrt(1 - across ** 2) * toViewer > darkest
  if not lit.any():
    return 0.55
  first = int(numpy.argmax(lit))
  rest = numpy.flatnonzero(~lit[first:])
  return float(numpy.clip(across[first + rest[0]] if len(rest) else -1, -0.12, 0.5))


def acrossOf(figure, axis, side):
  """Where the light ends across something round that goes along an axis, side being the way to its lit edge in the picture."""
  edge = numpy.array([*side, 0])
  toViewer = numpy.cross(axis, edge)
  return shadeOf(figure.light @ edge, figure.light @ (toViewer if toViewer[2] < 0 else -toViewer))


def inside(spots, by):
  """The same outline so much farther in all round."""
  places = numpy.array([spot for spot, _ in spots], float)
  after = numpy.roll(places, -1, axis=0)
  way = 1.0 if (places[:, 0] * after[:, 1] - after[:, 0] * places[:, 1]).sum() > 0 else -1.0
  told = []
  for index, (here, isCorner) in enumerate(spots):
    comes, goes = places[index] - places[index - 1], after[index] - places[index]
    inward = [numpy.array([-edge[1], edge[0]]) * way / numpy.linalg.norm(edge) for edge in (comes, goes) if numpy.linalg.norm(edge) > 1e-9]
    if not inward:
      told.append((here, isCorner))
      continue
    between = sum(inward)
    sharp = numpy.linalg.norm(between) / len(inward)
    # At a corner the two sides meet farther in than either lies, but a thin tip is not drawn out for that.
    told.append((numpy.asarray(here, float) + between / max(numpy.linalg.norm(between), 1e-9) * by / max(sharp, 0.45), isCorner))
  return told


class Tube:
  """A piece of cloth round a stretch of bone, as it lies in the picture: a spot on it is a share of the way along and a share
  across, 1 at the edge that has the light and -1 at the other. shade is where across the light ends."""

  def __init__(self, figure, start, end, profile, ease):
    (x0, y0, z0, n0), (x1, y1, z1, n1) = figure.seen.seen(start), figure.seen.seen(end)
    self.start, self.end, self.near, self.depth = numpy.array([x0, y0]), numpy.array([x1, y1]), (n0, n1), (z0 + z1) / 2
    way = self.end - self.start
    self.length = max(1e-3, numpy.linalg.norm(way))
    self.way = way / self.length
    self.across = numpy.array([-self.way[1], self.way[0]])
    if self.across @ figure.light[:2] < 0:
      self.across = -self.across
    self.shares, widths = zip(*profile)
    self.widths = [width + ease for width in widths]
    self.shade, self.fine = acrossOf(figure, unit(figure.seen.matrix @ (end - start)), self.across), figure.fine

  def half(self, along):
    return float(numpy.interp(along, self.shares, self.widths)) * float(numpy.interp(along, (0, 1), self.near))

  def at(self, along, across, grown=0):
    return lerp(self.start, self.end, along) + self.across * (across * self.half(along) + math.copysign(1, across) * grown * self.fine)


class Figure:
  def __init__(self, body, eye, light, rim, fine=1.0):
    """fine: how broad the lines round his pieces are against those of a figure drawn to stand alone: who is seen large in a picture has finer ones."""
    self.body, self.person, self.seen, self.fine = body, body.person, seenFrom(body, eye), fine
    self.light, self.rim, self.scale = unit(numpy.array(light, float)), rim, body.person.headLength
    self.clothes = body.person.clothes
    self.paths, self.marks = {}, []

  # What is put on the paper.

  def written(self, spots):
    return [f"{round(float(x) * self.scale, 1) + 0:g},{round(float(y) * self.scale, 1) + 0:g}{'!' if corner else ''}" for (x, y), corner in spots]

  def fill(self, name, style, spots, tension=1.6, under=None):
    """under: the style a piece has inside its line where the light does not fall; the piece itself is then the line round that."""
    self.paths[name] = {"knots": self.written(spots), "closed": True, "tension": tension}
    self.marks.append({"id": name, "kind": "fill", "within": [name], "style": style})
    if under:
      # So small a piece that nothing is left inside its line stays the line.
      within, knots = [], []
      for spot in inside(spots, line * self.fine):
        if self.written([spot])[0].rstrip("!") not in knots:
          within.append(spot)
          knots.append(self.written([spot])[0].rstrip("!"))
      if len(within) > 2:
        self.fill(f"{name}Shade", under, within, tension)

  def stroke(self, name, style, spots, widths):
    self.paths[name] = {"knots": self.written(spots), "tension": 1.4}
    self.marks.append({"id": name, "kind": "stroke", "along": [name], "widths": [[share, round(width * self.scale, 2)] for share, width in widths],
      "style": style})

  def placed(self, name, part, spot, turn, scale, flip=False, settings=None, joint=(0, 0)):
    x, y = numpy.asarray(spot, float) * self.scale - placing((0, 0), scale, 1, turn, flip)[:, :2] @ numpy.asarray(joint, float)
    self.marks.append({"id": name, "kind": "part", "part": part, "at": f"{x:.1f},{y:.1f}", "turn": round(float(turn), 1), "scale": round(scale, 3),
      "flip": flip, "set": settings or {}})

  def rimAlong(self, name, spots, width=rimWidth):
    if self.rim:
      self.stroke(f"{name}Rim", self.rim, spots, [(0, 0), (0.25, width), (0.7, width * 0.7), (1, 0)])

  # Pieces round a bone.

  def blackOf(self, name, tube, roundStart=True, roundEnd=True, sag=0.03, under=None):
    """The whole piece, a little larger than it is, and more so on the side away from the light: black, or with under a line round that style."""
    thin, thick = 0.02, 0.05
    ends = []
    for share, isRound, outward in ((1, roundEnd, 1), (0, roundStart, -1)):
      half, middle = tube.half(share), lerp(tube.start, tube.end, share)
      ends.append([(middle + tube.way * outward * half * 0.72 + tube.across * half * 0.72 * outward, False), (middle + tube.way * outward * (half + 0.03), False),
        (middle + tube.way * outward * half * 0.72 - tube.across * half * 0.74 * outward, False)] if isRound else [(middle + tube.way * outward * 0.04, False)])
    # Cloth hangs: the lower side is fuller than the upper one.
    sagging = sag * (1 if tube.across[1] < 0 else -1)
    lit = [(tube.at(0, 1, thin), not roundStart), (tube.at(0.35, 1, thin + 0.01), False), (tube.at(0.72, 1, thin - 0.01), False), (tube.at(1, 1, thin), not roundEnd)]
    dark = [(tube.at(1, -1, thick), not roundEnd), (tube.at(0.7, -1, thick + sagging), False), (tube.at(0.3, -1, thick + sagging * 0.6), False),
      (tube.at(0, -1, thick), not roundStart)]
    self.fill(name, ink, [*lit, *ends[0], *dark, *ends[1]], tension=1.2, under=under)

  def litOf(self, name, style, tube, begin, end, fromShade=(), fromEdge=(), edge=0.88):
    """What the light leaves on a piece: along its edge from begin to end, back along the shade. The black bites into it with long
    wedges, each (root, tip, how deep, how broad at the root), along the piece."""
    shade, room = tube.shade, edge - tube.shade
    spots = [(tube.at(begin, edge * 0.97), True)] if begin >= 0 else [(tube.at(begin, 0.25), True), (tube.at(begin * 0.6, 0.72), False)]
    if fromEdge and begin < 0:
      spots.append((tube.at(0.12, edge), False))
    for root, tip, deep, broad in sorted(fromEdge):
      spots += [(tube.at(root - broad / 2, edge), True), (tube.at(tip, edge - deep * room), True), (tube.at(root + broad / 2, edge), True)]
    if not fromEdge:
      spots.append((tube.at((begin + end) / 2, edge), False))
    spots += [(tube.at(end, edge * 0.95), True), (tube.at(end - 0.05, shade + 0.3 * room), True)]
    for root, tip, deep, broad in sorted(fromShade, reverse=True):
      spots += [(tube.at(root + broad / 2, shade + 0.04), True), (tube.at(tip, shade + deep * room), True), (tube.at(root - broad / 2, shade - 0.02), True)]
    spots.append((tube.at(max(0, begin) + 0.12, shade), True))
    self.fill(name, style, spots)

  # Arms and hands.

  def arm(self, side):
    coat, joints, volumes = self.clothes.coat, self.body.joints, self.person.volumes
    shoulder, elbow, wrist = (joints[side + name] for name in ("Shoulder", "Elbow", "Wrist"))
    # On a raised forearm the sleeve falls back towards the elbow.
    raised = max(0.0, float(unit(elbow - wrist)[1]))
    reach = 0.96 - 0.34 * max(0, raised - 0.45) / 0.55
    upper = Tube(self, shoulder, elbow, volumes.upperArm, coat.ease)
    fore = Tube(self, elbow, lerp(elbow, wrist, reach), [(min(1, place / reach), width) for place, width in volumes.forearm], coat.ease * 1.1)
    bend = 180 - math.degrees(math.acos(numpy.clip(unit(shoulder - elbow) @ unit(wrist - elbow), -1, 1)))
    inner = lerp(upper.start, fore.end, 0.5) - upper.end

    def black(tube):
      if tube is fore:
        if reach < 0.94:
          self.bare(f"{side}Wrist", Tube(self, elbow, wrist, volumes.forearm, 0), reach - 0.08)
        self.hand(side)
      self.blackOf(f"{side}{'Upper' if tube is upper else 'Fore'}", tube, roundEnd=tube is upper, under=coat.dark)
    lit = lambda tube: self.sleeve(f"{side}{'Upper' if tube is upper else 'Fore'}", tube, tube is upper, bend, inner)
    pieces = [fore, upper] if fore.depth > upper.depth else [upper, fore]
    # A nearly straight sleeve is one piece of cloth; in a sharp bend one half of it lies before the other.
    for steps in ((black, lit),) if bend > 100 else ((black,), (lit,)):
      for tube in pieces:
        for step in steps:
          step(tube)

  def sleeve(self, name, tube, isUpper, bend, inner):
    coat = self.clothes.coat
    # Along the upper arm the elbow is at its end, along the forearm at its beginning.
    place = (lambda share: share) if isUpper else (lambda share: 1 - share)
    begin, end = (-0.1, 0.95) if isUpper else (0.03, 0.95)
    if bend <= 40:
      # Pulled straight: the folds run from the shoulder and from the wrist towards the elbow.
      folds = [(0.86, 0.36, 0.6, 0.12), (0.3, 0.62, 0.3, 0.12)] if isUpper else [(0.2, 0.66, 0.55, 0.12), (0.84, 0.5, 0.36, 0.1)]
      self.litOf(f"{name}Lit", coat.style, tube, begin, end, fromShade=folds)
    elif tube.across @ inner > 0:
      # Wedges come out of the inside of the bend; the outside is drawn smooth over the elbow.
      self.litOf(f"{name}Lit", coat.style, tube, begin, end, fromEdge=[(place(0.88), place(0.42), 0.62, 0.1)], fromShade=[(place(0.62), place(0.24), 0.5, 0.12)])
    else:
      self.litOf(f"{name}Lit", coat.style, tube, begin, end, fromShade=[(place(0.88), place(0.42), 0.62, 0.1), (place(0.66), place(0.3), 0.36, 0.08)])
    if self.light[:2] @ tube.across > 0.35:
      self.rimAlong(name, [(tube.at(0.08, 1), False), (tube.at(0.5, 1.02), False), (tube.at(0.94, 1), False)])

  def bare(self, name, tube, begin):
    skin = self.person.skin
    self.fill(name, ink, [(tube.at(begin, 1, 0.02), True), (tube.at(1.05, 1, 0.02), True), (tube.at(1.05, -1, 0.02), True), (tube.at(begin, -1, 0.02), True)])
    self.fill(f"{name}Skin", skin.style, [(tube.at(begin, 0.9), True), (tube.at(1.05, 0.9), True), (tube.at(1.05, -0.85), True), (tube.at(begin, -0.85), True)])
    self.fill(f"{name}Shade", skin.dark, [(tube.at(begin, tube.shade - 0.2), True), (tube.at(1.05, tube.shade), True), (tube.at(1.05, -0.85), True),
      (tube.at(begin, -0.85), True)])

  def hand(self, side):
    look = self.body.person.look
    if look is not None and look.noHand == side:
      return
    pose = self.body.pose.hands.get(side)
    part = self.fitting(pose.shape if pose else "open", 0)
    wrist, along = self.body.joints[f"{side}Wrist"], self.body.frames[f"{side}Hand"][0]
    first, second = (numpy.array(self.seen.seen(point)[:2]) for point in (wrist, wrist + along * 0.3))
    near = self.seen.seen(wrist + along * 0.25)[3]
    way = math.degrees(math.atan2(*(second - first)[::-1]))
    # A drawing is mirrored rather than stood on its head, so that the light stays where it was.
    flip = abs((way - part.points + 180) % 360 - 180) > 100
    self.placed(f"{side}Hand", part.part, first, way - (180 - part.points if flip else part.points), self.scale * near / part.unitsPerHead, flip, part.set, part.joint)

  def fitting(self, shape, faces):
    """Of the drawings of a thing the one that shows it most nearly as it is seen."""
    those = [part for part in self.person.drawn if part.shows == shape]
    if not those:
      raise DrawingError(f"there is no drawing of his that shows a {shape}")
    return min(those, key=lambda part: abs((part.faces - faces + 180) % 360 - 180))

  # The trunk.

  def trunkAt(self, share):
    """The middle of the trunk at a share of the spine, how far it goes aside and forward there, and its frame."""
    joints, frames, ease = self.body.joints, self.body.frames, self.clothes.coat.ease
    shares, wide, deep = zip(*self.person.volumes.trunk)
    start, loin, end = joints["pelvis"], joints["loin"], joints["neck"]
    middle = loin + (loin - (start + end) / 2) * 0.5
    spot = start * (1 - share) ** 2 + middle * 2 * share * (1 - share) + end * share ** 2
    frame = turnedToward(frames["pelvis"], frames["chest"], min(1, max(0, share / 0.75)))
    return spot, float(numpy.interp(share, shares, wide)) + ease, float(numpy.interp(share, shares, deep)) + ease, frame

  def across(self, share):
    """The middle of the trunk in the picture, how far and which way its lit edge lies from there, and which way it goes up."""
    spot, wide, deep, frame = self.trunkAt(share)
    x, y, _, near = self.seen.seen(spot)
    above, below = (numpy.array(self.seen.seen(self.trunkAt(value)[0])[:2]) for value in (share + 0.04, share - 0.04))
    way = unit(above - below)
    side = numpy.array([-way[1], way[0]])
    side = side if side @ self.light[:2] > 0 else -side
    reach = math.hypot(wide * (self.seen.matrix @ frame[2])[:2] @ side, deep * (self.seen.matrix @ frame[0])[:2] @ side) * near
    return numpy.array([x, y]), side * reach, way

  def on(self, share, across, grown=0):
    middle, reach, _ = self.across(share)
    return middle + reach * across + unit(reach) * math.copysign(1, across) * grown * self.fine

  def frontAcross(self, share):
    """Where across the middle of his front lies, and whether it is to be seen."""
    spot, _, deep, frame = self.trunkAt(share)
    middle, reach, _ = self.across(share)
    front = numpy.array(self.seen.seen(spot + frame[0] * deep)[:2])
    return float((front - middle) @ reach / (reach @ reach)), (self.seen.matrix @ frame[0])[2] < 0.1

  def trunk(self):
    coat, joints = self.clothes.coat, self.body.joints
    flat = lambda name: numpy.array(self.seen.seen(joints[name])[:2])
    _, toLit, way = self.across(0.8)
    toLit = unit(toLit)
    lit, dark = sorted(sides, key=lambda side: -flat(f"{side}Shoulder") @ toLit)
    top = {side: flat(f"{side}Shoulder") + way * (self.person.volumes.upperArm[0][1] + coat.ease * 0.6) for side in sides}
    neck, waist = flat("neck"), coat.belt - 0.03
    self.fill("trunk", ink, [(self.on(waist, 1, 0.02), True), (self.on(0.36, 1, 0.05), False), (self.on(0.56, 1, 0.02), False), (self.on(0.74, 1, 0.02), False),
      (top[lit], False), (neck + toLit * 0.34 + way * 0.16, False), (neck - toLit * 0.34 + way * 0.16, False), (top[dark] - toLit * 0.03, False),
      (self.on(0.74, -1, 0.05), False), (self.on(0.5, -1, 0.05), False), (self.on(0.34, -1, 0.07), False), (self.on(waist, -1, 0.04), True)], tension=1.2, under=coat.dark)
    shade = acrossOf(self, unit(self.seen.matrix @ (joints["neck"] - joints["pelvis"])), toLit)
    reach = lambda share: shade + share * (0.9 - shade)
    middle, whole, _ = self.across(0.94)
    outer = min(1.25, float((top[lit] - middle) @ whole / (whole @ whole)) * 0.8)
    self.fill("trunkLit", coat.style, [(self.on(waist + 0.03, reach(0.94)), True), (self.on(0.42, 0.93), False), (self.on(0.7, 0.9), True), (self.on(0.86, outer * 0.86), False),
      (self.on(0.97, outer * 0.72), True), (self.on(1.0, 0.36), True), (self.on(0.93, reach(0.12)), True), *self.pulled(dark, reach),
      # From the belt others rise.
      (self.on(0.46, reach(-0.06)), False), (self.on(0.33, reach(0.04)), True), (self.on(0.54, reach(0.46)), True), (self.on(waist + 0.03, reach(0.3)), True),
      (self.on(waist + 0.03, reach(0.52)), True), (self.on(waist + 0.2, reach(0.7)), True), (self.on(waist + 0.03, reach(0.66)), True)])
    self.rimAlong("trunk", [(self.on(0.3, 1.0), False), (self.on(0.5, 1.02), False), (self.on(0.7, 1.0), False)], rimWidth * 0.8)
    if self.frontAcross(0.6)[1]:
      self.stroke("opening", ink, [(self.on(share, self.frontAcross(share)[0]), False) for share in (0.98, 0.75, 0.5, waist)], [(0, 0.03), (0.5, 0.045), (1, 0.03)])
      for number, share in enumerate((0.86, 0.68, 0.5) if coat.toggle else ()):
        way, front = self.across(share)[2], self.frontAcross(share)[0]
        if abs(front) < 0.75:
          self.placed(f"toggle{number}", coat.toggle, self.on(share, front), math.degrees(math.atan2(way[0], -way[1])), self.scale / 100)

  def pulled(self, side, reach):
    """The edge of the light across the breast: an arm that is stretched or raised pulls the cloth into long folds towards its shoulder,
    one that hangs leaves a single wedge from the armpit."""
    joints = self.body.joints
    arm = joints[f"{side}Elbow"] - joints[f"{side}Shoulder"]
    lifted = float(numpy.clip((unit(arm) @ self.body.frames["chest"][1] + 0.35) / 1.1, 0, 1))
    if lifted < 0.2:
      return [(self.on(0.8, reach(0.0)), True), (self.on(0.55, reach(0.7)), True), (self.on(0.66, reach(-0.02)), True)]
    # The higher the arm, the steeper the folds run up to it.
    top, far = 0.8 + 0.22 * lifted, 0.45 + 0.3 * lifted
    return [(self.on(top, -far), True), (self.on(0.78, reach(0.05)), True), (self.on(top - 0.1, -far - 0.12), True), (self.on(0.6, reach(0.62)), True), (self.on(top - 0.2, -far + 0.05), True),
      (self.on(0.6, reach(0.1)), True), (self.on(top - 0.3, -far * 0.7), True), (self.on(0.5, reach(0.5)), True)]

  def belt(self):
    coat = self.clothes.coat
    low, high = coat.belt - 0.07, coat.belt + 0.04
    self.fill("belt", ink, [(self.on(low, 1, 0.04), True), (self.on(low + 0.01, 0), False), (self.on(low, -1, 0.05), True), (self.on(high, -1, 0.05), True),
      (self.on(high + 0.01, 0), False), (self.on(high, 1, 0.04), True)])
    self.fill("beltLit", coat.beltStyle, [(self.on(low + 0.025, 0.92), True), (self.on(low + 0.035, 0.3), False), (self.on(low + 0.03, -0.35), True),
      (self.on(high - 0.02, -0.2), True), (self.on(high - 0.015, 0.3), False), (self.on(high - 0.025, 0.92), True)])

  def collar(self):
    coat = self.clothes.coat
    middle, reach, way = self.across(0.97)
    side = unit(reach)
    low, high, half = middle - way * 0.12, middle + way * (0.06 + coat.collar), numpy.linalg.norm(reach) * 0.9 + 0.06
    gap = float(numpy.clip(self.frontAcross(0.95)[0], -0.7, 0.7)) * 0.4
    self.fill("collar", ink, [(low + side * (half + 0.12), True), (high + side * (half - 0.02), True), (high + side * (gap + 0.16) - way * 0.06, True),
      (low + side * gap - way * 0.16, True), (high + side * (gap - 0.14) - way * 0.04, True), (high - side * (half - 0.04), True), (low - side * (half + 0.14), True),
      (low + side * gap - way * 0.24, True)], under=coat.dark)
    self.fill("collarLit", coat.style, [(low + side * (half + 0.04), True), (high + side * (half - 0.08) - way * 0.03, True), (high + side * (gap + 0.2) - way * 0.1, True),
      (low + side * (gap + 0.08) - way * 0.08, True)])

  # The skirt of the coat.

  def ring(self, share):
    """Spots round him at a share of the way down the skirt: each line of the cloth hangs from the belt, swings out as far as the
    skirt flares or a thigh pushes it, and keeps its length."""
    coat, chance, stand = self.clothes.coat, random.Random(11), numpy.array([0.0, 1.0, 0.0])
    spot, wide, deep, frame = self.trunkAt(coat.belt - 0.02)
    result = []
    for index in range(pleats):
      angle = 2 * math.pi * (index + 0.5 + chance.uniform(-0.2, 0.2)) / pleats
      way = frame[0] * math.cos(angle) + frame[2] * math.sin(angle)
      down = unit(stand - way * (stand @ way) * 0.8)
      begin = spot + way * math.hypot(math.cos(angle) * deep, math.sin(angle) * wide)
      swing = math.degrees(math.atan(coat.flare * 0.35)) + 5 * (-1) ** index
      for wider in numpy.arange(80, swing, -3):
        if any(self.pushed(begin + (down * math.cos(math.radians(wider)) + way * math.sin(math.radians(wider))) * coat.skirt * part) for part in (0.35, 0.6, 0.85, 1.0)):
          swing = wider + 3
          break
      result.append(begin + (down * math.cos(math.radians(swing)) + way * math.sin(math.radians(swing))) * coat.skirt * share)
    return numpy.array(result)

  def pushed(self, place):
    """Whether a thigh, with the trousers on it, takes up this place."""
    for side in sides:
      start, bone = self.body.joints[f"{side}Hip"], self.body.joints[f"{side}Knee"] - self.body.joints[f"{side}Hip"]
      along = numpy.clip((place - start) @ bone / (bone @ bone), 0, 1)
      if numpy.linalg.norm(place - start - bone * along) < float(numpy.interp(along, *zip(*self.person.volumes.thigh))) + 0.12:
        return True
    return False

  def skirt(self, isBack):
    coat, chance = self.clothes.coat, random.Random(7)
    top, middle, hem = self.ring(0.02), self.ring(0.55), self.ring(1)
    high, half, low = (numpy.array([self.seen.seen(point)[:2] for point in points]) for points in (top, middle, hem))
    facing = [(self.seen.matrix @ (spot - hem.mean(0)))[2] for spot in hem]
    begin, end = int(numpy.argmin(low[:, 0])), int(numpy.argmax(low[:, 0]))
    ways = [[(begin + step) % pleats for step in range((end - begin) % pleats + 1)], [(begin - step) % pleats for step in range((begin - end) % pleats + 1)]]
    near, far = sorted(ways, key=lambda chain: numpy.mean([facing[index] for index in chain]))
    chain = far if isBack else near
    tears = [[(share, chance.uniform(-1, 1)) for share in (0.35, 0.7)] for _ in range(pleats)]

    def torn(first, second):
      """The hem from one spot of the ring to the next, with what is torn out of it."""
      return [(lerp(low[first], low[second], share) + (0, coat.torn * much), True) for share, much in tears[min(first, second)][::1 if first < second else -1]]
    edge = [spot for first, second in zip(chain, chain[1:]) for spot in [(low[first], True), *torn(first, second)]]
    widest = {chain[at]: half[pick(half[:, 0])] for at, pick in ((0, numpy.argmin), (-1, numpy.argmax))} if low[chain[0], 0] < low[chain[-1], 0] else {
      chain[at]: half[pick(half[:, 0])] for at, pick in ((0, numpy.argmax), (-1, numpy.argmin))}
    self.fill("skirtBack" if isBack else "skirt", ink, [(high[chain[0]], True), (widest[chain[0]], False), *edge, (low[chain[-1]], True), (widest[chain[-1]], False),
      (high[chain[-1]], True)], tension=1.4, under=coat.dark)
    if isBack:
      return
    pairs, lit = list(zip(chain, chain[1:])), []
    for first, second in pairs:
      normal = unit(numpy.cross(self.seen.matrix @ (hem[second] - hem[first]), self.seen.matrix @ (hem[first] - top[first])))
      lit.append(float((normal if normal[2] < 0 else -normal) @ self.light))
    limit = max(darkest * 0.6, sorted(lit)[len(lit) // 3])
    for index, (first, second) in enumerate(pairs):
      # Where the coat is open in front it is black.
      if lit[index] <= limit or {first, second} == {0, pleats - 1}:
        continue
      start = lerp(lerp(high[first], high[second], 0.5), lerp(half[first], half[second], 0.5), (0.06, 0.5, 0.2, 0.36)[index % 4])
      left, right = lerp(low[first], low[second], 0.12), lerp(low[first], low[second], 0.93)
      up = unit(start - (left + right) / 2) * 0.05
      self.fill(f"skirtLit{index}", coat.style, [(start, True), (lerp(half[first], half[second], 0.86), False), (right + up, True),
        *[(spot + up, True) for spot, _ in reversed(torn(first, second))], (left + up, True), (lerp(half[first], half[second], 0.22), False)])
    bright = max((chain[0], chain[-1]), key=lambda index: low[index] @ self.light[:2])
    self.rimAlong("skirt", [(high[bright], False), (widest[bright], False), (low[bright], False)])

  # Legs, neck and head.

  def leg(self, side):
    trousers, boots, joints, volumes = self.clothes.trousers, self.clothes.boots, self.body.joints, self.person.volumes
    hip, knee, ankle = (joints[side + name] for name in ("Hip", "Knee", "Ankle"))
    thigh = Tube(self, hip, knee, volumes.thigh, trousers.ease)
    # The trousers are stuffed into the boots and bulge over their tops.
    shin = Tube(self, knee, lerp(knee, ankle, boots.top + 0.08), [(0, volumes.shin[0][1]), (0.6, volumes.shin[1][1] + 0.05), (1, volumes.shin[1][1] + 0.07)], trousers.ease)
    shaft = Tube(self, lerp(knee, ankle, boots.top), ankle, [(0, volumes.shin[1][1]), (1, volumes.shin[2][1] + 0.03)], boots.ease)
    self.foot(side)
    self.blackOf(f"{side}Shaft", shaft, roundStart=False, under=boots.dark)
    self.litOf(f"{side}ShaftLit", boots.style, shaft, 0.04, 0.9, fromShade=[(0.9, 0.5, 0.6, 0.14), (0.4, 0.12, 0.5, 0.12)])
    pieces = ((f"{side}Shin", shin, [(0.86, 0.3, 0.7, 0.2)]), (f"{side}Thigh", thigh, [(0.95, 0.5, 0.6, 0.1), (0.6, 0.2, 0.4, 0.1)]))
    for name, tube, _ in pieces:
      self.blackOf(name, tube, under=trousers.dark)
    for name, tube, folds in pieces:
      self.litOf(f"{name}Lit", trousers.style, tube, 0.04, 0.94, fromShade=folds)

  def foot(self, side):
    joints, frame = self.body.joints, self.body.frames[f"{side}Foot"]
    heel, ball, toe, ankle = (joints[side + name] for name in ("Heel", "Ball", "Toe", "Ankle"))
    along, ahead = unit(ball - heel), unit(toe - ball)
    high = unit(numpy.cross(frame[2], along)) * numpy.sign(numpy.cross(frame[2], along) @ frame[1])
    # The boot from the side: heel, instep, toe cap and a flat sole; both its sides together make its outline from anywhere.
    side_ = [heel, heel + high * 0.2 - along * 0.05, ankle - along * 0.22 + high * 0.1, ankle + along * 0.22 + high * 0.08, ball + high * 0.34 - along * 0.12, toe + high * 0.24 - ahead * 0.02,
      toe + high * 0.12 + ahead * 0.1, toe + ahead * 0.09, ball]
    spots = numpy.array([self.seen.seen(spot + frame[2] * aside)[:2] for aside in (-0.17, 0.17) for spot in side_], numpy.float32)
    hull = cv2.convexHull(spots)[:, 0].astype(float)
    middle = hull.mean(0)
    self.fill(f"{side}Foot", ink, [(spot + unit(spot - middle) * 0.03 * self.fine, True) for spot in hull], tension=1.2, under=self.clothes.boots.dark)
    top = [numpy.array(self.seen.seen(spot + frame[2] * aside * 0.05)[:2]) for aside, spot in ((1, ankle + along * 0.16), (1, ball + high * 0.28 - along * 0.12), (1, toe + high * 0.19 - ahead * 0.04),
      (1, toe + high * 0.12), (1, ball + high * 0.14 - along * 0.05), (1, ankle - along * 0.1 - high * 0.1))]
    self.fill(f"{side}FootLit", self.clothes.boots.style, [(spot, True) for spot in top])

  def neck(self):
    joints, frames, skin = self.body.joints, self.body.frames, self.person.skin
    neck = Tube(self, joints["neck"] - frames["chest"][1] * 0.1, joints["skull"] + frames["head"][1] * 0.15, self.person.volumes.neck, 0)
    self.fill("neck", ink, [(neck.at(0, 1, 0.02), True), (neck.at(1, 1, 0.02), True), (neck.at(1, -1, 0.02), True), (neck.at(0, -1, 0.03), True)])
    self.fill("neckSkin", skin.style, [(neck.at(0, 0.9), True), (neck.at(0.6, 0.86), False), (neck.at(1, 0.9), True), (neck.at(0.8, -0.1), True), (neck.at(0.1, -0.5), True)])
    self.fill("neckShade", skin.dark, [(neck.at(0.55, 0.88), True), (neck.at(1, 0.9), True), (neck.at(1, -0.8), True), (neck.at(0.05, -0.86), True), (neck.at(0.2, -0.2), True)])

  def head(self):
    frame = self.body.frames["head"]
    way, above = self.seen.matrix @ frame[0], self.seen.matrix @ frame[1]
    part = self.fitting("head", math.degrees(math.atan2(way[0], -way[2])))
    self.placed("head", part.part, self.seen.seen(self.body.joints["skull"])[:2], math.degrees(math.atan2(above[0], -above[1])) - part.points,
      self.scale * self.seen.seen(self.body.joints["head"])[3] / part.unitsPerHead, settings={**part.set, **self.body.pose.face}, joint=part.joint)

  def hung(self):
    frames = self.body.frames
    for thing in self.person.hung:
      spot, wide, deep, _ = self.trunkAt(self.clothes.coat.belt - 0.03)
      ahead, high, left = thing.at
      start = spot + frames["waist"][0] * deep * ahead + frames["waist"][1] * high + frames["waist"][2] * wide * left
      first, second = (numpy.array(self.seen.seen(point)[:2]) for point in (start, start + numpy.array(thing.along) @ frames["pelvis"]))
      self.placed(thing.id, thing.part, first, math.degrees(math.atan2(*(second - first)[::-1])) - thing.points, self.scale / thing.unitsPerHead)

  def cloak(self):
    """A cloak from the shoulders down: one mass that widens to a torn hem, and on the side of the light a few long shapes that run down its folds."""
    cloak, joints = self.clothes.cloak, self.body.joints
    flat = lambda point: numpy.array(self.seen.seen(point)[:2])
    near = self.seen.seen(joints["neck"])[3]
    left, right = sorted((flat(joints[f"{side}Shoulder"]) for side in sides), key=lambda spot: spot[0])
    middle, top = (left + right) / 2, flat(joints["neck"]) - (0, 0.28 * near)
    # Seen from the side the shoulders lie behind one another, and the cloak is still as broad as a man is deep.
    out, reach = max(float(right[0] - left[0]) / 2, 0.3 * near) + 0.3 * near, cloak.length * near
    chance = random.Random(11)
    hem = [(middle + (out * 1.3 * (1 - 2 * share), reach + cloak.torn * near * chance.uniform(-1, 1) - (0.14 * near if index % 2 else 0)), True) for index, share in enumerate(numpy.linspace(0, 1, 9))]
    self.fill("cloak", ink, [(middle + (-out, -0.04 * near), False), (top + (-0.26 * near, 0), False), (top + (0.26 * near, 0), False), (middle + (out, -0.04 * near), False),
      (middle + (out * 1.18, reach * 0.5), False), *hem, (middle + (-out * 1.18, reach * 0.5), False)], tension=1.3, under=cloak.dark)
    lit = 1 if self.light[0] > 0 else -1
    for index, (start, broad, long) in enumerate(((0.78, 0.3, 0.92), (0.36, 0.22, 0.7), (-0.08, 0.16, 0.5))):
      at = middle[0] + lit * out * start
      self.fill(f"cloakLit{index}", cloak.style, [((at, middle[1] + 0.08 * near), True), ((at + lit * out * broad, middle[1] + reach * 0.26), False), ((at + lit * out * broad * 0.6, middle[1] + reach * long), True),
        ((at - lit * out * 0.08, middle[1] + reach * long * 0.6), True)])

  def drawn(self):
    """Everything from the farthest to the nearest; whether an arm lies before the trunk and the head is read off the body. A cloak hangs behind him when he is seen
    from the front, and over all of him but his head when he is seen from behind."""
    before = {side: {name: self.isBefore((f"{side}Arm", f"{side}Hand"), name) for name in ("trunk", "head")} for side in sides}
    behind, late = [side for side in sides if not before[side]["trunk"]], [side for side in sides if before[side]["trunk"]]
    fromBehind = float((self.seen.matrix @ self.body.frames["chest"][0])[2]) > 0
    if self.clothes.cloak and not fromBehind:
      self.cloak()
    for side in behind:
      self.arm(side)
    self.skirt(True)
    for side in sorted(sides, key=lambda side: -self.seen.seen(self.body.joints[f"{side}Knee"])[2]):
      self.leg(side)
    for draw in (self.neck, self.trunk, lambda: self.skirt(False), self.belt, self.hung, self.collar):
      draw()
    for side in late:
      if not before[side]["head"]:
        self.arm(side)
    if self.clothes.cloak and fromBehind:
      self.cloak()
    self.head()
    for side in late:
      if before[side]["head"]:
        self.arm(side)
    return {"paths": self.paths, "marks": self.marks}

  def isBefore(self, names, other):
    window, scale = (-6, -11, 12, 12), 24
    (here, near), (there, far) = self.seen.outline(window, scale, names), self.seen.outline(window, scale, (other,))
    shared = here & there
    return bool((near[shared] < far[shared]).mean() > 0.5) if shared.any() else other == "trunk"


def dressed(body, eye, light, rim):
  return Figure(body, eye, light, rim).drawn()
