"""Contact sheets, icon review sheets, medallion reviews, and previews built from real images and read back. Nothing is
replaced."""
import io
import unittest

import numpy
from PIL import Image

from comfyuiClient import previewSheets

red = (255, 0, 0)


def cells(count):
  return [(Image.new("RGB", (64, 48), (index * 6 % 256, 90, 160)), f"cell{index}") for index in range(count)]


def solidIcon(side=64):
  rgba = numpy.zeros((side, side, 4))
  rgba[...] = (1, 0, 0, 1)
  return rgba


def decoded(data):
  with Image.open(io.BytesIO(data)) as image:
    image.load()
    return image.format, image.copy()


def redPixels(image):
  return int((numpy.asarray(image.convert("RGB")) == red).all(axis=2).sum())


class GenerationSheetTests(unittest.TestCase):
  def testSheetSizesFollowTheCellCount(self):
    sizes = {}
    for count in (1, 2, 5, 16, 40):
      imageFormat, sheet = decoded(previewSheets.generationSheet(cells(count)))
      sizes[count] = (imageFormat, sheet.size)
    self.assertEqual(sizes, {1: ("JPEG", (512, 532)), 2: ("JPEG", (1024, 532)), 5: ("JPEG", (1536, 1064)),
      16: ("JPEG", (1488, 1568)), 40: ("JPEG", (544, 1560))})

  def testGivenColumnsLayTheCellsOutRowByRow(self):
    sizes = [decoded(previewSheets.generationSheet(cells(count), columns))[1].size for count, columns in ((6, 2), (16, 8),
      (3, 1))]
    self.assertEqual(sizes, [(1004, 1566), (1568, 432), (502, 1566)])

  def testEachCellSitsAtItsRowAndColumnInOrder(self):
    colors = [(index * 40, 255 - index * 40, (index % 2) * 255) for index in range(6)]
    _, sheet = decoded(previewSheets.generationSheet([(Image.new("RGB", (64, 64), color), f"cell{index}")
      for index, color in enumerate(colors)], 2))
    pixels = numpy.asarray(sheet).astype(int)
    cellSide, rowHeight = 502, 502 + previewSheets.labelStripHeight
    nearest = [[int(numpy.argmin([numpy.abs(pixels[row * rowHeight + cellSide // 2, column * cellSide + cellSide // 2]
      - color).sum() for color in colors])) for column in range(2)] for row in range(3)]
    self.assertEqual(nearest, [[0, 1], [2, 3], [4, 5]])

  def testASheetOfNoneOrMoreThanFortyCellsOrBadColumnsIsRefused(self):
    refusals = []
    for count, columns in ((0, None), (41, None), (4, 9), (4, 0)):
      with self.assertRaises(ValueError) as raised:
        previewSheets.generationSheet(cells(count), columns)
      refusals.append(str(raised.exception))
    self.assertEqual(refusals, ["a contact sheet holds 1-40 images, not 0", "a contact sheet holds 1-40 images, not 41",
      "a contact sheet has 1-8 columns, not 9", "a contact sheet has 1-8 columns, not 0"])


class IconReviewTests(unittest.TestCase):
  def testEachRowShowsEverySizeOnEachBackgroundAndThirtyTwoMagnifiedAtTruePixelSize(self):
    imageFormat, sheet = decoded(previewSheets.iconReviewSheet([(solidIcon(), f"icon{index}") for index in range(4)],
      previewSheets.reviewSizes, previewSheets.reviewBackgrounds))
    rowPixels = sum(size * size for size in previewSheets.reviewSizes) * 2 + 128 * 128
    self.assertEqual((imageFormat, sheet.size, redPixels(sheet)), ("PNG", (740, 616), 4 * rowPixels))

  def testIconsSitOnTheirBackgroundPanels(self):
    _, sheet = decoded(previewSheets.iconReviewSheet([(solidIcon(), "icon")], [20], ["#102030", "#ffffff"]))
    pixels = numpy.asarray(sheet)
    self.assertEqual((sheet.size, pixels[8, 128].tolist(), pixels[8, 128 + 36 + 8].tolist(), pixels[8 + 72, 136 + 10].tolist()),
      ((368, 160), [16, 32, 48], [255, 255, 255], list(red)))

  def testAReviewTallerOrWiderThanTheLimitIsRefused(self):
    refusals = []
    for icons, sizes in ((11, [8]), (1, [256, 240, 224, 208, 192, 176, 160, 144])):
      with self.assertRaises(ValueError) as raised:
        previewSheets.iconReviewSheet([(solidIcon(), "icon")] * icons, sizes, previewSheets.reviewBackgrounds)
      refusals.append(str(raised.exception))
    self.assertEqual(refusals, [f"the review sheet would be {width}x{height} px, over 1568 px on a side, where it would "
      "no longer show icons at true pixel size; split the call" for width, height in ((344, 1680), (3640, 288))])

  def testTheIconLimitIsTheMostRowsTheMagnifiedPanelLeavesRoomFor(self):
    _, sheet = decoded(previewSheets.iconReviewSheet([(solidIcon(), "icon")] * previewSheets.reviewIconsLimit,
      previewSheets.reviewSizes, previewSheets.reviewBackgrounds))
    self.assertEqual((previewSheets.reviewIconsLimit, sheet.size), (10, (740, 1528)))

  def testAWideIconIsFittedWithinEachSize(self):
    wide = numpy.zeros((32, 64, 4))
    wide[...] = (1, 0, 0, 1)
    _, sheet = decoded(previewSheets.iconReviewSheet([(wide, "wide")], [20, 40], ["#000000"]))
    self.assertEqual(redPixels(sheet), 20 * 10 + 40 * 20 + 128 * 64)

  def testColumnsNameEachSizeAndBackgroundInOrder(self):
    self.assertEqual(previewSheets.reviewColumns([20, 32], ["#000000", "#ffffff"]), ["20 px on #000000",
      "32 px on #000000", "20 px on #ffffff", "32 px on #ffffff", "32 px at 4x on #000000"])


class PreviewTests(unittest.TestCase):
  def testTheMedallionReviewPutsTheOverlaidSourceBesideTheIconRow(self):
    source = numpy.zeros((1024, 768, 4))
    source[...] = (0.5, 0.4, 0.2, 1)
    imageFormat, review = decoded(previewSheets.medallionReview(source, (384.0, 512.0, 300.0), solidIcon(128), "gear"))
    pixels = numpy.asarray(review)
    self.assertEqual((imageFormat, review.size, redPixels(review)), ("PNG", (1132, 512),
      sum(size * size for size in previewSheets.reviewSizes) * 2 + 128 * 128))
    self.assertEqual((pixels[256, 42].tolist(), pixels[300, 192].tolist()), ([0, 255, 255], [128, 102, 51]))

  def testAnOpaqueImagePreviewsAloneWithinTheLongEdgeAndIsNeverEnlarged(self):
    sizes = [decoded(previewSheets.imagePreview(numpy.ones((height, width, 4))))[1].size
      for width, height in ((2048, 1024), (300, 200))]
    self.assertEqual(sizes, [(1024, 512), (300, 200)])

  def testATransparentImagePreviewsOverDarkLightAndChecker(self):
    transparent = numpy.zeros((200, 300, 4))
    imageFormat, preview = decoded(previewSheets.imagePreview(transparent))
    large = decoded(previewSheets.imagePreview(numpy.zeros((600, 1200, 4))))[1]
    pixels = numpy.asarray(preview).astype(int)
    self.assertEqual((imageFormat, preview.size, large.size), ("JPEG", (916, 200), (1024, 168)))
    self.assertEqual([pixels[100, x].tolist() for x in (150, 458, 616 + 4, 616 + 20)], [[32, 32, 32], [230, 230, 230],
      [204, 204, 204], [140, 140, 140]])


if __name__ == "__main__":
  unittest.main()
