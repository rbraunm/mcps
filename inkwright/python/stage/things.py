"""The things of a stage as simple shapes."""
import math

import numpy

from artwork.curves import DrawingError
from people.solving import unit

# Of what colour each is, whether it shines, and how large.
plain = {"ribbon": ("#fff3c4", True, 0.5), "rod": ("#8a7a60", False, 3), "beam": ("#ffffff", True, 0.6), "stream": ("#fff4d0", True, 8), "ring": ("#c9c4dc", False, 30), "light": ("#ffffff", True, 6),
  "cloudsPass": ("#8a84b4", False, 1), "cord": ("#0c0a10", False, 0.12), "flame": ("#ffb13d", True, 1.6),
  "sword": ("#c9d3dc", False, 4.2), "staff": ("#1a1518", False, 8.5), "statue": ("#8f969e", False, 1.1),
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
  glows = glows if thing.glows is None else thing.glows
  number, size = scene.colour(thing.colour or colour, glows, not glows), thing.length or thing.size or usual
  start, end = placeOf(thing, played, spots, frame), None if thing.to is None else played.spot(thing.to, spots)
  if thing.along is not None:
    along = unit(numpy.array(thing.along, float))
  else:
    along = unit(played.handsWay(thing.at, spots)) if isinstance(thing.at, str) and "Hand" in thing.at else upward
  if end is not None and numpy.linalg.norm(end - start) > 1e-6:
    along = unit(end - start)
  aside = unit(numpy.cross(along, (0.13, 0.31, 1.0)))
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
  """Straight, and as thick as it is said where it begins and where it arrives; it beats a little. Out of a hand it comes as a point, so that it
  hides nobody."""
  end = start + (start + along * size * 10 if end is None else end) * grown - start * grown
  thick = (thing.thick or plain["beam"][2]) * (1 + 0.06 * math.sin(frame * 1.7))
  arrives = thick + ((thing.ends or thick) - thick) * grown
  around = 2 * math.pi * numpy.arange(13)[:, None] / 12
  ring = aside * numpy.cos(around) + high * numpy.sin(around)
  if isinstance(thing.at, str):
    point, start = start + along * 0.3, start + along * (0.3 + thick * 3)
    for index in range(12):
      scene.face([point, start + ring[index] * thick, start + ring[index + 1] * thick], number)
  for index in range(12):
    scene.face([start + ring[index] * thick, start + ring[index + 1] * thick, end + ring[index + 1] * arrives, end + ring[index] * arrives], number)
  scene.face(end + ring[:-1] * arrives, number)
  scene.face(start + ring[:-1] * thick, number)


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


def flame(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  core = scene.colour("#fff2b8", True, False)
  for tongue in range(7):
    beat = 0.5 + 0.5 * math.sin(frame * 0.9 + tongue * 2.4)
    foot = start + (aside * math.sin(tongue * 2.2) + high * math.cos(tongue * 1.7)) * size * 0.16
    tall = size * grown * (0.5 + 0.5 * beat) * (1.35 if tongue == 0 else 1)
    for place in numpy.linspace(0, 1, 7):
      lean = aside * math.sin(frame * 0.5 + tongue + place * 3) * size * 0.1 * place
      scene.ball(foot + along * tall * place + lean, size * 0.17 * grown * (1 - place * 0.85), core if tongue < 2 and place < 0.5 else number)


def staff(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  scene.ball(start + along * steps(-0.4, 0.6, 60) * size, thing.thick or 0.11, number)


def sword(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  dark, thick, tip = scene.colour("#2c2420"), thing.thick or 0.15, start + along * size * grown
  wide, deep = aside * thick, high * thick * 0.3
  for one, two in ((wide, deep), (deep, -wide), (-wide, -deep), (-deep, wide)):
    foot, neck = start + along * 0.3, tip - along * 0.4
    scene.face([foot + one, foot + two, neck + two * 0.8, neck + one * 0.8], number)
    scene.face([neck + one * 0.8, neck + two * 0.8, tip], number)
  scene.ball(start + along * steps(-0.55, 0.3, 10), 0.09, dark)
  scene.ball(start + along * 0.3 + aside * steps(-0.45, 0.45, 10), 0.08, dark)


def statue(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  """A small man of stone who holds up a sphere, which shines when he does."""
  stone, unitOf = scene.colour(thing.colour or plain["statue"][0]), size / 5
  foot = start - along * size * 0.4
  scene.ball(foot + along * steps(0, 3.2, 16) * unitOf, numpy.linspace(0.85, 0.6, 16) * unitOf, stone)
  scene.ball(foot + along * 3.9 * unitOf, 0.55 * unitOf, stone)
  scene.ball(foot + (along * steps(3, 5.2, 9) + aside * 0.8) * unitOf, 0.28 * unitOf, stone)
  scene.ball(foot + (along * 5.9 + aside * 0.5) * unitOf, 0.85 * unitOf, scene.colour("#ffffff" if thing.glows else "#b7d3e0", bool(thing.glows), not thing.glows))


def leaf(scene, thing, frame, number, size, start, end, along, aside, high, grown):
  spin = frame * 0.16
  first, second = aside * math.cos(spin) + high * math.sin(spin), along * math.cos(spin * 0.7) + aside * math.sin(spin * 0.7) * 0.4
  scene.face([start + first * size, start + second * size * 0.36, start - first * size, start - second * size * 0.36], number)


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
  shades = [number, scene.colour(scene.colours[number] * 0.72, False, False), scene.colour(scene.colours[number] * 1.2, False, False)]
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


shapes = {"ribbon": streak, "beam": beam, "stream": stream, "ring": hoop, "light": light, "cloudsPass": cloudsPass, "cord": streak, "flame": flame, "sword": sword, "staff": staff, "rod": staff, "statue": statue, "leaf": leaf, "ball": ball,
  "box": block, "column": pillar}
