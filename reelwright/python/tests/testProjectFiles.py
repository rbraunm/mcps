import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from typing import Self

from pydantic import ValidationError, model_validator

from videoEdit import projectFiles
from videoEdit import timelineEdits as edits
from videoEdit.projectFiles import (ProjectError, changeModel, isPlainName, lockedFile, readModel, unfinished,
  writeModel)
from videoEdit.strictModel import StrictModel
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline


class Notes(StrictModel):
  lines: list[str]

  @model_validator(mode="after")
  def everyLineSaysSomething(self) -> Self:
    if "" in self.lines:
      raise ValueError("a line is not empty")
    return self


# What a second server process does to the same file: it adds its own lines one at a time, each a read, a change and
# a write under the file's lock.
otherProcess = """
import sys
from videoEdit.projectFiles import changeModel
from videoEdit.strictModel import StrictModel

class Notes(StrictModel):
  lines: list[str]

project, path, writer = sys.argv[1], sys.argv[2], sys.argv[3]
for line in range(25):
  changeModel(project, path, Notes, lambda notes: Notes(lines=[*notes.lines, f"{writer}:{line}"]))
"""


class ProjectFileTestCase(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.project = self.holder.name
    self.path = os.path.join(self.project, "sources", "notes.json")

  def tearDown(self):
    self.holder.cleanup()

  def added(self, line):
    return changeModel(self.project, self.path, Notes,
      lambda notes: Notes(lines=[*(notes.lines if notes else []), line]))

  def written(self):
    with open(self.path, encoding="utf-8") as notes:
      return json.load(notes)["lines"]

  def beside(self):
    return sorted(os.listdir(os.path.dirname(self.path)))


class ChangeTests(ProjectFileTestCase):
  def testAChangeIsGivenTheFilesContentAndReturnsWhatWasThereAndWhatIsNow(self):
    self.assertEqual(self.added("first"), (None, Notes(lines=["first"])))
    self.assertEqual(self.added("second"), (Notes(lines=["first"]), Notes(lines=["first", "second"])))
    with open(self.path, encoding="utf-8", newline="") as notes:
      self.assertEqual(notes.read(), '{\n  "lines": [\n    "first",\n    "second"\n  ]\n}\n')

  def testAChangeThatRaisesOrReturnsWhatTheFileCannotHoldLeavesTheFileAndNothingBesideIt(self):
    self.added("first")
    def fails(notes):
      raise ProjectError("no")
    with self.assertRaises(ProjectError):
      changeModel(self.project, self.path, Notes, fails)
    with self.assertRaises(ValidationError):
      changeModel(self.project, self.path, Notes, lambda notes: notes.model_copy(update={"lines": ["first", ""]}))
    self.assertEqual((self.written(), self.beside()), (["first"], ["notes.json"]))

  def testChangesFromManyThreadsAreAllKept(self):
    self.added("start")
    with ThreadPoolExecutor(max_workers=16) as pool:
      list(pool.map(lambda number: self.added(f"line {number}"), range(200)))
    self.assertEqual(sorted(self.written()), sorted(["start", *(f"line {number}" for number in range(200))]))
    self.assertEqual(self.beside(), ["notes.json"])

  def testChangesFromSeveralProcessesAndThisOnesThreadsAreAllKept(self):
    self.added("start")
    processes = [subprocess.Popen([sys.executable, "-c", otherProcess, self.project, self.path, f"process{number}"],
      stderr=subprocess.PIPE) for number in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
      list(pool.map(lambda number: self.added(f"thread:{number}"), range(50)))
    failures = [process.communicate()[1].decode() for process in processes]
    # What a process that failed said is the message, whole: a comparison would cut it short.
    self.assertEqual([process.returncode for process in processes], [0] * 4, "".join(failures))
    self.assertEqual(failures, [""] * 4)
    self.assertEqual(sorted(self.written()), sorted(["start", *(f"thread:{number}" for number in range(50)),
      *(f"process{number}:{line}" for number in range(4) for line in range(25))]))
    self.assertEqual(self.beside(), ["notes.json"])

  def testAProcessesLinesStayInTheOrderItWroteThem(self):
    self.added("start")
    process = subprocess.run([sys.executable, "-c", otherProcess, self.project, self.path, "only"], capture_output=True)
    self.assertEqual((process.returncode, self.written()), (0, ["start", *(f"only:{line}" for line in range(25))]))

  def testLocksLieInAFolderThatKeepsItselfOutOfGitAndNotBesideTheFile(self):
    self.added("first")
    self.assertEqual((sorted(os.listdir(self.project)), sorted(os.listdir(os.path.join(self.project, "locks"))),
      os.listdir(os.path.join(self.project, "locks", "sources"))),
      (["locks", "sources"], [".gitignore", "sources"], ["notes.json.lock"]))
    with open(os.path.join(self.project, "locks", ".gitignore"), encoding="ascii") as ignore:
      self.assertEqual(ignore.read(), "*\n")


class LockTests(ProjectFileTestCase):
  lockPath = property(lambda self: os.path.join(self.project, "locks", "notes.lock"))

  def testALockTakenByAnotherThreadIsWaitedForAndThenRefused(self):
    taken, release = threading.Event(), threading.Event()
    def holder():
      with lockedFile(self.lockPath, "notes"):
        taken.set()
        release.wait()
    thread = threading.Thread(target=holder)
    thread.start()
    taken.wait()
    try:
      started = time.monotonic()
      with self.assertRaises(ProjectError) as raised:
        with lockedFile(self.lockPath, "notes", waitSeconds=1):
          self.fail("the lock was given twice")
      waited = time.monotonic() - started
    finally:
      release.set()
      thread.join()
    self.assertEqual((str(raised.exception), 1 <= waited < 3),
      ("notes stayed locked by another reelwright call for 1 seconds", True))
    with lockedFile(self.lockPath, "notes", waitSeconds=1):
      pass

  def testALockTakenByAnotherProcessIsWaitedForAndThenRefused(self):
    process = subprocess.Popen([sys.executable, "-c", "import sys, time\nfrom videoEdit.projectFiles import lockedFile\n"
      "with lockedFile(sys.argv[1], 'notes'):\n  print('taken', flush=True)\n  sys.stdin.read()\n", self.lockPath],
      stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
      self.assertEqual(process.stdout.readline().strip(), b"taken")
      with self.assertRaises(ProjectError) as raised:
        with lockedFile(self.lockPath, "notes", waitSeconds=1):
          self.fail("the lock was given twice")
    finally:
      process.communicate(b"")
    self.assertEqual(str(raised.exception), "notes stayed locked by another reelwright call for 1 seconds")
    with lockedFile(self.lockPath, "notes", waitSeconds=1):
      pass

  def testAProcessThatEndsWithoutLettingGoLeavesNoLockBehind(self):
    process = subprocess.Popen([sys.executable, "-c", "import os, sys\nfrom videoEdit.projectFiles import lockedFile\n"
      "with lockedFile(sys.argv[1], 'notes'):\n  print('taken', flush=True)\n  sys.stdin.read()\n  os._exit(3)\n",
      self.lockPath], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    self.assertEqual(process.stdout.readline().strip(), b"taken")
    process.communicate(b"")
    self.assertEqual(process.returncode, 3)
    with lockedFile(self.lockPath, "notes", waitSeconds=1):
      pass


class HeldOpenTests(ProjectFileTestCase):
  def testAWriteWaitsWhileAnotherProgramReadsTheFile(self):
    self.added("first")
    released = []
    def reader():
      with open(self.path, encoding="utf-8") as held:
        time.sleep(1.5)
        released.append(time.monotonic())
    thread = threading.Thread(target=reader)
    thread.start()
    time.sleep(0.3)
    self.added("second")
    finished = time.monotonic()
    thread.join()
    self.assertEqual((self.written(), self.beside(), finished >= released[0]),
      (["first", "second"], ["notes.json"], True))

  def testAFileHeldOpenForLongerThanTheWaitIsRefusedAndNoPartialFileStays(self):
    self.added("first")
    with open(self.path, encoding="utf-8") as held:
      started = time.monotonic()
      with self.assertRaises(ProjectError) as raised:
        self.added("second")
      waited = time.monotonic() - started
      self.assertEqual(self.beside(), ["notes.json"])
    self.assertRegex(str(raised.exception), r"notes\.json stayed out of reach for 10 seconds, as a file is that "
      r"another program holds open: \[WinError 5\] ")
    self.assertEqual((self.written(), 10 <= waited < 12), (["first"], True))

  def testAReadWaitsWhileTheFileIsBeingReplaced(self):
    self.added("x" * 2_000_000)
    stop = threading.Event()
    def writer():
      while not stop.is_set():
        writeModel(self.path, Notes(lines=["y" * 2_000_000]))
    thread = threading.Thread(target=writer)
    thread.start()
    try:
      lengths = {len(readModel(self.path, Notes).lines[0]) for _ in range(200)}
    finally:
      stop.set()
      thread.join()
    self.assertEqual((lengths, self.beside()), ({2_000_000}, ["notes.json"]))


class UnfinishedTests(ProjectFileTestCase):
  def testAFileMadeWellTakesItsNameAndOneThatFailsLeavesNothing(self):
    os.makedirs(os.path.dirname(self.path))
    target = os.path.join(os.path.dirname(self.path), "picture.png")
    with unfinished(target) as partial:
      self.assertEqual((os.path.dirname(partial), partial.endswith(".partial.picture.png")),
        (os.path.dirname(target), True))
      with open(partial, "w", encoding="ascii") as made:
        made.write("first")
    with self.assertRaises(ProjectError):
      with unfinished(target) as partial:
        with open(partial, "w", encoding="ascii") as made:
          made.write("second")
        raise ProjectError("the proof failed")
    with open(target, encoding="ascii") as kept:
      self.assertEqual((kept.read(), os.listdir(os.path.dirname(target))), ("first", ["picture.png"]))


class StoppedWriteTests(ProjectFileTestCase):
  def testWhatAStoppedWriteLeftBesideAFileIsRemovedByTheNextWriteOfThatFile(self):
    self.added("first")
    left = [os.path.join(os.path.dirname(self.path), name) for name in ("notes.json.k3j2x9.partial",
      "notes.json.zz81ab.partial", "other.json.k3j2x9.partial")]
    for path in left:
      with open(path, "w", encoding="ascii") as partial:
        partial.write("{\"lines\": [\"half")
    self.added("second")
    self.assertEqual((self.written(), self.beside()), (["first", "second"], ["notes.json", "other.json.k3j2x9.partial"]))


class DerivedLockTests(ProjectFileTestCase):
  holding = ("import sys\nfrom videoEdit import projectFiles\nwith getattr(projectFiles, sys.argv[2])(*sys.argv[1:2], "
    "*sys.argv[3:]):\n  print('held', flush=True)\n  sys.stdin.read()\n")

  def planted(self):
    """Files as a stopped process leaves them in each derived folder, and one of such a name in a folder that is
    not derived."""
    paths = [os.path.join(self.project, *parts) for parts in (("review", "sources", "walk", "0a.partial.frame000001.png"),
      ("renders", "main", "0b.partial.cut.mp4"), ("cache", "pieces", "seen-96-burned-draft", "0c.partial.0d.mp4"),
      ("sources", "0e.partial.notes.json"))]
    for path in paths:
      os.makedirs(os.path.dirname(path), exist_ok=True)
      with open(path, "wb") as partial:
        partial.write(b"half a file")
    return paths

  def another(self, lock, *arguments):
    """Another process holding makingDerived or derivedAlone on the project until its input ends."""
    process = subprocess.Popen([sys.executable, "-c", self.holding, self.project, lock, *arguments],
      stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    self.assertEqual(process.stdout.readline().strip(), b"held")
    return process

  def testTheFirstToMakeDerivedFilesRemovesWhatAStoppedProcessLeftHalfMadeAndOnlyThat(self):
    paths = self.planted()
    kept = os.path.join(self.project, "review", "sources", "walk", "frame000001.png")
    with open(kept, "wb") as picture:
      picture.write(b"a picture")
    with projectFiles.makingDerived(self.project):
      self.assertEqual([os.path.exists(path) for path in (*paths, kept)], [False, False, False, True, True])

  def testCallsMakeDerivedFilesAtOnceAndNoneRemovesWhatAnotherIsMaking(self):
    other = self.another("makingDerived")
    try:
      paths = self.planted()
      with projectFiles.makingDerived(self.project, waitSeconds=1):
        with projectFiles.makingDerived(self.project, waitSeconds=1):
          self.assertEqual([os.path.exists(path) for path in paths], [True] * 4)
    finally:
      other.communicate(b"")
    with projectFiles.makingDerived(self.project):
      self.assertEqual([os.path.exists(path) for path in paths], [False, False, False, True])

  def testHoldingTheDerivedFilesAloneIsRefusedAtOnceWhileACallMakesAnyInThisProcessOrAnother(self):
    refusal = (f"another reelwright call is making pictures or renders of {self.project}; prune the cache when it "
      "has finished")
    other = self.another("makingDerived")
    try:
      with self.assertRaises(ProjectError) as raised:
        with projectFiles.derivedAlone(self.project, "prune the cache"):
          self.fail("the derived files were given alone while another process was making some")
      self.assertEqual(str(raised.exception), refusal)
    finally:
      other.communicate(b"")
    with projectFiles.makingDerived(self.project):
      with self.assertRaises(ProjectError) as raised:
        with projectFiles.derivedAlone(self.project, "prune the cache"):
          self.fail("the derived files were given alone while this process was making some")
      self.assertEqual(str(raised.exception), refusal)
    with projectFiles.derivedAlone(self.project, "prune the cache"):
      pass

  def testMakingDerivedFilesWaitsForACallThatHoldsThemAloneAndThenSaysSo(self):
    other = self.another("derivedAlone", "prune the cache")
    try:
      started = time.monotonic()
      with self.assertRaises(ProjectError) as raised:
        with projectFiles.makingDerived(self.project, waitSeconds=1):
          self.fail("derived files were made while another process held them alone")
      waited = time.monotonic() - started
    finally:
      other.communicate(b"")
    self.assertEqual((str(raised.exception), 1 <= waited < 3), (f"the derived files of {self.project} stayed held "
      "alone by another reelwright call for 1 seconds", True))

  def testAProcessThatEndsWhileMakingDerivedFilesHoldsThemNoLonger(self):
    process = subprocess.Popen([sys.executable, "-c", "import os, sys\nfrom videoEdit import projectFiles\n"
      "with projectFiles.makingDerived(sys.argv[1]):\n  print('held', flush=True)\n  sys.stdin.read()\n  os._exit(3)\n",
      self.project], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    self.assertEqual(process.stdout.readline().strip(), b"held")
    process.communicate(b"")
    self.assertEqual(process.returncode, 3)
    with projectFiles.derivedAlone(self.project, "prune the cache"):
      pass


class ProjectMarkerTests(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.folder = os.path.join(self.holder.name, "video")

  def tearDown(self):
    self.holder.cleanup()

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def testCreatingMakesTheFolderAndItsMarker(self):
    self.assertEqual(projectFiles.createProject(self.folder), self.folder)
    with open(os.path.join(self.folder, "reelwright.json"), encoding="utf-8") as marker:
      self.assertEqual(json.load(marker), {"format": 9, "light": "linear"})
    self.assertEqual(projectFiles.checkedProjectFolder(self.folder), self.folder)

  def testAnExistingFolderBecomesAProjectAndKeepsWhatItHolds(self):
    os.makedirs(os.path.join(self.folder, "footage"))
    projectFiles.createProject(self.folder)
    self.assertEqual(sorted(os.listdir(self.folder)), ["footage", "locks", "reelwright.json"])

  def testAFolderWithoutTheMarkerIsNotAProject(self):
    os.mkdir(self.folder)
    self.assertEqual(self.refusal(lambda: projectFiles.checkedProjectFolder(self.folder)), f"{self.folder} is not a "
      "reelwright project: it holds no reelwright.json; createProject makes a folder a project")
    self.assertEqual(os.listdir(self.folder), [])

  def testAProjectIsNotCreatedTwiceNorUnderAFolderThatIsNotThereNorByARelativePath(self):
    projectFiles.createProject(self.folder)
    self.assertEqual(self.refusal(lambda: projectFiles.createProject(self.folder)),
      f"{self.folder} is already a reelwright project")
    deep = os.path.join(self.holder.name, "absent", "video")
    self.assertEqual(self.refusal(lambda: projectFiles.createProject(deep)), f"{os.path.dirname(deep)}, which would "
      "hold the project folder, is not an existing folder")
    self.assertEqual(self.refusal(lambda: projectFiles.createProject("video")),
      "a project folder is given by its full path, got 'video'")

  def testAMarkerOfAnotherFormatOrShapeIsRefused(self):
    projectFiles.createProject(self.folder)
    markerPath = os.path.join(self.folder, "reelwright.json")
    for other in (8, 10):
      with open(markerPath, "w", encoding="utf-8") as marker:
        json.dump({"format": other}, marker)
      self.assertEqual(self.refusal(lambda: projectFiles.checkedProjectFolder(self.folder)), f"{self.folder} is a "
        f"reelwright project of format {other}, and this server reads and writes format 9 alone: no other format is "
        "read or converted; the project is left as it is, to be built again in this format or opened by the "
        "reelwright that wrote it")
    with open(markerPath, "w", encoding="utf-8") as marker:
      json.dump({"version": 1}, marker)
    self.assertEqual(self.refusal(lambda: projectFiles.checkedProjectFolder(self.folder)), f"{markerPath} is not valid: "
      "format: Field required")
    for held, problem in (({"format": 9}, "light: Field required"), ({"format": 9, "light": "bright"},
        "light: Value error, a project's light is one of ['linear', 'display'], got 'bright'")):
      with open(markerPath, "w", encoding="utf-8") as marker:
        json.dump(held, marker)
      self.assertEqual(self.refusal(lambda: projectFiles.checkedProjectFolder(self.folder)), f"{markerPath} is not valid: {problem}")

  def testAProjectsLightIsChangedInItsMarkerAndIsOneOfTwo(self):
    projectFiles.createProject(self.folder)
    self.assertEqual((projectFiles.setProjectLight(self.folder, "display"), projectFiles.projectLight(self.folder)),
      (("linear", "display"), "display"))
    with self.assertRaisesRegex(ValueError, "a project's light is one of"):
      projectFiles.setProjectLight(self.folder, "bright")
    self.assertEqual(projectFiles.projectLight(self.folder), "display")


class PlainNameTests(unittest.TestCase):
  def testANameIsLettersDigitsDotsHyphensAndUnderscoresFromALetterOrDigit(self):
    self.assertEqual([name for name in ("take1", "A", "7", "take.1", "take-1_b", "a.b.c", "console", "nulls")
      if not isPlainName(name)], [])

  def testNamesThatWouldMeanAnotherFileOrFolderOnWindowsAreNotPlain(self):
    self.assertEqual([name for name in ("", ".take", "-take", "take one", "take/1", "take\\1", "..", "take1.", "take1\n",
      "take\u0661", "tak\u00e9", "NUL", "nul", "con.take", "COM1", "lpt9.a", "aux") if isPlainName(name)], [])


class TimelineFileTests(ProjectFileTestCase):
  def testTracksAddedFromManyThreadsAreAllOnTheTimeline(self):
    createTimeline(self.project, "main", Fraction(24), 192, 108, 0)
    with ThreadPoolExecutor(max_workers=12) as pool:
      list(pool.map(lambda number: changeTimeline(self.project, "main", lambda cut: edits.addTrack(cut, f"V{number}")),
        range(40)))
    self.assertEqual(sorted(track.name for track in loadTimeline(self.project, "main").tracks),
      sorted(f"V{number}" for number in range(40)))
    self.assertEqual((os.listdir(os.path.join(self.project, "timelines")),
      os.listdir(os.path.join(self.project, "locks", "timelines"))), (["main.json"], ["main.json.lock"]))


if __name__ == "__main__":
  unittest.main()
