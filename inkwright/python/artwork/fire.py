"""Fire as it is drawn: tongues that shoot up, bend, are torn in two and go out, over a body that boils, in a few flat tones
with hard edges. A fire is a recipe; its drawings are worked out from it, twelve to the second, and repeat after a cycle."""
import functools
import math

import cv2
import numpy

from artwork.curves import DrawingError
from artwork.evaluation import Shape, evaluated, moved, upright
from landscapes.outlines import curvedThrough

perSecond, spots = 12, 20
mostPixels, enlarged = 2600, 1.5
# How tall and how broad each tone of a tongue is, of the whole of it, and how far in from the edge it begins in a body.
talls, wides, depths = (1, 0.72, 0.5, 0.32), (1, 0.66, 0.42, 0.24), (0, 0.2, 0.46, 0.7)


def smooth(first, last, value):
  share = min(1.0, max(0.0, (value - first) / (last - first)))
  return share * share * (3 - 2 * share)


@functools.lru_cache(maxsize=8)
def latticeOf(seed):
  return numpy.random.default_rng(seed).uniform(-1, 1, (32, 64, 64)).astype(numpy.float32)


def boiling(lattice, x, y, z):
  """A smooth wander between -1 and 1 over a plane that goes on in time."""
  i, j, k = numpy.floor(x).astype(int), numpy.floor(y).astype(int), math.floor(z)
  u, v, w = x - i, y - j, z - k
  u, v, w = u * u * (3 - 2 * u), v * v * (3 - 2 * v), w * w * (3 - 2 * w)

  def plane(layer):
    held = lambda right, below: lattice[layer % 32, (j + below) & 63, (i + right) & 63]
    return (held(0, 0) * (1 - u) + held(1, 0) * u) * (1 - v) + (held(0, 1) * (1 - u) + held(1, 1) * u) * v
  return plane(k) * (1 - w) + plane(k + 1) * w


def outlinesOf(library, fire, settings):
  if fire.of is not None:
    shapes = evaluated(library, fire.of, [], settings, 0.1).shapes()
    return [ring.reshape(-1, 2) for shape in shapes for ring in shape.rings]
  return [curvedThrough(text, True, True, fire.size / 40) for text in fire.shapes]


class Tongue:
  """One tongue: where and when it is born, how it is built and how it bends."""

  def __init__(self, random, fire, birth, foot):
    self.birth, self.foot = birth, foot
    kind = random.random()
    share = random.uniform(0.78, 1.08) if kind < 0.4 else random.uniform(0.45, 0.72) if kind < 0.78 else random.uniform(0.2, 0.38)
    self.tall, self.life = fire.size * share, 0.55 + 0.5 * share
    self.wide = self.tall * fire.broad * random.uniform(0.8, 1.25) + 0.05 * fire.size * (1 - share)
    self.lean, self.phase, self.way = random.uniform(-0.16, 0.16), random.uniform(0, 6.283), random.choice((-1, 1))
    self.speed, self.neck, self.sway = random.uniform(0.85, 1.35), random.uniform(0.42, 0.6), fire.sway * random.uniform(0.7, 1.3)

  def aside(self, share, age):
    """How far the middle of it lies beside its foot, of its height: a wave that runs up it."""
    return self.lean * share ** 1.6 + self.sway * self.way * share * math.sin(6.283 * (0.72 * share - self.speed * age) + self.phase)

  def pieces(self, age, tone, left):
    """[(heights, half the breadth at each, how far each has risen of itself)] of what there is of a tone: one tongue,
    then the torn off tip and the foot that sinks back."""
    now = age / self.life
    if not 0 < now < 1:
      return []
    grown = math.sin(min(1, now / 0.4) * math.pi / 2) ** 0.75 * (0.4 + 0.6 * left)
    high, tear = grown * talls[tone], smooth(0.4, 0.6, now)
    gone = max(0.0, (now - 0.56) / 0.44)
    if tone and gone > 1 - 0.22 * tone:
      return []

    def breadth(share):
      """share is of the whole height the tongue has now."""
      own = share / talls[tone]
      if own >= 1:
        return 0.0
      wave = 1 + 0.34 * math.sin(6.283 * (1.1 * share - 1.25 * self.speed * age) + self.phase) * share ** 0.5
      flare = 1 + 0.55 * max(0.0, 1 - share / 0.2) ** 2
      pinch = 1 - tear * math.exp(-((share - self.neck) / 0.13) ** 2)
      return (1 - own) ** 0.78 * wave * flare * pinch * wides[tone] * self.wide / 2 * grown ** 0.5
    if gone <= 0:
      shares = numpy.linspace(0, talls[tone], spots)
      return [(shares * grown, [breadth(share) for share in shares], 0.0)]
    made = []
    if gone < 0.72:
      # The foot sinks back into the fire and stays pointed.
      sunk, top = 1 - gone / 0.72, min(self.neck, high / grown)
      shares = numpy.linspace(0, top, spots)
      made.append((shares * grown * (0.25 + 0.75 * sunk), [breadth(share) * (1 - (share / top) ** 2.2) ** 0.8 * sunk ** 0.5 for share in shares], 0.0))
    if talls[tone] > self.neck:
      # The tip rises by itself and is eaten from below.
      low = self.neck + (1 - self.neck) * 0.55 * gone
      shares = numpy.linspace(low, 1, spots)
      way = (shares - low) / (1 - low)
      bulk = (1 - self.neck) ** 0.78 * wides[tone] * self.wide / 2 * (1 - gone ** 1.7) * 1.15
      made.append((shares * grown, (numpy.minimum(1, way / 0.3) ** 0.75 * (1 - way) ** 0.85 * bulk).tolist(), 0.75 * gone ** 1.1))
    return made


