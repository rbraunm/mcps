import json
import os
import subprocess
import unittest
from fractions import Fraction

from syntheticMedia import pixelAt, projectWith, readPicture, roots, runFFmpeg, tools
from videoEdit import cutRender, cutReview, sourceAnalysis, sourceColour, sourceFrames, sourceLibrary
from videoEdit import timelineEdits as edits
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.sourceLibrary import AnalysisSettings
from videoEdit.sourceProbe import Colour, VideoFacts
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

green = (32, 192, 64)
dark = (20, 20, 20)
# The matrix numbers of the H.264 standard: 1 is BT.709, 6 is BT.601 (SMPTE 170M), 2 says the stream carries none.
matrixNumbers = {"bt709": 1, "smpte170m": 6, None: 2}


def makeColourClip(path, size, colour, matrix, tag, pixelRange="tv"):
  """Three frames of one RGB colour, turned into YUV with the given matrix and range, and tagged with a matrix or
  with none."""
  width, height = size
  runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", "25", "-i", "-", "-vf",
    f"scale=out_color_matrix={matrix}:out_range={pixelRange},format=yuv420p", "-c:v", "libx264", "-qp", "0", "-bsf:v",
    f"h264_metadata=colour_primaries=2:transfer_characteristics=2:matrix_coefficients={matrixNumbers[tag]}:"
    f"video_full_range_flag={int(pixelRange == 'pc')}", path], bytes(colour) * (width * height * 3))
  return path


# name: (frame size, colour, the matrix its pixels are in, the matrix its file is tagged with, range)
clips = {"wideUntagged": ((1280, 720), green, "bt709", None, "tv"),
  "smallUntagged": ((320, 240), green, "smpte170m", None, "tv"),
  "smallTagged709": ((320, 240), green, "bt709", "bt709", "tv"),
  "wideTagged601": ((1280, 720), green, "smpte170m", "smpte170m", "tv"),
  "smallFullRange": ((320, 240), green, "smpte170m", None, "pc"),
  "smallUntagged709": ((320, 240), green, "bt709", None, "tv"),
  "darkLimited": ((320, 240), dark, "smpte170m", None, "tv"),
  "darkFull": ((320, 240), dark, "smpte170m", None, "pc")}


def setUpModule():
  global holder, project
  holder = projectWith()
  project = holder.name
  for name, (size, colour, matrix, tag, pixelRange) in clips.items():
    clip = makeColourClip(os.path.join(project, "media", f"{name}.mp4"), size, colour, matrix, tag, pixelRange)
    sourceLibrary.logSource(tools, roots, project, clip, name, False)
  plate = os.path.join(project, "media", "plate.png")
  runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "320x240", "-i", "-", "-frames:v", "1", plate],
    bytes(green) * (320 * 240))
  sourceLibrary.logSource(tools, roots, project, plate, "plate", False)


def tearDownModule():
  holder.cleanup()


def video(width, height, pixelFormat="yuv420p", matrix="unknown", pixelRange="unknown"):
  return VideoFacts(stream=0, codec="h264", width=width, height=height, pixelFormat=pixelFormat, bitDepth=8,
    colour=Colour(matrix=matrix, range=pixelRange, primaries="unknown", transfer="unknown"),
    sampleAspectRatio=Fraction(1), rotation=0, fieldOrder="progressive", frameRate=Fraction(25),
    constantFrameRate=True, frameCount=3, startTime=Fraction(0), duration=Fraction(3, 25))


