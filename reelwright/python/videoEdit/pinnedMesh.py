"""A still bent like a puppet cut out of a sheet: a mesh over what of the picture is not transparent, carried by pins as rigidly
as it can be (Sorkine and Alexa's as-rigid-as-possible surface): every small piece only turns and moves, so nothing swells or
thins where it need not, and what hangs on a pinned hand is the arm before the body.

An ink line is where one thing drawn ends and another begins, so the mesh holds together only loosely across one; where such
a loose place is pulled wide open, it parts. Of parts that come to lie over one another the one nearest to the later pin is in
front."""
import functools

import numpy
from scipy import sparse
from scipy.sparse.linalg import splu

# How many squares of the mesh the frame is high, how many pixels a square of the picture it is made from has, how many rounds
# of turning and moving find the shape, how fast a pin holds, and how much is left of a spring that crosses an ink line.
squaresDown, squarePixels, rounds, hold, loosened = 60, 6, 60, 1000.0, 0.02
parting = 2.0
tilePixels = 32


class Mesh:
  """The mesh of a picture [row, column, 4] of levels that shows a frame of a size, in the frame's pixels."""

  def __init__(self, picture, size):
    self.size, side = size, size[1] / squaresDown
    alpha = picture[..., 3] > 12
    grown = alpha.copy()
    for axis in (0, 1):
      for step in (-1, 1):
        grown |= numpy.roll(alpha, step, axis)
    rows, columns = (-(-length // squarePixels) for length in alpha.shape)
    padded = numpy.zeros((rows * squarePixels, columns * squarePixels), dtype=bool)
    padded[:alpha.shape[0], :alpha.shape[1]] = grown
    filled = padded.reshape(rows, squarePixels, columns, squarePixels).any(axis=(1, 3))
    if not filled.any():
      filled[:] = True
    numbers = numpy.full((rows + 1, columns + 1), -1)
    used = numpy.zeros((rows + 1, columns + 1), dtype=bool)
    down, across = numpy.nonzero(filled)
    for y, x in ((0, 0), (0, 1), (1, 0), (1, 1)):
      used[down + y, across + x] = True
    numbers[used] = numpy.arange(used.sum())
    lines, places = numpy.nonzero(used)
    self.side, self.rest = side, numpy.stack([places, lines], axis=1) * side
    corner = lambda y, x: numbers[down + y, across + x]
    even = ((down + across) % 2 == 0)[:, None]
    first = numpy.where(even, numpy.stack([corner(0, 0), corner(0, 1), corner(1, 1)], 1), numpy.stack([corner(0, 0), corner(0, 1), corner(1, 0)], 1))
    second = numpy.where(even, numpy.stack([corner(0, 0), corner(1, 1), corner(1, 0)], 1), numpy.stack([corner(0, 1), corner(1, 1), corner(1, 0)], 1))
    self.triangles = numpy.concatenate([first, second])
    self.squares = {(int(y), int(x)): tuple(int(corner(*way)[place]) for way in ((0, 0), (0, 1), (1, 0), (1, 1))) for place, (y, x) in
      enumerate(zip(down, across))}
    pairs = numpy.sort(numpy.concatenate([self.triangles[:, [0, 1]], self.triangles[:, [1, 2]], self.triangles[:, [2, 0]]]), axis=1)
    self.pairs = numpy.unique(pairs, axis=0)
    self.weights = numpy.where(self.crossed(picture), loosened, 1.0)

  def crossed(self, picture):
    """Which edges of the mesh run over an ink line: something much darker lies between their ends."""
    light = picture[..., :3].astype(float) @ [0.2126, 0.7152, 0.0722] / 255
    light = numpy.where(picture[..., 3] > 12, light, 0.0)
    shares = numpy.linspace(0, 1, 9)[:, None, None]
    ends = self.rest[self.pairs] / self.side * squarePixels
    places = numpy.clip((ends[:, 0] * (1 - shares) + ends[:, 1] * shares).astype(int), 0, [light.shape[1] - 1, light.shape[0] - 1])
    along = light[places[..., 1], places[..., 0]]
    return along[2:-2].min(axis=0) < 0.45 * numpy.minimum(along[:2].max(axis=0), along[-2:].max(axis=0)) - 0.02

  def heldBy(self, point):
    """(the four corners of the mesh's square nearest a point, how much of the point each holds)."""
    place = numpy.array(point) / self.side
    square = min(self.squares, key=lambda found: (found[1] + 0.5 - place[0]) ** 2 + (found[0] + 0.5 - place[1]) ** 2)
    x, y = numpy.clip([place[0] - square[1], place[1] - square[0]], 0, 1)
    return self.squares[square], ((1 - x) * (1 - y), x * (1 - y), (1 - x) * y, x * y)

  @functools.lru_cache(maxsize=16)
  def solver(self, pins):
    """(what solves the mesh for pins resting at their points, the matrix that hands their places to its corners)."""
    count, (one, two), weights = len(self.rest), self.pairs.T, self.weights
    springs = sparse.coo_matrix((numpy.concatenate([weights, weights, -weights, -weights]), (numpy.concatenate([one, two, one, two]),
      numpy.concatenate([one, two, two, one]))), shape=(count, count))
    held = [self.heldBy(pin) for pin in pins]
    holds = sparse.coo_matrix(([share for _, shares in held for share in shares], ([pin for pin in range(len(pins)) for _ in range(4)],
      [corner for corners, _ in held for corner in corners])), shape=(len(pins), count)).tocsr()
    # A piece no pin holds stays where it is.
    return splu((springs + hold * holds.T @ holds + 1e-6 * sparse.identity(count)).tocsc()), hold * holds.T, holds

  def bent(self, pins, stiffness=1.0):
    """The places of the mesh's corners with pins, each (x, y, toX, toY), holding theirs."""
    rest = self.rest
    solve, handed, holds = self.solver(tuple((pin[0], pin[1]) for pin in pins))
    # Where a pin holds the picture is a mean of corners that lies on the mesh; it goes as far as the pin does from there.
    goal = holds @ rest + numpy.array([[pin[2] - pin[0], pin[3] - pin[1]] for pin in pins])
    one, two = self.pairs.T
    edges, weights = rest[one] - rest[two], self.weights
    lengths = numpy.bincount(one, weights * (edges ** 2).sum(1), len(rest)) + numpy.bincount(two, weights * (edges ** 2).sum(1), len(rest))
    still = handed @ goal + 1e-6 * rest
    found = solve.solve(numpy.asarray(still) + self.pulled(numpy.ones(len(rest)), numpy.zeros(len(rest)), edges))
    for _ in range(rounds):
      now = found[one] - found[two]
      along, over = weights * (edges * now).sum(1), weights * (edges[:, 0] * now[:, 1] - edges[:, 1] * now[:, 0])
      cosine, sine = (numpy.bincount(one, part, len(rest)) + numpy.bincount(two, part, len(rest)) for part in (along, over))
      size = numpy.maximum(numpy.hypot(cosine, sine), 1e-12)
      grown = (stiffness + (1 - stiffness) * size / lengths) / size
      found = solve.solve(numpy.asarray(still) + self.pulled(cosine * grown, sine * grown, edges))
    return found

  def pulled(self, cosine, sine, edges):
    """What every corner is pulled by when the springs about each have turned with it."""
    one, two = self.pairs.T
    c, s = (cosine[one] + cosine[two]) / 2 * self.weights, (sine[one] + sine[two]) / 2 * self.weights
    pull = numpy.stack([c * edges[:, 0] - s * edges[:, 1], s * edges[:, 0] + c * edges[:, 1]], axis=1)
    return numpy.stack([numpy.bincount(one, pull[:, axis], len(self.rest)) - numpy.bincount(two, pull[:, axis], len(self.rest)) for axis in (0, 1)], axis=1)

  def drawn(self, pins, stiffness, perPixel):
    """[triangle, 12]: the triangles as the kernel `mesh` takes them, in a picture whose pixel is a perPixel-th of the frame's,
    those in front last."""
    found, (one, two) = self.bent(pins, stiffness), self.pairs.T
    stretched = numpy.hypot(*(found[one] - found[two]).T) / numpy.hypot(*(self.rest[one] - self.rest[two]).T)
    torn = {(int(a), int(b)) for a, b in self.pairs[(stretched > parting) & (self.weights < 1)]}
    triangles = self.triangles
    if torn:
      whole = [not any((min(a, b), max(a, b)) in torn for a, b in ((x, y), (y, z), (z, x))) for x, y, z in triangles.tolist()]
      triangles = triangles[whole]
    middles = self.rest[triangles].mean(axis=1)
    nearest = numpy.argmin(((middles[:, None] - numpy.array([pin[:2] for pin in pins])[None]) ** 2).sum(-1), axis=1)
    triangles = triangles[numpy.argsort(nearest, kind="stable")]
    return numpy.concatenate([found[triangles].reshape(-1, 6), self.rest[triangles].reshape(-1, 6)], axis=1).astype(numpy.float32) * perPixel


def tiled(triangles, size):
  """The lists of the kernel `mesh`: which triangles lie over each square of a picture of a size."""
  across, down = (-(-side // tilePixels) for side in size)
  x, y = triangles[:, 0:6:2], triangles[:, 1:6:2]
  low = numpy.stack([x.min(1), y.min(1)], 1) // tilePixels
  high = numpy.stack([x.max(1), y.max(1)], 1) // tilePixels
  low, high = numpy.clip(low, 0, [across, down]).astype(int), numpy.clip(high, -1, [across - 1, down - 1]).astype(int)
  spans = numpy.maximum(high - low + 1, 0)
  counts = spans[:, 0] * spans[:, 1]
  numbers = numpy.repeat(numpy.arange(len(triangles)), counts)
  inside = numpy.arange(counts.sum()) - numpy.repeat(numpy.cumsum(counts) - counts, counts)
  wide = numpy.repeat(numpy.maximum(spans[:, 0], 1), counts)
  tiles = (numpy.repeat(low[:, 1], counts) + inside // wide) * across + numpy.repeat(low[:, 0], counts) + inside % wide
  order = numpy.argsort(tiles, kind="stable")
  held = numpy.bincount(tiles, minlength=across * down)
  starts = 2 * across * down + numpy.cumsum(held) - held
  return numpy.concatenate([numpy.stack([starts, held], axis=1).ravel(), numbers[order]]).astype(numpy.uint32), across
