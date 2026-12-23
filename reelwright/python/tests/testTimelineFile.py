import json
import os
import subprocess
import sys
import textwrap
import unittest
from fractions import Fraction

from pydantic import ValidationError

from plainLayers import noTransform, plainMix, plainShot, plainTrack
from syntheticMedia import projectWith
from videoEdit import timelineEdits as edits
from videoEdit.blendModes import blendModes
from videoEdit.projectFiles import ProjectError, problemsOf
from videoEdit.timelineModel import (changeTimeline, copyTimeline, createTimeline, loadTimeline, timelineNames,
  timelinePath)

take = {"name": "a", "source": "walk", "timeline": None, "title": None, "fill": None, "synced": False, "sourceIn": "1.5", "rejected": False, "note": ""}
shot = {"shot": 1, "start": 0, "length": 24, "speed": "1", "takes": [take], "active": "a", **plainShot}
valid = {"frameRate": "24", "width": 192, "height": 108, "songStart": 0, "nextShot": 3,
  "tracks": [{"name": "V1", **plainTrack, "entries": [shot, {**shot, "shot": 2, "start": 24}]}], **plainMix}


def changed(content, path, value):
  """A copy of a timeline's content with the value at a path of keys and indexes replaced."""
  copy = json.loads(json.dumps(content))
  holder = copy
  for key in path[:-1]:
    holder = holder[key]
  holder[path[-1]] = value
  return copy


firstShot = ("tracks", 0, "entries", 0)
key = lambda frame, value: {"frame": frame, "value": value, "interpolation": "linear", "bezier": None}
firstTake = (*firstShot, "takes", 0)


class TimelineFileTestCase(unittest.TestCase):
  def setUp(self):
    self.holder = projectWith()
    self.project = self.holder.name
    self.path = os.path.join(self.project, "timelines", "main.json")

  def tearDown(self):
    self.holder.cleanup()

  def write(self, content):
    os.makedirs(os.path.dirname(self.path), exist_ok=True)
    with open(self.path, "w", encoding="utf-8", newline="\n") as timelineFile:
      json.dump(content, timelineFile)

  def stored(self):
    with open(self.path, "rb") as timelineFile:
      return timelineFile.read()

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)


class CreateTests(TimelineFileTestCase):
  def testANewTimelineIsWrittenWholeAsIndentedJSON(self):
    createTimeline(self.project, "main", Fraction(30000, 1001), 1920, 1080, -744)
    self.assertEqual(self.stored().decode("ascii"), textwrap.dedent("""\
      {
        "frameRate": "30000/1001",
        "width": 1920,
        "height": 1080,
        "songStart": -744,
        "nextShot": 1,
        "tracks": [],
        "soundTracks": [],
        "songGain": "0",
        "ducking": null,
        "loudness": null,
        "outputs": []
      }
      """))
    self.assertEqual(timelinePath(self.project, "main"), self.path)

  def testATimelineIsCreatedOnceWhateverTheLetterCase(self):
    createTimeline(self.project, "main", Fraction(24), 192, 108, 0)
    before = self.stored()
    for name, taken in (("main", "main"), ("Main", "main")):
      self.assertEqual(self.refusal(lambda: createTimeline(self.project, name, Fraction(25), 320, 180, 0)),
        f"the project already has a timeline named {taken}")
    self.assertEqual((self.stored(), timelineNames(self.project)), (before, ["main"]))

  def testAFrameRateOrSizeNothingRendersIsRefusedAndNothingWritten(self):
    for rate, width, height, problem in (
        ("1/2", 192, 108, "a timeline's frame rate is 1 to 240 frames a second, as a fraction with a numerator of at "
          "most 2147483647, got 0.5"),
        ("241", 192, 108, "a timeline's frame rate is 1 to 240 frames a second, as a fraction with a numerator of at "
          "most 2147483647, got 241"),
        ("4294967296/178956971", 192, 108, "a timeline's frame rate is 1 to 240 frames a second, as a fraction with a "
          "numerator of at most 2147483647, got 4294967296/178956971"),
        ("24", 191, 108, "a timeline's width and height are even, from 64 to 8192 pixels, got 191 by 108"),
        ("24", 192, 62, "a timeline's width and height are even, from 64 to 8192 pixels, got 192 by 62"),
        ("24", 8194, 108, "a timeline's width and height are even, from 64 to 8192 pixels, got 8194 by 108"),
        ("24", 8192, 4368, "a timeline's frame holds at most 139264 blocks of 16 by 16 pixels, the most H.264 has a "
          "level for, as 8192 by 4320 does; 8192 by 4368 holds 139776"),
        ("24", 8192, 8192, "a timeline's frame holds at most 139264 blocks of 16 by 16 pixels, the most H.264 has a "
          "level for, as 8192 by 4320 does; 8192 by 8192 holds 262144")):
      with self.assertRaises(ValidationError) as raised:
        createTimeline(self.project, "main", Fraction(rate), width, height, 0)
      self.assertEqual(problemsOf(raised.exception), f"value: Value error, {problem}")
    self.assertFalse(os.path.exists(self.path))

  def testACopyHoldsTheSameCutUnderAnotherName(self):
    self.write(valid)
    copyTimeline(self.project, "main", "alternate")
    with open(os.path.join(self.project, "timelines", "alternate.json"), encoding="utf-8") as copy:
      self.assertEqual(json.load(copy), valid)
    self.assertEqual(timelineNames(self.project), ["alternate", "main"])
    self.assertEqual(self.refusal(lambda: copyTimeline(self.project, "main", "Alternate")),
      "the project already has a timeline named alternate")
    self.assertEqual(self.refusal(lambda: copyTimeline(self.project, "other", "third")),
      "the project has no timeline named other; it has ['alternate', 'main']")


