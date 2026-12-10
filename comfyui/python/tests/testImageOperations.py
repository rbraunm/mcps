"""Image reading, alpha-weighted Lanczos, compositing, cover crops, and cutouts (max-channel and mask alpha, trimming,
fitting, thresholds, and the bleed) on real arrays and files. Nothing is replaced."""
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy
from PIL import Image

orientationTag = 0x0112
rotatedClockwise = 6

from comfyuiClient import imageOperations


def halfTransparent():
  """Opaque red on the left half, fully transparent green on the right."""
  rgba = numpy.zeros((64, 64, 4))
  rgba[:, :32] = (1, 0, 0, 1)
  rgba[:, 32:] = (0, 1, 0, 0)
  return rgba


class ImageOperationsTests(unittest.TestCase):
  def testATransparentPixelsColourNeverBleedsIntoTheResize(self):
    resized = imageOperations.resizePremultiplied(halfTransparent(), (16, 16))
    visible = resized[..., 3] > 0
    self.assertEqual((float(resized[..., 1][visible].max()), bool((resized[..., 0][visible] > 1 - 1e-5).all())),
      (0.0, True))
    # Lanczos rings up to three output pixels either side of the edge, which falls between columns 7 and 8.
    self.assertEqual((bool((resized[:, :5, 3] > 1 - 1e-5).all()), float(resized[:, 11:, 3].max()),
      round(float(resized[0, 7, 3] + resized[0, 8, 3]), 5)), (True, 0.0, 1.0))

  def testColourUnderZeroAlphaIsZero(self):
    resized = imageOperations.resizePremultiplied(halfTransparent(), (16, 16))
    hidden = resized[..., 3] == 0
    self.assertEqual((bool(hidden.any()), float(resized[..., :3][hidden].max())), (True, 0.0))

  def testABoxPastTheImageIsTransparentThere(self):
    white = numpy.ones((10, 10, 4))
    resized = imageOperations.resizePremultiplied(white, (20, 10), (-5, 0, 15, 10))
    self.assertEqual((float(resized[:, :3, 3].max()), float(resized[:, 17:, 3].max()),
      bool((numpy.abs(resized[:, 8:12] - 1) < 1e-5).all())), (0.0, 0.0, True))

  def testAnOpaqueImageResizesWithinOneLevelOfPillowsLanczos(self):
    random = numpy.random.default_rng(3)
    rgb = random.integers(0, 256, (90, 120, 3), dtype=numpy.uint8)
    ours = imageOperations.toImage(imageOperations.resizePremultiplied(
      numpy.concatenate([rgb / 255, numpy.ones((90, 120, 1))], axis=2), (40, 30))[..., :3])
    pillows = Image.fromarray(rgb, "RGB").resize((40, 30), Image.Resampling.LANCZOS)
    difference = numpy.abs(numpy.asarray(ours, dtype=int) - numpy.asarray(pillows, dtype=int))
    self.assertLessEqual(int(difference.max()), 1)

  def testCompositeLaysColourOverTheBackgroundByAlpha(self):
    rgba = numpy.array([[[1.0, 0.0, 0.0, 0.25], [0.0, 1.0, 0.0, 1.0], [0.0, 0.0, 1.0, 0.0]]])
    self.assertEqual(imageOperations.composite(rgba, (0.0, 0.0, 0.8)).round(6).tolist(),
      [[[0.25, 0.0, 0.6], [0.0, 1.0, 0.0], [0.0, 0.0, 0.8]]])

  def testCoverBoxesAreCentredOnTheFocusWithinTheImage(self):
    cases = [
      ((1000, 500), (500, 500), 0.5, 0.5),
      ((1000, 500), (500, 500), 0.05, 0.5),
      ((1000, 500), (500, 500), 1.0, 0.5),
      ((1200, 900), (400, 400), 0.5, 0.5),
      ((1200, 900), (600, 200), 0.5, 0.0),
      ((500, 500), (1000, 400), 0.5, 0.5),
    ]
    self.assertEqual([imageOperations.coverBox(*case) for case in cases], [
      ((250.0, 0.0, 750.0, 500.0), 1.0),
      ((0.0, 0.0, 500.0, 500.0), 1.0),
      ((500.0, 0.0, 1000.0, 500.0), 1.0),
      ((150.0, 0.0, 1050.0, 900.0), 2.25),
      ((0.0, 0.0, 1200.0, 400.0), 2.0),
      ((0.0, 150.0, 500.0, 350.0), 0.5),
    ])

  def testACoverCropOfTheFullWidthAddsNoTransparentColumn(self):
    rgba = numpy.ones((336, 336, 4))
    rgba[335, 335, 3] = 0
    box, _ = imageOperations.coverBox((336, 336), (300, 16), 0.5, 0.5)
    exported = imageOperations.resizePremultiplied(rgba, (300, 16), box)
    self.assertEqual((box[0], box[2], float(exported[:, 0, 3].min()), float(exported[:, -1, 3].min())),
      (0.0, 336.0, 1.0, 1.0))

  def testHexColorsReadAsFractions(self):
    self.assertEqual([imageOperations.hexColor(text) for text in ("#000000", "#ff8000", "#FFFFFF")],
      [(0.0, 0.0, 0.0), (1.0, 128 / 255, 0.0), (1.0, 1.0, 1.0)])


class ReadImageTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)

  def saved(self, name, mode, color):
    path = self.folder / name
    Image.new(mode, (4, 3), color).save(path)
    return path

  def testGreyRGBAndRGBAReadAsStraightAlphaRGBA(self):
    images = [imageOperations.readImage(self.saved(name, mode, color)) for name, mode, color in (
      ("grey.png", "L", 51), ("rgb.png", "RGB", (255, 0, 102)), ("rgba.png", "RGBA", (0, 255, 0, 51)))]
    self.assertEqual([(image.shape, image[0, 0].round(3).tolist()) for image in images], [
      ((3, 4, 4), [0.2, 0.2, 0.2, 1.0]),
      ((3, 4, 4), [1.0, 0.0, 0.4, 1.0]),
      ((3, 4, 4), [0.0, 1.0, 0.0, 0.2]),
    ])

  def testPaletteAndBilevelImagesAreRefusedNamingTheirMode(self):
    refusals = []
    for name, mode in (("palette.png", "P"), ("bilevel.png", "1")):
      path = self.saved(name, mode, 1)
      with self.assertRaises(ValueError) as raised:
        imageOperations.readImage(path)
      refusals.append(str(raised.exception))
    self.assertEqual(refusals, [f"image {self.folder / 'palette.png'} is mode P; RGB, RGBA, and L are accepted",
      f"image {self.folder / 'bilevel.png'} is mode 1; RGB, RGBA, and L are accepted"])

  def testAnImageIsReadUprightByItsEXIFOrientation(self):
    path = self.folder / "rotated.png"
    image = Image.new("RGB", (200, 100), (0, 0, 255))
    image.paste((255, 0, 0), (0, 0, 100, 100))
    exif = Image.Exif()
    exif[orientationTag] = rotatedClockwise
    image.save(path, exif=exif)
    rgba = imageOperations.readImage(path)
    self.assertEqual((rgba.shape, rgba[0, 50].tolist(), rgba[199, 50].tolist()), ((200, 100, 4), [1.0, 0.0, 0.0, 1.0],
      [0.0, 0.0, 1.0, 1.0]))

  def testAColourKeyMakesAnRGBImageTransparent(self):
    path = self.folder / "keyed.png"
    image = Image.new("RGB", (4, 2), (255, 0, 255))
    image.paste((10, 200, 30), (0, 0, 2, 2))
    image.save(path, transparency=(255, 0, 255))
    rgba = imageOperations.readImage(path)
    self.assertEqual((imageOperations.hasTransparency(rgba), rgba[0, 0, 3], rgba[0, 3, 3]), (True, 1.0, 0.0))

  def testTransparencyMeansAnyPixelBelowFullAlpha(self):
    opaque = numpy.ones((2, 2, 4))
    oneTranslucent = opaque.copy()
    oneTranslucent[1, 1, 3] = 254 / 255
    self.assertEqual((imageOperations.hasTransparency(opaque), imageOperations.hasTransparency(oneTranslucent)),
      (False, True))


def opaque(rgb):
  return numpy.concatenate([rgb, numpy.ones(rgb.shape[:2] + (1,))], axis=2)


def framedSubject(rgb, frame):
  """rgb inside a black frame frame px wide, opaque."""
  return opaque(numpy.pad(rgb, ((frame, frame), (frame, frame), (0, 0))))


def redRectangle(size, bounds, alpha=1.0):
  """A transparent size (width, height) image with an opaque red rectangle at bounds (left, top, right, bottom)."""
  rgba = numpy.zeros((size[1], size[0], 4))
  left, top, right, bottom = bounds
  rgba[top:bottom, left:right] = (1, 0, 0, alpha)
  return rgba


