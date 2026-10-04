"""Runs the real Windows transfer scripts with this machine's Windows PowerShell 5.1; only WinRM is replaced."""
import os
import shutil
import tempfile
import unittest

from facetClient import windowsFiles
from facetClient.linuxFiles import FileTransferError
from testWindowsJobs import LocalPowerShell


class CheckedRemotePathTests(unittest.TestCase):
  def testDrivePathsAndProfileRelativePathsAreKept(self):
    self.assertEqual([windowsFiles.checkedRemotePath(path) for path in ("C:\\Temp\\a.txt", "D:/x", "logs\\a.txt",
      "~\\a.txt", "~/a.txt")], ["C:\\Temp\\a.txt", "D:/x", "logs\\a.txt", "a.txt", "a.txt"])

  def testSharesRootedPathsAndOtherProfilesAreRefused(self):
    for path in ("\\\\zircon\\share\\a.txt", "//zircon/share", "\\Temp\\a.txt", "~admin\\a.txt", "C:a.txt", "~"):
      with self.assertRaises(FileTransferError):
        windowsFiles.checkedRemotePath(path)

  def testProfilePrefixCannotSmuggleASharePathOrDrive(self):
    for path in ("~\\\\zircon\\share\\a.txt", "~/\\\\zircon\\share", "~\\C:\\Windows\\win.ini", "~\\"):
      with self.assertRaises(FileTransferError):
        windowsFiles.checkedRemotePath(path)


class TransferTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, self.folder)
    self.connection = LocalPowerShell(self.folder)
    self.payload = os.path.join(self.folder, "payload.bin")
    with open(self.payload, "wb") as payloadFile:
      payloadFile.write(os.urandom(2 * windowsFiles.chunkBytes + 1234))
    self.remote = os.path.join(self.folder, "remote", "copy.bin")
    os.mkdir(os.path.dirname(self.remote))

  def testRoundTripAcrossChunksIsExact(self):
    put = windowsFiles.putFile(self.connection, self.payload, self.remote, False)
    back = os.path.join(self.folder, "back.bin")
    got = windowsFiles.getFile(self.connection, self.remote, back, False)
    with open(self.payload, "rb") as original, open(back, "rb") as returned:
      self.assertEqual((put["bytes"], got["bytes"], original.read() == returned.read()),
        (2 * windowsFiles.chunkBytes + 1234, 2 * windowsFiles.chunkBytes + 1234, True))
    self.assertEqual(os.listdir(os.path.dirname(self.remote)), ["copy.bin"])

  def testExistingRemoteFileIsKeptWithoutOverwriteAndKeepsItsACLWithIt(self):
    with open(self.remote, "wb") as existing:
      existing.write(b"original")
    protect = ("param([string]$path)\n$acl = Get-Acl -LiteralPath $path\n$acl.SetAccessRuleProtection($true, $true)\n"
      "Set-Acl -LiteralPath $path -AclObject $acl\n(Get-Acl -LiteralPath $path).Sddl")
    before = self.connection.runScript(protect, {"path": self.remote})
    with self.assertRaises(Exception):
      windowsFiles.putFile(self.connection, self.payload, self.remote, False)
    with open(self.remote, "rb") as kept:
      self.assertEqual(kept.read(), b"original")
    windowsFiles.putFile(self.connection, self.payload, self.remote, True)
    after = self.connection.runScript("param([string]$path)\n(Get-Acl -LiteralPath $path).Sddl", {"path": self.remote})
    self.assertEqual((os.path.getsize(self.remote), after), (2 * windowsFiles.chunkBytes + 1234, before))

  def testFoldersAndMissingFilesAreRefused(self):
    with self.assertRaises(FileTransferError):
      windowsFiles.getFile(self.connection, os.path.dirname(self.remote), os.path.join(self.folder, "x"), False)
    with self.assertRaises(FileTransferError):
      windowsFiles.getFile(self.connection, os.path.join(self.folder, "missing.bin"), os.path.join(self.folder, "y"),
        False)
    with self.assertRaises(FileTransferError):
      windowsFiles.putFile(self.connection, self.payload, os.path.join(self.folder, "nowhere", "z.bin"), False)


if __name__ == "__main__":
  unittest.main()