class ReadTests(TimelineFileTestCase):
  def testAValidFileReadsAsItsTracksShotsAndTakes(self):
    self.write(valid)
    cut = loadTimeline(self.project, "main")
    self.assertEqual((cut.frameRate, cut.length, [(entry.shot, entry.start, entry.end, entry.speed,
      entry.activeTake.sourceIn) for entry in cut.entries]), (Fraction(24), 48,
      [(1, 0, 24, Fraction(1), Fraction(3, 2)), (2, 24, 48, Fraction(1), Fraction(3, 2))]))

  def testATimelineIsReadByItsExactName(self):
    self.write(valid)
    for name in ("Main", "other"):
      self.assertEqual(self.refusal(lambda: loadTimeline(self.project, name)),
        f"the project has no timeline named {name}; it has ['main']")

  def testTimesOfTheTimelineAndTheSong(self):
    self.write(changed(valid, ("songStart",), -36))
    cut = loadTimeline(self.project, "main")
    self.assertEqual((cut.timeOf(30), cut.songTimeOf(30), cut.frameAt(Fraction("1.26")), cut.frameAt(Fraction(31, 24))),
      (Fraction(5, 4), Fraction(11, 4), 30, 31))

  def testAFileThatDoesNotHoldAValidTimelineIsRefusedWithTheFieldNamed(self):
    synced = {**take, "synced": True, "sourceIn": None}
    cases = (
      (changed(valid, ("colour",), "bt709"), "colour: Extra inputs are not permitted"),
      (changed(valid, (*firstShot, "speed"), 1), "tracks.0.entries.0.speed.number: Value error, a time is text holding "
        "seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got 1"),
      (changed(valid, (*firstShot, "start"), "0"), "tracks.0.entries.0.start: Input should be a valid integer"),
      (changed(valid, (*firstShot, "length"), 30), "value: Value error, on track V1 shot 2 starts at frame 24, before "
        "shot 1 ends at frame 30; a track's entries are in order and do not overlap"),
      (changed(valid, (*firstShot, "length"), 0), "tracks.0.entries.0: Value error, shot 1 must start at frame 0 or "
        "later, last at least one frame and end by frame 20736000, the most a timeline runs for; it starts at 0 and "
        "lasts 0"),
      (changed(valid, (*firstShot, "start"), -1), "tracks.0.entries.0: Value error, shot 1 must start at frame 0 or "
        "later, last at least one frame and end by frame 20736000, the most a timeline runs for; it starts at -1 and "
        "lasts 24"),
      (changed(valid, ("tracks", 0, "entries", 1, "length"), 10 ** 400), "tracks.0.entries.1: Value error, shot 2 must "
        "start at frame 0 or later, last at least one frame and end by frame 20736000, the most a timeline runs for; "
        f"it starts at 24 and lasts {10 ** 400}"),
      (changed(valid, ("songStart",), -20736001), "value: Value error, songStart lies within 20736000 frames of the "
        "timeline's first, got -20736001"),
      (changed(valid, (*firstShot, "speed"), "90000.5"), "tracks.0.entries.0: Value error, shot 1's speed is from "
        "-90000 to 90000, got ['90000.5']"),
      (changed(valid, (*firstShot, "speed"), [key(0, "1"), key(9, "-" + "9" * 400)]), "tracks.0.entries.0: Value error, "
        f"shot 1's speed is from -90000 to 90000, got ['1', '-{'9' * 400}']"),
      (changed(valid, (*firstShot, "opacity"), [key(20736001, "1")]), "tracks.0.entries.0.opacity.keyframes.0: Value "
        "error, a keyframe's frame lies within 20736000 frames of its owner's first, got 20736001"),
      (changed(valid, (*firstShot, "transform", "positionX"), "1" + "0" * 400), "tracks.0.entries.0.transform: Value "
        f"error, positionX is from -65536 to 65536 pixels, got ['1{'0' * 400}']"),
      (changed(valid, (*firstShot, "transform", "positionY"), "-65536.5"), "tracks.0.entries.0.transform: Value "
        "error, positionY is from -65536 to 65536 pixels, got ['-65536.5']"),
      (changed(valid, (*firstShot, "transform", "anchorX"), [key(0, "0"), key(5, "65537")]),
        "tracks.0.entries.0.transform: Value error, anchorX is from -65536 to 65536 pixels, got ['0', '65537']"),
      (changed(valid, (*firstShot, "transform", "anchorY"), "-70000"), "tracks.0.entries.0.transform: Value error, "
        "anchorY is from -65536 to 65536 pixels, got ['-70000']"),
      (changed(valid, (*firstShot, "transform", "rotation"), "3600001"), "tracks.0.entries.0.transform: Value error, "
        "a rotation is from -3600000 to 3600000 degrees, got ['3600001']"),
      (changed(valid, (*firstShot, "shot"), 2), "value: Value error, shot numbers are used once each and lie below "
        "nextShot (3), got [2, 2]"),
      (changed(valid, ("nextShot",), 2), "value: Value error, shot numbers are used once each and lie below nextShot "
        "(2), got [1, 2]"),
      (changed(valid, (*firstShot, "shot"), 0), "value: Value error, shot numbers are used once each and lie below "
        "nextShot (3), got [0, 2]"),
      (changed(valid, (*firstShot, "active"), "b"), "tracks.0.entries.0: Value error, shot 1's active take b is not "
        "one of ['a']"),
      (changed(valid, (*firstShot, "takes"), []), "tracks.0.entries.0: Value error, shot 1 needs at least one take and "
        "no two of one name, got []"),
      (changed(valid, (*firstShot, "takes"), [take, take]), "tracks.0.entries.0: Value error, shot 1 needs at least "
        "one take and no two of one name, got ['a', 'a']"),
      (changed(valid, (*firstTake, "rejected"), True), "tracks.0.entries.0: Value error, shot 1's active take a is "
        "marked rejected"),
      (changed(valid, (*firstTake, "synced"), True), "tracks.0.entries.0.takes.0: Value error, take a must be synced "
        "or have a sourceIn, not both and not neither"),
      (changed(valid, (*firstTake, "sourceIn"), None), "tracks.0.entries.0.takes.0: Value error, take a must be synced "
        "or have a sourceIn, not both and not neither"),
      (changed(valid, (*firstTake, "sourceIn"), "20736000.5"), "tracks.0.entries.0.takes.0: Value error, take a has a "
        "sourceIn within 20736000 seconds of its source's start, got 20736000.5"),
      (changed(valid, (*firstTake, "source"), "../plain"), "tracks.0.entries.0.takes.0: Value error, take a names its "
        "source as the library does, and a timeline by its name, which is letters, digits, dots, hyphens and "
        "underscores, at most 100 of them, starting with a letter or "
        "digit, not ending with a dot, and not a device name of Windows such as NUL, got '../plain'"),
      (changed(changed(valid, (*firstShot, "takes"), [synced]), (*firstShot, "speed"), "2"), "tracks.0.entries.0: "
        "Value error, shot 1 has a synced take, which plays at speed 1, and speed 2"),
      (changed(valid, (*firstShot, "inBetweens"), "smooth"), "tracks.0.entries.0: Value error, shot 1's inBetweens is "
        "one of ['none', 'blend', 'motion'], got 'smooth'"),
      (changed(valid, ("tracks", 0, "name"), "V 1"), "value: Value error, a track's name is letters, digits, dots, "
        "hyphens and underscores, at most 100 of them, starting with a letter or digit, not ending with a dot, and not a device name of "
        "Windows such as NUL, and each is used once, got ['V 1']"),
      (changed(valid, ("frameRate",), "0"), "value: Value error, a timeline's frame rate is 1 to 240 frames a second, "
        "as a fraction with a numerator of at most 2147483647, got 0"),
      (changed(valid, ("width",), 193), "value: Value error, a timeline's width and height are even, from 64 to 8192 "
        "pixels, got 193 by 108"),
      (changed(valid, ("nextShot",), 0), "value: Value error, nextShot is the number the next new shot gets, 1 or "
        "more, got 0"),
      ({key: value for key, value in valid.items() if key != "songStart"}, "songStart: Field required"),
      (changed(valid, (*firstShot, "opacity"), "1.5"), "tracks.0.entries.0: Value error, shot 1's opacity is from 0 "
        "to 1, got ['1.5']"),
      (changed(valid, (*firstShot, "opacity"), [key(0, "0.5"), key(9, "-1")]), "tracks.0.entries.0: Value error, shot "
        "1's opacity is from 0 to 1, got ['0.5', '-1']"),
      (changed(valid, (*firstShot, "opacity"), []), "tracks.0.entries.0.opacity: Value error, a keyframed value has at "
        "least one keyframe"),
      (changed(valid, (*firstShot, "opacity"), [key(4, "1"), key(4, "0")]), "tracks.0.entries.0.opacity: Value error, "
        "a value's keyframes are in order of their frames, one a frame, got frames [4, 4]"),
      (changed(valid, (*firstShot, "opacity"), 1), "tracks.0.entries.0.opacity.number: Value error, a time is text "
        "holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got 1"),
      (changed(valid, (*firstShot, "opacity"), [{**key(0, "1"), "interpolation": "smooth"}]),
        "tracks.0.entries.0.opacity.keyframes.0: Value error, a keyframe's interpolation is one of ['hold', 'linear', "
        "'easeIn', 'easeOut', 'easeInOut', 'bezier'], got 'smooth'"),
      (changed(valid, (*firstShot, "blend"), "dissolve"), "tracks.0.entries.0: Value error, shot 1's blend mode is one "
        f"of {list(blendModes)}, got 'dissolve'"),
      (changed(valid, ("tracks", 0, "blend"), None), "tracks.0.blend: Input should be a valid string"),
      (changed(valid, ("tracks", 0, "opacity"), "-0.25"), "tracks.0: Value error, track V1's opacity is from "
        "0 to 1, got ['-0.25']"),
      (changed(valid, (*firstShot, "transform", "scale"), "0"), "tracks.0.entries.0.transform: Value error, "
        "a scale is from 1/64 to 64, got ['0']"),
      (changed(valid, (*firstShot, "transform", "scale"), "65"), "tracks.0.entries.0.transform: Value error, "
        "a scale is from 1/64 to 64, got ['65']"),
      (changed(valid, (*firstShot, "transform", "cropLeft"), "-1"), "tracks.0.entries.0.transform: Value "
        "error, cropLeft is from 0 to 8192 pixels, got ['-1']"),
      (changed(valid, (*firstShot, "transform"), {key: value for key, value in noTransform.items() if key != "rotation"}),
        "tracks.0.entries.0.transform.rotation: Field required"),
      (changed(valid, (*firstShot, "transform", "skew"), "1"), "tracks.0.entries.0.transform.skew: Extra "
        "inputs are not permitted"))
    for content, problem in cases:
      self.write(content)
      self.assertEqual(self.refusal(lambda: loadTimeline(self.project, "main")), f"{self.path} is not valid: {problem}")

  def testAnInvalidFileIsNotChangedByAnEdit(self):
    self.write(changed(valid, (*firstShot, "length"), 30))
    before = self.stored()
    self.assertEqual(self.refusal(lambda: changeTimeline(self.project, "main", lambda cut: edits.addTrack(cut, "V2"))),
      f"{self.path} is not valid: value: Value error, on track V1 shot 2 starts at frame 24, before shot 1 ends at "
      "frame 30; a track's entries are in order and do not overlap")
    self.assertEqual(self.stored(), before)


