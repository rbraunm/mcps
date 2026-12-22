import hashlib
import json
import os
import shutil
import unittest
from fractions import Fraction

from pydantic import ValidationError

from syntheticMedia import newRoots, projectWith, standardSources, tools
from videoEdit import sourceLibrary, sourceProbe
from videoEdit.projectFiles import ProjectError, problemsOf


class LibraryTestCase(unittest.TestCase):
  def setUp(self):
    self.holder = projectWith("plain.mp4", "ntsc.mp4", "tone.wav", "still.png")
    self.project = self.holder.name
    self.roots = newRoots(standard=standardSources())

  def tearDown(self):
    self.holder.cleanup()

  def media(self, fileName):
    return os.path.join(self.project, "media", fileName)

  def entryFile(self, name):
    with open(os.path.join(self.project, "sources", f"{name}.json"), encoding="utf-8") as entry:
      return json.load(entry)

  def log(self, fileName, name, replace=False):
    return sourceLibrary.logSource(tools, self.roots, self.project, self.media(fileName), name, replace)

  def verified(self, name):
    return sourceLibrary.verifiedSource(tools, self.roots, self.project, name)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)


class LibraryTests(LibraryTestCase):
  def testLoggingWritesTheMeasuredEntryWithItsFileNamedUnderTheProjectRoot(self):
    self.log("plain.mp4", "walk")
    with open(self.media("plain.mp4"), "rb") as clip:
      content = clip.read()
    self.assertEqual(self.entryFile("walk"), {"file": {"root": "project", "path": "media/plain.mp4"}, "measured": {
      "identity": {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content),
        "modified": sourceProbe.stampOf(self.media("plain.mp4"))[1]},
      "container": "mov,mp4,m4a,3gp,3g2,mj2",
      "video": {"codec": "h264", "width": 192, "height": 108, "pixelFormat": "yuv420p", "bitDepth": 8,
        "colour": {"matrix": "unknown", "range": "unknown", "primaries": "unknown", "transfer": "unknown"},
        "sampleAspectRatio": "1", "rotation": 0, "fieldOrder": "progressive", "frameRate": "30",
        "constantFrameRate": True, "frameCount": 90, "startTime": "0", "duration": "3"},
      "audio": {"codec": "aac", "sampleRate": 48000, "channels": 1, "channelLayout": "mono", "startTime": "0",
        "duration": "3"}},
      "analysis": None, "sync": None, "description": "", "tags": [], "usableRanges": []})

  def testAClipUnderAMediaRootIsNamedByRootAndPathAndHoldsNoFolderOfThisMachine(self):
    outside = os.path.join(standardSources(), "plain.mp4")
    sourceLibrary.logSource(tools, self.roots, self.project, outside, "walk", False)
    self.assertEqual(self.entryFile("walk")["file"], {"root": "standard", "path": "plain.mp4"})
    with open(os.path.join(self.project, "sources", "walk.json"), encoding="utf-8") as entry:
      self.assertNotIn(os.path.basename(standardSources()), entry.read())
    self.assertEqual(self.verified("walk")[1], outside)

  def testAClipUnderNoRootIsRefused(self):
    outside = os.path.join(standardSources(), "plain.mp4")
    bare = newRoots()
    self.assertEqual(self.refusal(lambda: sourceLibrary.logSource(tools, bare, self.project, outside, "walk", False)),
      f"{outside} lies neither in the project nor under a media root of this machine; {bare.path} maps []")

  def testALoggedClipIsFoundThroughAnotherMachinesMappingOfItsRoot(self):
    sourceLibrary.logSource(tools, self.roots, self.project, os.path.join(standardSources(), "plain.mp4"), "walk",
      False)
    elsewhere = newRoots(standard=os.path.join(self.project, "media"))
    os.utime(self.media("plain.mp4"), ns=(os.stat(os.path.join(standardSources(), "plain.mp4")).st_mtime_ns,) * 2)
    self.assertEqual(sourceLibrary.verifiedSource(tools, elsewhere, self.project, "walk")[1], self.media("plain.mp4"))

  def testTheKindFollowsFromTheStreams(self):
    kinds = {name: self.log(fileName, name).kind for fileName, name in (("plain.mp4", "walk"), ("tone.wav", "tone"),
      ("still.png", "plate"))}
    self.assertEqual(kinds, {"walk": "video", "tone": "audio", "plate": "still"})

  def testTheClipIsNotChangedByLogging(self):
    with open(self.media("plain.mp4"), "rb") as clip:
      before = clip.read()
    stamp = sourceProbe.stampOf(self.media("plain.mp4"))
    self.log("plain.mp4", "walk")
    with open(self.media("plain.mp4"), "rb") as clip:
      self.assertEqual(clip.read(), before)
    self.assertEqual(sourceProbe.stampOf(self.media("plain.mp4")), stamp)

  def testANameAlreadyLoggedIsRefusedAndSaysWhetherTheContentIsTheSame(self):
    self.log("plain.mp4", "walk")
    self.assertEqual(self.refusal(lambda: self.log("plain.mp4", "walk")), "a source named walk is already logged, "
      "from a file with the same content (project: media/plain.mp4); replace must be set to measure it again")
    self.assertEqual(self.refusal(lambda: self.log("ntsc.mp4", "walk")), "a source named walk is already logged, "
      "from a file with other content (project: media/plain.mp4); replace must be set to measure it again")

  def testReplaceMeasuresAgainKeepsWhatWasJudgedAndDropsTheAnalysis(self):
    self.log("plain.mp4", "walk")
    sourceLibrary.annotateSource(self.project, "walk", "a walk by the river", ["river"],
      [{"start": "0.5", "end": "2", "note": "steady"}])
    settings = {"blackLevel": 32, "blackShare": "98", "frozenDifference": "0.1", "minimumFrozenFrames": 3,
      "spikeRatio": "4", "spikeFloor": "2", "shotChangeScore": "10"}
    sourceLibrary.changeSource(self.project, "walk", analysis={"settings": settings, "blackRuns": [],
      "frozenRuns": [{"first": 3, "last": 9}], "spikes": [], "shotChanges": []})
    self.log("ntsc.mp4", "walk", replace=True)
    entry = self.entryFile("walk")
    self.assertEqual((entry["file"], entry["measured"]["video"]["frameRate"], entry["analysis"]),
      ({"root": "project", "path": "media/ntsc.mp4"}, "30000/1001", None))
    self.assertEqual((entry["description"], entry["tags"], entry["usableRanges"]),
      ("a walk by the river", ["river"], [{"start": "0.5", "end": "2", "note": "steady"}]))

  def testANameThatDiffersOnlyByLetterCaseIsRefused(self):
    self.log("plain.mp4", "walk")
    self.assertEqual(self.refusal(lambda: self.log("ntsc.mp4", "Walk")),
      "a source named walk is already logged; names differ by more than letter case")

  def testANameThatCouldLeaveTheSourcesFolderIsRefused(self):
    for name in ("../walk", "walk/one", "", ".hidden", "walk one"):
      self.assertEqual(self.refusal(lambda: self.log("plain.mp4", name)), "a source name is letters, digits, dots, "
        f"hyphens and underscores, starting with a letter or digit, got {name!r}")

  def testAClipGivenByARelativePathIsRefused(self):
    self.assertEqual(self.refusal(lambda: sourceLibrary.logSource(tools, self.roots, self.project, "media/plain.mp4",
      "walk", False)), "the clip must be given by its full path, got 'media/plain.mp4'")

  def testAnnotatingReplacesWhatWasJudgedAndLeavesWhatWasMeasured(self):
    self.log("plain.mp4", "walk")
    before = self.entryFile("walk")
    sourceLibrary.annotateSource(self.project, "walk", "first", ["a", "b"], [{"start": "0", "end": "1", "note": ""}])
    sourceLibrary.annotateSource(self.project, "walk", "second", [], [{"start": "1/30", "end": "3", "note": "all"}])
    self.assertEqual(self.entryFile("walk"), {**before, "description": "second", "tags": [],
      "usableRanges": [{"start": "1/30", "end": "3", "note": "all"}]})

  def testAUsableRangeOutsideTheClipIsRefusedAndNothingIsWritten(self):
    self.log("plain.mp4", "walk")
    before = self.entryFile("walk")
    for usable in ({"start": "2", "end": "3.5", "note": ""}, {"start": "2", "end": "2", "note": ""},
        {"start": "-1", "end": "2", "note": ""}):
      with self.assertRaises(ValidationError) as raised:
        sourceLibrary.annotateSource(self.project, "walk", "", [], [usable])
      self.assertEqual(problemsOf(raised.exception), f"value: Value error, the usable range {usable['start']} to "
        f"{usable['end']} is not inside the clip, which runs from 0 to 3")
    self.assertEqual(self.entryFile("walk"), before)

  def testAnEntryEditedIntoSomethingElseFailsWhenRead(self):
    self.log("plain.mp4", "walk")
    path = os.path.join(self.project, "sources", "walk.json")
    entry = self.entryFile("walk")
    entry["measured"]["video"]["frameCount"] = "90"
    entry["rating"] = 5
    with open(path, "w", encoding="utf-8") as entryFile:
      json.dump(entry, entryFile)
    self.assertEqual(self.refusal(lambda: sourceLibrary.loadSource(self.project, "walk")), f"{path} is not valid: "
      "rating: Extra inputs are not permitted; measured.video.frameCount: Input should be a valid integer")

  def testAnAnalysisNamingAFrameOutsideTheClipFailsWhenWritten(self):
    self.log("plain.mp4", "walk")
    settings = {"blackLevel": 32, "blackShare": "98", "frozenDifference": "0.1", "minimumFrozenFrames": 3,
      "spikeRatio": "4", "spikeFloor": "2", "shotChangeScore": "10"}
    with self.assertRaises(ValidationError) as raised:
      sourceLibrary.changeSource(self.project, "walk", analysis={"settings": settings, "blackRuns": [],
        "frozenRuns": [{"first": 80, "last": 90}], "spikes": [], "shotChanges": []})
    self.assertEqual(problemsOf(raised.exception), "value: Value error, the analysis names a frame outside the clip, "
      "which has frames 0 to 89")

  def testAnUnknownSourceIsRefused(self):
    self.assertEqual(self.refusal(lambda: sourceLibrary.loadSource(self.project, "walk")),
      f"no source named walk is logged in {self.project}")


