import unittest
from fractions import Fraction

from pydantic import ValidationError

from plainLayers import describedPlain, describedTrack, plainMix, plainShot, plainTrack
from videoEdit import keyframes, shotTime
from videoEdit import timelineEdits as edits
from videoEdit.projectFiles import ProjectError, problemsOf
from videoEdit.timelineModel import Timeline, shotValues, timelinePath


def take(source, sourceIn="0", name="a", synced=False):
  return {"name": name, "source": source, "timeline": None, "title": None, "fill": None, "synced": synced, "sourceIn": None if synced else sourceIn,
    "rejected": False, "note": ""}


def entry(shot, start, length, source="walk", sourceIn="0", speed="1"):
  return {"shot": shot, "start": start, "length": length, "speed": speed, "takes": [take(source, sourceIn)],
    "active": "a", **plainShot}


def timeline(*tracks, nextShot=10, frameRate="24"):
  return Timeline.model_validate({"frameRate": frameRate, "width": 192, "height": 108, "songStart": 0,
    "nextShot": nextShot, "tracks": [{"name": name, **plainTrack, "entries": list(entries)}
    for name, entries in tracks], **plainMix})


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
        edits.newTake("a", "e", Fraction(0), False), Fraction(1), mode, "all" if mode == "insert" else "track"))
      placed = [found for found in cut.entries if found.activeTake.source == "e"]
      self.assertEqual([found.shot for found in placed], [10], mode)

  def testAnUnknownModeTrackOrRippleScopeIsRefused(self):
    place = lambda track, mode, ripple: edits.placeShot(three(), track, 80, 6, edits.newTake("a", "e", Fraction(0), False),
      Fraction(1), mode, ripple)
    self.assertEqual(refusal(lambda: place("V1", "replace", "track")),
      "mode is one of ['place', 'overwrite', 'insert'], got 'replace'")
    self.assertEqual(refusal(lambda: place("V9", "place", "track")), "the timeline has no track named V9; it has ['V1', 'V2']")
    self.assertEqual(refusal(lambda: place("V1", "place", "every")), "ripple is one of ['track', 'all'], got 'every'")

  def testARippleOverAllTracksIsRefusedByAnEditThatMovesNoOtherShot(self):
    unmoving = "this edit moves no other shot, so it takes no ripple, got 'all'"
    for action in (lambda: edits.placeShot(three(), "V1", 80, 6, edits.newTake("a", "e", Fraction(0), False), Fraction(1),
        "place", "all"), lambda: edits.removeShot(three(), 2, False, "all"),
        lambda: edits.trimShot(three(), 2, "end", -4, "trim", "all"), lambda: edits.trimShot(three(), 2, "end", -4, "roll", "all")):
      self.assertIn(unmoving, refusal(action))

  def testAShotOfNoFramesOrBeforeFrameZeroIsRefused(self):
    place = lambda start, length: edits.placeShot(three(), "V1", start, length,
      edits.newTake("a", "e", Fraction(0), False), Fraction(1), "place", "track")
    for start, length in ((80, 0), (-3, 2), (20735990, 11)):
      self.assertEqual(refusal(lambda: place(start, length)), "value: Value error, shot 10 must start at frame 0 or "
        "later, last at least one frame and end by frame 20736000, the most a timeline runs for; it starts at "
        f"{start} and lasts {length}")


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

  def testAHeadTrimmedEarlierThanItsSourceInAllowsLeavesASourceInBelowZeroForTheProjectsCheckOfTheSource(self):
    # Whether a source holds a time before 0 is its own to say: a clip holds none, a still its one frame at every time.
    cut = checked(edits.trimShot(timeline(("V1", [entry(1, 40, 24, "a", "0.5")])), 1, "start", -24, "trim", "track"))
    self.assertEqual(laid(cut), [(1, 16, 48, Fraction(-1, 2))])

  def testATrimAtSpeedMovesTheSourceBySpeedTimesTheFrames(self):
    cut = checked(edits.trimShot(timeline(("V1", [entry(1, 0, 24, "a", "1", speed="2")])), 1, "start", 6, "trim", "track"))
    self.assertEqual(laid(cut), [(1, 6, 18, Fraction(3, 2))])


