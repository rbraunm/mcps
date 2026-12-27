"""Joins: two clips pinned on one picture, the first slowing down into it and the second starting up from it, each
encoded apart; the doubled picture found and dropped with the cut's length held or shortened, the speed eased so that
the motion runs on, and what a cut that is no join answers."""
import os
import tempfile
import unittest
from fractions import Fraction

import numpy

import movingMedia
from layerCut import timelineOf
from syntheticMedia import roots, tools
from videoEdit import cutJoins, keyframes, projectFiles, sourceLibrary, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

count = 30
size = movingMedia.frameSize
wide = movingMedia.blocks(31, 80, 30, 8, 30, 230)


def panned(offset):
  """The part of a wide busy picture that lies offset pixels across, between pixels where it has to."""
  low = int(offset)
  share = offset - low
  part = lambda at: wide[20:20 + size[1], at:at + size[0]].astype(numpy.float64)
  return numpy.round(part(low) * (1 - share) + part(low + 1) * share).astype(numpy.uint8)


# Four pixels a frame, dying down over the last ten frames of the first clip and coming up over the second's first.
slowing = numpy.concatenate([[0], numpy.cumsum([4.0] * (count - 11) + [4 * (10 - k) / 10.5 for k in range(10)])])
starting = slowing[-1] + numpy.concatenate([[0], numpy.cumsum([4 * (k + 1) / 10.5 for k in range(10)] + [4.0] * (count - 11))])


def setUpModule():
  global holder
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  media = os.path.join(holder.name, "media")
  os.makedirs(media)
  for name, offsets in (("first", slowing), ("second", starting), ("other", starting[::-1] % 61)):
    path = movingMedia.writeCameraClip(os.path.join(media, f"{name}.mp4"), [panned(offset) for offset in offsets])
    sourceLibrary.logSource(tools, roots, holder.name, path, name, False)


def tearDownModule():
  holder.cleanup()