class AsLoggedTests(LibraryTestCase):
  """A look at a logged clip checks its size and modified time against the log, and never reads its content."""

  def setUp(self):
    super().setUp()
    self.log("plain.mp4", "walk")
    self.logged = self.entryFile("walk")["measured"]["identity"]

  def testAnUnchangedClipIsReturnedWithItsPathAndFrameTimes(self):
    entry, path, frameTimes = self.verified("walk")
    self.assertEqual((path, entry.file.path, frameTimes.count, frameTimes.duration),
      (self.media("plain.mp4"), "media/plain.mp4", 90, Fraction(3)))

  def testAClipOfAnotherSizeIsRefusedWithBothSizesAndTimes(self):
    shutil.copyfile(self.media("ntsc.mp4"), self.media("plain.mp4"))
    size, modified = sourceProbe.stampOf(self.media("plain.mp4"))
    self.assertEqual(self.refusal(lambda: self.verified("walk")), f"{self.media('plain.mp4')} is not as it was when "
      f"logged as walk: it had {self.logged['size']} bytes modified {self.logged['modified']} and now has {size} bytes "
      f"modified {modified}; log it again with replace")

  def testAClipWrittenAgainWithTheSameContentIsRefusedForItsModifiedTime(self):
    moment = os.stat(self.media("plain.mp4")).st_mtime_ns + 2_000_000_000
    os.utime(self.media("plain.mp4"), ns=(moment, moment))
    modified = sourceProbe.stampOf(self.media("plain.mp4"))[1]
    self.assertNotEqual(modified, self.logged["modified"])
    self.assertEqual(self.refusal(lambda: self.verified("walk")), f"{self.media('plain.mp4')} is not as it was when "
      f"logged as walk: it had {self.logged['size']} bytes modified {self.logged['modified']} and now has "
      f"{self.logged['size']} bytes modified {modified}; log it again with replace")

  def testOtherContentOfTheSameSizeAndTimeIsNotNoticedUntilAFullHash(self):
    moment = os.stat(self.media("plain.mp4")).st_mtime_ns
    with open(self.media("plain.mp4"), "r+b") as clip:
      clip.seek(self.logged["size"] - 1)
      lastByte = clip.read(1)[0]
      clip.seek(self.logged["size"] - 1)
      clip.write(bytes([lastByte ^ 255]))
    os.utime(self.media("plain.mp4"), ns=(moment, moment))
    self.assertEqual(self.verified("walk")[1], self.media("plain.mp4"))
    self.assertNotEqual(sourceProbe.hashOf(self.media("plain.mp4")), self.logged["sha256"])

  def testAClipThatIsGoneIsRefused(self):
    os.remove(self.media("plain.mp4"))
    self.assertEqual(self.refusal(lambda: self.verified("walk")),
      f"{self.media('plain.mp4')}, logged as walk, is not there")

  def testAnAudioSourceHasNoFrameTimes(self):
    self.log("tone.wav", "tone")
    self.assertIsNone(self.verified("tone")[2])


if __name__ == "__main__":
  unittest.main()
