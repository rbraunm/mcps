"""One thing taken from a reference: the artist names it, points at it and says what colours it is of, and the picture
says where exactly it lies. What comes back are closed outlines of few knots, a shape for each piece of each tone, the
tones stacked so that none gapes against the next; or, of ink, single strokes with their widths."""
import dataclasses
import math
import re
from typing import Annotated, Literal

import cv2
import numba
import numpy
from pydantic import Field
from scipy import ndimage

from artwork import models
from artwork.curves import DrawingError, cubicPieces, parseKnot, parsePlace
from artwork.library import kept
from landscapes.outlines import curvedThrough, outwards
from landscapes.recipes import Drawn

enlarged = 4
mostPixels = 28_000_000
cornerTurn, cornerArm = 52, 1.6
# Softer passages than this are between the tones of a thing; at its outline they would wear off its tips.
sharpFringe = 1.3
plainKnot, cornerKnot = parseKnot("0,0"), parseKnot("0,0!")
mostPairs = 9


@dataclasses.dataclass(frozen=True)
class Taken:
  """A closed outline or a stroke: its knots' places in the picture's pixels, which are corners, and a stroke's widths."""
  places: numpy.ndarray
  corners: numpy.ndarray
  widths: list | None = None


def labOf(colours):
  return cv2.cvtColor(numpy.array([colours], numpy.float32).reshape(1, -1, 3), cv2.COLOR_RGB2LAB)[0]


def colourAt(picture, place):
  """The colour of a picture about a place: the middle one of what lies there."""
  across, down = (int(value) for value in place)
  if not (0 <= down < picture.shape[0] and 0 <= across < picture.shape[1]):
    raise DrawingError("a place pointed at for its colour lies outside the reference")
  near = picture[max(down - 1, 0):down + 2, max(across - 1, 0):across + 2, :3].reshape(-1, 3)
  return labOf(numpy.median(near, axis=0))[0]


class View:
  """A piece of a reference, several times enlarged, with what the artist's outline or window lets in."""

  def __init__(self, picture, low, high, outline):
    self.low = low
    piece = picture[low[1]:high[1], low[0]:high[0], :3]
    if piece.shape[0] * piece.shape[1] * enlarged ** 2 > mostPixels:
      raise DrawingError("what is taken from a picture is one thing at a time: point at a smaller window")
    size = piece.shape[1] * enlarged, piece.shape[0] * enlarged
    large = cv2.resize(piece, size, interpolation=cv2.INTER_CUBIC).clip(0, 1).astype(numpy.float32)
    # Paper and brush are not drawing: what is uneven within a colour is evened, its edges stay.
    self.lab = cv2.cvtColor(cv2.bilateralFilter(large, 0, 0.07, 1.2 * enlarged), cv2.COLOR_RGB2LAB)
    self.within = numpy.ones(size[::-1], bool)
    if outline is not None:
      mask = numpy.zeros(size[::-1], numpy.uint8)
      cv2.fillPoly(mask, [numpy.round((outline - low) * enlarged * 16).astype(numpy.int32)], 1, shift=4)
      self.within = mask > 0

  def awayFrom(self, colours):
    return offColours(self.lab, numpy.array(colours, numpy.float32))


@numba.njit(cache=True, nogil=True, parallel=True, fastmath=True)
def offColours(lab, colours):
  """How far each pixel is from the nearest of some colours. Light and dark count a little less than the colour itself,
  which paint keeps better."""
  rows, columns = lab.shape[:2]
  result = numpy.empty((rows, columns), numpy.float32)
  for row in numba.prange(rows):
    for column in range(columns):
      best = numpy.float32(1e12)
      for index in range(len(colours)):
        light, first, second = lab[row, column, 0] - colours[index, 0], lab[row, column, 1] - colours[index, 1], lab[row, column, 2] - colours[index, 2]
        best = min(best, 0.64 * light * light + first * first + second * second)
      result[row, column] = best ** 0.5
  return result


def depthOf(mask):
  """How far each pixel of a mask is from the nearest one outside it."""
  return cv2.distanceTransform(mask.astype(numpy.uint8), cv2.DIST_L2, 5)


def grownAlike(mask, times):
  return depthOf(~mask) <= times if mask.any() else mask