class Fire:
  """The drawings of one fire. where says where a place of it was so many seconds ago, so that what rose from it then trails
  behind it now."""

  def __init__(self, fire, outlines):
    self.fire, self.outlines, self.cycle = fire, outlines, fire.cycle / perSecond
    random = numpy.random.default_rng([fire.seed, 17])
    self.lattice, self.tongues = latticeOf(fire.seed), []
    self.up = numpy.array([math.cos(math.radians(fire.towards)), math.sin(math.radians(fire.towards))])
    self.side = numpy.array([-self.up[1], self.up[0]])
    if not outlines:
      return
    feet = self.feet()
    self.thick = self.thickness()
    across = feet @ self.side
    reach = max(float(across.max() - across.min()), fire.size * 0.2)
    count = max(3, round(fire.density * reach / (fire.size * fire.broad) * self.cycle * 1.55))
    order = numpy.argsort(across)
    for index in range(count):
      place = (index * 0.618034 + random.uniform(-0.04, 0.04)) % 1
      nearest = order[int(numpy.searchsorted(across[order], across.min() + place * reach).clip(0, len(order) - 1))]
      beside = numpy.flatnonzero(numpy.abs(across - across[nearest]) < fire.size * 0.04)
      # Of what lies over one another the upper edge has most of the tongues.
      heights = feet[beside] @ self.up
      foot = beside[heights.argmax()] if random.random() < 0.7 else random.choice(beside)
      self.tongues.append(Tongue(random, fire, (index + random.uniform(-0.3, 0.3)) / count * self.cycle, feet[foot]))

  def feet(self):
    """Where tongues may stand: the edges that look the way the fire goes."""
    found = []
    for outline in self.outlines:
      ring = numpy.concatenate([outline, outline[:1]])
      way = ring[1:] - ring[:-1]
      long = numpy.hypot(*way.T)
      turn = 1 if (ring[:-1, 0] * ring[1:, 1] - ring[1:, 0] * ring[:-1, 1]).sum() > 0 else -1
      outward = numpy.stack([way[:, 1], -way[:, 0]], axis=1) * turn / numpy.maximum(long, 1e-9)[:, None]
      for start, step, length, facing in zip(ring[:-1], way, long, outward @ self.up):
        if facing > 0.05 and length > 0:
          count = max(1, int(length / (self.fire.size * 0.02)))
          found.append(start + step * ((numpy.arange(count) + 0.5) / count)[:, None])
    if not found:
      raise DrawingError("nothing of what burns looks the way the fire goes")
    return numpy.concatenate(found)

  def thickness(self):
    low, high = (numpy.concatenate(self.outlines).min(0), numpy.concatenate(self.outlines).max(0))
    scale = 600 / float((high - low).max())
    mask = numpy.zeros(numpy.ceil((high - low) * scale + 4).astype(int)[::-1], numpy.uint8)
    cv2.fillPoly(mask, [numpy.round((outline - low) * scale + 2).astype(numpy.int32) for outline in self.outlines], 1)
    return float(cv2.distanceTransform(mask, cv2.DIST_L2, 5).max()) / scale

  def drawing(self, number, left, where, resolution):
    """[(tone, rings)] of one drawing; left is how much of the fire there is, 0 to 1, resolution the pixels to a unit it is
    worked out at."""
    if left <= 0:
      return []
    fire = self.fire
    now = number % fire.cycle / perSecond
    tones = range(len(fire.tones))
    shapes = [[] for _ in tones]
    for tongue in self.tongues:
      for turn in range(math.ceil(tongue.life / self.cycle) + 1):
        for tone in tones:
          for piece in tongue.pieces((now - tongue.birth) % self.cycle + turn * self.cycle, tone, left):
            shapes[tone].append(self.placed(tongue, piece, (now - tongue.birth) % self.cycle + turn * self.cycle, where))
    if fire.flame is not None:
      for tone in tones:
        shapes[tone].append(self.flame(now, tone, left, where))
    body = [moved(where(0), outline) for outline in self.outlines]
    every = numpy.concatenate([shape for tone in shapes for shape in tone] + body)
    room = fire.size * 0.12
    low, high = every.min(0) - room, every.max(0) + room
    scale = min(resolution * enlarged, mostPixels / float((high - low).max()))
    size = numpy.ceil((high - low) * scale).astype(int)
    masks = self.bodies(body, low, scale, size, now, left) if body else [numpy.zeros(size[::-1], numpy.uint8) for _ in tones]
    made = []
    for tone in tones:
      for shape in shapes[tone]:
        cv2.fillPoly(masks[tone], [numpy.round((shape - low) * scale * 16).astype(numpy.int32)], 255, cv2.LINE_AA, 4)
      made.append((tone, [ring / scale + low for ring in ringsOf(masks[tone], fire.size * scale)]))
    return [(tone, rings) for tone, rings in made if rings]

  def placed(self, tongue, piece, age, where):
    heights, halves, risen = piece
    middles = []
    for height in heights:
      ahead = (height + risen) * tongue.tall
      foot = moved(where(-ahead / (self.fire.rise * self.fire.size)), tongue.foot)
      middles.append(foot + self.up * (ahead - 0.03 * self.fire.size) + self.side * tongue.aside(height + risen * 0.6, age) * tongue.tall)
    return outlineAbout(numpy.array(middles), numpy.array(halves))

  def flame(self, now, tone, left, where):
    """One narrow flame on a wick: its belly low, waves running up it, its tip never still."""
    flame, turns = self.fire.flame, lambda often: max(1, round(often * self.cycle)) / self.cycle
    waves = lambda often, phase=0.0: math.sin(6.283 * turns(often) * now + phase)
    tall = flame.height * left * (1 + 0.05 * waves(0.9, 1) + 0.035 * waves(2.3)) * (1, 0.8, 0.6, 0.36)[tone]
    wide = flame.width * left ** 0.6 * (1 - 0.05 * waves(0.9, 1)) * (1, 0.7, 0.48, 0.27)[tone]
    lift = flame.width * (0, 0.1, 0.18, 0.26)[tone] * left
    middles, halves = [], []
    for share in numpy.linspace(0, 1, 34):
      own = share * (1, 0.8, 0.6, 0.36)[tone]
      sway = own ** 1.7 * flame.height * (0.055 * math.sin(6.283 * (0.55 * own - turns(0.9) * now)) + 0.03 * math.sin(6.283 * (1.15 * own
        - turns(1.9) * now) + 1.1)) * (1.5 - 0.5 * left)
      ahead = lift + share * max(tall - lift, tall * 0.4)
      foot = moved(where(-ahead / (self.fire.rise * self.fire.size)), numpy.array(flame.at))
      middles.append(foot + self.up * ahead + self.side * sway)
      halves.append(wide / 2 * (share + 0.004) ** 0.46 * (1 - share) ** 1.12 / 0.468 * (1 + 0.12 * own * math.sin(6.283 * (1.2 * own
        - turns(1.6) * now) + 0.6)))
    return outlineAbout(numpy.array(middles), numpy.array(halves))

  def bodies(self, body, low, scale, size, now, left):
    """The burning thing itself, a mask for each tone: each begins further in than the one before, by an edge that boils
    upwards."""
    fire = self.fire
    solid = numpy.zeros(size[::-1], numpy.uint8)
    cv2.fillPoly(solid, [numpy.round((outline - low) * scale * 16).astype(numpy.int32) for outline in body], 1, cv2.LINE_8, 4)
    depth = (cv2.distanceTransform(solid, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - solid, cv2.DIST_L2, 5)) / scale
    rows, columns = numpy.mgrid[:size[1], :size[0]].astype(numpy.float32)
    across = (columns / scale + low[0]) * self.side[0] + (rows / scale + low[1]) * self.side[1]
    ahead = (columns / scale + low[0]) * self.up[0] + (rows / scale + low[1]) * self.up[1]
    rough = min(self.thick * 0.55, fire.size * 0.09)
    spread, risen = max(rough * 2.6, fire.size * 0.05), fire.rise * fire.size * 0.55

    def boil(time):
      return boiling(self.lattice, across / spread, (ahead - risen * time) / (spread * 1.7), time * 2.4) + 0.5 * boiling(self.lattice,
        across / spread * 2.3 + 9, (ahead - risen * 1.4 * time) / (spread * 0.9), time * 3.1 + 7)
    # One cycle passes over into the next, so that its last drawing goes on to its first.
    share = now / self.cycle
    field = (boil(now) * (1 - share) + boil(now - self.cycle) * share) / math.hypot(share, 1 - share)
    gone = (1 - left) * (self.thick + 2.2 * rough)
    return [((depth + field * rough * (0.55 if tone == 0 else 0.8) > self.thick * depths[tone] - (0.35 * rough if tone == 0 else 0) + gone)
      * numpy.uint8(255)) for tone in range(len(fire.tones))]


