"""Contact sheets built from real images and read back as JPEGs. Nothing is replaced."""
import io
import unittest

from PIL import Image

from comfyuiClient import previewSheets


def cells(count):
  return [(Image.new("RGB", (64, 48), (index * 6 % 256, 90, 160)), f"cell{index}") for index in range(count)]


class PreviewSheetsTests(unittest.TestCase):
  def testSheetSizesFollowTheCellCount(self):
    sizes = {}
    for count in (1, 2, 5, 16, 40):
      with Image.open(io.BytesIO(previewSheets.generationSheet(cells(count)))) as sheet:
        sizes[count] = (sheet.format, sheet.size)
    self.assertEqual(sizes, {1: ("JPEG", (512, 532)), 2: ("JPEG", (1024, 532)), 5: ("JPEG", (1536, 1064)),
      16: ("JPEG", (1488, 1568)), 40: ("JPEG", (544, 1560))})

  def testASheetOfNoneOrMoreThanFortyCellsIsRefused(self):
    refusals = []
    for count in (0, 41):
      with self.assertRaises(ValueError) as raised:
        previewSheets.generationSheet(cells(count))
      refusals.append(str(raised.exception))
    self.assertEqual(refusals, ["a contact sheet holds 1-40 images, not 0", "a contact sheet holds 1-40 images, not 41"])


if __name__ == "__main__":
  unittest.main()
