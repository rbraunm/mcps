"""Rim detection, the circle fit, its refusals, and the disc cut, on synthetic coins of known geometry. Nothing is
replaced."""
import math
import re
import unittest

import numpy

import syntheticImages
from comfyuiClient import discDetection

advice = "pass circle=\\[cx, cy, r\\] in source pixels"


class DiscDetectionTests(unittest.TestCase):
  def assertCircleNear(self, found, expected, tolerance):
    self.assertEqual([abs(value - target) <= tolerance for value, target in zip(found, expected)], [True] * 3,
      f"found {found}, expected {expected}")

  def testAnOffCentreCoinWithAnOffsetShadowGivesItsRimCircle(self):
    cases = [(512, (250.3, 262.7), 180.4, (12, 16), 0.12), (512, (256.0, 256.0), 200.0, (-14, 10), 0.11),
      (1024, (520.2, 498.6), 400.5, (20, 26), 0.12)]
    for side, centre, radius, shadowOffset, residual in cases:
      with self.subTest(side=side, centre=centre):
        detection = discDetection.findDisc(syntheticImages.coin(side, centre, radius, shadowOffset))
        self.assertCircleNear(detection["circle"], (*centre, radius), 0.1)
        self.assertEqual((round(detection["residual"], 2), detection["rimCoverage"]), (residual, 1.0))

  def testACoinOnBlackWhiteGreyOrTransparentGroundGivesItsRimCircle(self):
    for ground, shadowOffset in (((0, 0, 0), None), (None, None), ((1, 1, 1), (12, 16)), ((0.5, 0.5, 0.5), (12, 16))):
      with self.subTest(ground=ground):
        detection = discDetection.findDisc(syntheticImages.coin(512, (250.3, 262.7), 180.4, shadowOffset, ground=ground))
        self.assertCircleNear(detection["circle"], (250.3, 262.7, 180.4), 0.1)
        self.assertEqual((round(detection["residual"], 2), detection["rimCoverage"]), (0.12, 1.0))

  def testEllipsesOfNinetyThreePercentAndNarrowerAreRefused(self):
    for verticalScale in (0.93, 0.85):
      with self.subTest(verticalScale=verticalScale), self.assertRaises(ValueError) as raised:
        discDetection.findDisc(syntheticImages.coin(512, (256, 256), 200, (12, 16), verticalScale=verticalScale))
      self.assertRegex(str(raised.exception), re.compile(r"no clean disc: the rim of the fitted circle \[[\d.]+, "
        rf"[\d.]+, [\d.]+\] was found on \d+% of it, under 85%; {advice}"))

  def testANearlyRoundCoinIsCutAtItsMeanRadius(self):
    detection = discDetection.findDisc(syntheticImages.coin(512, (256, 256), 200, (12, 16), verticalScale=0.98))
    self.assertCircleNear(detection["circle"], (256, 256, 198), 0.5)

  def testAnImageOfOneColourIsRefused(self):
    with self.assertRaises(ValueError) as raised:
      discDetection.findDisc(numpy.full((64, 64, 4), 0.5))
    self.assertEqual(str(raised.exception), "no clean disc: the image is all background; pass circle=[cx, cy, r] in "
      "source pixels")

  def testADiscDarkerThanItsGroundHasNoRimEdgeAndIsRefused(self):
    rows, columns = numpy.mgrid[0:256, 0:256] + 0.5
    rgba = numpy.ones((256, 256, 4))
    rgba[..., :3] = 0.8
    rgba[numpy.hypot(columns - 128, rows - 128) <= 80, :3] = 0.3
    with self.assertRaises(ValueError) as raised:
      discDetection.findDisc(rgba)
    # With no edge anywhere, every candidate centre scores 0 and the search keeps its first, top-left one.
    self.assertEqual(str(raised.exception), "no clean disc: no rim edge between 0.2 and 0.5 of the frame's short side "
      "around the best centre found, (102.4, 102.4); pass circle=[cx, cy, r] in source pixels")

  def testACircleOfNonFiniteNumbersIsRefused(self):
    refusals = []
    for circle in ((math.nan, 50.0, 20.0), (50.0, 50.0, math.inf)):
      with self.assertRaises(ValueError) as raised:
        discDetection.requireInside(circle, (100, 100))
      refusals.append(str(raised.exception))
    self.assertEqual(refusals, ["the circle [nan, 50.0, 20.0] must be finite numbers",
      "the circle [50.0, 50.0, inf] must be finite numbers"])

  def testACoinRunningPastTheImageIsRefused(self):
    with self.assertRaises(ValueError) as raised:
      discDetection.findDisc(syntheticImages.coin(512, (256.0, 236.0), 245.0, (0, 0)))
    self.assertRegex(str(raised.exception),
      re.compile(r"the circle \[25[56]\.\d, 23[56]\.\d, 24[45]\.\d\] does not lie inside the 512x512 image"))

  def testCircleCoverageSumsToTheDiscsArea(self):
    coverage = discDetection.circleCoverage((200, 160), (90.3, 81.7, 60.2))
    self.assertEqual((round(float(coverage.sum()) / (math.pi * 60.2 ** 2), 3), float(coverage[81, 90]),
      float(coverage[0, 0]), bool(((coverage > 0) & (coverage < 1)).any())), (1.0, 1.0, 0.0, True))

  def testTheCutHoldsTheDiscCentredAtTheSizeLessTheMargins(self):
    rgba = syntheticImages.coin(512, (250.0, 262.0), 180.0, (12, 16))
    cut = discDetection.cutDisc(rgba, (250.0, 262.0, 180.0), 64, 2)
    alpha = cut[..., 3]
    rows, columns = numpy.mgrid[0:64, 0:64] + 0.5
    centreX, centreY = float((alpha * columns).sum() / alpha.sum()), float((alpha * rows).sum() / alpha.sum())
    self.assertEqual((cut.shape, round(float(alpha.sum()) / (math.pi * 30 ** 2), 2), round(centreX, 2), round(centreY, 2)),
      ((64, 64, 4), 1.0, 32.0, 32.0))
    self.assertEqual((float(alpha[0, 0]), float(alpha[63, 63]), float(alpha[32, 0]), float(alpha[32, 32])),
      (0.0, 0.0, 0.0, 1.0))

  def testAFlatColourStaysExactUpToTheCutsEdge(self):
    rgba = numpy.ones((1024, 1024, 4))
    rgba[..., :3] = numpy.array([153, 102, 51]) / 255
    quantized = numpy.round(discDetection.cutDisc(rgba, (512.0, 512.0, 500.0), 128, 1) * 255).astype(int)
    visible = quantized[..., 3] > 0
    self.assertEqual((numpy.unique(quantized[visible][:, :3], axis=0).tolist(), bool((quantized[visible][:, 3] < 255).any())),
      ([[153, 102, 51]], True))

  def testTheCutKeepsTheCoinsColours(self):
    rgba = syntheticImages.coin(512, (256.0, 256.0), 200.0, (12, 16))
    cut = discDetection.cutDisc(rgba, (256.0, 256.0, 200.0), 128, 1)
    self.assertEqual(cut[64, 64, :3].round(2).tolist(), [0.75, 0.6, 0.2])


if __name__ == "__main__":
  unittest.main()
