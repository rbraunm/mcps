import concurrent.futures
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

from projectHistory import Depended, History, HistoryError, Project

here = os.path.dirname(os.path.abspath(__file__))
environment = {**os.environ, "PYTHONPATH": os.path.dirname(here)}
found = "the project as it was found"


def writeJSON(value):
  return (json.dumps(value, indent=1) + "\n").encode()


def everyPoseHasItsParts(changes, standing):
  for name in standing.names():
    if name.startswith("poses/") and changes.get(name, b"") is not None:
      for part in json.loads(changes.get(name) or standing.read(name))["parts"]:
        path = f"parts/{part}.json"
        if changes.get(path, b"") is None or path not in changes and standing.version(path) is None:
          raise Depended(f"{name} uses the part {part}, which would be gone", [name])


def historyOf(folder, check=everyPoseHasItsParts):
  return History(Project(folder, ("project.json", "parts/*.json", "poses/*.json"), "testing", writeJSON, ("id",), check))


def writeFile(folder, name, value):
  path = os.path.join(folder, name)
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with open(path, "wb") as file:
    file.write(writeJSON(value))


def edit(history, changes, reason):
  with history.editing() as held:
    return held.apply({name: None if value is None else writeJSON(value) for name, value in changes.items()}, reason)


def openedAfterAKill(steps):
  """What a project is found to be after its process died before one step of an edit or of its gathering."""
  with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    writeFile(folder, "project.json", {"name": "one"})
    writeFile(folder, "parts/blade.json", {"length": 760})
    child = subprocess.run([sys.executable, os.path.join(here, "killedEdit.py"), folder, str(steps)], env=environment,
      capture_output=True, text=True)
    if child.returncode not in (0, 7):
      raise AssertionError(child.stderr)
    history = historyOf(folder)
    reasons = [entry.reason for entry in history.entries()]
    history.store.git("fsck", "--strict", "--no-dangling")
    with open(os.path.join(folder, "project.json"), encoding="utf-8") as file:
      state = json.load(file)["name"], *sorted(os.listdir(os.path.join(folder, "parts")))
    notes = history.takeNotes()
    history.close()
    return child.stdout.strip(), reasons, state, [note.partition(" (")[0] for note in notes if "waited" not in note]