class SlipSlideMoveTests(unittest.TestCase):
  def testSlipMovesOnlyTheSourceRange(self):
    self.assertEqual(laid(checked(edits.slipShot(three(), 2, None, Fraction(-3, 2))))[1], (2, 24, 24, Fraction(7, 2)))

  def testASlipEarlierThanTheSourceInAllowsLeavesASourceInBelowZeroForTheProjectsCheckOfTheSource(self):
    self.assertEqual(laid(checked(edits.slipShot(three(), 1, None, Fraction(-2))))[0], (1, 0, 24, Fraction(-1)))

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

  def testASourceRangeThatRunsBackwardsIsFittedAtASpeedBelowZeroAndOneOfNoLengthIsRefused(self):
    # From second 3 back to, not including, second 2 in 24 frames at 24 a second: frame k shows 3 - k / 24.
    self.assertEqual(edits.fittedSpeed(three(), 24, Fraction(3), Fraction(2)), Fraction(-1))
    self.assertEqual(refusal(lambda: edits.fittedSpeed(three(), 24, Fraction(3), Fraction(3))),
      "sourceOut is another time than sourceIn, got 3 for both; a shot that holds one picture has the speed 0")

  def testSettingASpeedKeepsTheSlotAndEachTakesFirstPicture(self):
    cut = edits.addTake(three(), 2, edits.newTake("b", "b2", Fraction(7, 4), False))
    _, found = checked(edits.setShotSpeed(cut, 2, Fraction(3, 2), None)).located(2)
    self.assertEqual((found.start, found.length, found.speed, [each.sourceIn for each in found.takes]),
      (24, 24, Fraction(3, 2), [Fraction(5), Fraction(7, 4)]))

  def testASpeedCanBeSetByTheSourceTimeTheShotStopsShortOf(self):
    _, found = checked(edits.setShotSpeed(three(), 2, None, Fraction(7))).located(2)
    self.assertEqual(found.speed, Fraction(2))

  def testASpeedIsGivenOnceAndMayHoldOrRunBackwards(self):
    self.assertEqual(refusal(lambda: edits.setShotSpeed(three(), 2, None, None)), "give exactly one of speed and sourceOut")
    self.assertEqual(refusal(lambda: edits.setShotSpeed(three(), 2, Fraction(2), Fraction(7))),
      "give exactly one of speed and sourceOut")
    for speed in ("0", "-1"):
      self.assertEqual(checked(edits.setShotSpeed(three(), 2, Fraction(speed), None)).located(2)[1].speed, Fraction(speed))

  def testSettingASpeedTakesItsKeyframesAway(self):
    ramped = edits.setKeyframe(three(), 2, None, "speed", 4, Fraction(3), "linear", None)
    self.assertEqual([(key.frame, key.value) for key in ramped.located(2)[1].speed], [(4, 3)])
    self.assertEqual(checked(edits.setShotSpeed(ramped, 2, Fraction(1, 2), None)).located(2)[1].speed, Fraction(1, 2))

  def testAShotWithASyncedTakeKeepsSpeedOne(self):
    synced = edits.addTake(three(), 2, edits.newTake("c", "b3", None, True))
    self.assertEqual(refusal(lambda: edits.setShotSpeed(synced, 2, Fraction(2), None)),
      "tracks.0.entries.1: Value error, shot 2 has a synced take, which plays at speed 1, and speed 2")
    active = edits.setActiveTake(edits.addTake(three(), 2, edits.newTake("c", "b3", None, True)), 2, "c")
    self.assertEqual(refusal(lambda: edits.setShotSpeed(active, 2, None, Fraction(7))),
      "the active take of shot 2 is synced, which plays at speed 1; it has no sourceIn to fit from")


def ramp(*keys):
  return [{"frame": frame, "value": value, "interpolation": interpolation, "bezier": None}
    for frame, value, interpolation in keys]


def times(cut, shot, first=0, end=None):
  """The source time the active take of a shot shows on each of its frames first to end - 1."""
  _, found = cut.located(shot)
  return [found.activeTake.sourceIn + offset for offset in shotTime.offsets(found.speed, first,
    found.length if end is None else end, cut.frameRate)]


