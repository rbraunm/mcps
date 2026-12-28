"""What a place has too much of to be said face by face: clouds in torn streaks, jagged peaks, blades of grass, the joints of stones and cracks. Each is
said in a few numbers and grows from its seed, always the same."""
import math
from typing import Annotated, Literal

import numpy
from pydantic import Field

from artwork.models import Finite, NotNegative, Share, Size, Strict
from people.model import Pair, Triple

dome = 19000


class Clouds(Strict):
  """Streaks on the sky with torn ends. band: from how many degrees above the horizon to how many, around: from which way to which, 0 straight away and 90 to the
  right; long and high: of one, in degrees; slant: how it rises to the right; torn: how ragged; lit: the colour of the side the light is on, below or above; centre: a
  way and a height round which they wheel, the band then being counted from the horizon of that point; level: not on
  the sky but lying flat at this height, as one sees clouds from a mountain, the band then being how far away and long and high in heads."""
  colour: str
  lit: str | None = None
  side: Literal["below", "above"] = "below"
  count: Annotated[int, Field(ge=1, le=400)]
  band: Pair = (5, 60)
  around: Pair = (-180, 180)
  long: Size = 30
  high: Size = 5
  slant: Finite = 0
  torn: Share = 0.6
  centre: Pair | None = None
  level: Finite | None = None
  seed: int = 1


class Peaks(Strict):
  """Jagged mountains in a ring between two ways, from near to far away: at how far off, how high, and how wide
  against that; their lit and dark side, and snow on both above a share of
  the height."""
  colours: tuple[str, str]
  snow: tuple[str, str] | None = None
  snowFrom: Share = 0.5
  count: Annotated[int, Field(ge=1, le=200)]
  around: Pair = (-180, 180)
  away: Pair = (300, 900)
  high: Pair = (60, 160)
  wide: Pair = (0.9, 1.5)
  foot: Finite = 0
  light: Finite = 90
  seed: int = 1


class Blades(Strict):
  """Grass on a level: within a rectangle left, near, right, far; how high, how far it leans to the right."""
  colours: Annotated[list[str], Field(min_length=1)]
  count: Annotated[int, Field(ge=1, le=6000)]
  within: tuple[Finite, Finite, Finite, Finite]
  level: Finite = 0
  high: Pair = (0.5, 1.5)
  wide: Size = 0.05
  leans: Finite = 0.6
  seed: int = 1


class Courses(Strict):
  """Stones laid in rows on a wall or a floor, told by its corner and its two sides: their joints as thin lines, some of them left out, and here and there a stone in another
  colour. broken: how many joints run on as cracks."""
  joint: str
  stones: list[str] = []
  corner: Triple
  sides: tuple[Triple, Triple]
  stone: Pair = (2.4, 1.2)
  thick: Size = 0.05
  gaps: Share = 0.25
  some: Share = 0.2
  broken: Share = 0.1
  seed: int = 1


class Cracks(Strict):
  """Cracks that run and branch over a level within a rectangle left, near, right, far."""
  colour: str
  count: Annotated[int, Field(ge=1, le=400)]
  within: tuple[Finite, Finite, Finite, Finite]
  level: Finite = 0
  long: Pair = (3, 9)
  thick: Size = 0.12
  seed: int = 1


class Shades(Strict):
  """A dark that lies along one edge of a wall or a floor, told as Courses tells it, and ends in points: how far it reaches across it."""
  colour: str
  corner: Triple
  sides: tuple[Triple, Triple]
  edge: Literal["left", "right", "top", "bottom"] = "top"
  reach: Share = 0.4
  points: Annotated[int, Field(ge=2, le=200)] = 12
  seed: int = 1


class Fires(Strict):
  """A living fire that stands in a place: where, how broad what burns is and how high its tongues go; wick: one narrow flame, as on a candle; its colours from the rim to
  the heart; leans: degrees to the right."""
  at: Triple
  thick: Size = 1
  high: Size = 2
  wick: bool = False
  colours: Annotated[list[str], Field(min_length=2, max_length=4)] | None = None
  leans: Finite = 0
  seed: int = 0


def strip(first, second):
  """Two lines of as many points joined to triangles."""
  return numpy.concatenate([numpy.stack([first[:-1], first[1:], second[1:]], 1), numpy.stack([first[:-1], second[1:], second[:-1]], 1)])


