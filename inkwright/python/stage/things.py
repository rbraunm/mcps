"""The things of a stage as simple shapes."""
import math

import numpy

from artwork.curves import DrawingError
from people.between import swung
from people.solving import facings, unit
from stage.burning import Burning, tones

# Of what colour each is, whether it shines, and how large.
plain = {"ribbon": ("#fff3c4", True, 0.5), "rod": ("#8a7a60", False, 3), "beam": ("#ffffff", True, 0.6), "stream": ("#fff4d0", True, 8), "ring": ("#c9c4dc", False, 30), "light": ("#ffffff", True, 6),
  "cloudsPass": ("#8a84b4", False, 1), "cord": ("#0c0a10", False, 0.12), "fire": ("#ffb13d", True, 1.6),
  "sword": ("#c9d3dc", False, 4.2), "staff": ("#1a1518", False, 8.5), "statue": ("#8f969e", False, 1.7),
  "leaf": ("#8a5a24", False, 0.35), "ball": ("#d8d8d8", False, 0.3), "box": ("#6b5a48", False, 2), "column": ("#6d2626", False, 12)}
bounds = numpy.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
sidesOfBox = ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5))
upward = numpy.array([0.0, 1.0, 0.0])


def box(scene, middle, rows, number):
  """rows are its three half axes."""
  corners = middle + bounds @ numpy.asarray(rows)
  for side in sidesOfBox:
    scene.face(corners[list(side)], number)


def column(scene, foot, height, radius, top, sides, number):
  around = 2 * math.pi * numpy.arange(sides + 1) / sides
  ring = numpy.column_stack([numpy.cos(around), numpy.zeros(sides + 1), numpy.sin(around)])
  low, high = foot + ring * radius, foot + ring * top + (0, height, 0)
  for index in range(sides):
    scene.face([low[index], low[index + 1], high[index + 1], high[index]], number)
  if top:
    scene.face(high[:-1], number)


def steps(first, last, count):
  return numpy.linspace(first, last, count)[:, None]


def placeOf(thing, played, spots, frame):
  timed = [(at, numpy.array(spot, float)) for at, spot in thing.moves]
  if thing.at is not None and (not timed or timed[0][0] > 0):
    timed.insert(0, (0, played.spot(thing.at, spots)))
  if not timed:
    raise DrawingError(f"the {thing.what} has to be somewhere: at or moves")
  before = max((index for index, (at, _) in enumerate(timed) if at <= frame), default=0)
  (first, here), (last, there) = timed[before], timed[min(before + 1, len(timed) - 1)]
  share = 0.0 if last <= first else min(max((frame - first) / (last - first), 0), 1)
  return here * (1 - share) + there * share


def alongAt(thing, played, spots, frame):
  way = lambda along: unit(played.alongOf(thing.model_copy(update={"along": along}), spots))
  if not isinstance(thing.along, list):
    return way(thing.along)
  before = max((index for index, turn in enumerate(thing.along) if turn.at <= frame), default=0)
  here, there = thing.along[before], thing.along[min(before + 1, len(thing.along) - 1)]
  share = 0.0 if there.at <= here.at else min(max((frame - here.at) / (there.at - here.at), 0), 1)
  return swung(way(here.along), way(there.along), share) if share else way(here.along)


def axisOf(thing, played, spots, frame):
  """Where a thing is, where it goes to if it does, and which way it points."""
  start, end = placeOf(thing, played, spots, frame), None if thing.to is None else played.spot(thing.to, spots)
  if end is not None and numpy.linalg.norm(end - start) > 1e-6:
    return start, end, unit(end - start)
  if thing.along is not None:
    return start, end, alongAt(thing, played, spots, frame)
  return start, end, unit(played.handsWay(thing.at, spots)) if isinstance(thing.at, str) and "Hand" in thing.at else upward


