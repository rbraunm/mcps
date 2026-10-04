"""Image reading, alpha-weighted Lanczos, compositing, and cover crops on real arrays and files. Nothing is replaced."""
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


if __name__ == "__main__":
  unittest.main()
