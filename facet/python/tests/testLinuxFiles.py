import os
import shutil
import tempfile
import unittest

from facetClient.linuxFiles import FileTransferError, remoteAbsolutePath, writeLocalFile

home = "/home/claude"


class RemoteAbsolutePathTests(unittest.TestCase):
  def testAbsolutePathIsKept(self):
    self.assertEqual(remoteAbsolutePath("/etc/hosts", home), "/etc/hosts")

  def testRelativeAndTildePathsResolveInClaudesHome(self):
    self.assertEqual([remoteAbsolutePath(path, home) for path in ("notes/a.txt", "~/notes/a.txt")],
      ["/home/claude/notes/a.txt", "/home/claude/notes/a.txt"])

  def testAnotherUsersHomeIsRefused(self):
    with self.assertRaises(FileTransferError) as raised:
      remoteAbsolutePath("~root/.bashrc", home)
    self.assertEqual(str(raised.exception), "~root/.bashrc: only ~/ (Claude's home) is understood, not another user's ~")

  def testBareHomeIsRefused(self):
    with self.assertRaises(FileTransferError):
      remoteAbsolutePath("~", home)


class WriteLocalFileTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, self.folder)

  def testWritesIntoNewFoldersAndReturnsTheSize(self):
    path = os.path.join(self.folder, "a", "b", "file.bin")
    size = writeLocalFile(path, False, lambda openFile: openFile.write(b"0123456789"))
    with open(path, "rb") as written:
      self.assertEqual((size, written.read()), (10, b"0123456789"))

  def testExistingFileIsKeptWithoutOverwrite(self):
    path = os.path.join(self.folder, "file.txt")
    with open(path, "wb") as existing:
      existing.write(b"original")
    with self.assertRaises(FileTransferError):
      writeLocalFile(path, False, lambda openFile: openFile.write(b"replacement"))
    with open(path, "rb") as kept:
      self.assertEqual(kept.read(), b"original")

  def testOverwriteReplacesTheFile(self):
    path = os.path.join(self.folder, "file.txt")
    with open(path, "wb") as existing:
      existing.write(b"original")
    writeLocalFile(path, True, lambda openFile: openFile.write(b"new"))
    with open(path, "rb") as replaced:
      self.assertEqual(replaced.read(), b"new")

  def testFailedTransferLeavesTheOldFileAndNoPartialFile(self):
    path = os.path.join(self.folder, "file.txt")
    with open(path, "wb") as existing:
      existing.write(b"original")

    def failHalfway(openFile):
      openFile.write(b"half")
      raise ConnectionError("dropped")

    with self.assertRaises(ConnectionError):
      writeLocalFile(path, True, failHalfway)
    with open(path, "rb") as kept:
      self.assertEqual((kept.read(), os.listdir(self.folder)), (b"original", ["file.txt"]))


if __name__ == "__main__":
  unittest.main()
