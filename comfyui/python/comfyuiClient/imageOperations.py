import io
import math

import numpy
from PIL import Image, ImageOps

acceptedModes = ("RGB", "RGBA", "L")
# Below half an 8-bit step, alpha quantizes to 0 and the colour divided out of it is ringing noise.
visibleAlpha = 0.5 / 255
borderShare = 0.02
blackPointLimit = 16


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
  options = {} if quality is None else {"quality": quality}
  if imageFormat == "WEBP":
    # Without exact, libwebp replaces the colour under transparent pixels, undoing a bleed.
    options["exact"] = True
  buffer = io.BytesIO()
  image.save(buffer, imageFormat, **options)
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


def borderPixels(values):
  """The pixels of the ring 2% of the short side wide (at least one pixel) around the frame, one row per pixel."""
  height, width, channels = values.shape
  band = max(1, round(min(width, height) * borderShare))
  return numpy.concatenate([values[:band].reshape(-1, channels), values[-band:].reshape(-1, channels),
    values[band:-band, :band].reshape(-1, channels), values[band:-band, -band:].reshape(-1, channels)])


def withAlpha(rgb, alpha):
  """Straight-alpha RGBA of rgb and alpha, with alpha that would quantize to 0 made 0 and the colour under it black."""
  visible = alpha >= visibleAlpha
  return numpy.concatenate([numpy.where(visible[..., None], rgb, 0), numpy.where(visible, alpha, 0)[..., None]], axis=2)


def maxChannelCutout(rgba):
  """An emissive subject lifted off black, and its black point in levels of 255: the border ring's brightest channel
  value, which and everything darker becomes transparent. Levels map the black point to 0, alpha is the brightest
  channel left, and colour is divided by it, so the result laid over black is the levelled source exactly."""
  rgb = rgba[..., :3]
  blackPoint = round(float(borderPixels(rgb).max()) * 255)
  if blackPoint > blackPointLimit:
    raise ValueError(f"the background is not black: the border's brightest channel is {blackPoint}/255, over "
      f"{blackPointLimit}/255; use alpha=backgroundRemoval")
  levelled = numpy.clip((rgb - blackPoint / 255) / (1 - blackPoint / 255), 0, 1)
  alpha = levelled.max(axis=2)
  return withAlpha(levelled / numpy.where(alpha > 0, alpha, 1)[..., None], alpha), blackPoint


def maskCutout(rgba, mask):
  """The source with alpha from a foreground mask image's red channel (1 keeps), which must be the source's size."""
  if mask.shape[:2] != rgba.shape[:2]:
    raise ValueError(f"the mask is {mask.shape[1]}x{mask.shape[0]}, not the source's {rgba.shape[1]}x{rgba.shape[0]}")
  return withAlpha(rgba[..., :3], mask[..., 0])


def subjectBox(alpha, level):
  """The bounds (left, top, right, bottom) of the pixels whose alpha is at least level."""
  isSubject = alpha >= level
  rows, columns = numpy.flatnonzero(isSubject.any(axis=1)), numpy.flatnonzero(isSubject.any(axis=0))
  if not rows.size:
    raise ValueError(f"no pixel has alpha of at least {level:.3f}; the cutout would be empty")
  return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


def fitPlacement(subjectSize, box, anchor, margin):
  """The scale that contains the subject in box less margin on every side, and the subject's top-left there: centred,
  or centred across with its bottom margin px above the box's bottom."""
  width, height = subjectSize
  boxWidth, boxHeight = box
  scale = min((boxWidth - 2 * margin) / width, (boxHeight - 2 * margin) / height)
  top = boxHeight - margin - height * scale if anchor == "bottom" else (boxHeight - height * scale) / 2
  return scale, (boxWidth - width * scale) / 2, top


def fitSubject(rgba, bounds, box, anchor, margin):
  """The subject cut out at bounds and contain-fitted into box (alpha-weighted Lanczos, never enlarged), or at its own
  size padded by margin when box is None; and its scale."""
  left, top, right, bottom = bounds
  subject = rgba[top:bottom, left:right]
  if box is None:
    return numpy.pad(subject, ((margin, margin), (margin, margin), (0, 0))), 1.0
  scale, placedLeft, placedTop = fitPlacement((right - left, bottom - top), box, anchor, margin)
  if scale > 1:
    raise ValueError(f"fitting the {right - left}x{bottom - top} subject into {box[0] - 2 * margin}x{box[1] - 2 * margin} "
      f"would upscale {scale:.2f}x; generate larger or pass a smaller box")
  boxWidth, boxHeight = box
  return resizePremultiplied(subject, tuple(box), (-placedLeft / scale, -placedTop / scale,
    (boxWidth - placedLeft) / scale, (boxHeight - placedTop) / scale)), scale


def thresholdAlpha(rgba, threshold):
  """Binary alpha: opaque where alpha is at least threshold, transparent with black colour elsewhere."""
  return withAlpha(rgba[..., :3], (rgba[..., 3] >= threshold).astype(numpy.float64))


def sumBlocks(values):
  """Each 2x2 block's sum per channel, with an odd last row or column summed alone."""
  height, width, channels = values.shape
  padded = numpy.pad(values, ((0, height % 2), (0, width % 2), (0, 0)))
  return padded.reshape(padded.shape[0] // 2, 2, padded.shape[1] // 2, 2, channels).sum(axis=(1, 3))


def pushPullBleed(rgba):
  """Colour under transparent pixels filled from the nearest visible ones, alpha-weighted, through a 2x2 pyramid;
  visible pixels and all alpha are unchanged."""
  # Linear filtering (zonewright's textures, browsers scaling an image) mixes a transparent texel's colour into the edge.
  hidden = rgba[..., 3] < visibleAlpha
  if hidden.all():
    raise ValueError("every pixel is transparent; there is no colour to bleed")
  weight = numpy.where(hidden, 0, rgba[..., 3])[..., None]
  levels = [numpy.concatenate([rgba[..., :3] * weight, weight], axis=2)]
  while max(levels[-1].shape[:2]) > 1:
    levels.append(sumBlocks(levels[-1]))
  filled = levels[-1][..., :3] / levels[-1][..., 3:]
  for level in reversed(levels[:-1]):
    height, width = level.shape[:2]
    coarser = filled.repeat(2, axis=0).repeat(2, axis=1)[:height, :width]
    present = level[..., 3:] > 0
    filled = numpy.where(present, level[..., :3] / numpy.where(present, level[..., 3:], 1), coarser)
  return numpy.concatenate([numpy.where(hidden[..., None], filled, rgba[..., :3]), rgba[..., 3:]], axis=2)


def finishCutout(cutout, box, anchor, margin, alphaThreshold):
  """A cutout trimmed to its subject (the pixels at alphaThreshold or above, or every visible one), fitted, made binary
  with alphaThreshold, and bled; with the subject's bounds in source pixels and its scale."""
  bounds = subjectBox(cutout[..., 3], visibleAlpha if alphaThreshold is None else alphaThreshold)
  fitted, scale = fitSubject(cutout, bounds, box, anchor, margin)
  if alphaThreshold is not None:
    fitted = thresholdAlpha(fitted, alphaThreshold)
  return pushPullBleed(fitted), bounds, scale