def boundsAtLeast(alpha, level):
  rows, columns = numpy.flatnonzero((alpha >= level).any(axis=1)), numpy.flatnonzero((alpha >= level).any(axis=0))
  return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


class MaxChannelTests(unittest.TestCase):
  def testOnPureBlackAlphaIsTheBrightestChannelAndTheCutoutOverBlackIsTheSourceExactly(self):
    random = numpy.random.default_rng(5)
    subject = random.integers(0, 256, (40, 48, 3)) / 255
    subject[5:9, 5:9] = 0
    source = framedSubject(subject, 4)
    cutout, blackPoint = imageOperations.maxChannelCutout(source)
    overBlack = imageOperations.composite(cutout, (0, 0, 0))
    self.assertEqual((blackPoint, bool((cutout[..., 3] == source[..., :3].max(axis=2)).all()),
      float(numpy.abs(overBlack - source[..., :3]).max()) < 1e-12, float(cutout[4 + 6, 4 + 6, 3])), (0, True, True, 0.0))

  def testTheBorderBrightestValueAndEverythingDarkerBecomeTransparentAndTheRestIsLevelled(self):
    subject = numpy.zeros((20, 20, 3))
    subject[2, 3] = (9, 9, 9)
    subject[4, 4] = (10, 0, 0)
    subject[10, 10] = (200, 100, 50)
    rgb = numpy.pad(subject, ((2, 2), (2, 2), (0, 0)))
    rgb[0, 5] = (9, 3, 0)
    rgb[23, 1] = (8, 8, 8)
    cutout, blackPoint = imageOperations.maxChannelCutout(opaque(rgb / 255))
    visible = sorted((int(row), int(column)) for row, column in zip(*numpy.nonzero(cutout[..., 3])))
    self.assertEqual((blackPoint, visible), (9, [(6, 6), (12, 12)]))
    self.assertEqual((round(float(cutout[6, 6, 3]), 12), cutout[6, 6, :3].round(12).tolist()), (round(1 / 246, 12),
      [1.0, 0.0, 0.0]))
    self.assertEqual((round(float(cutout[12, 12, 3]), 12), cutout[12, 12, :3].round(12).tolist()),
      (round(191 / 246, 12), [1.0, round(91 / 191, 12), round(41 / 191, 12)]))

  def testABorderBrighterThan16LevelsIsRefusedAnd16IsAccepted(self):
    rgb = numpy.zeros((30, 30, 3))
    rgb[0, 10] = (0, 16 / 255, 0)
    _, blackPoint = imageOperations.maxChannelCutout(opaque(rgb))
    rgb[29, 20] = (17 / 255, 0, 0)
    with self.assertRaises(ValueError) as raised:
      imageOperations.maxChannelCutout(opaque(rgb))
    self.assertEqual((blackPoint, str(raised.exception)), (16, "the background is not black: the border's brightest "
      "channel is 17/255, over 16/255; use alpha=backgroundRemoval"))