class ColourTestCase(unittest.TestCase):
  def assertColour(self, found, expected, within):
    self.assertTrue(all(abs(level - wanted) <= within for level, wanted in zip(found, expected)), (found, expected))

  def shown(self, name, frame=1):
    picture = readPicture(sourceFrames.grabSourceFrame(tools, roots, project, name, None, frame, None)["file"])
    return pixelAt(picture, picture[0] // 2, picture[1] // 2)


class RuleTests(unittest.TestCase):
  def testUntaggedYUVIsLimitedRangeWithTheMatrixOfItsFrameSize(self):
    self.assertEqual([sourceColour.colourOf(tools, video(width, height)) for width, height in
      ((1920, 1080), (1280, 720), (1280, 400), (720, 577), (1279, 576), (720, 480), (192, 108))],
      [("bt709", "tv")] * 4 + [("smpte170m", "tv")] * 3)

  def testTagsAreBelievedWhateverTheFrameSize(self):
    self.assertEqual([sourceColour.colourOf(tools, video(*size, matrix=matrix, pixelRange=pixelRange))
      for size, matrix, pixelRange in (((1920, 1080), "smpte170m", "pc"), ((320, 240), "bt709", "tv"),
      ((320, 240), "bt2020nc", "unknown"), ((1920, 1080), "unknown", "pc"))],
      [("smpte170m", "pc"), ("bt709", "tv"), ("bt2020nc", "tv"), ("bt709", "pc")])

  def testRGBPixelsAreRGBAtFullRange(self):
    self.assertEqual([sourceColour.colourOf(tools, video(1920, 1080, pixelFormat=pixelFormat, matrix=matrix))
      for pixelFormat, matrix in (("rgb24", "unknown"), ("gbrp", "gbr"), ("pal8", "unknown"))], [("gbr", "pc")] * 3)

  def testAMatrixThatIsNotHandledOrDoesNotFitThePixelsIsRefused(self):
    for facts, reason in ((video(1920, 1080, matrix="ycgco"), "the video is tagged with the colour matrix ycgco; the "
        "matrices handled are bt709, fcc, bt470bg, smpte170m, smpte240m, bt2020nc"),
        (video(1920, 1080, matrix="gbr"), "the video is tagged with the colour matrix gbr; the matrices handled are "
        "bt709, fcc, bt470bg, smpte170m, smpte240m, bt2020nc"),
        (video(320, 240, pixelFormat="rgb24", matrix="bt709"), "the video holds RGB pixels (rgb24) and is tagged with "
        "the colour matrix bt709")):
      with self.assertRaises(MediaError) as raised:
        sourceColour.colourOf(tools, facts)
      self.assertEqual(str(raised.exception), reason)

  def testARenderHasTheMatrixOfItsFrameSizeAtLimitedRange(self):
    self.assertEqual([sourceColour.outputColour(*size) for size in ((1920, 1080), (1280, 720), (640, 360))],
      [("bt709", "tv"), ("bt709", "tv"), ("smpte170m", "tv")])


class PictureTests(ColourTestCase):
  def testTheClipsAreLoggedWithTheTagsTheyCarry(self):
    self.assertEqual({name: sourceLibrary.loadSource(project, name).measured.video.colour.matrix for name in clips},
      {name: tag or "unknown" for name, (_, _, _, tag, _) in clips.items()})

  def testAnUntaggedWideClipIsReadAsBT709(self):
    self.assertColour(self.shown("wideUntagged"), green, 2)

  def testAnUntaggedSmallClipIsReadAsBT601(self):
    self.assertColour(self.shown("smallUntagged"), green, 2)

  def testATagIsBelievedAgainstTheFrameSizeBothWays(self):
    self.assertColour(self.shown("smallTagged709"), green, 2)
    self.assertColour(self.shown("wideTagged601"), green, 2)

  def testAFullRangeClipIsReadAtFullRange(self):
    self.assertColour(self.shown("smallFullRange"), green, 2)

  def testAnUntaggedSmallClipMadeWithBT709ShowsWhatTheAssumptionCosts(self):
    # The rule can be wrong for a file that carries no tag; this is how wrong, and logging it with tags is the cure.
    self.assertColour(self.shown("smallUntagged709"), (45, 216, 68), 2)

  def testAnRGBStillIsShownAsItIs(self):
    self.assertEqual(self.shown("plate", frame=0), green)


class RenderTests(ColourTestCase):
  def build(self, name, size, placed):
    createTimeline(project, name, Fraction(25), size[0], size[1], 0)
    changeTimeline(project, name, lambda cut: edits.addTrack(cut, "V1"))
    for start, source in placed:
      changeTimeline(project, name, lambda cut: edits.placeShot(cut, "V1", start, 2,
        edits.newTake("a", source, Fraction(0), False), Fraction(1), "place", "track"))
    return ProjectContext(tools, roots, project)

  def tagsOf(self, path):
    stream = json.loads(subprocess.run([tools.ffprobe, "-v", "error", "-show_streams", "-of", "json", path],
      capture_output=True).stdout)["streams"][0]
    return stream["color_space"], stream["color_range"]

  def readWith(self, path, matrix, frame, x, y):
    """A pixel of a frame of a file, read here with the matrix named, apart from the code under test."""
    pixels = runFFmpeg(["-i", path, "-vf", f"select='eq(n,{frame})',setparams=colorspace={matrix}:range=tv,"
      f"crop=2:2:{x}:{y},format=rgb24", "-frames:v", "1", "-f", "rawvideo", "-"])
    return tuple(pixels[:3])

  def testAWideRenderIsBT709AndEverySourceIsBroughtToIt(self):
    context = self.build("wide", (1280, 720), [(0, "wideUntagged"), (2, "smallUntagged"), (4, "smallFullRange"),
      (6, "wideTagged601")])
    render = cutReview.renderCut(context, "wide", None, None, None)
    self.assertEqual(self.tagsOf(render["file"]), ("bt709", "tv"))
    for frame in (1, 3, 5, 7):
      self.assertColour(self.readWith(render["file"], "bt709", frame, 640, 360), green, 5)
    # A small source stands in the middle of the wide frame, with black either side of it.
    self.assertEqual(self.readWith(render["file"], "bt709", 3, 40, 360), (0, 0, 0))
    grabbed = readPicture(cutReview.grabCutFrame(context, "wide", None, 3, None)["file"])
    self.assertColour(pixelAt(grabbed, 640, 360), green, 5)

  def testASmallRenderIsBT601AndAWideSourceIsBroughtToIt(self):
    context = self.build("small", (320, 240), [(0, "wideUntagged"), (2, "smallUntagged")])
    render = cutReview.renderCut(context, "small", None, None, None)
    self.assertEqual(self.tagsOf(render["file"]), ("smpte170m", "tv"))
    for frame in (1, 3):
      self.assertColour(self.readWith(render["file"], "smpte170m", frame, 160, 120), green, 5)

  def testEveryPieceOfARenderCarriesTheSameTagsWhateverItShows(self):
    # Two shots of sources in different matrices and ranges, with a gap of black between them.
    context = self.build("pieces", (320, 240), [(0, "wideUntagged"), (4, "smallFullRange")])
    renderer = cutRender.CutRenderer(context, loadTimeline(project, "pieces"))
    rendered, _ = renderer.rendered(renderer.stretchPieces(0, 6), cutRender.Profile(None, False,
      cutRender.finalEncoding))
    self.assertEqual(([piece.entry is None for piece, _ in rendered],
      [self.tagsOf(pieceFile) for _, pieceFile in rendered]), ([False, True, False], [("smpte170m", "tv")] * 3))


class AnalysisTests(unittest.TestCase):
  """A dark grey that is not black: level 20 of 255 in RGB, stored at limited range as brightness 33 and at full
  range as brightness 20. Black is judged at limited range, where it is 16, however a clip is stored."""

  def blackRuns(self, name, blackLevel):
    settings = AnalysisSettings.model_validate({"blackLevel": blackLevel, "blackShare": "98", "frozenDifference": "0.1",
      "minimumFrozenFrames": 3, "spikeRatio": "4", "spikeFloor": "2", "shotChangeScore": "10"})
    entry, _ = sourceAnalysis.analyseSource(tools, roots, project, name, settings)
    return [(run.first, run.last) for run in entry.analysis.blackRuns]

  def testTheSamePictureIsJudgedTheSameAtLimitedAndAtFullRange(self):
    self.assertEqual([self.blackRuns(name, 32) for name in ("darkLimited", "darkFull")], [[], []])
    self.assertEqual([self.blackRuns(name, 36) for name in ("darkLimited", "darkFull")], [[(0, 2)], [(0, 2)]])


if __name__ == "__main__":
  unittest.main()
