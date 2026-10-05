import io
import math

import numpy
from PIL import Image, ImageDraw

from comfyuiClient import imageOperations

sheetLongEdgeLimit = 1568
cellSideLimit = 512
labelStripHeight = 20
sheetColumnsLimit = 4
sheetColumnsRange = (1, 8)
# Ten rows of four keep each cell at least 128 px within the long edge limit.
sheetCellsLimit = 40
sheetJPEGQuality = 88
sheetBackground = (32, 32, 32)
labelColor = (230, 230, 230)
reviewSizes = (20, 28, 32, 46, 48)
reviewBackgrounds = ("#000000", "#ffffff")
reviewGap = 8
reviewLabelWidth = 128
reviewLabelCharacters = 20
magnifiedSide = 32
magnification = 4
reviewRowHeightMinimum = magnifiedSide * magnification + 2 * reviewGap
reviewIconsLimit = (sheetLongEdgeLimit - reviewGap) // (reviewRowHeightMinimum + reviewGap)
overlaySide = 512
overlayColor = (0, 255, 255)
previewLongEdge = 1024
previewJPEGQuality = 90
previewDark = (0.125, 0.125, 0.125)
previewLight = (0.9, 0.9, 0.9)
checkerSquare = 16
checkerColors = ((0.8, 0.8, 0.8), (0.55, 0.55, 0.55))


def opaque(image):
  """RGB, with any alpha composited onto the sheet background."""
  if "A" not in image.getbands():
    return image.convert("RGB")
  background = Image.new("RGBA", image.size, sheetBackground + (255,))
  return Image.alpha_composite(background, image.convert("RGBA")).convert("RGB")