def nearestIn(mask):
  """For each pixel the row and column of the nearest one of a mask."""
  _, labels = cv2.distanceTransformWithLabels((~mask).astype(numpy.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
  rows, columns = numpy.nonzero(mask)
  row, column = numpy.zeros(labels.max() + 1, int), numpy.zeros(labels.max() + 1, int)
  row[labels[rows, columns]], column[labels[rows, columns]] = rows, columns
  return row[labels], column[labels]


def belonging(view, tones, leaveOut, tolerance, points, bridge, fringe, hidden, solid):
  """(which tone each pixel is of, -1 for none; the area of the thing), held to the pieces pointed at."""
  away = numpy.stack([*(view.awayFrom(colours) if colours else numpy.full(view.within.shape, numpy.inf, numpy.float32) for colours in
    tones), *(view.awayFrom([colour]) for colour in leaveOut)])
  # Where the thing and its surroundings are told apart by naming both, the nearer one has it and tolerance is wide.
  known = view.within & (away.min(axis=0) <= tolerance * (2.5 if len(leaveOut) else 1))
  tone = withoutFringes(numpy.where(known, away.argmin(axis=0), -1), len(away), min(fringe, sharpFringe))
  belongs = (tone >= 0) & (tone < len(tones))
  if any(not colours for colours in tones):
    # What is of the surroundings' colours but closed in by the thing is a tone of its own.
    around = view.within & ~belongs
    rim = view.within & ~ndimage.binary_erosion(view.within, iterations=3 + int(bridge / 2))
    closedIn = around & ~reachedFrom(around, rim)
    if bridge:
      broad = depthOf(around) > bridge / 2
      outside = reachedFrom(broad, rim)
      inner = broad & ~outside
      # What is narrower than bridge goes with the broad piece it hangs on, a neck between two with the nearer.
      narrow = around & ~broad
      onInner, onOutside = (reachedFrom(narrow | piece, piece) & narrow for piece in (inner, outside))
      closedIn |= inner | onInner & ~(onOutside & (depthOf(~outside) <= depthOf(~inner)))
    tone[closedIn] = next(index for index, colours in enumerate(tones) if not colours)
    belongs |= closedIn
  if solid:
    closedIn = view.within & ~belongs & ~reachedFrom(view.within & ~belongs, view.within & ~ndimage.binary_erosion(view.within, iterations=3))
    tone = numpy.where(closedIn, away[:len(tones)].argmin(axis=0), tone)
    belongs |= closedIn
  belongs = cv2.GaussianBlur(belongs.astype(numpy.float32), (0, 0), 0.32 * enlarged) > 0.5
  tone = numpy.where(belongs, tone, -1)
  if hidden is not None:
    known = nearestIn(~hidden & view.within)
    tone = numpy.where(hidden & view.within, tone[known], tone)
    belongs = tone >= 0
  if points is not None:
    belongs = pointedAt(belongs, points, bridge)
  return numpy.where(belongs, tone, -1), belongs


def reachedFrom(mask, places):
  """The pieces of a mask that some places are on."""
  kinds, _ = ndimage.label(mask)
  return numpy.isin(kinds, numpy.setdiff1d(kinds[places], [0]))


def pointedAt(belongs, points, bridge):
  """The pieces the artist points at. A gap in the ink that bounds them, no wider than bridge, is no way out."""
  passable = depthOf(belongs) > bridge / 2 if bridge else belongs
  kinds, _ = ndimage.label(passable)
  chosen = set()
  for across, down in points:
    reach = int(bridge / 2 + enlarged * 2)
    around = kinds[max(int(down) - reach, 0):int(down) + reach + 1, max(int(across) - reach, 0):int(across) + reach + 1]
    if not around.any():
      raise DrawingError("a place pointed at is of none of the colours given for the thing, or its piece is no broader than bridge")
    spots = numpy.argwhere(around > 0)
    nearest = spots[((spots - numpy.array(around.shape) / 2) ** 2).sum(axis=1).argmin()]
    chosen.add(int(around[tuple(nearest)]))
  held = numpy.isin(kinds, list(chosen))
  return belongs & grownAlike(held, bridge / 2 + 1) if bridge else held


def shapesTaken(view, tones, leaveOut, tolerance, points, bridge, detail, least, fringe, hidden, solid, hand, isStraight):
  """([outlines of each tone], the thing's area)."""
  tone, area = belonging(view, tones, leaveOut, tolerance, points, bridge, fringe, hidden, solid)
  shares = numpy.stack([cv2.GaussianBlur((tone == index).astype(numpy.float32), (0, 0), 0.4 * enlarged) for index in range(len(tones))])
  chosen = withoutFringes(numpy.where(area, shares.argmax(axis=0), -1), len(tones), fringe)
  if hand:
    chosen = byHand(chosen, view.within, len(tones), hand)
    area = chosen >= 0
  made = []
  for index in range(len(tones)):
    # Each tone goes on under those laid on it.
    made.append([Taken(places / enlarged + view.low, corners) for places, corners in outlinesOf(chosen >= index, detail * enlarged,
      least * enlarged ** 2, isStraight)])
  return made, area


def byHand(chosen, within, count, hand):
  """The tones as a hand would lay them that draws nothing smaller than so many pixels: each place is of the tone that has the most round it."""
  sigma = 0.4 * hand * enlarged
  small = max(1, int(sigma / 3))
  size = chosen.shape[1] // small, chosen.shape[0] // small
  spread = lambda mask: cv2.GaussianBlur(cv2.resize(mask.astype(numpy.float32), size, interpolation=cv2.INTER_AREA), (0, 0), sigma / small)
  for _ in range(2):
    shares = numpy.stack([spread(chosen == tone) for tone in range(-1, count)])
    # What lies outside the window or the outline says nothing.
    shares[0] -= spread(~within)
    chosen = numpy.where(within, numpy.stack([cv2.resize(share, chosen.shape[::-1]) for share in shares]).argmax(axis=0) - 1, -1)
  return chosen


def withoutFringes(chosen, count, fringe):
  """Where two tones meet the picture passes through what lies between them, which may be the colour of a third: what is of
  a tone but no broader than such a passage goes to its neighbour."""
  thin = numpy.zeros(chosen.shape, bool)
  half = fringe * enlarged / 2
  for tone in range(count):
    own = chosen == tone
    core = depthOf(own) > half
    thin |= own & ~grownAlike(core, half + 1)
  if not thin.any() or not ((chosen >= 0) & ~thin).any():
    return chosen
  nearest = nearestIn(~thin & (chosen >= 0))
  return numpy.where(thin, chosen[nearest], chosen)


def outlinesOf(mask, detail, least, isStraight=False):
  """The outlines of a mask, the largest first; a hole is cut in from the side by a line of no breadth."""
  mask = mask.astype(numpy.uint8)
  kinds, count = ndimage.label(1 - mask)
  if count:
    small = numpy.bincount(kinds.ravel()) < least
    small[0] = False
    mask |= small[kinds].astype(numpy.uint8)
  found, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
  result = []
  for index, contour in enumerate(found):
    if tree[0][index][3] >= 0 or cv2.contourArea(contour) < least:
      continue
    # A contour runs through the middles of the outermost pixels, and the shape ends at their edges.
    places, corners = knotsOf(contour[:, 0] + 0.5, detail, True, 0.5, isStraight)
    child = tree[0][index][2]
    while child >= 0:
      if cv2.contourArea(found[child]) >= least:
        places, corners = joinedBy((places, corners), knotsOf(found[child][:, 0] + 0.5, detail, True, -0.5, isStraight))
      child = tree[0][child][0]
    result.append((places, corners))
  return sorted(result, key=lambda outline: -abs(cv2.contourArea(outline[0].astype(numpy.float32))))


def joinedBy(outline, hole):
  (places, corners), (holePlaces, holeCorners) = outline, hole
  away = numpy.hypot(*(places[:, None] - holePlaces[None]).transpose(2, 0, 1))
  one, two = numpy.unravel_index(away.argmin(), away.shape)
  round_ = numpy.r_[two:len(holePlaces), 0:two + 1]
  holeCorners = holeCorners[round_].copy()
  holeCorners[[0, -1]] = True
  first, second = corners[:one + 1].copy(), numpy.concatenate([[True], corners[one + 1:]])
  first[-1] = True
  return numpy.concatenate([places[:one + 1], holePlaces[round_], places[one:]]), numpy.concatenate([first, holeCorners, second])


def knotsOf(line, detail, closed, grown=0.0, isStraight=False):
  """The few places a curve has to run through to keep within detail of a dense line, and which of them are corners. grown
  moves the line outwards first; straight goes from corner to corner."""
  line = ndimage.gaussian_filter1d(line.astype(float), 1.3, axis=0, mode="wrap" if closed else "nearest")
  if grown:
    line = line + outwards(line) * grown
  if isStraight:
    places = cv2.approxPolyDP(line.astype(numpy.float32), detail, closed)[:, 0].astype(float)
    return places, numpy.ones(len(places), bool)
  count = len(line)
  arm = max(2, round(cornerArm * enlarged))
  if count < 4 * arm:
    picked = numpy.unique(numpy.linspace(0, count - 1, 5 if closed else 3).astype(int))[: 4 if closed else 3]
    return line[picked], numpy.zeros(len(picked), bool)
  at = numpy.arange(count)
  before, after = (line[(at + step) % count] if closed else line[(at + step).clip(0, count - 1)] for step in (-arm, arm))
  into, out = line - before, after - line
  turn = numpy.degrees(numpy.abs((numpy.arctan2(out[:, 1], out[:, 0]) - numpy.arctan2(into[:, 1], into[:, 0]) + math.pi) % (2 * math.pi) - math.pi))
  if not closed:
    turn[:arm] = turn[-arm:] = 0
  peaks = (turn > cornerTurn) & (turn >= ndimage.maximum_filter1d(turn, 2 * arm + 1, mode="wrap" if closed else "nearest"))
  corners = numpy.flatnonzero(peaks)
  corners = corners[numpy.concatenate([[True], numpy.diff(corners) > arm / 2])] if len(corners) else corners
  isCorner = numpy.zeros(count, bool)
  isCorner[corners] = True
  for corner in corners:
    line[corner] = sharpened(line, corner, arm, closed)
  # A rough outline to begin with, which the curve then strays from less and less.
  rough = cv2.approxPolyDP(line.astype(numpy.float32), 14 * detail, closed)[:, 0]
  spots = numpy.array([int(((line - place) ** 2).sum(axis=1).argmin()) for place in rough]) if len(rough) < 1500 else numpy.arange(0, count, arm)
  near = ndimage.maximum_filter1d(isCorner, 2 * arm - 1, mode="wrap" if closed else "nearest")[spots] if len(corners) else numpy.zeros(len(spots), bool)
  knots = numpy.unique(numpy.concatenate([corners, spots[~near], [] if closed else [0, count - 1]])).astype(int)
  if closed and len(knots) < 4:
    knots = numpy.unique(numpy.concatenate([knots, numpy.arange(4) * count // 4]))
  for _ in range(9):
    off, worst = straying(line, knots, isCorner, closed)
    adding = [spot for far, spot in zip(off, worst) if far > detail]
    if not adding:
      break
    knots = numpy.unique(numpy.concatenate([knots, numpy.array(adding, int) % count]))
  return line[knots], isCorner[knots]


def sharpened(line, corner, arm, closed):
  """Where the sides of a corner would meet: smoothing and the grid of pixels have worn its tip off."""
  near, far = max(1, arm // 2), arm + arm // 2
  spots = numpy.array([corner - far, corner - near, corner + near, corner + far])
  if not closed and (spots[0] < 0 or spots[-1] >= len(line)):
    return line[corner]
  one, two, three, four = line[spots % len(line)]
  into, out = two - one, three - four
  across = into[0] * out[1] - into[1] * out[0]
  if abs(across) < 0.15 * numpy.hypot(*into) * numpy.hypot(*out):
    return line[corner]
  share = ((four[0] - one[0]) * out[1] - (four[1] - one[1]) * out[0]) / across
  meeting = one + into * share
  return meeting if numpy.hypot(*(meeting - line[corner])) < arm else line[corner]


def straying(line, knots, isCorner, closed):
  """For each piece between two knots how far the curve strays from the line, and where it strays most."""
  pieces = numpy.array(cubicPieces([cornerKnot if isCorner[knot] else plainKnot for knot in knots], line[knots], closed))
  share = numpy.linspace(0, 1, 13)[None]
  rest = 1 - share
  curves = rest ** 3 * pieces[:, :1] + 3 * rest * rest * share * pieces[:, 1:2] + 3 * rest * share * share * pieces[:, 2:3] + share ** 3 * pieces[:, 3:]
  count, off, worst = len(line), [], []
  for curve, one, two in zip(curves, knots, [*knots[1:], knots[0] + count] if closed else knots[1:]):
    if two - one < 3:
      off.append(0.0)
      worst.append(one)
      continue
    along = numpy.arange(one + 1, two, max(1, (two - one) // 60))
    away = awayFromLine(line[along % count], numpy.stack([curve.real, curve.imag], axis=1))
    peak = int(away.argmax())
    off.append(float(away[peak]))
    worst.append(int(along[peak]))
  return off, worst


@numba.njit(cache=True, nogil=True)
def awayFromLine(points, line):
  result = numpy.empty(len(points))
  for index in range(len(points)):
    x, y, best = points[index, 0], points[index, 1], 1e30
    for spot in range(max(len(line) - 1, 1)):
      x0, y0 = line[spot]
      x1, y1 = line[min(spot + 1, len(line) - 1)]
      wayX, wayY = x1 - x0, y1 - y0
      long = wayX * wayX + wayY * wayY
      share = min(max(((x - x0) * wayX + (y - y0) * wayY) / long, 0.0), 1.0) if long > 0 else 0.0
      best = min(best, (x0 + share * wayX - x) ** 2 + (y0 + share * wayY - y) ** 2)
    result[index] = best ** 0.5
  return result


def strokesTaken(view, tones, leaveOut, tolerance, points, bridge, detail, least, fringe, hidden, solid, hand, isStraight):
  """The ink pointed at as strokes: the way through the middle of each piece, the longest there is, with its widths. Gaps
  in it no longer than bridge are drawn through."""
  _, area = belonging(view, tones, leaveOut, tolerance, None, 0, fringe, hidden, solid)
  inked = area
  if bridge:
    joined = grownAlike(area, bridge / 2)
    joined = depthOf(joined) > bridge / 2
    area = area | joined
  if points is not None:
    area = pointedAt(area, points, 0)
  kinds, count = ndimage.label(area, numpy.ones((3, 3)))
  breadth = depthOf(area)
  made = []
  for index, box in enumerate(ndimage.find_objects(kinds)):
    piece = numpy.pad(kinds[box] == index + 1, 1)
    if piece.sum() < least * enlarged ** 2:
      continue
    way = longestWay(thinned(piece.astype(numpy.uint8)))
    if len(way) < 2 * enlarged:
      continue
    offset = numpy.array([box[1].start - 1, box[0].start - 1])
    spots = way[:, ::-1] + offset
    half, drawn = breadth[spots[:, 1], spots[:, 0]], inked[spots[:, 1], spots[:, 0]]
    if bridge and drawn.any():
      # Over a gap, and at the frayed ends beside it, the stroke is as broad as it is before and after.
      inner = ndimage.binary_erosion(drawn, iterations=int(half.max()) + 2, border_value=1)
      drawn = inner if inner.any() and len(half) > 6 * half.max() + 12 else drawn
      half = numpy.interp(numpy.arange(len(half)), numpy.flatnonzero(drawn), half[drawn])
    half = ndimage.gaussian_filter1d(half, 2)
    places, corners = knotsOf(spots + 0.5, detail * enlarged, False, 0.0, isStraight)
    steps = numpy.linspace(0, len(spots) - 1, 72).astype(int)
    made.append(Taken(places / enlarged + view.low, corners, widthPairs(half[steps] * 2 / enlarged)))
  return [sorted(made, key=lambda stroke: -len(stroke.places))], area


@numba.njit(cache=True, nogil=True)
def thinned(mask):
  """The mask worn down to lines one pixel wide, from all sides alike."""
  rows, columns = mask.shape
  changed = True
  while changed:
    changed = False
    for turn in range(2):
      gone = []
      for row in range(1, rows - 1):
        for column in range(1, columns - 1):
          if not mask[row, column]:
            continue
          p2, p3, p4, p5 = mask[row - 1, column], mask[row - 1, column + 1], mask[row, column + 1], mask[row + 1, column + 1]
          p6, p7, p8, p9 = mask[row + 1, column], mask[row + 1, column - 1], mask[row, column - 1], mask[row - 1, column - 1]
          neighbours = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
          if neighbours < 2 or neighbours > 6:
            continue
          ring = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
          steps = 0
          for place in range(8):
            steps += ring[place] == 0 and ring[place + 1] == 1
          if steps != 1:
            continue
          if turn == 0 and (p2 * p4 * p6 or p4 * p6 * p8) or turn == 1 and (p2 * p4 * p8 or p2 * p6 * p8):
            continue
          gone.append((row, column))
      for row, column in gone:
        mask[row, column] = 0
      changed = changed or len(gone) > 0
  return mask


@numba.njit(cache=True, nogil=True)
def longestWay(mask):
  """The longest way there is through a thin line, as [row, column] places: from the end farthest from anywhere to the
  end farthest from that one."""
  rows, columns = mask.shape
  spots = numpy.argwhere(mask > 0)
  if len(spots) == 0:
    return numpy.zeros((0, 2), numpy.int64)
  start = (spots[0, 0], spots[0, 1])
  came = numpy.zeros((rows, columns), numpy.int64)
  for sweep in range(2):
    came[:] = -2
    queue = numpy.empty((len(spots) + 1, 2), numpy.int64)
    queue[0] = start
    came[start[0], start[1]] = -1
    first, last = 0, 1
    while first < last:
      row, column = queue[first]
      first += 1
      for down, across in ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        nextRow, nextColumn = row + down, column + across
        if 0 <= nextRow < rows and 0 <= nextColumn < columns and mask[nextRow, nextColumn] and came[nextRow, nextColumn] == -2:
          came[nextRow, nextColumn] = row * columns + column
          queue[last] = nextRow, nextColumn
          last += 1
    start = (queue[last - 1, 0], queue[last - 1, 1])
  way = []
  row, column = start
  while True:
    way.append((row, column))
    before = came[row, column]
    if before < 0:
      break
    row, column = before // columns, before % columns
  return numpy.array(way)


def leaksOf(area, within):
  """The sides of the window the area runs out of, each with the share of it that is open."""
  sides = {"left": (area[:, 0:2].any(axis=1), within[:, 0]), "right": (area[:, -2:].any(axis=1), within[:, -1]),
    "top": (area[0:2].any(axis=0), within[0]), "bottom": (area[-2:].any(axis=0), within[-1])}
  return {side: round(float(open_.mean()), 2) for side, (open_, let) in sides.items() if (open_ & let).any()}


def commonColours(picture, count):
  """The few colours a piece of a picture is made of, dark ones first, each with its share."""
  pixels = cv2.cvtColor(picture[..., :3].astype(numpy.float32), cv2.COLOR_RGB2LAB).reshape(-1, 3)
  sample = pixels[numpy.random.default_rng(1).integers(0, len(pixels), min(len(pixels), 60000))]
  cv2.setRNGSeed(1)
  _, kinds, middles = cv2.kmeans(sample, count, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 60, 0.05), 4, cv2.KMEANS_PP_CENTERS)
  order = numpy.argsort(middles[:, 0])
  return cv2.cvtColor(middles[order][None], cv2.COLOR_LAB2RGB)[0].clip(0, 1), numpy.bincount(kinds[:, 0], minlength=count)[order] / len(sample)


class Tone(models.Strict):
  """One tone of a thing: its colours in the reference, as "#rrggbb" or as places "x,y" to read them at; without any it is
  what the thing closes in of its surroundings' colours, such as leaves before a meadow of their green. style is what it
  is painted with, its own name if left out; one that is not there yet is made with the colour found."""
  id: models.Name
  like: list[str] = []
  style: models.Name | None = None


class Take(models.Strict):
  """Takes one thing from a reference as it lies there: the piece or pieces of its tones that points point at, or all of
  them in a window [left, top, width, height] or an outline drawn round it. tones are given from the lowest to the uppermost.
  leaveOut are colours of what lies next to it, tolerance how far a colour may be off (12 is a clear step), bridge the
  widest gap in the ink round it that is no way out, or the widest by which what it closes in is still closed in, or with ink
  the widest gap a line is drawn through. detail is how far
  the curves may stray, least the smallest piece in square units. fringe is how many of
  the picture's pixels it takes to pass from one colour to the next, more where its edges are soft: no tone is made of that. hand
  is the smallest thing one would draw by hand, in units: what is smaller goes to the tone round it, and detail and least follow from it. straight
  goes from corner to corner instead of in curves. ink
  takes lines instead of areas. open names sides of
  the window where the thing goes on beyond it; elsewhere it is refused when it runs out there. behind names
  things drawn already that stand before this one: under them it goes on as it is beside them. solid fills what it closes
  in with the nearest of its tones: a stone has no holes."""
  do: Literal["take"]
  at: Annotated[str, Field(min_length=1)]
  reference: models.Name
  tones: Annotated[list[Tone], Field(min_length=1)]
  points: list[str] = []
  window: tuple[models.Finite, models.Finite, models.Size, models.Size] | None = None
  outline: str | None = None
  leaveOut: list[str] = []
  tolerance: Annotated[float, Field(gt=0, le=60)] = 12
  bridge: models.NotNegative = 0
  detail: models.Size | None = None
  least: models.NotNegative | None = None
  fringe: Annotated[float, Field(ge=0, le=12)] = 1.3
  hand: models.Size | None = None
  straight: bool = False
  ink: bool = False
  open: list[Literal["left", "right", "top", "bottom"]] = []
  behind: list[str] = []
  solid: bool = False
  most: Annotated[int, Field(ge=1, le=300)] = 40
  before: models.Name | None = None


def placed(text):
  place = parsePlace(text)
  if place.point is not None or place.line is not None:
    raise DrawingError(f"a place in a reference is x,y in units, got {text!r}")
  return numpy.array(place.offset, float)


def takenFrom(library, change):
  """([(tone, its shapes in units, its colour)], what is to be told, the window taken from)."""
  reference, scale = library.reference(change.reference), library.reference(change.reference).pixelsPerUnit
  if (change.window is None) == (change.outline is None):
    raise DrawingError(f"{change.at}: give a window or an outline round the thing")
  if change.ink and change.hand:
    raise DrawingError(f"{change.at}: hand is for areas; of ink, least is the smallest piece")
  if change.outline is not None:
    around = numpy.array([placed(word.removesuffix("!")) for word in change.outline.split()])
  else:
    left, top, width, height = change.window
    around = numpy.array([[left, top], [left + width, top], [left + width, top + height], [left, top + height]])
  there = reference.pixelsOf(around)
  low = numpy.floor(there.min(axis=0)).astype(int).clip(0, None)
  high = numpy.minimum(numpy.ceil(there.max(axis=0)).astype(int), reference.size)
  if (high - low).min() < 4:
    raise DrawingError(f"{change.at}: the window lies outside the reference {change.reference}")
  # An outline is cut along the picture's own edge a pixel outside it, so that it cuts nothing there.
  picture = library.mediaPicture(reference.media)
  view = View(picture, low, high, there if change.outline is not None else None)

  def coloursOf(texts):
    return [labOf([int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)])[0] if text.startswith("#") else
      colourAt(picture, reference.pixelsOf(placed(text))) for text in texts]
  points = numpy.array([(reference.pixelsOf(placed(text)) - low) * enlarged for text in change.points]) if change.points else None
  hand = (change.hand or 0) * scale
  detail, least = (change.detail * scale if change.detail else max(0.4, hand * 0.4)), (change.least * scale ** 2 if change.least is not None else max(5, hand ** 2))
  take = strokesTaken if change.ink else shapesTaken
  tones, area = take(view, [coloursOf(tone.like) for tone in change.tones], coloursOf(change.leaveOut), change.tolerance, points,
    change.bridge * scale * enlarged, detail, least, change.fringe, hiddenBy(library, change, reference, view), change.solid, hand, change.straight)
  count = sum(map(len, tones))
  if not count:
    raise DrawingError(f"{change.at}: nothing in the window is of these colours")
  told = checkedFor(change, view, area, count)
  digits = math.ceil(math.log10(10 * scale))
  made = [(tone, [written for shape in shapes if (written := writtenOf(shape, reference, digits, scale))], colourOf(view, area, coloursOf(tone.like), index, tones))
    for index, (tone, shapes) in enumerate(zip(change.tones, tones))]
  told += [f"{change.at}: " + ", ".join(f"{tone.id} {len(shapes)} {'line' if change.ink else 'shape'}{'' if len(shapes) == 1 else 's'} of "
    f"{sum(len(shape.places) for shape in shapes)} knots" for tone, shapes, _ in made)]
  corners = numpy.array([reference.unitsOf(corner) for corner in (low, high)])
  return made, told, [*corners[0].tolist(), *(corners[1] - corners[0]).tolist()]


def writtenOf(shape, reference, digits, scale):
  """A shape as it is written, in units: of knots that rounding lays on one place the first stays, and what has too few left for an area or a line is none."""
  places = numpy.round(reference.unitsOf(shape.places), digits)
  apart = numpy.any(places != numpy.roll(places, 1, axis=0), axis=1)
  if shape.widths is not None:
    apart[0] = True
  if apart.sum() < (3 if shape.widths is None else 2):
    return None
  return Taken(places[apart], numpy.asarray(shape.corners)[apart], shape.widths and [[share, round(width / scale, 2)] for share, width in shape.widths])


def hiddenBy(library, change, reference, view):
  """What of the view the things named in behind cover, and a little round them."""
  if not change.behind:
    return None
  mask = numpy.zeros(view.within.shape, numpy.uint8)
  for address in change.behind:
    for ring in ringsOf(library, address):
      cv2.fillPoly(mask, [numpy.round((reference.pixelsOf(ring) - view.low) * enlarged * 16).astype(numpy.int32)], 1, shift=4)
  return grownAlike(mask > 0, 1.5 * enlarged) if mask.any() else None


def ringsOf(library, address):
  """The outer shape of a thing drawn already: a part's own, or that of a mark of a landscape."""
  if not address.startswith("landscapes."):
    return [ring for shape in library.shapes(address, [], {}, 0.2) for ring in shape.rings]
  name, _, rest = address.removeprefix("landscapes.").partition(".")
  words = rest.split(".")
  part = next((part for part in library.landscape(name).parts if len(words) == 4 and part.id == words[1]), None)
  mark = next((mark for mark in part.marks if mark.id == words[3]), None) if part else None
  if mark is None or mark.kind != "drawn":
    raise DrawingError(f"{address}: behind names parts, or drawn marks as in landscapes.hill.parts.near.marks.stone")
  return [curvedThrough(outline, True, mark.curved) for layer in mark.layers for outline in library.outlinesOf(layer)]


def checkedFor(change, view, area, count):
  told = []
  if change.outline is None:
    leaks = {side: share for side, share in leaksOf(area, view.within).items() if side not in change.open}
    if leaks:
      raise DrawingError(f"{change.at}: it runs out of the window at the {' and the '.join(f'{side} ({share:.0%} of it)' for side, share in leaks.items())}: "
        "it leaks into its neighbour or goes on there. Name the neighbour's colours in leaveOut, lower tolerance, bridge the gaps "
        "in its ink, point at it with points, or, if it does go on, name the side in open")
  else:
    rim = area & ~ndimage.binary_erosion(area)
    cut = rim & ~ndimage.binary_erosion(view.within, iterations=2)
    share = cut.sum() / max(rim.sum(), 1)
    if share > 0.03:
      told.append(f"{change.at}: {share:.0%} of its edge is where your outline cuts it, not where the picture ends it")
  if count > change.most:
    raise DrawingError(f"{change.at}: that is {count} pieces, and one thing has at most {change.most}: point at the pieces that are meant, "
      "raise least, take fewer tones or one thing at a time; most allows more where a thing really has them")
  return told


def colourOf(view, area, colours, index, tones):
  """The colour a tone is painted with: the middle of what is there of it."""
  if colours:
    near = area & (view.awayFrom(colours) < 9)
    middle = numpy.median(view.lab[near], axis=0) if near.any() else colours[0]
  else:
    middle = numpy.median(view.lab[area], axis=0)
  rgb = cv2.cvtColor(middle.reshape(1, 1, 3).astype(numpy.float32), cv2.COLOR_LAB2RGB)[0, 0].clip(0, 1)
  return "#" + "".join(f"{round(float(value) * 255):02x}" for value in rgb)


def knotTexts(shape):
  return [f"{x:g},{y:g}{'!' if corner else ''}" for (x, y), corner in zip(shape.places.tolist(), shape.corners)]


def ofTone(name, tone):
  return re.fullmatch(rf"{tone}\d*", name) is not None


def takenIntoPart(part, change, made):
  """Puts what was taken into a part, as its file holds it: a path and a mark for each shape."""
  marks = []
  for tone, shapes, _ in made:
    for name in [name for name in part["paths"] if ofTone(name, tone.id)]:
      del part["paths"][name]
    part["marks"] = [mark for mark in part["marks"] if not ofTone(mark["id"], tone.id)]
    for index, shape in enumerate(shapes):
      name = tone.id if index == 0 else f"{tone.id}{index + 1}"
      part["paths"][name] = {"knots": knotTexts(shape), "closed": shape.widths is None}
      style = tone.style or tone.id
      marks.append({"id": name, "kind": "fill", "within": [name], "style": style} if shape.widths is None else {"id": name,
        "kind": "stroke", "along": [name], "widths": shape.widths, "style": style})
  ids = [mark["id"] for mark in part["marks"]]
  if change.before is not None and change.before not in ids:
    raise DrawingError(f"{change.at} has no mark {change.before}; it has {', '.join(ids) or 'none'}")
  place = ids.index(change.before) if change.before else len(ids)
  part["marks"][place:place] = marks


def takenIntoMark(mark, change, made, folder):
  """A landscape's mark drawn from what was taken; how it stands and sways stays."""
  if change.ink:
    raise DrawingError(f"{change.at}: a landscape's mark takes areas; ink is for the lines of a part")
  for field in set(mark) - set(Drawn.model_fields):
    del mark[field]
  mark["kind"] = "drawn"
  mark["layers"] = [{"colour": tone.style or tone.id, "taken": kept(folder, "\n".join(" ".join(knotTexts(shape)) for shape in
    shapes).encode(), ".txt")} for tone, shapes, _ in
    made if shapes]


def widthPairs(widths):
  """The widths as few pairs as tell them, the greatest strays kept."""
  smooth = numpy.convolve(numpy.pad(widths, 2, mode="edge"), numpy.ones(5) / 5, "valid")
  shares = numpy.linspace(0, 1, len(smooth))
  kept = [0, len(smooth) - 1]
  while len(kept) < mostPairs:
    strays = numpy.abs(smooth - numpy.interp(shares, shares[kept], smooth[kept]))
    worst = int(strays.argmax())
    if strays[worst] < 0.08 * max(float(smooth.max()), 1e-6):
      break
    kept = sorted([*kept, worst])
  return [[round(float(shares[index]), 3), round(float(smooth[index]), 2)] for index in kept]
