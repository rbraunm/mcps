import unittest
from fractions import Fraction

from pydantic import ValidationError

from plainLayers import describedPlain, describedTrack, plainShot, plainTrack
from videoEdit import timelineEdits as edits
from videoEdit.projectFiles import ProjectError, problemsOf
from videoEdit.timelineModel import Timeline, timelinePath


def take(source, sourceIn="0", name="a", synced=False):
  return {"name": name, "source": source, "synced": synced, "sourceIn": None if synced else sourceIn,
    "rejected": False, "note": ""}


def entry(shot, start, length, source="walk", sourceIn="0", speed="1"):
  return {"shot": shot, "start": start, "length": length, "speed": speed, "takes": [take(source, sourceIn)],
    "active": "a", **plainShot}


def timeline(*tracks, nextShot=10, frameRate="24"):
  return Timeline.model_validate({"frameRate": frameRate, "width": 192, "height": 108, "songStart": 0,
    "nextShot": nextShot, "tracks": [{"name": name, **plainTrack, "entries": list(entries)}
    for name, entries in tracks]})


def checked(changed):
  return Timeline.model_validate(changed.model_dump(mode="json"))


def laid(cut, track="V1"):
  """A track as (shot, first frame, length, the active take's sourceIn)."""
  return [(found.shot, found.start, found.length, found.activeTake.sourceIn) for found in cut.track(track).entries]


def three():
  """Shots 1, 2, 3 back to back from frame 0, 24 frames each, from seconds 1, 5 and 9 of their sources."""
  return timeline(("V1", [entry(1, 0, 24, "a", "1"), entry(2, 24, 24, "b", "5"), entry(3, 48, 24, "c", "9")]),
    ("V2", [entry(4, 36, 24, "d", "2")]))


def refusal(action):
  try:
    checked(action())
  except ProjectError as error:
    return str(error)
  except ValidationError as error:
    return problemsOf(error)
  raise AssertionError("the edit was accepted")