class CutoutTests(unittest.TestCase):
  def testAMaskCutoutTakesAlphaFromTheRedChannelAndRefusesAnotherSize(self):
    source = opaque(numpy.full((4, 6, 3), 0.5))
    mask = numpy.zeros((4, 6, 4))
    mask[..., 0] = numpy.array([0, 0.25 / 255, 1 / 255, 0.5, 1, 1])
    mask[..., 1] = 1
    cutout = imageOperations.maskCutout(source, mask)
    with self.assertRaises(ValueError) as raised:
      imageOperations.maskCutout(source, numpy.zeros((4, 5, 4)))
    self.assertEqual((cutout[0, :, 3].round(6).tolist(), cutout[0, :, 0].tolist()),
      ([0.0, 0.0, round(1 / 255, 6), 0.5, 1.0, 1.0], [0.0, 0.0, 0.5, 0.5, 0.5, 0.5]))
    self.assertEqual(str(raised.exception), "the mask is 5x4, not the source's 6x4")

  def testTheSubjectBoxBoundsThePixelsAtTheLevelAndAnEmptyCutoutIsRefused(self):
    alpha = numpy.zeros((50, 60))
    alpha[10:30, 20:25] = 1
    alpha[5, 40] = 0.1
    with self.assertRaises(ValueError) as raised:
      imageOperations.subjectBox(alpha, 0.5 + alpha.max())
    self.assertEqual((imageOperations.subjectBox(alpha, imageOperations.visibleAlpha),
      imageOperations.subjectBox(alpha, 0.5)), ((20, 5, 41, 30), (20, 10, 25, 30)))
    self.assertEqual(str(raised.exception), "no pixel has alpha of at least 1.500; the cutout would be empty")

  def testAFitContainsTheSubjectInsideTheMarginStandingOnItOrCentred(self):
    source = redRectangle((300, 300), (30, 20, 130, 220))
    bounds = (30, 20, 130, 220)
    bottom, bottomScale = imageOperations.fitSubject(source, bounds, (64, 128), "bottom", 4)
    centre, centreScale = imageOperations.fitSubject(source, bounds, (64, 128), "center", 4)
    self.assertEqual((bottom.shape, bottomScale, boundsAtLeast(bottom[..., 3], 0.5)), ((128, 64, 4), 0.56, (4, 12, 60, 124)))
    self.assertEqual((centre.shape, centreScale, boundsAtLeast(centre[..., 3], 0.5)), ((128, 64, 4), 0.56, (4, 8, 60, 120)))
    visible = bottom[..., 3] >= imageOperations.visibleAlpha
    self.assertLess(float(numpy.abs(bottom[visible][:, :3] - (1, 0, 0)).max()), 1e-6)

  def testWithoutABoxTheSubjectKeepsItsPixelsInsideTheMargin(self):
    source = redRectangle((40, 30), (10, 5, 20, 25))
    source[10, 12] = (0, 0.5, 0, 0.5)
    padded, scale = imageOperations.fitSubject(source, (10, 5, 20, 25), None, None, 3)
    self.assertEqual((padded.shape, scale, bool((padded[3:-3, 3:-3] == source[5:25, 10:20]).all()),
      float(padded[:3].max()), float(padded[:, -3:].max())), ((26, 16, 4), 1.0, True, 0.0, 0.0))

  def testAFitThatWouldEnlargeTheSubjectIsRefused(self):
    with self.assertRaises(ValueError) as raised:
      imageOperations.fitSubject(redRectangle((40, 40), (10, 10, 30, 30)), (10, 10, 30, 30), (64, 72), "center", 2)
    self.assertEqual(str(raised.exception), "fitting the 20x20 subject into 60x68 would upscale 3.00x; generate larger or "
      "pass a smaller box")

  def testAThresholdMakesAlphaBinaryAndBlackensWhatItHides(self):
    rgba = numpy.array([[[0.2, 0.4, 0.6, 0.1], [0.2, 0.4, 0.6, 0.5], [0.2, 0.4, 0.6, 0.9]]])
    self.assertEqual(imageOperations.thresholdAlpha(rgba, 0.5, False).tolist(), [[[0.0, 0.0, 0.0, 0.0],
      [0.2, 0.4, 0.6, 1.0], [0.2, 0.4, 0.6, 1.0]]])

  def testAThresholdedEmissiveCutoutKeepsItsShadingAsItLooksOverBlack(self):
    subject = numpy.array([[[136, 52, 47], [40, 20, 10]], [[255, 128, 0], [255, 128, 0]]]) / 255
    cutout, _ = imageOperations.maxChannelCutout(framedSubject(subject, 2))
    finished, bounds, _ = imageOperations.finishCutout(cutout, True, None, None, 0, 0.5)
    bledUnderTheDimPixel = (subject[0, 0] + subject[1, 0] + subject[1, 1]) / 3
    self.assertEqual((bounds, finished[..., 3].tolist()), ((2, 2, 4, 4), [[1.0, 0.0], [1.0, 1.0]]))
    self.assertEqual(finished[..., :3].round(12).tolist(), [[subject[0, 0].round(12).tolist(),
      bledUnderTheDimPixel.round(12).tolist()], [subject[1, 0].round(12).tolist(), subject[1, 1].round(12).tolist()]])

  def testTheBleedFillsTransparentPixelsOnlyWithVisibleColourAndChangesNothingVisible(self):
    rgba = numpy.zeros((32, 32, 4))
    rgba[..., :3] = (1, 0, 1)
    rgba[:, :8] = (1, 0, 0, 1)
    rgba[:, :8, 3] = numpy.linspace(0.2, 1, 32)[:, None]
    bled = imageOperations.pushPullBleed(rgba)
    self.assertEqual((bool((bled[:, 8:, :3] == (1, 0, 0)).all()), bool((bled[:, :8] == rgba[:, :8]).all()),
      bool((bled[..., 3] == rgba[..., 3]).all())), (True, True, True))

  def testTheBleedTakesTheColourOfTheNearestVisibleSide(self):
    rgba = numpy.zeros((8, 32, 4))
    rgba[:, :4] = (1, 0, 0, 1)
    rgba[:, 28:] = (0, 0, 1, 1)
    bled = imageOperations.pushPullBleed(rgba)
    self.assertEqual([bled[0, column, :3].tolist() for column in (4, 15, 16, 27)], [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0],
      [0.0, 0.0, 1.0], [0.0, 0.0, 1.0]])
    self.assertEqual((bool((bled[:, 4:16, :3] == (1, 0, 0)).all()), bool((bled[:, 16:28, :3] == (0, 0, 1)).all())),
      (True, True))

  def testTheBleedWeightsEachVisiblePixelByItsAlpha(self):
    rgba = numpy.zeros((2, 2, 4))
    rgba[0, 0] = (1, 1, 1, 1)
    rgba[0, 1] = (0, 0, 0, 0.1)
    bled = imageOperations.pushPullBleed(rgba)
    self.assertEqual((bled[1, :, :3].round(12).tolist(), bool((bled[0] == rgba[0]).all())),
      ([[round(1 / 1.1, 12)] * 3] * 2, True))

  def testWebPKeepsTheBledColourUnderTransparentPixels(self):
    rgba = numpy.zeros((64, 64, 4))
    rgba[:, :16] = (1, 0, 0, 1)
    rgba[:, 48:] = (0, 0, 1, 1)
    bled = numpy.round(imageOperations.pushPullBleed(rgba) * 255)
    with Image.open(io.BytesIO(imageOperations.encodeImage(imageOperations.toImage(bled / 255), "WEBP", 80))) as image:
      decoded = numpy.asarray(image.convert("RGBA")).astype(numpy.float64)
    # Four pixels clear of where the red and blue bleeds meet, lossy coding moves the colour at most two levels.
    redSideError = float(numpy.abs(decoded[:, 16:28] - bled[:, 16:28]).max())
    blueSideError = float(numpy.abs(decoded[:, 36:48] - bled[:, 36:48]).max())
    self.assertEqual((float(decoded[:, 16:48, 3].max()), redSideError <= 2, blueSideError <= 2), (0.0, True, True))

  def testAnAllTransparentImageHasNoColourToBleed(self):
    with self.assertRaises(ValueError) as raised:
      imageOperations.pushPullBleed(numpy.zeros((4, 4, 4)))
    self.assertEqual(str(raised.exception), "every pixel is transparent; there is no colour to bleed")

  def testFinishingTrimsAtTheThresholdWhenGivenAndAtVisibilityOtherwise(self):
    cutout = redRectangle((80, 80), (10, 10, 70, 70), 0.1)
    cutout[30:50, 35:45, 3] = 1
    soft, softBounds, _ = imageOperations.finishCutout(cutout, False, None, None, 0, None)
    binary, binaryBounds, _ = imageOperations.finishCutout(cutout, False, None, None, 2, 0.5)
    self.assertEqual((softBounds, soft.shape, sorted(numpy.unique(soft[..., 3]).round(6).tolist())),
      ((10, 10, 70, 70), (60, 60, 4), [0.1, 1.0]))
    self.assertEqual((binaryBounds, binary.shape, sorted(numpy.unique(binary[..., 3]).tolist()),
      boundsAtLeast(binary[..., 3], 1), bool((binary[..., :3] == (1, 0, 0)).all())),
      ((35, 30, 45, 50), (24, 14, 4), [0.0, 1.0], (2, 2, 12, 22), True))

  def testAThresholdAfterABoxFitLeavesOnlyOpaqueAndTransparentPixels(self):
    cutout = redRectangle((300, 300), (30, 20, 130, 220), 0.8)
    soft, _ = imageOperations.fitSubject(cutout, (30, 20, 130, 220), (64, 128), "center", 4)
    binary, bounds, scale = imageOperations.finishCutout(cutout, False, (64, 128), "center", 4, 0.5)
    self.assertEqual((bounds, scale, binary.shape, sorted(numpy.unique(binary[..., 3]).tolist()),
      boundsAtLeast(binary[..., 3], 1), len(numpy.unique(soft[..., 3])) > 2), ((30, 20, 130, 220), 0.56, (128, 64, 4),
      [0.0, 1.0], (4, 8, 60, 120), True))


if __name__ == "__main__":
  unittest.main()
