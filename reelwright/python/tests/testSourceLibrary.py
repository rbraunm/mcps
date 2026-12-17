import hashlib
import json
import os
import shutil
import unittest
from fractions import Fraction

from pydantic import ValidationError

from syntheticMedia import projectWith, standardSources, tools
from videoEdit import sourceLibrary
from videoEdit.projectFiles import ProjectError, problemsOf


class LibraryTests(unittest.TestCase):
  def setUp(self):
    self.holder = projectWith("plain.mp4", "ntsc.mp4", "tone.wav", "still.png")
    self.project = self.holder.name

  def tearDown(self):
    self.holder.cleanup()

  def media(self, fileName):
    return os.path.join(self.project, "media", fileName)

  def entryFile(self, name):
    with open(os.path.join(self.project, "sources", f"{name}.json"), encoding="utf-8") as entry:
      return json.load(entry)

  def log(self, fileName, name, replace=False):
    return sourceLibrary.logSource(tools, self.project, self.media(fileName), name, replace)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def testLoggingWritesTheMeasuredEntryWithItsPathRelativeToTheProject(self):
    self.log("plain.mp4", "walk")
    with open(self.media("plain.mp4"), "rb") as clip:
      content = clip.read()
    self.assertEqual(self.entryFile("walk"), {"file": "media/plain.mp4", "measured": {
      "identity": {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)},
      "container": "mov,mp4,m4a,3gp,3g2,mj2",
      "video": {"codec": "h264", "width": 192, "height": 108, "pixelFormat": "yuv420p", "sampleAspectRatio": "1",
        "rotation": 0, "fieldOrder": "progressive", "frameRate": "30", "constantFrameRate": True, "frameCount": 90,
        "startTime": "0", "duration": "3"},
      "audio": {"codec": "aac", "sampleRate": 48000, "channels": 1, "channelLayout": "mono", "startTime": "0",
        "duration": "3"}},
      "description": "", "tags": [], "usableRanges": []})

  def testAClipOutsideTheProjectKeepsItsFullPath(self):
    outside = os.path.join(standardSources(), "plain.mp4")
    sourceLibrary.logSource(tools, self.project, outside, "walk", False)
    self.assertEqual(self.entryFile("walk")["file"], outside.replace("\\", "/"))
    self.assertEqual(sourceLibrary.mediaPath(self.project, sourceLibrary.loadSource(self.project, "walk")), outside)

  def testTheKindFollowsFromTheStreams(self):
    kinds = {name: self.log(fileName, name).kind for fileName, name in (("plain.mp4", "walk"), ("tone.wav", "tone"),
      ("still.png", "plate"))}
    self.assertEqual(kinds, {"walk": "video", "tone": "audio", "plate": "still"})

  def testTheClipIsNotChangedByLogging(self):
    with open(self.media("plain.mp4"), "rb") as clip:
      before = clip.read()
    modified = os.path.getmtime(self.media("plain.mp4"))
    self.log("plain.mp4", "walk")
    with open(self.media("plain.mp4"), "rb") as clip:
      self.assertEqual(clip.read(), before)
    self.assertEqual(os.path.getmtime(self.media("plain.mp4")), modified)

  def testANameAlreadyLoggedIsRefusedAndSaysWhetherTheFileIsTheSame(self):
    self.log("plain.mp4", "walk")
    self.assertEqual(self.refusal(lambda: self.log("plain.mp4", "walk")), "a source named walk is already logged, "
      "from the same file (media/plain.mp4); replace must be set to measure it again")
    self.assertEqual(self.refusal(lambda: self.log("ntsc.mp4", "walk")), "a source named walk is already logged, "
      "from a different file (media/plain.mp4); replace must be set to measure it again")

  def testReplaceMeasuresAgainAndKeepsWhatWasJudged(self):
    self.log("plain.mp4", "walk")
    sourceLibrary.annotateSource(self.project, "walk", "a walk by the river", ["river"],
      [{"start": "0.5", "end": "2", "note": "steady"}])
    self.log("ntsc.mp4", "walk", replace=True)
    entry = self.entryFile("walk")
    self.assertEqual((entry["file"], entry["measured"]["video"]["frameRate"]), ("media/ntsc.mp4", "30000/1001"))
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
    self.assertEqual(self.refusal(lambda: sourceLibrary.logSource(tools, self.project, "media/plain.mp4", "walk",
      False)), "the clip must be given by its full path, got 'media/plain.mp4'")

  def testAnnotatingReplacesWhatWasJudgedAndLeavesWhatWasMeasured(self):
    self.log("plain.mp4", "walk")
    measured = self.entryFile("walk")["measured"]
    sourceLibrary.annotateSource(self.project, "walk", "first", ["a", "b"], [{"start": "0", "end": "1", "note": ""}])
    sourceLibrary.annotateSource(self.project, "walk", "second", [], [{"start": "1/30", "end": "3", "note": "all"}])
    self.assertEqual(self.entryFile("walk"), {"file": "media/plain.mp4", "measured": measured,
      "description": "second", "tags": [], "usableRanges": [{"start": "1/30", "end": "3", "note": "all"}]})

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

  def testAnUnknownSourceIsRefused(self):
    self.assertEqual(self.refusal(lambda: sourceLibrary.loadSource(self.project, "walk")),
      f"no source named walk is logged in {self.project}")

  def testASourceWhoseFileChangedSinceItWasLoggedIsRefused(self):
    self.log("plain.mp4", "walk")
    shutil.copyfile(self.media("ntsc.mp4"), self.media("plain.mp4"))
    self.assertEqual(self.refusal(lambda: sourceLibrary.verifiedSource(tools, self.project, "walk")),
      f"{self.media('plain.mp4')} is not the file logged as walk: its content has changed; log it again with replace "
      "if the change is meant")

  def testASourceWhoseFileIsUnchangedIsReturnedWithItsFrameTimes(self):
    self.log("plain.mp4", "walk")
    entry, path, frameTimes = sourceLibrary.verifiedSource(tools, self.project, "walk")
    self.assertEqual((path, entry.file, frameTimes.count, frameTimes.duration),
      (self.media("plain.mp4"), "media/plain.mp4", 90, Fraction(3)))

  def testASourceWhoseFileIsGoneIsRefused(self):
    self.log("plain.mp4", "walk")
    os.remove(self.media("plain.mp4"))
    self.assertEqual(self.refusal(lambda: sourceLibrary.verifiedSource(tools, self.project, "walk")),
      f"{self.media('plain.mp4')}, logged as walk, is not there")

  def testAnAudioSourceHasNoFrameTimes(self):
    self.log("tone.wav", "tone")
    self.assertIsNone(sourceLibrary.verifiedSource(tools, self.project, "tone")[2])


if __name__ == "__main__":
  unittest.main()