class PlaceTests(unittest.TestCase):
  def testPlacingOnFreeFramesAddsAShotWithTheNextNumber(self):
    cut = checked(edits.placeShot(three(), "V1", 80, 12, edits.newTake("a", "e", Fraction(3), False), Fraction(1),
      "place", "track"))
    self.assertEqual(laid(cut)[-1], (10, 80, 12, Fraction(3)))
    self.assertEqual(cut.nextShot, 11)

  def testPlacingOnTakenFramesIsRefused(self):
    self.assertEqual(refusal(lambda: edits.placeShot(three(), "V1", 60, 24, edits.newTake("a", "e", Fraction(0), False),
      Fraction(1), "place", "track")), "value: Value error, on track V1 shot 10 starts at frame 60, before shot 3 ends "
      "at frame 72; a track's entries are in order and do not overlap")

  def testOverwritingTrimsWhatItLandsOnAndRemovesWhatItCovers(self):
    cut = checked(edits.placeShot(three(), "V1", 12, 48, edits.newTake("a", "e", Fraction(0), False), Fraction(1),
      "overwrite", "track"))
    self.assertEqual(laid(cut), [(1, 0, 12, Fraction(1)), (10, 12, 48, Fraction(0)), (3, 60, 12, Fraction(19, 2))])

  def testOverwritingInsideOneShotSplitsItAroundTheNewOne(self):
    cut = checked(edits.placeShot(three(), "V1", 30, 6, edits.newTake("a", "e", Fraction(0), False), Fraction(1),
      "overwrite", "track"))
    self.assertEqual(laid(cut), [(1, 0, 24, Fraction(1)), (2, 24, 6, Fraction(5)), (10, 30, 6, Fraction(0)),
      (11, 36, 12, Fraction(11, 2)), (3, 48, 24, Fraction(9))])

  def testInsertingMovesEverythingAfterItAndSplitsAShotItLandsIn(self):
    cut = checked(edits.placeShot(three(), "V1", 30, 10, edits.newTake("a", "e", Fraction(0), False), Fraction(1),
      "insert", "track"))
    self.assertEqual(laid(cut), [(1, 0, 24, Fraction(1)), (2, 24, 6, Fraction(5)), (10, 30, 10, Fraction(0)),
      (11, 40, 18, Fraction(21, 4)), (3, 58, 24, Fraction(9))])
    self.assertEqual(laid(cut, "V2"), [(4, 36, 24, Fraction(2))])

  def testInsertingOnAllTracksMovesAndSplitsTheOtherTracksToo(self):
    cut = checked(edits.placeShot(three(), "V1", 40, 10, edits.newTake("a", "e", Fraction(0), False), Fraction(1),
      "insert", "all"))
    self.assertEqual(laid(cut, "V2"), [(4, 36, 4, Fraction(2)), (12, 50, 20, Fraction(13, 6))])
    self.assertEqual(laid(cut)[1:4], [(2, 24, 16, Fraction(5)), (10, 40, 10, Fraction(0)), (11, 50, 8, Fraction(17, 3))])

  def testTheNewShotTakesTheNextNumberBeforeAnyShotTheEditSplitsOff(self):
    for mode in ("place", "overwrite", "insert"):
      cut = checked(edits.placeShot(three(), "V2", 80 if mode == "place" else 40, 6,
        edits.newTake("a", "e", Fraction(0), False), Fraction(1), mode, "all"))
      placed = [found for found in cut.entries if found.activeTake.source == "e"]
      self.assertEqual([found.shot for found in placed], [10], mode)

  def testAnUnknownModeTrackOrRippleScopeIsRefused(self):
    place = lambda track, mode, ripple: edits.placeShot(three(), track, 80, 6, edits.newTake("a", "e", Fraction(0), False),
      Fraction(1), mode, ripple)
    self.assertEqual(refusal(lambda: place("V1", "replace", "track")),
      "mode is one of ['place', 'overwrite', 'insert'], got 'replace'")
    self.assertEqual(refusal(lambda: place("V9", "place", "track")), "the timeline has no track named V9; it has ['V1', 'V2']")
    self.assertEqual(refusal(lambda: place("V1", "place", "every")), "ripple is one of ['track', 'all'], got 'every'")

  def testAShotOfNoFramesOrBeforeFrameZeroIsRefused(self):
    place = lambda start, length: edits.placeShot(three(), "V1", start, length,
      edits.newTake("a", "e", Fraction(0), False), Fraction(1), "place", "track")
    for start, length in ((80, 0), (-3, 2)):
      self.assertEqual(refusal(lambda: place(start, length)), "value: Value error, shot 10 must start at frame 0 or "
        "later and last at least one frame")


