import json
import os
import unittest
from fractions import Fraction

from syntheticMedia import makeFaultyClip, projectWith, roots, tools
from videoEdit import sourceAnalysis, sourceLibrary
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import AnalysisSettings


def limits(**changes):
  values = {"blackLevel": 32, "blackShare": "98", "frozenDifference": "0.1", "minimumFrozenFrames": 3,
    "spikeRatio": "4", "spikeFloor": "2", "shotChangeScore": "10", **changes}
  return AnalysisSettings.model_validate(values)


def setUpModule():
  global holder
  holder = projectWith("plain.mp4", "tone.wav")
  makeFaultyClip(os.path.join(holder.name, "media", "faulty.mp4"))
  for fileName, name in (("faulty.mp4", "faulty"), ("plain.mp4", "plain"), ("tone.wav", "tone")):
    sourceLibrary.logSource(tools, roots, holder.name, os.path.join(holder.name, "media", fileName), name, False)


def tearDownModule():
  holder.cleanup()


class PlantedFaultTests(unittest.TestCase):
  """The clip of syntheticMedia.faultyFrame: black over frames 20 to 27, one picture held over 40 to 47, one
  inverted frame at 60, another picture from 80, and a brighter left quarter from 100."""

  def analysed(self, **changes):
    entry, _ = sourceAnalysis.analyseSource(tools, roots, holder.name, "faulty", limits(**changes))
    return entry.analysis

  def runs(self, found):
    return [(run.first, run.last) for run in found]

  def testTheBlackRunIsFoundOnItsExactFrames(self):
    self.assertEqual(self.runs(self.analysed().blackRuns), [(20, 27)])

  def testHeldPicturesAreFoundFromTheirFirstFrameToTheirLast(self):
    self.assertEqual(self.runs(self.analysed().frozenRuns), [(20, 27), (40, 47)])

  def testAPictureThatChangesAndStaysIsAShotChangeOnTheFrameThatBringsIt(self):
    self.assertEqual([change.frame for change in self.analysed().shotChanges], [20, 28, 80])

  def testAnOddFrameIsOneSpikeThatReturnsAndASmallerLastingJumpIsOneThatDoesNot(self):
    self.assertEqual([(spike.frame, spike.returns) for spike in self.analysed().spikes], [(60, True), (100, False)])

  def testASpikeCarriesItsDifferenceAndTheLevelNineInTenOfTheFramesAroundItStayUnder(self):
    _, path, frameTimes = sourceLibrary.verifiedSource(tools, roots, holder.name, "faulty")
    differences = [difference for _, difference, _, _ in sourceAnalysis.measuredSeries(tools, path, frameTimes, 32)]
    odd = self.analysed().spikes[0]
    self.assertEqual((odd.difference, odd.surrounding),
      (differences[60], sorted(differences[48:60] + differences[61:73])[21]))
    self.assertEqual(sorted(differences[48:60] + differences[61:73])[22:], [differences[48], differences[61]])

  def testAHigherFloorLeavesOutTheSmallerJump(self):
    self.assertEqual([spike.frame for spike in self.analysed(spikeFloor="5").spikes], [60])

  def testAHigherScoreLimitTurnsLesserChangesIntoSpikes(self):
    analysis = self.analysed(shotChangeScore="24")
    self.assertEqual(([change.frame for change in analysis.shotChanges], [spike.frame for spike in analysis.spikes]),
      ([20, 28], [60, 80, 100]))

  def testALongerMinimumLeavesOutShorterHeldPictures(self):
    self.assertEqual(self.runs(self.analysed(minimumFrozenFrames=9).frozenRuns), [])
    self.assertEqual(self.runs(self.analysed(minimumFrozenFrames=8).frozenRuns), [(20, 27), (40, 47)])

  def testBlackIsBrightnessBelowTheLevelAndVideoBlackIsSixteen(self):
    self.assertEqual(self.runs(self.analysed(blackLevel=17).blackRuns), [(20, 27)])
    self.assertEqual(self.runs(self.analysed(blackLevel=16).blackRuns), [])
    self.assertEqual(self.runs(self.analysed(blackLevel=255).blackRuns), [(0, 119)])

  def testTheFindingsAreWrittenIntoTheLibraryEntryWithTheLimitsUsed(self):
    self.analysed(spikeFloor="5")
    with open(os.path.join(holder.name, "sources", "faulty.json"), encoding="utf-8") as entry:
      written = json.load(entry)["analysis"]
    self.assertEqual(written["settings"], {"blackLevel": 32, "blackShare": "98", "frozenDifference": "0.1",
      "minimumFrozenFrames": 3, "spikeRatio": "4", "spikeFloor": "5", "shotChangeScore": "10"})
    self.assertEqual((written["blackRuns"], written["frozenRuns"], [change["frame"] for change in written["shotChanges"]],
      [(spike["frame"], spike["returns"]) for spike in written["spikes"]]),
      ([{"first": 20, "last": 27}], [{"first": 20, "last": 27}, {"first": 40, "last": 47}], [20, 28, 80], [(60, True)]))


