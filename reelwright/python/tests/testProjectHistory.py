import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

from projectHistory import Depended, History, HistoryError, Project
from projectHistory.jsonChanges import Overlap, carried, differences, missing

here = os.path.dirname(os.path.abspath(__file__))


def writeJSON(value):
  return (json.dumps(value, indent=1) + "\n").encode()


def everyPoseHasItsParts(files):
  for name, content in files.items():
    if name.startswith("poses/"):
      for part in json.loads(content)["parts"]:
        if f"parts/{part}.json" not in files:
          raise Depended(f"{name} uses the part {part}, which would be gone", [name])


def historyOf(folder):
  return History(Project(folder, ("project.json", "parts/*.json", "poses/*.json", "notes.txt"), "testing", writeJSON,
    ("id",), everyPoseHasItsParts))


def gitIn(folder, *arguments):
  return subprocess.run(["git", "-C", folder, *arguments], capture_output=True, text=True, check=True).stdout


class HistoryTestCase(unittest.TestCase):
  def setUp(self):
    self.temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    self.addCleanup(self.temporary.cleanup)
    self.folder = self.temporary.name
    self.write("project.json", {"name": "one"})
    self.write("parts/blade.json", {"length": 760, "marks": [{"id": "edge", "width": 2}, {"id": "spine", "width": 3}]})
    self.history = historyOf(self.folder)
    self.history.settle()

  def write(self, name, value):
    path = os.path.join(self.folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as file:
      file.write(writeJSON(value))

  def read(self, name):
    with open(os.path.join(self.folder, name), encoding="utf-8") as file:
      return json.load(file)

  def edit(self, changes, reason):
    with self.history.editing() as held:
      return held.apply({name: None if value is None else writeJSON(value) for name, value in changes.items()}, reason)

  def refusal(self, action, *arguments):
    with self.assertRaises(HistoryError) as raised:
      action(*arguments)
    return str(raised.exception)

  def told(self):
    return [(entry.edit, entry.reason, entry.touched) for entry in self.history.entries()]


class EntryTests(HistoryTestCase):
  def testAnEditIsOneEntryWithItsReasonAndWhatItTouched(self):
    self.assertEqual(self.edit({"parts/grip.json": {"length": 90}, "project.json": {"name": "two"}}, "a grip"), 2)
    self.assertEqual(self.told(), [
      (2, "a grip", {"parts/grip.json": "made", "project.json": "changed"}),
      (1, "the project as it was found", {"parts/blade.json": "made", "project.json": "made"})])
    self.assertEqual(self.read("parts/grip.json"), {"length": 90})

  def testGitFindsNothingWrongWithWhatWasWritten(self):
    for length in range(5):
      self.edit({"parts/grip.json": {"length": length}}, f"length {length}")
    self.assertEqual(self.history.store.git("fsck", "--strict", "--full"), b"")

  def testAnEditThatChangesNothingIsRefused(self):
    self.assertEqual(self.refusal(self.edit, {"project.json": {"name": "one"}}, "again"), "the edit changes nothing")

  def testAFileThatIsNotTheProjectsIsRefused(self):
    self.assertEqual(self.refusal(self.edit, {"parts/deep/one.json": {}}, "deep"), "parts/deep/one.json is not one of "
      "the project's files (project.json, parts/*.json, poses/*.json, notes.txt)")

  def testTheOwnersGitSeesNothingOfTheHistoryAndKeepsItsIndex(self):
    gitIn(self.folder, "init", "-q")
    gitIn(self.folder, "add", "-A")
    staged = gitIn(self.folder, "ls-files", "--stage")
    self.edit({"project.json": {"name": "two"}}, "renamed")
    self.assertEqual(gitIn(self.folder, "ls-files", "--stage"), staged)
    self.assertEqual(gitIn(self.folder, "status", "--porcelain"), "A  parts/blade.json\nAM project.json\n")

  def testAnEditMadeOnAnOlderStateNamesWhatCameSince(self):
    self.edit({"project.json": {"name": "two"}}, "renamed")
    with self.assertRaises(HistoryError) as raised:
      with self.history.editing(expected=1):
        self.fail("the project was given out at an older state")
    self.assertEqual(str(raised.exception), "the project is at edit 2 and no longer at 1: edit 2, renamed")

  def testTwoWritersAtOnceLoseNoEdit(self):
    self.edit({"parts/count.json": {"count": 0}}, "a counter")

    def countUp(history):
      for _ in range(10):
        with history.editing() as held:
          count = json.loads(held.files["parts/count.json"])["count"]
          held.apply({"parts/count.json": writeJSON({"count": count + 1})}, f"from {count}")
    threads = [threading.Thread(target=countUp, args=(historyOf(self.folder),)) for _ in range(3)]
    for thread in threads:
      thread.start()
    for thread in threads:
      thread.join()
    self.assertEqual(self.read("parts/count.json"), {"count": 30})
    self.assertEqual([entry.edit for entry in self.history.entries()], list(range(32, 0, -1)))


class OutsideChangeTests(HistoryTestCase):
  def testAFileChangedByAnythingElseIsAnEntryOfItsOwnAndIsTold(self):
    self.write("project.json", {"name": "by hand"})
    os.remove(os.path.join(self.folder, "parts", "blade.json"))
    self.assertEqual(self.told()[0], (2, "changed outside the tools: parts/blade.json, project.json",
      {"parts/blade.json": "removed", "project.json": "changed"}))
    self.assertEqual(self.history.takeNotes(), ["edit 1: the project as it was found",
      "edit 2: changed outside the tools: parts/blade.json, project.json"])
    self.assertEqual(self.history.takeNotes(), [])


class DifferenceTests(HistoryTestCase):
  def testADifferenceNamesThePlaceAndBothValues(self):
    self.edit({"parts/blade.json": {"length": 836, "marks": [{"id": "edge", "width": 2}, {"id": "point", "width": 1}]}},
      "longer")
    self.assertEqual(self.history.difference(1, 2), {"parts/blade.json": [("length", 760, 836),
      ("marks.spine", {"id": "spine", "width": 3}, missing), ("marks.point", missing, {"id": "point", "width": 1})]})

  def testMembersInAnotherOrderAreADifferenceOfOrderAlone(self):
    before, after = [{"id": "a"}, {"id": "b"}], [{"id": "b"}, {"id": "a"}]
    self.assertEqual(differences(before, after, ("id",)), [("order", ["a", "b"], ["b", "a"])])

  def testAListWhoseMembersHaveNoNameIsOneValue(self):
    self.assertEqual(differences({"at": [1, 2]}, {"at": [1, 3]}, ("id",)), [("at", [1, 2], [1, 3])])


class TakeBackTests(HistoryTestCase):
  def testTheWholeProjectComesBackAsANewEdit(self):
    self.history.namePoint("approved")
    self.edit({"project.json": {"name": "two"}, "parts/grip.json": {"length": 9}}, "second")
    self.assertEqual(self.history.takeBack("approved"), 3)
    self.assertEqual(self.read("project.json"), {"name": "one"})
    self.assertFalse(os.path.exists(os.path.join(self.folder, "parts", "grip.json")))
    self.assertEqual(self.told()[0], (3, "take back the project to approved",
      {"parts/grip.json": "removed", "project.json": "changed"}))
    self.assertEqual(self.history.entries()[2].points, ["approved"])

  def testOneThingComesBackAndTheRestStays(self):
    self.edit({"project.json": {"name": "two"}, "parts/blade.json": {"length": 1}}, "both")
    self.history.takeBack(1, "parts/blade.json")
    self.assertEqual(self.read("parts/blade.json")["length"], 760)
    self.assertEqual(self.read("project.json"), {"name": "two"})

  def testOneEditIsUndoneUnderLaterEditsOfTheSameFile(self):
    blade = self.read("parts/blade.json")
    blade["length"] = 836
    self.edit({"parts/blade.json": blade}, "longer")
    blade["marks"][1]["width"] = 5
    blade["marks"].append({"id": "point", "width": 1})
    self.edit({"parts/blade.json": blade}, "a heavier spine")
    self.assertEqual(self.history.undo([2]), 4)
    self.assertEqual(self.read("parts/blade.json"), {"length": 760, "marks": [{"id": "edge", "width": 2},
      {"id": "spine", "width": 5}, {"id": "point", "width": 1}]})
    self.assertEqual(self.told()[0][1], "take back edit 2 (longer)")

  def testAnEditWhosePlaceChangedAgainIsRefusedNamingTheLaterOneAndBothGoTogether(self):
    self.edit({"parts/blade.json": {"length": 800, "bend": 1}}, "longer")
    self.edit({"parts/blade.json": {"length": 800, "bend": 2}}, "more bend")
    self.edit({"parts/blade.json": {"length": 900, "bend": 2}}, "longer still")
    self.assertEqual(self.refusal(self.history.undo, [2]), "edit 2 changed parts/blade.json at length, bend, which "
      "later edits changed too: edit 3, more bend; edit 4, longer still. Undo them together ([2, 3, 4]), or set those "
      "places by a new edit")
    self.assertEqual(self.read("parts/blade.json"), {"length": 900, "bend": 2})
    self.history.undo([2, 3, 4])
    self.assertEqual(self.read("parts/blade.json")["length"], 760)

  def testTakingAwayWhatLaterWorkNeedsIsRefusedNamingThatWork(self):
    self.edit({"parts/grip.json": {"length": 90}}, "a grip")
    self.edit({"poses/hold.json": {"parts": ["blade", "grip"]}}, "the hold")
    self.assertEqual(self.refusal(self.history.undo, [2]), "poses/hold.json uses the part grip, which would be gone; "
      "poses/hold.json need it, edit 3, the hold. Change those first, or take back the later edits with it")
    self.assertEqual(self.read("parts/grip.json"), {"length": 90})
    self.history.undo([3, 2])
    self.assertEqual(sorted(os.listdir(os.path.join(self.folder, "parts"))), ["blade.json"])

  def testAPointIsNamedOnceAndAnUnknownOneIsRefused(self):
    self.edit({"project.json": {"name": "two"}}, "second")
    self.assertEqual(self.history.namePoint("first", 1), 1)
    self.assertEqual(self.refusal(self.history.namePoint, "first"), "a point is already named first, at edit 1")
    self.assertEqual(self.refusal(self.history.takeBack, "last"), "no point is named 'last'; the points are first")
    self.assertEqual(self.refusal(self.history.takeBack, 3), "edit 3 is not in the history, which runs from 1 to 2")


class CarriedChangeTests(unittest.TestCase):
  def testAMemberTakenOutComesBackAfterItsOldNeighbour(self):
    def named(names):
      return [{"id": name} for name in names]
    self.assertEqual(carried(named("ac"), named("abc"), named("axc"), ("id",)), named("abxc"))

  def testAMemberChangedOnOneSideAndRemovedOnTheOtherOverlaps(self):
    with self.assertRaises(Overlap) as raised:
      carried({"a": 1, "b": 1}, {"b": 1}, {"a": 2, "b": 1}, ())
    self.assertEqual(raised.exception.places, ["a"])


class StoppedEditTests(HistoryTestCase):
  def testAnEditKilledAtAnyMoveOpensInOneOfTheTwoStatesAndSaysWhich(self):
    changes = {"project.json": '{"name": "two"}\n', "parts/blade.json": None, "parts/grip.json": '{"length": 9}\n'}
    outcomes = []
    for moves in range(20):
      with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        self.folder = folder
        self.write("project.json", {"name": "one"})
        self.write("parts/blade.json", {"length": 760})
        historyOf(folder).settle()
        child = subprocess.run([sys.executable, os.path.join(here, "killedEdit.py"), folder, str(moves),
          json.dumps(changes)], cwd=os.path.dirname(here), env={**os.environ, "PYTHONPATH": os.path.dirname(here)})
        history = historyOf(folder)
        entries = [entry.reason for entry in history.entries()]
        state = (self.read("project.json")["name"], sorted(os.listdir(os.path.join(folder, "parts"))))
        self.assertIn(state, [("one", ["blade.json"]), ("two", ["grip.json"])])
        self.assertEqual(entries, ["the project as it was found"] if state[0] == "one" else
          ["both halves", "the project as it was found"])
        self.assertEqual(history.store.git("fsck", "--strict", "--no-dangling"), b"")
        outcomes.append((child.returncode, state[0], history.takeNotes()))
        if child.returncode == 0:
          break
    before = "an edit was stopped before anything of it was kept (both halves): the project is as it was before"
    after = "an edit was stopped halfway and is now finished (both halves): the project is as it is after it"
    # Moves: the pending note, two blobs, the parts tree, the root tree, the commit, the pending note again, two files,
    # the tip.
    self.assertEqual(outcomes, [(7, "one", [])] + [(7, "one", [before])] * 6 + [(7, "two", [after])] * 3
      + [(0, "two", [])])


class PackingTests(HistoryTestCase):
  def testAPackedHistoryReadsAndTakesFurtherEditsAsBefore(self):
    for length in range(1, 5):
      self.edit({"parts/grip.json": {"length": length}}, f"length {length}")
    before = self.told()
    self.history.store.pack()
    self.assertEqual(self.history.store.looseCount(), 0)
    self.assertEqual(self.told(), before)
    self.assertEqual(self.edit({"parts/grip.json": {"length": 5}}, "length 5"), 6)
    self.assertEqual(self.history.filesAt(3, "parts/grip.json"), {"parts/grip.json": writeJSON({"length": 2})})


if __name__ == "__main__":
  unittest.main()