class TrimTests(unittest.TestCase):
  def testTrimmingTheEndLeavesAGap(self):
    self.assertEqual(laid(checked(edits.trimShot(three(), 2, "end", -4, "trim", "track"))),
      [(1, 0, 24, Fraction(1)), (2, 24, 20, Fraction(5)), (3, 48, 24, Fraction(9))])

  def testTrimmingTheStartKeepsEveryRemainingFramesPicture(self):
    self.assertEqual(laid(checked(edits.trimShot(three(), 2, "start", 6, "trim", "track")))[1],
      (2, 30, 18, Fraction(21, 4)))

  def testLengtheningIntoANeighbourIsRefused(self):
    self.assertEqual(refusal(lambda: edits.trimShot(three(), 2, "end", 4, "trim", "track")), "value: Value error, on "
      "track V1 shot 3 starts at frame 48, before shot 2 ends at frame 52; a track's entries are in order and do not "
      "overlap")

  def testRippleTrimOfTheEndMovesWhatFollows(self):
    cut = checked(edits.trimShot(three(), 2, "end", -4, "ripple", "track"))
    self.assertEqual(laid(cut), [(1, 0, 24, Fraction(1)), (2, 24, 20, Fraction(5)), (3, 44, 24, Fraction(9))])
    self.assertEqual(laid(cut, "V2"), [(4, 36, 24, Fraction(2))])

  def testRippleTrimOfTheStartKeepsTheShotsFirstFrameAndMovesWhatFollows(self):
    cut = checked(edits.trimShot(three(), 2, "start", 6, "ripple", "all"))
    self.assertEqual(laid(cut), [(1, 0, 24, Fraction(1)), (2, 24, 18, Fraction(21, 4)), (3, 42, 24, Fraction(9))])
    self.assertEqual(laid(cut, "V2"), [(4, 30, 24, Fraction(2))])

  def testRollMovesTheCutAndNothingElse(self):
    later = checked(edits.trimShot(three(), 2, "end", 5, "roll", "track"))
    self.assertEqual(laid(later), [(1, 0, 24, Fraction(1)), (2, 24, 29, Fraction(5)), (3, 53, 19, Fraction(9) + Fraction(5, 24))])
    earlier = checked(edits.trimShot(three(), 2, "start", -5, "roll", "track"))
    self.assertEqual(laid(earlier), [(1, 0, 19, Fraction(1)), (2, 19, 29, Fraction(5) - Fraction(5, 24)), (3, 48, 24, Fraction(9))])

  def testRollWithoutATouchingNeighbourIsRefused(self):
    self.assertEqual(refusal(lambda: edits.trimShot(three(), 3, "end", 2, "roll", "track")),
      "shot 3 has no shot touching its end to roll against")

  def testTrimmingBeforeTheSourcesStartIsRefused(self):
    self.assertEqual(refusal(lambda: edits.trimShot(timeline(("V1", [entry(1, 40, 24, "a", "0.5")])), 1, "start", -24,
      "trim", "track")), "tracks.0.entries.0.takes.0: Value error, take a has a sourceIn before its source starts")

  def testATrimAtSpeedMovesTheSourceBySpeedTimesTheFrames(self):
    cut = checked(edits.trimShot(timeline(("V1", [entry(1, 0, 24, "a", "1", speed="2")])), 1, "start", 6, "trim", "track"))
    self.assertEqual(laid(cut), [(1, 6, 18, Fraction(3, 2))])


class SlipSlideMoveTests(unittest.TestCase):
  def testSlipMovesOnlyTheSourceRange(self):
    self.assertEqual(laid(checked(edits.slipShot(three(), 2, None, Fraction(-3, 2))))[1], (2, 24, 24, Fraction(7, 2)))

  def testSlipBeforeTheSourcesStartIsRefused(self):
    self.assertEqual(refusal(lambda: edits.slipShot(three(), 1, None, Fraction(-2))),
      "take a of shot 1 starts at 1 of its source; it cannot slip 2 earlier")

  def testSlideMovesTheShotAndBothNeighboursEdges(self):
    self.assertEqual(laid(checked(edits.slideShot(three(), 2, 6))), [(1, 0, 30, Fraction(1)), (2, 30, 24, Fraction(5)),
      (3, 54, 18, Fraction(37, 4))])

  def testSlideIntoAGapUsesTheGap(self):
    gapped = timeline(("V1", [entry(1, 0, 24, "a", "1"), entry(2, 30, 24, "b", "5"), entry(3, 54, 24, "c", "9")]))
    self.assertEqual(laid(checked(edits.slideShot(gapped, 2, -4))), [(1, 0, 24, Fraction(1)), (2, 26, 24, Fraction(5)),
      (3, 50, 28, Fraction(9) - Fraction(4, 24))])

  def testSlideFurtherThanTheGapIsRefused(self):
    gapped = timeline(("V1", [entry(1, 0, 24, "a", "1"), entry(2, 30, 24, "b", "5")]))
    self.assertEqual(refusal(lambda: edits.slideShot(gapped, 2, -8)), "value: Value error, on track V1 shot 2 starts "
      "at frame 22, before shot 1 ends at frame 24; a track's entries are in order and do not overlap")

  def testMoveToFreeFramesOnAnotherTrack(self):
    cut = checked(edits.moveShot(three(), 3, 0, "V2"))
    self.assertEqual((laid(cut), laid(cut, "V2")), ([(1, 0, 24, Fraction(1)), (2, 24, 24, Fraction(5))],
      [(3, 0, 24, Fraction(9)), (4, 36, 24, Fraction(2))]))

  def testMoveOntoTakenFramesIsRefused(self):
    self.assertEqual(refusal(lambda: edits.moveShot(three(), 3, 30, "V2")), "value: Value error, on track V2 shot 4 "
      "starts at frame 36, before shot 3 ends at frame 54; a track's entries are in order and do not overlap")


