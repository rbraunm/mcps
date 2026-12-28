"""A person of the stage: his body as solved, in his own plain clothes, with a head that turns and a face that says one word."""
import math

import numpy

from people.solving import sides, unit
from stage.cloth import wrapped
from stage.head import Head, lockCount
from stage.render import coloured, gridFaces, loft, shaped, tube

flip = numpy.array([1.0, -1.0, 1.0])
parts = ("trunk", "head", "hair", "leftArm", "rightArm", "leftHand", "rightHand", "leftLeg", "rightLeg", "skirt", "cloak", "neck", "sword", "collar", "shirtCollar", *(f"lock{number}" for number in range(lockCount)))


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
    if look.sword:
      self.sword()
    solids.people.append({"from": begun, "to": solids.count, "skins": [self.owner(part) for part in ("neck", "leftHand", "rightHand")]})
    Head(self, says, gaze, frame, still)

  def sword(self):
    """Sheathed at the left hip, the hilt forward and up."""
    pelvis = self.frames["pelvis"]
    spot, wide, _, _, aside = (value[0] for value in self.trunkAt([0.2]))
    hip = spot + aside * (wide + 0.16) + pelvis[0] * 0.1
    along = unit(pelvis[0] * 0.75 + numpy.array([0.0, 0.62, 0.0]) + pelvis[2] * 0.12)
    self.add("sword", self.look.sword, tube(hip - along * 3.0, hip + along * 0.1, [(0, 0.07), (1, 0.09)], 8))
    self.add("sword", "#c08c2c", tube(hip + along * 0.1, hip + along * 0.16, [(0, 0.2), (1, 0.2)], 10))
    self.add("sword", "#7a5232", tube(hip + along * 0.16, hip + along * 1.0, [(0, 0.075), (1, 0.085)], 8))

  def add(self, part, colour, mesh, glows=False, cloth=None):
    places, faces_, normals = mesh
    self.solids.add(places, faces_, normals, colour if isinstance(colour, numpy.ndarray) else coloured(colour), self.owner(part), glows, cloth)

  def limb(self, part, colour, kind, start, end, profile):
    """A sleeve or a leg. Its folds are told round it from the side that looks ahead when it hangs, and go with it however it swings."""
    chest, way = self.frames["chest"], unit(end - start)
    axis, bent = numpy.cross(way, chest[1]), max(1e-3, 1 - way @ chest[1])
    ahead = chest[0] * (bent - 1) + numpy.cross(axis, chest[0]) + axis * (axis @ chest[0]) / bent
    mesh = tube(start, end, profile, 16, wide=ahead)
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

  def trunk(self):
    look, volumes, chest = self.look, self.body.person.volumes, self.frames["chest"]
    shares = numpy.array([-0.1, -0.06, 0.06, 0.2, 0.34, 0.48, 0.6, 0.74, 0.86, 0.94, 1.0, 1.03])
    spots, wide, deep, ahead, aside = self.trunkAt(shares)
    size = numpy.array([0.3, *[1] * 10, 0.4])
    ease = 0.06
    self.add("trunk", look.coat.colour, loft(spots, aside * ((wide + ease) * size)[:, None], ahead * ((deep + ease) * size)[:, None], 28),
      cloth=wrapped("trunk", shares.clip(0, 1), math.pi / 2 - numpy.linspace(0, 2 * math.pi, 28, endpoint=False), 28))
    for side, outward in (("left", 1), ("right", -1)):
      shoulder = self.joints[f"{side}Shoulder"]
      base = self.joints["neck"] + (self.joints["skull"] - self.joints["neck"]) * 0.3
      self.limb("trunk", look.coat.colour, "smooth", base, shoulder, [(0, 0.24), (1, 0.29)])
      self.limb("trunk", look.coat.colour, "smooth", self.joints["neck"] - chest[1] * 0.6 + chest[2] * outward * 0.4 - chest[0] * 0.1, shoulder - chest[1] * 0.08, [(0, volumes.blade[0][1]), (1, volumes.blade[1][1])])
    if look.coat.belt:
      belt, w, d, f, l = self.trunkAt([0.2, 0.3])
      self.add("trunk", look.coat.belt, loft(belt, l * (w + ease + 0.03)[:, None], f * (d + ease + 0.03)[:, None], 20))
    if look.coat.shirt or look.coat.trim:
      # What shows of the shirt, or the trim down the front.
      at = numpy.array([0.24, 0.45, 0.66, 0.86, 1.0])
      s, w, d, f, l = self.trunkAt(at)
      half = numpy.array([0.02, 0.06, 0.11, 0.17, 0.2]) + look.coat.wide * numpy.array([0.2, 0.22, 0.24, 0.24, 0.16]) if look.coat.shirt else numpy.full(5, 0.05)
      strip = numpy.stack([s + f * (d + ease + 0.09)[:, None] * numpy.sqrt(1 - (half * side / w) ** 2)[:, None] + l * (half * side)[:, None] for side in (-1, -0.5, 0, 0.5, 1)], 1)
      self.add("trunk", look.coat.shirt or look.coat.trim, (strip.reshape(-1, 3), gridFaces(5, 5, False), numpy.repeat(f, 5, axis=0)))
    if look.coat.shirt:
      self.collar("fold", look.coat.shirt, 0.86)
    if look.coat.collar:
      self.collar(look.coat.collar, look.coat.collarColour or look.coat.colour, 1)
    neck = self.frames["head"][1]
    self.add("neck", look.skin, tube(self.joints["neck"] - chest[1] * 0.05, self.joints["skull"] + neck * 0.12 + self.frames["head"][0] * 0.03, volumes.neck))

  def collar(self, cut, colour, size):
    """Round the foot of the neck, open in front: folded over, with points, standing, or standing off wide."""
    # Each row: how far out, how high, and how much farther out and lower at the opening.
    opens, rows = {"fold": (34, [(0.34, -0.02, 0, 0), (0.35, 0.3, 0, -0.06), (0.45, 0.27, 0.02, -0.1), (0.62, 0.0, 0.03, -0.42)]), "stand": (5, [(0.37, -0.12, 0, 0), (0.36, 0.3, 0, 0), (0.4, 0.31, 0, 0), (0.43, -0.1, 0, 0)]),
      "flare": (42, [(0.4, -0.1, 0, 0), (0.46, 0.3, 0.05, 0), (0.86, 0.66, 0.1, 0.05), (0.8, 0.5, 0.1, 0), (0.5, 0.0, 0.05, 0)])}[cut]
    count, chest = 24, self.frames["chest"]
    turns = numpy.radians(numpy.linspace(opens, 360 - opens, count))
    up = unit(self.joints["skull"] - self.joints["neck"] + chest[1] * 0.3)
    ahead = unit(chest[0] - up * (chest[0] @ up))
    aside, near = numpy.cross(ahead, up) * numpy.sign(numpy.cross(ahead, up) @ chest[2]), numpy.clip((numpy.cos(turns) - 0.35) / 0.5, 0, 1) ** 1.5
    places = numpy.concatenate([self.joints["neck"] + ((out + more * near) * size)[:, None] * (ahead * numpy.cos(turns)[:, None] + aside * numpy.sin(turns)[:, None]) + ((high + lower * near) * size)[:, None] * up for out, high, more, lower in rows])
    mesh, outward = gridFaces(len(rows), count, False), numpy.tile(ahead * numpy.cos(turns)[:, None] + aside * numpy.sin(turns)[:, None], (len(rows), 1)) + up * 0.3
    self.add("shirtCollar" if size < 1 else "collar", colour, (places, mesh, shaped(places, mesh, outward)), cloth=wrapped("smooth", len(rows), turns, count))

  def arm(self, side):
    look, volumes = self.look, self.body.person.volumes
    shoulder, elbow, wrist = (self.joints[side + name] for name in ("Shoulder", "Elbow", "Wrist"))
    sleeve = look.sleeves or look.coat.colour
    wider = lambda profile, ease: [(share, width + ease) for share, width in profile]
    self.limb(f"{side}Arm", sleeve, "upperArm", shoulder, elbow, wider(volumes.upperArm, 0.045))
    self.limb(f"{side}Arm", sleeve, "forearm", elbow, elbow + (wrist - elbow) * 0.93, wider(volumes.forearm, 0.05))
    if look.coat.trim:
      self.add(f"{side}Arm", look.coat.trim, tube(elbow + (wrist - elbow) * 0.82, elbow + (wrist - elbow) * 0.95, [(0, volumes.forearm[-1][1] + 0.08), (1, volumes.forearm[-1][1] + 0.08)]))
    if look.noHand == side:
      return
    along, across, flat = self.frames[f"{side}Hand"]
    size, hand = self.body.person.bones.hand, self.body.pose.hands.get(side)
    if hand is None or hand.shape == "fist":
      self.add(f"{side}Hand", look.skin, tube(wrist - along * 0.05, wrist + along * size * 0.75, [(0, size * 0.26), (0.55, size * 0.5), (1, size * 0.4)], flat=0.85, wide=across))
      return
    self.add(f"{side}Hand", look.skin, tube(wrist - along * 0.05, wrist + along * size * 0.72, [(0, size * 0.24), (0.6, size * 0.42), (1, size * 0.38)], flat=0.42, wide=across))
    for finger, spread in enumerate((-0.32, -0.11, 0.11, 0.32)):
      root = wrist + along * size * 0.85 + across * spread * size
      self.add(f"{side}Hand", look.skin, tube(root, root + unit(along + across * spread * 0.7 - flat * 0.12) * size * (0.75 - 0.12 * (finger == 3)), [(0, size * 0.13), (1, size * 0.08)], 6))
    self.add(f"{side}Hand", look.skin, tube(wrist + along * size * 0.2 + across * size * 0.28, wrist + along * size * 0.75 + across * size * 0.72, [(0, size * 0.17), (1, size * 0.1)], 6))

  def leg(self, side):
    look, volumes, ease = self.look, self.body.person.volumes, 0.05
    hip, knee, ankle, heel, ball, toe = (self.joints[side + name] for name in ("Hip", "Knee", "Ankle", "Heel", "Ball", "Toe"))
    self.limb(f"{side}Leg", look.trousers, "thigh", hip + (knee - hip) * (0.3 if look.coat.skirt > 0.6 else 0), knee, [(share, width + ease) for share, width in volumes.thigh])
    self.limb(f"{side}Leg", look.trousers, "shin", knee, knee + (ankle - knee) * 0.5, [(0, volumes.shin[0][1] + ease), (1, volumes.shin[1][1] + ease)])
    self.limb(f"{side}Leg", look.boots, "boot", knee + (ankle - knee) * 0.42, ankle, [(0, volumes.shin[1][1] + 0.05), (1, volumes.shin[2][1] + 0.06)])
    self.limb(f"{side}Leg", look.boots, "boot", heel + (0, 0.12, 0), ball + (0, 0.07, 0), [(0, 0.17), (1, 0.17)])
    self.limb(f"{side}Leg", look.boots, "boot", ball + (0, 0.07, 0), toe + (0, 0.05, 0), [(0, 0.16), (1, 0.11)])

  def skirt(self):
    coat, count = self.look.coat, 18
    spot, wide, deep, ahead, aside = (value[0] for value in self.trunkAt([0.2]))
    angles = 2 * math.pi * (numpy.arange(count) + 0.5) / count
    ways = ahead * numpy.cos(angles)[:, None] + aside * numpy.sin(angles)[:, None]
    begin = spot + ahead * (numpy.cos(angles) * (deep + 0.07))[:, None] + aside * (numpy.sin(angles) * (wide + 0.07))[:, None]
    # On one who stands the cloth hangs, on one who lies it goes along his legs.
    high = self.frames["pelvis"][1]
    lying = float(numpy.clip((0.75 - high[1]) / 0.5, 0, 1))
    down, shares = unit(numpy.array([0.0, -1.0, 0.0]) * (1 - lying) - high * lying), numpy.array([0.35, 0.6, 0.85, 1.0])
    level = ways - down * (ways @ down)[:, None]
    level /= numpy.maximum(numpy.linalg.norm(level, axis=1), 1e-6)[:, None]
    bones = [(self.joints[f"{side}{start}"], self.joints[f"{side}{end}"], thick) for side in sides for start, end, thick in (("Hip", "Knee", 0.48), ("Knee", "Ankle", 0.36))]
    natural = (math.degrees(math.atan(coat.flare * 0.6)) + 3) * (1 - 0.8 * lying)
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
    rough = numpy.random.default_rng(3).uniform(1 - coat.ragged, 1, count)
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
      mesh = mesh[~numpy.isin(numpy.arange(len(mesh)) // 2 % count, [count - 1, 0])]
    self.add("skirt", coat.colour, (rows.reshape(-1, 3), mesh, normals.reshape(-1, 3)), cloth=wrapped("skirt", 3, angles, count))

  def cloak(self):
    cloak, chest, count = self.look.cloak, self.frames["chest"], 13
    angles = numpy.radians(numpy.linspace(-132, 132, count))
    back = chest[0] * (1, 0, 1)
    back = -back / max(1e-6, numpy.linalg.norm(back))
    aside = numpy.cross(numpy.array([0.0, 1.0, 0.0]), back)
    ways = back * numpy.cos(angles)[:, None] + aside * numpy.sin(angles)[:, None]
    middle = self.joints["neck"] + chest[1] * 0.12
    rows, rough = [], numpy.random.default_rng(5).uniform(1 - cloak.ragged, 1, count)
    shoulders = max(numpy.linalg.norm(self.joints[f"{side}Shoulder"] - self.joints["neck"]) for side in sides) + 0.42
    for share in (0, 0.1, 0.3, 0.6, 1.0):
      reach = 0.3 + (shoulders - 0.3) * min(1, share / 0.1) + 0.35 * share
      drop = 0.06 + 0.12 * min(1, share / 0.1) + cloak.length * share * (rough if share == 1 else 1)
      place = middle + ways * numpy.column_stack([numpy.full(count, reach)] * 3) * (1 - 0.35 * numpy.abs(numpy.cos(angles))[:, None])
      place = place - numpy.outer(drop * numpy.ones(count), (0, 1, 0)) + self.wind * (cloak.length * share ** 1.5) * (0.8 + 0.2 * numpy.cos(angles * 3))[:, None]
      place[:, 1] = numpy.maximum(place[:, 1], 0.05)
      rows.append(place)
    self.add("cloak", cloak.colour, (numpy.concatenate(rows), gridFaces(5, count, False), numpy.tile(ways, (5, 1))), cloth=wrapped("cloak", [0, 0.1, 0.3, 0.6, 1.0], angles, count))