class TimeTests(unittest.TestCase):
  def ramped(self):
    """Shot 1 over frames 10 to 21, from second 2: its speed goes from 1 on its frame 2 to 3 on its frame 6, holds
    there for two frames, and is -2 from its frame 8 on."""
    return timeline(("V1", [{**entry(1, 10, 12, "a", "2"), "speed": ramp((2, "1", "linear"), (6, "3", "hold"),
      (8, "-2", "linear"))}, entry(2, 22, 6, "b", "1")]))

  def testAFramesSourceTimeIsTheInPlusTheSumOfTheSpeedsOfTheFramesBeforeItOverTheFrameRate(self):
    # The speeds on frames 0 to 11 are 1, 1, 1, 1.5, 2, 2.5, 3, 3, -2, -2, -2, -2.
    speeds = [1, 1, 1, Fraction(3, 2), 2, Fraction(5, 2), 3, 3, -2, -2, -2, -2]
    self.assertEqual(times(self.ramped(), 1), [2 + Fraction(sum(speeds[:frame]), 24) for frame in range(12)])
    self.assertEqual(times(self.ramped(), 1)[7:], [Fraction(60, 24), Fraction(63, 24), Fraction(61, 24), Fraction(59, 24),
      Fraction(57, 24)])
    # Before the shot's first frame the same step holds: each frame lies its own speed before the next.
    self.assertEqual(times(self.ramped(), 1, -3, 1), [2 - Fraction(3, 24), 2 - Fraction(2, 24), 2 - Fraction(1, 24), 2])
    self.assertEqual(shotTime.offsets(Fraction(-3, 2), -2, 3, Fraction(30)), [Fraction(1, 10), Fraction(1, 20), 0,
      Fraction(-1, 20), Fraction(-1, 10)])

  def testWhereTimesTurnRoundIsFoundAndStandingStillTurnsNothing(self):
    self.assertEqual(shotTime.turns([0, 1, 2, 2, 1, 0, 0, 1, 1, 0]), [4, 7, 9])
    self.assertEqual(shotTime.turns([5, 5, 5, 4, 4, 3]), [])
    self.assertEqual([shotTime.direction(run) for run in ([0, 1, 1, 2], [3, 3, 2], [4, 4], [7])], [1, -1, 1, 1])
    self.assertEqual(shotTime.turns(times(self.ramped(), 1)), [9])

  def testATrimARollAndASplitOfARampedShotKeepEveryFramesSourceTime(self):
    before = times(self.ramped(), 1)
    trimmed = checked(edits.trimShot(self.ramped(), 1, "start", 5, "trim", "track"))
    self.assertEqual((laid(trimmed)[0][:3], times(trimmed, 1)), ((1, 15, 7), before[5:]))
    self.assertEqual([key.frame for key in trimmed.located(1)[1].speed], [-3, 1, 3])
    earlier = checked(edits.trimShot(trimmed, 1, "start", -4, "trim", "track"))
    self.assertEqual(times(earlier, 1), before[1:])
    rolled = checked(edits.trimShot(self.ramped(), 2, "start", -3, "roll", "track"))
    self.assertEqual((times(rolled, 1), times(rolled, 2)[3]), (before[:9], Fraction(1)))
    split = checked(edits.splitShot(self.ramped(), 1, 17))
    self.assertEqual((times(split, 1), times(split, 10)), (before[:7], before[7:]))

  def testAReversedShotShowsTheSameTimesInTheOppositeOrder(self):
    cut = timeline(("V1", [{**entry(1, 0, 24, "a", "1", speed="3/2"), "takes": [take("a", "1"), take("b", "4", "b")]}]))
    forwards = times(cut, 1)
    turned = checked(edits.reverseShot(cut, 1))
    _, found = turned.located(1)
    self.assertEqual((found.speed, [each.sourceIn for each in found.takes], times(turned, 1)),
      (Fraction(-3, 2), [1 + Fraction(23 * 3, 48), 4 + Fraction(23 * 3, 48)], forwards[::-1]))
    self.assertEqual(times(checked(edits.reverseShot(turned, 1)), 1), forwards)

  def testAShotWithAKeyframedSpeedOrASyncedTakeIsNotTurnedRound(self):
    self.assertEqual(refusal(lambda: edits.reverseShot(self.ramped(), 1)), "shot 1's speed is keyframed; a speed that "
      "changes is turned round by its keyframes, each speed with the other sign")
    synced = edits.addTake(three(), 2, edits.newTake("c", "b3", None, True))
    self.assertEqual(refusal(lambda: edits.reverseShot(synced, 2)),
      "shot 2 has a synced take, which follows the song at speed 1 and cannot play backwards")

  def testAFreezeHoldsWhatAFrameShowedAndTheShotGoesOnFromIt(self):
    # Shot 1 runs from frame 10; its frame 17 (its own frame 7) is held for 5 frames, and what followed moves later.
    cut = self.ramped()
    cut = edits.setKeyframe(edits.setKeyframe(cut, 1, None, "opacity", 5, Fraction(1), "linear", None), 1, None, "opacity",
      9, Fraction(0), "linear", None)
    before = times(cut, 1)
    frozen = checked(edits.freezeFrame(cut, 1, 17, 5, "track"))
    self.assertEqual([(found.shot, found.start, found.length) for found in frozen.track("V1").entries],
      [(1, 10, 7), (10, 17, 5), (11, 22, 5), (2, 27, 6)])
    held = frozen.located(10)[1]
    self.assertEqual((held.speed, held.activeTake.sourceIn, held.opacity, times(frozen, 10)),
      (0, before[7], Fraction(1, 2), [before[7]] * 5))
    self.assertEqual((times(frozen, 1), times(frozen, 11)), (before[:7], before[7:]))

  def testAFreezeOfAShotsFirstFrameSplitsNothingAndOneOnAllTracksMovesThemAll(self):
    frozen = checked(edits.freezeFrame(three(), 2, 24, 6, "track"))
    self.assertEqual((laid(frozen), laid(frozen, "V2")), ([(1, 0, 24, Fraction(1)), (10, 24, 6, Fraction(5)),
      (2, 30, 24, Fraction(5)), (3, 54, 24, Fraction(9))], [(4, 36, 24, Fraction(2))]))
    # On all tracks the shot of V2 that lies across the frame is split there too, after the frozen shot's own split.
    frozen = checked(edits.freezeFrame(three(), 2, 40, 6, "all"))
    self.assertEqual((laid(frozen), laid(frozen, "V2")), ([(1, 0, 24, Fraction(1)), (2, 24, 16, Fraction(5)),
      (10, 40, 6, Fraction(17, 3)), (11, 46, 8, Fraction(17, 3)), (3, 54, 24, Fraction(9))],
      [(4, 36, 4, Fraction(2)), (12, 46, 20, Fraction(13, 6))]))
    self.assertEqual(frozen.located(10)[1].speed, 0)

  def testAFreezeNeedsAFrameOfTheShotAndAShotThatCanBeHeld(self):
    for frame, frames in ((23, 4), (48, 4), (30, 0)):
      self.assertEqual(refusal(lambda: edits.freezeFrame(three(), 2, frame, frames, "track")), "shot 2 runs from frame "
        f"24 to 47; a freeze holds one of those frames for 1 frame or more, got frame {frame} for {frames}")
    synced = edits.addTake(three(), 2, edits.newTake("c", "b3", None, True))
    self.assertEqual(refusal(lambda: edits.freezeFrame(synced, 2, 30, 4, "track")),
      "shot 2 has a synced take, which follows the song at speed 1 and cannot be held")
    generated = edits.setInBetweens(three(), 2, "motion")
    self.assertEqual(refusal(lambda: edits.freezeFrame(generated, 2, 30, 4, "track")), "shot 2 shows generated pictures "
      "between its source frames (inBetweens motion), and a held frame is a source frame; set its inBetweens to none first")

  def testInBetweensIsOneOfItsKinds(self):
    self.assertEqual([checked(edits.setInBetweens(three(), 2, kind)).located(2)[1].inBetweens
      for kind in ("blend", "motion", "none")], ["blend", "motion", "none"])
    self.assertEqual(refusal(lambda: edits.setInBetweens(three(), 2, "smooth")), "tracks.0.entries.1: Value error, shot "
      "2's inBetweens is one of ['none', 'blend', 'motion'], got 'smooth'")

  def testASyncedTakeGoesWithNoSpeedButOneOnEveryFrame(self):
    synced = lambda: edits.setKeyframe(edits.addTake(three(), 2, edits.newTake("c", "b3", None, True)), 2, None, "speed",
      0, Fraction(1), "linear", None)
    self.assertEqual([key.value for key in checked(synced()).located(2)[1].speed], [1])
    self.assertEqual(refusal(lambda: edits.setKeyframe(synced(), 2, None, "speed", 9, Fraction(2), "linear", None)),
      "tracks.0.entries.1: Value error, shot 2 has a synced take, which plays at speed 1, and speed 1 to 2")


