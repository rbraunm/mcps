"""What a source's picture may be: turned and mirrored by its file's own word, grey, a palette's, with alpha, moving
as a GIF does, or one of several pages. Each kind is logged as what it is and shown so, in pictures of the source
and in a render, or refused with the reason."""
import os
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, keyed
from syntheticMedia import (animationTimes, frameHeight, frameWidth, identitiesOfVideo, identityIn, layerProject, layerSide,
  pixelAt, quadrantColours, quadrantSize, readPicture, roots, runFFmpeg, shownQuadrants, sourceKinds, tools)
from videoEdit import cutReview, sourceAnalysis, sourceColour, sourceFrames, sourceLibrary, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.sourceFrames import checkerLevels, checkerSquare
from videoEdit.sourceLibrary import AnalysisSettings
from videoEdit.timelineModel import changeTimeline, loadTimeline

logged = {**{f"exif{orientation}": f"exif{orientation}.jpg" for orientation in shownQuadrants}, "mirrored": "mirrored.mp4",
  "quadrants": "quadrants.png", "grey": "grey.png", "greyClear": "greyClear.png", "greyJPEG": "grey.jpg",
  "greyClip": "grey.mkv", "palette": "palette.png", "paletteClear": "paletteClear.png", "progressive": "progressive.jpg",
  "clearTIFF": "clear.tif", "clearWebP": "clear.webp", "movingGIF": "moving.gif", "movingPNG": "moving.png",
  "movingWebP": "moving.webp", "blue": "blue.png"}
# What each EXIF orientation is logged as: (quarter turns counter-clockwise in degrees, mirrored first).
loggedOrientations = {1: (0, False), 2: (0, True), 3: (180, False), 4: (180, True), 5: (90, True), 6: (270, False),
  7: (270, True), 8: (90, False)}
# A JPEG keeps a flat colour to within this many levels.
jpegTolerance = 6


