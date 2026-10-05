"""Source and destination checks and atomic writes on real files; a destination held open by this process makes a
rename fail as an image viewer holding it would. Nothing is replaced."""
import shutil
import tempfile
import unittest
from pathlib import Path

from comfyuiClient import outputFiles


class OutputFilesTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)

  def refusal(self, function, *arguments):
    with self.assertRaises(ValueError) as raised:
      function(*arguments)
    return str(raised.exception)

  def testBadDestinationsAreRefusedWithTheirReason(self):
    (self.folder / "taken.png").write_bytes(b"x")
    (self.folder / "folder.png").mkdir()
    cases = [("icon.png", "destination path 'icon.png' must be absolute"),
      (str(self.folder / "icon.gif"), f"destination {self.folder / 'icon.gif'} must end in .png, .webp"),
      (str(self.folder / "absent" / "icon.png"), f"destination folder {self.folder / 'absent'} does not exist; folders "
        "are never created"),
      (str(self.folder / "folder.png"), f"destination {self.folder / 'folder.png'} is a folder"),
      (str(self.folder / "taken.png"), f"destination {self.folder / 'taken.png'} exists; pass overwrite=true to replace "
        "it")]
    self.assertEqual([self.refusal(outputFiles.checkDestination, text, (".png", ".webp"), False) for text, _ in cases],
      [reason for _, reason in cases])

  def testAnExistingDestinationIsAcceptedWithOverwriteAndASuffixInAnyCase(self):
    (self.folder / "taken.png").write_bytes(b"x")
    self.assertEqual([outputFiles.checkDestination(str(self.folder / name), (".png",), True)
      for name in ("taken.png", "new.PNG")], [self.folder / "taken.png", self.folder / "new.PNG"])

  def testDestinationsNamingOneFileTwiceAreRefusedWhateverTheirCase(self):
    paths = [self.folder / "male" / "Gear.png", self.folder / "female" / "Gear.png", self.folder / "MALE" / "gear.PNG"]
    self.assertEqual(self.refusal(outputFiles.requireDistinct, paths), f"destinations {[str(path) for path in paths]} "
      "name the same file more than once")

  def testSourcesMustBeAbsoluteExistingFiles(self):
    self.assertEqual([self.refusal(outputFiles.requireSourceFile, text, "source") for text in ("coin.png",
      str(self.folder / "absent.png"), str(self.folder))], ["source path 'coin.png' must be absolute",
      f"source {self.folder / 'absent.png'} does not exist", f"source {self.folder} is a folder, not a file"])

  def testWritingReplacesAtomicallyLeavesNoTemporaryFileAndWarnsOnReplacing(self):
    path = self.folder / "icon.png"
    with self.assertLogs("comfyuiClient.outputFiles", "INFO") as logged:
      outputFiles.writeDestinations([path], b"first", False)
      outputFiles.writeDestinations([path], b"second!", True)
    self.assertEqual((path.read_bytes(), [entry.name for entry in self.folder.iterdir()]), (b"second!", ["icon.png"]))
    self.assertEqual(logged.output, [f"INFO:comfyuiClient.outputFiles:wrote {path} (5 bytes)",
      f"WARNING:comfyuiClient.outputFiles:replaced {path} (7 bytes)"])

  def testAFailedWriteChangesNoDestinationAndLeavesNoTemporaryFile(self):
    kept = self.folder / "male.png"
    kept.write_bytes(b"old")
    with self.assertRaises(FileNotFoundError):
      outputFiles.writeDestinations([kept, self.folder / "removed" / "female.png"], b"new", True)
    self.assertEqual((kept.read_bytes(), [entry.name for entry in self.folder.iterdir()]), (b"old", ["male.png"]))

  def testAFailedRenameLeavesNoTemporaryFileAndLogsOnlyTheDestinationsWritten(self):
    first, held = self.folder / "first.png", self.folder / "held.png"
    held.write_bytes(b"old")
    with held.open("rb"), self.assertLogs("comfyuiClient.outputFiles", "INFO") as logged, \
        self.assertRaises(PermissionError):
      outputFiles.writeDestinations([first, held], b"new", True)
    self.assertEqual((first.read_bytes(), held.read_bytes(), sorted(entry.name for entry in self.folder.iterdir())),
      (b"new", b"old", ["first.png", "held.png"]))
    self.assertEqual(logged.output, [f"INFO:comfyuiClient.outputFiles:wrote {first} (3 bytes)"])

  def testWithoutOverwriteADestinationThatAppearedSinceTheCheckIsKeptAndRefused(self):
    first, appeared = self.folder / "male.png", self.folder / "female.png"
    appeared.write_bytes(b"theirs")
    with self.assertLogs("comfyuiClient.outputFiles", "INFO") as logged:
      refusal = self.refusal(outputFiles.writeDestinations, [first, appeared], b"new", False)
    self.assertEqual((refusal, first.read_bytes(), appeared.read_bytes(), sorted(entry.name for entry in
      self.folder.iterdir())), (f"destination {appeared} exists; pass overwrite=true to replace it", b"new", b"theirs",
      ["female.png", "male.png"]))
    self.assertEqual(logged.output, [f"INFO:comfyuiClient.outputFiles:wrote {first} (3 bytes)"])

  def testAFailedAtomicWriteLeavesTheFileAndNoTemporaryFile(self):
    held = self.folder / "job.json"
    held.write_bytes(b"old")
    with held.open("rb"), self.assertRaises(PermissionError):
      outputFiles.writeAtomically(held, b"new")
    self.assertEqual((held.read_bytes(), [entry.name for entry in self.folder.iterdir()]), (b"old", ["job.json"]))


if __name__ == "__main__":
  unittest.main()
