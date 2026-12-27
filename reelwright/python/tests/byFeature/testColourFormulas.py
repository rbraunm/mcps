"""The colour formulas by themselves, against numbers worked out here from what each is said to do: no picture and no
ffmpeg."""
import colorsys
import unittest
from fractions import Fraction

import numpy

from videoEdit import colourFormulas as formulas

grey = lambda *levels: numpy.repeat(numpy.array(levels, dtype=numpy.float64), 3).reshape(-1, 3)
colours = numpy.random.default_rng(4).uniform(0, 1, (500, 3))


class FormulaTests(unittest.TestCase):
  def assertAlike(self, found, wanted, digits=9):
    numpy.testing.assert_allclose(numpy.asarray(found), numpy.asarray(wanted), atol=10 ** -digits, rtol=0)

  def testHueAndSaturationAreThoseOfTheHexagon(self):
    wanted = [colorsys.rgb_to_hsv(*colour) for colour in colours]
    self.assertAlike(formulas.hueOf(colours), [360 * hue for hue, _, _ in wanted], 6)
    self.assertAlike(formulas.saturationOf(colours), [saturation for _, saturation, _ in wanted])

  def testASmoothCurvePassesItsPointsNeverOvershootsAndIsTheStraightLineBetweenTwo(self):
    points = [[Fraction(0), Fraction(10)], [Fraction(60), Fraction(20)], [Fraction(100), Fraction(180)], [Fraction(255), Fraction(200)]]
    at = lambda *levels: formulas.curved(numpy.array(levels) / 255, points, True) * 255
    self.assertAlike(at(0, 60, 100, 255), [10, 20, 180, 200])
    everywhere = at(*range(256))
    self.assertTrue((numpy.diff(everywhere) >= 0).all() and everywhere.min() == 10 and everywhere.max() == 200)
    # Where the straight curve turns a corner the smooth one does not: its slope either side of a point is one.
    slopes = numpy.diff(at(59.9, 60, 60.1))
    self.assertAlmostEqual(float(slopes[0]), float(slopes[1]), 2)
    line = [[Fraction(0), Fraction(0)], [Fraction(255), Fraction(128)]]
    self.assertAlike(formulas.curved(colours, line, True), colours * 128 / 255)

  def testTintAtOneTakesASixthOffGreenAndNothingAtNone(self):
    self.assertAlike(formulas.balanced(grey(0.5), 0, 1), [[0.5 * 2 ** 0.125, 0.5 * 2 ** -0.25, 0.5 * 2 ** 0.125]])
    self.assertIs(formulas.balanced(colours, 0, 0), colours)

  def testHighlightsBringBackWhatLiesBeyondWhiteAndShadowsLeaveBlackAndWhite(self):
    back = formulas.recovered(grey(0.3, 0.5, 1, 1.5, 3), -1, 0)[:, 0]
    self.assertAlike(back, [0.3, 0.5, 0.75, 0.5 + 1 / 3, 0.5 + 5 / 12])
    opened = formulas.recovered(grey(0, 0.2, 1), 0, 1)[:, 0]
    self.assertAlike(opened, [0, 0.2 + 0.9 * 0.2 * 0.64, 1])
    ramp = grey(*numpy.linspace(0, 1, 200))
    for highlights, shadows in ((-1, -1), (1, 1), (-1, 1), (1, -1)):
      self.assertTrue((numpy.diff(formulas.recovered(ramp, highlights, shadows)[:, 0]) > 0).all(), (highlights, shadows))

  def testLiftLeavesWhiteGainLeavesBlackAndGammaLeavesBoth(self):
    ends, one = grey(0, 1), [1, 1, 1]
    self.assertAlike(formulas.wheeled(ends, [0.1, 0, -0.1], one, one), [[0.1, 0, -0.1], one])
    self.assertAlike(formulas.wheeled(ends, [0, 0, 0], one, [1.2, 1, 0.8]), [[0, 0, 0], [1.2, 1, 0.8]])
    self.assertAlike(formulas.wheeled(grey(0, 0.25, 1), [0, 0, 0], [2, 1, 0.5], one), [[0, 0, 0], [0.5, 0.25, 0.0625], one])

  def testTurningTheHueKeepsTheBrightnessAndAWholeTurnTheColour(self):
    turned = formulas.turned(colours, 75)
    self.assertAlike(formulas.brightnessOf(turned), formulas.brightnessOf(colours))
    self.assertAlike(formulas.turned(turned, 285), colours, 8)
    self.assertAlike(formulas.turned(grey(0.4), 120), grey(0.4))

  def testVibranceMovesPaleColoursMoreThanFullOnes(self):
    pale, full = numpy.array([[0.5, 0.45, 0.45]]), numpy.array([[0.9, 0.0, 0.0]])
    self.assertAlike(formulas.saturated(full, 1, 1), full)
    y = formulas.brightnessOf(pale)[0]
    self.assertAlike(formulas.saturated(pale, 1, 1), y + (pale - y) * (1 + 0.9))

  def testARangesWeightIsOneInsideHalfAtTheMiddleOfItsSoftnessAndNoneBeyond(self):
    hues = numpy.array([colorsys.hsv_to_rgb(hue / 360, 0.8, 0.8) for hue in (240, 259, 269, 279, 300, 60)])
    weights = formulas.rangeWeights(hues, 240, 40, [0, 1], [0, 1], 0.1)
    self.assertAlike(weights, [1, 1, 0.5, 0.0, 0, 0], 1)
    self.assertAlike(weights[2], (lambda z: z * z * (3 - 2 * z))(1 - 9 / 18), 6)
    # A hue about red lies on both sides of 0 degrees.
    self.assertAlike(formulas.rangeWeights(numpy.array([colorsys.hsv_to_rgb(hue, 1, 1) for hue in (0.98, 0.02, 0.1)]), 0, 40,
      [0, 1], [0, 1], 0), [1, 1, 0])


if __name__ == "__main__":
  unittest.main()
