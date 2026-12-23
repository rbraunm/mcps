"""The one rule for what a video stream's pixels mean, used wherever pixels are converted: review pictures, the
renderer and the analysis. A stream's own matrix and range tags are believed. Where it carries none, RGB pixels are
RGB at full range, and YUV pixels are limited range with a matrix decided by frame size, as players decide it:
BT.709 for a frame at least 1280 wide or more than 576 high, BT.601 for a smaller one. ffmpeg is never left to
assume: every conversion is told the matrix and range it starts from, and the renderer's those it ends in.

Grey pixels (a grey PNG, JPEG or TIFF, a clip stored without colour, each with or without alpha) hold levels and
no colour, so no matrix acts on them and whatever matrix tag they carry means nothing: a grey level is that level
of red, green and blue, at full range. ffmpeg itself takes grey so: it reads every grey stream as full range,
whatever the file says, and its scaler turns grey levels into R'G'B' as they are whatever range it is told. A grey
stream that reads as limited range all the same is refused, because nothing here would stretch its levels."""
from videoEdit.mediaTools import MediaError

unknown = "unknown"
rgbMatrix = "gbr"
# Stands where a matrix would for grey pixels, which have none.
greyLevels = "grey"
# Grey levels of full range brought into limited range, level by level, rounded: what the scaler does to the
# brightness of YUV, and does not do to grey.
squeezed = "lut=y='floor(val*219/255+16.5)'"
highDefinitionMatrix = "bt709"
standardDefinitionMatrix = "smpte170m"
# The YUV matrices ffmpeg's scaler converts from and to.
handledMatrices = ("bt709", "fcc", "bt470bg", "smpte170m", "smpte240m", "bt2020nc")
ranges = ("tv", "pc")


def matrixBySize(width, height):
  return highDefinitionMatrix if width >= 1280 or height > 576 else standardDefinitionMatrix


def colourOf(tools, video):
  """(matrix, range) of a measured video stream, in ffmpeg's names: its tags, and the rule where it has none; for
  grey pixels greyLevels stands in the matrix's place."""
  _, isRGB, _, isGrey, _ = tools.pixelFormat(video.pixelFormat)
  matrix, pixelRange = video.colour.matrix, video.colour.range
  if isGrey:
    if pixelRange not in (unknown, "pc"):
      raise MediaError(f"the video holds grey pixels ({video.pixelFormat}) and is tagged with the colour range "
        f"{pixelRange}; grey is taken at full range, as ffmpeg takes it")
    return greyLevels, "pc"
  if isRGB:
    if matrix not in (unknown, rgbMatrix):
      raise MediaError(f"the video holds RGB pixels ({video.pixelFormat}) and is tagged with the colour matrix {matrix}")
    matrix = rgbMatrix
  elif matrix == unknown:
    matrix = matrixBySize(video.width, video.height)
  elif matrix not in handledMatrices:
    raise MediaError(f"the video is tagged with the colour matrix {matrix}; the matrices handled are "
      f"{', '.join(handledMatrices)}")
  if pixelRange == unknown:
    pixelRange = "pc" if isRGB else "tv"
  elif pixelRange not in ranges:
    raise MediaError(f"the video is tagged with the colour range {pixelRange}")
  return matrix, pixelRange


def outputColour(width, height):
  """(matrix, range) of rendered video of a frame size: what an untagged file of that size would be read as, and
  the tags the render carries."""
  return matrixBySize(width, height), "tv"


def outputPrimariesAndTransfer(matrix):
  """(primaries, transfer curve) a render in a matrix states: those of the same standard as the matrix. Nothing
  here converts primaries or curves, so this is what the render says of itself, the same on every frame, whatever
  its sources said of themselves."""
  return {highDefinitionMatrix: ("bt709", "bt709"), standardDefinitionMatrix: ("smpte170m", "smpte170m")}[matrix]


def stated(colour):
  """A filter that marks frames with the matrix and range they are in, so that nothing after it assumes them;
  grey with its range alone."""
  if colour[0] == greyLevels:
    return f"setparams=range={colour[1]}"
  return f"setparams=colorspace={colour[0]}:range={colour[1]}"


def statedWhole(colour):
  """A filter that marks rendered frames with their whole colour description: matrix, range, primaries and
  transfer curve. Every piece of a render ends with it, so the joined stream carries one description from its
  first frame to its last."""
  primaries, transfer = outputPrimariesAndTransfer(colour[0])
  return f"{stated(colour)}:color_primaries={primaries}:color_trc={transfer}"


def converting(colour):
  """The options of a scale filter that make it put out a matrix and range."""
  return f"out_color_matrix={colour[0]}:out_range={colour[1]}"


def brightnessColour(video, colour):
  """(matrix, range) in which a clip's brightness is measured: limited range, in the clip's own matrix, or for RGB
  pixels the matrix of its frame size."""
  return matrixBySize(video.width, video.height) if colour[0] == rgbMatrix else colour[0], "tv"


def asBrightness(video, colour):
  """The filters after which a clip's frames hold its brightness at limited range, whatever it is stored in: video
  black is then 16 for every clip. Grey levels are that brightness once they are squeezed into limited range."""
  if colour[0] == greyLevels:
    return f"{stated(colour)},{squeezed}"
  return f"{stated(colour)},scale={converting(brightnessColour(video, colour))}"
