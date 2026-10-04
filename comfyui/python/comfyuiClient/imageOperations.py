import io
import math

import numpy
from PIL import Image, ImageOps

acceptedModes = ("RGB", "RGBA", "L")
# Below half an 8-bit step, alpha quantizes to 0 and the colour divided out of it is ringing noise.
visibleAlpha = 0.5 / 255


def readImage(path):
  """The image, turned upright by its EXIF orientation, as straight-alpha RGBA floats in 0-1."""
  with Image.open(path) as image:
    image.load()
    if image.mode not in acceptedModes:
      raise ValueError(f"image {path} is mode {image.mode}; RGB, RGBA, and L are accepted")
    return numpy.asarray(ImageOps.exif_transpose(image).convert("RGBA"), dtype=numpy.float64) / 255


def hasTransparency(rgba):
  return bool((rgba[..., 3] < 1).any())


def imageSize(rgba):
  return rgba.shape[1], rgba.shape[0]


def resizePremultiplied(rgba, size, box=None):
  """Lanczos to size (width, height) with colour weighted by alpha; any part of box past the image is transparent."""
  width, height = imageSize(rgba)
  left, top, right, bottom = box if box is not None else (0, 0, width, height)
  padLeft, padTop = max(0, math.ceil(-left)), max(0, math.ceil(-top))
  padRight, padBottom = max(0, math.ceil(right - width)), max(0, math.ceil(bottom - height))
  planes = numpy.concatenate([rgba[..., :3] * rgba[..., 3:], rgba[..., 3:]], axis=2).astype(numpy.float32)
  planes = numpy.pad(planes, ((padTop, padBottom), (padLeft, padRight), (0, 0)))
  shiftedBox = (left + padLeft, top + padTop, right + padLeft, bottom + padTop)
  resized = numpy.stack([numpy.asarray(Image.fromarray(numpy.ascontiguousarray(planes[..., channel]), "F").resize(size,
    Image.Resampling.LANCZOS, box=shiftedBox), dtype=numpy.float64) for channel in range(4)], axis=2)
  alpha = resized[..., 3]
  visible = alpha >= visibleAlpha
  # Colour is divided by the alpha Lanczos gave it, overshoot included, or a flat colour brightens where alpha rings.
  rgb = numpy.where(visible[..., None], resized[..., :3] / numpy.where(visible, alpha, 1)[..., None], 0)
  return numpy.concatenate([numpy.clip(rgb, 0, 1), numpy.where(visible, numpy.clip(alpha, 0, 1), 0)[..., None]], axis=2)


def composite(rgba, background):
  """RGB floats of rgba laid over background, an (r, g, b) in 0-1 or an RGB array of the same size."""
  alpha = rgba[..., 3:]
  return rgba[..., :3] * alpha + numpy.asarray(background, dtype=numpy.float64) * (1 - alpha)


def toImage(values):
  """An 8-bit Pillow image of RGB or RGBA floats; it carries no metadata."""
  quantized = numpy.round(numpy.clip(values, 0, 1) * 255).astype(numpy.uint8)
  return Image.fromarray(numpy.ascontiguousarray(quantized), "RGBA" if values.shape[2] == 4 else "RGB")


def encodeImage(image, imageFormat, quality=None):
  buffer = io.BytesIO()
  image.save(buffer, imageFormat, **({} if quality is None else {"quality": quality}))
  return buffer.getvalue()


def coverBox(sourceSize, targetSize, focusX, focusY):
  """The cover crop's source region, centred on the focus within the image, and its shrink factor (under 1 upscales)."""
  sourceWidth, sourceHeight = sourceSize
  width, height = targetSize
  reduction = min(sourceWidth / width, sourceHeight / height)
  # Rounding can put width * reduction a hair past the image, which would pad a transparent column into the filter.
  cropWidth, cropHeight = min(width * reduction, sourceWidth), min(height * reduction, sourceHeight)
  left = min(max(focusX * sourceWidth - cropWidth / 2, 0), sourceWidth - cropWidth)
  top = min(max(focusY * sourceHeight - cropHeight / 2, 0), sourceHeight - cropHeight)
  return (left, top, left + cropWidth, top + cropHeight), reduction


def hexColor(text):
  return tuple(int(text[index:index + 2], 16) / 255 for index in (1, 3, 5))
