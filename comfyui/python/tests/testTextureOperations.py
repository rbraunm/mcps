"""The texture maths on real arrays: seams, wrap-aware resizing, the flatten and the targets, CIELAB and the palette
transfer, guide statistics, normal maps, and transition masks and stitches. Nothing is replaced."""
import unittest

import numpy

from comfyuiClient import textureOperations

quantizationStep = 1 / 255


def periodicNoise(height, width, seed, cutoff=24):
  """Coloured noise in 0-1 that wraps exactly on both axes: a random spectrum on integer frequencies, low-passed."""
  random = numpy.random.default_rng(seed)
  spectrum = random.normal(size=(height, width, 3)) + 1j * random.normal(size=(height, width, 3))
  radius = numpy.hypot(numpy.fft.fftfreq(height)[:, None] * height, numpy.fft.fftfreq(width)[None, :] * width)
  field = numpy.real(numpy.fft.ifft2(spectrum * (1 / (1 + (radius / cutoff) ** 2))[..., None], axes=(0, 1)))
  low, high = field.min(axis=(0, 1)), field.max(axis=(0, 1))
  return (field - low) / (high - low)


def lumaWave(height, width, amplitude, alongRows):
  """A grey texture whose luma is 0.5 + amplitude * sin over one period across the width, or down the height."""
  across = numpy.arange(height if alongRows else width)
  wave = 0.5 + amplitude * numpy.sin(2 * numpy.pi * across / len(across))
  field = numpy.broadcast_to(wave[:, None] if alongRows else wave[None, :], (height, width))
  return numpy.repeat(field[..., None], 3, axis=2).copy()


def withLargeScaleBump(rgb):
  """rgb plus a smooth luma bump of two periods across, which wraps, so it has large-scale shading to flatten."""
  height, width = rgb.shape[:2]
  bump = 0.08 * numpy.sin(2 * numpy.pi * 2 * numpy.arange(width) / width)[None, :] * numpy.ones((height, 1))
  return rgb + bump[..., None]


class SeamTests(unittest.TestCase):
  def testAWrappingWaveScoresUnderTheLimitAndASlopeScoresOverIt(self):
    wave = lumaWave(64, 64, 0.3, False)
    slope = numpy.repeat(numpy.broadcast_to(numpy.linspace(0, 1, 64)[None, :], (64, 64))[..., None], 3, axis=2)
    self.assertEqual((textureOperations.seamRatios(wave)[0] <= 1.5, textureOperations.seamRatios(slope)[0]),
      (True, 63.0))

  def testOnlyTheAxesThatTileCountAsFailures(self):
    ratios = [1.2, 9.0]
    self.assertEqual((textureOperations.seamFailures(ratios, "both"), textureOperations.seamFailures(ratios,
      "horizontal"), textureOperations.seamFailures([None, 1.0], "horizontal")), (["y 9.0"], [], ["x None"]))


class WrapResizeTests(unittest.TestCase):
  def testShiftingTheSourceByOneOutputPixelShiftsTheResultExactly(self):
    source = periodicNoise(64, 128, 1)
    resized = textureOperations.wrapResize(source, (32, 16), "both")
    shifted = textureOperations.wrapResize(numpy.roll(source, (4, 4), axis=(0, 1)), (32, 16), "both")
    # float32 planes inside Pillow round at about 1e-7.
    self.assertLessEqual(float(numpy.abs(shifted - numpy.roll(resized, (1, 1), axis=(0, 1))).max()), 1e-5)

  def testHorizontalTilingWrapsAcrossOnlySoTheBottomEdgeSeesNoTopRows(self):
    source = numpy.zeros((64, 64, 3))
    source[:8] = 1
    resized = textureOperations.wrapResize(source, (16, 16), "horizontal")
    wrapped = textureOperations.wrapResize(source, (16, 16), "both")
    self.assertEqual((float(numpy.abs(resized[-1]).max()), float(wrapped[-1].max()) > 0.01), (0.0, True))


