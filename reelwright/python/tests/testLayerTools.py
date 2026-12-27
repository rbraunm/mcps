import os
import random
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, composites, keyed, timelineOf
from plainLayers import describedTrack, transformNames
from syntheticMedia import (frameHeight, frameWidth, identitiesOfVideo, identityIn, layerProject, roots, runFFmpeg, tools)
from testTimelineTools import TimelineToolTestCase
from videoEdit import cutReview, sourceFrames, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.blendModes import blendModes
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import CutRenderer, sourcePart
from videoEdit.mediaTools import pictureInput
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import loadSource
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

partSources = {"plain": "plain.mp4", "photo": "ramp.jpg", "ramp": "ramp.png", "grey": "grey.png",
  "paletteClear": "paletteClear.png", "window": "window.png", "wide": "wide.mp4", "movingGIF": "moving.gif",
  "greyClip": "grey.mkv"}
sources = {"still": "still.png", "ramp": "ramp.png", "photo": "ramp.jpg", "blue": "blue.png", "white": "white.png",
  "window": "window.png", "narrow": "narrow.png", "plain": "plain.mp4", "alpha": "alpha.mov"}
half = Fraction(1, 2)
lineHeight = sourceFrames.labelLineHeight
checker = lambda x, y: (160, 160, 160) if (x // 16 + y // 16) % 2 else (96, 96, 96)


def setUpModule():
  global holder
  holder, _ = layerProject(roots, **sources)


def tearDownModule():
  holder.cleanup()


class ToolTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def built(self, placed, suffix="", **settings):
    name = timelineOf(self, suffix)
    build(self.project, placed, name, **settings)
    return name

  def edit(self, name, operation):
    return self.context().editTimeline(name, operation)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def render(self, name):
    return cutReview.renderCut(self.context(), name, None, None, None)

  def pixels(self, result):
    """A result's picture as levels [row, column, channel]."""
    raw = runFFmpeg(["-i", result["file"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return numpy.frombuffer(raw, dtype=numpy.uint8).reshape(result["height"], result["width"], 3).astype(numpy.int64)


class StillTests(ToolTestCase):
  def testAStillIsLoggedAsOneFrameAndFillsAShotOfAnyLength(self):
    self.assertEqual([loadSource(self.project, name).kind for name in ("still", "photo", "plain")],
      ["still", "still", "video"])
    name = self.built([("V1", 0, 50, "still")], size=(frameWidth, frameHeight))
    result = self.render(name)
    self.assertEqual((result["frames"], identitiesOfVideo(result["file"])), (50, [(7, 0)] * 50))

  def testAStillsShotPlaysAtSpeedOneAndFollowsNoSong(self):
    name = self.built([("V1", 0, 10, "still")], size=(frameWidth, frameHeight))
    refused = ("uses still, which is a still: it has one frame, so it is not synced to the song, its shot plays at "
      "speed 1 and nothing lies between its frames")
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.setShotSpeed(cut, 1, Fraction(2), None))),
      f"take a of shot 1 {refused}")
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.addTake(cut, 1,
      edits.newTake("b", "still", None, True)))), f"take b of shot 1 {refused}")
    self.assertEqual(loadTimeline(self.project, name).located(1)[1].speed, 1)

  def testAStillShowsItsFrameWhateverItsSourceInSoMovingSlippingOrSplittingItRendersNoNewPicture(self):
    name = self.built([("V1", 0, 12, "still"), ("V1", 12, 12, "plain")], size=(frameWidth, frameHeight))
    self.assertEqual(self.render(name)["piecesRendered"], 2)
    self.edit(name, lambda cut: edits.slipShot(cut, 1, None, Fraction(7, 3)))
    self.edit(name, lambda cut: edits.moveShot(edits.moveShot(cut, 2, 30, None), 1, 18, None))
    moved = self.render(name)
    self.assertEqual((moved["piecesRendered"], identitiesOfVideo(moved["file"])),
      (1, [(0, 0)] * 18 + [(7, 0)] * 12 + [(1, k) for k in range(12)]))
    # The head of a split still starts later in a clip's terms; the still shows the same frame, and two pieces of
    # six frames of it are one file.
    self.edit(name, lambda cut: edits.splitShot(cut, 1, 24))
    split = self.render(name)
    self.assertEqual((split["pieces"], split["piecesRendered"], identitiesOfVideo(split["file"])[18:30],
      loadTimeline(self.project, name).located(3)[1].activeTake.sourceIn), (4, 2, [(7, 0)] * 12, Fraction(7, 3) + Fraction(1, 5)))

  def testAStillHasNoHeadSoItsShotTrimsRollsAndRipplesFreelyAtItsStart(self):
    # A still placed from its time 0: a clip so placed has nothing before its first frame to show.
    name = self.built([("V1", 10, 10, "plain"), ("V1", 20, 10, "still"), ("V1", 40, 10, "still")],
      size=(frameWidth, frameHeight))
    laid = lambda: [(entry.shot, entry.start, entry.length) for entry in loadTimeline(self.project, name).entries]
    self.edit(name, lambda cut: edits.trimShot(cut, 3, "start", -5, "trim", "track"))
    self.edit(name, lambda cut: edits.trimShot(cut, 2, "start", -4, "roll", "track"))
    self.edit(name, lambda cut: edits.trimShot(cut, 1, "end", -2, "roll", "track"))
    self.edit(name, lambda cut: edits.trimShot(cut, 2, "start", -3, "ripple", "track"))
    self.edit(name, lambda cut: edits.slideShot(cut, 1, -6))
    self.edit(name, lambda cut: edits.slipShot(cut, 3, None, Fraction(-9)))
    self.assertEqual(laid(), [(1, 4, 4), (2, 8, 25), (3, 38, 15)])
    self.assertEqual([take.sourceIn for entry in loadTimeline(self.project, name).entries[1:] for take in entry.takes],
      [Fraction(-15, 30), Fraction(-5, 30) - 9])
    self.assertEqual(self.check(name)["sourceProblems"], [])
    self.assertEqual(identitiesOfVideo(self.render(name)["file"]), [(0, 0)] * 4 + [(1, k) for k in range(4)]
      + [(7, 0)] * 25 + [(0, 0)] * 5 + [(7, 0)] * 15)
    # The clip before it has a head: rolled, trimmed or slipped past its first frame, it is refused with what it
    # would need.
    self.assertEqual([self.refusal(lambda: self.edit(name, operation)) for operation in (
      lambda cut: edits.trimShot(cut, 1, "start", -1, "trim", "track"),
      lambda cut: edits.slipShot(cut, 1, None, Fraction(-1, 30)))],
      ["take a of shot 1 needs plain from -1/30 to 0.1, and the clip runs from 0 to 3",
      "take a of shot 1 needs plain from -1/30 to 1/15, and the clip runs from 0 to 3"])

  def testAHeldShotTrimsAtItsHeadLikeAStillAndAShownTimelineLikeAClip(self):
    name = self.built([("V1", 10, 10, "plain"), ("V1", 30, 10, "plain")], size=(frameWidth, frameHeight))
    inner = self.built([("V1", 0, 20, "plain")], suffix=".inner", size=(frameWidth, frameHeight))
    self.edit(name, lambda cut: edits.setShotSpeed(cut, 1, Fraction(0), None))
    self.edit(name, lambda cut: edits.trimShot(cut, 1, "start", -10, "trim", "track"))
    self.edit(name, lambda cut: edits.placeShot(cut, "V1", 50, 10, edits.newTake("a", None, Fraction(1, 5), False, inner),
      Fraction(1), "place", "track"))
    self.edit(name, lambda cut: edits.trimShot(cut, 3, "start", -6, "trim", "track"))
    self.assertEqual([(entry.shot, entry.start, entry.length, entry.activeTake.sourceIn)
      for entry in loadTimeline(self.project, name).entries], [(1, 0, 20, Fraction(0)), (2, 30, 10, Fraction(0)),
      (3, 44, 16, Fraction(0))])
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.trimShot(cut, 3, "start", -1, "trim", "track"))),
      f"take a of shot 3 needs the timeline {inner} from -1/30 to 0.5, and it runs from 0 to 2/3")
    self.assertEqual(identitiesOfVideo(self.render(name)["file"])[:20], [(1, 0)] * 20)

  def check(self, name):
    return timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))

  def testAStillOfAnotherSizeIsFittedAndAPhotographsColoursAreFullRange(self):
    # The JPEG of the ramp is 64 by 64 in 4:2:0 at full range; compression moves its levels by a few.
    name = self.built([("V1", 0, 3, "photo")])
    found = composite(self.context(), name)
    self.assertTrue((found[1] == found[0]).all() and (found[2] == found[0]).all())
    wanted = numpy.array([[4 * x for x in range(64)]] * 64)
    self.assertLessEqual(abs(found[0, 0, 4:60, 4:60] - wanted[4:60, 4:60]).max(), 12)
    self.assertLessEqual(abs(found[0, 1, 4:60, 4:60] - wanted.T[4:60, 4:60]).max(), 12)

  def testAStillIsCheckedAsAStill(self):
    name = self.built([("V1", 0, 10, "still"), ("V1", 10, 10, "still"), ("V1", 20, 5, "narrow")], size=(frameWidth, frameHeight))
    found = timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))
    self.assertEqual((found["sourcesNotAnalysed"], found["sourceProblems"], found["conform"], found["reuse"]), ([], [],
      [{"source": "narrow", "differences": ["its picture is 32x64 and the frame 192x108",
        "its shape differs from the frame's, so it is shown with bars"]}],
      [{"source": "still", "shots": [1, 2], "showingTheSameFrames": [{"shots": [1, 2], "frames": 1}]}]))