def joined(cut=None, shot=2, kind="crossfade", frames=6, place="centred", **more):
  """three() with shot 2 coming in from shot 1 by a transition."""
  return edits.setTransition(three() if cut is None else cut, shot, kind, frames, place, more.get("easing", "linear"),
    more.get("softness"), more.get("pattern"), more.get("outgoingHandle"), more.get("incomingHandle"))


def across(cut, shot=2):
  """A shot's transition as (the shot it comes from, frames before the cut, frames after it, the handles)."""
  found = cut.located(shot)[1].transition
  return None if found is None else (found.fromShot, found.before, found.after, found.outgoingHandle, found.incomingHandle)


parted = lambda shot, fromShot, frame: (f"value: Value error, shot {shot} comes in by a transition from shot {fromShot}, "
  f"which does not end on its track where shot {shot} starts, at frame {frame}; a transition lies between two shots "
  "that touch, and an edit that parts them or puts another shot between them is refused: take the transition off first "
  "(setTransition with the kind cut)")


def keys(*placed):
  return [{"frame": frame, "value": value, "interpolation": interpolation, "bezier": bezier}
    for frame, value, interpolation, bezier in placed]


def animated(shot, start, length, source, sourceIn, shift):
  """A shot whose every keyframed value moves, each by another interpolation, with keyframes inside and outside its
  frames; shift tells one shot's values from another's."""
  move = {"positionX": keys((-4, f"{shift}", "linear", None), (30, f"{shift + 40}", "linear", None)),
    "positionY": keys((2, "-7.5", "easeInOut", None), (11, f"{shift}/3", "hold", None), (15, "9", "linear", None)),
    "scale": keys((0, "1", "easeIn", None), (20, f"{2 + shift}", "linear", None)),
    "rotation": keys((3, "0", "bezier", ["0.25", "0", "0.75", "1"]), (17, f"{90 + shift}", "linear", None)),
    "anchorX": keys((5, "12", "easeOut", None), (9, "-3", "linear", None)), "anchorY": f"{shift}",
    "cropLeft": keys((0, "0", "linear", None), (40, "20", "linear", None)), "cropTop": "1.5",
    "cropRight": keys((6, "4", "hold", None), (7, "0", "linear", None)), "cropBottom": "0"}
  return {**entry(shot, start, length, source, sourceIn), "speed": keys((0, "1", "linear", None), (8, "2", "hold", None),
    (14, "1/2", "easeOut", None), (26, "3/2", "linear", None)), "opacity": keys((1, "0.25", "easeIn", None),
    (12, "1", "linear", None), (19, f"{shift}/10", "linear", None)), "transform": move}