class FinishingTests(unittest.TestCase):
  def setUp(self):
    self.texture = withLargeScaleBump(periodicNoise(128, 128, 2) * 0.4 + 0.3)

  def testTheFlattenScalesLargeScaleDeviationToTheMaximumAsAPureLumaChangeThatKeepsTheWrap(self):
    flattened = textureOperations.flattenLargeScale(self.texture, 0.01)
    change = flattened - self.texture
    rolled = textureOperations.flattenLargeScale(numpy.roll(self.texture, (5, 9), axis=(0, 1)), 0.01)
    lowPart = textureOperations.largeScale(textureOperations.luma(flattened))
    self.assertAlmostEqual(float((lowPart - lowPart.mean()).std()), 0.01, places=12)
    self.assertLessEqual(float(numpy.abs(change[..., 0] - change[..., 2]).max()), 1e-12)
    self.assertLessEqual(float(numpy.abs(rolled - numpy.roll(flattened, (5, 9), axis=(0, 1))).max()), 1e-12)

  def testATextureAlreadyFlatEnoughIsLeftAlone(self):
    flat = periodicNoise(128, 128, 3) * 0.1 + 0.4
    self.assertIs(textureOperations.flattenLargeScale(flat, 0.04), flat)

  def testTheTargetsHoldExactlyBeforeClippingWithTheLargeScaleAtMostItsCeiling(self):
    for name, texture in (("contrasty", self.texture), ("dull", withLargeScaleBump(periodicNoise(128, 128, 2) * 0.05
        + 0.3))):
      with self.subTest(texture=name):
        finished, clippedShare = textureOperations.finishToTargets(texture, {"brightness": 0.35, "contrast": 0.07,
          "saturation": 0.25, "largeScaleStd": 0.012})
        lumaField = textureOperations.luma(finished)
        self.assertEqual(clippedShare, 0.0)
        self.assertAlmostEqual(float(lumaField.mean()), 0.35, places=12)
        self.assertAlmostEqual(float(lumaField.std()), 0.07, places=12)
        self.assertAlmostEqual(textureOperations.meanSaturation(finished), 0.25, places=9)
        self.assertLessEqual(float(textureOperations.largeScale(lumaField).std()), 0.012 * (1 + 1e-9))

  def testAGreyTextureCannotReachASaturationAndAFlatOneHasNoContrast(self):
    grey = numpy.repeat(periodicNoise(32, 32, 4)[..., :1], 3, axis=2)
    with self.assertRaises(ValueError) as saturation:
      textureOperations.setSaturation(grey, 0.5)
    with self.assertRaises(ValueError) as contrast:
      textureOperations.setContrast(numpy.full((32, 32, 3), 0.4), 0.07)
    self.assertEqual((str(saturation.exception), str(contrast.exception)), ("saturation 0.5 is out of reach: scaling "
      "this texture's colour 16x gives 0.000", "the texture is flat; it has no contrast to scale"))