class JoinTests(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def built(self, second="second", suffix="", lengths=(count, count), third=False):
    name = timelineOf(self, suffix)
    createTimeline(self.project, name, Fraction(24), *size, 0)
    changeTimeline(self.project, name, lambda cut: edits.addTrack(cut, "V1"))
    at = 0
    for source, length in (("first", lengths[0]), (second, lengths[1]), *([("first", 5)] if third else [])):
      changeTimeline(self.project, name, lambda cut: edits.placeShot(cut, "V1", at, length,
        edits.newTake("a", source, Fraction(0), False), Fraction(1), "place", "track"))
      at += length
    return name

  def mended(self, name, *arguments):
    cut, dropped = cutJoins.joined(self.context(), loadTimeline(self.project, name), 2, *arguments)
    return cut, dropped, Layers(self.context(), cut)

  def testThePictureThatPlaysTwiceIsFoundByTheCheckThoughTheClipsWereEncodedApart(self):
    found = lambda name: timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))["doubledJoins"]
    join, = found(self.built())
    self.assertEqual((join["cutFrame"], join["from"], join["to"], join["doubledFrames"]), (count, 1, 2, 1))
    self.assertTrue(0 < join["difference"] < 2.5 < join["usualDifference"], join)
    self.assertEqual(found(self.built("other", "cut")), [])

  def testTheDoubledFrameIsDroppedWithTheCutsLengthHeld(self):
    name = self.built(lengths=(count, 20))
    cut, dropped, layers = self.mended(name, None, "hold", 0)
    earlier, later = cut.tracks[0].entries
    self.assertEqual((dropped, cut.length, later.start, later.speed), (1, count + 20, count, 1))
    self.assertEqual(layers.framesShown(later, count, count + 20), list(range(1, 21)))
    # Where the clip ends with the shot there is no frame to spare: the shot still ends on the clip's last frame.
    cut, _, layers = self.mended(self.built(suffix="whole"), None, "hold", 0)
    later = cut.tracks[0].entries[1]
    self.assertEqual((later.speed, cut.length), (Fraction(28, 29), 2 * count))
    shown = layers.framesShown(later, count, 2 * count)
    self.assertEqual((shown[0], shown[-1], sorted(set(shown))), (1, 29, list(range(1, 30))))

  def testTheDoubledFrameIsDroppedAndWhatFollowsMovesUp(self):
    cut, dropped, layers = self.mended(self.built(third=True), None, "ripple", 0)
    _, later, last = cut.tracks[0].entries
    self.assertEqual((dropped, later.start, later.length, last.start, cut.length), (1, count, count - 1, 2 * count - 1,
      2 * count + 4))
    self.assertEqual(layers.framesShown(later, count, 2 * count - 1), list(range(1, 30)))

  def testEasingMakesTheMotionRunOnThroughTheCutAndKeepsTheCutsLength(self):
    name = self.built()
    before = loadTimeline(self.project, name)
    cut, _, layers = self.mended(name, None, "hold", 12)
    longer = self.mended(name, None, "hold", 24)
    plain = self.mended(name, None, "hold", 0)[0]
    plainLayers = Layers(self.context(), plain)
    earlier, later = cut.tracks[0].entries
    ends = lambda layers, entry, frames: [layers.times(entry, frame, frame + 1)[0] for frame in frames]
    self.assertEqual(ends(layers, earlier, (0, count - 1)), ends(plainLayers, plain.tracks[0].entries[0], (0, count - 1)))
    self.assertEqual(ends(layers, later, (count + 12, 2 * count - 1)), ends(plainLayers, plain.tracks[0].entries[1],
      (count + 12, 2 * count - 1)))
    self.assertEqual((earlier.length, later.start, cut.length), (count, count, 2 * count))
    # Where the first clip creeps it plays faster and where the second does too; what lies outside is as it was.
    speeds = keyframes.valuesOver(cut.tracks[0].entries[0].speed, 0, count)
    self.assertEqual(speeds[:count - 13], [1] * (count - 13))
    self.assertGreater(speeds[count - 2], Fraction(3, 2))
    # The motion on screen, worked out from the pans the clips were drawn with.
    drawn = lambda cut, layers: numpy.diff(numpy.concatenate([numpy.interp([float(time * 24) for time in
      layers.times(entry, entry.start, entry.end)], range(count), offsets) for entry, offsets in
      zip(cut.tracks[0].entries, (slowing, starting))]))[count - 13:count + 12]
    unevenness = lambda motion: float(numpy.abs(numpy.diff(motion)).mean() / motion.mean())
    first = drawn(before, Layers(self.context(), before))
    self.assertLess(unevenness(drawn(cut, layers)), 0.6 * unevenness(first))
    self.assertLess(unevenness(drawn(longer[0], longer[2])), 0.3 * unevenness(first))
    self.assertGreater(float(drawn(cut, layers).min()), 4 * float(first.min() + 0.1))

  def testThePictureShowsTheJoinBeforeAndAfterWithItsMotion(self):
    name = self.built()
    before = loadTimeline(self.project, name)
    after = self.mended(name, None, "hold", 12)[0]
    shown = cutJoins.joinPicture(self.context(), name, before, after, 2, 160)
    self.assertTrue(os.path.isfile(shown["file"]))
    self.assertEqual((shown["before"]["cutFrame"], shown["before"]["firstFrame"], len(shown["before"]["motion"])), (30, 18, 25))
    self.assertLess(shown["before"]["motionAtTheCut"], 0.3)
    self.assertGreater(shown["after"]["motionAtTheCut"], 1)
    self.assertLess(shown["before"]["leastMotionShare"], 0.25)
    self.assertGreater(shown["after"]["leastMotionShare"], 0.6)

  def testACutThatIsNoJoinAndAnArgumentOutOfRangeAreRefused(self):
    name = self.built()
    cut = lambda: loadTimeline(self.project, name)
    for shot, arguments, reason in ((1, (None, "hold", 0), "no shot of a picture track ends where shot 1 starts"),
        (2, (4, "hold", 0), "drop is how many frames are dropped, 0 to 3, got 4"),
        (2, (None, "keep", 0), "length says what happens to the cut's length"),
        (2, (None, "hold", 40), "a join is eased over 3 to 96 frames either side, fewer than its shots have")):
      with self.assertRaisesRegex(ProjectError, reason):
        cutJoins.joined(self.context(), cut(), shot, *arguments)
    changeTimeline(self.project, name, lambda cut: edits.setTransition(cut, 2, "crossfade", 2, "startsAtCut", "linear", None,
      None, "hold", None))
    with self.assertRaisesRegex(ProjectError, "is no join: both show a clip, forwards, and meet in a plain cut"):
      cutJoins.joined(self.context(), cut(), 2, None, "hold", 0)


if __name__ == "__main__":
  unittest.main()
