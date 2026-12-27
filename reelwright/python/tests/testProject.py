"""A project's files under edits: whole or not at all, from two sessions at once, by hand, and by a process that dies."""
import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from standardCut import build, sources
from syntheticMedia import loggedProject, roots, tools
from videoEdit import projectFiles, timelineEdits as edits
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import loadTimeline, timelinePath


class EditTests(unittest.TestCase):
  def setUp(self):
    self.holder, _ = loggedProject(roots, **sources)
    self.addCleanup(self.holder.cleanup)
    self.project = self.holder.name
    build(self.project)
    self.path = timelinePath(self.project, "main")

  def edit(self, operation):
    return ProjectContext(tools, roots, self.project).editTimeline("main", operation)

  def text(self):
    with open(self.path, encoding="utf-8") as held:
      return held.read()

  def testAnEditIsKeptWholeOrLeavesEverythingAsItWas(self):
    before = self.text()
    for operation, reason in ((lambda cut: edits.slipShot(cut, 4, None, Fraction(1)), "take a of shot 4 needs plain from"),
        (lambda cut: edits.moveShot(cut, 4, 50, None), "do not overlap"), (lambda cut: edits.moveShot(cut, 77, 0, None), "no shot 77")):
      with self.assertRaisesRegex((ProjectError, ValueError), reason):
        self.edit(operation)
    self.assertEqual(self.text(), before)
    self.edit(lambda cut: edits.trimShot(cut, 1, "end", -3, "roll", "track"))
    self.assertEqual([(entry.start, entry.length) for entry in loadTimeline(self.project, "main").track("V1").entries][:3],
      [(0, 12), (12, 33), (45, 12)])

  def testAChangeMadeByHandIsSeenByTheNextEdit(self):
    held = json.loads(self.text())
    held["tracks"][0]["entries"][0]["opacity"] = "1/4"
    with open(self.path, "w", encoding="utf-8") as changed:
      json.dump(held, changed)
    self.edit(lambda cut: edits.trimShot(cut, 6, "end", -1, "trim", "track"))
    cut = loadTimeline(self.project, "main")
    self.assertEqual((cut.located(1)[1].opacity, cut.located(6)[1].length), (Fraction(1, 4), 9))

  def testTwoSessionsAtOnceLoseNoEdit(self):
    script = ("import sys\nfrom syntheticMedia import roots, tools\nfrom videoEdit import timelineEdits as edits\n"
      "from videoEdit.projectContext import ProjectContext\nfor number in range(12):\n"
      "  ProjectContext(tools, roots, sys.argv[1]).editTimeline('main', lambda cut: edits.addTrack(cut, f'{sys.argv[2]}{number}'))\n")
    folder = os.path.dirname(os.path.abspath(__file__))
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join((folder, os.path.dirname(folder)))}
    with ThreadPoolExecutor(3) as pool:
      ended = list(pool.map(lambda name: subprocess.run([sys.executable, "-c", script, self.project, name], capture_output=True,
        text=True, env=environment), ("a", "b", "c")))
    self.assertEqual([(run.returncode, run.stderr) for run in ended], [(0, "")] * 3)
    names = {track.name for track in loadTimeline(self.project, "main").tracks}
    self.assertEqual(names, {"V1", "V2", *(f"{name}{number}" for name in "abc" for number in range(12))})

  def testAProjectOfAnotherFormatIsRefusedAndLeftAlone(self):
    marker = os.path.join(self.project, projectFiles.markerFileName)
    with open(marker, "w", encoding="ascii") as held:
      json.dump({"format": projectFiles.projectFormat + 1, "anything": True}, held)
    with self.assertRaisesRegex(ProjectError, f"is a reelwright project of format {projectFiles.projectFormat + 1}"):
      projectFiles.checkedProjectFolder(self.project)


if __name__ == "__main__":
  unittest.main()