def shownOn(cut, shot, first, end):
  """What a shot shows on the timeline's frames first to end - 1, its own or not: per frame its source, the source
  time, and every keyframed value, by the shot's keyframes as they stand."""
  _, found = cut.located(shot)
  offsets = shotTime.offsets(found.speed, first - found.start, end - found.start, cut.frameRate)
  curves = {name: keyframes.valuesOver(found.value(name), first - found.start, end - found.start)
    for name in shotValues}
  return [(found.activeTake.source, found.activeTake.sourceIn + offsets[place],
    {name: curve[place] for name, curve in curves.items()}) for place in range(end - first)]


def shown(cut, track="V1"):
  """{frame of the timeline: what the shot there shows on it} for a track."""
  return {found.start + place: content for found in cut.track(track).entries
    for place, content in enumerate(shownOn(cut, found.shot, found.start, found.end))}


class AnimatedThroughEditsTests(unittest.TestCase):
  """Every edit that moves a shot's first frame, or a shot, keeps on each frame the shot keeps its source time and
  every one of its keyframed values, and a frame a shot gains shows what its speed and keyframes go on to."""

  def cut(self):
    """Shots 1, 2 and 3 back to back from frame 10, twenty frames each, and shot 4 after a gap."""
    return timeline(("V1", [animated(1, 10, 20, "a", "2", 1), animated(2, 30, 20, "b", "5", 2),
      animated(3, 50, 20, "c", "7", 3), animated(4, 80, 10, "d", "1", 4)]))

  def testEveryValueOfTheFixtureMovesOverItsShot(self):
    first = shownOn(self.cut(), 1, 10, 30)
    for name in ("speed", "opacity", "positionX", "positionY", "scale", "rotation", "anchorX", "cropLeft", "cropRight"):
      self.assertGreater(len({content[2][name] for content in first}), 1, name)
    self.assertEqual(len({content[1] for content in first}), 20)

  def testARippleOfAStartLaterShowsOnEveryFrameWhatLayThatManyFramesLater(self):
    before = shown(self.cut())
    after = shown(checked(edits.trimShot(self.cut(), 2, "start", 6, "ripple", "track")))
    self.assertEqual(after, {**{frame: before[frame] for frame in range(10, 30)},
      **{frame: before[frame + 6] for frame in range(30, 64)}, **{frame: before[frame + 6] for frame in range(74, 84)}})

  def testARippleOfAStartEarlierPutsBeforeTheShotWhatItsSpeedAndKeyframesLeadUpFrom(self):
    cut = self.cut()
    before = shown(cut)
    after = shown(checked(edits.trimShot(self.cut(), 2, "start", -5, "ripple", "track")))
    lead = shownOn(cut, 2, 25, 30)
    self.assertEqual(after, {**{frame: before[frame] for frame in range(10, 30)},
      **{30 + place: content for place, content in enumerate(lead)},
      **{frame + 5: before[frame] for frame in range(30, 70)}, **{frame + 5: before[frame] for frame in range(80, 90)}})
    self.assertLess(lead[0][1], before[30][1])

  def testARollOfACutLeavesEveryFrameItsPictureButThoseThatChangeShots(self):
    cut = self.cut()
    before = shown(cut)
    later = shown(checked(edits.trimShot(self.cut(), 2, "start", 4, "roll", "track")))
    self.assertEqual(later, {**before, **{30 + place: content for place, content in enumerate(shownOn(cut, 1, 30, 34))}})
    earlier = shown(checked(edits.trimShot(self.cut(), 2, "start", -4, "roll", "track")))
    self.assertEqual(earlier, {**before, **{26 + place: content for place, content in enumerate(shownOn(cut, 2, 26, 30))}})
    byTheEnd = shown(checked(edits.trimShot(self.cut(), 2, "end", -3, "roll", "track")))
    self.assertEqual(byTheEnd, {**before, **{47 + place: content for place, content in enumerate(shownOn(cut, 3, 47, 50))}})

  def testASlideMovesAShotWithAllItShowsAndItsNeighboursGiveAndTakeFrames(self):
    cut = self.cut()
    before = shown(cut)
    slid = shown(checked(edits.slideShot(self.cut(), 2, 5)))
    self.assertEqual(slid, {**before, **{30 + place: content for place, content in enumerate(shownOn(cut, 1, 30, 35))},
      **{frame + 5: before[frame] for frame in range(30, 50)}})
    back = shown(checked(edits.slideShot(self.cut(), 2, -7)))
    self.assertEqual(back, {**before, **{frame - 7: before[frame] for frame in range(30, 50)},
      **{43 + place: content for place, content in enumerate(shownOn(cut, 3, 43, 50))}})
    # A slide into a gap: the shot after the gap is untouched, and the shot before grows.
    last = shown(checked(edits.slideShot(self.cut(), 3, 6)))
    self.assertEqual(last, {**{frame: content for frame, content in before.items() if not 50 <= frame < 70},
      **{50 + place: content for place, content in enumerate(shownOn(cut, 2, 50, 56))},
      **{frame + 6: before[frame] for frame in range(50, 70)}})

  def testAnOverwriteLeavesEveryFrameAroundItItsPicture(self):
    before = shown(self.cut())
    placed = lambda start, length: shown(checked(edits.placeShot(self.cut(), "V1", start, length,
      edits.newTake("a", "e", Fraction(3), False), Fraction(1), "overwrite", "track")))
    plain = lambda start, length: {start + place: ("e", 3 + Fraction(place, 24), {name: Fraction(1 if name in ("speed",
      "opacity", "scale") else 0) for name in shotValues}) for place in range(length)}
    # Inside one shot, which is split around it; across a cut; and over a whole shot and into its neighbours.
    for start, length in ((36, 6), (26, 9), (28, 25)):
      self.assertEqual(placed(start, length), {**before, **plain(start, length)}, (start, length))

  def testAnInsertMovesEverythingFromItsFrameOnWithAllItShows(self):
    before = shown(self.cut())
    inserted = shown(checked(edits.placeShot(self.cut(), "V1", 37, 8, edits.newTake("a", "e", Fraction(3), False),
      Fraction(1), "insert", "track")))
    self.assertEqual(inserted, {**{frame: content for frame, content in before.items() if frame < 37},
      **{37 + place: ("e", 3 + Fraction(place, 24), {name: Fraction(1 if name in ("speed", "opacity", "scale") else 0)
        for name in shotValues}) for place in range(8)},
      **{frame + 8: content for frame, content in before.items() if frame >= 37}})

  def testASplitATrimAndAFreezeKeepEveryFrameTheyKeep(self):
    cut = self.cut()
    before = shown(cut)
    self.assertEqual(shown(checked(edits.splitShot(self.cut(), 2, 41))), before)
    trimmed = shown(checked(edits.trimShot(self.cut(), 2, "start", 7, "trim", "track")))
    self.assertEqual(trimmed, {frame: content for frame, content in before.items() if not 30 <= frame < 37})
    frozen = checked(edits.freezeFrame(self.cut(), 2, 38, 4, "track"))
    held = before[38]
    self.assertEqual(shown(frozen), {**{frame: content for frame, content in before.items() if frame < 38},
      **{38 + place: (held[0], held[1], {**held[2], "speed": Fraction(0)}) for place in range(4)},
      **{frame + 4: content for frame, content in before.items() if frame >= 38}})


