"""Trees, branch by branch: a trunk, the boughs that leave it and the twigs that leave those, each lit on one side."""
import math

import numpy

from landscapes.outlines import wander

spots = 7


def grown(random, feet, turns, lengths, bend, upward):
  """Limbs from their feet on: [limb, spot, 2] places, bent by chance and drawn upward the way growth is."""
  count = len(feet)
  line = numpy.empty((count, spots, 2))
  line[:, 0] = feet
  heading = turns.copy()
  curl = random.normal(0, bend, count)
  for spot in range(1, spots):
    heading += curl / spots + random.normal(0, bend * 0.45, count)
    away = (heading + math.pi / 2 + math.pi) % (2 * math.pi) - math.pi
    heading -= away * upward / spots
    line[:, spot] = line[:, spot - 1] + numpy.stack([numpy.cos(heading), numpy.sin(heading)], axis=1) * (lengths / (spots - 1))[:, None]
  return line


def sidesOf(line, breadths, tips):
  way = numpy.gradient(line, axis=1)
  way /= numpy.maximum(numpy.hypot(way[..., 0], way[..., 1]), 1e-9)[..., None]
  side = numpy.stack([-way[..., 1], way[..., 0]], axis=2)
  share = numpy.linspace(0, 1, spots)
  half = breadths[:, None] / 2 * (1 - share * (1 - tips))
  return side, half


def limbs(line, breadths, tips):
  side, half = sidesOf(line, breadths, tips)
  return numpy.concatenate([line - side * half[..., None], (line + side * half[..., None])[:, ::-1]], axis=1)


def litSides(line, breadths, tips, light, share):
  """The strip along each limb that faces the light, as broad as the limb is turned to it."""
  side, half = sidesOf(line, breadths, tips)
  facing = (side * light).sum(axis=2)
  hand = numpy.sign(facing.mean(axis=1))[:, None, None]
  outer = line + side * hand * half[..., None]
  inner = line + side * hand * (half * (1 - 2 * share * numpy.abs(facing).clip(0.25, 1)))[..., None]
  return numpy.concatenate([outer, inner[:, ::-1]], axis=1)


class Tree:
  """The limbs of one tree by their order: the trunk, then each generation that leaves the one before."""

  def __init__(self, random, foot, height, breadth, lean, spread, generations, many, clear, droop):
    turn = -math.pi / 2 + math.radians(lean)
    trunk = grown(random, numpy.array([foot], float), numpy.array([turn]), numpy.array([height]), 0.12, 0.05)
    self.orders = [(trunk, numpy.array([breadth]), 0.22)]
    lines, breadths, lengths = trunk, numpy.array([breadth]), numpy.array([height])
    for generation in range(1, generations):
      count = max(2, round(many * (1.0 if generation == 1 else 0.62)))
      lowest = clear if generation == 1 else 0.22
      share = numpy.sort(random.uniform(lowest, 1.0, (len(lines), count)), axis=1)
      owner = numpy.repeat(numpy.arange(len(lines)), count)
      share = share.ravel()
      place = share * (spots - 1)
      first = numpy.minimum(place.astype(int), spots - 2)
      part = (place - first)[:, None]
      feet = lines[owner, first] * (1 - part) + lines[owner, first + 1] * part
      way = lines[owner, first + 1] - lines[owner, first]
      heading = numpy.arctan2(way[:, 1], way[:, 0])
      hand = numpy.where(numpy.arange(len(owner)) % 2, 1, -1) * numpy.where(random.random(len(owner)) < 0.85, 1, -1)
      heading = heading + hand * numpy.radians(spread * random.uniform(0.6, 1.3, len(owner)))
      thinner = breadths[owner] * (1 - share * 0.72)
      lengths = lengths[owner] * (0.5 if generation == 1 else 0.52) * random.uniform(0.6, 1.2, len(owner)) * (1.18 - share * 0.62)
      breadths = numpy.maximum(thinner * random.uniform(0.38, 0.62, len(owner)), 0.45)
      lines = grown(random, feet, heading, lengths, 0.32, 0.55 - droop)
      self.orders.append((lines, breadths, 0.25))


def roots(random, foot, breadth, count):
  """The flare of a trunk where it goes into the ground."""
  turns = numpy.linspace(-0.2, math.pi + 0.2, count) + random.normal(0, 0.1, count)
  feet = numpy.repeat([foot], count, axis=0) + numpy.stack([numpy.cos(turns) * breadth * 0.3, numpy.full(count, -breadth * 0.35)], axis=1)
  return grown(random, feet, turns * 0.55 + math.pi * 0.225, breadth * random.uniform(0.7, 1.3, count), 0.4, -0.1)


def firBoughs(random, foot, height, breadth):
  """A fir's boughs from the lowest up, each a drooping fan with a ragged lower edge: [bough, corner, 2]."""
  rows = 13
  made = []
  for row in range(rows):
    share = row / (rows - 1)
    level = -height * (0.1 + 0.84 * share)
    reach = breadth / 2 * (1 - share) ** 0.85 + height * 0.012
    for hand in (-1, 1):
      long = reach * random.uniform(0.75, 1.12)
      teeth = 6
      x = numpy.repeat(numpy.linspace(1, 0.05, teeth), 2)[:-1] * long
      sag = numpy.where(numpy.arange(2 * teeth - 1) % 2, 0.018, 0.075) * height * random.uniform(0.7, 1.3, 2 * teeth - 1)
      lower = numpy.stack([hand * x, level + sag * (0.5 + 0.5 * x / long) + 0.1 * x], axis=1)
      made.append(numpy.concatenate([[[0, level - height * 0.075]], [[hand * long * 1.06, level + 0.13 * long]], lower]))
  top = numpy.zeros((1, made[0].shape[0], 2))
  top[0, :, 0] = numpy.sin(numpy.linspace(0, 2 * math.pi, made[0].shape[0])) * height * 0.012
  top[0, :, 1] = -height * 0.95 - (1 - numpy.cos(numpy.linspace(0, 2 * math.pi, made[0].shape[0]))) * height * 0.035
  return numpy.concatenate([numpy.array(made), top]) + foot


def flecks(random, line, breadth, tip, count, size):
  """Places on a trunk for bark: along it by chance, across it within its breadth, with the way it runs there."""
  share = random.random(count)
  place = share * (spots - 1)
  first = numpy.minimum(place.astype(int), spots - 2)
  part = (place - first)[:, None]
  way = line[first + 1] - line[first]
  way /= numpy.hypot(*way.T)[:, None]
  side = numpy.stack([-way[:, 1], way[:, 0]], axis=1)
  across = random.uniform(-0.46, 0.46, count)
  middle = line[first] * (1 - part) + line[first + 1] * part + side * (across * breadth * (1 - share * (1 - tip)))[:, None]
  long, broad = size * random.uniform(0.6, 2.4, count), size * random.uniform(0.2, 0.55, count)
  shape = numpy.array([[-1, 0], [-0.55, 0.8], [0.1, 0.55], [0.5, 1], [1, 0.1], [0.45, -0.7], [-0.2, -0.45], [-0.6, -0.9]])
  shape = shape * (1 + random.normal(0, 0.18, (count, len(shape), 2)))
  return middle[:, None] + shape[..., :1] * (way * long[:, None] / 2)[:, None] + shape[..., 1:] * (side * broad[:, None] / 2)[:, None], across


def rugged(random, points, size):
  """The sides of a trunk are not smooth."""
  return points + wander(random, points.shape[1], 0.8)[None, :, None] * [size, size * 0.2]
