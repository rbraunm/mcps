import json
import os
import unittest
from decimal import Decimal
from fractions import Fraction

import numpy

from syntheticMedia import (frameHeight, frameWidth, h264, makeFaultyClip, makeVideo, projectWith, roots, runFFmpeg,
  tools, watchedTools)
from videoEdit import sourceAnalysis, sourceLibrary
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import AnalysisSettings, Condition


def limits(**changes):
  values = {"blackLevel": 32, "blackShare": "98", "frozenDifference": "0.1", "minimumFrozenFrames": 3,
    "spikeRatio": "4", "spikeFloor": "2", "shotChangeScore": "10", **changes}
  return AnalysisSettings.model_validate(values)


def setUpModule():
  global holder
  holder = projectWith("plain.mp4", "tone.wav", "still.png")
  makeFaultyClip(os.path.join(holder.name, "media", "faulty.mp4"))
  for fileName, name in (("faulty.mp4", "faulty"), ("plain.mp4", "plain"), ("tone.wav", "tone"), ("still.png", "plate")):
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
    # The expected numbers are worked out here from the clip's own brightness, read plane by plane: a frame's
    # difference is the mean absolute change in brightness from the frame before, in percent of the 256 levels,
    # to three decimals.
    planes = numpy.frombuffer(runFFmpeg(["-i", os.path.join(holder.name, "media", "faulty.mp4"), "-f", "rawvideo",
      "-pix_fmt", "yuv444p", "-"]), dtype=numpy.uint8).reshape(120, 3, frameHeight, frameWidth)
    brightness = planes[:, 0].astype(numpy.int64)
    differences = [None] + [Fraction(Decimal(f"{int(numpy.abs(brightness[frame] - brightness[frame - 1]).sum()) * 100
      / (frameWidth * frameHeight) / 256:.3f}")) for frame in range(1, 120)]
    around = sorted(differences[48:60] + differences[61:73])
    odd = self.analysed().spikes[0]
    self.assertEqual((odd.frame, odd.difference, odd.surrounding), (60, differences[60], around[21]))
    self.assertEqual((differences[60], around[21] < 1, around[22:] == [differences[48], differences[61]]),
      (Fraction("34.995"), True, True))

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


class RelogWhileAnalysingTests(unittest.TestCase):
  def testFindingsMeasuredFromAFileTheNameNoLongerMeansAreNotWritten(self):
    with projectWith("plain.mp4") as project:
      faulty = makeFaultyClip(os.path.join(project, "media", "faulty.mp4"))
      sourceLibrary.logSource(tools, roots, project, faulty, "take", False)
      def meanwhile(program, arguments):
        if "-filter_complex" in arguments and "blackframe" in arguments[arguments.index("-filter_complex") + 1]:
          sourceLibrary.logSource(tools, roots, project, os.path.join(project, "media", "plain.mp4"), "take", True)
      with self.assertRaises(ProjectError) as raised:
        sourceAnalysis.analyseSource(watchedTools([], meanwhile), roots, project, "take", limits())
      entry = sourceLibrary.loadSource(project, "take")
    self.assertEqual(str(raised.exception), "take was logged again from other content while it was being measured, "
      "so what was measured is not of the clip it now names; nothing was written")
    self.assertEqual((entry.file.path, entry.measured.video.frameCount, entry.analysis), ("media/plain.mp4", 90, None))

  def testFindingsOfAClipLoggedAgainFromTheSameContentAreWritten(self):
    with projectWith() as project:
      faulty = makeFaultyClip(os.path.join(project, "media", "faulty.mp4"))
      sourceLibrary.logSource(tools, roots, project, faulty, "take", False)
      def meanwhile(program, arguments):
        if "-filter_complex" in arguments and "blackframe" in arguments[arguments.index("-filter_complex") + 1]:
          sourceLibrary.logSource(tools, roots, project, faulty, "take", True)
      entry, _ = sourceAnalysis.analyseSource(watchedTools([], meanwhile), roots, project, "take", limits())
    self.assertEqual([(run.first, run.last) for run in entry.analysis.blackRuns], [(20, 27)])


class ShortClipTests(unittest.TestCase):
  def testAClipOfTwoFramesIsAnalysed(self):
    with projectWith() as project:
      clip = makeVideo(os.path.join(project, "media", "two.mp4"), 2, 2, "30", h264)
      sourceLibrary.logSource(tools, roots, project, clip, "two", False)
      entry, frameTimes = sourceAnalysis.analyseSource(tools, roots, project, "two", limits(spikeFloor="60",
        shotChangeScore="60"))
    self.assertEqual((frameTimes.count, entry.analysis.model_dump(mode="json", exclude={"settings"})),
      (2, {"blackRuns": [], "frozenRuns": [], "spikes": [], "shotChanges": [],
        "condition": {"noise": "0", "blocks": "0", "banding": "0", "flicker": "0", "drift": "0"}}))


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

  def testASourceOfOneFrameIsRefusedWithTheReason(self):
    self.assertEqual(self.refusal("plate"), "plate has one frame; an analysis compares each frame with the one "
      "before it")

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
    return sourceAnalysis.judged(series, limits(**changes), Condition(noise=Fraction(0), blocks=Fraction(1),
      banding=Fraction(0), flicker=Fraction(0), drift=Fraction(0)))

  def testTheSurroundingLevelIsTheDifferenceNineInTenOfTheFramesAroundStayAtOrUnder(self):
    # Around frame 20 lie frames 8 to 32, 24 of them without frame 20 itself; with differences 1 to 40 by frame
    # number, nine in ten of those 24 is the 22nd smallest, which is frame 30's.
    differences = [Fraction(frame) for frame in range(41)]
    self.assertEqual(sourceAnalysis.surroundingLevel(differences, 20), Fraction(30))
    # Near the clip's start there are fewer: around frame 2 lie frames 1 to 14 without 2, and the 12th of 13 is 13.
    self.assertEqual(sourceAnalysis.surroundingLevel(differences, 2), Fraction(13))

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
