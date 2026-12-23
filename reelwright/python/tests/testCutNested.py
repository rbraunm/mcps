import os
import unittest
from fractions import Fraction

import numpy

from layerCut import composite, composites
from standardCut import build
from syntheticMedia import frameHeight, frameWidth, identityIn, loggedProject, roots, runFFmpeg, tools
from videoEdit import cutRender, cutReview, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import Profile
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

sources = {"plain": "plain.mp4", "late": "late.mkv", "ntsc": "ntsc.mp4", "still": "still.png"}
# The timeline most of these tests show inside another: twelve frames of plain from its frame 30, four frames of
# nothing, and fourteen of late from its frame 24, which at 24 a second on 30 shows every fourth frame twice.
shownShots = [("V1", 0, 12, "plain", "1", "1"), ("V1", 16, 14, "late", "1", "1")]
shownFrames = [(1, 30 + k) for k in range(12)] + [(0, 0)] * 4 + [(3, 24 + 4 * k // 5) for k in range(14)]


def setUpModule():
  global holder
  holder, _ = loggedProject(roots, **sources)
  build(holder.name, shownShots, name="scene")


def tearDownModule():
  holder.cleanup()


class NestedTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def name(self, suffix=""):
    return f"{type(self).__name__}.{self._testMethodName}{suffix}"

  def edit(self, name, operation):
    return self.context().editTimeline(name, operation)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def showing(self, placed, suffix="", frameRate="30", size=(frameWidth, frameHeight)):
    """A timeline whose shots show other timelines: (first frame, length, the timeline shown, its time on the
    shot's first frame, speed), on one track."""
    name = self.name(suffix)
    createTimeline(self.project, name, Fraction(frameRate), size[0], size[1], 0)
    self.edit(name, lambda cut: edits.addTrack(cut, "V1"))
    for start, length, shown, sourceIn, speed in placed:
      self.edit(name, lambda cut: edits.placeShot(cut, "V1", start, length, edits.newTake("a", None, Fraction(sourceIn),
        False, shown), Fraction(speed), "place", "track"))
    return name

  def shown(self, name, first=None, end=None):
    """What every frame of a stretch shows, as (clip, frame), read from the composite."""
    return [identityIn((frameWidth, frameHeight, bytes(frame.transpose(1, 2, 0).astype(numpy.uint8).tobytes())), 0, 0,
      frameWidth, frameHeight) for frame in composite(self.context(), name, first, end)]

  def keys(self, name):
    renderer = cutRender.CutRenderer(self.context(), loadTimeline(self.project, name))
    return [renderer.pieceKey(piece, Profile(None, False, "final", True)) for piece in renderer.stretchPieces(0,
      renderer.timeline.length)]


class ShownTests(NestedTestCase):
  def testAShotThatShowsATimelineShowsThatTimelinesFrameForItsTimeOnEveryFrame(self):
    self.assertEqual(self.shown("scene"), shownFrames)
    whole = self.showing([(0, 30, "scene", "0", "1")])
    self.assertEqual(self.shown(whole), shownFrames)
    # From its frame 10 at twice the speed, and backwards from its last frame; each shot is one piece.
    name = self.showing([(4, 10, "scene", "1/3", "2"), (14, 30, "scene", "29/30", "-1")], suffix="timed")
    self.assertEqual(self.shown(name), [(0, 0)] * 4 + [shownFrames[10 + 2 * k] for k in range(10)] + shownFrames[::-1])
    pieces, _ = composites(self.context(), name)
    self.assertEqual([(piece.first, piece.end, piece.shots) for piece in pieces], [(0, 4, []), (4, 14, [1]), (14, 44, [2])])

  def testATimelineOfAnotherRateIsShownByTheFrameRule(self):
    # On 24 a second, frame k shows the frame of the 30 a second timeline on screen at k / 24: frame 5k // 4.
    name = self.showing([(0, 20, "scene", "0", "1")], frameRate="24")
    self.assertEqual(self.shown(name), [shownFrames[5 * k // 4] for k in range(20)])

  def testWhatIsShownIsTheShownTimelinesOwnCompositeWithItsLayersTransitionsAndTime(self):
    # A timeline with a shot that runs backwards, a hard wipe into the next and a still at half opacity over both.
    build(self.project, [("V1", 0, 12, "plain", "2", "-1"), ("V1", 12, 12, "late", "1", "1/2"), ("V2", 6, 10, "still", "0", "1")],
      name=self.name("made"))
    self.edit(self.name("made"), lambda cut: edits.setTransition(cut, 2, "wipeDown", 6, "centred", "linear", Fraction(1, 4),
      None, None, None))
    self.edit(self.name("made"), lambda cut: edits.clearKeyframes(cut, 3, None, "opacity", Fraction(1, 2)))
    name = self.showing([(0, 24, self.name("made"), "0", "1")])
    self.assertTrue((composite(self.context(), name) == composite(self.context(), self.name("made"))).all())
    # Through a second timeline that shows the first from its frame 6 on, the same frames again.
    twice = self.showing([(0, 12, name, "0.2", "1")], suffix="twice")
    self.assertTrue((composite(self.context(), twice) == composite(self.context(), self.name("made"), 6, 18)).all())

  def testATimelineOfAnotherShapeIsFittedIntoTheFrameAndFadedLikeAnyLayer(self):
    # In a frame twice as wide the shown timeline lies in the middle, pixel for pixel, with nothing beside it.
    name = self.showing([(0, 8, "scene", "0", "1")], size=(2 * frameWidth, frameHeight))
    lone, found = composite(self.context(), "scene", 0, 8), composite(self.context(), name)
    self.assertTrue((found[:, :, :, 96:288] == lone).all() and (found[:, :, :, :96] == 0).all()
      and (found[:, :, :, 288:] == 0).all())
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 1, None, "opacity", Fraction(1, 2)))
    self.assertTrue((composite(self.context(), name)[:, :, :, 96:288] == (2 * lone * 128 + 255) // 510).all())

  def testADraftCompositesTheShownTimelineAtTheSizeItIsNeeded(self):
    name = self.showing([(0, 6, "scene", "0", "1")])
    renderer = cutRender.CutRenderer(self.context(), loadTimeline(self.project, name))
    piece, = renderer.stretchPieces(0, 6)
    sizes = {width: [chain for chain in renderer.compiled(piece, Profile(width, False, "draft", False)).chains
      if chain.startswith("color=c=black:s=")] for width in (None, 96)}
    self.assertEqual([[chain.split(":")[1] for chain in chains] for chains in sizes.values()],
      [["s=192x108", "s=192x108"], ["s=96x54", "s=96x54"]])
    self.assertEqual(self.shown(name), shownFrames[:6])


class NestedCacheTests(NestedTestCase):
  def testTheShotsPieceIsRenderedAgainWhenTheFramesItShowsOfTheTimelineChangeAndOnlyThen(self):
    build(self.project, shownShots, name=self.name("scene"))
    name = self.showing([(0, 10, self.name("scene"), "0", "1"), (10, 10, "scene", "0", "1")])
    render = lambda: cutReview.renderCut(self.context(), name, None, None, None)["piecesRendered"]
    before = self.keys(name)
    self.assertEqual((render(), render()), (2, 0))
    # The shown timeline's second shot, on its frames 16 to 29, is not among the frames 0 to 9 the shot shows.
    self.edit(self.name("scene"), lambda cut: edits.slipShot(cut, 2, None, Fraction(1, 2)))
    self.assertEqual((self.keys(name), render()), (before, 0))
    # A slip of its first shot is: the piece of the shot that shows it changes, and no other.
    self.edit(self.name("scene"), lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 30)))
    after = self.keys(name)
    self.assertEqual((after[0] != before[0], after[1], render(), render()), (True, before[1], 1, 0))
    self.assertEqual(self.shown(name, 0, 3), [(1, 31), (1, 32), (1, 33)])
    # So is a layer laid over it there.
    self.edit(self.name("scene"), lambda cut: edits.addTrack(cut, "V2"))
    self.edit(self.name("scene"), lambda cut: edits.placeShot(cut, "V2", 2, 3, edits.newTake("a", "still", Fraction(0), False),
      Fraction(1), "place", "track"))
    self.assertEqual((self.keys(name)[0] not in (before[0], after[0]), self.shown(name, 0, 6)),
      (True, [(1, 31), (1, 32), (7, 0), (7, 0), (7, 0), (1, 36)]))

  def testEveryFrameOfTheShownTimelinesLayersIsProvenAndTheFramesPickedFromItAre(self):
    name = self.showing([(0, 6, "scene", "0.3", "2")])
    renderer = cutRender.CutRenderer(self.context(), loadTimeline(self.project, name))
    proofs = renderer.compiled(renderer.stretchPieces(0, 6)[0], Profile(None, False, "final", False)).graph.proofs
    # The shot shows the timeline's frames 9, 11, 13, 15, 17 and 19. The timeline's pieces from its frame 9 to its
    # frame 19 are composited: plain's frames 39 to 41, four frames of nothing, and late's frames 24 to 26. Of those
    # eleven frames, stamped 0 to 10, the six are picked by their stamps.
    self.assertEqual([(proof.role, proof.entry.shot, proof.wanted) for proof in proofs], [("shown", 1, [39, 40, 41]),
      ("shown", 2, [24, 24, 25, 26]), ("nested", 1, [0, 2, 4, 6, 8, 10])])


class NestedRefusalTests(NestedTestCase):
  def testATimelineIsNotShownInsideItself(self):
    name = self.showing([(0, 10, "scene", "0", "1")])
    again = lambda shown: edits.newTake("a", None, Fraction(0), False, shown)
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.addTake(cut, 1, edits.newTake("b", None,
      Fraction(0), False, name)))), f"take b of shot 1 shows the timeline {name}, which shows {name} itself; a timeline "
      "is not shown inside itself")
    build(self.project, shownShots, name=self.name("scene"))
    middle = self.showing([(0, 10, self.name("scene"), "0", "1")], suffix="middle")
    self.assertEqual(self.refusal(lambda: self.edit(self.name("scene"), lambda cut: edits.placeShot(cut, "V1", 40, 5,
      again(middle), Fraction(1), "place", "track"))), f"take a of shot 3 shows the timeline {middle}, which shows "
      f"{self.name('scene')} itself; a timeline is not shown inside itself")
    # Written into the file all the same, it is a take that cannot fill its shot, wherever it is used.
    changeTimeline(self.project, self.name("scene"), lambda cut: edits.placeShot(cut, "V1", 40, 5, again(middle),
      Fraction(1), "place", "track"))
    problem = (f"take a of shot 1 shows the timeline {self.name('scene')}, which shows itself through the timelines it "
      "shows; a timeline is not shown inside itself")
    checked = timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, middle))
    self.assertEqual((checked["sourceProblems"], self.refusal(lambda: composite(self.context(), middle))),
      ([{"shot": 1, "take": "a", "isActive": True, "problem": problem}], problem))

  def testATimelineThatIsNotThereIsEmptyOrTooShortIsRefused(self):
    createTimeline(self.project, self.name("empty"), Fraction(30), 192, 108, 0)
    name = self.showing([(0, 10, "scene", "0", "1")])
    place = lambda shown, sourceIn="0", speed="1": self.edit(name, lambda cut: edits.placeShot(cut, "V1", 20, 10,
      edits.newTake("a", None, Fraction(sourceIn), False, shown), Fraction(speed), "place", "track"))
    self.assertTrue(self.refusal(lambda: place("ghost")).startswith("the project has no timeline named ghost; it has ["))
    self.assertEqual(self.refusal(lambda: place(self.name("empty"))),
      f"take a of shot 2 shows the timeline {self.name('empty')}, which holds no shots")
    self.assertEqual(self.refusal(lambda: place("scene", "0.8")), "take a of shot 2 needs the timeline scene from 0.8 to "
      "1.1, and it runs from 0 to 1")
    self.assertEqual(self.refusal(lambda: place("scene", "0", "-1")), "take a of shot 2 needs the timeline scene from -0.3 "
      "to 0, and it runs from 0 to 1")
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.setInBetweens(cut, 1, "blend"))),
      "take a of shot 1 shows the timeline scene; pictures between frames are generated from a clip's own frames "
      "(inBetweens none)")
    with self.assertRaises(ValueError) as raised:
      edits.newTake("a", None, None, True, "scene")
    self.assertIn("take a shows the timeline scene, which has no place against the song of its own", str(raised.exception))
    with self.assertRaises(ValueError) as both:
      edits.newTake("a", "plain", Fraction(0), False, "scene")
    self.assertIn("take a shows a logged source or another timeline of the project: one of the two", str(both.exception))

  def testAShownTimelineThatGrowsShorterOrCannotBeRenderedIsNamedAndStopsTheRender(self):
    build(self.project, shownShots, name=self.name("scene"))
    name = self.showing([(0, 30, self.name("scene"), "0", "1")])
    # Its last shot is taken out: the timeline is now 12 frames long, and the shot needs 30.
    self.edit(self.name("scene"), lambda cut: edits.removeShot(cut, 2, False, "track"))
    short = f"take a of shot 1 needs the timeline {self.name('scene')} from 0 to 29/30, and it runs from 0 to 0.4"
    checked = timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))
    self.assertEqual((checked["sourceProblems"], self.refusal(lambda: composite(self.context(), name))),
      ([{"shot": 1, "take": "a", "isActive": True, "problem": short}], short))
    self.edit(name, lambda cut: edits.trimShot(cut, 1, "end", -20, "trim", "track"))
    # A take of the shown timeline that asks for more than its clip holds, written into its file: the shot that
    # shows the timeline is checked with it, and a render says whose problem it is.
    changeTimeline(self.project, self.name("scene"), lambda cut: edits.slipShot(cut, 1, None, Fraction(5, 2)))
    inner = "take a of shot 1 needs plain from 3.5 to 58/15, and the clip runs from 0 to 3"
    checked = timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))
    self.assertEqual((checked["nested"], checked["sourceProblems"]), ([{"shot": 1, "timeline": self.name("scene"),
      "frames": [0, 9], "timelineFrames": 12, "differences": [], "problems": [{"shot": 1, "take": "a", "problem": inner}]}],
      []))
    self.assertEqual(self.refusal(lambda: cutReview.renderCut(self.context(), name, None, None, None)),
      f"shot 1 shows the timeline {self.name('scene')}, which cannot be rendered as it stands: {inner}")


