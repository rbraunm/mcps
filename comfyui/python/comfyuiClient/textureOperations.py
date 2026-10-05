"""Texture maths on the CPU: zonewright's measures, wrap-aware resizing, finishing to targets, palette transfer, normal
maps, and stitched transition strips. Colours are sRGB floats in 0-1; luma is zonewright's (0.299, 0.587, 0.114)."""
import math

import numpy
from PIL import Image

textureModes = ("RGB", "RGBA", "L", "P")
lumaWeights = numpy.array([0.299, 0.587, 0.114])
seamPercentile = 90
tilingSeamRatio = 1.5
octaveEdges = (1, 2, 4, 8, 16, 32, 64, 128, 256)
largeScaleDivisor = 16
tilingAxes = {"both": (True, True), "horizontal": (True, False)}
axisNames = ("x", "y")
lanczosSupport = 3
saturationScaleLimit = 16
bisectionSteps = 60
flattenRounds = 100
normalStrengthRange = (1, 40)
stitchEdgeMargin = 1 / 16
hardFringePixels = 2
softGrainAmplitude = 0.8
srgbToXYZ = numpy.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750],
  [0.0193339, 0.1191920, 0.9503041]])
xyzToSRGB = numpy.linalg.inv(srgbToXYZ)
whiteD65 = numpy.array([0.95047, 1.0, 1.08883])
labDelta = 6 / 29


def readTexture(path):
  """An opaque texture (RGB, RGBA, L, or palette, as zonewright's extracted BMP and DDS files are) as RGB floats."""
  with Image.open(path) as image:
    image.load()
    if image.mode not in textureModes:
      raise ValueError(f"texture {path} is mode {image.mode}; {', '.join(textureModes)} are accepted")
    rgba = numpy.asarray(image.convert("RGBA"), dtype=numpy.float64) / 255
  if (rgba[..., 3] < 1).any():
    raise ValueError(f"texture {path} has transparent pixels; textures here are opaque")
  return rgba[..., :3]


def isPowerOfTwo(value):
  return value > 0 and value & (value - 1) == 0


def luma(rgb):
  return rgb @ lumaWeights


def seamRatios(rgb):
  """zonewright's seam measure: how much opposite edges differ, across x then y, against the 90th percentile of how
  much neighbouring columns (rows) differ inside the image; None where the image has no variation to compare with."""
  ratios = []
  for axis in (1, 0):
    neighbors = numpy.abs(numpy.diff(rgb, axis=axis)).mean(axis=(0 if axis == 1 else 1, 2))
    typical = float(numpy.percentile(neighbors, seamPercentile))
    edge = float(numpy.abs(numpy.take(rgb, 0, axis=axis) - numpy.take(rgb, -1, axis=axis)).mean())
    ratios.append(round(edge / typical, 2) if typical > 1e-6 else None)
  return ratios


def seamFailures(ratios, tiling):
  """'x 2.31' for each axis that tiles but whose seam ratio is over 1.5 or unmeasurable."""
  return [f"{name} {ratio}" for name, ratio, wraps in zip(axisNames, ratios, tilingAxes[tiling])
    if wraps and (ratio is None or ratio > tilingSeamRatio)]


def meanSaturation(rgb):
  """The mean HSV saturation of the colours as they will be written, clipped to 0-1."""
  clipped = numpy.clip(rgb, 0, 1)
  maximum, minimum = clipped.max(axis=2), clipped.min(axis=2)
  return float(numpy.where(maximum > 0, (maximum - minimum) / numpy.where(maximum > 0, maximum, 1), 0).mean())


def wrapBlur(field, sigma):
  """A Gaussian blur that wraps at the edges, done in the frequency domain."""
  height, width = field.shape
  frequencyY = numpy.fft.fftfreq(height)[:, None]
  frequencyX = numpy.fft.fftfreq(width)[None, :]
  kernel = numpy.exp(-2 * (numpy.pi * sigma) ** 2 * (frequencyX ** 2 + frequencyY ** 2))
  return numpy.real(numpy.fft.ifft2(numpy.fft.fft2(field) * kernel))