class HistoryTests(unittest.TestCase):
  def folderWith(self, files):
    # Not in the machine's temporary folder, where a virus scanner reads every file before a test may.
    os.makedirs(os.path.join(here, "build"), exist_ok=True)
    temporary = tempfile.TemporaryDirectory(dir=os.path.join(here, "build"), ignore_cleanup_errors=True)
    self.addCleanup(temporary.cleanup)
    for name, value in files.items():
      writeFile(temporary.name, name, value)
    return temporary.name

  def opened(self, folder, **options):
    history = historyOf(folder, **options)
    self.addCleanup(history.close)
    return history

  def read(self, folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as file:
      return json.load(file)

  def testAnEditKilledAtAnyStepIsWhollyThereOrNotAtAllAndSaysWhich(self):
    steps = int(openedAfterAKill(3000)[0])
    self.assertGreater(steps, 10)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
      results = [result[1:] for result in pool.map(openedAfterAKill, range(steps + 1))]
    before = [found], ("one", "blade.json"), []
    after = ["both halves", found], ("two", "grip.json"), []
    finished = *after[:2], ["an edit was stopped halfway and is now finished"]
    self.assertEqual([result for index, result in enumerate(results) if index == 0 or results[index - 1] != result],
      [before, finished, after])

  def testAnEditCostsUnderFiveMillisecondsWhateverTheSizeOfTheProjectAndABurstNeverWaitsForGit(self):
    draw, medians = random.Random(1), {}
    for count in (60, 1000):
      parts = {f"parts/part{number:05}.json": {"strokes": [{"id": stroke, "points": [draw.randrange(4000) for _ in
        range(60)]} for stroke in range(4)]} for number in range(count)}
      folder = self.folderWith(parts)
      history, times = self.opened(folder, check=lambda changes, standing: None), []
      for number in range(1000):
        name = f"parts/part{draw.randrange(count):05}.json"
        parts[name]["strokes"][number % 4]["points"][number % 60] = -number
        content = writeJSON(parts[name])
        begun = time.perf_counter()
        with history.editing() as held:
          held.apply({name: content}, f"edit {number}")
        times.append((time.perf_counter() - begun) * 1000)
      medians[count] = statistics.median(times)
      # An edit that waited over a second, for the worker or for the first look over the files, would say so.
      self.assertEqual([note for note in history.takeNotes() if "waited" in note], [])
      begun = time.perf_counter()
      self.assertEqual(history.entries(1)[0].edit, 1001)
      print(f"\n{count} files: an edit {medians[count]:.2f} ms (median of 1000), {sorted(times)[989]:.1f} ms at 99 in "
        f"100, {max(times):.0f} at worst; the rest of the gathering {time.perf_counter() - begun:.1f} s", file=sys.stderr)
    self.assertLess(max(medians.values()), 5)
    self.assertLess(medians[1000], medians[60] * 1.5 + 0.5)

  def testOneEditIsTakenBackBeneathLaterOnesAndNeverAgainstThem(self):
    folder = self.folderWith({"parts/blade.json": {"length": 760, "marks": [{"id": "edge", "width": 2}, {"id": "spine",
      "width": 3}]}})
    history, blade = self.opened(folder), self.read(folder, "parts/blade.json")
    history.settle()
    blade["length"] = 836
    edit(history, {"parts/blade.json": blade, "parts/grip.json": {"length": 90}}, "longer, with a grip")
    blade["marks"] = [{"id": "point", "width": 1}, blade["marks"][0], {"id": "spine", "width": 5}]
    edit(history, {"parts/blade.json": blade}, "a heavier spine")
    edit(history, {"poses/hold.json": {"parts": ["blade", "grip"]}}, "the hold")
    with self.assertRaises(HistoryError) as raised:
      history.undo([2])
    self.assertEqual(str(raised.exception), "poses/hold.json uses the part grip, which would be gone; poses/hold.json "
      "need it, edit 4, the hold. Change those first, or take back the later edits with it")
    self.assertEqual(self.read(folder, "parts/blade.json"), blade)
    self.assertEqual(history.undo([4, 2]), 5)
    self.assertEqual(self.read(folder, "parts/blade.json"), {**blade, "length": 760})
    self.assertEqual(os.listdir(os.path.join(folder, "parts")), ["blade.json"])
    edit(history, {"parts/blade.json": {**blade, "marks": []}}, "bare")
    with self.assertRaises(HistoryError) as raised:
      history.undo([3])
    self.assertEqual(str(raised.exception), "edit 3 changed parts/blade.json at marks.spine, which later "
      "edits changed too: edit 6, bare. Undo them together ([3, 6]), or set those places by a new edit")

  def testTwoProcessesAtOnceLoseNoEdit(self):
    folder = self.folderWith({"project.json": {"count": 0}})
    history = self.opened(folder)
    history.settle()
    script = ("import json, sys\nfrom testProjectHistory import historyOf, writeJSON\nhistory = historyOf(sys.argv[1])\n"
      "for number in range(150):\n  with history.editing() as held:\n    count = json.loads(held.read('project.json'))"
      "['count']\n    held.apply({'project.json': writeJSON({'count': count + 1})}, f'from {count}')\n"
      "  if number % 50 == 49:\n    history.gather()\nhistory.close()\n")
    others = [subprocess.Popen([sys.executable, "-c", script, folder], cwd=here, env=environment) for _ in range(2)]
    self.assertEqual([other.wait() for other in others], [0, 0])
    self.assertEqual(self.read(folder, "project.json"), {"count": 300})
    self.assertEqual([entry.reason for entry in history.entries()], [*(f"from {count}" for count in range(299, -1, -1)),
      found])

  def testAChangeFromOutsideIsKeptAsAnEditOfItsOwnAndNeverOverwritten(self):
    folder = self.folderWith({"parts/blade.json": {"length": 760}, "parts/grip.json": {"length": 90}})
    history = self.opened(folder)
    history.settle()
    history.gather()
    with history.editing() as held:
      held.read("parts/blade.json")
      writeFile(folder, "parts/blade.json", {"length": 1})
      with self.assertRaises(HistoryError) as raised:
        held.apply({"parts/blade.json": writeJSON({"length": 800})}, "longer")
    self.assertEqual(str(raised.exception), "parts/blade.json was changed by something else in the meantime. That is "
      "kept as edit 2; read it and make the edit again")
    self.assertEqual(self.read(folder, "parts/blade.json"), {"length": 1})
    history.close()
    os.remove(os.path.join(folder, "parts", "grip.json"))
    self.assertEqual([entry.reason for entry in self.opened(folder).entries()], [
      "changed outside the tools: parts/grip.json", "changed outside the tools: parts/blade.json", found])


if __name__ == "__main__":
  unittest.main()