def cloudsOf(clouds):
  chance, made = numpy.random.default_rng(clouds.seed), []
  way = lambda around, above: numpy.array([math.sin(math.radians(around)) * math.cos(math.radians(above)), math.sin(math.radians(above)), math.cos(math.radians(around)) * math.cos(math.radians(above))])
  middle = None if clouds.centre is None else way(*clouds.centre)
  for number in range(clouds.count):
    above = chance.uniform(*clouds.band)
    around = chance.uniform(*clouds.around)
    if clouds.level is not None:
      turn = math.radians(around)
      spot, along, high = numpy.array([math.sin(turn) * above, clouds.level, math.cos(turn) * above]), numpy.array([math.cos(turn), 0, -math.sin(turn)]), numpy.array([math.sin(turn), 0, math.cos(turn)])
      size, slant = 1, clouds.slant
    elif middle is not None:
      # Round a centre the band is the distance from it.
      side = numpy.cross(middle, (0, 0, 1.0) if abs(middle[1]) > 0.9 else (0, 1.0, 0))
      side /= numpy.linalg.norm(side)
      off = math.radians(90 - above)
      spin = math.radians(around)
      spot = middle * math.cos(off) + (side * math.cos(spin) + numpy.cross(middle, side) * math.sin(spin)) * math.sin(off)
      along = numpy.cross(middle, spot)
      size, slant = 0.45 + 0.55 * math.sin(off), clouds.slant
    else:
      spot = way(around, above)
      along = numpy.array([math.cos(math.radians(around)), 0, -math.sin(math.radians(around))])
      # Those near the horizon are far away, and lie flatter.
      size, slant = 0.35 + 0.65 * min(1, max(above, 0) / 45), clouds.slant * min(1, (max(above, 0) + 8) / 30)
    if clouds.level is None:
      along = along / numpy.linalg.norm(along)
      high = numpy.cross(spot, along)
      high = high if high[1] >= 0 or middle is not None else -high
    turn = math.radians(slant + chance.normal(0, 4))
    along, high = along * math.cos(turn) + high * math.sin(turn), high * math.cos(turn) - along * math.sin(turn)
    long, tall = ((told if clouds.level is not None else math.radians(told)) * size * chance.uniform(0.6, 1.3) for told in (clouds.long, clouds.high))
    # A bundle of pointed strands, long ones in the middle and short ones beside them, whose ends make the torn edge.
    strands = round(4 + 9 * clouds.torn)
    for strand, v in enumerate(numpy.sort(chance.normal(0, 0.34, strands).clip(-0.8, 0.8))):
      reach = long * (1 - 0.75 * abs(v)) * chance.uniform(0.45, 1)
      u, thick = chance.normal(0, 0.16) * long, tall * chance.uniform(0.75, 1.5) / strands * 1.5
      x = numpy.linspace(-0.5, 0.5, 9)
      room = (1 - (2 * numpy.abs(x)) ** 1.6) * thick
      bend = math.radians(chance.normal(0, 3)) * x * reach + thick * chance.normal(0, 0.25, 9)
      radius = dome - number * 40 - strand * 3
      points = lambda up: spot + along * (u + x * reach)[:, None] + high * (v * tall + bend + up)[:, None]
      onDome = lambda held: held + (0, strand * 0.02, 0) if clouds.level is not None else held / numpy.linalg.norm(held, axis=1)[:, None] * radius
      isLit = clouds.lit and (strand < strands * 0.3 if clouds.side == "below" else strand > strands * 0.7)
      made.append((clouds.lit if isLit else clouds.colour, strip(onDome(points(room)), onDome(points(-room * 0.8)))))
  return made