def largeScale(lumaField):
  """Luma blurred with wrap at sigma = short side / 16: the shading the eye reads as repetition when tiled."""
  return wrapBlur(lumaField, min(lumaField.shape) / largeScaleDivisor)


def spectralFacts(lumaField):
  """The share of luma variance in each octave of 1-256 cycles per texture, and the median frequency."""
  height, width = lumaField.shape
  power = numpy.abs(numpy.fft.fft2(lumaField - lumaField.mean())) ** 2
  radius = numpy.hypot(numpy.fft.fftfreq(height)[:, None] * height, numpy.fft.fftfreq(width)[None, :] * width)
  total = power.sum()
  if total <= 0:
    raise ValueError("the texture is flat; it has no spectrum to measure")
  shares = [round(float(power[(radius >= low) & (radius < high)].sum() / total), 3)
    for low, high in zip(octaveEdges[:-1], octaveEdges[1:])]
  order = numpy.argsort(radius.ravel())
  cumulative = numpy.cumsum(power.ravel()[order]) / total
  return shares, round(float(radius.ravel()[order][numpy.searchsorted(cumulative, 0.5)]), 1)


def measureTexture(rgb):
  """Brightness and contrast (luma mean and deviation), mean HSV saturation, large-scale deviation, octave shares,
  median frequency, and seam ratios, as zonewright and the EQ texture survey measure them."""
  lumaField = luma(rgb)
  shares, medianFrequency = spectralFacts(lumaField)
  return {"seamRatios": seamRatios(rgb), "brightness": round(float(lumaField.mean()), 3),
    "contrast": round(float(lumaField.std()), 3), "saturation": round(meanSaturation(rgb), 3),
    "largeScaleStd": round(float(largeScale(lumaField).std()), 4), "octaveShares": shares,
    "medianFrequency": medianFrequency}


def wrapResize(rgb, size, tiling):
  """Lanczos to size (width, height) with the tiling axes wrapped, so a texture that tiles still tiles."""
  height, width = rgb.shape[:2]
  targetWidth, targetHeight = size
  wrapsX, wrapsY = tilingAxes[tiling]
  padX = math.ceil(lanczosSupport * max(width / targetWidth, 1)) if wrapsX else 0
  padY = math.ceil(lanczosSupport * max(height / targetHeight, 1)) if wrapsY else 0
  padded = numpy.pad(rgb, ((padY, padY), (padX, padX), (0, 0)), mode="wrap").astype(numpy.float32)
  box = (padX, padY, padX + width, padY + height)
  return numpy.stack([numpy.asarray(Image.fromarray(numpy.ascontiguousarray(padded[..., channel]), "F").resize(size,
    Image.Resampling.LANCZOS, box=box), dtype=numpy.float64) for channel in range(3)], axis=2)


def withLumaChange(rgb, change):
  """rgb with luma moved by change and chroma kept: the same amount added to every channel."""
  return rgb + change[..., None]


def flattenLargeScale(rgb, maximum):
  """Large-scale luma deviation brought down to maximum where it is larger, by subtracting c times that deviation from
  luma; detail and chroma are untouched."""
  low = largeScale(luma(rgb))
  deviation = low - low.mean()
  if float(deviation.std()) <= maximum:
    return rgb
  # The large scale of the result is deviation - c * blur(deviation), whose variance is quadratic in c; the smaller
  # root is the least change that reaches the maximum.
  blurred = largeScale(deviation)
  deviationVariance, blurredVariance = float((deviation ** 2).mean()), float((blurred ** 2).mean())
  covariance = float((deviation * blurred).mean())
  discriminant = covariance ** 2 - blurredVariance * (deviationVariance - maximum ** 2)
  if discriminant < 0:
    lowest = math.sqrt(deviationVariance - covariance ** 2 / blurredVariance)
    raise ValueError(f"the large-scale shading cannot be flattened to {maximum}; the least it reaches is {lowest:.4f}")
  return withLumaChange(rgb, -deviation * (covariance - math.sqrt(discriminant)) / blurredVariance)


