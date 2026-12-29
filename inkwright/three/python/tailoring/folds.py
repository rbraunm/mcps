import numpy

finest = 0.012


class Fold:
  """A groove in cloth with straight sides: widest at its mouth, running out in a point at its tip.
  Places are (u, v) on a piece of the garment; widths are shares of the piece's girth."""

  def __init__(self, mouth, tip, width, slope, dark):
    self.mouth = numpy.array(mouth, dtype=float)
    self.tip = numpy.array(tip, dtype=float)
    self.width = width
    self.slope = slope
    self.dark = dark


def mirrored(fold):
  return Fold((-fold.mouth[0], fold.mouth[1]), (-fold.tip[0], fold.tip[1]), fold.width, fold.slope, fold.dark)


def readFolds(entries):
  made = []
  for entry in entries:
    fold = Fold(entry["mouth"], entry["tip"], entry["width"], entry["slope"], entry["dark"])
    made.append(fold)
    if entry["mirror"]:
      made.append(mirrored(fold))
  return made


def carve(u, v, girth, length, folds):
  """How deep the folds go at each place and how much they darken it. girth is the piece's girth at each place, length
  its length, both in metres; u runs round the piece and wraps at 1."""
  depth = numpy.zeros_like(u)
  bias = numpy.zeros_like(u)
  for fold in folds:
    girthAt = numpy.interp([fold.mouth[1], fold.tip[1]], *girthCurve(v, girth))
    middleGirth = girthAt.mean()
    aim = numpy.array([(fold.tip[0] - fold.mouth[0]) * middleGirth, (fold.tip[1] - fold.mouth[1]) * length])
    reach = numpy.linalg.norm(aim)
    aim /= reach
    turn = (u - fold.mouth[0] + 0.5) % 1.0 - 0.5
    along = turn * middleGirth * aim[0] + (v - fold.mouth[1]) * length * aim[1]
    sideways = numpy.abs(-turn * girth * aim[1] + (v - fold.mouth[1]) * length * aim[0])
    share = numpy.clip(along / reach, 0.0, 1.0)
    half = fold.width * girthAt[0] / 2 * (1 - share)
    before = numpy.clip(1 + along / (fold.width * girthAt[0] / 2), 0.0, 1.0)
    inside = numpy.clip(half - sideways, 0.0, None) * before
    depth = numpy.maximum(depth, inside * fold.slope)
    fraction = inside / numpy.maximum(half, finest)
    bias = numpy.minimum(bias, -fold.dark * fraction)
  return depth, bias


def girthCurve(v, girth):
  order = numpy.argsort(v)
  return v[order], girth[order]


def pleats(count, seed, front, starts, width, slope, dark):
  """Folds that open from under a belt to the hem: count of them round the skirt, clear of the front strip."""
  random = numpy.random.default_rng(seed)
  shares = random.uniform(0.7, 1.3, count)
  edges = numpy.concatenate([[0.0], numpy.cumsum(shares) / shares.sum()])
  made = []
  for index in range(count):
    left, right = (front + edge * (1 - 2 * front) for edge in edges[index:index + 2])
    place = (left + right) / 2
    start = starts[index % len(starts)]
    lean = random.uniform(-0.15, 0.15) * (right - left)
    made.append(Fold((place, 1.0), (place + lean, start), (right - left) * width, slope, dark))
  return made
