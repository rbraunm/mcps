import json
import os
import shutil
import tempfile
import unittest
from fractions import Fraction

from plainLayers import plainMix, plainShot, plainTrack
from syntheticMedia import loggedProject, makeClickTrack, makeFaultyClip, roots, standardSources, tools
from videoEdit import mediaCache, songMap, sourceAnalysis, sourceLibrary, timelineChecks
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import AnalysisSettings
from videoEdit.timelineModel import loadTimeline

sources = {"plain": "plain.mp4", "ntsc": "ntsc.mp4", "late": "late.mkv", "jitter": "jitter.mp4", "wide": "wide.mp4",
  "turned": "turned.mp4", "still": "still.png", "tone": "tone.wav", "tagged": "tagged.mp4"}
settings = AnalysisSettings(blackLevel=32, blackShare=Fraction(98), frozenDifference=Fraction("0.1"),
  minimumFrozenFrames=3, spikeRatio=Fraction(4), spikeFloor=Fraction(2), shotChangeScore=Fraction(10))
standing = {"tempos": [{"start": "0", "beatsPerMinute": "120"}], "bars": [{"start": "1.5", "beatsPerBar": 4}], "note": "",
  "confirmed": False}
nothingFound = {"frames": 0, "seconds": "0", "hasSong": True, "beatMap": standing, "firstFrame": None, "lastFrame": None,
  "gaps": [], "hidden": [], "layered": [], "unseen": [], "blendedOntoBlack": [], "masked": [], "titles": [],
  "sound": {"hasSound": True, "sampleRate": 48000, "shots": [], "problems": [], "peak": None, "framesOverFullScale": []}, "coloured": [], "looks": [], "outputs": [], "keyframesOutsideTheirShot": [], "retimed": [],
  "transitions": [], "nested": [],
  "sourceProblems": [], "mediaProblems": [], "flaggedFrames": [], "doubledJoins": [], "sourcesNotAnalysed": [],
  "outsideUsableRanges": [], "cuts": [], "reuse": [], "shotLengths": None, "conform": [], "mostCutsChecked": 60,
  "cutsFollowing": 0, "nextFirstFrame": None}


def setUpModule():
  """A project holding the standard sources, a clip with planted faults and its analysis (frames 20 to 27 black,
  40 to 47 frozen, 60 one odd frame, a new picture from 80, a lasting change at 100), and a song of clicks every
  half second from 0.5 s whose bars start at 1.5, 3.5 and so on."""
  global template
  template, _ = loggedProject(roots, **sources)
  faulty = makeFaultyClip(os.path.join(template.name, "media", "faulty.mp4"))
  sourceLibrary.logSource(tools, roots, template.name, faulty, "faulty", False)
  sourceAnalysis.analyseSource(tools, roots, template.name, "faulty", settings)
  song = makeClickTrack(os.path.join(template.name, "song.wav"), 48000, 20, [0.5 + 0.5 * beat for beat in range(39)],
    set(range(2, 39, 4)))
  songMap.setSong(tools, roots, template.name, song, False)
  songMap.mapSong(tools, roots, template.name, 4, None, "", False)


def tearDownModule():
  template.cleanup()


def take(source, sourceIn="0", name="a", synced=False):
  return {"name": name, "source": source, "timeline": None, "title": None, "fill": None, "synced": synced, "sourceIn": None if synced else sourceIn,
    "rejected": False, "note": ""}


def shot(number, start, length, source="plain", sourceIn="0", speed="1", takes=None, **layer):
  return {"shot": number, "start": start, "length": length, "speed": speed,
    "takes": [take(source, sourceIn)] if takes is None else takes, "active": "a", **plainShot, **layer}


