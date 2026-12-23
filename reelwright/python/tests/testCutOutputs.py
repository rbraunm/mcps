"""Outputs of a timeline as pixels and files: the window an output shows of the timeline's frame (fit, fill, a
centre, a shot's reframe, a framing that moves), that their pieces and their sound are kept apart in the cache,
how they are encoded, and their picture. The timeline is 128 by 64 and shows ramp.png, 64 by 64, whose red is four
times its column and whose green four times its row, in the frame's middle with black either side: so a pixel says
where in the frame it was taken from."""
import os
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, keyed, plain, timelineOf
from syntheticMedia import layerProject, readPicture, roots, tools
from videoEdit import cutOutputs, cutReview, sourceProbe, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer, Profile
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, loadTimeline

frame = (128, 64)


def setUpModule():
  global holder
  holder, _ = layerProject(roots, ramp="ramp.png", plain="plain.mp4")


def tearDownModule():
  holder.cleanup()


def of(output, width=None):
  return Profile(width, False, "final", False, output)


class OutputTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def built(self, placed=None, suffix="", size=frame):
    name = timelineOf(self, suffix)
    build(self.project, [("V1", 0, 6, "ramp")] if placed is None else placed, name, size)
    return name

  def output(self, name, output, shape=None, size=None, width=None, height=None, loudness=None, truePeak=None, **given):
    self.edit(name, lambda cut: edits.setOutput(cut, output, shape, size, width, height, given, loudness, truePeak))

  def shown(self, name, output=None, first=None, end=None):
    return composite(self.context(), name, first, end, plain if output is None else of(output))


