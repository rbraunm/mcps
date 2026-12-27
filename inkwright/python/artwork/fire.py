"""Fire as it is drawn: tongues that shoot up, bend, are torn in two and go out, over a body that boils, in a few flat tones
with hard edges. A fire is a recipe; its drawings are worked out from it, twelve to the second, and repeat after a cycle."""
import functools
import math

import cv2
import numba
import numpy

from artwork.curves import DrawingError
from artwork.evaluation import Shape, evaluated, moved, upright
from landscapes.outlines import curvedThrough

perSecond, spots, edgeStep = 12, 20, 0.02
mostPixels, enlarged = 2600, 1.5
# The kinds of tongues: how many of them there are, how tall of the fire's size, how broad against the fire's own.
kinds = ((0.4, 0.85, 1.25, 0.92), (0.32, 0.5, 0.78, 1.05), (0.28, 0.2, 0.36, 1.6))
crowd = 2.2
# Along what is slender so many tongues stand on a length as long as the fire is high, while nothing moves it.
calm = 2.4
# How many cuts there are in what trails from a slender thing, and how broad the broadest is, of its length.
cuts, cutWide = 6, 0.09
# At the broad end of a slender thing so much of its length bears no tongues, at its point two and a half times as much.
bare = 0.06
# How broad all that is laid round a slender thing is, of its own thickness: its edge is drawn clean.
rim = 0.32
# What is less broad to each side than this share of the fire's size keeps its shape clean, its tones laid round it.
thin = 0.1


def innerOf(tone, tones):
  """How tall and how broad a tone of a tongue is, of the whole of it, from the outermost tone to the heart."""
  way = tone / (tones - 1)
  return 1 - 0.74 * way ** 0.9, 1 - 0.8 * way ** 0.6


def smooth(first, last, value):
  share = min(1.0, max(0.0, (value - first) / (last - first)))
  return share * share * (3 - 2 * share)


@functools.lru_cache(maxsize=8)
def latticeOf(seed):
  return numpy.random.default_rng(seed).uniform(-1, 1, (32, 64, 64)).astype(numpy.float32)


@numba.njit(cache=True, nogil=True, parallel=True, fastmath=True)
def boiling(lattice, x, y, z):
  """A smooth wander between -1 and 1 over a plane that goes on in time."""
  made = numpy.empty(x.shape, numpy.float32)
  k = math.floor(z)
  w = z - k
  w = w * w * (3 - 2 * w)
  for row in numba.prange(x.shape[0]):
    for column in range(x.shape[1]):
      i, j = math.floor(x[row, column]), math.floor(y[row, column])
      u, v = x[row, column] - i, y[row, column] - j
      u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
      value = 0.0
      for layer in range(2):
        plane = lattice[(k + layer) % 32]
        upper = plane[j & 63, i & 63] * (1 - u) + plane[j & 63, (i + 1) & 63] * u
        lower = plane[(j + 1) & 63, i & 63] * (1 - u) + plane[(j + 1) & 63, (i + 1) & 63] * u
        value += (upper * (1 - v) + lower * v) * (w if layer else 1 - w)
      made[row, column] = value
  return made


def outlinesOf(library, fire, settings):
  if fire.of is not None:
    shapes = evaluated(library, fire.of, [], settings, 0.1).shapes()
    return [ring.reshape(-1, 2) for shape in shapes for ring in shape.rings]
  return [curvedThrough(text, True, True, fire.size / 40) for text in fire.shapes]