def outlineAbout(middles, halves):
  """A closed line about a bent middle line, so far on both sides of it."""
  way = numpy.gradient(middles, axis=0)
  way /= numpy.maximum(numpy.hypot(*way.T), 1e-9)[:, None]
  aside = numpy.stack([-way[:, 1], way[:, 0]], axis=1) * halves[:, None]
  return numpy.concatenate([middles - aside, (middles + aside)[::-1]])


def ringsOf(mask, size):
  """The outlines of a tone, all its shapes run together as wet paint does: hollows between tongues round, their tips sharp."""
  reach = max(1, round(size * 0.016))
  room = reach + 2
  mask = cv2.morphologyEx(cv2.copyMakeBorder(mask, room, room, room, room, cv2.BORDER_CONSTANT), cv2.MORPH_CLOSE,
    cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1)))
  solid = (cv2.GaussianBlur(mask, (0, 0), 1.3) > 110).astype(numpy.uint8)
  found, _ = cv2.findContours(solid, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
  made, least = [], max(6.0, (size * 0.012) ** 2)
  for contour in found:
    if cv2.contourArea(contour) < least:
      continue
    line = contour[:, 0].astype(float) - room + 0.5
    line = sum(weight * numpy.roll(line, turn, axis=0) for turn, weight in zip(range(-3, 4), (1, 2, 3, 4, 3, 2, 1))) / 16
    made.append(cv2.approxPolyDP(line.astype(numpy.float32)[:, None], 0.35, True)[:, 0].astype(float))
  return [ring for ring in made if len(ring) > 2]


@functools.lru_cache(maxsize=32)
def fireOf(content, outlines):
  from artwork import models
  return Fire(models.Fire.model_validate_json(content), [numpy.array(outline) for outline in outlines])


def fireShapes(library, name, settings, number, left, where, tolerance, mark):
  """A drawing of a fire as shapes to paint, the outermost tone first."""
  fire = library.fire(name)
  outlines = tuple(tuple(map(tuple, outline.round(4))) for outline in outlinesOf(library, fire, settings))
  burning = fireOf(fire.model_dump_json(), outlines)
  return [Shape(f"{mark}{fire.tones[tone]}", "fill", fire.tones[tone], rings, [], [], 1.0, 0.0, upright) for tone, rings in
    burning.drawing(number, left, where, 0.05 / tolerance)]