class ChangeTests(TimelineFileTestCase):
  def testAChangeIsWrittenWholeAndReturnedWithWhatWasThereBefore(self):
    self.write(valid)
    before, after = changeTimeline(self.project, "main", lambda cut: edits.trimShot(cut, 2, "start", 6, "trim", "track"))
    self.assertEqual(([entry.start for entry in before.entries], [entry.start for entry in after.entries]),
      ([0, 24], [0, 30]))
    self.assertEqual(json.loads(self.stored()), changed(changed(changed(valid, ("tracks", 0, "entries", 1, "start"), 30),
      ("tracks", 0, "entries", 1, "length"), 18), ("tracks", 0, "entries", 1, "takes"), [{**take, "sourceIn": "1.75"}]))
    self.assertEqual(self.stored()[:28], b'{\n  "frameRate": "24",\n  "wi')

  def testAChangeThatIsRefusedLeavesTheFileByteForByteAndNoOtherFile(self):
    self.write(valid)
    before = self.stored()
    for change, problem in (
        (lambda cut: edits.trimShot(cut, 1, "end", 5, "trim", "track"), "value: Value error, on track V1 shot 2 starts "
          "at frame 24, before shot 1 ends at frame 29; a track's entries are in order and do not overlap"),
        (lambda cut: edits.splitShot(cut, 1, 0), "shot 1 runs from frame 0 to 23; it can be split at a frame after its "
          "first, got 0"),
        (lambda cut: edits.setActiveTake(cut, 7, "a"), "the timeline has no shot 7")):
      try:
        changeTimeline(self.project, "main", change)
      except ValidationError as error:
        self.assertEqual(problemsOf(error), problem)
      except ProjectError as error:
        self.assertEqual(str(error), problem)
      else:
        self.fail("the change was accepted")
    self.assertEqual((self.stored(), os.listdir(os.path.dirname(self.path))), (before, ["main.json"]))

  def testAChangeOfATimelineThatDoesNotExistIsRefused(self):
    self.assertEqual(self.refusal(lambda: changeTimeline(self.project, "main", lambda cut: cut)),
      "the project has no timeline named main; it has []")
    self.assertFalse(os.path.exists(self.path))

  def testEditsFromSeveralProcessesAtOnceAreAllKept(self):
    self.write(changed(valid, ("tracks",), [{"name": "V1", **plainTrack, "entries": []}]) | {"nextShot": 1})
    script = textwrap.dedent("""
      import sys
      from fractions import Fraction
      from videoEdit import timelineEdits as edits
      from videoEdit.timelineModel import changeTimeline
      project, worker = sys.argv[1], int(sys.argv[2])
      for number in range(10):
        changeTimeline(project, "main", lambda cut: edits.placeShot(cut, "V1", (worker * 10 + number) * 5, 5,
          edits.newTake("a", f"clip{worker}", Fraction(number), False), Fraction(1), "place", "track"))
      """)
    workers = [subprocess.Popen([sys.executable, "-c", script, self.project, str(worker)]) for worker in range(4)]
    self.assertEqual([worker.wait() for worker in workers], [0, 0, 0, 0])
    cut = loadTimeline(self.project, "main")
    self.assertEqual((sorted(entry.shot for entry in cut.entries), cut.nextShot,
      sorted((entry.start, entry.activeTake.source) for entry in cut.entries)),
      (list(range(1, 41)), 41, [((worker * 10 + number) * 5, f"clip{worker}") for worker in range(4) for number in range(10)]))


if __name__ == "__main__":
  unittest.main()