class TransitionTests(unittest.TestCase):
  def testATransitionLiesAboutTheCutByItsPlaceAndTakesItsSourceHandlesWhereItNeedsThem(self):
    self.assertEqual([across(checked(joined(frames=frames, place=place))) for frames, place in ((6, "centred"), (5, "centred"),
      (4, "endsAtCut"), (4, "startsAtCut"))], [(1, 3, 3, "source", "source"), (1, 2, 3, "source", "source"),
      (1, 4, 0, None, "source"), (1, 0, 4, "source", None)])
    held = checked(joined(outgoingHandle="hold", kind="wipeUp", softness=Fraction(1, 4), easing="easeOut"))
    self.assertEqual((across(held), held.located(2)[1].transition.model_dump(mode="json")), ((1, 3, 3, "hold", "source"),
      {"fromShot": 1, "kind": "wipeUp", "frames": 6, "place": "centred", "easing": "easeOut", "softness": "0.25",
      "pattern": None, "outgoingHandle": "hold", "incomingHandle": "source"}))
    self.assertEqual(checked(joined(kind="wipeDown")).located(2)[1].transition.softness, 0)
    self.assertEqual([held.reach(held.located(shot)[1]) for shot in (1, 2, 3)],
      [(0, 3, False, True), (3, 0, False, False), (0, 0, False, False)])

  def testATransitionNeedsTwoShotsThatTouchAndPartsThatAgree(self):
    self.assertEqual(refusal(lambda: joined(shot=4)), "no shot of track V2 ends where shot 4 starts, at frame 36; a "
      "transition lies between two shots that touch")
    self.assertEqual(refusal(lambda: joined(shot=1)), "no shot of track V1 ends where shot 1 starts, at frame 0; a "
      "transition lies between two shots that touch")
    kinds = ("['crossfade', 'dipToBlack', 'dipToWhite', 'wipeRight', 'wipeLeft', 'wipeDown', 'wipeUp', 'lumaWipe'], its "
      "place one of ['centred', 'endsAtCut', 'startsAtCut'] and its easing one of ['linear', 'easeIn', 'easeOut', 'easeInOut']")
    for more, problem in (({"kind": "dissolve"}, f"a transition's kind is one of {kinds}, got 'dissolve', 'centred' and 'linear'"),
        ({"easing": "hold"}, f"a transition's kind is one of {kinds}, got 'crossfade', 'centred' and 'hold'"),
        ({"frames": 0}, "a transition lasts at least one frame and at most 20736000, got 0"),
        ({"softness": Fraction(1, 2)}, "a wipe has a softness from 0 to 1 and no other transition has one; this crossfade "
          "has 0.5"),
        ({"kind": "wipeLeft", "softness": Fraction(3, 2)}, "a wipe has a softness from 0 to 1 and no other transition has "
          "one; this wipeLeft has 1.5"),
        ({"kind": "lumaWipe"}, "a lumaWipe names the logged still that is its pattern, as the library names it, and no "
          "other transition names one; this lumaWipe has None"),
        ({"pattern": "clouds"}, "a lumaWipe names the logged still that is its pattern, as the library names it, and no "
          "other transition names one; this crossfade has 'clouds'"),
        ({"place": "endsAtCut", "outgoingHandle": "hold"}, "a transition's outgoingHandle is one of ['source', 'hold'] "
          "where the transition shows the outgoing shot beyond its own frames and null where it does not; this one shows "
          "0 such frames and has 'hold'"),
        ({"incomingHandle": "freeze"}, "a transition's incomingHandle is one of ['source', 'hold'] where the transition "
          "shows the incoming shot beyond its own frames and null where it does not; this one shows 3 such frames and "
          "has 'freeze'")):
      self.assertEqual(refusal(lambda: joined(**more)).split("Value error, ")[-1], problem)
    self.assertEqual(refusal(lambda: joined(place="middle")),
      "a transition's place is one of ['centred', 'endsAtCut', 'startsAtCut'], got 'middle'")

  def testATransitionsFramesLieInsideItsShotsAndTwoTransitionsShareNone(self):
    self.assertEqual(refusal(lambda: joined(frames=50)), "value: Value error, shot 1 is 24 frames long, and the transition "
      "out of it to shot 2 lies on 25 of them; a transition's frames lie inside its two shots, and two transitions share "
      "none")
    self.assertEqual(refusal(lambda: joined(frames=25, place="startsAtCut")), "value: Value error, shot 2 is 24 frames "
      "long, and the transition into it from shot 1 lies on 25 of them; a transition's frames lie inside its two shots, "
      "and two transitions share none")
    self.assertEqual(refusal(lambda: joined(joined(frames=20), shot=3, frames=30)), "value: Value error, shot 2 is 24 "
      "frames long, and the transition into it from shot 1 lies on 10 of them and the transition out of it to shot 3 lies "
      "on 15 of them; a transition's frames lie inside its two shots, and two transitions share none")
    self.assertEqual(across(checked(joined(joined(frames=20), shot=3, frames=28)), 3), (2, 14, 14, "source", "source"))

  def testARollASlideAndARippleCarryATransitionWithItsCut(self):
    both = lambda: joined(joined(), shot=3, kind="dipToBlack", frames=4)
    rolled = checked(edits.trimShot(both(), 2, "start", 4, "roll", "track"))
    self.assertEqual((laid(rolled)[:2], across(rolled), across(rolled, 3)), ([(1, 0, 28, Fraction(1)),
      (2, 28, 20, Fraction(31, 6))], (1, 3, 3, "source", "source"), (2, 2, 2, "source", "source")))
    slid = checked(edits.slideShot(both(), 2, -5))
    self.assertEqual(([found[:3] for found in laid(slid)], across(slid), across(slid, 3)),
      ([(1, 0, 19), (2, 19, 24), (3, 43, 29)], (1, 3, 3, "source", "source"), (2, 2, 2, "source", "source")))
    rippled = checked(edits.trimShot(both(), 1, "end", -6, "ripple", "track"))
    self.assertEqual(([found[:3] for found in laid(rippled)], across(rippled)), ([(1, 0, 18), (2, 18, 24), (3, 42, 24)],
      (1, 3, 3, "source", "source")))
    head = checked(edits.trimShot(both(), 2, "start", 6, "ripple", "track"))
    self.assertEqual(([found[:3] for found in laid(head)], across(head)), ([(1, 0, 24), (2, 24, 18), (3, 42, 24)],
      (1, 3, 3, "source", "source")))
    self.assertEqual(across(checked(edits.slipShot(both(), 2, None, Fraction(1, 2)))), (1, 3, 3, "source", "source"))

  def testAnEditThatPartsATransitionsShotsIsRefused(self):
    for what, frame, change in (("a trim of the incoming shot's start", 27, lambda: edits.trimShot(joined(), 2, "start", 3,
          "trim", "track")),
        ("a move of the incoming shot", 100, lambda: edits.moveShot(joined(), 2, 100, None)),
        ("a move to another track, behind a shot that ends there", 60, lambda: edits.moveShot(joined(), 2, 60, "V2")),
        ("a shift from the cut on", 29, lambda: edits.shiftAfter(joined(), 24, 5, "V1")),
        ("a shot inserted on the cut", 30, lambda: edits.placeShot(joined(), "V1", 24, 6, edits.newTake("a", "e", Fraction(0),
          False), Fraction(1), "insert", "track")),
        ("a freeze of the incoming shot's first frame", 28, lambda: edits.freezeFrame(joined(), 2, 24, 4, "track"))):
      self.assertEqual(refusal(change), parted(2, 1, frame), what)
    for what, change in (("a trim of the outgoing shot's end", lambda: edits.trimShot(joined(), 1, "end", -2, "trim", "track")),
        ("a move of the outgoing shot", lambda: edits.moveShot(joined(), 1, 100, None)),
        ("a shot written over the outgoing shot", lambda: edits.placeShot(joined(), "V1", 0, 24, edits.newTake("a", "e",
          Fraction(0), False), Fraction(1), "overwrite", "track"))):
      self.assertEqual(refusal(change), parted(2, 1, 24), what)
    self.assertEqual(refusal(lambda: edits.trimShot(joined(), 2, "end", -22, "trim", "track")), "value: Value error, shot 2 "
      "is 2 frames long, and the transition into it from shot 1 lies on 3 of them; a transition's frames lie inside its "
      "two shots, and two transitions share none")

  def testRemovingEitherShotTakesItsTransitionsOff(self):
    both = lambda: joined(joined(), shot=3, kind="dipToBlack", frames=4)
    self.assertEqual([across(checked(edits.removeShot(both(), 1, closeGap, "track")), shot) for closeGap in (False, True)
      for shot in (2, 3)], [None, (2, 2, 2, "source", "source")] * 2)
    without = checked(edits.removeShot(both(), 2, True, "track"))
    self.assertEqual(([found[:3] for found in laid(without)], across(without, 3)), ([(1, 0, 24), (3, 24, 24)], None))
    self.assertEqual((across(checked(edits.removeTransition(both(), 2))), across(checked(edits.removeTransition(both(), 2)), 3),
      refusal(lambda: edits.removeTransition(three(), 2))), (None, (2, 2, 2, "source", "source"),
      "shot 2 comes in by a cut; it has no transition to take off"))

  def testASplitLeavesATransitionOnItsCut(self):
    both = lambda: joined(joined(), shot=3, kind="dipToBlack", frames=4)
    split = checked(edits.splitShot(both(), 2, 36))
    self.assertEqual(([found[:3] for found in laid(split)], [across(split, shot) for shot in (2, 10, 3)]),
      ([(1, 0, 24), (2, 24, 12), (10, 36, 12), (3, 48, 24)], [(1, 3, 3, "source", "source"), None, (10, 2, 2, "source", "source")]))
    self.assertEqual(refusal(lambda: edits.splitShot(both(), 2, 26)), "value: Value error, shot 2 is 2 frames long, and the "
      "transition into it from shot 1 lies on 3 of them; a transition's frames lie inside its two shots, and two "
      "transitions share none")

  def testAnEditSaysWhatItDidToATransitionAndTouchesTheShotItComesFrom(self):
    changed = edits.changesBetween(three(), checked(joined()))
    self.assertEqual(changed["changed"], [{"shot": 2, "transition": {"before": None, "after": {"fromShot": 1,
      "kind": "crossfade", "frames": 6, "place": "centred", "easing": "linear", "softness": None, "pattern": None,
      "outgoingHandle": "source", "incomingHandle": "source"}}}])
    self.assertEqual((edits.touchedShots(three(), checked(joined())), edits.touchedShots(checked(joined()),
      checked(edits.slipShot(joined(), 3, None, Fraction(1))))), ([1, 2], [3]))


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
  rule = ("letters, digits, dots, hyphens and underscores, at most 100 of them, starting with a letter or digit, not "
    "ending with a dot, and not a device name of Windows such as NUL")

  def testATrackNameWithALineEndOrAnotherAlphabetsDigitsIsRefused(self):
    for name in ("V1\n", "V\u0661", "V1.", "nul"):
      self.assertEqual(refusal(lambda: edits.addTrack(three(), name)), f"value: Value error, a track's name is "
        f"{self.rule}, and each is used once, got {['V1', 'V2', name]}")

  def testANameOfAHundredCharactersIsTakenAndOneOfAHundredAndOneIsRefused(self):
    self.assertEqual([track.name for track in checked(edits.addTrack(three(), "V" * 100)).tracks], ["V1", "V2", "V" * 100])
    self.assertEqual(refusal(lambda: edits.addTrack(three(), "V" * 101)), f"value: Value error, a track's name is "
      f"{self.rule}, and each is used once, got {['V1', 'V2', 'V' * 101]}")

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