class PaletteTests(unittest.TestCase):
  def testCIELABGivesWhiteAndMidGreyTheirKnownValuesAndRoundTrips(self):
    colours = numpy.array([[[1.0, 1.0, 1.0], [0.5, 0.5, 0.5], [0.2, 0.6, 0.9]]])
    lab = textureOperations.labFromSRGB(colours)
    self.assertEqual(numpy.round(lab[0, :2], 3).tolist(), [[100.0, 0.0, 0.0], [53.389, 0.0, 0.0]])
    self.assertLessEqual(float(numpy.abs(textureOperations.srgbFromLab(lab) - colours).max()), 1e-12)

  def testTheTransferGivesTheTextureTheGuidesLabMeanAndCovariance(self):
    guide = periodicNoise(64, 64, 5) * numpy.array([0.5, 0.35, 0.2]) + numpy.array([0.2, 0.15, 0.1])
    targets, mean, covariance = textureOperations.guideStatistics([guide])
    transferred = textureOperations.transferPalette(periodicNoise(128, 128, 6), mean, covariance)
    resultMean, resultCovariance = textureOperations.colourStatistics(textureOperations.labFromSRGB(transferred)
      .reshape(-1, 3))
    self.assertLessEqual(float(numpy.abs(resultMean - mean).max()), 1e-9)
    self.assertLessEqual(float(numpy.abs(resultCovariance - covariance).max()), 1e-9)

  def testAGreyTextureHasNoPaletteToMap(self):
    grey = numpy.repeat(periodicNoise(32, 32, 7)[..., :1], 3, axis=2)
    with self.assertRaises(ValueError) as refused:
      textureOperations.transferPalette(grey, numpy.zeros(3), numpy.eye(3))
    self.assertEqual(str(refused.exception), "the texture's colours vary along fewer than three directions, so no palette "
      "can be mapped onto it")

  def testGuideTargetsAreEachTargetsMedianAndTheColourStatisticsArePooled(self):
    guides = [periodicNoise(32, 32, seed) * scale + offset for seed, scale, offset in ((8, 0.2, 0.1), (9, 0.4, 0.3),
      (10, 0.1, 0.6))]
    targets, mean, _ = textureOperations.guideStatistics(guides)
    measures = [textureOperations.measureTexture(guide) for guide in guides]
    pooled = numpy.concatenate([textureOperations.labFromSRGB(guide).reshape(-1, 3) for guide in guides]).mean(axis=0)
    self.assertEqual(targets, {name: sorted(measure[name] for measure in measures)[1]
      for name in ("brightness", "contrast", "saturation", "largeScaleStd")})
    self.assertLessEqual(float(numpy.abs(mean - pooled).max()), 1e-9)