def lay(scene, thing, played, spots, frame):
  """Puts a thing where it is at a frame."""
  if frame < thing.since or thing.until is not None and frame >= thing.until:
    return
  grown = 1.0
  if thing.grows is not None:
    first, last = thing.grows
    grown = min(max((frame - first) / max(1, last - first), 0.0), 1.0) if first <= last else min(max((first - frame) / (first - last), 0.0), 1.0)
    if not grown:
      return
  colour, glows, usual = plain[thing.what]
  if thing.glows is not None:
    glows = thing.glows if isinstance(thing.glows, bool) else frame >= thing.glows
  number, size = scene.colour(thing.colour or colour, glows, not glows), thing.length or thing.size or usual
  start, end, along = axisOf(thing, played, spots, frame)
  aside = unit(numpy.cross(along, (0.13, 0.31, 1.0)))
  if thing.faces is not None:
    turn = math.radians(facings.get(thing.faces, thing.faces))
    scene.faces = numpy.array([math.sin(turn), 0, -math.cos(turn)])
  else:
    isHeld = isinstance(thing.at, str) and f"{thing.at.partition('.')[0]}.facing" in spots
    scene.faces = played.wayOf(thing.model_copy(update={"along": "ahead"}), spots) if isHeld else numpy.array([0.0, 0.0, -1.0])

  def before(seconds):
    # Between two drawings it is on its way, or what it trails would come in steps.
    then = max(0.0, frame + seconds * 24)
    low = int(then) - int(then) % 2
    (one, way), (two, wayAfter) = (axisOf(thing, played, played.spotsAt(at), at)[::2] for at in (low, min(low + 2, frame)))
    share = (then - low) / 2
    return one * (1 - share) + two * share, swung(way, wayAfter, share)
  scene.before = before
  shapes[thing.what](scene, thing, frame, number, size, start, end, along, aside, numpy.cross(along, aside), grown)