class RemoveSplitShiftTests(unittest.TestCase):
  def testRemovingLeavesTheFramesEmpty(self):
    self.assertEqual(laid(checked(edits.removeShot(three(), 2, False, "track"))), [(1, 0, 24, Fraction(1)),
      (3, 48, 24, Fraction(9))])

  def testRemovingAndClosingTheGapMovesWhatFollowsOnThatTrack(self):
    cut = checked(edits.removeShot(three(), 2, True, "track"))
    self.assertEqual((laid(cut), laid(cut, "V2")), ([(1, 0, 24, Fraction(1)), (3, 24, 24, Fraction(9))],
      [(4, 36, 24, Fraction(2))]))

  def testSplitGivesTheLaterHalfANewNumberAndTheSamePictures(self):
    cut = checked(edits.splitShot(three(), 2, 30))
    self.assertEqual(laid(cut), [(1, 0, 24, Fraction(1)), (2, 24, 6, Fraction(5)), (10, 30, 18, Fraction(21, 4)),
      (3, 48, 24, Fraction(9))])
    self.assertEqual(cut.nextShot, 11)

  def testSplitAtAnEdgeIsRefused(self):
    for frame in (24, 48, 10):
      self.assertEqual(refusal(lambda: edits.splitShot(three(), 2, frame)), "shot 2 runs from frame 24 to 47; it can "
        f"be split at a frame after its first, got {frame}")

  def testShiftMovesEveryShotStartingAtOrAfterAFrame(self):
    cut = checked(edits.shiftAfter(three(), 36, 12, None))
    self.assertEqual((laid(cut), laid(cut, "V2")), ([(1, 0, 24, Fraction(1)), (2, 24, 24, Fraction(5)),
      (3, 60, 24, Fraction(9))], [(4, 48, 24, Fraction(2))]))

  def testShiftEarlierIntoAShotIsRefused(self):
    self.assertEqual(refusal(lambda: edits.shiftAfter(three(), 48, -6, "V1")), "value: Value error, on track V1 shot 3 "
      "starts at frame 42, before shot 2 ends at frame 48; a track's entries are in order and do not overlap")