class FramingTests(OutputTestCase):
  def testFillShowsTheMiddleOfTheFrameAndFitTheWholeFrameBetweenBars(self):
    name = self.built()
    self.output(name, "square", width=64, height=64)
    self.output(name, "bars", width=64, height=64, framing="fit")
    self.output(name, "same", width=128, height=64)
    own = self.shown(name)
    self.assertEqual([output.framing for output in loadTimeline(self.project, name).outputs], ["fill", "fit", "fit"])
    self.assertEqual(self.shown(name, "square").tolist(), own[:, :, :, 32:96].tolist())
    self.assertEqual(self.shown(name, "same").tolist(), own.tolist())
    # The whole frame at half its size is the timeline composited at that size, between two black bars.
    bars = self.shown(name, "bars")
    half = composite(self.context(), name, None, None, Profile(64, False, "final", False))
    self.assertEqual((bars[:, :, 16:48].tolist(), numpy.unique(bars[:, :, :16]).tolist(), numpy.unique(bars[:, :, 48:]).tolist()),
      (half.tolist(), [0], [0]))

  def testTheCentreIsThePointOfTheFrameInTheOutputsMiddleAndBeyondTheFrameIsBlack(self):
    name = self.built()
    self.output(name, "square", width=64, height=64, centreX=Fraction(40), centreY=Fraction(32))
    own = self.shown(name)
    self.assertEqual(self.shown(name, "square").tolist(), own[:, :, :, 8:72].tolist())
    self.output(name, "square", centreX=Fraction(16), centreY=Fraction(22))
    found = self.shown(name, "square")
    # The window runs from -16 to 47 across and from -10 to 53 down.
    self.assertEqual((found[:, :, 10:, 16:].tolist(), numpy.unique(found[:, :, :10]).tolist(),
      numpy.unique(found[:, :, :, :16]).tolist()), (own[:, :, :54, :48].tolist(), [0], [0]))
    self.assertEqual(cutOutputs.shown(loadTimeline(self.project, name), loadTimeline(self.project, name).output("square"),
      (Fraction(16), Fraction(22), Fraction(1), None)), {"centreX": "16", "centreY": "22", "zoom": "1", "byShot": None,
      "window": [-16.0, -10.0, 64.0, 64.0], "shareOfTheFrameShown": 0.3164, "reachesBeyondTheFrame": True,
      "pixelsOfTheOutputPerPixelOfTheFrame": 1.0})

  def testAZoomShowsLessOfTheFrameEnlargedByTheOutputsScaler(self):
    name = self.built()
    self.output(name, "close", width=64, height=64, zoom=Fraction(2))
    cut = loadTimeline(self.project, name)
    self.assertEqual(cutOutputs.window(cut, cut.output("close"), (Fraction(64), Fraction(32), Fraction(2), None)),
      (48, 16, 32, 32))
    # The ramp rises by four levels a pixel of the frame, across and down, and so by two a pixel of this output: an
    # enlargement of a ramp is a ramp.
    found = self.shown(name, "close")[0]
    self.assertEqual((numpy.unique(numpy.diff(found[0, 32, 8:56])).tolist(), numpy.unique(numpy.diff(found[1, 8:56, 32])).tolist()),
      ([2], [2]))
    self.assertLessEqual(abs(int(found[0, 32, 32]) - 128), 1)

  def testAShotsReframeDecidesOnItsOwnFramesAndGoesWithItsShot(self):
    name = self.built([("V1", 0, 3, "ramp"), ("V1", 3, 3, "ramp")])
    self.output(name, "square", width=64, height=64)
    self.edit(name, lambda cut: edits.setReframe(cut, 2, "square", [Fraction(32), Fraction(32)], None))
    own = self.shown(name)
    found = self.shown(name, "square")
    self.assertEqual((found[:3].tolist(), found[3:].tolist()), (own[:3, :, :, 32:96].tolist(), own[3:, :, :, :64].tolist()))
    cut = loadTimeline(self.project, name)
    self.assertEqual([framing[0::3] for framing in cutOutputs.framingOver(cut, cut.output("square"), 1, 5)],
      [(64, None), (64, None), (32, 2), (32, 2)])
    # Keyframed, it counts the shot's own frames, and a trim of the shot's head keeps every frame's framing.
    keyed(self.project, name, "reframe.square.centreX", [(0, "32", "linear"), (2, "36", "linear")], shot=2)
    self.edit(name, lambda cut: edits.trimShot(cut, 2, "start", 1, "trim", "track"))
    cut = loadTimeline(self.project, name)
    self.assertEqual([framing[0::3] for framing in cutOutputs.framingOver(cut, cut.output("square"), 3, 6)],
      [(64, None), (34, 2), (36, 2)])
    # A centre at the shot's end makes the reframe a pan from the one to the other.
    self.edit(name, lambda cut: edits.setReframe(cut, 1, "square", [Fraction(40), Fraction(32)], None,
      [Fraction(60), Fraction(30)]))
    cut = loadTimeline(self.project, name)
    self.assertEqual([framing[:2] + framing[3:] for framing in cutOutputs.framingOver(cut, cut.output("square"), 0, 3)],
      [(40, 32, 1), (50, 31, 1), (60, 30, 1)])
    level = edits.setReframe(cut.model_copy(deep=True), 1, "square", [Fraction(40), Fraction(32)], None,
      [Fraction(60), Fraction(32)]).located(1)[1].reframe("square")
    self.assertEqual(edits.describedReframe(level)["centreY"], "32")
    checked = timelineChecks.checkTimeline(self.context(), cut)["outputs"]
    self.assertEqual(checked, [{"output": "square", "width": 64, "height": 64, "reframedShots": [1, 2],
      "framesReachingBeyondTheFrame": [[1, 2]], "mostPixelsOfTheOutputPerPixelOfTheFrame": 1.0, "textProblems": [],
      "trackedOutsideTheWindow": []}])
    self.edit(name, lambda cut: edits.removeOutput(cut, "square"))
    self.assertEqual([entry.reframes for entry in loadTimeline(self.project, name).entries], [[], []])

  def testAFramingThatMovesIsResampledBetweenPixelsAndItsPiecesAreAtMost96Frames(self):
    name = self.built([("V1", 0, 200, "ramp")])
    self.output(name, "square", width=64, height=64)
    keyed(self.project, name, "output.square.centreX", [(0, "32", "linear"), (4, "34", "linear")])
    own = self.shown(name, None, 0, 5)
    found = self.shown(name, "square", 0, 5)
    self.assertEqual((found[0].tolist(), found[2].tolist(), found[4].tolist()),
      (own[0, :, :, :64].tolist(), own[2, :, :, 1:65].tolist(), own[4, :, :, 2:66].tolist()))
    # Half a pixel on, each pixel is the mean of its two neighbours.
    self.assertLessEqual(float(numpy.abs(found[1] - (own[1, :, :, :64] + own[1, :, :, 1:65]) / 2).max()), 0.5)
    renderer = CutRenderer(self.context(), loadTimeline(self.project, name))
    self.assertEqual(([piece.frames for piece in renderer.stretchPieces(0, 200)],
      [piece.frames for piece in renderer.stretchPieces(0, 200, "square")]), ([200], [96, 96, 8]))


