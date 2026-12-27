import hashlib
import json
import os
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from pydantic import ValidationError

from syntheticMedia import newCache, newRoots, newTools, projectWith, standardSources, tools, watchedTools
from videoEdit import mediaCache, sourceLibrary
from videoEdit.mediaTools import MediaError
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
      "identity": {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)},
      "container": "mov,mp4,m4a,3gp,3g2,mj2",
      "video": {"stream": 0, "codec": "h264", "width": 192, "height": 108, "pixelFormat": "yuv420p", "bitDepth": 8,
        "colour": {"matrix": "unknown", "range": "unknown", "primaries": "unknown", "transfer": "unknown"},
        "sampleAspectRatio": "1", "rotation": 0, "mirrored": False, "opaque": True, "fieldOrder": "progressive",
        "frameRate": "30",
        "constantFrameRate": True, "frameCount": 90, "startTime": "0", "duration": "3"},
      "audio": {"stream": 1, "codec": "aac", "sampleRate": 48000, "channels": 1, "channelLayout": "mono", "startTime": "0",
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
    self.assertEqual(sourceLibrary.verifiedSource(tools, elsewhere, self.project, "walk")[1], self.media("plain.mp4"))

  def testTheKindFollowsFromTheStreams(self):
    kinds = {name: self.log(fileName, name).kind for fileName, name in (("plain.mp4", "walk"), ("tone.wav", "tone"),
      ("still.png", "plate"))}
    self.assertEqual(kinds, {"walk": "video", "tone": "audio", "plate": "still"})

  def testTheClipIsNotChangedByLogging(self):
    with open(self.media("plain.mp4"), "rb") as clip:
      before = clip.read()
    stamp = mediaCache.stampOf(self.media("plain.mp4"))
    self.log("plain.mp4", "walk")
    with open(self.media("plain.mp4"), "rb") as clip:
      self.assertEqual(clip.read(), before)
    self.assertEqual(mediaCache.stampOf(self.media("plain.mp4")), stamp)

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
      "frozenRuns": [{"first": 3, "last": 9}], "spikes": [], "shotChanges": [],
        "condition": {"noise": "0", "blocks": "1", "banding": "0", "flicker": "0", "drift": "0"}})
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
    for name in ("../walk", "walk/one", "", ".hidden", "walk one", "walk\n", "walk\u0661", "walk.", "nul", "COM1.take"):
      self.assertEqual(self.refusal(lambda: self.log("plain.mp4", name)), "a source's name is letters, digits, dots, "
        "hyphens and underscores, at most 100 of them, starting with a letter or digit, not ending with a dot, and not a device name of "
        f"Windows such as NUL, got {name!r}")

  def testNamesThatWindowsWouldFoldIntoOneFolderCannotBothBeLogged(self):
    self.log("plain.mp4", "take1")
    self.assertEqual(self.refusal(lambda: self.log("ntsc.mp4", "take1.")), "a source's name is letters, digits, dots, "
      "hyphens and underscores, at most 100 of them, starting with a letter or digit, not ending with a dot, and not a device name of "
      "Windows such as NUL, got 'take1.'")
    self.assertEqual(sourceLibrary.loggedNames(self.project), ["take1"])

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
        "frozenRuns": [{"first": 80, "last": 90}], "spikes": [], "shotChanges": [],
        "condition": {"noise": "0", "blocks": "1", "banding": "0", "flicker": "0", "drift": "0"}})
    self.assertEqual(problemsOf(raised.exception), "value: Value error, the analysis names a frame outside the clip, "
      "which has frames 0 to 89")

  def testAnUnknownSourceIsRefused(self):
    self.assertEqual(self.refusal(lambda: sourceLibrary.loadSource(self.project, "walk")),
      f"no source named walk is logged in {self.project}")


