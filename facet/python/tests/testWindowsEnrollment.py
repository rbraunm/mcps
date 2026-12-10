import os
import shutil
import string
import subprocess
import tempfile
import unittest

from facetClient import windowsEnrollment


class PasswordTests(unittest.TestCase):
  def testPasswordsAreLongCoverEveryClassAndDiffer(self):
    passwords = [windowsEnrollment.newPassword() for _ in range(50)]
    for password in passwords:
      self.assertEqual(len(password), windowsEnrollment.passwordLength)
      for group in (string.ascii_lowercase, string.ascii_uppercase, string.digits, windowsEnrollment.passwordSymbols):
        self.assertTrue(any(character in group for character in password), (password, group))
      self.assertFalse(set(password) & set("'\"`$ "))
    self.assertEqual(len(set(passwords)), 50)


class ScriptParseTests(unittest.TestCase):
  def testEnrollmentScriptsParseInWindowsPowerShell(self):
    folder = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, folder)
    for name in ("domainAccountScript", "localAccountScript", "verifyScript"):
      path = os.path.join(folder, f"{name}.ps1")
      with open(path, "w", encoding="utf-8-sig") as scriptFile:
        scriptFile.write(getattr(windowsEnrollment, name))
      check = (f"$errors = $null; [System.Management.Automation.Language.Parser]::ParseFile('{path}', [ref]$null, "
        "[ref]$errors) | Out-Null; $errors.Count")
      completed = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", check],
        capture_output=True, timeout=120)
      self.assertEqual(completed.stdout.decode().strip(), "0", name)


if __name__ == "__main__":
  unittest.main()
