"""Living fire: it repeats after its cycle, goes the way it is told, trails behind what moves, and goes out."""
import unittest

import numpy

from artwork.evaluation import upright
from artwork.fire import Fire
from artwork.models import Fire as Recipe

bar = numpy.array([[0.0, 0], [300, 0], [300, 24], [0, 24]])
still = lambda seconds: upright


def burning(**given):
  return Fire(Recipe(shapes=["0,0! 300,0! 300,24! 0,24!"], size=120, tones=["outer", "inner"], cycle=8, seed=3, **given), [bar])


def boxOf(drawing):
  points = numpy.concatenate([ring for _, rings in drawing for ring in rings])
  return points.min(axis=0), points.max(axis=0)


class LivingFire(unittest.TestCase):
  def testTheDrawingAfterTheCycleIsTheFirstAgainAndTheOneBetweenIsNot(self):
    fire = burning()
    first, between, after = (fire.drawing(number, 1.0, still, 1.0) for number in (2, 5, 10))
    flat = lambda drawing: numpy.concatenate([ring.ravel() for _, rings in drawing for ring in rings])
    numpy.testing.assert_array_equal(flat(first), flat(after))
    self.assertFalse(numpy.array_equal(flat(first), flat(between)))

  def testTonguesGoTheWayTheFireIsTold(self):
    log = numpy.array([[0.0, 0], [300, 0], [300, 70], [0, 70]])

    def reached(outline, **given):
      """The box of all drawings of a cycle: left, top, right, bottom."""
      fire = Fire(Recipe(shapes=["0,0! 300,0! 300,70! 0,70!"], size=120, tones=["outer", "inner"], cycle=8, seed=3, **given), [outline])
      lows, highs = zip(*(boxOf(fire.drawing(number, 1.0, still, 1.0)) for number in range(8)))
      return *numpy.min(lows, axis=0), *numpy.max(highs, axis=0)
    _, top, _, bottom = reached(log)
    self.assertLess(top, -60)
    self.assertGreater(-top, 2.5 * (bottom - 70))
    left, _, right, _ = reached(log, towards=0)
    self.assertGreater(right - 300, 4 * -left)
    # A slender thing burns on its back alone.
    _, top, _, bottom = reached(bar)
    self.assertLess(top, -40)
    self.assertLess(bottom - 24, 8)

  def testWhatHasRisenStaysWhereTheFireWasThen(self):
    moving = lambda seconds: numpy.array([[1.0, 0, 900 * seconds], [0, 1.0, 0]])
    (left, _), (right, _) = boxOf(burning().drawing(3, 1.0, moving, 1.0))
    (leftStill, _), (rightStill, _) = boxOf(burning().drawing(3, 1.0, still, 1.0))
    self.assertLess(left, leftStill - 60)
    self.assertGreater(leftStill - left, 4 * (right - rightStill))

  def testNothingIsLeftOfAFireThatIsOut(self):
    self.assertEqual(burning().drawing(3, 0.0, still, 1.0), [])


if __name__ == "__main__":
  unittest.main()