def peaksOf(peaks):
  chance, made = numpy.random.default_rng(peaks.seed), []
  for index in range(peaks.count):
    around = math.radians(peaks.around[0] + (peaks.around[1] - peaks.around[0]) * (index + chance.uniform(0.2, 0.8)) / peaks.count)
    away, tall = chance.uniform(*peaks.away), chance.uniform(*peaks.high)
    spot = numpy.array([math.sin(around) * away, peaks.foot, math.cos(around) * away])
    wide, spurs = tall * chance.uniform(*peaks.wide), 15
    ways = numpy.linspace(0, 2 * math.pi, spurs, endpoint=False) + chance.uniform(0, 1)
    # Ridges run down from the top, broken on their way, and hollows lie between them.
    levels = numpy.array([1, 0.88, 0.74, 0.6, 0.44, 0.26, 0])
    lines = []
    for spur, turn in enumerate(ways):
      out = (1 - levels) ** 0.85 * wide * (1 if spur % 2 else 0.68) * chance.uniform(0.8, 1.2, 7)
      turns = turn + numpy.concatenate([[0], chance.normal(0, 0.11, 6)])
      ups = levels * tall + numpy.concatenate([[0], chance.normal(0, 0.03, 5), [0]]) * tall
      lines.append(spot + numpy.column_stack([numpy.sin(turns) * out, ups, numpy.cos(turns) * out]))
    toLight = numpy.array([math.sin(math.radians(peaks.light)), 0.45, math.cos(math.radians(peaks.light))])
    for one, two in zip(lines, [*lines[1:], lines[0]]):
      for triangle in strip(one, two):
        across = numpy.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
        if not across.any():
          continue
        across = across * (1 if across @ (triangle.mean(0) - spot - (0, tall * 0.3, 0)) > 0 else -1) / numpy.linalg.norm(across)
        dark = int(across @ toLight < 0.12)
        up = (triangle.mean(0)[1] - peaks.foot) / tall
        colours = peaks.snow if peaks.snow and up > peaks.snowFrom + chance.normal(0, 0.14) else peaks.colours
        made.append((colours[dark], triangle[None]))
  return made


def bladesOf(blades):
  chance = numpy.random.default_rng(blades.seed)
  left, near, right, far = blades.within
  roots = numpy.column_stack([chance.uniform(left, right, blades.count), numpy.full(blades.count, blades.level), near + (far - near) * chance.uniform(0, 1, blades.count) ** 1.5])
  tall = chance.uniform(*blades.high, blades.count)
  lean = tall * blades.leans * chance.uniform(0.5, 1.4, blades.count)
  middle = roots + numpy.column_stack([lean * 0.35, tall * 0.62, chance.normal(0, 0.1, blades.count)])
  tip = roots + numpy.column_stack([lean, tall * 0.92, chance.normal(0, 0.15, blades.count)])
  half = numpy.array([blades.wide / 2, 0, 0])
  shades = chance.integers(0, len(blades.colours), blades.count)
  corners = numpy.concatenate([numpy.stack([roots - half, roots + half, middle + half * 0.7], 1), numpy.stack([roots - half, middle + half * 0.7, middle - half * 0.7], 1),
    numpy.stack([middle - half * 0.7, middle + half * 0.7, tip], 1)])
  return [(colour, corners[numpy.tile(shades == index, 3)]) for index, colour in enumerate(blades.colours) if (shades == index).any()]


def quad(corner, one, two):
  return numpy.array([[corner, corner + one, corner + one + two], [corner, corner + one + two, corner + two]])


def coursesOf(courses):
  chance, made = numpy.random.default_rng(courses.seed), []
  corner, (along, up) = numpy.array(courses.corner, float), (numpy.array(side, float) for side in courses.sides)
  long, tall = numpy.linalg.norm(along), numpy.linalg.norm(up)
  along, up = along / long, up / tall
  rows, thick = max(1, round(tall / courses.stone[1])), courses.thick
  # A little before the wall they lie on, on both sides of it.
  off = numpy.cross(along, up) * 0.02
  put = lambda colour, x, y, wide, high, much=1: made.extend((colour, quad(corner + along * x + up * y + off * side * much, along * wide, up * high)) for side in (1, -1))
  for row in range(rows):
    y, high = row * tall / rows, tall / rows
    x = -chance.uniform(0, courses.stone[0])
    while x < long:
      wide = courses.stone[0] * chance.uniform(0.65, 1.45)
      left, right = max(x, 0), min(x + wide, long)
      if courses.stones and right > left and chance.random() < courses.some:
        put(courses.stones[chance.integers(len(courses.stones))], left, y, right - left, high)
      if 0 < x + wide < long and chance.random() > courses.gaps:
        # Joints are not alike: some end early, some lean.
        put(courses.joint, x + wide, y + high * chance.uniform(0, 0.15), thick * chance.uniform(0.6, 1.5), high * chance.uniform(0.6, 1), 2)
        if chance.random() < courses.broken:
          run = numpy.array([[x + wide, y + high]])
          for _ in range(4):
            run = numpy.vstack([run, run[-1] + (chance.normal(0, high * 0.5), high * chance.uniform(0.3, 0.7))])
          line = corner + along * run[:, :1].clip(0, long) + up * run[:, 1:].clip(0, tall)
          breadth = along * thick * numpy.linspace(1.2, 0.2, 5)[:, None]
          made.extend((courses.joint, strip(line + off * side * 2, line + breadth + off * side * 2)) for side in (1, -1))
      x += wide
    if row:
      x = 0.0
      while x < long:
        run = courses.stone[0] * chance.uniform(1, 4)
        if chance.random() > courses.gaps * 0.6:
          put(courses.joint, x, y, min(run, long - x), thick * chance.uniform(0.6, 1.4), 2)
        x += run
  return made