def setContrast(rgb, contrast):
  lumaField = luma(rgb)
  lumaStd = float(lumaField.std())
  if lumaStd < 1e-6:
    raise ValueError("the texture is flat; it has no contrast to scale")
  return withLumaChange(rgb, (lumaField - lumaField.mean()) * (contrast / lumaStd - 1))


def setBrightness(rgb, brightness):
  lumaField = luma(rgb)
  return withLumaChange(rgb, numpy.full(lumaField.shape, brightness - float(lumaField.mean())))


def setSaturation(rgb, saturation):
  """Chroma (rgb - luma) scaled by the factor that gives the mean HSV saturation; luma is untouched."""
  lumaField = luma(rgb)[..., None]
  chroma = rgb - lumaField

  def saturationAt(scale):
    return meanSaturation(lumaField + chroma * scale)

  highest = saturationAt(saturationScaleLimit)
  if saturation > highest:
    raise ValueError(f"saturation {saturation} is out of reach: scaling this texture's colour {saturationScaleLimit}x "
      f"gives {highest:.3f}")
  low, high = 0.0, float(saturationScaleLimit)
  for _ in range(bisectionSteps):
    middle = (low + high) / 2
    low, high = (middle, high) if saturationAt(middle) < saturation else (low, middle)
  return lumaField + chroma * ((low + high) / 2)


def flattenAtContrast(rgb, contrast, maximum):
  """Contrast set and large-scale deviation held to maximum together: each flatten lowers the contrast a little and
  each contrast step raises the large scale with it, so the two alternate until both hold."""
  finished = setContrast(rgb, contrast)
  for _ in range(flattenRounds):
    if float(largeScale(luma(finished)).std()) <= maximum * (1 + 1e-9):
      return finished
    finished = setContrast(flattenLargeScale(finished, maximum), contrast)
  raise ValueError(f"contrast {contrast} and largeScaleStd {maximum} did not settle in {flattenRounds} rounds")


def finishToTargets(rgb, targets):
  """Contrast and the large-scale ceiling, brightness, then saturation, so each target holds exactly before clipping;
  and the share of channel values the result pushes out of 0-1."""
  finished = flattenAtContrast(rgb, targets["contrast"], targets["largeScaleStd"])
  finished = setBrightness(finished, targets["brightness"])
  finished = setSaturation(finished, targets["saturation"])
  return finished, float(((finished < 0) | (finished > 1)).mean())


def linearFromSRGB(values):
  magnitude = numpy.abs(values)
  return numpy.sign(values) * numpy.where(magnitude <= 0.04045, magnitude / 12.92, ((magnitude + 0.055) / 1.055) ** 2.4)


def srgbFromLinear(values):
  magnitude = numpy.abs(values)
  return numpy.sign(values) * numpy.where(magnitude <= 0.0031308, magnitude * 12.92,
    1.055 * magnitude ** (1 / 2.4) - 0.055)


def labFromSRGB(rgb):
  """CIELAB (D65) of sRGB floats; out-of-gamut values map through the curves' odd extensions."""
  xyz = linearFromSRGB(rgb) @ srgbToXYZ.T / whiteD65
  curved = numpy.where(xyz > labDelta ** 3, numpy.cbrt(xyz), xyz / (3 * labDelta ** 2) + 4 / 29)
  return numpy.stack([116 * curved[..., 1] - 16, 500 * (curved[..., 0] - curved[..., 1]),
    200 * (curved[..., 1] - curved[..., 2])], axis=-1)


def srgbFromLab(lab):
  curvedY = (lab[..., 0] + 16) / 116
  curved = numpy.stack([curvedY + lab[..., 1] / 500, curvedY, curvedY - lab[..., 2] / 200], axis=-1)
  xyz = numpy.where(curved > labDelta, curved ** 3, 3 * labDelta ** 2 * (curved - 4 / 29)) * whiteD65
  return srgbFromLinear(xyz @ xyzToSRGB.T)


def colourStatistics(labPixels):
  """Mean and covariance of rows of Lab colours."""
  return labPixels.mean(axis=0), numpy.cov(labPixels, rowvar=False, bias=True)