class Tongue:
  """One tongue: where and when it is born, how it is built and how it bends."""

  def __init__(self, random, fire, birth, foot, outward, thick, stands, clear):
    # One that does not stand comes up only where what burns is moved quickly.
    self.stands, self.clear = stands, clear
    self.birth, self.foot, self.outward, self.tones = birth, foot, outward, len(fire.tones)
    kind = kinds[int(numpy.searchsorted(numpy.cumsum([kind[0] for kind in kinds]), random.random()).clip(0, len(kinds) - 1))]
    share = random.uniform(kind[1], kind[2])
    if thick < thin * fire.size:
      # Unlike one another, most of them short, a few long; what a swing drags along is short.
      share = random.uniform(0.1, 0.26) if not stands and random.random() < 0.55 else random.uniform(0.3, 0.6) if not stands else random.uniform(*((0.12, 0.26), (0.3, 0.6), (0.75, 1.3))[random.choice(3, p=(0.45, 0.33, 0.22))])
    self.tall, self.life = fire.size * share, 0.6 + 0.45 * share
    self.wide = min(self.tall * fire.broad * kind[3] * random.uniform(0.85, 1.2), thick * 5)
    self.lean, self.phase, self.speed = random.uniform(-0.1, 0.1), random.uniform(-0.7, 0.7), random.uniform(0.9, 1.2)
    # Some burn only within the others: slender ones of the inner tones.
    self.within = random.random() < 0.3 and thick > thin * fire.size
    if self.within:
      self.tall, self.wide = self.tall * 0.72, self.wide * 0.55
    self.hearts = share > 0.45 and thick > thin * fire.size
    self.neck, self.sway = random.uniform(0.46, 0.62), fire.sway * random.uniform(0.8, 1.2)
    isSlender = thick < thin * fire.size
    self.tears = random.random() < (0.45 if share > 0.45 else 0) or isSlender and share > 0.2 and random.random() < 0.5
    if isSlender:
      self.wide *= random.uniform(0.6, 1.25)
    # How far one lies down along a slender thing, and how much what is swung spreads it.
    self.lies, self.spreads = (random.uniform(0.8, 2.6), 1.9) if isSlender else (0.0, 3.0)
    self.spur = random.choice((-1, 1)) * random.uniform(0.5, 0.8) if share > 0.6 and random.random() < 0.65 else 0.0
    self.forks = random.uniform(0.3, 0.45)

  def aside(self, share, age, shared):
    """How far the middle of it lies beside its foot, of its height: a wave that runs up it, much the same for its
    neighbours, so that they bend together."""
    return self.lean * share ** 1.6 + self.sway * share ** 0.7 * math.sin(6.283 * (0.95 * share - shared) + self.phase)

  def pieces(self, age, tone, left):
    """[(heights, half the breadth at each, how far it has risen of itself, how far each lies aside)] of what there is of a
    tone: one tongue with its spur, then what is torn off and the foot that sinks back."""
    now, tone = age / self.life, tone - self.within
    if not 0 < now < 1 or tone < 0 or tone and tone == self.tones - 1 and not self.hearts:
      return []
    high, broad = innerOf(tone, self.tones)
    grown = math.sin(min(1, now / 0.42) * math.pi / 2) ** 0.75 * (0.4 + 0.6 * left)
    tear = smooth(0.42, 0.62, now) if self.tears else 0.0
    gone = max(0.0, (now - 0.58) / 0.42)
    if tone and gone > 1 - 0.18 * tone:
      return []

    def breadth(share):
      own = share / high
      if own >= 1:
        return 0.0
      wave = 1 + 0.2 * math.sin(6.283 * (1.05 * share - 1.2 * self.speed * age) + self.phase) * share ** 0.5
      flare = 1 + 0.7 * max(0.0, 1 - share / 0.25) ** 2
      pinch = 1 - tear * math.exp(-((share - self.neck) / 0.12) ** 2)
      return (1 - own) ** 1.5 * (1 + 1.75 * own) * wave * flare * pinch * broad * self.wide / 2 * grown ** 0.5
    if gone <= 0 or not self.tears:
      sunk = 1 - gone ** 1.4
      shares = numpy.linspace(0, high, spots)
      made = [(shares * grown * sunk, [breadth(share) * sunk ** 0.4 for share in shares], 0.0, shares * 0)]
      if self.spur and tone == 0:
        low, top = self.forks, self.forks + 0.4
        shares = numpy.linspace(low, top, spots)
        made.append((shares * grown * sunk, [0.62 * breadth(low) * (1 - (share - low) / (top - low)) ** 0.85 * sunk ** 0.4 for share in
          shares], 0.0, self.spur * (shares - low) * grown * sunk))
      return made
    made = []
    if gone < 0.75:
      # The foot sinks back into the fire and stays pointed.
      sunk, top = 1 - gone / 0.75, min(self.neck, high)
      shares = numpy.linspace(0, top, spots)
      made.append((shares * grown * (0.2 + 0.8 * sunk), [breadth(share) * (1 - (share / top) ** 2.4) ** 0.8 * sunk ** 0.4 for share in
        shares], 0.0, shares * 0))
    if tone < max(1, self.tones - 2):
      # What is torn off rises by itself, pointed at both ends, and is eaten from below.
      low = self.neck + (1 - self.neck) * 0.6 * gone
      way = numpy.linspace(0, 1, spots)
      inner = 0.5 + (way - 0.5) * (1 - 0.35 * tone)
      bulk = broad ** 1.5 * self.wide * 0.15 * (1 - gone ** 2)
      bent = 0.06 * numpy.sin(numpy.pi * inner) * numpy.sign(self.lean) + 0.018 * numpy.sin(2 * numpy.pi * inner)
      made.append(((low + (1 - low) * inner) * grown, (numpy.sin(numpy.pi * way) ** 0.8 * (1.25 - 0.75 * way) * bulk).tolist(),
        0.6 * gone ** 1.1, bent))
    return made