class LayerCheckTests(ToolTestCase):
  def check(self, name, first=None, end=None):
    return timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name), first, end)

  def testAShotUnderAnOpaqueLayerIsHiddenAndOneUnderALayerThatLetsItThroughIsLayered(self):
    # Shot 2 fades in over shot 1 from frame 5 and is opaque from frame 10 to its end at 15.
    name = self.built([("V1", 0, 20, "blue"), ("V2", 5, 10, "white")])
    keyed(self.project, name, "opacity", [(0, 0, "linear"), (5, 1, "linear")], shot=2)
    found = self.check(name)
    self.assertEqual((found["hidden"], found["layered"], found["gaps"]),
      ([{"shot": 1, "frames": 20, "framesHidden": 5, "under": [{"firstFrame": 10, "lastFrame": 14, "shot": 2}]}],
      [{"firstFrame": 5, "lastFrame": 9, "shots": [1, 2], "blends": ["normal", "normal"]}], []))
    # Where shot 2 becomes opaque the picture goes on: the cuts are where it starts and where it ends.
    self.assertEqual([(cut["frame"], cut["from"], cut["to"]) for cut in found["cuts"]], [(5, [1], [1, 2]), (15, [2], [1])])
    self.assertEqual(self.check(name, 7, 12)["layered"],
      [{"firstFrame": 7, "lastFrame": 9, "shots": [1, 2], "blends": ["normal", "normal"]}])

  def testAShotThatReachesNoPixelIsUnseenWithTheReason(self):
    name = self.built([("V1", 0, 12, "blue"), ("V2", 0, 12, "ramp"), ("V3", 0, 12, "window"), ("V4", 0, 6, "white"),
      ("V4", 6, 6, "narrow")])
    # Shot 2 leaves the frame to the right, shot 3 fades to nothing, shot 4 is cropped away, and track V4 is at 0
    # from frame 9.
    keyed(self.project, name, "positionX", [(0, 60, "linear"), (10, 70, "linear")], shot=2)
    keyed(self.project, name, "opacity", [(0, "0.01", "linear"), (6, 0, "linear")], shot=3)
    keyed(self.project, name, "cropTop", [(0, 0, "linear"), (4, 64, "linear")], shot=4)
    keyed(self.project, name, "opacity", [(8, 1, "hold"), (9, 0, "linear")], track="V4")
    found = self.check(name)
    # 64 pixels to the right, on frame 4, the frame's last column takes the picture a whole pixel before its first
    # column, where its alpha has fallen to 0. A level is 0 below half a 255th: 0.01 * (6 - f) / 6 from frame 5 on.
    # Crop 64 of 64 rows is reached on frame 4.
    self.assertEqual(found["unseen"], [
      {"shot": 2, "why": "outsideFrame", "frames": [[4, 11]], "wholeShot": False},
      {"shot": 3, "why": "opacity", "frames": [[5, 11]], "wholeShot": False},
      {"shot": 4, "why": "crop", "frames": [[4, 5]], "wholeShot": False},
      {"shot": 5, "why": "opacity", "frames": [[9, 11]], "wholeShot": False}])
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 3, None, "opacity", Fraction(0)))
    self.assertEqual(self.check(name)["unseen"][1], {"shot": 3, "why": "opacity", "frames": [[0, 11]], "wholeShot": True})
    # What is unseen is transparent in the render: frame 11 shows the blue of shot 1 alone.
    self.assertTrue((composite(self.context(), name, 11, 12)[0] == numpy.array([[[0]], [[0]], [[255]]])).all())

  def testAPictureThatFallsBetweenThePixelsCentresIsUnseenAndOneThatReachesACentreIsNot(self):
    # The narrow picture is 32 wide in a frame of 64: at 1/64 it is half a pixel wide, and with the pixel around it
    # over which its alpha falls it reaches from half a pixel left of the frame's middle to half a pixel right of
    # it: just short of the centres of the two middle columns. Moved a quarter of a pixel, it reaches one of them.
    name = self.built([("V1", 0, 4, "blue"), ("V2", 0, 4, "narrow")])
    keyed(self.project, name, "scale", [(0, "1/64", "hold")], shot=2)
    keyed(self.project, name, "positionX", [(0, 0, "hold"), (2, "1/4", "hold")], shot=2)
    self.assertEqual(self.check(name)["unseen"], [{"shot": 2, "why": "betweenPixels", "frames": [[0, 1]],
      "wholeShot": False}])
    found = composite(self.context(), name)
    blue = numpy.broadcast_to(numpy.array([[[0]], [[0]], [[255]]]), found[0].shape)
    self.assertEqual([bool((frame == blue).all()) for frame in found], [True, True, False, False])
    # So does a picture cropped to one of its columns and shown at a quarter of its size: with the pixel around
    # it the column is three quarters of a pixel wide in the frame. (A keyframe beyond the shot keeps the picture
    # at full size, of which crop leaves a whole column.)
    sliver = self.built([("V1", 0, 2, "white")], suffix=".sliver")
    keyed(self.project, sliver, "scale", [(0, "1/4", "hold"), (50, 1, "hold")], shot=1)
    keyed(self.project, sliver, "cropLeft", [(0, 31, "hold")], shot=1)
    keyed(self.project, sliver, "cropRight", [(0, 32, "hold")], shot=1)
    keyed(self.project, sliver, "positionX", [(0, 0, "hold"), (1, "1/2", "hold")], shot=1)
    self.assertEqual(self.check(sliver)["unseen"], [{"shot": 1, "why": "betweenPixels", "frames": [[0, 0]],
      "wholeShot": False}])
    drawn = composite(self.context(), sliver)
    self.assertEqual([int(frame.max()) > 0 for frame in drawn], [False, True])

  def testLayersThatStayTheSameAreOneStretchHoweverTheirShotsAreCutIntoPieces(self):
    name = self.built([("V1", 0, 200, "blue"), ("V2", 0, 200, "narrow")])
    keyed(self.project, name, "positionX", [(0, 0, "linear"), (199, 9, "linear")], shot=2)
    pieces = Layers(self.context(), loadTimeline(self.project, name)).pieces(0, 200)
    self.assertEqual([(piece.first, piece.end) for piece in pieces], [(0, 96), (96, 192), (192, 200)])
    self.assertEqual(self.check(name)["layered"], [{"firstFrame": 0, "lastFrame": 199, "shots": [1, 2],
      "blends": ["normal", "normal"]}])

  def testALowestLayerWithABlendModeBlendsWithBlack(self):
    name = self.built([("V1", 0, 8, "ramp"), ("V2", 4, 8, "white")])
    self.edit(name, lambda cut: edits.setBlend(edits.setBlend(cut, None, "V1", "screen"), 2, None, "multiply"))
    self.assertEqual(self.check(name)["blendedOntoBlack"], [{"firstFrame": 0, "lastFrame": 7, "shot": 1, "blend": "screen"},
      {"firstFrame": 8, "lastFrame": 11, "shot": 2, "blend": "multiply"}])
    found = composite(self.context(), name)
    # Screened onto black the ramp is itself; white multiplied onto black is black.
    self.assertTrue((found[0, 0] == numpy.array([[4 * x for x in range(64)]] * 64)).all() and (found[8:] == 0).all())

  def testKeyframesOutsideAShotsOwnFramesAreListed(self):
    name = self.built([("V1", 0, 10, "ramp")])
    keyed(self.project, name, "scale", [(-4, 1, "linear"), (5, "1.5", "linear"), (10, 2, "linear")], shot=1)
    keyed(self.project, name, "opacity", [(0, 1, "linear"), (9, half, "linear")], shot=1)
    self.assertEqual(self.check(name)["keyframesOutsideTheirShot"], [{"shot": 1, "value": "scale", "keyframes": [-4, 10]}])
    # A split keeps every frame's picture: the later half's keyframes count from its own first frame.
    self.edit(name, lambda cut: edits.splitShot(cut, 1, 6))
    later = loadTimeline(self.project, name).located(2)[1]
    self.assertEqual(([keyframe.frame for keyframe in later.value("scale")], [keyframe.frame for keyframe in later.opacity]),
      ([-10, -1, 4], [-6, 3]))
    self.assertEqual(self.check(name)["keyframesOutsideTheirShot"], [{"shot": 1, "value": "opacity", "keyframes": [9]},
      {"shot": 1, "value": "scale", "keyframes": [-4, 10]}, {"shot": 2, "value": "opacity", "keyframes": [-6]},
      {"shot": 2, "value": "scale", "keyframes": [-10, -1, 4]}])

  def testAScaleThatMakesAPictureLargerThanIsHandledIsRefusedWhenItIsSet(self):
    name = self.built([("V1", 0, 4, "ramp")], size=(1920, 1080))
    problem = "take a of shot 1 scaled by 16 is a picture of 17280 by 17280 pixels; the largest handled is 16384 a side"
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.clearKeyframes(cut, 1, None, "scale",
      Fraction(16)))), problem)
    changeTimeline(self.project, name, lambda cut: edits.clearKeyframes(cut, 1, None, "scale", Fraction(16)))
    self.assertEqual((self.check(name)["sourceProblems"], self.refusal(lambda: self.render(name))),
      ([{"shot": 1, "take": "a", "isActive": True, "problem": problem}], problem))