def symmetricSquareRoot(matrix):
  values, vectors = numpy.linalg.eigh(matrix)
  return vectors @ numpy.diag(numpy.sqrt(numpy.clip(values, 0, None))) @ vectors.T


def transferPalette(rgb, targetMean, targetCovariance):
  """The texture's Lab colours mapped by the Monge-Kantorovich linear transfer (Pitie and Kokaram, 2007), the affine map
  that gives them the target mean and covariance while moving them least."""
  lab = labFromSRGB(rgb).reshape(-1, 3)
  mean, covariance = colourStatistics(lab)
  eigenvalues = numpy.linalg.eigvalsh(covariance)
  if eigenvalues[0] <= eigenvalues[-1] * 1e-9:
    raise ValueError("the texture's colours vary along fewer than three directions, so no palette can be mapped onto it")
  root = symmetricSquareRoot(covariance)
  inverseRoot = numpy.linalg.inv(root)
  transport = inverseRoot @ symmetricSquareRoot(root @ targetCovariance @ root) @ inverseRoot
  return srgbFromLab(((lab - mean) @ transport.T + targetMean).reshape(rgb.shape))


def guideStatistics(guides):
  """The median of each target over guide textures (RGB floats) and their pooled Lab mean and covariance."""
  measures = [measureTexture(guide) for guide in guides]
  targets = {name: round(float(numpy.median([measure[name] for measure in measures])), 4)
    for name in ("brightness", "contrast", "saturation", "largeScaleStd")}
  mean, covariance = colourStatistics(numpy.concatenate([labFromSRGB(guide).reshape(-1, 3) for guide in guides]))
  return targets, mean, covariance


def normalDerivatives(lumaField, tiling):
  """Central differences of luma rightward and downward, wrapping on the axes that tile."""
  derivativeX = (numpy.roll(lumaField, -1, axis=1) - numpy.roll(lumaField, 1, axis=1)) / 2
  if tilingAxes[tiling][1]:
    derivativeY = (numpy.roll(lumaField, -1, axis=0) - numpy.roll(lumaField, 1, axis=0)) / 2
  else:
    derivativeY = numpy.gradient(lumaField, axis=0)
  return derivativeX, derivativeY


def tiltRMS(slopeSquared, strength):
  """The RMS of the unit normals' x and y components for normalize(-k dx, -k dy, 1) at strength k."""
  scaled = strength ** 2 * slopeSquared
  return math.sqrt(float((scaled / (scaled + 1)).mean()) / 2)


def normalMap(rgb, rmsTilt, blurSigma, tiling):
  """Unit normals normalize(-k dL/dx, -k dL/dy, 1) in the DirectX convention (y down the image) with k solved so the
  RMS of x and y is rmsTilt; and k."""
  lumaField = luma(rgb)
  if blurSigma > 0:
    lumaField = wrapBlur(lumaField, blurSigma)
  derivativeX, derivativeY = normalDerivatives(lumaField, tiling)
  slopeSquared = derivativeX ** 2 + derivativeY ** 2
  lowest, highest = normalStrengthRange
  if tiltRMS(slopeSquared, highest) < rmsTilt:
    raise ValueError(f"the diffuse is too flat for rmsTilt {rmsTilt}: even strength {highest} tilts the normals only "
      f"{tiltRMS(slopeSquared, highest):.3f}")
  if tiltRMS(slopeSquared, lowest) > rmsTilt:
    raise ValueError(f"the diffuse is too busy for rmsTilt {rmsTilt}: strength {lowest} already tilts the normals "
      f"{tiltRMS(slopeSquared, lowest):.3f}")
  low, high = float(lowest), float(highest)
  for _ in range(bisectionSteps):
    middle = (low + high) / 2
    low, high = (middle, high) if tiltRMS(slopeSquared, middle) < rmsTilt else (low, middle)
  strength = (low + high) / 2
  normals = numpy.stack([-strength * derivativeX, -strength * derivativeY, numpy.ones(lumaField.shape)], axis=2)
  return normals / numpy.linalg.norm(normals, axis=2, keepdims=True), strength