class TakeTests(unittest.TestCase):
  def withTakes(self):
    cut = edits.addTake(three(), 2, edits.newTake("b", "b2", Fraction(7, 4), False))
    return edits.addTake(cut, 2, edits.newTake("c", "b3", None, True))

  def testATakeIsAddedWithoutBecomingActive(self):
    _, found = checked(self.withTakes()).located(2)
    self.assertEqual(([(each.name, each.source, each.synced, each.sourceIn) for each in found.takes], found.active),
      ([("a", "b", False, Fraction(5)), ("b", "b2", False, Fraction(7, 4)), ("c", "b3", True, None)], "a"))

  def testSwappingTheActiveTakeMovesNothing(self):
    before = checked(self.withTakes())
    after = checked(edits.setActiveTake(self.withTakes(), 2, "b"))
    self.assertEqual(laid(after), [(1, 0, 24, Fraction(1)), (2, 24, 24, Fraction(7, 4)), (3, 48, 24, Fraction(9))])
    self.assertEqual(edits.changesBetween(before, after), {"added": [], "removed": [], "changed": [{"shot": 2,
      "active": {"before": "a", "after": "b"}, "source": {"before": "b", "after": "b2"}}]})

  def testEachAlternateKeepsItsOwnPictureWhenTheHeadIsTrimmed(self):
    _, found = checked(edits.trimShot(self.withTakes(), 2, "start", 12, "trim", "track")).located(2)
    self.assertEqual([each.sourceIn for each in found.takes], [Fraction(11, 2), Fraction(9, 4), None])

  def testARejectedTakeStaysOnTheShotWithItsNote(self):
    _, found = checked(edits.markTake(self.withTakes(), 2, "b", True, "hand morphs at the end")).located(2)
    self.assertEqual([(each.name, each.rejected, each.note) for each in found.takes],
      [("a", False, ""), ("b", True, "hand morphs at the end"), ("c", False, "")])

  def testTheActiveTakeCannotBeTheRejectedOne(self):
    self.assertEqual(refusal(lambda: edits.markTake(three(), 2, "a", True, "soft")),
      "tracks.0.entries.1: Value error, shot 2's active take a is marked rejected")

  def testASyncedTakeCannotSlipOrRunAtAnotherSpeed(self):
    self.assertEqual(refusal(lambda: edits.slipShot(edits.setActiveTake(self.withTakes(), 2, "c"), 2, None,
      Fraction(1))), "take c of shot 2 is synced: its place follows the song and cannot slip")
    fast = timeline(("V1", [entry(1, 0, 24, "a", "1", speed="2")]))
    self.assertEqual(refusal(lambda: edits.addTake(fast, 1, edits.newTake("b", "x", None, True))),
      "tracks.0.entries.0: Value error, shot 1 has a synced take, which plays at speed 1, and speed 2")

  def testAnUnknownTakeOrShotIsRefused(self):
    self.assertEqual(refusal(lambda: edits.setActiveTake(three(), 2, "z")), "shot 2 has no take named z; it has ['a']")
    self.assertEqual(refusal(lambda: edits.setActiveTake(three(), 99, "a")), "the timeline has no shot 99")


class SpeedTests(unittest.TestCase):
  def testASpeedFittedToASourceRangeShowsThatRangeOverTheShotsFrames(self):
    # 96 source frames at 24 a second into 60 frames: frame k shows source time 1/2 + k * 8/5 / 24.
    cut = timeline(("V1", []))
    self.assertEqual(edits.fittedSpeed(cut, 60, Fraction(1, 2), Fraction(9, 2)), Fraction(8, 5))
    self.assertEqual(edits.fittedSpeed(timeline(("V1", []), frameRate="30000/1001"), 30, Fraction(0), Fraction(1001, 2000)),
      Fraction(1, 2))

  def testASourceRangeThatDoesNotRunForwardIsRefused(self):
    for sourceOut in ("3", "2"):
      self.assertEqual(refusal(lambda: edits.fittedSpeed(three(), 24, Fraction(3), Fraction(sourceOut))),
        f"sourceOut is after sourceIn, got 3 to {sourceOut}")

  def testSettingASpeedKeepsTheSlotAndEachTakesFirstPicture(self):
    cut = edits.addTake(three(), 2, edits.newTake("b", "b2", Fraction(7, 4), False))
    _, found = checked(edits.setShotSpeed(cut, 2, Fraction(3, 2), None)).located(2)
    self.assertEqual((found.start, found.length, found.speed, [each.sourceIn for each in found.takes]),
      (24, 24, Fraction(3, 2), [Fraction(5), Fraction(7, 4)]))

  def testASpeedCanBeSetByTheSourceTimeTheShotStopsShortOf(self):
    _, found = checked(edits.setShotSpeed(three(), 2, None, Fraction(7))).located(2)
    self.assertEqual(found.speed, Fraction(2))

  def testASpeedIsGivenOnceAndIsAboveZero(self):
    self.assertEqual(refusal(lambda: edits.setShotSpeed(three(), 2, None, None)), "give exactly one of speed and sourceOut")
    self.assertEqual(refusal(lambda: edits.setShotSpeed(three(), 2, Fraction(2), Fraction(7))),
      "give exactly one of speed and sourceOut")
    for speed in ("0", "-1"):
      self.assertEqual(refusal(lambda: edits.setShotSpeed(three(), 2, Fraction(speed), None)),
        f"tracks.0.entries.1: Value error, shot 2 has speed {speed}; a speed is above 0")

  def testAShotWithASyncedTakeKeepsSpeedOne(self):
    synced = edits.addTake(three(), 2, edits.newTake("c", "b3", None, True))
    self.assertEqual(refusal(lambda: edits.setShotSpeed(synced, 2, Fraction(2), None)),
      "tracks.0.entries.1: Value error, shot 2 has a synced take, which plays at speed 1, and speed 2")
    active = edits.setActiveTake(edits.addTake(three(), 2, edits.newTake("c", "b3", None, True)), 2, "c")
    self.assertEqual(refusal(lambda: edits.setShotSpeed(active, 2, None, Fraction(7))),
      "the active take of shot 2 is synced, which plays at speed 1; it has no sourceIn to fit from")