class RefusedFileTests(unittest.TestCase):
  def setUp(self):
    self.holder = projectWith("damaged.mp4", "twoSounds.mkv")
    self.project = self.holder.name

  def tearDown(self):
    self.holder.cleanup()

  def log(self, fileName, name, **chosen):
    return sourceLibrary.logSource(tools, newRoots(), self.project, os.path.join(self.project, "media", fileName), name,
      False, **chosen)

  def testAFileFFmpegReportsErrorsInIsNotLogged(self):
    with self.assertRaises(MediaError) as raised:
      self.log("damaged.mp4", "take")
    self.assertRegex(str(raised.exception), r"\Affmpeg\.exe reported [0-9]+ errors, so what it read cannot be trusted")
    self.assertEqual((sourceLibrary.loggedNames(self.project), os.path.exists(os.path.join(self.project, "sources"))),
      ([], False))

  def testAFileWithTwoSoundsIsLoggedOnlyWithOneOfThemNamed(self):
    with self.assertRaises(MediaError) as raised:
      self.log("twoSounds.mkv", "capture")
    self.assertEqual(str(raised.exception), f"{os.path.join(self.project, 'media', 'twoSounds.mkv')} has 2 audio "
      "streams (stream 1 aac \"game\", stream 2 aac \"microphone\"); name the one to use as audioStream")
    self.assertEqual(sourceLibrary.loggedNames(self.project), [])
    entry = self.log("twoSounds.mkv", "capture", audioStream=2)
    self.assertEqual((entry.kind, entry.measured.video.stream, entry.measured.audio.stream,
      entry.measured.audio.sampleRate), ("video", 0, 2, 44100))


class AsLoggedTests(LibraryTestCase):
  """A look at a logged clip checks that its file holds the content that was logged. The project's files say what
  the content is; this machine's media cache says which files it has already read whole."""

  def setUp(self):
    super().setUp()
    self.log("plain.mp4", "walk")
    self.logged = self.entryFile("walk")["measured"]["identity"]

  def testAnUnchangedClipIsReturnedWithItsPathAndFrameTimes(self):
    entry, path, frameTimes = self.verified("walk")
    self.assertEqual((path, entry.file.path, frameTimes.count, frameTimes.duration),
      (self.media("plain.mp4"), "media/plain.mp4", 90, Fraction(3)))

  def testALookAtALoggedClipStartsNeitherFFprobeNorFFmpeg(self):
    runs = []
    _, _, frameTimes = sourceLibrary.verifiedSource(watchedTools(runs), self.roots, self.project, "walk")
    self.assertEqual((runs, frameTimes.count), ([], 90))

  def testAClipWrittenAgainWithTheSameContentIsAcceptedAtItsNewModifiedTime(self):
    before = mediaCache.stampOf(self.media("plain.mp4"))
    with open(self.media("plain.mp4"), "rb") as clip:
      content = clip.read()
    while mediaCache.stampOf(self.media("plain.mp4")) == before:
      with open(self.media("plain.mp4"), "wb") as clip:
        clip.write(content)
    self.assertEqual(self.verified("walk")[1], self.media("plain.mp4"))
    self.assertEqual(tools.cache.contentOf(self.media("plain.mp4")), (self.logged["sha256"], self.logged["size"]))

  def testAMachineThatNeverSawTheClipHashesItAndMeasuresItsFramesIntoItsOwnCache(self):
    elsewhere, runs = newTools(), []
    watched = watchedTools(runs)
    watched.cache = elsewhere.cache
    _, _, frameTimes = sourceLibrary.verifiedSource(watched, self.roots, self.project, "walk")
    self.assertEqual(([program for program, _ in runs], frameTimes.count, frameTimes.keyframes),
      (["ffprobe.exe", "ffmpeg.exe"], 90, (0, 15360, 30720)))
    self.assertEqual(elsewhere.cache.contentOf(self.media("plain.mp4")), (self.logged["sha256"], self.logged["size"]))
    again = []
    watched = watchedTools(again)
    watched.cache = elsewhere.cache
    sourceLibrary.verifiedSource(watched, self.roots, self.project, "walk")
    self.assertEqual(again, [])

  def testOtherContentIsRefusedWithBothHashesAndSizes(self):
    shutil.copyfile(self.media("ntsc.mp4"), self.media("plain.mp4"))
    with open(self.media("ntsc.mp4"), "rb") as clip:
      other = clip.read()
    self.assertEqual(self.refusal(lambda: self.verified("walk")), f"{self.media('plain.mp4')} does not hold what was "
      f"logged as walk: that had the SHA-256 {self.logged['sha256']} and {self.logged['size']} bytes, and this has "
      f"{hashlib.sha256(other).hexdigest()} and {len(other)} bytes; log it again with replace")

  def testOtherContentBehindAnUnchangedSizeAndModifiedTimeIsNotSeenUntilAFullHash(self):
    # The one thing a look does not catch, and the reason a final render reads every source whole: a program that
    # changes a file's bytes and puts its modified time back.
    moment = os.stat(self.media("plain.mp4")).st_mtime_ns
    with open(self.media("plain.mp4"), "r+b") as clip:
      clip.seek(self.logged["size"] - 1)
      lastByte = clip.read(1)[0]
      clip.seek(self.logged["size"] - 1)
      clip.write(bytes([lastByte ^ 255]))
    os.utime(self.media("plain.mp4"), ns=(moment, moment))
    self.assertEqual(self.verified("walk")[1], self.media("plain.mp4"))
    self.assertNotEqual(mediaCache.hashOf(self.media("plain.mp4")), self.logged["sha256"])

  def testAClipThatIsGoneIsRefused(self):
    os.remove(self.media("plain.mp4"))
    self.assertEqual(self.refusal(lambda: self.verified("walk")),
      f"{self.media('plain.mp4')}, logged as walk, is not there")

  def testAnAudioSourceHasNoFrameTimes(self):
    self.log("tone.wav", "tone")
    self.assertIsNone(self.verified("tone")[2])