class Fire:
  """The drawings of one fire. where says where a place of it was so many seconds ago, so that what rose from it then trails
  behind it now."""

  def __init__(self, fire, outlines):
    self.fire, self.outlines, self.cycle = fire, outlines, fire.cycle / perSecond
    random = numpy.random.default_rng([fire.seed, 17])
    self.lattice, self.tongues = latticeOf(fire.seed), []
    self.known = {}
    self.up = numpy.array([math.cos(math.radians(fire.towards)), math.sin(math.radians(fire.towards))])
    self.side = numpy.array([-self.up[1], self.up[0]])
    if not outlines:
      return
    self.deepest, self.thick = self.thickness()
    feet, outward = self.edges()
    mean = sum(many * (low + high) / 2 * broad for many, low, high, broad in kinds) * fire.size * fire.broad
    long = len(feet) * fire.size * edgeStep
    count = max(3, round(fire.density * crowd * long / mean * self.cycle / 0.85))
    self.slender = slender = 1 - smooth(0.5, 1.5, self.thick / (thin * fire.size))
    count = round(count * (1 - 0.45 * slender))
    standing = min(count, max(3, round(count * (1 - slender) + slender * fire.density * calm * long / fire.size * self.cycle / 0.85)))
    likely = numpy.ones(len(feet))
    if fire.most is not None:
      away = numpy.hypot(*(feet - fire.most).T)
      likely = 0.35 + numpy.exp(-away / (0.3 * away.max()))
    # What trails from a slender thing that is swung is torn: nothing comes up at a few places along it.
    along = numpy.concatenate(self.outlines) - feet.mean(0)
    axis = numpy.linalg.svd(along, full_matrices=False)[2][0]
    length = numpy.ptp(feet @ axis)
    clear = numpy.full(len(feet), numpy.inf)
    for index in range(cuts):
      middle, wide = (index + random.uniform(0.35, 0.65)) / cuts, random.uniform(0.6, 1) * cutWide
      clear = numpy.minimum(clear, abs(feet @ axis - (feet @ axis).min() - middle * length) - wide * length / 2)
    if not slender:
      clear[:] = numpy.inf
    # Of slender things only the first bears tongues: not at its ends, or its point would not be seen, and not everywhere.
    self.along = axis
    if slender:
      few = max(0.0, 1 - 2 * slender)
      own = numpy.arange(len(feet)) < len(self.edgesOf(self.outlines[0])[0])
      place = feet @ axis
      ends = [numpy.ptp((feet @ [-axis[1], axis[0]])[own & part]) for part in (place < place[own].min() + 0.05 * length, place > place[own].max() - 0.05 * length)]
      self.along = axis if ends[1] < ends[0] else -axis
      share = (place - place[own].min()) / numpy.ptp(place[own])
      share = share if ends[1] < ends[0] else 1 - share
      likely = likely * numpy.where(own & (share > bare) & (share < 1 - 2.5 * bare), 1, few)
      bareOnes = numpy.zeros(len(feet), bool)
      for index in range(3):
        bareOnes |= abs(share - (index + random.uniform(0.25, 0.75)) / 3) < random.uniform(0.04, 0.08)
      rooted = numpy.where(bareOnes, few, 1) * likely
      swung = numpy.where((clear > 0) & (share > 0.2), 1, few) * likely
    else:
      rooted = swung = likely
    chances = [numpy.cumsum(share) / share.sum() for share in (rooted, swung)]
    # Each kind is spread over the edges and over the cycle by itself, or those that stand would come up side by side.
    for many, stands in ((standing, True), (count - standing, False)):
      for index in range(many):
        place = int(numpy.searchsorted(chances[not stands], (index * 0.618034 + random.uniform(-0.3, 0.3) / many) % 1).clip(0, len(feet) - 1))
        self.tongues.append(Tongue(random, fire, (index + random.uniform(-0.3, 0.3)) / many * self.cycle, feet[place], outward[place],
          self.thick, stands, max(0.0, clear[place])))

  def edges(self):
    """Places at even steps along the edges of what burns, and which way each looks."""
    feet, outward = zip(*(self.edgesOf(outline) for outline in self.outlines))
    return numpy.concatenate(feet), numpy.concatenate(outward)

  def edgesOf(self, outline):
    ring = numpy.concatenate([outline, outline[:1]])
    way = ring[1:] - ring[:-1]
    long = numpy.hypot(*way.T)
    turn = 1 if (ring[:-1, 0] * ring[1:, 1] - ring[1:, 0] * ring[:-1, 1]).sum() > 0 else -1
    places = numpy.arange(0, long.sum(), self.fire.size * edgeStep)
    before = numpy.concatenate([[0], numpy.cumsum(long)])
    piece = (numpy.searchsorted(before, places, side="right") - 1).clip(0, len(long) - 1)
    return (ring[piece] + way[piece] * ((places - before[piece]) / numpy.maximum(long[piece], 1e-9))[:, None],
      numpy.stack([way[piece, 1], -way[piece, 0]], axis=1) * turn / numpy.maximum(long[piece], 1e-9)[:, None])

  def thickness(self):
    """How far the innermost place lies from the edge, and half of how broad it mostly is."""
    low, high = (numpy.concatenate(self.outlines).min(0), numpy.concatenate(self.outlines).max(0))
    scale = 600 / float((high - low).max())
    mask = numpy.zeros(numpy.ceil((high - low) * scale + 4).astype(int)[::-1], numpy.uint8)
    # One by one: filled together, what two of them share would be a hole.
    for outline in self.outlines:
      cv2.fillPoly(mask, [numpy.round((outline - low) * scale + 2).astype(numpy.int32)], 1)
    area = sum(abs(cv2.contourArea(outline.astype(numpy.float32))) for outline in self.outlines)
    around = sum(float(numpy.hypot(*(numpy.roll(outline, -1, axis=0) - outline).T).sum()) for outline in self.outlines)
    return float(cv2.distanceTransform(mask, cv2.DIST_L2, 5).max()) / scale, area / around

  def drawing(self, number, left, where, resolution):
    """[(tone, rings)] of one drawing; left is how much of the fire there is, 0 to 1, resolution the pixels to a unit it is
    worked out at. While nothing moves it, it is worked out once."""
    longest = 2 / self.fire.rise
    rests = [tuple(where(-seconds).ravel().round(6)) for seconds in numpy.arange(0, longest, 1 / 24)]
    if len(set(rests)) > 1:
      return self.workedOut(number, left, where, resolution)
    key = number % self.fire.cycle, round(left, 4), round(resolution, 4), rests[0]
    if key not in self.known:
      self.known[key] = self.workedOut(number, left, where, resolution)
    return self.known[key]

  def workedOut(self, number, left, where, resolution):
    if left <= 0:
      return []
    fire, where = self.fire, functools.lru_cache(maxsize=None)(lambda seconds, before=where: before(seconds))
    now = number % fire.cycle / perSecond
    tones = range(len(fire.tones))
    shapes = [[] for _ in tones]
    turning = where(0)[:, :2] / math.sqrt(abs(numpy.linalg.det(where(0)[:, :2])))
    for tongue in self.tongues:
      # Tongues stand where the edge looks the way the fire goes, and lower ones along it.
      facing = smooth(-0.3, 0.45, float(turning @ tongue.outward @ self.up))
      if not tongue.stands:
        facing *= smooth(0.35, 1.1, self.quickness(tongue.foot, where))
      if facing < 0.1:
        continue
      for turn in range(math.ceil(tongue.life / self.cycle) + 1):
        for tone in tones:
          for piece in tongue.pieces((now - tongue.birth) % self.cycle + turn * self.cycle, tone, left * (0.45 + 0.55 * facing)):
            shapes[tone].append(self.placed(tongue, piece, (now - tongue.birth) % self.cycle + turn * self.cycle, where, turning))
    if fire.flame is not None:
      for tone in tones:
        shapes[tone].append(self.flame(now, tone, left, where))
    body = [moved(where(0), outline) for outline in self.outlines]
    every = numpy.concatenate([shape for tone in shapes for shape in tone] + body)
    room = fire.size * 0.12
    low, high = every.min(0) - room, every.max(0) + room
    scale = min(resolution * enlarged, mostPixels / float((high - low).max()))
    size = numpy.ceil((high - low) * scale).astype(int)
    masks = [numpy.zeros(size[::-1], numpy.uint8) for _ in tones]
    burns = self.bodies(body, low, scale, size, now, left) if body else []
    # Of slender things the later ones lie on the first and on its tongues.
    under = 1 if body and self.slender else len(burns)
    for burn in burns[:under]:
      burn(masks)
    for tone in tones:
      tongues = numpy.zeros(size[::-1], numpy.uint8)
      for shape in shapes[tone]:
        cv2.fillPoly(tongues, [numpy.round((shape - low) * scale * 16).astype(numpy.int32)], 255, cv2.LINE_AA, 4)
      if body and self.slender > 0.5:
        tongues[self.ahead(body[0], [shape for own in shapes for shape in own], low, scale, size)] = 0
      masks[tone] = numpy.maximum(masks[tone], tongues)
    for burn in burns[under:]:
      burn(masks)
    made = []
    for tone in tones:
      if tone:
        # No tone comes nearer to the edge of the one round it than this.
        margin = max(1, round((fire.size * 0.03 * min(1, self.thick / (0.1 * fire.size)) * (1 - 0.9 * self.slender) if body else fire.flame.width * 0.05) * scale)) * 2 + 1
        masks[tone] = numpy.minimum(masks[tone], cv2.erode(masks[tone - 1], cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (margin, margin)),
          borderValue=255))
      made.append((tone, [ring / scale + low for ring in ringsOf(masks[tone], fire.size * scale)]))
    return [(tone, rings) for tone, rings in made if rings]

  def quickness(self, foot, where):
    """How fast a place of what burns has just been moved, against how fast the fire rises."""
    return max(numpy.hypot(*(moved(where(-first), foot) - moved(where(-first - 0.1), foot))) / 0.1 for first in (0, 0.1, 0.2)) / (
      self.fire.rise * self.fire.size)

  def ahead(self, outline, tongues, low, scale, size):
    """The places on the side of a slender thing that its tongues do not go to: the side it cuts with stays clean."""
    axis = numpy.linalg.svd(outline - outline.mean(0), full_matrices=False)[2][0]
    outline = self.edgesOf(outline)[0]
    across, along = numpy.array([-axis[1], axis[0]]), outline @ axis
    # Its middle line, a little smoothed, from what lies on both sides of it.
    grid = numpy.linspace(along.min(), along.max(), 24)
    middle = numpy.array([(lambda near: (near.min() + near.max()) / 2)((outline @ across)[abs(along - spot) < numpy.ptp(along) / 20]) for spot in
      grid])
    offsets = [(shape @ across - numpy.interp(shape @ axis, grid, middle)) for shape in tongues if len(shape)]
    side = numpy.sign(sum(float(offset.sum()) for offset in offsets)) or 1.0
    rows, columns = numpy.mgrid[:size[1], :size[0]]
    x, y = columns / scale + low[0], rows / scale + low[1]
    return (x * across[0] + y * across[1] - numpy.interp(x * axis[0] + y * axis[1], grid, middle)) * side < 0

  def placed(self, tongue, piece, age, where, turning):
    heights, halves, risen, besides = piece
    fire, middles, outward, up = self.fire, [], turning @ tongue.outward, self.up
    if tongue.lies:
      along = turning @ self.along
      up = up + along * tongue.lies * (1 if along @ self.up > -0.35 else -1)
      up = up / numpy.hypot(*up)
    beyond = 0.28 * (1 - max(0.0, float(outward @ self.up)))
    # The wave of the whole fire: a turn in about a second, whole ones to a cycle, and a little later further aside.
    turns, time = max(1, round(1.1 * self.cycle)) / self.cycle, age + tongue.birth
    shared = turns * time + 0.16 * math.sin(6.283 * time / self.cycle) - float(tongue.foot @ self.side) / fire.size * 0.22
    for height, beside in zip(heights, besides):
      ahead = (height + risen) * tongue.tall
      foot = moved(where(-round(ahead / (fire.rise * fire.size), 3)), tongue.foot)
      aside = tongue.aside(height + risen * 0.5, age, shared) +  beside
      middles.append(foot + up * (ahead - 0.03 * fire.size) + self.side * aside * tongue.tall
        + outward * beyond * tongue.tall * height * (1 - 0.4 * height))
    if self.outlines and self.slender:
      # What is drawn out along the way of a swing is the shorter the quicker it is.
      kept = 1 - self.slender * (1 - 1 / (1 + 1.5 * min(1.5, self.quickness(tongue.foot, where)) * tongue.tall / fire.size))
      middles = [moved(where(-round((height + risen) * kept * tongue.tall / (fire.rise * fire.size), 3)), tongue.foot) + (middle - moved(where(-round((
        height + risen) * tongue.tall / (fire.rise * fire.size), 3)), tongue.foot)) * kept for middle, height in zip(middles, heights)]
    if heights[0] == 0 and self.outlines:
      # Its foot runs out within the body, as deep as the body's own tones begin.
      deep = self.up * min(self.thick * (2.8 - 2 * self.slender), fire.size * 0.42)
      # On a slender thing it begins as a point, or it would stand out beside it.
      grown = [1 - self.slender * (1 - smooth(0, 0.35, height / max(heights[-1], 1e-6))) for height in heights]
      halves = [half * share for half, share in zip(halves, grown)]
      middles, halves = [middles[0] - deep, middles[0] - deep * 0.55, *middles], [0.0, halves[0] * 0.75, *halves]
    middles, halves = numpy.array(middles), numpy.array(halves)
    # What a quick move draws out is a sheet more than a thread.
    drawn = numpy.hypot(*numpy.diff(middles, axis=0).T).sum() / max((heights[-1] - heights[0]) * tongue.tall, 1e-6)
    # At its foot it is no broader, or it would stand out ahead of what it trails from.
    away = numpy.hypot(*(middles - middles[0]).T) / fire.size
    wider = halves * (1 + (min(max(drawn, 1.0) ** 0.7, tongue.spreads) - 1) * numpy.minimum(1, away * 2.5))
    return outlineAbout(middles, numpy.maximum(halves, numpy.minimum(wider, tongue.clear)))

  def flame(self, now, tone, left, where):
    """One narrow flame on a wick: its belly low, waves running up it, its tip never still."""
    flame, turns = self.fire.flame, lambda often: max(1, round(often * self.cycle)) / self.cycle
    waves = lambda often, phase=0.0: math.sin(6.283 * turns(often) * now + phase)
    high, broad = innerOf(tone, len(self.fire.tones))
    tall = flame.height * left * (1 + 0.05 * waves(0.9, 1) + 0.035 * waves(2.3)) * high
    wide = flame.width * left ** 0.6 * (1 - 0.05 * waves(0.9, 1)) * broad
    lift = flame.width * 0.35 * (1 - high) * left
    middles, halves = [], []
    for share in numpy.linspace(0, 1, 34):
      own = share * high
      # Beside its quick waves it bends slowly to one side and back, now more and now less.
      slow = math.sin(6.283 * turns(0.33) * now) + 0.6 * math.sin(6.283 * turns(0.67) * now + 2.1)
      sway = flame.height * left * (0.085 * slow * share ** 1.5 + own ** 1.7 * (0.055 * math.sin(6.283 * (0.55 * own - turns(0.9) * now))
        + 0.035 * math.sin(6.283 * (1.15 * own - turns(1.9) * now) + 1.1)) * (1.5 - 0.5 * left))
      ahead = lift + share * max(tall - lift, tall * 0.4)
      foot = moved(where(-round(ahead / (self.fire.rise * self.fire.size), 3)), numpy.array(flame.at))
      middles.append(foot + self.up * ahead + self.side * sway)
      halves.append(wide / 2 * (share + 0.004) ** 0.46 * (1 - share) ** 1.12 / 0.468 * (1 + 0.12 * own * math.sin(6.283 * (1.2 * own
        - turns(1.6) * now) + 0.6)))
    return outlineAbout(numpy.array(middles), numpy.array(halves))

  def bodies(self, body, low, scale, size, now, left):
    """What lays each burning thing itself into the masks of the tones: each tone begins further in than the one before, by an
    edge that boils upwards."""
    fire = self.fire
    slender = self.slender
    thick = slender * self.thick + (1 - slender) * min(2 * self.thick, fire.size * 0.3)
    rough = min(thick * 0.5, fire.size * 0.06) * (1 - 0.75 * slender)
    spread, risen = max(rough * 3, fire.size * 0.08), fire.rise * fire.size * 0.55
    # The boil is broad enough to be worked out on a coarse grid.
    coarse = max(1, int(scale * spread / 8))
    rows, columns = numpy.mgrid[:size[1] // coarse + 2, :size[0] // coarse + 2].astype(numpy.float32) * coarse / scale
    across = (columns + low[0]) * self.side[0] + (rows + low[1]) * self.side[1]
    ahead = (columns + low[0]) * self.up[0] + (rows + low[1]) * self.up[1]

    def boil(time):
      return boiling(self.lattice, across / spread, (ahead - risen * time) / (spread * 1.7), time * 2.4) + 0.5 * boiling(self.lattice,
        across / spread * 2.3 + 9, (ahead - risen * 1.4 * time) / (spread * 0.9), time * 3.1 + 7)
    # One cycle passes over into the next, so that its last drawing goes on to its first.
    share = now / self.cycle

    def through(field):
      made = (field(now) * (1 - share) + field(now - self.cycle) * share) / math.hypot(share, 1 - share)
      return cv2.resize(made.astype(numpy.float32), None, fx=coarse, fy=coarse, interpolation=cv2.INTER_LINEAR)[:size[1], :size[0]]
    field = through(boil)
    gone = (1 - left) * (self.deepest + thick + 2.2 * rough)

    def burn(index, outline, masks):
      solid = numpy.zeros(size[::-1], numpy.uint8)
      cv2.fillPoly(solid, [numpy.round((outline - low) * scale * 16).astype(numpy.int32)], 1, cv2.LINE_8, 4)
      depth = (cv2.distanceTransform(solid, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - solid, cv2.DIST_L2, 5)) / scale
      # Where it tapers to a point, so does what is laid round it: by how thick it is there along its length.
      full = 1.0
      if slender:
        axis = numpy.linalg.svd(outline - outline.mean(0), full_matrices=False)[2][0]
        row, column = numpy.mgrid[:size[1], :size[0]]
        at = (((column / scale + low[0]) * axis[0] + (row / scale + low[1]) * axis[1] - (outline @ axis).min()) / numpy.ptp(outline @ axis) * 256).astype(int)
        profile = numpy.zeros(257)
        numpy.maximum.at(profile, at[solid > 0].clip(0, 256), depth[solid > 0])
        full = numpy.where((at < 0) | (at > 256), 0, (profile / (0.8 * thick)).clip(0, 1)[at.clip(0, 256)] ** 0.8 * (numpy.minimum(at, 256 - at) / 28).clip(0, 1) ** 0.7)
      for tone, mask in enumerate(masks):
        way = tone / (len(fire.tones) - 1)
        begins = slender * thick * rim * (way - 1) * full + (1 - slender) * (thick * 1.25 * way - (0.4 * rough if tone == 0 else 0)) + gone
        edge = depth + field * rough * (0.6 + 0.3 * min(tone, 1)) * (1 - slender)
        if index and tone and slender:
          # Where one slender thing lies on another its rim is drawn, or the two would be one.
          mask[(edge <= begins) & (edge > begins - 0.4 * thick * full)] = 0
        mask[edge > begins] = 255
    return [functools.partial(burn, index, outline) for index, outline in enumerate(body)]


def outlineAbout(middles, halves):
  """A closed line about a bent middle line, so far on both sides of it."""
  way = numpy.gradient(middles, axis=0)
  way /= numpy.maximum(numpy.hypot(*way.T), 1e-9)[:, None]
  aside = numpy.stack([-way[:, 1], way[:, 0]], axis=1) * halves[:, None]
  return numpy.concatenate([middles - aside, (middles + aside)[::-1]])


def ringsOf(mask, size):
  """The outlines of a tone, all its shapes run together as wet paint does: tips and hollows sharp."""
  reach = max(1, round(size * 0.006))
  room = reach + 2
  mask = cv2.morphologyEx(cv2.copyMakeBorder(mask, room, room, room, room, cv2.BORDER_CONSTANT), cv2.MORPH_CLOSE,
    cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1)))
  solid = (cv2.GaussianBlur(mask, (0, 0), 1.3) > 110).astype(numpy.uint8)
  found, within = cv2.findContours(solid, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
  made, least, hole = [], max(6.0, (size * 0.024) ** 2), (size * 0.06) ** 2
  for contour, (_, _, _, parent) in zip(found, within[0] if found else ()):
    if cv2.contourArea(contour) < (least if parent < 0 else hole):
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