class RemoveTakeTests(unittest.TestCase):
  def testAnAlternateIsTakenOffItsShot(self):
    cut = edits.addTake(three(), 2, edits.newTake("b", "b2", Fraction(7, 4), False))
    _, found = checked(edits.removeTake(cut, 2, "b")).located(2)
    self.assertEqual(([each.name for each in found.takes], found.active), (["a"], "a"))

  def testTheActiveTakeAndAnUnknownTakeAreRefused(self):
    self.assertEqual(refusal(lambda: edits.removeTake(three(), 2, "a")),
      "take a is the active take of shot 2; make another take active before removing it")
    self.assertEqual(refusal(lambda: edits.removeTake(three(), 2, "b")), "shot 2 has no take named b; it has ['a']")


class TrackTests(unittest.TestCase):
  def testATrackIsAddedAboveTheOthers(self):
    self.assertEqual([track.name for track in checked(edits.addTrack(three(), "titles")).tracks], ["V1", "V2", "titles"])

  def testATrackNameIsUsedOnce(self):
    self.assertEqual(refusal(lambda: edits.addTrack(three(), "V2")), "value: Value error, a track's name is "
      f"{NameTests.rule}, and each is used once, got ['V1', 'V2', 'V2']")

  def testOnlyAnEmptyTrackIsRemoved(self):
    self.assertEqual(refusal(lambda: edits.removeTrack(three(), "V2")), "track V2 still holds shots [4]")
    emptied = edits.removeShot(three(), 4, False, "track")
    self.assertEqual([track.name for track in checked(edits.removeTrack(emptied, "V2")).tracks], ["V1"])


class NameTests(unittest.TestCase):
  rule = ("letters, digits, dots, hyphens and underscores, starting with a letter or digit, not ending with a dot, and "
    "not a device name of Windows such as NUL")

  def testATrackNameWithALineEndOrAnotherAlphabetsDigitsIsRefused(self):
    for name in ("V1\n", "V\u0661", "V1.", "nul"):
      self.assertEqual(refusal(lambda: edits.addTrack(three(), name)), f"value: Value error, a track's name is "
        f"{self.rule}, and each is used once, got {['V1', 'V2', name]}")

  def testATakeNameWithALineEndIsRefused(self):
    self.assertEqual(refusal(lambda: edits.addTake(three(), 2, edits.newTake("b\n", "b2", Fraction(0), False))),
      f"value: Value error, a take's name is {self.rule}, got 'b\\n'")

  def testATimelineNameThatCouldNotBeAFileOfItsOwnIsRefused(self):
    for name in ("main\n", "main.", "../main", "con"):
      with self.assertRaises(ProjectError) as raised:
        timelinePath("C:\\video", name)
      self.assertEqual(str(raised.exception), f"a timeline's name is {self.rule}, got {name!r}")


