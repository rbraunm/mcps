"""A person of the stage: his body as solved, in his own plain clothes, with a head that turns and a face that says one word."""
import math

import numpy

from people.solving import sides, unit
from stage.cloth import wrapped
from stage.drawn import ink
from stage.head import Head, curved, lockCount
from stage.render import coloured, gridFaces, loft, shaped, tube

flip = numpy.array([1.0, -1.0, 1.0])
parts = ("trunk", "head", "hair", "leftArm", "rightArm", "leftHand", "rightHand", "leftLeg", "rightLeg", "skirt", "cloak", "neck", "sword", "collar", "shirtCollar", "hood", "shawl", "knot", "braid0", "braid1", "sole", *(f"{side}Finger{number}" for side in sides for number in range(5)), *(f"lock{number}" for number in range(lockCount)))


def torn(much, count, seed):
  """How long a torn hem is at each place, in tongues."""
  chance = numpy.random.default_rng(seed).uniform(0, 1, count)
  return 1 - much * numpy.where(numpy.arange(count) % 2, 0.55 + 0.45 * chance, 0.35 * chance)


class Clothed:
  """Puts one person into the solids. Places of the body, whose y goes down, become places of the stage, whose y goes up."""

  def __init__(self, solids, body, look, ground, number, says, gaze=None, wind=(0, 0, 0), frame=0, still=False):
    self.solids, self.body, self.look, self.number = solids, body, look, number * len(parts)
    self.root = numpy.array([ground[0], ground[2], ground[1]], float) if len(ground) == 3 else numpy.array([ground[0], 0, ground[1]], float)
    self.joints = {name: spot * flip + self.root for name, spot in body.joints.items()}
    self.frames = {name: frame * flip for name, frame in body.frames.items()}
    self.wind = numpy.asarray(wind, float)
    begun = solids.count
    self.trunk()
    for side in sides:
      self.arm(side)
      self.leg(side)
    if look.coat.skirt:
      self.skirt()
    if look.cloak:
      self.cloak()
    if look.shawl:
      self.shawl()
    if look.hair and look.hair.braid:
      self.braid()
    if look.sword:
      self.sword()
    solids.people.append({"from": begun, "to": solids.count, "skins": [self.owner(part) for part in parts if part == "neck" or part.endswith("Hand") or "Finger" in part]})
    Head(self, says, gaze, frame, still)

  def sword(self):
    """Sheathed at the left hip, the hilt forward and up."""
    pelvis = self.frames["pelvis"]
    spot, wide, _, _, aside = (value[0] for value in self.coatAt([0.2]))
    hip = spot + aside * (wide + 0.09) + pelvis[0] * 0.1
    along = unit(pelvis[0] * 0.75 + numpy.array([0.0, 0.62, 0.0]) + pelvis[2] * 0.12)
    self.add("sword", self.look.sword, tube(hip - along * 3.0, hip + along * 0.1, [(0, 0.07), (1, 0.09)], 8))
    self.add("sword", "#c08c2c", tube(hip + along * 0.1, hip + along * 0.16, [(0, 0.2), (1, 0.2)], 10))
    self.add("sword", "#7a5232", tube(hip + along * 0.16, hip + along * 1.0, [(0, 0.075), (1, 0.085)], 8))

  def add(self, part, colour, mesh, glows=False, cloth=None):
    places, faces_, normals = mesh
    self.solids.add(places, faces_, normals, colour if isinstance(colour, numpy.ndarray) else coloured(colour), self.owner(part), glows, cloth)

  def limb(self, part, colour, kind, start, end, profile, flat=1.0):
    """A sleeve or a leg. Its folds are told round it from the side that looks ahead when it hangs, and go with it however it swings."""
    chest, way = self.frames["chest"], unit(end - start)
    axis, bent = numpy.cross(way, chest[1]), max(1e-3, 1 - way @ chest[1])
    ahead = chest[0] * (bent - 1) + numpy.cross(axis, chest[0]) + axis * (axis @ chest[0]) / bent
    mesh = tube(start, end, profile, 16, flat, ahead if flat == 1 else chest[2])
    rings = len(mesh[0]) // 16
    self.add(part, colour, mesh, cloth=wrapped(kind, numpy.clip((mesh[0].reshape(rings, 16, 3).mean(1) - start) @ (end - start) / ((end - start) @ (end - start)), 0, 1), numpy.linspace(0, 2 * math.pi, 16, endpoint=False), 16))

  def owner(self, part):
    return self.number + parts.index(part)

  def trunkAt(self, shares):
    """Middle, half breadth, half depth and frame of the trunk at shares of the spine."""
    profile = numpy.array(self.body.person.volumes.trunk)
    start, loin, end = self.joints["pelvis"], self.joints["loin"], self.joints["neck"]
    bent = loin + (loin - (start + end) / 2) * 0.5
    shares = numpy.asarray(shares, float)
    spots = start * ((1 - shares) ** 2)[:, None] + bent * (2 * shares * (1 - shares))[:, None] + end * (shares ** 2)[:, None]
    turn = numpy.clip(shares / 0.75, 0, 1)[:, None]
    ahead = self.frames["pelvis"][0] * (1 - turn) + self.frames["chest"][0] * turn
    aside = self.frames["pelvis"][2] * (1 - turn) + self.frames["chest"][2] * turn
    ahead, aside = (axis / numpy.linalg.norm(axis, axis=1)[:, None] for axis in (ahead, aside))
    return spots, numpy.interp(shares, profile[:, 0], profile[:, 1]), numpy.interp(shares, profile[:, 0], profile[:, 2]), ahead, aside

  def coatAt(self, shares):
    """As trunkAt, of the cloth: it hangs from the widest part of the chest unless it is drawn in at the waist."""
    spots, wide, deep, ahead, aside = self.trunkAt(shares)
    profile, straight = numpy.array(self.body.person.volumes.trunk), (1 - self.look.coat.waist) * (numpy.asarray(shares) < 0.77)
    return spots, numpy.maximum(wide, wide + (profile[:, 1].max() - wide) * straight) + 0.07, numpy.maximum(deep, deep + (profile[:, 2].max() - deep) * straight * 0.8) + 0.06, ahead, aside

  def trunk(self):
    look, volumes, chest = self.look, self.body.person.volumes, self.frames["chest"]
    shares = numpy.array([-0.1, -0.06, 0.06, 0.2, 0.34, 0.48, 0.6, 0.74, 0.86, 0.94, 1.0, 1.03])
    spots, wide, deep, ahead, aside = self.coatAt(shares)
    size = numpy.array([0.3, *[1] * 10, 0.4])
    self.add("trunk", look.coat.colour, loft(spots, aside * (wide * size)[:, None], ahead * (deep * size)[:, None], 28),
      cloth=wrapped("trunk", shares.clip(0, 1), math.pi / 2 - numpy.linspace(0, 2 * math.pi, 28, endpoint=False), 28))
    if not look.coat.skirt:
      spots, wide, deep, ahead, aside = self.coatAt([-0.1, -0.04, 0.06, 0.2])
      size = numpy.array([0.3, 1, 1.03, 1.03])
      self.add("trunk", look.trousers, loft(spots, aside * (wide * size)[:, None], ahead * (deep * size)[:, None], 20), cloth=wrapped("smooth", 4, numpy.linspace(0, 2 * math.pi, 20, endpoint=False), 20))
    for side, outward in (("left", 1), ("right", -1)):
      shoulder = self.joints[f"{side}Shoulder"]
      base = self.joints["neck"] + (self.joints["skull"] - self.joints["neck"]) * 0.3
      self.limb("trunk", look.coat.colour, "smooth", base, shoulder + chest[1] * 0.03, [(0, 0.22), (1, volumes.upperArm[0][1] + 0.02)])
      self.limb("trunk", look.coat.colour, "smooth", self.joints["neck"] - chest[1] * 0.6 + chest[2] * outward * 0.4 - chest[0] * 0.1, shoulder - chest[1] * 0.08, [(0, volumes.blade[0][1]), (1, volumes.blade[1][1])])
    front = lambda at, half, off, colour, part="trunk": self.front(part, colour, numpy.array(at), numpy.array(half), off + 0.02)
    if look.coat.opens:
      # A coat that hangs open shows shirt, belt and trousers between its edges.
      front([-0.1, 0.05, 0.22], [0.26, 0.28, 0.3], 0.02, look.trousers)
      front([0.2, 0.45, 0.66, 0.86, 1.0], numpy.array([0.3, 0.3, 0.29, 0.26, 0.2]) * (0.8 + 0.35 * look.coat.wide), 0.03, look.coat.shirt or look.coat.colour)
    elif look.coat.shirt:
      front([0.3, 0.45, 0.66, 0.86, 1.0], numpy.array([0.02, 0.05, 0.1, 0.17, 0.2]) + look.coat.wide * numpy.array([0.2, 0.22, 0.24, 0.24, 0.16]), 0.03, look.coat.shirt)
    elif look.coat.trim:
      front([0.0, 0.24, 0.45, 0.66, 0.86, 1.0], [0.05] * 6, 0.03, look.coat.trim)
    if look.coat.belt:
      if look.coat.opens:
        front([0.17, 0.27], [0.31, 0.31], 0.05, look.coat.belt)
      else:
        spots, wide, deep, ahead, aside = self.coatAt([0.18, 0.28])
        self.add("trunk", look.coat.belt, loft(spots, aside * (wide + 0.03)[:, None], ahead * (deep + 0.03)[:, None], 20))
    if look.coat.shirt:
      self.collar("fold", look.coat.shirt, 0.86)
    if look.coat.collar:
      self.collar(look.coat.collar, look.coat.collarColour or look.coat.colour, 1)
    neck = self.frames["head"][1]
    self.add("neck", look.skin, tube(self.joints["neck"] - chest[1] * 0.05, self.joints["skull"] + neck * 0.12 + self.frames["head"][0] * 0.03, volumes.neck))

  def front(self, part, colour, at, half, off):
    """A strip of cloth down the front of the trunk, so and so wide at shares of the spine."""
    fine = numpy.linspace(at[0], at[-1], 12)
    half, at = numpy.interp(fine, at, half), fine
    spots, wide, deep, ahead, aside = self.coatAt(at)
    strip = numpy.stack([spots + ahead * (deep + off)[:, None] * numpy.sqrt(1 - (half * side / wide) ** 2)[:, None] + aside * (half * side)[:, None] for side in (-1, -0.5, 0, 0.5, 1)], 1)
    self.add(part, colour, (strip.reshape(-1, 3), gridFaces(len(at), 5, False), numpy.repeat(ahead, 5, axis=0)), cloth=wrapped("smooth", len(at), numpy.zeros(5), 5))

  def shawl(self):
    """Laid round the shoulders, tied before the chest, with two ends that hang."""
    chest, neck, count = self.frames["chest"], self.joints["neck"], 28
    out = max(abs((self.joints[f"{side}Shoulder"] - neck) @ chest[2]) for side in sides) + self.body.person.volumes.upperArm[0][1]
    deep, turns = numpy.array(self.body.person.volumes.trunk)[:, 2].max(), numpy.linspace(0, 2 * math.pi, count, endpoint=False)
    rows = []
    for aside, ahead, down in ((0.3, 0.27, -0.12), (0.72, 0.42, -0.1), (out + 0.18, deep + 0.12, 0.2), (out + 0.22, deep + 0.18, 0.62), (out + 0.14, deep + 0.14, 0.98)):
      # Before the chest it is gathered into the knot.
      lower = down * (1 - 0.42 * numpy.clip(numpy.cos(turns), 0, 1) ** 4)
      rows.append(neck + numpy.outer(numpy.cos(turns) * ahead, chest[0]) + numpy.outer(numpy.sin(turns) * aside, chest[2]) - numpy.outer(lower, chest[1]))
    places, mesh = numpy.concatenate(rows), gridFaces(5, count)
    self.add("shawl", self.look.shawl, (places, mesh, shaped(places, mesh, places - neck + chest[1] * 0.4)), cloth=wrapped("shawl", 5, turns, count))
    knot, hangs = neck + chest[0] * (deep + 0.24) - chest[1] * 0.42, unit(numpy.array([0.0, -1.0, 0.0]) - chest[1])
    self.add("knot", self.look.shawl, tube(knot + chest[2] * 0.07, knot - chest[2] * 0.07, [(0, 0.1), (1, 0.1)], 10))
    for aside, long in ((-0.1, 1.05), (0.06, 1.65)):
      end = knot + unit(hangs + chest[2] * aside + self.wind * 0.3) * long
      self.limb("shawl", self.look.shawl, "smooth", knot, end, [(0, 0.05), (0.5, 0.13), (1, 0.17)], 0.25)

  def braid(self):
    """From behind the left ear over the shoulder and down the breast, laid of two strands that show by turns."""
    chest, head, neck, look = self.frames["chest"], self.frames["head"], self.joints["neck"], self.look
    size, deep = look.face.size, numpy.array(self.body.person.volumes.trunk)[:, 2].max()
    over = 0.34 if look.shawl else 0.16
    line = [self.joints["skull"] + numpy.array(spot) * size @ head for spot in ((-0.3, 0.3, 0.12), (-0.24, 0.06, 0.26))]
    line += [neck + chest[2] * 0.42 + chest[1] * over - chest[0] * 0.05, neck + chest[2] * 0.42 + chest[0] * (deep * 0.7 + 0.16)]
    last = neck + chest[2] * 0.4 + chest[0] * (deep + 0.32) - chest[1] * 0.5
    line += [last + unit(numpy.array([0.0, -1.0, 0.0]) + self.wind * 0.25) * long for long in (0.0, look.hair.braid * 0.5, look.hair.braid)]
    count = round(10 + 5 * look.hair.braid)
    spots = curved(line, count + 1)
    for number in range(count):
      start, end = spots[number], spots[number + 1]
      share, way = number / count, unit(end - start)
      aside = unit(numpy.cross(way, chest[0])) * (1 if number % 2 else -1)
      thick = (0.17 - 0.04 * share) * (1 if share < 0.86 else 1.25 - 2.2 * (share - 0.86)) * size
      colour = look.shawl if look.shawl and 0.8 < share < 0.86 else look.hair.colour
      self.limb(f"braid{number % 2}", colour, "smooth", start + aside * thick * 0.75 - way * thick * 0.7, end - aside * thick * 0.45 + way * thick * 0.6, [(0, thick * 0.55), (0.4, thick * 0.95), (1, thick * 0.45)])

  def collar(self, cut, colour, size, part=None):
    """Round the foot of the neck, open in front: folded over, with points, standing, or standing off wide."""
    # Each row: how far out, how high, and how much farther out and lower at the opening.
    opens, rows = {"fold": (34, [(0.34, -0.02, 0, 0), (0.35, 0.3, 0, -0.06), (0.45, 0.27, 0.02, -0.1), (0.62, 0.0, 0.03, -0.42)]), "stand": (5, [(0.37, -0.12, 0, 0), (0.36, 0.3, 0, 0), (0.4, 0.31, 0, 0), (0.43, -0.1, 0, 0)]),
      "hood": (36, [(0.46, 0.0, 0, 0), (0.52, 0.26, 0, -0.06), (0.72, 0.24, 0, -0.1), (0.86, 0.02, 0, -0.16), (0.8, -0.1, 0, -0.2)]), "flare": (42, [(0.4, -0.1, 0, 0), (0.46, 0.3, 0.05, 0), (0.86, 0.66, 0.1, 0.05), (0.8, 0.5, 0.1, 0), (0.5, 0.0, 0.05, 0)])}[cut]
    count, chest = 24, self.frames["chest"]
    turns = numpy.radians(numpy.linspace(opens, 360 - opens, count))
    up = unit(self.joints["skull"] - self.joints["neck"] + chest[1] * 0.3)
    ahead = unit(chest[0] - up * (chest[0] @ up))
    aside, near = numpy.cross(ahead, up) * numpy.sign(numpy.cross(ahead, up) @ chest[2]), numpy.clip((numpy.cos(turns) - 0.35) / 0.5, 0, 1) ** 1.5
    places = numpy.concatenate([self.joints["neck"] + ((out + more * near) * size)[:, None] * (ahead * numpy.cos(turns)[:, None] + aside * numpy.sin(turns)[:, None]) + ((high + lower * near) * size)[:, None] * up for out, high, more, lower in rows])
    mesh, outward = gridFaces(len(rows), count, False), numpy.tile(ahead * numpy.cos(turns)[:, None] + aside * numpy.sin(turns)[:, None], (len(rows), 1)) + up * 0.3
    self.add(part or ("shirtCollar" if size < 1 else "collar"), colour, (places, mesh, shaped(places, mesh, outward)), cloth=wrapped("smooth", len(rows), turns, count))

  def arm(self, side):
    look, volumes = self.look, self.body.person.volumes
    shoulder, elbow, wrist = (self.joints[side + name] for name in ("Shoulder", "Elbow", "Wrist"))
    sleeve, loose = look.sleeves or look.coat.colour, look.coat.loose
    upper, lower = volumes.upperArm, volumes.forearm
    self.limb(f"{side}Arm", sleeve, "upperArm", shoulder + self.frames["chest"][1] * 0.03, elbow, [(0, upper[0][1] + 0.04), (0.4, upper[1][1] + 0.03 + loose * 0.6), (1, upper[-1][1] + 0.03 + loose)])
    cuff = elbow + (wrist - elbow) * 0.95
    self.limb(f"{side}Arm", sleeve, "forearm", elbow, cuff - (cuff - elbow) * 0.12, [(0, lower[0][1] + 0.03 + loose), (0.3, lower[1][1] + 0.01 + loose), (1, lower[-1][1] + 0.04 + loose * 0.9)])
    end = lower[-1][1] + 0.055 + loose * 0.85
    self.add(f"{side}Arm", look.coat.trim or sleeve, loft(numpy.array([elbow + (cuff - elbow) * share for share in (0.84, 0.86, 1.0)]), *self.round(cuff - elbow, [end * 0.9, end, end]), 14), cloth=wrapped("smooth", 3, numpy.linspace(0, 2 * math.pi, 14, endpoint=False), 14))
    # One looks into the sleeve as into the dark.
    self.add(f"{side}Arm", ink, loft(numpy.array([cuff, cuff - (cuff - elbow) * 0.02]), *self.round(cuff - elbow, [end * 0.97, 0.01]), 14))
    if look.noHand == side:
      return
    self.hand(side, wrist)

  def round(self, way, sizes):
    """Two axes across a way, so and so long in rows."""
    across = unit(numpy.cross(unit(way), self.frames["chest"][0] + self.frames["chest"][2] * 0.3))
    sizes = numpy.array(sizes)[:, None]
    return across * sizes, numpy.cross(unit(way), across) * sizes

  def hand(self, side, wrist):
    """A palm, four fingers of two pieces and a thumb, each with ink round it. curl is how far the pieces of a finger turn into the palm."""
    along, across, flat = self.frames[f"{side}Hand"]
    size, held = self.body.person.bones.hand, self.body.pose.hands.get(side)
    shape, skin = held.shape if held else "loose", self.look.skin
    curls = {"open": [(8, 14)] * 4, "loose": [(24, 40), (30, 50), (36, 56), (44, 60)], "fist": [(88, 165)] * 4, "holds": [(76, 160)] * 4, "points": [(4, 6), (86, 165), (88, 165), (90, 165)]}[shape]
    spread, wide = {"open": 7, "loose": 2}.get(shape, 0), (0.43 if shape in ("open", "loose") else 0.5) * size
    self.add(f"{side}Hand", skin, tube(wrist - along * 0.08, wrist + along * size * 0.78, [(0, size * 0.27), (0.6, wide), (1, wide * 0.94)], 14, flat=0.46 if shape in ("open", "loose") else 0.62, wide=across))
    for finger, (first, second) in enumerate(curls):
      place = 0.33 - 0.22 * finger
      root = wrist + along * size * (0.86 - 0.05 * abs(finger - 1)) + across * place * size * (wide / size / 0.43)
      ahead = unit(along + across * math.tan(math.radians(spread * (1.5 - finger))))
      long, thick = size * (0.52, 0.58, 0.54, 0.43)[finger], size * (0.135, 0.14, 0.135, 0.12)[finger]
      bent = lambda angle: ahead * math.cos(math.radians(angle)) - flat * math.sin(math.radians(angle))
      middle = root + bent(first) * long
      self.add(f"{side}Finger{finger}", skin, tube(root - along * size * 0.12, middle, [(0, thick), (1, thick * 0.95)], 8))
      self.add(f"{side}Finger{finger}", skin, tube(middle, middle + bent(second) * long * 0.8, [(0, thick * 0.95), (1, thick * 0.62)], 8))
    base = wrist + along * size * 0.18 + across * size * 0.3
    knuckle, tip = {"open": ((0.55, 0.62, -0.05), (0.92, 0.86, -0.08)), "loose": ((0.55, 0.46, -0.2), (0.92, 0.42, -0.32))}.get(shape, ((0.6, 0.5, -0.32), (0.72, 0.05, -0.62)))
    knuckle, tip = (wrist + (along * spot[0] + across * spot[1] + flat * spot[2]) * size for spot in (knuckle, tip))
    self.add(f"{side}Finger4", skin, tube(base, knuckle, [(0, size * 0.2), (1, size * 0.15)], 8))
    self.add(f"{side}Finger4", skin, tube(knuckle, tip, [(0, size * 0.15), (1, size * 0.1)], 8))

  def leg(self, side):
    look, volumes = self.look, self.body.person.volumes
    hip, knee, ankle, heel, ball, toe = (self.joints[side + name] for name in ("Hip", "Knee", "Ankle", "Heel", "Ball", "Toe"))
    thigh, shin = volumes.thigh, volumes.shin
    self.limb(f"{side}Leg", look.trousers, "thigh", hip + (knee - hip) * (0.3 if look.coat.skirt > 0.6 else 0), knee, [(0, thigh[0][1] + 0.04), (0.35, thigh[1][1] + 0.05), (1, thigh[-1][1] + 0.05)])
    top = knee + (ankle - knee) * 0.5
    self.limb(f"{side}Leg", look.trousers, "shin", knee, top, [(0, shin[0][1] + 0.06), (0.35, shin[1][1] + 0.03), (0.75, shin[1][1] + 0.09), (1, shin[1][1] + 0.05)])
    if look.turnUps:
      self.limb(f"{side}Leg", look.turnUps, "smooth", top - (ankle - knee) * 0.03, top + (ankle - knee) * 0.05, [(0, shin[1][1] + 0.06), (1, shin[1][1] + 0.06)])
    self.limb(f"{side}Leg", look.boots, "boot", knee + (ankle - knee) * 0.46, ankle, [(0, shin[1][1] + 0.05), (0.6, shin[-1][1] + 0.11), (1, shin[-1][1] + 0.09)])
    self.boot(side, heel, ball, toe, volumes.foot[0][1] / 0.18)

  def boot(self, side, heel, ball, toe, size):
    """A foot that stands flat on a sole with a heel, and bends at the ball."""
    way, up = unit(ball - heel), self.frames[f"{side}Foot"][1]
    up = unit(up - way * (up @ way))
    aside, down = numpy.cross(up, way), up * 0.1
    long, ahead = numpy.linalg.norm(ball - heel), unit(toe - ball)
    line = lambda at: heel + way * at * long if at <= 1 else ball + ahead * (at - 1) * long
    count, rows, soles = 14, [], []
    turns = 2 * math.pi * numpy.arange(count) / count
    for at, wide, high in ((-0.16, 0.06, 0.2), (-0.12, 0.13, 0.36), (0.05, 0.18, 0.5), (0.3, 0.18, 0.48), (0.55, 0.19, 0.36), (0.85, 0.215, 0.27), (1.1, 0.205, 0.22), (1.3, 0.15, 0.17), (1.38, 0.05, 0.09)):
      middle = line(at) - down * 0.6
      rows.append(middle + numpy.outer(numpy.cos(turns) * wide * size, aside) + numpy.outer(numpy.where(numpy.sin(turns) > 0, numpy.sin(turns) * high * size, 0), up))
      thick = 0.1 if at < 0.35 else 0.045
      soles.append(middle + numpy.outer(numpy.cos(turns) * (wide + 0.02) * size, aside) + numpy.outer(numpy.where(numpy.sin(turns) > 0, 0.03, -thick), up))
    mesh = gridFaces(len(rows), count)
    for part, colour, places, kind in ((f"{side}Leg", self.look.boots, numpy.concatenate(rows), "boot"), ("sole", coloured(self.look.boots) * 0.25, numpy.concatenate(soles), "smooth")):
      out = places - numpy.repeat(places.reshape(-1, count, 3).mean(1), count, axis=0) + up * 0.02
      self.add(part, colour, (places, mesh, shaped(places, mesh, out)), cloth=wrapped(kind, len(rows), turns, count))

  def skirt(self):
    coat, count, volumes = self.look.coat, 26, self.body.person.volumes
    spot, wide, deep, ahead, aside = (value[0] for value in self.coatAt([0.2]))
    angles = 2 * math.pi * (numpy.arange(count) + 0.5) / count
    ways = ahead * numpy.cos(angles)[:, None] + aside * numpy.sin(angles)[:, None]
    begin = spot + ahead * (numpy.cos(angles) * (deep + 0.035))[:, None] + aside * (numpy.sin(angles) * (wide + 0.035))[:, None]
    # On one who stands the cloth hangs, on one who lies it goes along his legs.
    high = self.frames["pelvis"][1]
    lying = float(numpy.clip((0.75 - high[1]) / 0.5, 0, 1))
    down, shares = unit(numpy.array([0.0, -1.0, 0.0]) * (1 - lying) - high * lying), numpy.array([0.35, 0.6, 0.85, 1.0])
    level = ways - down * (ways @ down)[:, None]
    level /= numpy.maximum(numpy.linalg.norm(level, axis=1), 1e-6)[:, None]
    bones = [(self.joints[f"{side}{start}"], self.joints[f"{side}{end}"], thick) for side in sides for start, end, thick in (("Hip", "Knee", volumes.thigh[1][1] + 0.05), ("Knee", "Ankle", volumes.shin[1][1] + 0.06))]
    natural = (math.degrees(math.atan(coat.flare * 0.6)) + 1) * (1 - 0.8 * lying)
    swings = numpy.append(numpy.arange(84 - 50 * lying, natural, -5.0), natural)
    turned = numpy.radians(swings)
    lines = down * numpy.cos(turned)[:, None, None] + level[None] * numpy.sin(turned)[:, None, None]
    spots = begin[None, :, None] + lines[:, :, None] * (shares * coat.skirt)[None, None, :, None]
    pushed = numpy.zeros(spots.shape[:2], bool)
    for start, end, thick in bones:
      bone = end - start
      along = numpy.clip((spots - start) @ bone / (bone @ bone), 0, 1)
      pushed |= (numpy.linalg.norm(spots - start - along[..., None] * bone, axis=3) < thick).any(axis=2)
    # The cloth comes down from outside until a leg stops it.
    first = numpy.where(pushed.any(axis=0), numpy.maximum(pushed.argmax(axis=0) - 1, 0), len(swings) - 1)
    hang = lines[first, numpy.arange(count)]
    hang += self.wind * 0.35 * (1 - lying)
    rough = torn(coat.ragged, count, 3)
    rows = numpy.stack([begin + hang * (share * coat.skirt * (rough if share == 1 else 1) * numpy.ones(count))[:, None] for share in (0, 0.5, 1)], 0)
    if lying:
      # What lies above the legs sinks onto them.
      legs = max(self.joints[f"{side}{name}"][1] for side in sides for name in ("Hip", "Knee", "Ankle")) + 0.42
      rows[..., 1] = numpy.where(lying > 0.5, numpy.minimum(rows[..., 1], legs), rows[..., 1])
    rows[..., 1] = numpy.maximum(rows[..., 1], 0.04)
    out = numpy.cross(numpy.roll(rows[-1], -1, axis=0) - numpy.roll(rows[-1], 1, axis=0), hang)
    out = out * numpy.sign((out * level).sum(1))[:, None]
    normals = numpy.repeat((out / numpy.maximum(numpy.linalg.norm(out, axis=1), 1e-6)[:, None])[None], 3, axis=0)
    mesh = gridFaces(3, count)
    if coat.opens:
      mesh = mesh[~numpy.isin(numpy.arange(len(mesh)) // 2 % count, [count - 2, count - 1, 0])]
    self.add("skirt", coat.colour, (rows.reshape(-1, 3), mesh, normals.reshape(-1, 3)), cloth=wrapped("skirt", 3, angles, count))

  def cloak(self):
    cloak, chest, count = self.look.cloak, self.frames["chest"], 27
    angles = numpy.radians(numpy.linspace(-132, 132, count))
    back = chest[0] * (1, 0, 1)
    back = -back / max(1e-6, numpy.linalg.norm(back))
    aside = numpy.cross(numpy.array([0.0, 1.0, 0.0]), back)
    ways = back * numpy.cos(angles)[:, None] + aside * numpy.sin(angles)[:, None]
    shoulders = max(numpy.linalg.norm(self.joints[f"{side}Shoulder"] - self.joints["neck"]) for side in sides) + 0.42
    rows, rough, lengths = [], torn(cloak.ragged, count, 5), numpy.array([0, 0.05, 0.12, 0.5, 1.0])
    for out, high, long in ((0.3, 0.16, 0), (shoulders * 0.72, 0.2, 0), (shoulders + 0.06, -0.12, 0), (shoulders + 0.25, -0.16, 0.48), (shoulders + 0.5, -0.16, 1.0)):
      place = self.joints["neck"] + chest[1] * high + ways * out * (1 - (0.15 if high > 0 or not long else 0.3) * numpy.abs(numpy.cos(angles))[:, None])
      hangs = cloak.length * long * (rough if long == 1 else numpy.ones(count))
      place = place - numpy.outer(hangs, (0, 1, 0)) + self.wind * (cloak.length * long ** 1.5) * (0.8 + 0.2 * numpy.cos(angles * 3))[:, None]
      place[:, 1] = numpy.maximum(place[:, 1], 0.05)
      rows.append(place)
    places, mesh = numpy.concatenate(rows), gridFaces(5, count, False)
    self.add("cloak", cloak.colour, (places, mesh, shaped(places, mesh, numpy.tile(ways, (5, 1)) + (0, 0.5, 0))), cloth=wrapped("cloak", lengths, angles, count))
    if cloak.hood:
      self.collar("hood", cloak.colour, 1, "hood")