class EditTests(OutputTestCase):
  def testANewOutputIsTheUsualOfItsShapeAndWhatIsStatedReplacesWhatItHeld(self):
    name = self.built(size=(1920, 1080))
    self.output(name, "vertical")
    self.output(name, "web", shape="wide", size=720, quality=Fraction(20))
    self.output(name, "feed", shape="4:5")
    cut = loadTimeline(self.project, name)
    self.assertEqual(cutOutputs.described(cut.output("vertical")), {"name": "vertical", "width": 1080, "height": 1920,
      "framing": "fill", "centreX": "960", "centreY": "540", "zoom": "1", "scaler": "bicubic", "quality": "16",
      "bitrate": None, "preset": "medium", "pixelFormat": "yuv420p", "soundBitrate": 256, "loudness": None})
    self.assertEqual([(output.width, output.height, output.framing, output.quality) for output in cut.outputs[1:]],
      [(1280, 720, "fit", 20), (1080, 1350, "fill", 16)])
    self.assertEqual((cutOutputs.sizeOf("square", 720), cutOutputs.sizeOf("21:9", 1080), cutOutputs.sizeOf("9:16", 2160)),
      ((720, 720), (2520, 1080), (2160, 3840)))
    self.output(name, "web", bitrate=8000, loudness=Fraction(-16))
    self.output(name, "web", truePeak=Fraction(-2), preset="slow")
    web = loadTimeline(self.project, name).output("web")
    self.assertEqual((web.quality, web.bitrate, web.preset, web.loudness.model_dump(mode="json")),
      (None, 8000, "slow", {"target": "-16", "truePeak": "-2"}))
    self.output(name, "web", loudness=False)
    self.assertIsNone(loadTimeline(self.project, name).output("web").loudness)

  def testWhatAnOutputCannotBeIsRefused(self):
    name = self.built()
    with self.assertRaises(ProjectError) as raised:
      self.output(name, "delivery")
    self.assertEqual(str(raised.exception), "the timeline has no output named 'delivery'; a new one needs its frame: "
      "shape (one of ['wide', 'vertical', 'square'] or across:down), or width and height; it has []")
    self.output(name, "square")
    for given, problem in (({"width": 64}, "an output's frame is given by shape, with size, or by width and height"),
        ({"size": 720}, "size is the shorter side of a shape: give shape with it"),
        ({"shape": "round"}, "an output's shape is one of ['wide', 'vertical', 'square'] or across:down"),
        ({"quality": Fraction(18), "bitrate": 4000}, "an output's picture is encoded at a quality or at a bitrate"),
        ({"truePeak": Fraction(-2)}, "the output square has no loudness target of its own yet")):
      with self.assertRaisesRegex(ProjectError, problem.replace("[", r"\[").replace("]", r"\]")):
        self.output(name, "square", **given)
    for given, problem in (({"width": 63, "height": 64}, "an output's width and height are even"),
        ({"preset": "ultrafast"}, "its preset one of"), ({"zoom": Fraction(0)}, "zoom is from 1/64 to 64"),
        ({"quality": Fraction(52)}, "encoded at a quality, 0 to 51")):
      with self.assertRaisesRegex(Exception, problem):
        self.output(name, "square", **given)
    with self.assertRaisesRegex(Exception, "each output's name is used once, whatever its letter case"):
      self.output(name, "Square", shape="square")
    with self.assertRaisesRegex(ProjectError, "the timeline has no output named 'tall'"):
      self.edit(name, lambda cut: edits.setReframe(cut, 1, "tall", [Fraction(1), Fraction(1)], None))
    with self.assertRaisesRegex(ProjectError, "the timeline has no output named 'tall'"):
      cutReview.renderCut(self.context(), name, None, None, None, "tall")