class CleanClipTests(unittest.TestCase):
  def testAClipWithoutFaultsHasNoFindings(self):
    entry, frameTimes = sourceAnalysis.analyseSource(tools, roots, holder.name, "plain", limits(spikeFloor="30",
      shotChangeScore="60"))
    self.assertEqual((entry.analysis.blackRuns, entry.analysis.frozenRuns, entry.analysis.spikes,
      entry.analysis.shotChanges, frameTimes.count), ([], [], [], [], 90))


class RefusalTests(unittest.TestCase):
  def refusal(self, name, **changes):
    with self.assertRaises(ProjectError) as raised:
      sourceAnalysis.analyseSource(tools, roots, holder.name, name, limits(**changes))
    return str(raised.exception)

  def testAnAudioSourceIsRefused(self):
    self.assertEqual(self.refusal("tone"), "tone is an audio source; it has no frames to analyse")

  def testLimitsOutOfRangeAreRefusedWithWhatWasGiven(self):
    self.assertEqual(self.refusal("faulty", minimumFrozenFrames=1, spikeRatio="1"), "analysis limits: blackLevel 0 to "
      "255, blackShare above 0 to 100, frozenDifference 0 or more, minimumFrozenFrames 2 or more, spikeRatio above 1, "
      "spikeFloor above 0, shotChangeScore above 0; got blackLevel 32, blackShare 98, frozenDifference 0.1, "
      "minimumFrozenFrames 1, spikeRatio 1, spikeFloor 2, shotChangeScore 10")


class JudgementTests(unittest.TestCase):
  """The rules alone, on measurements written by hand: (black share, difference, scene score, difference between
  the frames either side)."""
  quiet = (Fraction(0), Fraction(1, 2), Fraction(0), Fraction(1))

  def judged(self, planted, length=40, **changes):
    series = [planted.get(index, self.quiet) for index in range(length)]
    return sourceAnalysis.judged(series, limits(**changes))

  def testARunOfRepeatsStartsAtThePictureTheyRepeat(self):
    repeat = (Fraction(0), Fraction(0), Fraction(0), Fraction(0))
    analysis = self.judged({index: repeat for index in (11, 12, 13)})
    self.assertEqual([(run.first, run.last) for run in analysis.frozenRuns], [(10, 13)])

  def testOneRepeatedFrameIsNotAHeldPicture(self):
    repeat = (Fraction(0), Fraction(0), Fraction(0), Fraction(0))
    self.assertEqual(self.judged({11: repeat}).frozenRuns, [])

  def testAFrameThatOnlyOpensTheClipIsNeverARepeat(self):
    repeat = (Fraction(0), Fraction(0), Fraction(0), Fraction(0))
    analysis = self.judged({index: repeat for index in (0, 1, 2)})
    self.assertEqual([(run.first, run.last) for run in analysis.frozenRuns], [(0, 2)])

  def testTheWayOutOfAnOddFrameIsNotASecondFinding(self):
    wayIn = (Fraction(0), Fraction(30), Fraction(30), Fraction(1))
    wayOut = (Fraction(0), Fraction(30), Fraction(0), Fraction(30))
    analysis = self.judged({20: wayIn, 21: wayOut})
    self.assertEqual(([(spike.frame, spike.returns) for spike in analysis.spikes], analysis.shotChanges),
      ([(20, True)], []))

  def testTwoChangesOneFrameApartThatBothStayAreTwoShotChanges(self):
    change = (Fraction(0), Fraction(30), Fraction(30), Fraction(30))
    analysis = self.judged({20: change, 21: change})
    self.assertEqual([found.frame for found in analysis.shotChanges], [20, 21])

  def testBusyFootageNeedsABiggerDifferenceToCountAsASpike(self):
    busy = (Fraction(0), Fraction(3), Fraction(0), Fraction(6))
    jump = (Fraction(0), Fraction(9), Fraction(6), Fraction(9))
    series = {index: busy for index in range(40)}
    self.assertEqual(self.judged({**series, 20: jump}).spikes, [])
    self.assertEqual([spike.frame for spike in self.judged({20: jump}).spikes], [20])

  def testFootageThatMovesOnEverySecondOrThirdFrameHasNoSpikesAndAJumpInItStillIsOne(self):
    held = (Fraction(0), Fraction(1, 5), Fraction(0), Fraction(3))
    move = (Fraction(0), Fraction(3), Fraction(3), Fraction(3))
    jump = (Fraction(0), Fraction(14), Fraction(9), Fraction(14))
    for step in (2, 3):
      stepped = {index: move if index % step == 0 else held for index in range(60)}
      self.assertEqual(self.judged(stepped, length=60).spikes, [], step)
      self.assertEqual([spike.frame for spike in self.judged({**stepped, 31: jump}, length=60).spikes], [31], step)

  def testTwoSpikesCloseTogetherDoNotHideEachOther(self):
    jump = (Fraction(0), Fraction(9), Fraction(6), Fraction(9))
    self.assertEqual([spike.frame for spike in self.judged({20: jump, 24: jump}).spikes], [20, 24])


if __name__ == "__main__":
  unittest.main()