def generationSheet(cells, columns=None):
  """A JPEG contact sheet of (image, label) cells laid out row by row, by default as square as four columns allow."""
  if not 1 <= len(cells) <= sheetCellsLimit:
    raise ValueError(f"a contact sheet holds 1-{sheetCellsLimit} images, not {len(cells)}")
  if columns is None:
    columns = min(sheetColumnsLimit, math.ceil(math.sqrt(len(cells))))
  elif not sheetColumnsRange[0] <= columns <= sheetColumnsRange[1]:
    raise ValueError(f"a contact sheet has {sheetColumnsRange[0]}-{sheetColumnsRange[1]} columns, not {columns}")
  rows = math.ceil(len(cells) / columns)
  cellSide = min(cellSideLimit, sheetLongEdgeLimit // columns, sheetLongEdgeLimit // rows - labelStripHeight)
  sheet = Image.new("RGB", (columns * cellSide, rows * (cellSide + labelStripHeight)), sheetBackground)
  draw = ImageDraw.Draw(sheet)
  for index, (image, label) in enumerate(cells):
    thumbnail = opaque(image)
    thumbnail.thumbnail((cellSide, cellSide), Image.Resampling.LANCZOS)
    left, top = (index % columns) * cellSide, (index // columns) * (cellSide + labelStripHeight)
    sheet.paste(thumbnail, (left + (cellSide - thumbnail.width) // 2, top + (cellSide - thumbnail.height) // 2))
    draw.text((left + 4, top + cellSide + 4), label, fill=labelColor)
  buffer = io.BytesIO()
  sheet.save(buffer, "JPEG", quality=sheetJPEGQuality)
  return buffer.getvalue()


def fitted(rgba, side):
  """rgba scaled (Lanczos, colour weighted by alpha) so its long side is side."""
  width, height = imageOperations.imageSize(rgba)
  scale = side / max(width, height)
  return imageOperations.resizePremultiplied(rgba, (max(1, round(width * scale)), max(1, round(height * scale))))


def onBackground(rgba, color):
  return imageOperations.toImage(imageOperations.composite(rgba, color))


def quantizedColor(color):
  return tuple(round(channel * 255) for channel in color)


def reviewColumns(sizes, backgrounds):
  return [f"{size} px on {background}" for background in backgrounds for size in sizes] + \
    [f"{magnifiedSide} px at {magnification}x on {backgrounds[0]}"]


def iconReviewImage(icons, sizes, backgrounds):
  """A row per (rgba, label) icon at each size on each background, then 32 px magnified 4x on the first background."""
  magnifiedWidth = magnifiedSide * magnification
  rowHeight = max(max(sizes) + 2 * reviewGap, reviewRowHeightMinimum)
  panelWidth = sum(sizes) + reviewGap * (len(sizes) + 1)
  magnifiedPanelWidth = magnifiedWidth + 2 * reviewGap
  width = reviewLabelWidth + len(backgrounds) * (panelWidth + reviewGap) + magnifiedPanelWidth + reviewGap
  height = len(icons) * (rowHeight + reviewGap) + reviewGap
  if max(width, height) > sheetLongEdgeLimit:
    raise ValueError(f"the review sheet would be {width}x{height} px, over {sheetLongEdgeLimit} px on a side, where it "
      "would no longer show icons at true pixel size; split the call")
  sheet = Image.new("RGB", (width, height), sheetBackground)
  draw = ImageDraw.Draw(sheet)
  for row, (rgba, label) in enumerate(icons):
    top = reviewGap + row * (rowHeight + reviewGap)
    draw.text((reviewGap, top + rowHeight // 2 - 6), label[:reviewLabelCharacters], fill=labelColor)
    left = reviewLabelWidth
    for background in backgrounds:
      color = imageOperations.hexColor(background)
      draw.rectangle((left, top, left + panelWidth - 1, top + rowHeight - 1), fill=quantizedColor(color))
      cellLeft = left + reviewGap
      for size in sizes:
        icon = onBackground(fitted(rgba, size), color)
        sheet.paste(icon, (cellLeft + (size - icon.width) // 2, top + (rowHeight - icon.height) // 2))
        cellLeft += size + reviewGap
      left += panelWidth + reviewGap
    color = imageOperations.hexColor(backgrounds[0])
    draw.rectangle((left, top, left + magnifiedPanelWidth - 1, top + rowHeight - 1), fill=quantizedColor(color))
    small = onBackground(fitted(rgba, magnifiedSide), color)
    magnified = small.resize((small.width * magnification, small.height * magnification), Image.Resampling.NEAREST)
    sheet.paste(magnified, (left + reviewGap + (magnifiedWidth - magnified.width) // 2,
      top + (rowHeight - magnified.height) // 2))
  return sheet


def iconReviewSheet(icons, sizes, backgrounds):
  return imageOperations.encodeImage(iconReviewImage(icons, sizes, backgrounds), "PNG")


def circleOverlay(rgba, circle):
  """The source fitted into 512 px over the dark preview background, with the circle and its centre drawn on it."""
  width, height = imageOperations.imageSize(rgba)
  scale = overlaySide / max(width, height)
  image = onBackground(fitted(rgba, overlaySide), previewDark)
  centreX, centreY, radius = (value * scale for value in circle)
  draw = ImageDraw.Draw(image)
  draw.ellipse((centreX - radius, centreY - radius, centreX + radius, centreY + radius), outline=overlayColor, width=2)
  draw.line((centreX - 6, centreY, centreX + 6, centreY), fill=overlayColor, width=1)
  draw.line((centreX, centreY - 6, centreX, centreY + 6), fill=overlayColor, width=1)
  return image


def medallionReview(sourceRGBA, circle, cutRGBA, label):
  """A PNG of the source with the cut circle drawn on it beside the cut medallion's icon review row."""
  overlay = circleOverlay(sourceRGBA, circle)
  icons = iconReviewImage([(cutRGBA, label)], reviewSizes, reviewBackgrounds)
  sheet = Image.new("RGB", (overlay.width + reviewGap + icons.width, max(overlay.height, icons.height)), sheetBackground)
  sheet.paste(overlay, (0, 0))
  sheet.paste(icons, (overlay.width + reviewGap, 0))
  return imageOperations.encodeImage(sheet, "PNG")


def checkerboard(size):
  width, height = size
  squares = (numpy.arange(height)[:, None] // checkerSquare + numpy.arange(width)[None, :] // checkerSquare) % 2
  return numpy.where(squares[..., None] == 0, numpy.array(checkerColors[0]), numpy.array(checkerColors[1]))


def imagePreview(rgba):
  """A JPEG of at most 1024 px, never enlarged; a transparent image is shown over dark, light, and a checkerboard."""
  width, height = imageOperations.imageSize(rgba)
  if not imageOperations.hasTransparency(rgba):
    scale = min(1, previewLongEdge / max(width, height))
    small = imageOperations.resizePremultiplied(rgba, (max(1, round(width * scale)), max(1, round(height * scale))))
    return imageOperations.encodeImage(imageOperations.toImage(small[..., :3]), "JPEG", previewJPEGQuality)
  panelLimit = (previewLongEdge - 2 * reviewGap) // 3
  scale = min(1, panelLimit / width, previewLongEdge / height)
  size = (max(1, round(width * scale)), max(1, round(height * scale)))
  small = imageOperations.resizePremultiplied(rgba, size)
  panels = [onBackground(small, previewDark), onBackground(small, previewLight), onBackground(small, checkerboard(size))]
  sheet = Image.new("RGB", (3 * size[0] + 2 * reviewGap, size[1]), sheetBackground)
  for index, panel in enumerate(panels):
    sheet.paste(panel, (index * (size[0] + reviewGap), 0))
  return imageOperations.encodeImage(sheet, "JPEG", previewJPEGQuality)


def panelsPreview(panels, isVertical):
  """A JPEG of RGB float panels laid out down or across with gaps, scaled to at most 1024 px and never enlarged."""
  images = [imageOperations.toImage(panel) for panel in panels]
  if isVertical:
    size = (max(image.width for image in images), sum(image.height for image in images) + reviewGap * (len(images) - 1))
  else:
    size = (sum(image.width for image in images) + reviewGap * (len(images) - 1), max(image.height for image in images))
  sheet = Image.new("RGB", size, sheetBackground)
  offset = 0
  for image in images:
    sheet.paste(image, (0, offset) if isVertical else (offset, 0))
    offset += (image.height if isVertical else image.width) + reviewGap
  sheet.thumbnail((previewLongEdge, previewLongEdge), Image.Resampling.LANCZOS)
  return imageOperations.encodeImage(sheet, "JPEG", previewJPEGQuality)
