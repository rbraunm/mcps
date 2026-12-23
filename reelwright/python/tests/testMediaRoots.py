import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError

from syntheticMedia import newRoots
from videoEdit.mediaRoots import MediaReference, MediaRoots, rootsFromEnvironment
from videoEdit.mediaTools import SettingError
from videoEdit.projectFiles import ProjectError, problemsOf


class MediaRootsTests(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.project = os.path.join(self.holder.name, "project")
    self.footage = os.path.join(self.holder.name, "footage")
    self.takes = os.path.join(self.footage, "takes")
    for folder in (self.project, self.takes):
      os.makedirs(folder)
    self.roots = newRoots(footage=self.footage)

  def tearDown(self):
    self.holder.cleanup()

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def testAFileInTheProjectIsNamedUnderTheProjectRoot(self):
    reference = self.roots.referenceFor(self.project, os.path.join(self.project, "media", "walk.mp4"))
    self.assertEqual(reference.model_dump(), {"root": "project", "path": "media/walk.mp4"})

  def testAFileUnderAMappedFolderIsNamedUnderThatRoot(self):
    reference = self.roots.referenceFor(self.project, os.path.join(self.footage, "day1", "walk.mp4"))
    self.assertEqual(reference.model_dump(), {"root": "footage", "path": "day1/walk.mp4"})

  def testTheDeepestRootHoldingAFileNamesIt(self):
    self.roots.setRoot("takes", self.takes)
    reference = self.roots.referenceFor(self.project, os.path.join(self.takes, "walk.mp4"))
    self.assertEqual(reference.model_dump(), {"root": "takes", "path": "walk.mp4"})

  def testAFileUnderNoRootIsRefusedNamingTheRootsFile(self):
    stray = os.path.join(self.holder.name, "elsewhere", "walk.mp4")
    self.assertEqual(self.refusal(lambda: self.roots.referenceFor(self.project, stray)), f"{stray} lies neither in "
      f"the project nor under a media root of this machine; {self.roots.path} maps ['footage']")

  def testAReferenceResolvesToThisMachinesFolder(self):
    self.assertEqual(self.roots.resolve(self.project, MediaReference(root="footage", path="day1/walk.mp4")),
      os.path.join(self.footage, "day1", "walk.mp4"))
    self.assertEqual(self.roots.resolve(self.project, MediaReference(root="project", path="media/walk.mp4")),
      os.path.join(self.project, "media", "walk.mp4"))

  def testTheSameReferenceResolvesElsewhereOnAMachineThatMapsTheRootElsewhere(self):
    other = newRoots(footage=self.takes)
    reference = MediaReference(root="footage", path="walk.mp4")
    self.assertEqual((self.roots.resolve(self.project, reference), other.resolve(self.project, reference)),
      (os.path.join(self.footage, "walk.mp4"), os.path.join(self.takes, "walk.mp4")))

  def testAnUnmappedRootIsRefusedNamingTheRootsFile(self):
    self.assertEqual(self.refusal(lambda: self.roots.resolve(self.project, MediaReference(root="archive",
      path="walk.mp4"))), f"the media root archive is not mapped to a folder on this machine; {self.roots.path} maps "
      "['footage']")

  def testSettingARootWritesTheFileAndTakesEffectAtOnce(self):
    folders = self.roots.setRoot("takes", self.takes)
    with open(self.roots.path, encoding="utf-8") as rootsFile:
      self.assertEqual(json.load(rootsFile), {"footage": self.footage, "takes": self.takes})
    self.assertEqual(folders, {"footage": self.footage, "takes": self.takes})
    self.assertEqual(MediaRoots(self.roots.path).folders(), folders)

  def testARootNamedProjectOrAFolderThatIsNotThereIsRefused(self):
    self.assertEqual(self.refusal(lambda: self.roots.setRoot("project", self.takes)), "a media root cannot be named "
      "\"project\", which names the project's own folder")
    for name in ("my footage", "footage\n", "footage.", "aux"):
      self.assertEqual(self.refusal(lambda: self.roots.setRoot(name, self.takes)), "a media root's name is letters, "
        "digits, dots, hyphens and underscores, at most 100 of them, starting with a letter or digit, not ending with a dot, and not a "
        f"device name of Windows such as NUL, got {name!r}")
    missing = os.path.join(self.holder.name, "absent")
    self.assertEqual(self.refusal(lambda: self.roots.setRoot("archive", missing)), "a media root maps to an existing "
      f"folder given by its full path, got {missing!r}")

  def testRootsSetFromManyThreadsAndASecondServersObjectAreAllKept(self):
    other = MediaRoots(self.roots.path)
    folders = []
    for number in range(24):
      folders.append(os.path.join(self.holder.name, f"shoot{number}"))
      os.mkdir(folders[-1])
    with ThreadPoolExecutor(max_workers=12) as pool:
      list(pool.map(lambda number: (self.roots if number % 2 else other).setRoot(f"shoot{number}", folders[number]),
        range(24)))
    self.assertEqual(self.roots.folders(), {"footage": self.footage,
      **{f"shoot{number}": folders[number] for number in range(24)}})
    self.assertEqual([name for name in os.listdir(os.path.dirname(self.roots.path)) if name.endswith(".partial")], [])

  def testAPathThatCouldLeaveItsRootIsRefused(self):
    for path in ("../walk.mp4", "day1/../../walk.mp4", "/walk.mp4", "C:/walk.mp4", "day1\\walk.mp4", ""):
      with self.assertRaises(ValidationError) as raised:
        MediaReference(root="footage", path=path)
      self.assertEqual(problemsOf(raised.exception), "value: Value error, a media path is relative to its root, with "
        f"forward slashes and no '..', got {path!r}")


class RootsFileTests(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.path = os.path.join(self.holder.name, "mediaRoots.json")

  def tearDown(self):
    self.holder.cleanup()

  def written(self, text):
    with open(self.path, "w", encoding="utf-8") as rootsFile:
      rootsFile.write(text)
    return self.path

  def refusal(self, environment):
    with self.assertRaises(SettingError) as raised:
      rootsFromEnvironment(environment)
    return str(raised.exception)

  def testTheVariableIsRequired(self):
    self.assertEqual(self.refusal({}), "the mediaRootsFile environment variable must name, by its full path, the "
      "file that maps this machine's media roots to folders")

  def testAFileThatIsNotThereIsRefused(self):
    self.assertRegex(self.refusal({"mediaRootsFile": self.path}),
      r"^the media roots file .*mediaRoots\.json cannot be read: \[Errno 2\] No such file or directory")

  def testAFileThatIsNotAMapOfNamesToFullPathsIsRefused(self):
    for text in ("[]", "{\"footage\": \"relative/folder\"}", "{\"project\": \"C:/footage\"}", "{\"my footage\": \"C:/x\"}",
        "{\"footage\\n\": \"C:/x\"}"):
      self.assertEqual(self.refusal({"mediaRootsFile": self.written(text)}), f"the media roots file {self.path} must "
        "hold one JSON object of root names (letters, digits, dots, hyphens and underscores, at most 100 of them, starting with a letter "
        "or digit, not ending with a dot, and not a device name of Windows such as NUL; not \"project\") to full "
        "folder paths")

  def testAnEmptyMapIsAMachineWithNoRootsYet(self):
    self.assertEqual(rootsFromEnvironment({"mediaRootsFile": self.written("{}")}).folders(), {})


if __name__ == "__main__":
  unittest.main()