def streak(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """Ribbon and cord go from one place to another."""
  end = start + along * size * 10 if end is None else end
  end = start + (end - start) * grown
  far, thick = float(numpy.linalg.norm(end - start)), thing.thick or plain[thing.what][2]
  count = max(12, min(400, int(far / (thick * (0.5 if thing.what == "ribbon" else 0.25)))))
  shares = steps(0, 1, count)
  line = start + (end - start) * shares
  if thing.what == "cord":
    scene.ball(line + numpy.sin(math.pi * shares) * (numpy.array([0, -far * (0.12 + thing.slack), 0]) + high * 0.25 * math.sin(frame / 5)), thick, number)
    return
  # Waves run along it to what it flies to, and its ends stay where they are held.
  loose = numpy.sin(math.pi * shares).clip(0, 1) ** 0.6 * min(1.6, far * 0.09)
  line = line + loose * (high * numpy.sin(shares * far * 0.75 - frame * 0.55) + aside * 0.6 * numpy.sin(shares * far * 0.42 - frame * 0.4 + 1))
  turn = shares * far * 0.5 - frame * 0.3
  edge = (high * numpy.cos(turn) + aside * numpy.sin(turn)) * thick / 2 * (0.45 + 0.55 * numpy.sin(math.pi * shares))
  for index in range(count - 1):
    scene.face([line[index] - edge[index], line[index + 1] - edge[index + 1], line[index + 1] + edge[index + 1], line[index] + edge[index]], number)


def beam(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """As thick as it is said where it arrives and where it begins; out of a hand it comes as a point, so that it hides nobody."""
  end = start + ((start + along * size * 10 if end is None else end) - start) * grown
  thick = (thing.thick or plain["beam"][2]) * (1 + 0.06 * math.sin(frame * 1.7))
  scene.beams.append((start, end, thick, thick + ((thing.ends or thick) - thick) * grown, scene.colours[number], isinstance(thing.at, str)))


def stream(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """A current thick heads high, all of it in motion: strands of three lights that wave and run along it."""
  thick, far = thing.thick or plain["stream"][2], float(numpy.linalg.norm(end - start))
  level = unit(numpy.cross(along, upward))
  over = numpy.cross(level, along)
  chance = numpy.random.default_rng(5)
  shades = [number, scene.colour("#ffffff", True, False), scene.colour("#ffd98a", True, False), scene.colour("#d99a4a", True, False)]
  shares = steps(0, 1, 60)
  for strand in range(34):
    row, deep, wide, phase, speed = chance.uniform(-0.5, 0.5), chance.uniform(-1.5, 1.5), chance.uniform(0.02, 0.09), chance.uniform(0, 6), chance.uniform(0.5, 1)
    wave = numpy.sin(shares * far * 0.16 + phase - frame * 0.12) * 0.05 + numpy.sin(shares * far * 0.4 + phase * 2 - frame * 0.3) * 0.02
    line = start + (end - start) * shares + over * (row + wave) * thick + level * deep
    # Each strand is in pieces, which run along it, so that one sees which way it goes.
    there = numpy.sin(shares[:, 0] * far * 0.3 + phase * 3 - frame * speed) > (-2 if strand < 9 else -0.2)
    for index in numpy.flatnonzero(there[:-1]):
      half = over * wide * thick * (1.6 if strand < 9 else 1)
      scene.face([line[index] - half, line[index + 1] - half, line[index + 1] + half, line[index] + half], shades[2 + strand % 2 if strand < 9 else strand % 3])


def hoop(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """Its outline is torn, and tears further the larger it gets."""
  around = 2 * math.pi * numpy.arange(49) / 48
  torn = 1 + 0.05 * grown * (numpy.sin(around * 7 + 1) + numpy.sin(around * 11 + frame * 0.05))
  ring = numpy.column_stack([numpy.cos(around), numpy.zeros(49), numpy.sin(around)])
  far, wide = size * grown, (thing.thick or size * 0.12) * (1.2 - 0.6 * grown)
  inner, outer = start + ring * (far * torn)[:, None], start + ring * (far * torn + wide * (1 + torn))[:, None] + (0, wide * 0.35, 0)
  for index in range(48):
    scene.face([inner[index], inner[index + 1], outer[index + 1], outer[index]], number)


def coloursOf(colours):
  return tuple(numpy.array([int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5)], numpy.float32) for colour in colours)


def fire(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  isBlast = end is not None or thing.length is not None
  tip = start + ((start + along * thing.length if end is None else end) - start) * grown if isBlast else start
  scene.fires.append(Burning(start, tip, thing.thick or size * 0.5, thing.size or size, coloursOf(thing.colours or tones), None if isBlast else onSpot(scene.before), thing.wick, isBlast, thing.leans,
    sum(map(ord, thing.id or "fire")) % 97, 1.0 if isBlast else grown))


def onSpot(before):
  return lambda seconds: (before(seconds)[0],) * 2


def alight(scene, thing, start, along, low, high, thick):
  """A blade or a staff that is of fire burns along all of it, and its swing draws the fire out."""
  before = scene.before

  def ends(seconds):
    spot, way = before(seconds)
    return spot + way * low, spot + way * high
  scene.fires.append(Burning(start + along * low, start + along * high, thick, thing.burns, coloursOf(thing.colours or tones), ends, seed=sum(map(ord, thing.id or thing.what)) % 97))


def staff(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  if thing.burns:
    alight(scene, thing, start, along, -size * 0.4, size * 0.6, 0.3)
  scene.ball(start + along * steps(-0.4, 0.6, 60) * size, thing.thick or 0.11, number)


def sword(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  dark, thick, tip = scene.colour("#2c2420"), thing.thick or 0.15, start + along * size * grown
  wide, deep = aside * thick, high * thick * 0.3
  if thing.burns:
    # Blade, guard and hilt are all of fire.
    alight(scene, thing, start, along, -0.5, size * grown, thick * 2.6)
    dark = number
  for one, two in ((wide, deep), (deep, -wide), (-wide, -deep), (-deep, wide)):
    foot, neck = start + along * 0.3, tip - along * 0.4
    scene.face([foot + one, foot + two, neck + two * 0.8, neck + one * 0.8], number)
    scene.face([neck + one * 0.8, neck + two * 0.8, tip], number)
  scene.ball(start + along * steps(-0.55, 0.3, 10), 0.09, dark)
  scene.ball(start + along * 0.3 + aside * steps(-0.45, 0.45, 10), 0.08, dark)


# A robed man of stone, his height from the foot-plate to the top of the sphere 1: at which height, how far to his left and forward a cut through him
# lies, how wide and deep it is. The hand that holds him goes round his hips.
robe = [(0.035, 0, 0, 0.074, 0.056), (0.12, 0, 0, 0.066, 0.05), (0.24, 0, 0, 0.074, 0.052), (0.335, 0, 0, 0.062, 0.046), (0.43, 0, 0, 0.088, 0.054), (0.5, 0, 0, 0.1, 0.052),
  (0.527, 0, 0, 0.05, 0.034)]
throat = [(0.52, 0, 0, 0.026, 0.026), (0.552, 0, 0.004, 0.026, 0.028)]
skull = [(0.545, 0, 0.012, 0.024, 0.026), (0.572, 0, 0.008, 0.038, 0.042), (0.61, 0, 0, 0.043, 0.048), (0.642, 0, -0.004, 0.034, 0.038), (0.655, 0, -0.004, 0.012, 0.014)]
beard = [(0.575, 0, 0.04, 0.034, 0.014), (0.535, 0, 0.054, 0.028, 0.016), (0.47, 0, 0.062, 0.006, 0.006)]
raised = [((-0.088, 0.495, 0), 0.03), ((-0.138, 0.605, 0.004), 0.024), ((-0.125, 0.735, 0.008), 0.017)]
bent = [((0.09, 0.495, 0), 0.03), ((0.155, 0.4, 0.01), 0.024), ((0.075, 0.345, 0.05), 0.019)]
sphere, held, footPlate = ((-0.12, 0.868, 0.008), 0.132), 0.3, (0.115, 0.095, 0.035)


def statue(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """He looks where his holder looks, a little turned out; once he glows it is his sphere that shines."""
  ahead = scene.faces if abs(scene.faces @ along) < 0.9 else high
  ahead = unit(ahead - along * (ahead @ along))
  left = numpy.cross(along, ahead)
  rows, foot = numpy.array([left, along, ahead]) * size, start - along * held * size
  shines = scene.shining[number]
  stone = rgbStone(thing.colour or plain["statue"][0], shines)
  shades = [scene.colour(stone * share) for share in (1, 0.93, 0.86)]

  def cuts(told, shade, sides=10, folds=0.0):
    around = 2 * math.pi * (numpy.arange(sides) + 0.5) / sides
    # Every other corner lies further in, which makes the folds of the robe.
    corners = numpy.where(numpy.arange(sides) % 2, 1 - folds, 1)
    rings = [foot + numpy.column_stack([x + numpy.cos(around) * wide * corners, numpy.full(sides, up), z + numpy.sin(around) * deep * corners]) @ rows for up, x, z, wide, deep in told]
    for one, two in zip(rings, rings[1:]):
      for index in range(sides):
        after = (index + 1) % sides
        scene.face([one[index], one[after], two[after], two[index]], shade)
    scene.face(rings[-1], shade)
    scene.face(rings[0], shade)
  half = numpy.array(footPlate)
  box(scene, foot + numpy.array([0, half[2] / 2, 0]) @ rows, numpy.diag([half[0], half[2] / 2, half[1]]) @ rows, shades[2])
  cuts(robe, shades[0], 16, 0.2)
  cuts(throat, shades[1], 6)
  cuts(skull, shades[0], 8)
  cuts(beard, shades[2], 6)
  for limb in (raised, bent):
    for (one, first), (two, last) in zip(limb, limb[1:]):
      scene.ball(foot + (numpy.array(one) + (numpy.array(two) - one) * steps(0, 1, 14)) @ rows, numpy.linspace(first, last, 14) * size, shades[1])
  spot, reach = foot + numpy.array(sphere[0]) @ rows, sphere[1] * size
  scene.ball(spot, reach, scene.colour("#ffffff" if shines else "#a9d4e8", shines))
  if shines:
    scene.lights.append((spot, reach * 4.5 * (1 + 0.04 * math.sin(frame * 1.3)), scene.colours[number] * 0 + 1, 0.6))
  else:
    scene.ball(spot + (along * 0.55 - scene.eye.matrix[2] * 0.75 - scene.eye.matrix[0] * 0.35) * reach, reach * 0.24, scene.colour("#f4fcff", False, False))


def rgbStone(colour, shines):
  """Its own light makes the stone paler."""
  held = numpy.array([int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5)], numpy.float32)
  return held + (1 - held) * 0.35 if shines else held


def leaf(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """A pointed oval, bent along its vein and curled at its sides, with a stalk; it tumbles, and is a mere line when it shows its edge."""
  spin, roll = frame * 0.13, 0.7 * math.sin(frame * 0.09)
  length = aside * math.cos(spin) + high * math.sin(spin)
  length = unit(length + along * roll)
  wide = unit(numpy.cross(length, along * math.cos(spin * 0.8) + high * math.sin(spin * 0.8) + (0.01, 0.02, 0)))
  out = numpy.cross(length, wide)
  t = numpy.linspace(-1, 1, 13)
  half = 0.44 * (1 - t ** 2) ** 0.75 * (1 - 0.3 * t)
  middle = start + (length * t[:, None] + out * (0.32 * t ** 2 - 0.1)[:, None]) * size
  dark = scene.colour(scene.colours[number] * 0.68, False, True)
  for side, shade in ((1, number), (-1, dark)):
    rim = middle + (wide * (side * half)[:, None] + out * (half ** 2 * 0.9)[:, None]) * size
    for index in range(12):
      scene.face([middle[index], middle[index + 1], rim[index + 1], rim[index]], shade)
  vein = scene.colour(scene.colours[number] * 0.35, False, False)
  scene.ball(middle + out * size * 0.012, size * 0.016, vein)
  scene.ball(middle[0] - (length * steps(0, 0.55, 14) + out * steps(0, 0.55, 14) ** 2 * 0.5) * size, size * 0.03, vein)


def ball(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """One that shines is a small hard core in a soft light."""
  size = (thing.thick or size) * grown
  if not scene.shining[number]:
    scene.ball(start, size, number)
    return
  scene.ball(start, size * 0.32, number)
  scene.lights.append((start, size * 1.9 * (1 + 0.05 * math.sin(frame * 1.3)), scene.colours[number], 0.75))


def light(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  scene.lights.append((start, (thing.thick or size) * grown, scene.colours[number], 1.0))


def cloudsPass(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  chance, spot, rows = numpy.random.default_rng(3), scene.eye.position, scene.eye.matrix
  shades = [scene.colour(scene.colours[number], False, False), scene.colour(scene.colours[number] * 0.72, False, False), scene.colour(scene.colours[number] * 1.2, False, False)]
  for scrap in range(16):
    comes = (frame / chance.uniform(16, 30) + chance.uniform()) % 1
    away = 70 * (1 - comes) ** 1.6 + 0.5
    angle, off, wide = chance.uniform(0, 2 * math.pi), chance.uniform(1.6, 6) * size, chance.uniform(2, 6) * size
    middle = spot + rows[2] * away + rows[0] * math.cos(angle) * off * 1.6 + rows[1] * math.sin(angle) * off
    torn = [(-1, 0), (-0.4, 0.22), (0.3, 0.14), (1, 0.05), (0.5, -0.16), (-0.3, -0.22)]
    scene.face([middle + rows[0] * x * wide + rows[1] * (y + 0.1 * x) * wide for x, y in torn], shades[scrap % 3])


def block(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  half = numpy.array([thing.thick or size, size, thing.thick or size]) / 2 * (1, grown, 1)
  box(scene, start + (0, half[1], 0), numpy.diag(half), number)


def pillar(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  column(scene, start, size * grown, thing.thick or 1.2, thing.thick or 1.2, 12, number)


shapes = {"ribbon": streak, "beam": beam, "stream": stream, "ring": hoop, "light": light, "cloudsPass": cloudsPass, "cord": streak, "fire": fire, "sword": sword, "staff": staff, "rod": staff, "statue": statue, "leaf": leaf, "ball": ball,
  "box": block, "column": pillar}
