"""Motion tracks against clips whose motion is known (movingMedia.py): a marked square on a path, the same square
gone from a frame on, a marked plane that moves, turns and grows; and what follows a track on a timeline."""
import math
import os
import tempfile
import unittest
from fractions import Fraction

import movingMedia
from syntheticMedia import readPicture, roots, tools
from videoEdit import cutReview, projectFiles, sourceLibrary, sourceMotion, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

# How near, in pixels, a track comes to the path a clip was drawn with.
pointTolerance = 0.1
planeTolerance = 0.2


def setUpModule():
  global holder, context
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  clips = movingMedia.movingProject(holder.name, square=movingMedia.squareFrames(48), gone=movingMedia.squareFrames(48, 30),
    plane=movingMedia.planeFrames(40))
  for name, path in clips.items():
    sourceLibrary.logSource(tools, roots, holder.name, path, name, False)
  context = ProjectContext(tools, roots, holder.name)
  middle = [Fraction(str(round(number, 3))) for number in movingMedia.squarePath(20)]
  sourceMotion.trackMotion(context, "square", "mark", "point", 20, middle, None, 25, "start", None, None, None, None)
  sourceMotion.trackMotion(context, "plane", "card", "plane", 0, None, [[Fraction(x), Fraction(y)]
    for x, y in movingMedia.planeStart], None, "start", None, None, None, None)
  first = [Fraction(str(round(number, 3))) for number in movingMedia.squarePath(0)]
  sourceMotion.trackMotion(context, "gone", "mark", "point", 0, first, None, 25, "start", None, None, None, None)


def tearDownModule():
  holder.cleanup()


def apart(found, expected):
  """The largest distance between a tracked frame's points and the places they were drawn at."""
  return max(math.hypot(float(x) - wantedX, float(y) - wantedY) for (x, y), (wantedX, wantedY) in zip(found.points, expected))


class TrackTests(unittest.TestCase):
  def testAPointTrackHoldsTheSquaresPathOnEveryFrameBothWaysFromItsStartFrame(self):
    track = sourceMotion.trackNamed(context, "square", "mark")
    self.assertEqual((track.first, track.last, track.startFrame, track.lostBefore, track.lostAfter), (0, 47, 20, None, None))
    self.assertLess(max(apart(found, [movingMedia.squarePath(found.frame)]) for found in track.frames), pointTolerance)
    self.assertLess(max(found.error for found in track.frames), Fraction(1, 20))
    self.assertGreater(min(found.confidence for found in track.frames), Fraction(98, 100))

  def testAPointTrackAgainstThePreviousFrameHoldsThePathToo(self):
    first = [Fraction(str(round(number, 3))) for number in movingMedia.squarePath(0)]
    track = sourceMotion.trackMotion(context, "square", "chained", "point", 0, first, None, 25, "previous", None, None, 0, 40)
    self.assertEqual((track.first, track.last, track.against), (0, 40, "previous"))
    self.assertLess(max(apart(found, [movingMedia.squarePath(found.frame)]) for found in track.frames), pointTolerance)

  def testATrackEndsOnTheFrameItsThingIsGoneAndSaysWhyAndItsPictureShowsThatFrameAsLost(self):
    track = sourceMotion.trackNamed(context, "gone", "mark")
    self.assertEqual((track.first, track.last, track.lostAfter.frame, bool(track.lostAfter.reason)), (0, 29, 30, True))
    self.assertLess(max(apart(found, [movingMedia.squarePath(found.frame)]) for found in track.frames), pointTolerance)
    shown = sourceMotion.motionPicture(context, "gone", "mark", 4, 120)
    width, height, _ = readPicture(shown["file"])
    # Four frames spread over the track and the frame it was lost on; a tile is the frame at 120 by 80, two lines
    # of label and the close-up, 120 square.
    self.assertEqual(([tile["frame"] for tile in shown["tiles"]], shown["tiles"][-1].get("lost"), width, height),
      ([0, 9, 19, 29, 30], True, 5 * 120, 80 + 40 + 120))

  def testAPlaneTrackHoldsTheFourCornersOfAPlaneThatMovesTurnsAndGrows(self):
    track = sourceMotion.trackNamed(context, "plane", "card")
    self.assertEqual((track.first, track.last, track.lostAfter), (0, 39, None))
    # On the last frame the plane has turned by 19.5 degrees and grown by 15.6 percent.
    self.assertLess(max(apart(found, movingMedia.planeCorners(found.frame)) for found in track.frames), planeTolerance)

  def testAFlatPlaceAndAPointOutsideThePictureAreRefusedAndTracksOfOtherContentToo(self):
    with self.assertRaisesRegex(ProjectError, "starts inside the picture of square, which is 240 by 160"):
      sourceMotion.trackMotion(context, "square", "out", "point", 0, [Fraction(300), Fraction(10)], None, 25, "start",
        None, None, None, None)
    with self.assertRaisesRegex(ProjectError, "at least 12: the thing is too flat or too small"):
      sourceMotion.trackMotion(context, "square", "flat", "plane", 0, None, [[Fraction(x), Fraction(y)]
        for x, y in ((200, 4), (220, 4), (220, 24), (200, 24))], None, "start", None, None, None, None)
    self.assertEqual(sorted(sourceMotion.tracksOf(context, "square"))[-1], "mark")
    with tempfile.TemporaryDirectory() as other:
      projectFiles.createProject(other)
      os.makedirs(os.path.join(other, "motion"))
      with open(sourceMotion.motionPath(holder.name, "square"), encoding="utf-8") as held:
        kept = held.read()
      with open(sourceMotion.motionPath(other, "square"), "w", encoding="utf-8") as written:
        written.write(kept)
      path = movingMedia.movingProject(other, square=movingMedia.squareFrames(4))["square"]
      sourceLibrary.logSource(tools, roots, other, path, "square", False)
      with self.assertRaisesRegex(ProjectError, "were measured on other content than the clip now logged"):
        sourceMotion.tracksOf(ProjectContext(tools, roots, other), "square")


