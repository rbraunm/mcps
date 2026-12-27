"""Lines laid by hand and then drawn onto a reference: the artist says which line it is and about where it runs, and the
picture says exactly where its ink lies and how wide it is, or where two colours meet."""
import dataclasses

import numpy

from artwork.curves import DrawingError, lineThrough

rounds, spots = 4, 72
turnCost = 0.6
mostPairs = 9


@dataclasses.dataclass(frozen=True)
class Fitted:
  positions: list
  widths: list
  strayed: float
  clear: float


def brightnessAt(picture, points):
  """The picture's lightness at places in its pixels, between pixels joined evenly; beyond its edge the edge goes on."""
  height, width = picture.shape
  across = numpy.clip(points[..., 0] - 0.5, 0, width - 1.001)
  down = numpy.clip(points[..., 1] - 0.5, 0, height - 1.001)
  left, top = across.astype(int), down.astype(int)
  right, low = across - left, down - top
  return ((picture[top, left] * (1 - right) + picture[top, left + 1] * right) * (1 - low)
    + (picture[top + 1, left] * (1 - right) + picture[top + 1, left + 1] * right) * low)


def bestTrack(scores, step):
  """The offset at each spot along the line that keeps to the strongest score without jumping."""
  count, offsets = scores.shape
  jumps = turnCost * ((numpy.arange(offsets)[:, None] - numpy.arange(offsets)[None]) * step) ** 2
  total, came = scores[0].copy(), numpy.zeros((count, offsets), int)
  for spot in range(1, count):
    ways = total[None] - jumps
    came[spot] = ways.argmax(1)
    total = scores[spot] + ways.max(1)
  track = [int(total.argmax())]
  for spot in range(count - 1, 0, -1):
    track.append(int(came[spot, track[-1]]))
  return numpy.array(track[::-1])


def found(line, picture, reference, reach, what):
  """Where the ink or the edge runs beside a line: the offset, width and clearness at each of its spots."""
  shares = numpy.linspace(0, 1, spots)
  points = numpy.array([line.at(share) for share in shares])
  directions = line.directions()
  headings = numpy.stack([numpy.interp(shares, line.shares, directions[:, axis]) for axis in (0, 1)], axis=1)
  headings /= numpy.hypot(*headings.T)[:, None]
  normals = numpy.stack([-headings[:, 1], headings[:, 0]], axis=1)
  step = 0.25 / reference.pixelsPerUnit
  # The profile reaches further than the line may go, to see what lies on both sides of the ink.
  wide = int(numpy.ceil((reach + 4 / reference.pixelsPerUnit) / step))
  offsets = numpy.arange(-wide, wide + 1) * step
  places = (points[:, None] + normals[:, None] * offsets[None, :, None]) * reference.pixelsPerUnit + reference.origin
  light = brightnessAt(picture, places)
  allowed = numpy.abs(offsets) <= reach
  if what == "edge":
    span = 4
    scores = numpy.zeros_like(light)
    scores[:, span:-span] = numpy.abs(light[:, 2 * span:] - light[:, :-2 * span])
  else:
    before = numpy.maximum.accumulate(light, axis=1)
    after = numpy.maximum.accumulate(light[:, ::-1], axis=1)[:, ::-1]
    base = numpy.minimum(before, after)
    scores = base - light
  smooth = numpy.apply_along_axis(lambda row: numpy.convolve(row, [0.25, 0.5, 0.25], "same"), 1, scores)
  track = bestTrack(numpy.where(allowed, smooth * 10, -1e3), step / reach * 4)
  rows = numpy.arange(spots)
  clear = smooth[rows, track]
  centres, widths = offsets[track].copy(), numpy.zeros(spots)
  if what == "ink":
    darkest = numpy.percentile(picture, 1)
    for row in rows:
      peak = scores[row, track[row]]
      first = last = track[row]
      while first > 0 and scores[row, first - 1] > peak * 0.35:
        first -= 1
      while last < len(offsets) - 1 and scores[row, last + 1] > peak * 0.35:
        last += 1
      part = scores[row, first:last + 1]
      if part.sum() > 0:
        centres[row] = (offsets[first:last + 1] * part).sum() / part.sum()
      room = max(base[row, track[row]] - darkest, 0.05)
      widths[row] = scores[row, max(first - 3, 0):last + 4].sum() * step / room
  return points, normals, centres, widths, clear


def fitted(knots, positions, held, closed, picture, reference, reach, what, tolerance):
  """Moves the knots that are not held so that the line lies on what the picture shows within reach of it."""
  start = numpy.array(positions, float)
  now, free = start.copy(), [index for index in range(len(knots)) if not held[index]]
  if not free:
    raise DrawingError("every knot of the line stands on a landmark or another line, which a fit leaves where they are")

  def lineAt(places):
    return lineThrough(knots, places, closed, tolerance)
  for turn in range(rounds):
    line = lineAt(now)
    points, normals, centres, widths, clear = found(line, picture, reference, reach / (1 + turn), what)
    weights = clear / (clear + 0.12)
    shares = numpy.linspace(0, 1, spots)

    def offsetsOf(places):
      moved = lineAt(places)
      return ((numpy.array([moved.at(share) for share in shares]) - points) * normals).sum(1)
    base, nudge = offsetsOf(now), 0.05
    slopes = numpy.zeros((spots, 2 * len(free)))
    for column in range(2 * len(free)):
      nudged = now.copy()
      nudged[free[column // 2], column % 2] += nudge
      slopes[:, column] = (offsetsOf(nudged) - base) / nudge
    # What the picture does not say, such as where along the line a knot sits, stays as the artist put it.
    firm = 0.02 * numpy.eye(2 * len(free))
    change = numpy.linalg.solve(slopes.T @ (slopes * weights[:, None]) + firm, slopes.T @ (weights * (centres - base)))
    now[free] += numpy.clip(change.reshape(-1, 2), -reach, reach)
  line = lineAt(now)
  points, normals, centres, widths, clear = found(line, picture, reference, max(reach / rounds, 1.5
    / reference.pixelsPerUnit), what)
  return Fitted(list(now), widthPairs(line, widths), float(numpy.average(numpy.abs(centres), weights=clear + 1e-6)),
    float(numpy.median(clear)))


def widthPairs(line, widths):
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


def lightnessOf(picture):
  return picture[..., :3] @ numpy.array([0.299, 0.587, 0.114])
