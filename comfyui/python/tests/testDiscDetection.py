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
    cases = [(512, (250.3, 262.7), 180.4, (12, 16)), (512, (256.0, 256.0), 200.0, (-14, 10)),
      (1024, (520.2, 498.6), 400.5, (20, 26))]
    for side, centre, radius, shadowOffset in cases:
      with self.subTest(side=side, centre=centre):
        detection = discDetection.findDisc(syntheticImages.coin(side, centre, radius, shadowOffset))
        self.assertCircleNear(detection["circle"], (*centre, radius), 0.1)
        self.assertEqual((detection["residual"] < 0.3, detection["rimCoverage"] > 0.99), (True, True))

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

  def testTheCutKeepsTheCoinsColours(self):
    rgba = syntheticImages.coin(512, (256.0, 256.0), 200.0, (12, 16))
    cut = discDetection.cutDisc(rgba, (256.0, 256.0, 200.0), 128, 1)
    self.assertEqual(cut[64, 64, :3].round(2).tolist(), [0.75, 0.6, 0.2])


if __name__ == "__main__":
  unittest.main()