def quarterPoints(size, left=0, top=0):
  """The middle of each quarter of a picture of a size that lies at a place: top left, top right, bottom left,
  bottom right."""
  return [(left + size[0] * (1 + 2 * column) // 4, top + size[1] * (1 + 2 * row) // 4) for row in (0, 1)
    for column in (0, 1)]


def shownSize(orientation):
  return quadrantSize[::-1] if orientation >= 5 else quadrantSize


def checkerLevel(x, y):
  return checkerLevels[(x // checkerSquare + y // checkerSquare) % 2]


class KindTestCase(unittest.TestCase):
  def setUp(self):
    self.holder, self.context = layerProject(roots, **logged)
    self.project = self.holder.name

  def tearDown(self):
    self.holder.cleanup()

  def fresh(self):
    return ProjectContext(tools, roots, self.project)

  def video(self, name):
    return sourceLibrary.loadSource(self.project, name).measured.video

  def grab(self, name, frame=0, width=None):
    result = sourceFrames.grabSourceFrame(tools, roots, self.project, name, None, frame, width)
    return result, readPicture(result["file"])

  def assertColours(self, found, wanted, tolerance):
    self.assertEqual(len(found), len(wanted))
    worst = max(abs(level - other) for colour, expected in zip(found, wanted) for level, other in zip(colour, expected))
    self.assertLessEqual(worst, tolerance, (found, wanted))


class OrientationTests(KindTestCase):
  def testEveryEXIFOrientationIsLoggedAsItsQuarterTurnsAndWhetherItIsMirrored(self):
    videos = {orientation: self.video(f"exif{orientation}") for orientation in shownQuadrants}
    self.assertEqual({orientation: (video.rotation, video.mirrored) for orientation, video in videos.items()},
      loggedOrientations)
    # The stored picture is the same whatever is to be done with it; its display size is the turned one.
    self.assertEqual({(video.width, video.height) for video in videos.values()}, {quadrantSize})
    self.assertEqual({orientation: sourceFrames.displaySize(video) for orientation, video in videos.items()},
      {orientation: shownSize(orientation) for orientation in shownQuadrants})

  def testAPictureOfASourceShowsEveryOrientationAsTheStandardDefinesIt(self):
    for orientation, quadrants in shownQuadrants.items():
      with self.subTest(orientation=orientation):
        result, picture = self.grab(f"exif{orientation}")
        size = shownSize(orientation)
        self.assertEqual((result["width"], result["height"], picture[0], picture[1]), (*size, *size))
        self.assertColours([pixelAt(picture, x, y) for x, y in quarterPoints(size)],
          [quadrantColours[quadrant] for quadrant in quadrants], jpegTolerance)

  def testAPictureOfAGivenWidthKeepsTheTurnedShape(self):
    result, picture = self.grab("exif6", width=32)
    self.assertEqual((result["width"], result["height"], picture[0], picture[1]), (32, 48, 32, 48))
    self.assertColours([pixelAt(picture, x, y) for x, y in quarterPoints((32, 48))],
      [quadrantColours[quadrant] for quadrant in shownQuadrants[6]], jpegTolerance)
    sheet = sourceFrames.sourceContactSheet(tools, roots, self.project, "exif5", 1, 1, None, None, 64)
    self.assertEqual((sheet["tileWidth"], sheet["tileHeight"]), (64, 96 + sourceFrames.labelLineHeight))

  def testARenderShowsEveryOrientationUprightAndFittedByItsTurnedShape(self):
    # Two frames of each orientation, one after another, in a square frame: a picture that lies is fitted to the
    # frame's width and stands in the middle of its height, one that stands the other way round.
    side = 96
    build(self.project, [("V1", 2 * (orientation - 1), 2, f"exif{orientation}") for orientation in shownQuadrants],
      size=(side, side))
    rendered = cutReview.renderCut(self.fresh(), "main", None, None, None)
    pixels = runFFmpeg(["-i", rendered["file"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    frames = numpy.frombuffer(pixels, dtype=numpy.uint8).reshape(16, side, side, 3)
    for orientation, quadrants in shownQuadrants.items():
      with self.subTest(orientation=orientation):
        size = shownSize(orientation)
        left, top = (side - size[0]) // 2, (side - size[1]) // 2
        frame = frames[2 * (orientation - 1) + 1]
        self.assertColours([tuple(int(level) for level in frame[y, x]) for x, y in quarterPoints(size, left, top)],
          [quadrantColours[quadrant] for quadrant in quadrants], 2 * jpegTolerance)
        # Beside the picture the frame is black, on the sides its turned shape leaves free.
        outside = frame[:, :left] if left else frame[:top]
        self.assertLessEqual(int(outside[2:-2, 2:-2].max()), 2 * jpegTolerance)
        self.assertEqual(outside.shape[:2], (side, 16) if left else (16, side))

  def testTheLayersOfACutLayATurnedPictureOutByItsTurnedShape(self):
    build(self.project, [("V1", 0, 2, "exif8")], size=(64, 96))
    cut = loadTimeline(self.project, "main")
    self.assertEqual(Layers(self.fresh(), cut).facts(cut.entries[0]).box, (64, 96, 0, 0))
    found = composite(self.fresh(), "main")[0]
    self.assertColours([tuple(int(found[channel, y, x]) for channel in range(3)) for x, y in quarterPoints((64, 96))],
      [quadrantColours[quadrant] for quadrant in shownQuadrants[8]], jpegTolerance)
    self.assertEqual(timelineChecks.checkTimeline(self.fresh(), cut)["conform"], [{"source": "exif8",
      "differences": ["it is turned 90 degrees"]}])
    build(self.project, [("V1", 0, 2, "exif7")], name="other", size=(96, 64))
    self.assertEqual(timelineChecks.checkTimeline(self.fresh(), loadTimeline(self.project, "other"))["conform"],
      [{"source": "exif7", "differences": ["its picture is 64x96 and the frame 96x64", "its shape differs from the "
        "frame's, so it is shown with bars", "it is mirrored and turned 270 degrees"]}])

  def testAClipWhoseDisplayMatrixMirrorsItIsLoggedAndShownMirrored(self):
    video = self.video("mirrored")
    self.assertEqual((video.rotation, video.mirrored), (0, True))
    _, picture = self.grab("mirrored", frame=5)
    self.assertEqual(identityIn(picture, 0, 0, frameWidth, frameHeight, reverse=True), (1, 5))
    build(self.project, [("V1", 0, 3, "mirrored")], size=(frameWidth, frameHeight))
    found = composite(self.fresh(), "main")[2]
    pixels = bytes(int(level) for level in found.transpose(1, 2, 0).reshape(-1))
    self.assertEqual(identityIn((frameWidth, frameHeight, pixels), 0, 0, frameWidth, frameHeight, reverse=True), (1, 2))


class GreyTests(KindTestCase):
  def testGreyPicturesAreLoggedAsGreyAndTakenAtFullRangeWhateverTheirTags(self):
    videos = [self.video(name) for name in ("grey", "greyClear", "greyJPEG", "greyClip")]
    self.assertEqual([(video.pixelFormat, video.colour.matrix, video.colour.range, video.opaque) for video in videos],
      [("gray", "gbr", "pc", True), ("ya8", "gbr", "pc", False), ("gray", "bt470bg", "unknown", True),
      ("gray", "unknown", "pc", True)])
    self.assertEqual([sourceColour.colourOf(tools, video) for video in videos], [("grey", "pc")] * 4)

  def testAGreyLevelIsThatLevelOfRedGreenAndBlue(self):
    build(self.project, [("V1", 0, 2, "grey"), ("V1", 2, 2, "greyClip")])
    # The clip's last ten frames hold the ramp: slipped by a second, its frame 10 is on the cut's frame 2.
    changeTimeline(self.project, "main", lambda cut: edits.slipShot(cut, 2, None, Fraction(1)))
    found = composite(self.fresh(), "main")
    ramp = numpy.broadcast_to(4 * numpy.arange(layerSide), (3, layerSide, layerSide))
    for frame in (0, 3):
      self.assertTrue(numpy.array_equal(found[frame], ramp), frame)

  def testGreyWithAlphaIsLaidOnWhatIsBelowByItsAlpha(self):
    build(self.project, [("V1", 0, 2, "blue"), ("V2", 0, 2, "greyClear")])
    found = composite(self.fresh(), "main")[0]
    level, alpha = numpy.meshgrid(4 * numpy.arange(layerSide), 4 * numpy.arange(layerSide))
    merged = lambda below: (2 * (below * (255 - alpha) + level * alpha) + 255) // 510
    self.assertTrue(numpy.array_equal(found, numpy.stack([merged(0), merged(0), merged(255)])))

  def testAGreyJPEGShowsItsLevels(self):
    result, picture = self.grab("greyJPEG")
    self.assertEqual((result["width"], result["height"]), (32, 16))
    self.assertColours([pixelAt(picture, x, 8) for x in range(32)], [(8 * x,) * 3 for x in range(32)], 3)

  def testTheBrightnessOfAGreyClipIsMeasuredAtLimitedRangeLikeEveryOther(self):
    # The clip's first ten frames hold the level 30 at full range, which is 42 at limited range: black for a
    # black level of 43, and not for the 32 that a level of 30 taken as it is would lie under.
    settings = lambda blackLevel: AnalysisSettings(blackLevel=blackLevel, blackShare=Fraction(98),
      frozenDifference=Fraction(1, 10), minimumFrozenFrames=3, spikeRatio=Fraction(4), spikeFloor=Fraction(2),
      shotChangeScore=Fraction(10))
    runs = [[(run.first, run.last) for run in sourceAnalysis.analyseSource(tools, roots, self.project, "greyClip",
      settings(blackLevel))[0].analysis.blackRuns] for blackLevel in (32, 42, 43)]
    self.assertEqual(runs, [[], [], [(0, 9)]])


class AlphaTests(KindTestCase):
  def testWhetherASourceIsOpaqueIsWhatItsPixelsHoldNotWhatItsFormatCouldHold(self):
    self.assertEqual({name: (self.video(name).pixelFormat, self.video(name).opaque) for name in ("palette",
      "paletteClear", "clearTIFF", "clearWebP", "movingGIF", "movingWebP", "quadrants")}, {"palette": ("pal8", True),
      "paletteClear": ("pal8", False), "clearTIFF": ("rgba", False), "clearWebP": ("argb", False),
      "movingGIF": ("bgra", True), "movingWebP": ("argb", True), "quadrants": ("rgb24", True)})

  def testAPaletteWithoutTransparencyHidesWhatIsBelowAndOneWithItDoesNot(self):
    size = quadrantSize
    for name, upper in (("opaque", "palette"), ("clear", "paletteClear")):
      build(self.project, [("V1", 0, 2, "exif3"), ("V2", 0, 2, upper)], name=name, size=size)
    pieces = lambda name: [piece.shots for piece in Layers(self.fresh(), loadTimeline(self.project, name)).pieces(0, 2)]
    self.assertEqual((pieces("opaque"), pieces("clear")), ([[2]], [[1, 2]]))
    hidden = lambda name: [found["shot"] for found in timelineChecks.checkTimeline(self.fresh(),
      loadTimeline(self.project, name))["hidden"]]
    self.assertEqual((hidden("opaque"), hidden("clear")), ([1], []))
    points = quarterPoints(size)
    at = lambda found: [tuple(int(found[channel, y, x]) for channel in range(3)) for x, y in points]
    self.assertEqual(at(composite(self.fresh(), "opaque")[0]), list(quadrantColours))
    # Where the palette's colour is transparent, the picture below shows: turned half round, its top left colour.
    shown = at(composite(self.fresh(), "clear")[0])
    self.assertEqual(shown[:3], list(quadrantColours[:3]))
    self.assertColours(shown[3:], [quadrantColours[0]], jpegTolerance)

  def testTransparencyInATIFFAndInAWebPIsLaidOnWhatIsBelowLevelForLevel(self):
    build(self.project, [("V1", 0, 4, "blue"), ("V2", 0, 2, "clearTIFF"), ("V2", 2, 2, "clearWebP")])
    found = composite(self.fresh(), "main")
    red, green = numpy.meshgrid(4 * numpy.arange(layerSide), 4 * numpy.arange(layerSide))
    merged = lambda below, level: (2 * (below * (255 - red) + level * red) + 255) // 510
    wanted = numpy.stack([merged(0, red), merged(0, green), merged(255, 0)])
    for frame in (0, 2):
      self.assertTrue(numpy.array_equal(found[frame], wanted), frame)

  def testAPictureOfASourceWithTransparentPixelsShowsItOverACheckerboardAndSaysSo(self):
    result, picture = self.grab("paletteClear")
    points = quarterPoints(quadrantSize)
    self.assertEqual((result["overCheckerboard"], [pixelAt(picture, x, y) for x, y in points]), (["paletteClear"],
      [*quadrantColours[:3], (checkerLevel(*points[3]),) * 3]))
    # Both levels of the checkerboard show where the picture is transparent.
    self.assertEqual({pixelAt(picture, x, y) for x in range(48, 96) for y in range(32, 64)},
      {(level,) * 3 for level in checkerLevels})
    opaque, picture = self.grab("palette")
    self.assertEqual((opaque["overCheckerboard"], [pixelAt(picture, x, y) for x, y in points]), ([], list(quadrantColours)))

  def testEveryLevelOfAlphaShowsThatShareOfTheCheckerboard(self):
    _, picture = self.grab("clearWebP")
    for x, y in ((0, 5), (1, 40), (20, 20), (40, 3), (63, 63)):
      alpha, board = 4 * x, checkerLevel(x, y)
      wanted = tuple((2 * (board * (255 - alpha) + level * alpha) + 255) // 510 for level in (4 * x, 4 * y, 0))
      self.assertEqual(pixelAt(picture, x, y), wanted, (x, y))

  def testSheetsStripsAndComparisonsNameTheSourcesTheyShowOverACheckerboard(self):
    sheet = sourceFrames.sourceContactSheet(tools, roots, self.project, "clearTIFF", 1, 1, None, None, 64)
    strip = sourceFrames.sourceFrameStrip(tools, roots, self.project, "movingGIF", None, 2, 1, 1, 96)
    compared = sourceFrames.compareSourceFrames(tools, roots, self.project, ["quadrants", "clearWebP", "paletteClear"],
      None, 0, 3, 96)
    self.assertEqual([found["overCheckerboard"] for found in (sheet, strip, compared)],
      [["clearTIFF"], [], ["clearWebP", "paletteClear"]])
    picture = readPicture(compared["file"])
    # The third tile is the palette's picture: its bottom right quarter is transparent and shows the checkerboard,
    # which starts anew in every tile.
    self.assertEqual((pixelAt(picture, 24, 16), pixelAt(picture, 192 + 24, 16), pixelAt(picture, 192 + 72, 48)),
      (quadrantColours[0], quadrantColours[0], (checkerLevel(72, 48),) * 3))


class ProgressiveTests(KindTestCase):
  def testAProgressiveJPEGIsAStillLikeAnyOther(self):
    entry = sourceLibrary.loadSource(self.project, "progressive")
    self.assertEqual((entry.kind, entry.measured.video.width, entry.measured.video.height, entry.measured.video.codec),
      ("still", 32, 16, "mjpeg"))
    _, picture = self.grab("progressive")
    self.assertColours([pixelAt(picture, x, y) for x, y in quarterPoints((32, 16))], list(quadrantColours), jpegTolerance)


class AnimationTests(KindTestCase):
  def testAnAnimatedGIFPNGOrWebPIsAClipWithItsOwnFrameTimes(self):
    for name in ("movingGIF", "movingPNG", "movingWebP"):
      with self.subTest(name=name):
        entry, _, frameTimes = sourceLibrary.verifiedSource(tools, roots, self.project, name)
        video = entry.measured.video
        self.assertEqual((entry.kind, video.frameCount, video.constantFrameRate, [frameTimes.timeOf(frame)
          for frame in range(5)]), ("video", 5, False, [Fraction(time, 100) for time in animationTimes[:5]]))
    # A GIF and an animated PNG say how long their last frame stays; it plays once.
    self.assertEqual([self.video(name).duration for name in ("movingGIF", "movingPNG")], [Fraction(85, 100)] * 2)

  def testAnAnimationOnATimelineShowsOnEachFrameTheFrameOnScreenAtThatTime(self):
    # A hundred frames a second: frame f of the cut shows the animation at f hundredths of a second.
    frames = 80
    shown = [max(frame for frame, time in enumerate(animationTimes[:5]) if time <= moment) for moment in range(frames)]
    for name in ("movingGIF", "movingPNG", "movingWebP"):
      with self.subTest(name=name):
        build(self.project, [("V1", 0, frames, name)], name=name, size=(frameWidth, frameHeight), frameRate="100")
        rendered = cutReview.renderCut(self.fresh(), name, None, None, frameWidth)
        self.assertEqual(identitiesOfVideo(rendered["file"]), [(19, frame) for frame in shown])

  def testAShotThatRunsPastAnAnimationsEndIsRefusedAsForAnyClip(self):
    build(self.project, [("V1", 0, 90, "movingGIF")], size=(frameWidth, frameHeight), frameRate="100")
    self.assertEqual(self.fresh().brokenTakes(loadTimeline(self.project, "main"), [1]), {(1, "a"): "take a of shot 1 "
      "needs movingGIF from 0 to 0.89, and the clip runs from 0 to 0.85"})


class RefusedKindTests(unittest.TestCase):
  def refusal(self, fileName):
    holder, _ = layerProject(roots)
    with holder as project:
      path = os.path.join(project, "media", fileName)
      with open(os.path.join(sourceKinds(), fileName), "rb") as made, open(path, "wb") as copy:
        copy.write(made.read())
      with self.assertRaises(MediaError) as raised:
        sourceLibrary.logSource(tools, roots, project, path, "refused", False)
      self.assertEqual(sourceLibrary.loggedNames(project), [])
      return str(raised.exception).replace(path, "<file>")

  def testATIFFOfSeveralPagesIsRefusedWithItsPagesCounted(self):
    self.assertEqual(self.refusal("pages.tif"), "<file> is a TIFF of 3 pages, and a still is one picture; save the "
      "page wanted as a file of its own")

  def testPrintingInksAreRefusedAsWhatTheyAre(self):
    self.assertEqual([self.refusal(fileName) for fileName in ("cmyk.jpg", "inks.tif")], ["<file> is a CMYK JPEG: it "
      "holds four inks where a picture for the screen holds three colours (ffmpeg hands the fourth on as alpha), and "
      "turning inks into colours takes the colour profile of a printing process, which nothing here reads; save it "
      "as RGB", "<file> is a CMYK TIFF: it holds printing inks, and turning inks into colours takes the colour profile "
      "of a printing process, which nothing here reads; save it as RGB"])


if __name__ == "__main__":
  unittest.main()