class NormalMapTests(unittest.TestCase):
  def testLumaRisingDownTheImageTurnsGreenDownAndRisingRightwardTurnsRedDownAsDirectXStoresThem(self):
    down = textureOperations.encodeNormals(textureOperations.normalMap(lumaWave(64, 64, 0.2, True), 0.13, 0,
      "both")[0])
    right = textureOperations.encodeNormals(textureOperations.normalMap(lumaWave(64, 64, 0.2, False), 0.13, 0,
      "both")[0])
    # Rows 0 and 32 are where the wave climbs and falls fastest.
    self.assertEqual((down[0, 10, 1] < 128, down[32, 10, 1] > 128, set(down[..., 0].ravel().tolist())), (True, True,
      {128}))
    self.assertEqual((right[10, 0, 0] < 128, right[10, 32, 0] > 128, set(right[..., 1].ravel().tolist())), (True, True,
      {128}))

  def testTheStrengthIsSolvedSoTheTiltRMSIsTheTarget(self):
    normals, _ = textureOperations.normalMap(periodicNoise(64, 64, 11), 0.13, 0, "both")
    decoded = textureOperations.decodeNormals(textureOperations.encodeNormals(normals))
    self.assertAlmostEqual(float(numpy.sqrt((normals[..., :2] ** 2).mean())), 0.13, places=9)
    self.assertAlmostEqual(float(numpy.linalg.norm(normals, axis=2).max()), 1.0, places=12)
    # Each stored component is off by at most half of 2/255.
    self.assertLessEqual(abs(float(numpy.sqrt((decoded[..., :2] ** 2).mean())) - 0.13), quantizationStep)

  def testAFlatDiffuseAndAVeryBusyOneAreRefused(self):
    stripes = numpy.repeat(((numpy.arange(32) % 4) >= 2).astype(float)[None, :, None], 32, axis=0).repeat(3, axis=2)
    with self.assertRaises(ValueError) as flat:
      textureOperations.normalMap(numpy.full((32, 32, 3), 0.5), 0.13, 0, "both")
    with self.assertRaises(ValueError) as busy:
      textureOperations.normalMap(stripes, 0.02, 0, "both")
    self.assertEqual((str(flat.exception), str(busy.exception)), ("the diffuse is too flat for rmsTilt 0.13: even "
      "strength 40 tilts the normals only 0.000", "the diffuse is too busy for rmsTilt 0.02: strength 1 already tilts "
      "the normals 0.316"))

  def testHorizontalTilingTakesOneSidedDifferencesAtTheTopAndBottomRows(self):
    rows = numpy.repeat(numpy.linspace(0.2, 0.8, 16)[:, None, None], 16, axis=1).repeat(3, axis=2)
    _, derivativeY = textureOperations.normalDerivatives(textureOperations.luma(rows), "horizontal")
    _, wrappedY = textureOperations.normalDerivatives(textureOperations.luma(rows), "both")
    self.assertEqual((round(float(derivativeY[0, 0]), 6), round(float(derivativeY[-1, 0]), 6),
      round(float(wrappedY[0, 0]), 6)), (0.04, 0.04, -0.28))

  def testEncodingStoresHalfPlusHalfWithBlue(self):
    normals = numpy.array([[[0.0, 0.0, 1.0], [-1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]])
    self.assertEqual(textureOperations.encodeNormals(normals).tolist(), [[[128, 128, 255], [0, 128, 128],
      [128, 255, 128]]])


class TransitionTests(unittest.TestCase):
  def setUp(self):
    self.own = periodicNoise(256, 256, 12) * 0.3 + numpy.array([0.4, 0.3, 0.1])
    self.neighbor = periodicNoise(256, 256, 13) * 0.3 + numpy.array([0.1, 0.3, 0.1])

  def testTheTopSixteenthIsTheOwnTextureTheBottomSixteenthTheNeighbourAndTheStripTilesAlongTheBorder(self):
    for style in ("soft", "hard"):
      with self.subTest(style=style):
        mask, _ = textureOperations.transitionMask((256, 256), style, 0.5, 0.15, 0.3, 3)
        strip = textureOperations.stitch(self.own, self.neighbor, mask)
        self.assertEqual((bool((strip[:16] == self.own[:16]).all()), bool((strip[-16:] == self.neighbor[-16:]).all()),
          bool((strip[16:-16] == self.own[16:-16]).all())), (True, True, False))
        self.assertLessEqual(textureOperations.seamRatios(strip)[0], 1.5)

  def testTheSoftRampIsGrainyAndTheHardBorderHasATwoPixelFringe(self):
    soft, borderRows = textureOperations.transitionMask((256, 256), "soft", 0.5, 0.15, 0.3, 5)
    hard, _ = textureOperations.transitionMask((256, 256), "hard", 0.5, 0.15, 0.3, 5)
    inRamp = numpy.abs(numpy.arange(256)[:, None] - borderRows[None, :]) < 0.3 * 256 / 2
    pureInRamp = float(((soft[inRamp] == 0) | (soft[inRamp] == 1)).mean())
    # EQG strips keep 3-31% of the pixels in their ramp pure.
    self.assertEqual(0.03 <= pureInRamp <= 0.31, True)
    self.assertEqual(int(((hard > 0) & (hard < 1)).sum(axis=0).max()) <= 2, True)

  def testTheBorderBandIsTheBoundaryWithTheWanderAndHalfTheRampOrTheFringe(self):
    self.assertEqual([tuple(round(value, 6) for value in textureOperations.borderBand(style, 0.5, 0.15, 0.3, 256))
      for style in ("soft", "hard")], [(0.2, 0.8), (0.346094, 0.653906)])

  def testTheFactsCountPurePixelsRampRowsAndBorderLength(self):
    mask = numpy.zeros((8, 4))
    mask[:4] = 1
    mask[4, :2] = 0.5
    self.assertEqual(textureOperations.stitchFacts(mask, numpy.array([3.0, 3.0, 5.0, 5.0])), {"pureShare": 0.938,
      "rampShare": 0.125, "borderLengthRatio": round((1 + 2 * 5 ** 0.5 + 1) / 4, 2)})


if __name__ == "__main__":
  unittest.main()