class MediaCacheTests(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.cache = newCache()
    self.file = os.path.join(self.holder.name, "clip.bin")
    with open(self.file, "wb") as clip:
      clip.write(b"reel" * 1000)
    self.sha256 = hashlib.sha256(b"reel" * 1000).hexdigest()

  def tearDown(self):
    self.holder.cleanup()

  def testAFileIsHashedOnceAndKnownAfterThatByItsSizeAndModifiedTime(self):
    self.assertEqual(self.cache.contentOf(self.file), (self.sha256, 4000))
    self.assertEqual(self.cache.run("SELECT path, size, modifiedNanoseconds, sha256 FROM verifiedFiles", ()),
      [(os.path.normcase(self.file), 4000, os.stat(self.file).st_mtime_ns, self.sha256)])

  def testAFileWhoseSizeChangedIsHashedAgain(self):
    self.cache.contentOf(self.file)
    with open(self.file, "ab") as clip:
      clip.write(b"more")
    self.assertEqual(self.cache.contentOf(self.file), (hashlib.sha256(b"reel" * 1000 + b"more").hexdigest(), 4004))

  def testFrameTimesAreKeptByContentStreamAndWhatMeasuredThem(self):
    self.cache.storeFrameTimes(self.sha256, 0, "ffmpeg 9.1, frame rule 1", {"timestamps": [0, 512, 1024]})
    self.assertEqual(self.cache.frameTimes(self.sha256, 0, "ffmpeg 9.1, frame rule 1"), {"timestamps": [0, 512, 1024]})
    self.assertEqual([self.cache.frameTimes(self.sha256, 1, "ffmpeg 9.1, frame rule 1"),
      self.cache.frameTimes(self.sha256, 0, "ffmpeg 9.2, frame rule 1"),
      self.cache.frameTimes("0" * 64, 0, "ffmpeg 9.1, frame rule 1")], [None, None, None])

  def testManyThreadsAndASecondCacheOnTheSameFileAgree(self):
    other = type(self.cache)(self.cache.path)
    files = []
    for number in range(24):
      files.append(os.path.join(self.holder.name, f"clip{number}.bin"))
      with open(files[-1], "wb") as clip:
        clip.write(bytes([number]) * 5000)
    with ThreadPoolExecutor(max_workers=12) as pool:
      found = list(pool.map(lambda place: (self.cache if place % 2 else other).contentOf(files[place // 2]), range(48)))
    self.assertEqual(found, [(hashlib.sha256(bytes([place // 2]) * 5000).hexdigest(), 5000) for place in range(48)])
    self.assertEqual(self.cache.run("SELECT COUNT(*) FROM verifiedFiles", ()), [(24,)])

  def testACacheFileThatIsNotADatabaseIsRefusedByName(self):
    path = os.path.join(self.holder.name, "broken.sqlite3")
    with open(path, "wb") as broken:
      broken.write(b"not a database, and long enough to be read as a header of one" * 4)
    with self.assertRaises(MediaError) as raised:
      type(self.cache)(path)
    self.assertEqual(str(raised.exception), f"this machine's media cache {path} cannot be used: file is not a database")


if __name__ == "__main__":
  unittest.main()