class FollowTests(unittest.TestCase):
  def built(self, source, sourceInFrames=0, length=30):
    """A timeline of the clips' own size and rate: the clip on V1 from one of its frames on (shot 1), and a white
    shot over it on V2 (shot 2) that shows inside an ellipse about the frame's point (100, 60)."""
    name = self._testMethodName[4:40]
    createTimeline(holder.name, name, Fraction(24), *movingMedia.frameSize, 0)
    def laid(cut):
      for track in ("V1", "V2"):
        edits.addTrack(cut, track)
      edits.placeShot(cut, "V1", 0, length, edits.newTake("a", source, Fraction(sourceInFrames, 24), False), Fraction(1),
        "place", "track")
      edits.placeShot(cut, "V2", 0, length, edits.newTake("a", None, Fraction(0), False, fill="#FFFFFF"), Fraction(1),
        "place", "track")
      return edits.setMask(cut, 2, None, edits.newMask("ellipse", "add", False, "frame", Fraction(4),
        [Fraction(100), Fraction(60)], [Fraction(40), Fraction(30)], Fraction(0), None, None, None, None))
    changeTimeline(holder.name, name, laid)
    return name

  def followed(self, name, *arguments):
    said = {}
    def follow(cut):
      after, said["told"] = sourceMotion.followMotion(Layers(context, cut), cut, *arguments)
      return after
    changeTimeline(holder.name, name, follow)
    return loadTimeline(holder.name, name), said["told"]

  def testAMaskFollowsAPointThroughTheShotThatShowsItsClipKeepingItsPlaceOnTheFirstFrame(self):
    name = self.built("square", sourceInFrames=5)
    cut, told = self.followed(name, 2, 1, "mark", "mask1", None, None)
    mask = cut.located(2)[1].masks[0]
    self.assertEqual((told["values"], told["firstFrame"], told["lastFrame"], len(mask.centreX), mask.centreX[0].value,
      mask.centreY[0].value), (["mask1.centreX", "mask1.centreY"], 0, 29, 30, Fraction(100), Fraction(60)))
    # Frame k of the timeline shows the clip's frame 5 + k: the centre is where it was, moved as the square moved
    # since the clip's frame 5.
    start = movingMedia.squarePath(5)
    for key, down in zip(mask.centreX, mask.centreY):
      wanted = movingMedia.squarePath(5 + key.frame)
      self.assertLess(math.hypot(float(key.value) - (100 + wanted[0] - start[0]), float(down.value) - (60 + wanted[1] - start[1])),
        2 * pointTolerance, key.frame)

  def testAShotsTransformFollowsAPlanesMoveTurnAndScale(self):
    name = self.built("plane", length=40)
    cut, told = self.followed(name, 2, 1, "card", "transform", None, None)
    entry = cut.located(2)[1]
    scale, turn, move = movingMedia.planeMotion(39)
    self.assertEqual(told["values"], ["positionX", "positionY", "rotation", "scale"])
    self.assertAlmostEqual(float(entry.transform.scale[39].value), scale, delta=0.003)
    self.assertAlmostEqual(float(entry.transform.rotation[39].value), turn, delta=0.1)
    # The white shot's own middle is the frame's, (120, 80): it goes where the plane's motion about (100, 70) takes
    # that point.
    cosine, sine = scale * math.cos(math.radians(turn)), scale * math.sin(math.radians(turn))
    wanted = (100 + move[0] + cosine * 20 - sine * 10 - 120, 70 + move[1] + sine * 20 + cosine * 10 - 80)
    self.assertLess(math.hypot(float(entry.transform.positionX[39].value) - wanted[0],
      float(entry.transform.positionY[39].value) - wanted[1]), 2 * planeTolerance)
    self.assertLess(told["cornersFromTheFit"], planeTolerance)

  def testAReframeFollowsThroughItsShotsOwnTransformAndOnlyOverTheFramesGiven(self):
    name = self.built("square")
    def framed(cut):
      edits.setOutput(cut, "tall", None, None, 90, 160, {}, None, None)
      edits.setReframe(cut, 1, "tall", [Fraction(60), Fraction(80)], None)
      for value, level in (("scale", 2), ("positionX", 10), ("positionY", -6)):
        cut.located(1)[1].setValue(value, Fraction(level))
      return cut
    changeTimeline(holder.name, name, framed)
    cut, told = self.followed(name, 1, 1, "mark", "reframe.tall", 4, 12)
    reframe = cut.located(1)[1].reframe("tall")
    self.assertEqual(([key.frame for key in reframe.centreX], reframe.centreX[0].value, told["values"]),
      (list(range(4, 13)), Fraction(60), ["reframe.tall.centreX", "reframe.tall.centreY"]))
    # The shot shows its clip at twice its size, so the square moves twice as far in the frame as in the clip.
    start, end = movingMedia.squarePath(4), movingMedia.squarePath(12)
    self.assertLess(math.hypot(float(reframe.centreX[-1].value) - (60 + 2 * (end[0] - start[0])),
      float(reframe.centreY[-1].value) - (80 + 2 * (end[1] - start[1]))), 4 * pointTolerance)

  def testTheCheckAndTheStripOfAnOutputNameTheFramesOnWhichItsWindowDoesNotHoldATrackTheFrameHolds(self):
    name = self.built("square")
    changeTimeline(holder.name, name, lambda cut: edits.setOutput(cut, "tall", None, None, 90, 160, {}, None, None))
    # The window is the frame's columns 75 to 164; the square's middle lies at 50 + 2.25 a frame, inside from frame 12.
    checked = timelineChecks.checkTimeline(context, loadTimeline(holder.name, name))
    self.assertEqual(checked["outputs"][0]["trackedOutsideTheWindow"], [{"shot": 1, "motion": "mark",
      "framesTrackedInTheFrame": 30, "framesOutsideTheWindow": [[0, 11]]}])
    result = cutReview.cutFrameStrip(context, name, None, None, None, None, 90, shot=1, output="tall")
    self.assertEqual(([found["frame"] for found in result["tiles"]], [[(mark["shot"], mark["motion"], mark["inTheWindow"])
      for mark in found["tracked"]] for found in result["tiles"]], result["timelineTile"], result["tileHeight"]),
      ([*range(0, 30, 3), 29], [[(1, "mark", frame >= 12)] for frame in [*range(0, 30, 3), 29]], [240, 160], 160))
    first = result["tiles"][0]["tracked"][0]
    self.assertLess(math.hypot(first["x"] - movingMedia.squarePath(0)[0], first["y"] - movingMedia.squarePath(0)[1]), 0.2)
    width, _, pixels = readPicture(result["file"])
    # The box about the square's middle on the first pair's frame: nine pixels a side, its corner four up and left.
    at = lambda x, y: tuple(pixels[3 * (y * width + x):][:3])
    self.assertEqual((at(int(first["x"]) - 4, int(first["y"]) - 4), at(int(first["x"]) + 4, int(first["y"]) + 4)),
      ((0, 229, 255), (0, 229, 255)))
    with self.assertRaisesRegex(ProjectError, "a region is a part of the timeline's frame shown close; with output"):
      cutReview.cutFrameStrip(context, name, None, None, None, None, 90, shot=1, output="tall", region=[0, 0, 64, 64])

  def testFramesTheTrackDoesNotReachAreRefusedWithTheFramesItDoesReach(self):
    name = self.built("gone", sourceInFrames=10)
    with self.assertRaisesRegex(ProjectError, "on 10 of the frames 0 to 29, the first of them 20, shot 1 shows a frame of "
        "gone that the motion track mark does not reach .it holds frames 0 to 29 of the clip, lost on frame 30: .*"
        "the track reaches the timeline's frames 0 to 19: give firstFrame and lastFrame within them"):
      self.followed(name, 2, 1, "mark", "mask1", None, None)
    with self.assertRaisesRegex(ProjectError, "what follows a track is transform .*, mask<N> for one of the shot's 1 "
        "masks, or reframe.<output>"):
      self.followed(name, 2, 1, "mark", "mask2", 0, 19)


if __name__ == "__main__":
  unittest.main()
