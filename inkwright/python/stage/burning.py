"""Living fire on a stage: inkwright's own drawn fire (artwork/fire.py), hung up in space. It burns on a spot, on a wick, along a blade, whose swing it trails behind, or
as a blast from one place to another."""
import dataclasses
import functools
import math

import cv2
import numpy

from artwork import models
from artwork.fire import Fire

# Fires are worked out in this many units to a head.
unit = 100
tones = ("#e8481a", "#ff9a2a", "#ffd45a", "#fff6c8")


@dataclasses.dataclass
class Burning:
  """foot and tip: where it burns now, both the same for a fire on a spot; before: the same so many seconds ago; thick: how broad what burns is; high: how far its tongues shoot."""
  foot: numpy.ndarray
  tip: numpy.ndarray
  thick: float
  high: float
  colours: tuple
  before: object = None
  wick: bool = False
  blast: bool = False
  leans: float = 0.0
  seed: int = 0
  left: float = 1.0


def outlineOf(long, thick, blast):
  if not long:
    turn = numpy.linspace(0, 2 * math.pi, 24, endpoint=False)
    return numpy.column_stack([numpy.cos(turn) * thick / 2, numpy.sin(turn) * thick * 0.3])
  way = numpy.linspace(0, 1, 40)
  # A blade is even and runs into a point, a blast comes out of one and breaks where it arrives.
  half = thick / 2 * ((0.12 + 0.88 * way ** 0.7) * numpy.sqrt(1 - way ** 8) if blast else (1 - way ** 7) * (0.8 + 0.2 * way))
  return numpy.concatenate([numpy.column_stack([way * long, -half]), numpy.column_stack([way * long, half])[::-1]])


@functools.lru_cache(maxsize=64)
def fireOf(long, thick, high, towards, wick, blast, seed, count):
  recipe = models.Fire(shapes=[] if wick else ["0,0! 1,0! 0,1!"], flame={"at": [0, 0], "height": high, "width": thick} if wick else None, size=high, towards=towards,
    broad=0.34 if blast else 0.27, density=1.3 if blast else 1, sway=0.12 if blast else 0.18, rise=3.2 if blast else 5 if long else 2.2, tones=[f"tone{index}" for index in range(count)], seed=seed)
  return Fire(recipe, [] if wick else [outlineOf(long, thick, blast)])


def drawnFire(burning, view, height, width, frame):
  """[(colour, its outlines in the pixels of the picture)], the outermost first, how far away it is and how many pixels a head is there."""
  onScreen = lambda spot: view.rows @ (spot - view.spot)
  foot, tip = onScreen(burning.foot), onScreen(burning.tip)
  if burning.blast and foot[2] < 1 < tip[2]:
    # One that comes from behind the eye is seen from where it passes it.
    foot = foot + (tip - foot) * (1 - foot[2]) / (tip[2] - foot[2])
  if min(foot[2], tip[2]) < 0.3:
    return [], 0, 0
  # A blast is as far away as whom it hits, who then stands black against it.
  away = tip[2] if burning.blast else (foot[2] + tip[2]) / 2
  perHead = view.zoom * height / away
  flat = lambda seen: seen[:2] / seen[2] * view.zoom * height / perHead * unit
  long = float(numpy.linalg.norm(tip - foot)) * unit
  start = flat(foot)

  def ends(seconds):
    if burning.before is None or not seconds:
      return start, flat(tip)
    one, two = (onScreen(spot) for spot in burning.before(-seconds))
    return (start, flat(tip)) if min(one[2], two[2]) < 0.3 else (flat(one), flat(two))

  def where(seconds):
    one, two = ends(seconds)
    shift = one - start
    if not long:
      return numpy.array([[1, 0, shift[0]], [0, 1, shift[1]]])
    along = (two - one) / long
    return numpy.array([[along[0], -along[1], shift[0]], [along[1], along[0], shift[1]]])
  towards = -90 + burning.leans
  if burning.blast:
    way = flat(tip) - start
    towards = round(math.degrees(math.atan2(way[1], way[0])) / 6) * 6
  fire = fireOf(round(long, 1), round(burning.thick * unit, 1), round(burning.high * unit, 1), towards, burning.wick, burning.blast, burning.seed, len(burning.colours))
  # The same drawing serves for a while as the eye comes nearer.
  resolution = 2 ** (math.ceil(math.log2(perHead / unit) * 2) / 2)
  drawn = fire.drawing(frame // 2 + burning.seed * 7, burning.left, where, min(resolution, 6))
  middle = numpy.array([view.middle[0] * width, view.middle[1] * height])
  return [(burning.colours[tone], [(ring + start) * perHead / unit + middle for ring in rings]) for tone, rings in drawn], away, perHead


def burn(picture, burning, view, foremost, frame):
  """Lays a fire into a picture where nothing nearer stands, with the glow it has."""
  height, width = picture.shape[:2]
  shapes, away, perHead = drawnFire(burning, view, height, width, frame)
  if not shapes:
    return picture
  # What it burns in, a bowl or a crater, does not cover it with its near rim.
  free = (foremost > away - 0.3 - (0 if burning.blast or (burning.foot != burning.tip).any() else burning.thick * 0.35)).astype(numpy.float32)
  layer, cover = numpy.zeros_like(picture), numpy.zeros((height, width), numpy.float32)
  for colour, rings in shapes:
    mask = numpy.zeros((height, width), numpy.uint8)
    near = [numpy.round(ring.clip(-4 * width, 5 * width) * 16).astype(numpy.int32) for ring in rings]
    cv2.fillPoly(mask, near, 255, cv2.LINE_AA, 4)
    much = mask.astype(numpy.float32) / 255 * free
    layer += (colour - layer) * much[..., None]
    cover = numpy.maximum(cover, much)
  picture = picture * (1 - cover[..., None]) + layer * cover[..., None]
  reach = max(2.0, perHead * burning.high * 0.16)
  glow = cv2.GaussianBlur(layer * cover[..., None], (0, 0), reach) * 0.45 + cv2.GaussianBlur(layer * cover[..., None], (0, 0), reach * 3) * 0.35
  return 1 - (1 - picture.clip(0, 1)) * (1 - (glow * (1 - cover[..., None] * 0.6)).clip(0, 1))
