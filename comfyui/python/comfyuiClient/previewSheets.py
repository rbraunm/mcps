import io
import math

from PIL import Image, ImageDraw

sheetLongEdgeLimit = 1568
cellSideLimit = 512
labelStripHeight = 20
sheetColumnsLimit = 4
# Ten rows of four keep each cell at least 128 px within the long edge limit.
sheetCellsLimit = 40
sheetJPEGQuality = 88
sheetBackground = (32, 32, 32)
labelColor = (230, 230, 230)


def opaque(image):
  """RGB, with any alpha composited onto the sheet background."""
  if "A" not in image.getbands():
    return image.convert("RGB")
  background = Image.new("RGBA", image.size, sheetBackground + (255,))
  return Image.alpha_composite(background, image.convert("RGBA")).convert("RGB")


def generationSheet(cells):
  """A JPEG contact sheet of 1-40 (image, label) cells, within Claude Code's inline image limits."""
  if not 1 <= len(cells) <= sheetCellsLimit:
    raise ValueError(f"a contact sheet holds 1-{sheetCellsLimit} images, not {len(cells)}")
  columns = min(sheetColumnsLimit, math.ceil(math.sqrt(len(cells))))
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
