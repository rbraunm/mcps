"""A stabilized shot as pixels: a still scene that jumps about by known amounts (movingMedia.jitterFrames, as a
camera's H.264 file), steadied, and its motion measured before and after."""
import os
import tempfile
import unittest
from fractions import Fraction

import numpy

import movingMedia
from layerCut import composite, plain
from syntheticMedia import roots, tools
from videoEdit import projectFiles, shotStabilizing, sourceLibrary, sourceMotion, stabilizeReview
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import CutRenderer
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

frames = 48
# What is left of the jumping after stabilizing, in pixels from one frame to the next: vidstab measures a frame's
# move in whole pixels, so about a third of a pixel stays.
meanResidual, largestResidual = 0.5, 1.0


def setUpModule():
  global holder, context
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  os.makedirs(os.path.join(holder.name, "media"))
  path = movingMedia.writeCameraClip(os.path.join(holder.name, "media", "jitter.mp4"), movingMedia.jitterFrames(frames))
  sourceLibrary.logSource(tools, roots, holder.name, path, "jitter", False)
  context = ProjectContext(tools, roots, holder.name)


def tearDownModule():
  holder.cleanup()


class StabilizingTests(unittest.TestCase):
  def built(self, first=0, length=frames, suffix="", **given):
    """A timeline of the clip's own size and rate with the clip on it from one of its frames on (shot 1),
    stabilized."""
    name = self._testMethodName[4:40] + suffix
    createTimeline(holder.name, name, Fraction(24), *movingMedia.jitterSize, 0)
    def laid(cut):
      edits.addTrack(cut, "V1")
      edits.placeShot(cut, "V1", 0, length, edits.newTake("a", "jitter", Fraction(first, 24), False), Fraction(1), "place",
        "track")
      return shotStabilizing.stabilized(Layers(context, cut), cut, 1, given, None, None, False)
    changeTimeline(holder.name, name, laid)
    return name

  def edit(self, name, operation):
    return changeTimeline(holder.name, name, operation)

  def testTheJumpingMeasuredIsTheJumpingDrawnAndStabilizedItIsUnderItsBound(self):
    name = self.built()
    shown = stabilizeReview.stabilizePicture(context, loadTimeline(holder.name, name), name, 1, 4, 160)
    offsets = movingMedia.jitterOffsets(frames)
    drawn = float(numpy.hypot(*numpy.diff(offsets, axis=0).T).mean())
    self.assertAlmostEqual(shown["motion"]["asItIs"]["meanMove"], drawn, delta=0.05)
    self.assertGreater(drawn, 2.9)
    self.assertLess(shown["motion"]["stabilized"]["meanMove"], meanResidual)
    self.assertLess(shown["motion"]["stabilized"]["largestMove"], largestResidual)
    self.assertEqual((shown["frames"], os.path.isfile(shown["file"]), shown["width"]), ([0, 15, 31, 47], True, 4 * 160))

  def testASteadiedFrameIsTheSamePictureWhicheverPieceShowsItAndAfterASplit(self):
    name = self.built()
    whole = composite(context, name)
    self.assertEqual(whole.shape[0], frames)
    self.assertTrue((composite(context, name, 20, 30) == whole[20:30]).all())
    # Both halves of a split keep the run, 0 to 47 of the clip, so the cut between them shows nothing.
    self.edit(name, lambda cut: edits.splitShot(cut, 1, 24))
    cut = loadTimeline(holder.name, name)
    self.assertEqual([(entry.stabilize.firstFrame, entry.stabilize.lastFrame) for entry in cut.entries], [(0, 47), (0, 47)])
    self.assertTrue((composite(context, name) == whole).all())
    # Stabilizing moves pictures: the stabilized frames are other pictures than the clip's.
    self.edit(name, lambda cut: shotStabilizing.stabilized(Layers(context, cut), cut, 1, {}, None, None, True))
    self.assertFalse((composite(context, name, 0, 24) == whole[:24]).all())

  def testNoEdgeOfAStabilizedFrameIsBlackAndZoomEnlargesThePictureWhereKeepDoesNot(self):
    # The scene's darkest level is 28. Moved by up to 3 pixels, a frame leaves up to 3 rows and columns of its frame
    # uncovered, and neither way of the edges shows them black.
    edgesOf = lambda pictures: numpy.concatenate([pictures[:, :, :2].reshape(frames, -1), pictures[:, :, -2:].reshape(frames, -1),
      pictures[:, :, :, :2].reshape(frames, -1), pictures[:, :, :, -2:].reshape(frames, -1)], axis=1)
    zoomed, kept = composite(context, self.built()), composite(context, self.built(suffix=".keep", edges="keep"))
    self.assertEqual((int(edgesOf(zoomed).min()) >= 20, int(edgesOf(kept).min()) >= 20), (True, True))
    # Enlarged about its middle, the picture's blocks lie further from the middle: the zoomed frames are other
    # pictures than the kept ones, and nearer to them in the middle than at the sides.
    apart = numpy.abs(zoomed - kept).mean(axis=(0, 1))
    self.assertGreater(apart[:, :40].mean(), 1.5 * apart[100:140, 140:180].mean())

  def testTheDetectionIsKeptInTheCacheOncePerClipAndSettingsAndEveryRunOfItIsTheSame(self):
    name = self.built(10, 20)
    cut = loadTimeline(holder.name, name)
    entry = cut.entries[0]
    self.assertEqual((entry.stabilize.firstFrame, entry.stabilize.lastFrame), (10, 29))
    source, (path, frameTimes) = context.source("jitter"), context.verifiedSource("jitter")
    kept = shotStabilizing.detection(context, source, path, frameTimes, entry.stabilize)
    self.assertEqual(os.path.dirname(kept), os.path.join(holder.name, "cache", "stabilize"))
    with open(kept, "rb") as held:
      first = held.read()
    stamp = os.path.getmtime(kept)
    self.assertEqual((shotStabilizing.detection(context, source, path, frameTimes, entry.stabilize), os.path.getmtime(kept)),
      (kept, stamp))
    # The key of the cached file holds no measurement, so it rests on vidstabdetect measuring the same every time.
    os.remove(kept)
    shotStabilizing.detection(context, source, path, frameTimes, entry.stabilize)
    with open(kept, "rb") as held:
      self.assertEqual(held.read(), first)
    header, lines = shotStabilizing.frameLines(shotStabilizing.runDetection(context, source, path, frameTimes, entry.stabilize))
    self.assertEqual((len(lines), lines[0], lines[-1][:9]), (20, "Frame 1 (List 0 [])", "Frame 20 "))
    # Another smoothing is another piece and the same detection; another shakiness is another detection.
    renderer = CutRenderer(context, cut)
    keyOf = lambda timeline: CutRenderer(context, timeline).pieceKey(CutRenderer(context, timeline).stretchPieces(0, 20)[0], plain)
    smoother = cut.model_copy(deep=True)
    smoother.entries[0].stabilize.smoothing = 20
    shakier = cut.model_copy(deep=True)
    shakier.entries[0].stabilize.shakiness = 8
    self.assertEqual((keyOf(smoother) != keyOf(cut), shotStabilizing.detectionKey(tools, source, smoother.entries[0].stabilize)
      == shotStabilizing.detectionKey(tools, source, entry.stabilize), shotStabilizing.detectionKey(tools, source,
      shakier.entries[0].stabilize) != shotStabilizing.detectionKey(tools, source, entry.stabilize)), (True, True, True))

  def testAShotThatWouldShowAFrameOutsideItsRunIsRefusedAndSoIsAMotionTrackThroughIt(self):
    name = self.built(10, 20)
    with self.assertRaisesRegex(ProjectError, "shot 1 would show frames 12 to 31 of its clip, and the run that is "
        "stabilized as one is 10 to 29"):
      context.editTimeline(name, lambda cut: edits.slipShot(cut, 1, None, Fraction(2, 24)))
    # Set again with the shot alone, the run is the frames the shot shows and the settings stay.
    def again(cut):
      cut.entries[0].stabilize.smoothing = 25
      cut.entries[0].takes[0].sourceIn = Fraction(12, 24)
      cut.entries[0].stabilize.firstFrame, cut.entries[0].stabilize.lastFrame = 12, 31
      return cut
    self.edit(name, again)
    self.edit(name, lambda cut: shotStabilizing.stabilized(Layers(context, cut), cut, 1, {}, None, None, False))
    held = loadTimeline(holder.name, name).entries[0].stabilize
    self.assertEqual((held.firstFrame, held.lastFrame, held.smoothing, held.edges), (12, 31, 25, "zoom"))
    with self.assertRaisesRegex(ProjectError, "shot 1 is stabilized: its picture is its clip's moved frame by frame"):
      sourceMotion.inFrame(Layers(context, loadTimeline(holder.name, name)), loadTimeline(holder.name, name).entries[0],
        None, 3)
    with self.assertRaisesRegex(ProjectError, "off takes the stabilizing off a shot that has one"):
      self.edit(name, lambda cut: shotStabilizing.stabilized(Layers(context, cut), cut, 1, {"smoothing": 3}, None, None, True))


if __name__ == "__main__":
  unittest.main()
