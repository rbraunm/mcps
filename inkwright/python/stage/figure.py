"""A person of the stage: his body as solved, in his own plain clothes, with a head that turns and a face that says one word."""
import math

import numpy

from people.solving import sides, unit
from stage.render import gridFaces, loft, shaped, tube

flip = numpy.array([1.0, -1.0, 1.0])
parts = ("trunk", "head", "hair", "leftArm", "rightArm", "leftHand", "rightHand", "leftLeg", "rightLeg", "skirt", "cloak", "neck", "beard", "sword")
# Rows of the head from the chin up: height over the joint of the neck, half breadth, how far forward its middle lies, half depth.
skull = numpy.array([(-0.09, 0.02, 0.3, 0.04), (-0.08, 0.09, 0.28, 0.09), (-0.03, 0.17, 0.23, 0.17), (0.06, 0.235, 0.18, 0.25), (0.18, 0.28, 0.13, 0.325), (0.32, 0.305, 0.09, 0.38),
  (0.46, 0.33, 0.06, 0.42), (0.6, 0.34, 0.03, 0.435), (0.74, 0.315, 0.01, 0.41), (0.86, 0.24, -0.01, 0.32), (0.94, 0.13, -0.01, 0.18), (0.965, 0.02, -0.01, 0.03)])
# Brow at its inner and outer end and as a whole, how open the eye is, the mouth's half breadth, how far it is open and how its corners go.
faces = {
  "calm": (0, 0, 0, 0.85, 0.09, 0.004, 0), "afraid": (0.045, -0.01, 0.03, 1.35, 0.075, 0.05, -0.025), "rage": (-0.05, 0.02, -0.015, 0.8, 0.125, 0.08, -0.02),
  "grief": (0.055, -0.03, 0, 0.45, 0.1, 0.025, -0.045), "laughing": (0.012, 0, 0.02, 0.3, 0.14, 0.085, 0.055), "smile": (0.01, 0, 0.01, 0.65, 0.12, 0.006, 0.03),
  "cold": (-0.02, 0.006, -0.008, 0.6, 0.085, 0.002, -0.006), "awe": (0.02, 0.01, 0.045, 1.3, 0.055, 0.05, 0), "cry": (0.03, -0.02, 0, 0.45, 0.105, 0.15, -0.02),
  "pain": (0.02, -0.02, -0.02, 0.15, 0.13, 0.045, -0.03), "closed": (0, 0, 0, 0.04, 0.08, 0.003, 0), "greed": (-0.03, 0.02, 0, 1.0, 0.13, 0.05, 0.03), "empty": (0.01, -0.01, 0, 0.55, 0.075, 0.012, -0.012)}


def coloured(text):
  return numpy.array([int(text[start:start + 2], 16) for start in (1, 3, 5)], numpy.float32)