def encodeNormals(normals):
  """8-bit RGB of unit normals, n * 0.5 + 0.5, blue stored."""
  return numpy.round((normals + 1) * 127.5).astype(numpy.uint8)


def decodeNormals(pixels):
  return pixels.astype(numpy.float64) / 127.5 - 1


def periodicCurve(width, exponent, random):
  """A curve over width columns from integer frequencies 1..width/4 with amplitude f^-exponent and seeded phases,
  scaled so its largest excursion is 1; it repeats exactly across the width."""
  columns = numpy.arange(width)
  frequencies = numpy.arange(1, width // 4 + 1)
  phases = random.uniform(0, 2 * numpy.pi, len(frequencies))
  curve = (frequencies[:, None] ** -exponent * numpy.sin(2 * numpy.pi * frequencies[:, None] * columns[None, :] / width
    + phases[:, None])).sum(axis=0)
  return curve / numpy.abs(curve).max()


def periodicGrain(height, width, random):
  """Per-pixel grain in -1..1: half smooth noise that wraps, half white noise."""
  frequencyY = numpy.fft.fftfreq(height)[:, None] * height
  frequencyX = numpy.fft.fftfreq(width)[None, :] * width
  lowPass = numpy.exp(-(frequencyX ** 2 + frequencyY ** 2) / (2 * (width / 16) ** 2))
  smooth = numpy.real(numpy.fft.ifft2(numpy.fft.fft2(random.normal(size=(height, width))) * lowPass))
  return 0.5 * smooth / numpy.abs(smooth).max() + 0.5 * random.uniform(-1, 1, (height, width))


def borderBand(style, boundary, wander, ramp, height):
  """The lowest and highest share of the height, from the bottom, that the border's mixed pixels reach."""
  halfBand = ramp / 2 if style == "soft" else hardFringePixels / (2 * height)
  return boundary - wander - halfBand, boundary + wander + halfBand


def transitionMask(size, style, boundary, wander, ramp, seed):
  """The own ground's weight per pixel (1 own, 0 neighbour), with the border along the bottom-up share boundary,
  wandering by wander, the last 1/16 of the rows at each edge pure, and the border repeating across the width; and the
  border curve in rows."""
  width, height = size
  random = numpy.random.default_rng(seed)
  border = boundary + wander * periodicCurve(width, 1.0 if style == "soft" else 0.5, random)
  fromBottom = 1 - (numpy.arange(height)[:, None] + 0.5) / height
  distance = fromBottom - border[None, :]
  if style == "soft":
    ramped = numpy.clip(distance / ramp + 0.5, 0, 1)
    mask = numpy.clip(ramped + softGrainAmplitude * periodicGrain(height, width, random) * 4 * ramped * (1 - ramped), 0, 1)
  else:
    ramped = numpy.clip(distance * height / hardFringePixels + 0.5, 0, 1)
    mask = ramped * ramped * (3 - 2 * ramped)
  mask = numpy.where(fromBottom < stitchEdgeMargin, 0.0, numpy.where(fromBottom > 1 - stitchEdgeMargin, 1.0, mask))
  return mask, (1 - border) * height - 0.5


def stitchFacts(mask, borderRows):
  """The share of pure pixels, the share of rows holding mixed ones, and the border's length over the width."""
  mixed = (mask > 0) & (mask < 1)
  steps = numpy.diff(numpy.append(borderRows, borderRows[0]))
  return {"pureShare": round(float(1 - mixed.mean()), 3), "rampShare": round(float(mixed.any(axis=1).mean()), 3),
    "borderLengthRatio": round(float(numpy.hypot(1, steps).sum() / len(borderRows)), 2)}


def stitch(own, neighbor, mask):
  return mask[..., None] * own + (1 - mask[..., None]) * neighbor


def tiled(rgb, tiling):
  """The texture repeated 2x2, or 3 times across when it tiles horizontally only."""
  return numpy.tile(rgb, (2, 2, 1) if tiling == "both" else (1, 3, 1))