class RenderTests(OutputTestCase):
  def testThePiecesAndTheSoundOfEveryOutputAreKeptUnderKeysOfTheirOwn(self):
    name = self.built()
    self.output(name, "square", width=64, height=64)
    self.output(name, "other", width=64, height=64)
    self.output(name, "quiet", width=64, height=64, soundBitrate=128)
    self.output(name, "level", width=64, height=64, loudness=Fraction(-16))
    renderer = CutRenderer(self.context(), loadTimeline(self.project, name))
    piece, = renderer.stretchPieces(0, 6)
    keys = [renderer.pieceKey(piece, of(output)) for output in (None, "square", "other")]
    self.assertEqual((len(set(keys)), keys[1] == keys[2]), (2, True))
    self.output(name, "other", centreX=Fraction(60))
    renderer = CutRenderer(self.context(), loadTimeline(self.project, name))
    self.assertNotEqual(renderer.pieceKey(piece, of("other")), keys[2])
    self.assertEqual(renderer.pieceKey(piece, of("square")), keys[1])
    # The sound is the timeline's own where an output states the same of it, and its own where it states another.
    sound = [renderer.soundKey(0, 6, output) for output in (None, "square", "quiet", "level")]
    self.assertEqual((sound[0] == sound[1], len(set(sound))), (True, 3))

  def testAnOutputIsEncodedAsItStatesItsPiecesJoinedByCopyAndItsFileLiesUnderItsName(self):
    name = self.built([("V1", 0, 12, "plain"), ("V1", 12, 12, "ramp")], size=(192, 108))
    self.output(name, "tall", width=108, height=192, bitrate=600, preset="slow", pixelFormat="yuv422p")
    done = cutReview.renderCut(self.context(), name, None, None, None, "tall")
    self.assertEqual((done["file"], done["output"], done["encoding"], done["width"], done["height"], done["pieces"],
      done["piecesRendered"]), (os.path.join(self.project, "renders", name, "outputs", "tall", "cut.mp4"), "tall",
      {"picture": "libx264 preset slow b:v 600k", "pixelFormat": "yuv422p", "colour": "smpte170m tv"}, 108, 192, 2, 2))
    video = sourceProbe.measure(tools, done["file"], None, None).video
    self.assertEqual((video.codec, video.width, video.height, video.pixelFormat, video.frameCount, video.colour.matrix,
      video.colour.range), ("h264", 108, 192, "yuv422p", 24, "smpte170m", "tv"))
    # The timeline as itself is another file, made of other pieces; then nothing of either is rendered again.
    own = cutReview.renderCut(self.context(), name, None, None, None)
    self.assertEqual((own["file"], own["piecesRendered"], own["encoding"]["picture"]),
      (os.path.join(self.project, "renders", name, "cut.mp4"), 2, "libx264 preset medium crf 16"))
    again = cutReview.renderCut(self.context(), name, None, None, None, "tall")
    self.assertEqual((again["piecesRendered"], again["piecesFromCache"]), (0, 2))
    # What the timelines' outputs are joined from stays when the cache is pruned.
    kept = cutReview.pruneCache(self.context())
    self.assertGreaterEqual(kept["keptFiles"], 4)
    self.assertEqual(cutReview.renderCut(self.context(), name, None, None, None, "tall")["piecesRendered"], 0)

  def testADraftOfAnOutputShowsItsFrameAtTheWidthAsked(self):
    name = self.built([("V1", 0, 6, "plain")], size=(192, 108))
    self.output(name, "tall", width=216, height=384)
    done = cutReview.renderCut(self.context(), name, None, None, 108, "tall")
    self.assertEqual((done["file"], done["width"], done["height"], done["encoding"]["picture"]),
      (os.path.join(self.project, "renders", name, "outputs", "tall", "preview.mp4"), 108, 192, "libx264 preset veryfast crf 24"))
    with self.assertRaisesRegex(ProjectError, "a render's width is even, from 64 to the output tall's 216, got 300"):
      cutReview.renderCut(self.context(), name, None, None, 300, "tall")