def cracksOf(cracks):
  chance, made = numpy.random.default_rng(cracks.seed), []
  left, near, right, far = cracks.within

  def run(spot, turn, long, thick, depth):
    count = max(4, int(long / (cracks.long[0] * 0.22)))
    turns = turn + numpy.cumsum(chance.normal(0, 0.42, count)) * 0.55
    line = numpy.vstack([spot, spot + numpy.cumsum(numpy.column_stack([numpy.sin(turns), numpy.cos(turns)]) * long / count, axis=0)])
    half = numpy.linspace(1, 0.1, count + 1) * thick / 2 * chance.uniform(0.6, 1.4, count + 1)
    across = numpy.column_stack([numpy.cos(numpy.append(turns, turns[-1])), -numpy.sin(numpy.append(turns, turns[-1]))]) * half[:, None]
    flat = lambda points: numpy.column_stack([points[:, 0], numpy.full(len(points), cracks.level + 0.02), points[:, 1]])
    made.append((cracks.colour, strip(flat(line - across), flat(line + across))))
    if depth:
      for at in chance.integers(1, count, 2):
        run(line[at], turns[at - 1] + chance.choice([-1, 1]) * chance.uniform(0.5, 1.1), long * 0.45, thick * 0.6, depth - 1)
  for _ in range(cracks.count):
    run(numpy.array([chance.uniform(left, right), chance.uniform(near, far)]), chance.uniform(0, 2 * math.pi), chance.uniform(*cracks.long), cracks.thick, 1)
  return made


def shadesOf(shades):
  chance = numpy.random.default_rng(shades.seed)
  corner, along, up = (numpy.array(told, float) for told in (shades.corner, *shades.sides))
  if shades.edge in ("top", "right"):
    corner = corner + (up if shades.edge == "top" else along)
  run, across = (along, up) if shades.edge in ("top", "bottom") else (up, along)
  across = -across if shades.edge in ("top", "right") else across
  count = shades.points * 2 + 1
  shares = numpy.linspace(0, 1, count)
  # Long points and short ones, and the places between them, hang on a slow swing.
  swing = 0.62 + 0.38 * numpy.sin(shares * chance.uniform(4, 9) + chance.uniform(0, 6))
  far = shades.reach * swing * numpy.where(numpy.arange(count) % 2, chance.uniform(0.75, 1.25, count), chance.uniform(0.25, 0.6, count))
  drift = numpy.where(numpy.arange(count) % 2, chance.normal(0, 0.35, count) / count, 0)
  off = numpy.cross(along, up)
  off = off / numpy.linalg.norm(off) * 0.03
  edge, rim = corner + run * shares[:, None], corner + run * (shares + drift).clip(0, 1)[:, None] + across * far.clip(0, 1)[:, None]
  return [(shades.colour, strip(edge + off * side, rim + off * side)) for side in (1, -1)]


kinds = {"clouds": cloudsOf, "peaks": peaksOf, "blades": bladesOf, "courses": coursesOf, "cracks": cracksOf, "shades": shadesOf}


def grown(part):
  """What grows in a part of a place: (colour, its kind, triangles)."""
  told = {}
  for kind, work in kinds.items():
    for each in getattr(part, kind):
      isFar = kind == "clouds" and each.level is None
      for colour, corners in work(each):
        told.setdefault((colour, "sky" if isFar else kind), []).append(corners)
  return [(colour, kind, numpy.concatenate(held)) for (colour, kind), held in told.items()]