class CheckTestCase(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.project = self.holder.name
    shutil.copytree(template.name, self.project, dirs_exist_ok=True)

  def tearDown(self):
    self.holder.cleanup()

  def check(self, *tracks, frameRate="30", songStart=0, size=(192, 108), first=None, end=None):
    """What checkTimeline finds in a timeline of the given tracks, each a list of shots, written as a file."""
    os.makedirs(os.path.join(self.project, "timelines"), exist_ok=True)
    with open(os.path.join(self.project, "timelines", "main.json"), "w", encoding="utf-8") as timelineFile:
      json.dump({"frameRate": frameRate, "width": size[0], "height": size[1], "songStart": songStart, "nextShot": 100,
        "tracks": [{"name": f"V{number + 1}", **plainTrack, "entries": entries}
        for number, entries in enumerate(tracks)], **plainMix}, timelineFile)
    return timelineChecks.checkTimeline(ProjectContext(tools, roots, self.project), loadTimeline(self.project, "main"),
      first, end)


class CoverageTests(CheckTestCase):
  def testATimelineWithoutShotsHasNothingToReport(self):
    self.assertEqual(self.check(), nothingFound)
    self.assertEqual(self.check([]), nothingFound)

  def testWhatATakeShowsIsItsFirstSourceTimeAndItsFirstAndLastSourceFrame(self):
    self.check([shot(1, 0, 15, "plain", "1/3"), shot(2, 45, 12, "jitter", "0.3"), shot(3, 67, 12, "late", "3", "2")],
      [shot(4, 5, 6, "ntsc")])
    context, cut = ProjectContext(tools, roots, self.project), loadTimeline(self.project, "main")
    self.assertEqual([timelineChecks.shownBy(context, cut, entry, entry.activeTake) for entry in cut.entries],
      [(Fraction(1, 3), 10, 24), (Fraction(3, 10), 9, 19), (Fraction(3), 72, 89), (Fraction(0), 0, 4)])

  def testTheWholeCutIsCheckedUnlessAStretchIsGiven(self):
    found = self.check([shot(1, 0, 15, "plain", "1/3"), shot(2, 45, 12, "jitter", "0.3"), shot(3, 67, 12, "late", "3", "2")])
    self.assertEqual((found["frames"], found["seconds"], found["firstFrame"], found["lastFrame"], found["cutsFollowing"],
      found["nextFirstFrame"]), (79, "79/30", 0, 78, 0, None))

  def testGapsAreTheFramesNoShotCovers(self):
    found = self.check([shot(1, 10, 10), shot(2, 30, 15, sourceIn="1")], [shot(3, 18, 4, "late")])
    self.assertEqual(found["gaps"], [{"firstFrame": 0, "lastFrame": 9, "frames": 10},
      {"firstFrame": 22, "lastFrame": 29, "frames": 8}])

  def testAShotUnderALaterTrackIsHiddenThereAndNamesTheShotOnTop(self):
    found = self.check([shot(1, 0, 30), shot(2, 30, 10, sourceIn="1")], [shot(3, 10, 10, "late"), shot(5, 22, 6, "late")],
      [shot(4, 15, 20, "ntsc")])
    self.assertEqual(found["hidden"], [
      {"shot": 1, "frames": 30, "framesHidden": 20, "under": [{"firstFrame": 10, "lastFrame": 14, "shot": 3},
        {"firstFrame": 15, "lastFrame": 29, "shot": 4}]},
      {"shot": 2, "frames": 10, "framesHidden": 5, "under": [{"firstFrame": 30, "lastFrame": 34, "shot": 4}]},
      {"shot": 3, "frames": 10, "framesHidden": 5, "under": [{"firstFrame": 15, "lastFrame": 19, "shot": 4}]},
      {"shot": 5, "frames": 6, "framesHidden": 6, "under": [{"firstFrame": 22, "lastFrame": 27, "shot": 4}]}])
    self.assertEqual(found["gaps"], [])

  def testShotsOnOneTrackOrSideBySideHideNothing(self):
    self.assertEqual(self.check([shot(1, 0, 30), shot(2, 30, 10)], [shot(3, 40, 10, "late")])["hidden"], [])


class StretchTests(CheckTestCase):
  def cut(self, **stretch):
    # Shots 1 to 4 back to back on V1 from frame 10, shot 5 on V2 over the cut between shots 2 and 3.
    return self.check([shot(1, 10, 20), shot(2, 30, 20, "late"), shot(3, 50, 20, "ntsc"), shot(4, 80, 20, "faulty", "0.5")],
      [shot(5, 45, 10, sourceIn="0.5")], **stretch)

  def testAStretchIsCheckedForTheShotsThatHaveFramesInIt(self):
    found = self.cut(first=35, end=85)
    self.assertEqual((found["frames"], found["firstFrame"], found["lastFrame"]), (100, 35, 84))
    self.assertEqual([(cut["frame"], cut["from"], cut["to"]) for cut in found["cuts"]],
      [(45, [2], [5]), (55, [5], [3]), (70, [3], []), (80, [], [4])])
    self.assertEqual((found["gaps"], [hidden["shot"] for hidden in found["hidden"]], found["shotLengths"],
      [conform["source"] for conform in found["conform"]], found["sourcesNotAnalysed"]),
      ([{"firstFrame": 70, "lastFrame": 79, "frames": 10}], [2, 3], {"shortest": {"frames": 10, "shots": [5]},
      "longest": {"frames": 20, "shots": [2, 3, 4]}, "median": "20"}, ["late", "ntsc"], ["late", "ntsc", "plain"]))
    # Shot 4 shows the faulty clip's frames 15 to 19 inside the stretch, where nothing is flagged; shot 1 has no
    # frames in it and is left out of everything but the reuse of plain, which is counted over the whole cut.
    self.assertEqual((found["flaggedFrames"], found["reuse"]),
      ([], [{"source": "plain", "shots": [1, 5], "showingTheSameFrames": [{"shots": [1, 5], "frames": 5}]}]))
    # A stretch that ends inside the black run of frames 20 to 27 holds the part of the run it shows.
    self.assertEqual([(flag["kind"], flag["sourceFrames"], flag["cutFrames"]) for flag in
      self.cut(first=35, end=90)["flaggedFrames"]], [("shotChange", [20, 20], [85, 85]), ("black", [20, 24], [85, 89]),
      ("frozen", [20, 24], [85, 89])])

  def testReuseListsThePairsOfTheStretchCheckedAndOfManyTheOnesThatShareTheMostFrames(self):
    # Eight shots of one clip from the same frame on, seven of two frames and the last of one: 28 pairs, the 21
    # among the first seven sharing two frames and the seven with the last shot one.
    shots = [shot(place + 1, 2 * place, 1 if place == 7 else 2, sourceIn="1") for place in range(8)]
    whole = self.check(shots)["reuse"][0]
    self.assertEqual((whole["shots"], len(whole["showingTheSameFrames"]), whole["pairsNotListed"],
      {pair["frames"] for pair in whole["showingTheSameFrames"]}), ([*range(1, 9)], 20, 8, {2}))
    first = self.check(shots, first=0, end=2)["reuse"][0]
    self.assertEqual([pair["shots"] for pair in first["showingTheSameFrames"]], [[1, other] for other in range(2, 9)])

  def testAGapIsCutToTheStretch(self):
    self.assertEqual((self.cut(first=0, end=15)["gaps"], self.cut(first=75, end=78)["gaps"]),
      ([{"firstFrame": 0, "lastFrame": 9, "frames": 10}], [{"firstFrame": 75, "lastFrame": 77, "frames": 3}]))

  def testAStretchOutsideTheCutIsRefused(self):
    for first, end in ((0, 101), (50, 50), (-1, 20)):
      with self.assertRaises(ProjectError) as raised:
        self.cut(first=first, end=end)
      self.assertEqual(str(raised.exception), f"frames {first} to {end - 1} are not a stretch of the cut, which has "
        "frames 0 to 99")
    with self.assertRaises(ProjectError) as raised:
      self.check(first=0, end=10)
    self.assertEqual(str(raised.exception), "the timeline holds no shots, so its cut has no stretch")

  def testACutOfMoreThanSixtyCutsIsCheckedAStretchAtATime(self):
    # Seventy shots of two frames: 69 cuts, at frames 2, 4 and so on to 138.
    shots = [shot(number + 1, 2 * number, 2, sourceIn=f"{number}/30") for number in range(70)]
    first = self.check(shots)
    self.assertEqual(([cut["frame"] for cut in first["cuts"]], first["firstFrame"], first["lastFrame"],
      first["cutsFollowing"], first["nextFirstFrame"], first["shotLengths"]["longest"]["shots"]),
      ([2 * number for number in range(1, 61)], 0, 121, 9, 122, list(range(1, 62))))
    second = self.check(shots, first=first["nextFirstFrame"])
    self.assertEqual(([cut["frame"] for cut in second["cuts"]], second["firstFrame"], second["lastFrame"],
      second["cutsFollowing"], second["nextFirstFrame"]), ([2 * number for number in range(61, 70)], 122, 139, 0, None))


class SourceProblemTests(CheckTestCase):
  def testATakeThatCannotFillItsShotIsReportedWhetherActiveOrNot(self):
    takes = [take("plain"), take("plain", "2.5", "b"), take("ghost", "0", "c"), take("tone", "0", "d"),
      take("still", "0", "e"), take("plain", name="f", synced=True)]
    found = self.check([shot(1, 0, 30, takes=takes), shot(2, 30, 30, "late", "3")])
    self.assertEqual(found["sourceProblems"], [
      {"shot": 1, "take": "b", "isActive": False, "problem": "take b of shot 1 needs plain from 2.5 to 52/15, and the "
        "clip runs from 0 to 3"},
      {"shot": 1, "take": "c", "isActive": False, "problem": f"no source named ghost is logged in {self.project}"},
      {"shot": 1, "take": "d", "isActive": False, "problem": "take d of shot 1 uses tone, which is sound without a "
        "picture"},
      {"shot": 1, "take": "f", "isActive": False, "problem": "take f of shot 1 is synced, and its source plain has no "
        "sync offset; measure it with measureSourceSync"},
      {"shot": 2, "take": "a", "isActive": True, "problem": "take a of shot 2 needs late from 3 to 119/30, and the clip "
        "runs from 0 to 3.75"}])
    self.assertEqual(found["mediaProblems"], [])

  def testASyncedTakeInAProjectWithoutASongIsAProblem(self):
    os.remove(os.path.join(self.project, "song.json"))
    found = self.check([shot(1, 0, 30, takes=[take("plain", synced=True)])])
    self.assertEqual(found["sourceProblems"], [{"shot": 1, "take": "a", "isActive": True, "problem": "take a of shot 1 "
      "is synced, and the project has no song"}])

  def testAClipThatIsMissingOrHoldsOtherContentIsAMediaProblem(self):
    missing, replaced = (os.path.join(self.project, "media", name) for name in ("late.mkv", "ntsc.mp4"))
    logged = sourceLibrary.loadSource(self.project, "ntsc").measured.identity
    os.remove(missing)
    shutil.copyfile(os.path.join(standardSources(), "plain.mp4"), replaced)
    found = self.check([shot(1, 0, 30), shot(2, 30, 30, "late"), shot(3, 60, 30, "ntsc")])
    self.assertEqual(found["mediaProblems"], [{"source": "late", "problem": f"{missing}, logged as late, is not there"},
      {"source": "ntsc", "problem": f"{replaced} does not hold what was logged as ntsc: that had the SHA-256 "
      f"{logged.sha256} and {logged.size} bytes, and this has {mediaCache.hashOf(replaced)} and "
      f"{os.path.getsize(replaced)} bytes; log it again with replace"}])
    self.assertEqual(found["sourceProblems"], [])

  def testASongWhoseFileIsMissingOrHoldsOtherContentIsAMediaProblem(self):
    song = os.path.join(self.project, "song.wav")
    logged = songMap.loadSong(self.project).measured.identity
    shutil.copyfile(os.path.join(standardSources(), "tone.wav"), song)
    self.assertEqual(self.check([shot(1, 0, 30)])["mediaProblems"], [{"song": "project: song.wav", "problem": f"{song} "
      f"does not hold what was logged as the song: that had the SHA-256 {logged.sha256} and {logged.size} bytes, and "
      f"this has {mediaCache.hashOf(song)} and {os.path.getsize(song)} bytes; put the song's file back, or make this "
      "file the song with setSong and replace"}])
    os.remove(song)
    os.remove(os.path.join(self.project, "media", "plain.mp4"))
    self.assertEqual(self.check([shot(1, 0, 30)])["mediaProblems"], [{"source": "plain", "problem": os.path.join(
      self.project, "media", "plain.mp4") + ", logged as plain, is not there"}, {"song": "project: song.wav",
      "problem": f"{song}, logged as the song, is not there"}])

  def testAVariableRateClipThatIsMissingCannotSayWhichFramesItShows(self):
    missing = os.path.join(self.project, "media", "jitter.mp4")
    os.remove(missing)
    found = self.check([shot(1, 0, 12, "jitter", "0.3")])
    problem = f"{missing}, logged as jitter, is not there"
    self.assertEqual((found["sourceProblems"], found["mediaProblems"]),
      ([{"shot": 1, "take": "a", "isActive": True, "problem": problem}], [{"source": "jitter", "problem": problem}]))


class FlaggedFrameTests(CheckTestCase):
  def flag(self, number, kind, sourceFrames, cutFrames):
    return {"shot": number, "source": "faulty", "kind": kind, "sourceFrames": sourceFrames, "cutFrames": cutFrames}

  def testWhatTheAnalysisMarkedAmongTheFramesShownIsFlaggedWithTheFramesOfTheCutThatShowIt(self):
    # Shot 1 shows frames 15 to 74, shot 2 frames 80 to 99, shot 3 frames 79 to 98.
    found = self.check([shot(1, 0, 60, "faulty", "0.5"), shot(2, 60, 20, "faulty", "8/3"), shot(3, 80, 20, "faulty", "79/30"),
      shot(4, 100, 10, "plain")])
    self.assertEqual(found["flaggedFrames"], [self.flag(1, "shotChange", [20, 20], [5, 5]),
      self.flag(1, "black", [20, 27], [5, 12]), self.flag(1, "frozen", [20, 27], [5, 12]),
      self.flag(1, "shotChange", [28, 28], [13, 13]), self.flag(1, "frozen", [40, 47], [25, 32]),
      self.flag(1, "spike", [60, 60], [45, 45]), self.flag(3, "shotChange", [80, 80], [81, 81])])
    self.assertEqual(found["sourcesNotAnalysed"], ["plain"])

  def testARunCutByTheShotsEdgeIsFlaggedForTheFramesShown(self):
    # Frames 24 to 43: the black run's last four frames, and the frozen run's first four.
    found = self.check([shot(1, 10, 20, "faulty", "0.8")])
    self.assertEqual(found["flaggedFrames"], [self.flag(1, "black", [24, 27], [10, 13]),
      self.flag(1, "frozen", [24, 27], [10, 13]), self.flag(1, "shotChange", [28, 28], [14, 14]),
      self.flag(1, "frozen", [40, 43], [26, 29])])

  def testAtASpeedThatStepsOverFramesOnlyWhatIsSeenIsFlagged(self):
    # Nine source frames a frame from frame 19: 19, 28, 37, 46, 55, 64, 73, 82, 91, 100. The black run and the odd
    # frame 60 are stepped over; the changes at 20, 28 and 80 and the lasting change at 100 are seen on the first
    # frame after them, and the frozen run on the one frame that shows a frame of it, frame 46.
    found = self.check([shot(1, 100, 10, "faulty", "19/30", "9")])
    self.assertEqual(found["flaggedFrames"], [self.flag(1, "shotChange", [20, 20], [101, 101]),
      self.flag(1, "shotChange", [28, 28], [101, 101]), self.flag(1, "frozen", [46, 46], [103, 103]),
      self.flag(1, "shotChange", [80, 80], [107, 107]), self.flag(1, "spike", [100, 100], [109, 109])])

  def testBackwardsARunIsFlaggedOnTheFramesThatShowItAndAChangeWhereThePictureChangesBack(self):
    # From frame 50 backwards at twice the speed: 50, 48, ... 22, 20. The frozen run 40 to 47 shows on four frames,
    # the black run 20 to 27 on the last four, and the change at 28 is crossed between the frames showing 28 and 26.
    found = self.check([shot(1, 0, 16, "faulty", "5/3", "-2")])
    self.assertEqual(found["flaggedFrames"], [self.flag(1, "frozen", [40, 46], [2, 5]),
      self.flag(1, "shotChange", [28, 28], [12, 12]), self.flag(1, "black", [20, 26], [12, 15]),
      self.flag(1, "frozen", [20, 26], [12, 15])])

  def testARunAShotPassesTwiceIsFlaggedBothTimes(self):
    # The speed goes from 2 to -2 over ten frames from frame 56: 56, 58, 59, 60, 61, 62, 62, 61, 60, 59, 58, 56.
    # The odd frame 60 shows on the way up and again on the way back.
    ramp = [{"frame": frame, "value": value, "interpolation": "linear", "bezier": None} for frame, value in ((0, "2"), (10, "-2"))]
    found = self.check([{**shot(1, 0, 12, "faulty", "28/15"), "speed": ramp}])
    self.assertEqual((found["flaggedFrames"], found["retimed"]), ([self.flag(1, "spike", [60, 60], [3, 3]),
      self.flag(1, "spike", [60, 60], [8, 8])], [{"shot": 1, "speed": [{"frame": 0, "value": "2", "interpolation": "linear"},
      {"frame": 10, "value": "-2", "interpolation": "linear"}], "inBetweens": "none", "backwards": [[7, 11]],
      "held": [[6, 6]]}]))

  def testSlowedDownAFlaggedFrameIsFlaggedOnEveryFrameThatShowsIt(self):
    # A quarter speed from frame 59: frames 59, 60 and 61 show for four frames each.
    found = self.check([shot(1, 0, 12, "faulty", "59/30", "1/4")])
    self.assertEqual(found["flaggedFrames"], [self.flag(1, "spike", [60, 60], [4, 7])])

  def testFramesUnderAShotOfALaterTrackAreNotFlagged(self):
    # Shot 1 shows the faulty clip's frames 15 to 74 on frames 0 to 59. Under shot 2, on frames 0 to 19, lie the
    # black run and the changes at its ends; what is flagged is what shows from frame 20 on, frames 35 to 74.
    found = self.check([shot(1, 0, 60, "faulty", "0.5")], [shot(2, 0, 20, "late")])
    self.assertEqual(found["flaggedFrames"], [self.flag(1, "frozen", [40, 47], [25, 32]),
      self.flag(1, "spike", [60, 60], [45, 45])])
    # A shot over frames 8 to 27 leaves two stretches on screen: frames 15 to 22 of the clip, with the start of the
    # black run, and frames 43 to 74, with the end of the frozen one. The change at frame 28 is under the shot.
    found = self.check([shot(1, 0, 60, "faulty", "0.5")], [shot(2, 8, 20, "late")])
    self.assertEqual(found["flaggedFrames"], [self.flag(1, "shotChange", [20, 20], [5, 5]),
      self.flag(1, "black", [20, 22], [5, 7]), self.flag(1, "frozen", [20, 22], [5, 7]),
      self.flag(1, "frozen", [43, 47], [28, 32]), self.flag(1, "spike", [60, 60], [45, 45])])

  def testAShotThatIsWhollyHiddenHasNothingFlaggedAndIsNotMissedAsUnanalysed(self):
    # Shot 1 shows the black run and nothing of it is on screen; shot 3, of a clip without analysis, is hidden too.
    found = self.check([shot(1, 0, 12, "faulty", "2/3"), shot(3, 12, 10, "plain")], [shot(2, 0, 30, "late")])
    self.assertEqual((found["flaggedFrames"], found["sourcesNotAnalysed"], [hidden["shot"] for hidden in found["hidden"]]),
      ([], ["late"], [1, 3]))

  def testOnlyTheActiveTakeIsLookedAt(self):
    found = self.check([shot(1, 0, 30, takes=[take("plain"), take("faulty", "0.5", "b")])])
    self.assertEqual((found["flaggedFrames"], found["sourcesNotAnalysed"]), ([], ["plain"]))


class UsableRangeTests(CheckTestCase):
  def testAShotShowingSourceTimeOutsideEveryUsableRangeIsReported(self):
    sourceLibrary.annotateSource(self.project, "plain", "walk", [], [{"start": "1", "end": "2", "note": "clean"},
      {"start": "2.5", "end": "3", "note": "end"}])
    # Shot 1 shows 1 to 59/30, inside; shot 2 starts before the range; shot 3's last frame starts as the range ends.
    found = self.check([shot(1, 0, 30, sourceIn="1"), shot(2, 30, 30, sourceIn="0.5"), shot(3, 60, 16, sourceIn="1.5"),
      shot(4, 80, 10, "late")])
    ranges = [["1", "2"], ["2.5", "3"]]
    self.assertEqual(found["outsideUsableRanges"], [
      {"shot": 2, "source": "plain", "shows": ["0.5", "22/15"], "usableRanges": ranges},
      {"shot": 3, "source": "plain", "shows": ["1.5", "2"], "usableRanges": ranges}])


class CutTests(CheckTestCase):
  def testEachCutIsMeasuredAgainstTheNearestBeatAndBarStart(self):
    found = self.check([shot(1, 0, 45), shot(2, 45, 12), shot(3, 57, 3), shot(4, 75, 15)])
    self.assertEqual(found["cuts"], [
      {"frame": 45, "time": "1.5", "from": [1], "to": [2], "songTime": "1.5",
        "nearestBeat": {"time": "1.5", "secondsAfter": "0", "framesAfter": "0", "isNearestFrame": True},
        "nearestBar": {"time": "1.5", "secondsAfter": "0", "framesAfter": "0", "isNearestFrame": True}},
      {"frame": 57, "time": "1.9", "from": [2], "to": [3], "songTime": "1.9",
        "nearestBeat": {"time": "2", "secondsAfter": "-0.1", "framesAfter": "-3", "isNearestFrame": False},
        "nearestBar": {"time": "1.5", "secondsAfter": "0.4", "framesAfter": "12", "isNearestFrame": False}},
      {"frame": 60, "time": "2", "from": [3], "to": [], "songTime": "2",
        "nearestBeat": {"time": "2", "secondsAfter": "0", "framesAfter": "0", "isNearestFrame": True},
        "nearestBar": {"time": "1.5", "secondsAfter": "0.5", "framesAfter": "15", "isNearestFrame": False}},
      # Two and a half seconds is as far from the bar at 1.5 as from the bar at 3.5: the earlier one is named.
      {"frame": 75, "time": "2.5", "from": [], "to": [4], "songTime": "2.5",
        "nearestBeat": {"time": "2.5", "secondsAfter": "0", "framesAfter": "0", "isNearestFrame": True},
        "nearestBar": {"time": "1.5", "secondsAfter": "1", "framesAfter": "30", "isNearestFrame": False}}])

  def testTheSongsStartMovesEveryCutAgainstTheSong(self):
    found = self.check([shot(1, 0, 45), shot(2, 45, 12)], songStart=7)
    self.assertEqual(found["cuts"], [{"frame": 45, "time": "1.5", "from": [1], "to": [2], "songTime": "19/15",
      "nearestBeat": {"time": "1.5", "secondsAfter": "-7/30", "framesAfter": "-7", "isNearestFrame": False},
      "nearestBar": {"time": "1.5", "secondsAfter": "-7/30", "framesAfter": "-7", "isNearestFrame": False}}])

  def testACutHalfAFrameFromABeatIsOnTheNearestFrame(self):
    # At 25 a second the beat at 0.5 s falls in the middle of frame 12.
    found = self.check([shot(1, 0, 12), shot(2, 12, 1), shot(3, 13, 1), shot(4, 14, 10)], frameRate="25")
    self.assertEqual([(cut["frame"], cut["nearestBeat"]) for cut in found["cuts"]], [
      (12, {"time": "0.5", "secondsAfter": "-0.02", "framesAfter": "-0.5", "isNearestFrame": True}),
      (13, {"time": "0.5", "secondsAfter": "0.02", "framesAfter": "0.5", "isNearestFrame": True}),
      (14, {"time": "0.5", "secondsAfter": "0.06", "framesAfter": "1.5", "isNearestFrame": False})])

  def testACutBeforeTheSongOrPastItsLastBeatIsMeasuredFromTheBeatThereIs(self):
    found = self.check([shot(1, 0, 3), shot(2, 3, 30)], songStart=60)
    self.assertEqual(found["cuts"][0]["nearestBeat"], {"time": "0.5", "secondsAfter": "-2.4", "framesAfter": "-72",
      "isNearestFrame": False})
    late = self.check([shot(1, 0, 3), shot(2, 3, 30)], songStart=-630)
    self.assertEqual(late["cuts"][0]["nearestBeat"], {"time": "19.5", "secondsAfter": "1.6", "framesAfter": "48",
      "isNearestFrame": False})

  def testACutIsMeasuredAgainstWhatTheSongHasAndTheResultSaysWhatThatIs(self):
    found = lambda: self.check([shot(1, 0, 45), shot(2, 45, 12)])
    told = lambda result: (result["hasSong"], result["beatMap"], result["cuts"])
    songMap.changeBeatMap(self.project, bars=[], note="counted by the editor", confirmed=True)
    self.assertEqual(told(found()), (True, {**standing, "bars": [], "note": "counted by the editor", "confirmed": True}, [{"frame": 45, "time": "1.5", "from": [1], "to": [2], "songTime": "1.5",
      "nearestBeat": {"time": "1.5", "secondsAfter": "0", "framesAfter": "0", "isNearestFrame": True}}]))
    # A song without a beat map still gives every cut its time in the song.
    songMap.changeSong(self.project, beatMap=None)
    self.assertEqual(told(found()), (True, None, [{"frame": 45, "time": "1.5", "from": [1], "to": [2], "songTime": "1.5"}]))
    os.remove(os.path.join(self.project, "song.json"))
    self.assertEqual(told(found()), (False, None, [{"frame": 45, "time": "1.5", "from": [1], "to": [2]}]))

  def testACutIsWhereWhatShowsChangesNotWhereAHiddenShotStarts(self):
    found = self.check([shot(1, 0, 30), shot(2, 30, 30, sourceIn="1")], [shot(3, 20, 20, "late")])
    self.assertEqual([(cut["frame"], cut["from"], cut["to"]) for cut in found["cuts"]], [(20, [1], [3]), (40, [3], [2])])

  def testTheNearestOfTwoEquallyNearTimesIsTheEarlier(self):
    times = [Fraction(1, 2), Fraction(1), Fraction(3, 2)]
    self.assertEqual([timelineChecks.nearest(times, Fraction(time)) for time in ("0", "0.5", "0.74", "0.75", "0.76", "9")],
      [Fraction(1, 2), Fraction(1, 2), Fraction(1, 2), Fraction(1, 2), Fraction(1), Fraction(3, 2)])


class ReuseAndLengthTests(CheckTestCase):
  def testASourceShownByMoreThanOneShotIsListedWithThePairsThatShowTheSameFrames(self):
    # Shot 1 shows frames 0 to 29 of plain, shot 2 frames 29 to 58, shot 3 frames 60 to 79.
    found = self.check([shot(1, 0, 30), shot(2, 30, 30, sourceIn="29/30"), shot(3, 60, 20, sourceIn="2"),
      shot(4, 80, 12, "late", takes=[take("late"), take("plain", "0", "b")])])
    self.assertEqual(found["reuse"], [{"source": "plain", "shots": [1, 2, 3], "showingTheSameFrames": [
      {"shots": [1, 2], "frames": 1}]}])

  def testShotsThatStepThroughOneStretchOnDifferentFramesShareNone(self):
    # At twice the speed shot 1 shows the even frames 0 to 38 and shot 2 the odd frames 1 to 39; shot 3 shows
    # frames 30 to 39, five of them even and five odd.
    found = self.check([shot(1, 0, 20, speed="2"), shot(2, 20, 20, sourceIn="1/30", speed="2"), shot(3, 40, 10, sourceIn="1")])
    self.assertEqual(found["reuse"], [{"source": "plain", "shots": [1, 2, 3], "showingTheSameFrames": [
      {"shots": [1, 3], "frames": 5}, {"shots": [2, 3], "frames": 5}]}])

  def testTheShortestAndLongestShotsAreNamedAndTheMedianIsExact(self):
    found = self.check([shot(1, 0, 30), shot(2, 30, 30, sourceIn="1"), shot(3, 60, 20, sourceIn="2"), shot(4, 80, 12, "late")])
    self.assertEqual(found["shotLengths"], {"shortest": {"frames": 12, "shots": [4]},
      "longest": {"frames": 30, "shots": [1, 2]}, "median": "25"})
    self.assertEqual(self.check([shot(1, 0, 12), shot(2, 12, 13)])["shotLengths"], {"shortest": {"frames": 12, "shots": [1]},
      "longest": {"frames": 13, "shots": [2]}, "median": "12.5"})


class ConformTests(CheckTestCase):
  def testEachWayASourceDiffersFromTheTimelineIsNamed(self):
    found = self.check([shot(1, 0, 10), shot(2, 10, 10, "ntsc"), shot(3, 20, 10, "late"), shot(4, 30, 10, "jitter"),
      shot(5, 40, 10, "wide"), shot(6, 50, 10, "turned"), shot(7, 60, 8, "tagged")])
    self.assertEqual(found["conform"], [
      {"source": "jitter", "differences": ["its rate is 360/13 and the timeline's 30", "its frame rate varies"]},
      {"source": "late", "differences": ["its rate is 24 and the timeline's 30"]},
      {"source": "ntsc", "differences": ["its rate is 30000/1001 and the timeline's 30"]},
      {"source": "tagged", "differences": ["its rate is 25 and the timeline's 30", "its primaries are tagged bt709 and "
        "the render states smpte170m, which nothing converts", "its transfer curve is tagged bt709 and the render "
        "states smpte170m, which nothing converts"]},
      {"source": "turned", "differences": ["its picture is 108x192 and the frame 192x108",
        "its shape differs from the frame's, so it is shown with bars", "it is turned 90 degrees"]},
      {"source": "wide", "differences": ["its rate is 25 and the timeline's 30",
        "its pixels are 2 times as wide as they are high"]}])

  def testASourceOfTheFramesShapeAndAnotherSizeIsScaledWithoutBars(self):
    found = self.check([shot(1, 0, 10)], size=(384, 216))
    self.assertEqual(found["conform"], [{"source": "plain", "differences": ["its picture is 192x108 and the frame 384x216"]}])


if __name__ == "__main__":
  unittest.main()