class ChangeReportTests(unittest.TestCase):
  def testAnEditIsReportedByShotNumberWithOnlyWhatDiffers(self):
    before = three()
    after = checked(edits.trimShot(three(), 2, "end", 5, "roll", "track"))
    self.assertEqual(edits.changesBetween(before, after), {"added": [], "removed": [], "changed": [
      {"shot": 2, "length": {"before": 24, "after": 29}},
      {"shot": 3, "start": {"before": 48, "after": 53}, "length": {"before": 24, "after": 19},
        "takes": {"before": [{"name": "a", "source": "c", "synced": False, "sourceIn": "9", "rejected": False, "note": ""}],
        "after": [{"name": "a", "source": "c", "synced": False, "sourceIn": "221/24", "rejected": False, "note": ""}]}}]})

  def testASplitReportsTheNewShot(self):
    report = edits.changesBetween(three(), checked(edits.splitShot(three(), 2, 30)))
    self.assertEqual(([added["shot"] for added in report["added"]], report["removed"],
      [changed["shot"] for changed in report["changed"]]), ([10], [], [2]))

  def testARemovedShotIsReportedAsItWas(self):
    self.assertEqual(edits.changesBetween(three(), checked(edits.removeShot(three(), 4, False, "track"))), {"added": [],
      "removed": [{"shot": 4, "track": "V2", "start": 36, "length": 24, "speed": "1", "active": "a", "source": "d",
      "takes": [{"name": "a", "source": "d", "synced": False, "sourceIn": "2", "rejected": False, "note": ""}],
      **describedPlain}], "changed": []})

  def testAChangeOfTracksOrOfTheSongsStartIsReported(self):
    self.assertEqual(edits.changesBetween(three(), checked(edits.addTrack(three(), "V3"))), {"added": [], "removed": [],
      "changed": [], "tracks": {"before": [describedTrack("V1"), describedTrack("V2")],
      "after": [describedTrack("V1"), describedTrack("V2"), describedTrack("V3")]}})
    self.assertEqual(edits.changesBetween(three(), checked(edits.setSongStart(three(), -48))), {"added": [], "removed": [],
      "changed": [], "songStart": {"before": 0, "after": -48}})

  def testAMoveToAnotherTrackIsReportedAsAChangeOfTrackAndStart(self):
    self.assertEqual(edits.changesBetween(three(), checked(edits.moveShot(three(), 3, 0, "V2")))["changed"],
      [{"shot": 3, "track": {"before": "V1", "after": "V2"}, "start": {"before": 48, "after": 0}}])


class TouchedShotTests(unittest.TestCase):
  def withSyncedTakes(self):
    cut = edits.addTake(three(), 2, edits.newTake("c", "b3", None, True))
    return checked(edits.placeShot(cut, "V2", 80, 12, edits.newTake("a", "e", None, True), Fraction(1), "place", "track"))

  def testTheShotsAnEditAddedOrChangedAreTouched(self):
    self.assertEqual(edits.touchedShots(three(), checked(edits.trimShot(three(), 2, "end", 5, "roll", "track"))), [2, 3])
    self.assertEqual(edits.touchedShots(three(), checked(edits.splitShot(three(), 2, 30))), [2, 10])
    self.assertEqual(edits.touchedShots(three(), checked(edits.removeShot(three(), 2, False, "track"))), [])

  def testMovingTheSongTouchesEveryShotWithASyncedTakeAndNoOther(self):
    before = self.withSyncedTakes()
    self.assertEqual(edits.touchedShots(before, checked(edits.setSongStart(self.withSyncedTakes(), 12))), [2, 10])


if __name__ == "__main__":
  unittest.main()