class Clothed:
  """Puts one person into the solids. Places of the body, whose y goes down, become places of the stage, whose y goes up."""

  def __init__(self, solids, body, look, ground, number, face="calm", gaze=None, wind=(0, 0, 0)):
    self.solids, self.body, self.look, self.number = solids, body, look, number * len(parts)
    self.root = numpy.array([ground[0], ground[2], ground[1]], float) if len(ground) == 3 else numpy.array([ground[0], 0, ground[1]], float)
    self.joints = {name: spot * flip + self.root for name, spot in body.joints.items()}
    self.frames = {name: frame * flip for name, frame in body.frames.items()}
    self.wind = numpy.asarray(wind, float)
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
    self.head(face, gaze)

  def sword(self):
    """Sheathed at the left hip, the hilt forward and up."""
    pelvis = self.frames["pelvis"]
    spot, wide, _, _, aside = (value[0] for value in self.trunkAt([0.2]))
    hip = spot + aside * (wide + 0.16) + pelvis[0] * 0.1
    along = unit(pelvis[0] * 0.75 + numpy.array([0.0, 0.62, 0.0]) + pelvis[2] * 0.12)
    self.add("sword", self.look.sword, tube(hip - along * 3.0, hip + along * 0.1, [(0, 0.07), (1, 0.09)], 8))
    self.add("sword", "#c08c2c", tube(hip + along * 0.1, hip + along * 0.16, [(0, 0.2), (1, 0.2)], 10))
    self.add("sword", "#7a5232", tube(hip + along * 0.16, hip + along * 1.0, [(0, 0.075), (1, 0.085)], 8))

  def add(self, part, colour, mesh, glows=False):
    places, faces_, normals = mesh
    self.solids.add(places, faces_, normals, colour if isinstance(colour, numpy.ndarray) else coloured(colour), self.number + parts.index(part), glows)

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
    self.add("trunk", look.coat.colour, loft(spots, aside * ((wide + ease) * size)[:, None], ahead * ((deep + ease) * size)[:, None], 20))
    for side, outward in (("left", 1), ("right", -1)):
      shoulder = self.joints[f"{side}Shoulder"]
      base = self.joints["neck"] + (self.joints["skull"] - self.joints["neck"]) * 0.3
      self.add("trunk", look.coat.colour, tube(base, shoulder, [(0, 0.24), (1, 0.29)]))
      self.add("trunk", look.coat.colour, tube(self.joints["neck"] - chest[1] * 0.6 + chest[2] * outward * 0.4 - chest[0] * 0.1, shoulder - chest[1] * 0.08, [(0, volumes.blade[0][1]), (1, volumes.blade[1][1])]))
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
    neck = self.frames["head"][1]
    self.add("neck", look.skin, tube(self.joints["neck"] - chest[1] * 0.05, self.joints["skull"] + neck * 0.12 + self.frames["head"][0] * 0.03, volumes.neck))

  def arm(self, side):
    look, volumes = self.look, self.body.person.volumes
    shoulder, elbow, wrist = (self.joints[side + name] for name in ("Shoulder", "Elbow", "Wrist"))
    sleeve = look.sleeves or look.coat.colour
    wider = lambda profile, ease: [(share, width + ease) for share, width in profile]
    self.add(f"{side}Arm", sleeve, tube(shoulder, elbow, wider(volumes.upperArm, 0.045)))
    self.add(f"{side}Arm", sleeve, tube(elbow, elbow + (wrist - elbow) * 0.93, wider(volumes.forearm, 0.05)))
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
    self.add(f"{side}Leg", look.trousers, tube(hip + (knee - hip) * (0.3 if look.coat.skirt > 0.6 else 0), knee, [(share, width + ease) for share, width in volumes.thigh]))
    self.add(f"{side}Leg", look.trousers, tube(knee, knee + (ankle - knee) * 0.5, [(0, volumes.shin[0][1] + ease), (1, volumes.shin[1][1] + ease)]))
    self.add(f"{side}Leg", look.boots, tube(knee + (ankle - knee) * 0.42, ankle, [(0, volumes.shin[1][1] + 0.05), (1, volumes.shin[2][1] + 0.06)]))
    self.add(f"{side}Leg", look.boots, tube(heel + (0, 0.12, 0), ball + (0, 0.07, 0), [(0, 0.17), (1, 0.17)]))
    self.add(f"{side}Leg", look.boots, tube(ball + (0, 0.07, 0), toe + (0, 0.05, 0), [(0, 0.16), (1, 0.11)]))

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
    self.add("skirt", coat.colour, (rows.reshape(-1, 3), mesh, normals.reshape(-1, 3)))

  def cloak(self):
    cloak, chest, count = self.look.cloak, self.frames["chest"], 13
    angles = numpy.radians(numpy.linspace(-118, 118, count))
    back = chest[0] * (1, 0, 1)
    back = -back / max(1e-6, numpy.linalg.norm(back))
    aside = numpy.cross(numpy.array([0.0, 1.0, 0.0]), back)
    ways = back * numpy.cos(angles)[:, None] + aside * numpy.sin(angles)[:, None]
    middle = self.joints["neck"] + chest[1] * 0.12
    rows, rough = [], numpy.random.default_rng(5).uniform(1 - cloak.ragged, 1, count)
    shoulders = max(numpy.linalg.norm(self.joints[f"{side}Shoulder"] - self.joints["neck"]) for side in sides) + 0.3
    for share in (0, 0.1, 0.3, 0.6, 1.0):
      reach = 0.3 + (shoulders - 0.3) * min(1, share / 0.1) + 0.35 * share
      drop = 0.34 * min(1, share / 0.1) + cloak.length * share * (rough if share == 1 else 1)
      place = middle + ways * numpy.column_stack([numpy.full(count, reach)] * 3) * (1 - 0.35 * numpy.abs(numpy.cos(angles))[:, None])
      place = place - numpy.outer(drop * numpy.ones(count), (0, 1, 0)) + self.wind * (cloak.length * share ** 1.5) * (0.8 + 0.2 * numpy.cos(angles * 3))[:, None]
      place[:, 1] = numpy.maximum(place[:, 1], 0.05)
      rows.append(place)
    self.add("cloak", cloak.colour, (numpy.concatenate(rows), gridFaces(5, count, False), numpy.tile(ways, (5, 1))))

  # The head.

  def onHead(self, places):
    """From forward, up and left of the neck's joint to the stage."""
    return self.joints["skull"] + numpy.asarray(places, float) @ self.frames["head"]

  def row(self, height):
    return tuple(numpy.interp(height, skull[:, 0], skull[:, column]) for column in (1, 2, 3))

  def onFace(self, spots, off=0.014):
    """Spots of the face, aside to his left and up, on its skin."""
    result = []
    for aside, height in spots:
      wide, middle, deep = self.row(height)
      result.append((middle + deep * math.sqrt(max(0, 1 - (aside / (wide + 1e-6)) ** 2)) + off, height, aside))
    return self.onHead(result)

  def patch(self, colour, spots, off=0.014, glows=False):
    places = self.onFace([numpy.mean(spots, axis=0), *spots], off)
    count = len(spots)
    fan = numpy.array([(0, index + 1, (index + 1) % count + 1) for index in range(count)])
    ahead = self.frames["head"][0]
    self.add("head", colour, (places, fan, numpy.repeat((ahead + self.frames["head"][2] * float(numpy.mean(spots, axis=0)[0]) * 1.6)[None], len(places), axis=0)), glows)

  def head(self, face, gaze):
    look, (inner, outer, whole, opened, breadth, mouth, corners) = self.look, faces[face]
    rows = skull.copy()
    rows[:4, 0] -= mouth * numpy.array([0.75, 0.75, 0.7, 0.35])
    rows[1:5, 1] += look.jaw * numpy.array([0.05, 0.065, 0.045, 0.02])
    rows[2:6, 1] -= look.gaunt * numpy.array([0.02, 0.05, 0.05, 0.02])
    frame = self.frames["head"]
    centres = self.joints["skull"] + rows[:, 0:1] * frame[1] + rows[:, 2:3] * frame[0]
    begun = self.solids.count
    places, mesh, outward = loft(centres, frame[0] * rows[:, 3:4], frame[2] * rows[:, 1:2], 24)
    self.add("head", look.skin, (places, mesh, shaped(places, mesh, outward)))
    nose = self.onHead([(0.475, 0.46, 0), (0.6, 0.255, 0), (0.47, 0.2, 0), (0.44, 0.24, 0.062), (0.44, 0.24, -0.062), (0.45, 0.44, 0.03), (0.45, 0.44, -0.03)])
    wedge = numpy.array([(0, 1, 5), (5, 1, 3), (3, 1, 2), (0, 6, 1), (6, 4, 1), (4, 2, 1)])
    self.add("head", look.skin, (nose, wedge, numpy.array([frame[0], frame[0], -frame[1], frame[2], -frame[2], frame[2], -frame[2]])))
    for side, outward in (("left", 1), ("right", -1)):
      ear = self.onHead([(0.0, 0.3, outward * 0.31)])[0]
      self.add("head", look.skin, tube(ear - frame[1] * 0.06, ear + frame[1] * 0.07 - frame[0] * 0.02, [(0, 0.05), (1, 0.07)], 8, flat=0.5, wide=frame[0]))
      # The socket is dark, the white lies in it, and the iris goes where he looks.
      at, half, tall = 0.142 * outward, 0.078, 0.036 * opened
      height = 0.415
      lids = [(at + half * math.cos(angle), height + (tall * 1.1 if math.sin(angle) > 0 else tall * 0.75) * math.sin(angle)) for angle in numpy.linspace(0, 2 * math.pi, 14, endpoint=False)]
      self.patch("#120d10", [(at + (x - at) * 1.18, height + (y - height) * 1.25 + 0.008) for x, y in lids], 0.012)
      if opened > 0.1:
        self.patch(look.burns or "#efe9e2", lids, 0.018, 1 if look.burns else 0.55)
        if not look.burns:
          way = frame @ (gaze if gaze is not None else frame[0])
          shift = float(numpy.clip(math.atan2(way[2], max(0.2, way[0])) * 0.1, -0.045, 0.045)), float(numpy.clip(way[1] * 0.06, -0.02, 0.02))
          size = 0.036
          inside = lambda x, y: (x, min(max(y, height - tall * 0.8), height + tall * 1.08))
          ring = lambda scale: [inside(at + shift[0] + size * scale * math.cos(angle), height + shift[1] + size * scale * math.sin(angle)) for angle in numpy.linspace(0, 2 * math.pi, 12, endpoint=False)]
          self.patch(look.eyes, ring(1), 0.022, 0.5)
          self.patch("#0c0a0e", ring(0.5), 0.026)
          if look.threads:
            for lean, start in ((0.5, -0.9), (-0.4, 0.95), (0.2, 0.75)):
              root, tip = numpy.array([at + half * start, height + tall * lean * 0.5]), numpy.array([at + half * start * 0.35, height + tall * lean * 0.9])
              self.patch("#0c0a0e", [root - (0, 0.006), root + (0, 0.006), tip], 0.024)
      browAt = height + 0.075 + whole
      brow = [(at - outward * 0.095, browAt + inner - 0.012), (at - outward * 0.09, browAt + inner + 0.018), (at + outward * 0.02, browAt + (inner + outer) / 2 + 0.036), (at + outward * 0.115, browAt + outer + 0.006),
        (at + outward * 0.02, browAt + (inner + outer) / 2 + 0.008)]
      self.patch(look.hair.colour if look.hair else "#5a4038", brow, 0.03)
    level = 0.105
    lips = [(x * breadth, level + corners * abs(x) ** 1.6 + (0.3 * mouth + 0.007) * (1 - x * x)) for x in numpy.linspace(-1, 1, 7)]
    lower = [(x * breadth, level + corners * abs(x) ** 1.6 - (0.95 * mouth + 0.007) * (1 - x * x)) for x in numpy.linspace(1, -1, 7)[1:-1]]
    self.patch(look.burns or "#2a0d10", lips + lower, 0.02, bool(look.burns))
    if mouth > 0.03 and not look.burns:
      self.patch("#e8e0d4", [(x * breadth * 0.8, level + corners * abs(x) * 0.5 + 0.28 * mouth * (1 - x * x) - 0.004) for x in (-1, -0.5, 0, 0.5, 1)] + [(x * breadth * 0.75, level + 0.05 * mouth - 0.008) for x in (1, 0, -1)], 0.026)
    if look.lines > 0.02:
      self.lines(look.lines)
    if look.scar:
      self.patch(look.scar, [(0.2, 0.36), (0.19, 0.36), (0.1, 0.16), (0.115, 0.16)], 0.02)
    self.solids.heads.append((begun, self.solids.count, frame[0]))
    if look.hair:
      self.hair(look.hair)
    if look.beard:
      self.beard(look.beard, mouth)

  def lines(self, deep):
    """Folds of an old face: beside the mouth, under the eyes, across the brow, down the cheeks."""
    folds = [[(0.075 * side, 0.235), (0.125 * side, 0.15), (0.13 * side, 0.07)] for side in (1, -1)] + [[(0.07 * side, 0.355), (0.14 * side, 0.335), (0.2 * side, 0.355)] for side in (1, -1)]
    folds += [[(-0.13, 0.62), (0, 0.6), (0.13, 0.62)], [(-0.1, 0.68), (0, 0.665), (0.1, 0.68)], [(0.235, 0.3), (0.21, 0.2), (0.15, 0.1)], [(-0.235, 0.3), (-0.21, 0.2), (-0.15, 0.1)]]
    for fold in folds:
      first, middle, last = numpy.array(fold)
      way = unit(last - first)
      broad = numpy.array([-way[1], way[0]]) * 0.013 * deep
      self.patch("#3a2218", [first, middle + broad, last, middle - broad], 0.016)

  def shell(self, part, colour, heights, line, thick, rough, seed, bald=2):
    """A mass that lies on the head wherever line, a height for each way round from the front, lets it."""
    count = 28
    angles = numpy.linspace(-math.pi, math.pi, count, endpoint=False)
    chance = numpy.random.default_rng(seed)
    places, normals = [], []
    frame = self.frames["head"]
    lowest = numpy.array([line(abs(math.degrees(angle))) for angle in angles]) + chance.uniform(-rough, rough, count) * 0.9
    for height in heights:
      up = numpy.maximum(height, lowest)
      wide, middle, deep = (numpy.interp(up, skull[:, 0], skull[:, column]) for column in (1, 2, 3))
      under = up < 0.12
      wide, middle, deep = numpy.where(under, 0.27, wide), numpy.where(under, 0.0, middle), numpy.where(under, 0.36, deep)
      off = 1 + (thick + chance.uniform(0, rough, count)) / numpy.maximum(wide, 0.12)
      ahead, aside = numpy.cos(angles), numpy.sin(angles)
      top = numpy.where(height > 0.9, thick * 0.8, 0)
      if height > bald:
        # Where he is bald the hair lies under the skin.
        off, top = numpy.full(count, 0.9), numpy.full(count, -0.05)
      places.append(self.joints["skull"] + (middle + deep * ahead * off)[:, None] * frame[0] + (up + top)[:, None] * frame[1] + (wide * aside * off)[:, None] * frame[2])
      normals.append(ahead[:, None] * frame[0] + aside[:, None] * frame[2] + (max(0, height - 0.45) * 1.8) * frame[1])
    normals = numpy.concatenate(normals)
    self.add(part, colour, (numpy.concatenate(places), gridFaces(len(heights), count), normals / numpy.linalg.norm(normals, axis=1)[:, None]))

  def hair(self, hair):
    fringe = 0.74 - hair.fringe
    line = lambda way: fringe + 0.02 * way / 40 if way < 42 else fringe - (fringe - 0.26) * (way - 42) / 24 if way < 66 else 0.26 if way < 86 else 0.3 - (way - 86) / 30 * (0.3 + hair.length) if way < 116 else -hair.length
    heights = [*numpy.linspace(-hair.length, 0.1, 3), 0.2, 0.4, 0.55, 0.68, 0.8, 0.9, 0.95, 0.965]
    shares = numpy.clip(numpy.interp(numpy.linspace(0, 1, len(heights) - 1), [0, 0.25, 0.62], [1, 1, 0]), 0, 1)
    colours = numpy.concatenate([numpy.repeat((coloured(hair.tips or hair.colour) * share + coloured(hair.colour) * (1 - share))[None], 56, axis=0) for share in shares])
    self.shell("hair", colours, heights, line, hair.thick, hair.rough, 1, 0.9 - hair.crown if hair.crown > 0.005 else 2)

  def beard(self, beard, mouth):
    count = 13
    angles = numpy.radians(numpy.linspace(-88, 88, count))
    frame, rows = self.frames["head"], []
    for height, off in ((0.17, 0.02), (0.08, 0.05), (-0.04 - mouth * 0.6, 0.06), (-0.1 - beard.length - mouth * 0.6, 0.0)):
      wide, middle, deep = self.row(max(height, -0.03))
      up = numpy.where((numpy.abs(angles) < 0.6) & (height > 0.05), min(height, 0.055 - mouth), height + 0.12 * (numpy.abs(angles) / 1.5) ** 2)
      rows.append(self.joints["skull"] + (middle + (deep + off) * numpy.cos(angles))[:, None] * frame[0] + up[:, None] * frame[1] + ((wide + off) * numpy.sin(angles))[:, None] * frame[2])
    normals = numpy.tile(numpy.cos(angles)[:, None] * frame[0] + numpy.sin(angles)[:, None] * frame[2] - 0.3 * frame[1], (4, 1))
    self.add("beard", beard.colour, (numpy.concatenate(rows), gridFaces(4, count, False), normals / numpy.linalg.norm(normals, axis=1)[:, None]))