class PictureTests(OutputTestCase):
  def testAContactSheetOfAnOutputShowsForEachShotWhatItsWindowKeepsOfTheFrameBesideTheOutputsFrame(self):
    name = self.built([("V1", 0, 6, "plain"), ("V1", 6, 6, "ramp")], size=(192, 108))
    self.output(name, "tall", width=108, height=192)
    self.edit(name, lambda cut: edits.setReframe(cut, 2, "tall", [Fraction(120), Fraction(54)], None))
    result = cutReview.cutContactSheet(self.context(), name, 2, 1, None, None, 64, 64, "V1", "tall")
    width, height, pixels = readPicture(result["file"])
    # The output's tile is 64 by 114; the timeline's frame beside it is its own 192 by 108, not enlarged to that
    # height: two pairs a row.
    self.assertEqual((os.path.basename(result["file"]), result["timelineTile"], result["tileWidth"], result["tileHeight"],
      width, result["width"], height == result["height"], result["grid"]["step"]),
      ("sheet000000-000011-2x1w64grid64ofV1-tall.png", [192, 108], 64, 114, 2 * (192 + 64), 2 * (192 + 64), True, 64))
    # The window is 60.75 of the frame's 192 columns about the centre: 96, and 120 by the second shot's reframe.
    self.assertEqual([(found["frame"], found["column"], found["byShot"], found["window"], found["shareOfTheFrameShown"])
      for found in result["tiles"]], [(2, 0, None, [65.62, 0.0, 60.75, 108.0], 0.3164),
      (8, 1, 2, [89.62, 0.0, 60.75, 108.0], 0.3164)])
    # The second pair's frame starts at column 256 of the picture. The ramp fills the frame's columns 42 to 149, and
    # its green is the same along a row; the window keeps columns 90 to 149 at their own level, with its line on
    # the first and the last of them, and what it crops away is dimmed to 90 of 255.
    at = lambda x, y: tuple(pixels[3 * (y * width + 256 + x):][:3])
    inside, outside = at(120, 50), at(60, 50)
    self.assertEqual((at(90, 50), at(149, 50), outside[1], inside[1] > 100), ((255, 220, 0), (255, 220, 0),
      inside[1] * 90 // 255, True))

  def testThePictureShowsEachOutputsFrameBesideTheTimelinesWithItsWindowDrawnOnIt(self):
    name = self.built(size=(256, 128))
    self.output(name, "square", width=128, height=128)
    self.output(name, "tall", width=64, height=128, centreX=Fraction(96), centreY=Fraction(64))
    result = cutReview.outputPicture(self.context(), name, None, 2, 128, None, 64)
    self.assertEqual((result["frame"], result["width"], result["timeline"], result["grid"]),
      (2, 256 + 128 + 64, {"column": 0, "width": 256, "height": 128, "tile": [256, 128]},
      {"step": 64, "of": [256, 128], "unit": "pixels of the timeline's frame"}))
    self.assertEqual([(found["output"], found["colour"], found["left"], found["tile"], found["window"],
      found["shareOfTheFrameShown"]) for found in result["outputs"]], [("square", "yellow", 256, [128, 128],
      [64.0, 0.0, 128.0, 128.0], 0.5), ("tall", "cyan", 384, [64, 128], [64.0, 0.0, 64.0, 128.0], 0.25)])
    width, _, pixels = readPicture(result["file"])
    at = lambda x, y: tuple(pixels[3 * (y * width + x):][:3])
    # The square's window is drawn in yellow from column 64 of the timeline's frame, the tall one's, drawn after
    # it, in cyan on the same column; its right edge, on column 127, is its own. With two outputs nothing is dimmed:
    # the ramp's level outside both windows is its own.
    self.assertEqual([at(64, 60), at(127, 60), at(191, 100), at(40, 60)[2]], [(0, 229, 255), (0, 229, 255), (255, 220, 0), 0])
    # One output alone: what its window crops away is dimmed.
    alone = cutReview.outputPicture(self.context(), name, None, 2, 128, ["tall"])
    width, _, pixels = readPicture(alone["file"])
    self.assertEqual((alone["width"], [tuple(pixels[3 * (60 * width + x):][:3]) for x in (100, 160)]),
      (256 + 64, [(71, 118, 0), (188 * 90 // 255, 118 * 90 // 255, 0)]))
    with self.assertRaisesRegex(ProjectError, "has no outputs to show beside itself"):
      cutReview.outputPicture(self.context(), self.built(suffix="none"), None, 2, 128, None)


if __name__ == "__main__":
  unittest.main()