class NestedReviewTests(NestedTestCase):
  def testTheChecksAndTheNumbersNameTheTimelineAndItsFrames(self):
    name = self.showing([(0, 12, "scene", "0.1", "1/2"), (12, 6, "scene", "0.5", "1")], frameRate="24", size=(64, 64))
    self.edit(name, lambda cut: edits.setTransition(cut, 2, "crossfade", 4, "centred", "linear", None, None, "hold", None))
    checked = timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))
    differences = ["its rate is 30 and this timeline's 24", "its frame is 192x108 and this timeline's 64x64"]
    self.assertEqual((checked["nested"], checked["sourceProblems"], checked["reuse"], checked["sourcesNotAnalysed"],
      checked["conform"]), ([{"shot": 1, "timeline": "scene", "frames": [3, 9], "timelineFrames": 30,
      "differences": differences, "problems": []}, {"shot": 2, "timeline": "scene", "frames": [12, 21], "timelineFrames": 30,
      "differences": differences, "problems": []}], [], [], [], []))
    # The transition holds the first shot's last frame, the timeline's frame 9, and shows the second two frames early.
    self.assertEqual((checked["transitions"][0]["outgoingHandle"], checked["transitions"][0]["incomingHandle"]),
      ({"kind": "hold", "frames": 2, "sourceFrames": [9, 9]}, {"kind": "source", "frames": 2, "sourceFrames": [12, 13]}))
    times = cutReview.shotTimes(self.context(), name, 1, 0, 4)
    self.assertEqual((times["source"], times["timeline"], times["sourceTimes"], times["sourceFrames"]),
      (None, "scene", ["0.1", "29/240", "17/120", "0.1625"], [3, 3, 4, 4]))
    described = edits.described(*loadTimeline(self.project, name).located(1))
    self.assertEqual((described["source"], described["timeline"], described["takes"]), (None, "scene",
      [{"name": "a", "source": None, "timeline": "scene", "synced": False, "sourceIn": "0.1", "rejected": False, "note": ""}]))

  def testANestedStripShowsTheCutOverTheShownTimelinesOwnFrames(self):
    name = self.showing([(5, 9, "scene", "0.4", "1")])
    result = cutReview.nestedStrip(self.context(), name, 1, 3, 192)
    self.assertEqual({key: value for key, value in result.items() if key not in ("file", "height", "tileHeight")},
      {"shot": 1, "timeline": "scene", "width": 576, "tileWidth": 192, "tiles": [
        {"column": 0, "frame": 5, "time": "1/6", "shots": [1], "timelineFrame": 12, "timelineShots": []},
        {"column": 1, "frame": 9, "time": "0.3", "shots": [1], "timelineFrame": 16, "timelineShots": [2]},
        {"column": 2, "frame": 13, "time": "13/30", "shots": [1], "timelineFrame": 20, "timelineShots": [2]}]})
    raw = runFFmpeg(["-i", result["file"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    picture = (result["width"], result["height"], raw)
    self.assertEqual([identityIn(picture, column * 192, top, 192, 108) for top in (0, result["tileHeight"])
      for column in range(3)], [(0, 0), (3, 24), (3, 27)] * 2)
    self.assertEqual(os.path.basename(result["file"]), "nested0001-3w192.png")
    build(self.project, shownShots, name=self.name("clips"))
    self.assertEqual(self.refusal(lambda: cutReview.nestedStrip(self.context(), self.name("clips"), 1, 3, 192)),
      "shot 1 shows the source plain, not a timeline")


if __name__ == "__main__":
  unittest.main()