class ReviewTests(ToolTestCase):
  def testALayerSheetShowsEachLayerAloneOverACheckerboardAndThenTheResult(self):
    name = self.built([("V1", 0, 10, "plain"), ("V2", 0, 10, "alpha"), ("V3", 0, 10, "narrow")], size=(frameWidth, frameHeight))
    self.edit(name, lambda cut: edits.setBlend(edits.clearKeyframes(cut, 3, None, "opacity", Fraction(1, 5)), 3, None,
      "add"))
    result = cutReview.cutLayerSheet(self.context(), name, None, 4, frameWidth)
    cellHeight = frameHeight + 2 * lineHeight
    self.assertEqual(result, {"file": os.path.join(self.project, "review", "cut", name, "layers000004w192.png"), "frame": 4,
      "time": "2/15", "width": 4 * frameWidth, "height": cellHeight, "tileWidth": frameWidth, "tileHeight": cellHeight,
      "layers": [{"column": 0, "shot": 1, "track": "V1", "blend": "normal", "opacityLevel": 255, "isTransformed": False},
        {"column": 1, "shot": 2, "track": "V2", "blend": "normal", "opacityLevel": 255, "isTransformed": False},
        {"column": 2, "shot": 3, "track": "V3", "blend": "add", "opacityLevel": 51, "isTransformed": False}],
      "resultColumn": 3, "hidden": []})
    picture = self.pixels(result)
    read = lambda column, top, height: identityIn((result["width"], result["height"], bytes(picture.astype(numpy.uint8))),
      column * frameWidth, top, frameWidth, height)
    # plain whole; the clip with alpha in its upper half and the checkerboard in its lower; the result with both.
    self.assertEqual((read(0, 0, 108), read(1, 0, 54), read(3, 0, 54), read(3, 54, 54)), ((1, 4), (18, 4), (18, 4), (1, 4)))
    self.assertEqual([tuple(picture[y, frameWidth + x]) for x, y in ((8, 60), (24, 60), (24, 76), (100, 100))],
      [checker(x, y) for x, y in ((8, 60), (24, 60), (24, 76), (100, 100))])
    # narrow is fitted 54 wide in the middle, orange at a fifth of its alpha over the checkerboard, and transparent
    # beside it: (255, 128, 0) at 51 of 255 over 96 is (128, 102, 77).
    self.assertEqual([tuple(picture[y, 2 * frameWidth + x]) for x, y in ((10, 10), (100, 10), (180, 10))],
      [(96, 96, 96), (128, 102, 77), (160, 160, 160)])

  def testTheLabelsOfALayerSheetNameShotTrackBlendAndLevel(self):
    name = self.built([("V1", 0, 4, "plain"), ("V2", 0, 4, "alpha")], size=(frameWidth, frameHeight))
    self.edit(name, lambda cut: edits.setBlend(edits.clearKeyframes(cut, None, "V2", "opacity", Fraction(1, 5)), 2, None,
      "softLight"))
    result = cutReview.cutLayerSheet(self.context(), name, None, 1, frameWidth)
    picture = self.pixels(result)
    for column, lines in enumerate((("shot 1 on V1", "normal 255/255"), ("shot 2 on V2", "softLight 51/255"),
        ("result", "f1 0.033s"))):
      drawn = runFFmpeg(["-f", "lavfi", "-i", f"color=black:s={frameWidth}x{frameHeight + 2 * lineHeight}", "-vf",
        "format=rgb24," + ",".join(sourceFrames.labelFilters(tools, (frameWidth, frameHeight), lines))
        + f",crop={frameWidth}:{2 * lineHeight}:0:{frameHeight}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
      found = picture[frameHeight:, column * frameWidth:(column + 1) * frameWidth]
      self.assertEqual(bytes(found.astype(numpy.uint8)), drawn, lines)

  def testALayerSheetNamesWhatIsHiddenAndNeedsAFrameWithALayer(self):
    name = self.built([("V1", 0, 4, "blue"), ("V2", 0, 4, "ramp"), ("V2", 8, 4, "ramp")])
    result = cutReview.cutLayerSheet(self.context(), name, None, 2, 64)
    self.assertEqual(([layer["shot"] for layer in result["layers"]], result["hidden"], result["resultColumn"],
      result["width"]), ([2], [1], 1, 128))
    self.assertEqual(self.refusal(lambda: cutReview.cutLayerSheet(self.context(), name, None, 5, 64)),
      "no shot covers frame 5 of the cut, so it has no layers to show")

  def testAMotionStripShowsTheShotOverItsFramesWithTheFramesOutlineOnItsUntransformedPicture(self):
    # The frame is 128 by 128, which the ramp fills. It moves 32 pixels to the right over the shot, so the frame
    # shows a stretch of it 32 pixels further left: the view is the picture and 32 pixels to its left, 160 wide,
    # two pixels of the timeline to one of a tile 80 wide.
    name = self.built([("V1", 0, 9, "blue"), ("V2", 0, 9, "ramp")], size=(128, 128))
    keyed(self.project, name, "positionX", [(0, 0, "linear"), (8, 32, "linear")], shot=2)
    result = cutReview.shotMotionStrip(self.context(), name, 2, 3, 80)
    plainValues = {name: "1" if name == "scale" else "0" for name in transformNames}
    self.assertEqual({key: value for key, value in result.items() if key != "file"}, {"shot": 2, "width": 240,
      "height": 2 * (64 + 3 * lineHeight), "tileWidth": 80, "tileHeight": 64 + 3 * lineHeight,
      "view": {"left": "-32.000", "top": "0.000", "width": "160.000", "height": "128.000"},
      "tiles": [{"column": column, "frame": frame, "time": time, "shots": shots, "opacityLevel": 255, **plainValues,
        "positionX": moved} for column, (frame, time, moved, shots) in enumerate(((0, "0", "0", [2]),
        (4, "2/15", "16", [1, 2]), (8, "4/15", "32", [1, 2])))]})
    picture = self.pixels(result)
    yellow, top = (255, 220, 0), 64 + 3 * lineHeight
    # The upper row is the cut as a draft 80 wide: blue left of the ramp, which starts 0, 10 and 20 pixels in.
    isBlue = lambda pixel: pixel[2] > 180 and pixel[0] < 70
    self.assertEqual([isBlue(picture[40, column * 80 + x]) for column in range(3) for x in (5, 15, 25)],
      [False, False, False, True, False, False, True, True, False])
    # The lower row is the ramp as it is, from column 16 on, over the checkerboard, with the frame's outline two
    # pixels wide around what the frame shows of it: from columns 15 and 16 to column 79 on the first frame, 16 of
    # the timeline's pixels further left on the middle one, and from the view's left edge on the last.
    for column, edges in enumerate(([15, 16, 79], [7, 8, 71, 72], [0, 63, 64])):
      row = picture[top + 60, column * 80:(column + 1) * 80]
      self.assertEqual([x for x in range(80) if tuple(row[x]) == yellow], edges, column)
      self.assertEqual((tuple(row[edges[1] + 1 if column < 2 else 1]), tuple(row[40])),
        ((4, 240, 0) if column == 0 else (160, 160, 160), (96, 240, 0)), column)

  def testAStripNeedsTwoToTwelveFramesAndAShotThatShows(self):
    name = self.built([("V1", 0, 9, "blue")])
    for count in (1, 13):
      self.assertEqual(self.refusal(lambda: cutReview.shotMotionStrip(self.context(), name, 1, count, 64)),
        f"a strip that follows a shot has 2 to 12 frames, got {count}")
    self.assertEqual(self.refusal(lambda: cutReview.shotMotionStrip(self.context(), name, 7, 3, 64)),
      "the timeline has no shot 7")

  def testAValuesCurveIsReadAsItsKeyframesAndItsNumberOnEveryFrame(self):
    name = self.built([("V1", 4, 6, "blue")])
    keyed(self.project, name, "scale", [(1, 1, "easeIn"), (5, 2, "linear")], shot=1)
    keyed(self.project, name, "opacity", [(6, 1, "linear"), (8, 0, "linear")], track="V1")
    self.assertEqual(cutReview.valueCurve(self.context(), name, 1, None, "scale", None, None), {"value": "scale",
      "countsFrom": "the shot's first frame", "keyframes": [{"frame": 1, "value": "1", "interpolation": "easeIn"},
      {"frame": 5, "value": "2", "interpolation": "linear"}], "firstFrame": 0, "lastFrame": 5,
      "values": ["1", "1", "1.0625", "1.25", "1.5625", "2"],
      "decimals": ["1.000000", "1.000000", "1.062500", "1.250000", "1.562500", "2.000000"]})
    self.assertEqual(cutReview.valueCurve(self.context(), name, None, "V1", "opacity", 5, 10)["values"],
      ["1", "1", "0.5", "0", "0"])
    plain = cutReview.valueCurve(self.context(), name, 1, None, "rotation", 2, 4)
    self.assertEqual((plain["keyframes"], plain["values"]), ([], ["0", "0"]))
    for arguments, problem in (((1, "V1", "scale", None, None), "give exactly one of shot and track"),
        ((1, None, "zoom", None, None), "the keyframed values of shot 1 are ['opacity', 'positionX', 'positionY', 'scale', "
        "'rotation', 'anchorX', 'anchorY', 'cropLeft', 'cropTop', 'cropRight', 'cropBottom', 'speed', 'exposure', "
        "'contrast', 'saturation', 'warmth', 'tint', 'hue', 'vibrance', 'highlights', "
        "'shadows', 'blur', 'sharpen'], got 'zoom'"),
        ((None, "V1", "scale", None, None), "the keyframed values of track V1 are ['opacity', 'exposure', 'contrast', "
        "'saturation', 'warmth', 'tint', 'hue', 'vibrance', 'highlights', 'shadows', "
        "'gain', 'blur', 'sharpen'], got 'scale'"),
        ((1, None, "scale", 3, 3), "a curve is read over 1 to 2000 frames, got 3 to 2")):
      self.assertEqual(self.refusal(lambda: cutReview.valueCurve(self.context(), name, *arguments)), problem)


class TrapTests(unittest.TestCase):
  """What the compiler leans on in ffmpeg, held here so that another ffmpeg cannot change it unseen."""

  def levels(self, graph, size, frames=1, inputs=("-f", "lavfi", "-i", "color=black:s=16x4:r=30000/1001")):
    raw = runFFmpeg([*inputs, "-filter_complex", graph, "-frames:v", str(frames), "-f", "rawvideo", "-pix_fmt", "gray", "-"])
    return numpy.frombuffer(raw, dtype=numpy.uint8).reshape(frames, size[1], size[0]).astype(numpy.int64)

  def testGeqCutsAValueOffAndWrapsItAround(self):
    # So the compiler adds a half to round, and keeps what it writes inside 0 to 255.
    self.assertEqual((self.levels("format=gray,geq=lum='X/4+0.74'", (16, 4))[0, 0].tolist(),
      self.levels("format=gray,geq=lum='250+X'", (16, 4))[0, 0].tolist()),
      ([0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4], [250, 251, 252, 253, 254, 255, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9]))

  def testGeqTakesTheMeanBetweenPixelsAndTheEdgePixelBeyondTheEdge(self):
    ramp = "format=gray,geq=lum='10*X+Y'"
    self.assertEqual((self.levels(f"{ramp},geq=lum='p(X+0.25,Y+0.5)*4'", (16, 4))[0, 0, :4].tolist(),
      self.levels(f"{ramp},geq=lum='p(X-2.5,Y)'", (16, 4))[0, 1, :5].tolist(),
      self.levels(f"{ramp},geq=lum='p(X+3,Y+9)'", (16, 4))[0, 0, 11:].tolist()), ([12, 52, 92, 132], [1, 1, 1, 6, 16],
      [143, 153, 153, 153, 153]))

  def testGeqsTimeIsTheFramesTimeFromZero(self):
    self.assertEqual(self.levels("format=gray,geq=lum='round(T*30000/1001)+100*N'", (16, 4), 5)[:, 0, 0].tolist(),
      [0, 101, 202, 303 - 256, 404 - 256])

  def testWhatGeqStoresAtOnePixelIsStillThereAtTheNextAndOnTheNextFrame(self):
    # The numbers of a frame are worked out at its first pixel and kept. With one thread there is one store.
    raw = runFFmpeg(["-filter_threads", "1", "-f", "lavfi", "-i", "color=black:s=16x4:r=30", "-vf",
      "format=gray,geq=lum='st(4,ld(4)+1)'", "-frames:v", "2", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
    self.assertEqual(list(raw), list(range(1, 129)))

  def testTheFrameCountersOfBlendAndOverlayStartAtOneSoTheCompilerNeverCounts(self):
    inputs = ("-f", "lavfi", "-i", "color=black:s=16x4:r=30", "-f", "lavfi", "-i", "color=white:s=2x4:r=30")
    self.assertEqual(self.levels("[0:v]format=gray[a];[1:v]format=gray,scale=16:4[b];[a][b]blend=all_expr='10*N+round(T*30)'",
      (16, 4), 3, inputs)[:, 0, 0].tolist(), [10, 21, 32])
    moved = self.levels("[0:v]format=gray[a];[1:v]format=gray[b];[a][b]overlay=x='2*n':y=0:format=gbrp,format=gray",
      (16, 4), 3, inputs)
    self.assertEqual([[x for x in range(16) if frame[0, x] > 128] for frame in moved], [[2, 3], [4, 5], [6, 7]])
    byTime = self.levels("[0:v]format=gray[a];[1:v]format=gray[b];[a][b]overlay=x='2*round(t*30)':y=0:format=gbrp,format=gray",
      (16, 4), 3, inputs)
    self.assertEqual([[x for x in range(16) if frame[0, x] > 128] for frame in byTime], [[0, 1], [2, 3], [4, 5]])

  def testPerspectiveCountsItsFramesFromOneAndTakesItsMapAsCornersInWholePixelsWithTheFarOnesAtTheSize(self):
    # The transform's map is picked by this count, which the compiler takes to be 1 on a piece's first frame.
    counted = self.levels("format=gray,geq=lum='8*X',perspective=x0='on':y0=0:x1='W+on':y1=0:x2='on':y2=H:x3='W+on':y3=H:"
      "sense=source:eval=frame", (16, 4), 4)
    self.assertEqual((counted[:, 0, 0] // 8).tolist(), [1, 2, 3, 4])
    # Pixel X takes the plane at x0 + (x1 - x0) * X / W: with the far corners at half the width, at X / 2.
    self.assertEqual(self.levels("format=gray,geq=lum='10*X+Y',perspective=x0=0:y0=0:x1=W/2:y1=0:x2=0:y2=H:x3=W/2:y3=H:"
      "sense=source", (16, 4))[0, 0, :6].tolist(), [0, 5, 10, 15, 20, 25])

  def testPerspectiveMeansFourPixelsByTwoHundredFiftySixthsRoundsAHalfUpAndHoldsTheEdgeBeyondIt(self):
    moved = lambda shift, lum: self.levels(f"format=gray,geq=lum='{lum}',perspective=x0={shift}:y0=0:x1=W+{shift}:y1=0:"
      f"x2={shift}:y2=H:x3=W+{shift}:y3=H:sense=source", (16, 4))[0, 0].tolist()
    self.assertEqual((moved("0.5", "X")[:4], moved("-3.5", "10*X")[:6], moved("3.5", "10*X")[10:]),
      ([1, 2, 3, 4], [0, 0, 0, 0, 5, 15], [135, 145, 150, 150, 150, 150]))
    # A place is kept to a 256th of a pixel: of a step from 0 to 255, pixel X at X / 1024 takes round(256 * X /
    # 1024) / 256 of it.
    fine = self.levels("format=gray,geq=lum='255*gte(X,1)',perspective=x0=0:y0=0:x1=W/1024:y1=0:x2=0:y2=H:x3=W/1024:y3=H:"
      "sense=source", (16, 4))[0, 0].tolist()
    self.assertEqual(fine, [(255 * round(256 * x / 1024) * 256 + 32768) >> 16 for x in range(16)])

  def testTheScalerGivesAPartOfAPictureTheVeryPixelsItGivesTheWholeWhereItsStepsAreExact(self):
    # So a shot that shows a part of a much enlarged picture has that part alone scaled. Every kind of pixels the
    # layer tests log, at ratios whose numerator is a power of two, each at parts taken at random.
    holder, context = layerProject(roots, **partSources)
    with holder:
      createTimeline(holder.name, "main", Fraction(30), 64, 64, 0)
      renderer = CutRenderer(context, loadTimeline(holder.name, "main"))
      parts = random.Random(7)
      compared = 0
      for name in partSources:
        video = context.source(name).measured.video

        def pixels(filters):
          return tools.runFFmpeg([*pictureInput(context.sourcePath(name)), "-vf", ",".join(filters), "-frames:v", "1", "-f",
            "rawvideo", "-pix_fmt", "gbrap", "-"])[0]
        for ratio in (Fraction(1), Fraction(2), Fraction(4), Fraction(8, 3), Fraction(1, 2), Fraction(16, 3)):
          scaled = (video.width * ratio, video.height * ratio)
          if any(side.denominator != 1 for side in scaled):
            continue
          scaled = tuple(int(side) for side in scaled)
          for _ in range(3):
            width, height = parts.randint(1, scaled[0]), parts.randint(1, scaled[1])
            part = (parts.randint(0, scaled[0] - width), parts.randint(0, scaled[1] - height), width, height)
            if sourcePart((video.width, video.height), scaled, part) is None:
              continue
            whole = pixels([*renderer.scaling(video, scaled, (0, 0, *scaled)),
              f"crop={part[2]}:{part[3]}:{part[0]}:{part[1]}"])
            self.assertEqual(len(whole), 4 * width * height)
            self.assertTrue(pixels(renderer.scaling(video, scaled, part)) == whole, (name, ratio, part))
            compared += 1
      self.assertGreater(compared, 60)

  def testAPartOfTheSourceIsScaledAloneOnlyWhereTheScalersStepsAreExact(self):
    # Four times, and 8/3: the source's part reaches 8 pixels around what is wanted, on every fourth or twelfth
    # pixel, which are whole pixels of the scaled picture.
    self.assertEqual(sourcePart((1920, 1080), (7680, 4320), (2880, 1620, 1920, 1080)),
      ((712, 396, 496, 288), (1984, 1152), (32, 36)))
    self.assertEqual(sourcePart((1920, 1080), (5120, 2880), (1001, 500, 700, 300)),
      ((360, 168, 288, 144), (768, 384), (41, 52)))
    # Halved, the scaler reaches twice as far.
    self.assertEqual(sourcePart((1920, 1080), (960, 540), (300, 200, 100, 100)), ((584, 384, 232, 232), (116, 116), (8, 8)))
    # Three times is a step of 65536 / 3; a width that no colour plane of a quarter divides; and a part that is
    # all there is.
    self.assertEqual([sourcePart(stored, scaled, part) for stored, scaled, part in (
      ((1920, 1080), (5760, 3240), (100, 100, 500, 500)), ((1918, 1080), (3836, 2160), (100, 100, 500, 500)),
      ((1920, 1080), (7680, 4320), (0, 0, 7680, 4320)), ((64, 64), (128, 128), (20, 20, 90, 90)))], [None] * 4)

  def testFillbordersSmearsAPicturesEdgeOutwardsAndPadPutsNothingAroundAnAlpha(self):
    smeared = self.levels("format=gray,geq=lum='10*X+Y',crop=4:2:0:0,pad=8:4:2:1:color=black,fillborders=left=2:right=2:"
      "top=1:bottom=1:mode=smear", (8, 4))[0]
    self.assertEqual(smeared.tolist(), [[0, 0, 0, 10, 20, 30, 30, 30], [0, 0, 0, 10, 20, 30, 30, 30],
      [1, 1, 1, 11, 21, 31, 31, 31], [1, 1, 1, 11, 21, 31, 31, 31]])

  def testOverlayMergesByAlphaAsTheRoundedMeanForEveryTripleOfLevels(self):
    side = 4096
    x = numpy.tile(numpy.arange(side, dtype=numpy.int32), (side, 1))
    layer, below, alpha = x % 256, x.T % 256, x // 256 + 16 * (x.T // 256)
    folder = holder.name
    for name, planes in (("below.raw", [below] * 3), ("layer.raw", [layer] * 3 + [alpha])):
      with open(os.path.join(folder, name), "wb") as raw:
        for plane in planes:
          raw.write(plane.astype(numpy.uint8).tobytes())
    merged = runFFmpeg(["-f", "rawvideo", "-pix_fmt", "gbrp", "-s", f"{side}x{side}", "-i", os.path.join(folder, "below.raw"),
      "-f", "rawvideo", "-pix_fmt", "gbrap", "-s", f"{side}x{side}", "-i", os.path.join(folder, "layer.raw"),
      "-filter_complex", "[0:v][1:v]overlay=format=gbrp:alpha=straight", "-f", "rawvideo", "-pix_fmt", "gbrp", "-"])
    found = numpy.frombuffer(merged, dtype=numpy.uint8).reshape(3, side, side)
    wanted = ((2 * (below * (255 - alpha) + layer * alpha) + 255) // 510).astype(numpy.uint8)
    self.assertTrue(all((plane == wanted).all() for plane in found))

  def testBlendsMultiplyOfTwoPlanesRoundsDown(self):
    # A layer's own alpha times its opacity level.
    graph = ("color=black:s=256x256,format=gray,geq=lum='X'[a];color=black:s=256x256,format=gray,geq=lum='Y'[b];"
      "[a][b]blend=all_mode=multiply")
    found = self.levels(graph, (256, 256), inputs=())[0]
    self.assertTrue((found == numpy.array([[x * y // 255 for x in range(256)] for y in range(256)])).all())


class ServerLayerTests(TimelineToolTestCase):
  def setUp(self):
    super().setUp()
    self.holder.cleanup()
    self.holder, _ = layerProject(roots, ramp="ramp.png", blue="blue.png", narrow="narrow.png")
    self.project = self.holder.name

  def testAShotOfOneColourFillsTheFrameFromOneSongTimeUntilAnother(self):
    async def work(session):
      call = self.caller(session)
      for tool, arguments in (("createTimeline", {"frameRate": "30", "width": 64, "height": 64}), ("addTrack", {"name": "V1"}),
          ("addTrack", {"name": "V2"}), ("placeShot", {"track": "V1", "start": 0, "length": 9, "source": "blue"})):
        await call(tool, **arguments)
      # At 30 frames a second 0.1 s is frame 3 and 0.2 s frame 6: the shot is frames 3 to 5.
      placed = await call("placeShot", track="V2", colour="#FF8000", atSongTime="0.1", untilSongTime="0.2")
      faded = await call("placeShot", track="V2", colour="#FF8000", start=6, length=3)
      await call("setKeyframe", shot=3, value="opacity", level="0.5")
      listed = await call("listShots")
      refusals = [await call("placeShot", track="V2", start=20, **arguments) for arguments in (
        {"colour": "#FF8000", "source": "blue", "length": 2}, {"colour": "orange", "length": 2}, {"colour": "#FF8000"},
        {"colour": "#FF8000", "untilSongTime": "0.5"}, {"colour": "#FF8000", "untilSongTime": "1", "length": 4})]
      return placed, faded, listed, refusals
    placed, faded, listed, refusals = self.withServer(work)
    self.assertEqual(([(found["shot"], found["start"], found["length"], found["colour"], found["source"])
      for result in (placed, faded) for found in result["added"]], [shot["shows"] for shot in listed["shots"][1:]]),
      ([(2, 3, 3, "#FF8000", None), (3, 6, 3, "#FF8000", None)], [{"colour": "#FF8000"}] * 2))
    context = ProjectContext(tools, roots, self.project)
    pieces, levels = composites(context, "main")
    # The colour is every pixel of its frames and hides the still below it; at the opacity level 128 of 255 it is
    # laid on the still, which is blue alone: round((below * 127 + colour * 128) / 255) in each channel.
    self.assertEqual(([(piece.first, piece.end, piece.shots) for piece in pieces],
      [numpy.unique(levels[1][:, channel]).tolist() for channel in range(3)],
      [numpy.unique(levels[2][:, channel]).tolist() for channel in range(3)]),
      ([(0, 3, [1]), (3, 6, [2]), (6, 9, [1, 3])], [[255], [128], [0]], [[128], [64], [127]]))
    start = "Error executing tool placeShot: "
    self.assertEqual(refusals, [start + "an adjustment has no picture of its own and a colour none but itself: each goes "
      "without source, nestedTimeline, sourceIn and synced, and without the other",
      start + "value: Value error, take a's colour is #RRGGBB, got 'orange'",
      start + "length may be left out for a logged clip or sound, which then runs to its source's end; a shot with a "
      "sourceOut, a synced take, a timeline, a colour or an adjustment needs its length in frames, or untilSongTime",
      start + "the frame that starts nearest 0.5 of the song is frame 15, and the shot starts on frame 20: untilSongTime "
      "lies at least a frame after the shot's start",
      start + "a shot's end is given by length or by untilSongTime, not both"])

  def testTheLayerToolsWorkThroughTheProtocol(self):
    async def work(session):
      call = self.caller(session)
      listed = [tool.name for tool in (await session.list_tools()).tools]
      steps = [await call(tool, **arguments) for tool, arguments in (
        ("createTimeline", {"frameRate": "30", "width": 64, "height": 64}), ("addTrack", {"name": "V1"}),
        ("addTrack", {"name": "V2"}), ("placeShot", {"track": "V1", "start": 0, "length": 8, "source": "blue", "sourceIn": "0"}),
        ("placeShot", {"track": "V2", "start": 0, "length": 8, "source": "ramp", "sourceIn": "0"}),
        ("setBlendMode", {"track": "V2", "mode": "screen"}), ("setBlendMode", {"shot": 2, "mode": "normal"}),
        ("setKeyframe", {"shot": 2, "value": "opacity", "frame": 0, "level": "0.5", "interpolation": "bezier",
          "bezier": ["0.25", "0", "0.75", "1"]}),
        ("setKeyframe", {"shot": 2, "value": "opacity", "frame": 7, "level": "1"}),
        ("setKeyframe", {"shot": 2, "value": "opacity", "frame": 3, "level": "0.25", "interpolation": "hold"}),
        ("removeKeyframe", {"shot": 2, "value": "opacity", "frame": 3}),
        ("setKeyframe", {"track": "V2", "value": "opacity", "frame": 4, "level": "0.8"}),
        ("setKeyframe", {"track": "V2", "value": "opacity", "level": "1"}),
        ("setKeyframe", {"shot": 2, "value": "rotation", "level": "0"}),
        ("animateFraming", {"shot": 2, "fromFraming": ["0", "0", "64"], "toFraming": ["16", "16", "32"],
          "interpolation": "easeOut"}),
        ("moveTrack", {"name": "V2", "position": 0}), ("moveTrack", {"name": "V2", "position": 1}))]
      looks = {tool: await call(tool, **arguments) for tool, arguments in (
        ("readValueCurve", {"shot": 2, "value": "scale", "firstFrame": 6}), ("cutLayerSheet", {"frame": 3, "tileWidth": 64}),
        ("shotMotionStrip", {"shot": 2, "frames": 2, "tileWidth": 64}), ("checkTimeline", {}), ("listShots", {}))}
      refusals = [await call(tool, **arguments) for tool, arguments in (
        ("setBlendMode", {"shot": 2, "mode": "dissolve"}), ("setBlendMode", {"track": "V1", "mode": None}),
        ("setKeyframe", {"shot": 2, "track": "V2", "value": "opacity", "frame": 0, "level": "1"}),
        ("setKeyframe", {"shot": 2, "value": "opacity", "frame": 0, "level": "2"}),
        ("setKeyframe", {"shot": 2, "value": "opacity", "frame": 0, "level": 1}),
        ("removeKeyframe", {"shot": 2, "value": "anchorX", "frame": 0}),
        ("setKeyframe", {"shot": 2, "value": "scale", "level": "0"}),
        ("animateFraming", {"shot": 2, "fromFraming": ["0", "0", "0"], "toFraming": ["0", "0", "64"]}),
        ("animateFraming", {"shot": 2, "fromFraming": ["0", "0"], "toFraming": ["0", "0", "64"]}),
        ("animateFraming", {"shot": 2, "fromFraming": ["0", "0", "64"], "toFraming": ["0", "0", "64", "64"]}),
        ("setKeyframe", {"shot": 2, "value": "positionX", "frame": 0, "level": "1" + "0" * 400}),
        ("setKeyframe", {"shot": 2, "value": "rotation", "level": "-3600000.5"}),
        ("moveTrack", {"name": "V2", "position": 2}), ("moveTrack", {"name": "V9", "position": 0}),
        ("setKeyframe", {"shot": 2, "value": "opacity", "level": "1", "interpolation": "hold"}))]
      return listed, steps, looks, refusals
    listed, steps, looks, refusals = self.withServer(work)
    self.assertEqual([tool for tool in ("moveTrack", "setBlendMode", "setKeyframe", "removeKeyframe",
      "animateFraming", "readValueCurve", "cutLayerSheet", "shotMotionStrip") if tool not in listed], [])
    changed = lambda step: (step.get("changed"), step.get("tracks"))
    key = lambda frame, value, interpolation="linear", **more: {"frame": frame, "value": value,
      "interpolation": interpolation, **more}
    curve = [key(0, "0.5", "bezier", bezier=["0.25", "0", "0.75", "1"]), key(7, "1")]
    tracks = lambda *described: {"before": [dict(zip(("name", "opacity", "blend"), track)) for track in described[0]],
      "after": [dict(zip(("name", "opacity", "blend"), track)) for track in described[1]]}
    lower, screened = ("V1", "1", "normal"), ("V2", "1", "screen")
    eased = lambda start, end: [key(0, start, "easeOut"), key(7, end, "easeOut")]
    self.assertEqual([changed(step) for step in steps[5:]], [
      ([], tracks([lower, ("V2", "1", "normal")], [lower, screened])),
      ([{"shot": 2, "blend": {"before": None, "after": "normal"}}], None),
      ([{"shot": 2, "opacity": {"before": "1", "after": curve[:1]}}], None),
      ([{"shot": 2, "opacity": {"before": curve[:1], "after": curve}}], None),
      ([{"shot": 2, "opacity": {"before": curve, "after": [curve[0], key(3, "0.25", "hold"), curve[1]]}}], None),
      ([{"shot": 2, "opacity": {"before": [curve[0], key(3, "0.25", "hold"), curve[1]], "after": curve}}], None),
      ([], tracks([lower, screened], [lower, ("V2", [key(4, "0.8")], "screen")])),
      ([], tracks([lower, ("V2", [key(4, "0.8")], "screen")], [lower, screened])),
      ([], None),
      ([{"shot": 2, "positionX": {"before": "0", "after": eased("0", "0")},
        "positionY": {"before": "0", "after": eased("0", "0")}, "scale": {"before": "1", "after": eased("1", "2")}}], None),
      ([], tracks([lower, screened], [screened, lower])), ([], tracks([screened, lower], [lower, screened]))])
    self.assertEqual((looks["readValueCurve"]["values"], looks["readValueCurve"]["keyframes"]),
      (["97/49", "2"], eased("1", "2")))
    # The keyframe on frame 0 leaves by a Bezier curve through (0.25, 0) and (0.75, 1): on frame 3 of 7 the curve is
    # at the parameter where its x is 3/7, found here by halving, and the opacity goes from 0.5 to 1 by its y there.
    low, high = 0.0, 1.0
    for _ in range(60):
      middle = (low + high) / 2
      low, high = (middle, high) if 3 * (1 - middle) ** 2 * middle * 0.25 + 3 * (1 - middle) * middle ** 2 * 0.75 + middle ** 3 <= 3 / 7 else (low, middle)
    level = int(255 * (0.5 + 0.5 * (3 * (1 - low) * low ** 2 + low ** 3)) + 0.5)
    self.assertEqual((level, looks["cutLayerSheet"]["layers"], looks["cutLayerSheet"]["width"]),
      (179, [{"column": 0, "shot": 1, "track": "V1", "blend": "normal", "opacityLevel": 255, "isTransformed": False},
      {"column": 1, "shot": 2, "track": "V2", "blend": "normal", "opacityLevel": level, "isTransformed": True}], 192))
    self.assertEqual(([tile["scale"] for tile in looks["shotMotionStrip"]["tiles"]], looks["shotMotionStrip"]["view"]),
      (["1", "2"], {"left": "0.000", "top": "0.000", "width": "64.000", "height": "64.000"}))
    self.assertEqual((looks["checkTimeline"]["layered"], looks["checkTimeline"]["hidden"]),
      ([{"firstFrame": 0, "lastFrame": 6, "shots": [1, 2], "blends": ["normal", "normal"]}],
      [{"shot": 1, "frames": 8, "framesHidden": 1, "under": [{"firstFrame": 7, "lastFrame": 7, "shot": 2}]}]))
    self.assertEqual((looks["listShots"]["tracks"], [(shot["shot"], shot["blend"], shot["opacity"], shot["scale"],
      shot["rotation"]) for shot in looks["listShots"]["shots"]]), ([describedTrack("V1"), {**describedTrack("V2"),
      "blend": "screen"}], [(1, None, "1", "1", "0"), (2, "normal", curve, eased("1", "2"), "0")]))
    error = "Error executing tool"
    # A level given as a number is refused before the tool runs, by the check of its arguments' types; the lines
    # after these three name the library's page about the error.
    self.assertEqual(refusals[4].splitlines()[:3], [f"{error} setKeyframe: 1 validation error for setKeyframeArguments",
      "level", "  Input should be a valid string [type=string_type, input_value=1, input_type=int]"])
    self.assertEqual(refusals[:4] + refusals[5:], [
      f"{error} setBlendMode: tracks.1.entries.0: Value error, shot 2's blend mode is one of "
      f"{list(blendModes)}, got 'dissolve'",
      f"{error} setBlendMode: track V1 has a blend mode of its own; only a shot can leave it to its track",
      f"{error} setKeyframe: give exactly one of shot and track",
      f"{error} setKeyframe: tracks.1.entries.0: Value error, shot 2's opacity is from 0 to 1, got ['2', '1']",
      f"{error} removeKeyframe: the anchorX of shot 2 has no keyframe on frame 0; it has them on []",
      f"{error} setKeyframe: tracks.1.entries.0.transform: Value error, a scale is from 1/64 to 64, got ['0']",
      f"{error} animateFraming: a framing is a rectangle of the frame with a width above 0, got 0",
      f"{error} animateFraming: a framing is the three numbers left, top and width of a rectangle of the frame, got 2 "
      "numbers",
      f"{error} animateFraming: a framing is the three numbers left, top and width of a rectangle of the frame, got 4 "
      "numbers",
      f"{error} setKeyframe: tracks.1.entries.0.transform: Value error, positionX is from -65536 to 65536 pixels, got "
      f"['1{'0' * 400}', '0']",
      f"{error} setKeyframe: tracks.1.entries.0.transform: Value error, a rotation is from -3600000 to 3600000 "
      "degrees, got ['-3600000.5']",
      f"{error} moveTrack: a track's place is 0, the bottom, to 1, the top, got 2",
      f"{error} moveTrack: the timeline has no track named V9; it has ['V1', 'V2']",
      f"{error} setKeyframe: an interpolation says how a value leaves a keyframe; without a frame the value is one "
      "number on every frame and takes none"])


if __name__ == "__main__":
  unittest.main()
