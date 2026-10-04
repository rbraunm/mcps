"""Process enumeration, the kill-on-close Job Object, and the registry fingerprint, on real processes and the real
registry. The ComfyUI-shaped processes run Python's venv launcher copied to a fake python_embeded\\python.exe."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import comfyFixtures
from comfyuiClient import windowsProcesses


def isProcessRunning(processID):
  return processID in {entry[0] for entry in windowsProcesses.listProcesses()}


class WindowsProcessesTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
    self.pythonPath = comfyFixtures.buildPortableTree(self.folder / "ComfyUI", "0.38.0") / "python_embeded" / "python.exe"

  def sleeper(self):
    process = subprocess.Popen([str(self.pythonPath), "-c", "import time; time.sleep(120)"],
      creationflags=subprocess.CREATE_NO_WINDOW)
    self.addCleanup(process.wait)
    self.addCleanup(process.kill)
    return process

  def testAComfyUIInterpreterIsFoundByItsImagePath(self):
    process = self.sleeper()
    found = [entry for entry in windowsProcesses.findComfyUIProcesses() if entry[1].startswith(str(self.folder))]
    self.assertEqual(found, [(process.pid, str(self.pythonPath))])

  def testOtherInterpretersAreNotComfyUI(self):
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
      creationflags=subprocess.CREATE_NO_WINDOW)
    self.addCleanup(process.wait)
    self.addCleanup(process.kill)
    self.assertNotIn(process.pid, [entry[0] for entry in windowsProcesses.findComfyUIProcesses()])
    self.assertTrue(isProcessRunning(process.pid))

  def testClosingAJobKillsItsProcessesAndNoOthers(self):
    member = self.sleeper()
    outsider = self.sleeper()
    job = windowsProcesses.KillOnCloseJob()
    job.assign(member.pid)
    job.close()
    deadline = time.monotonic() + 10
    while member.poll() is None and time.monotonic() < deadline:
      time.sleep(0.1)
    self.assertEqual((member.poll() is not None, outsider.poll()), (True, None))

  def testTheHardwareFingerprintIsStableAndTrimmed(self):
    first = windowsProcesses.hardwareFingerprint()
    self.assertEqual(sorted(first), ["displayAdapters", "logicalProcessors", "processor"])
    self.assertEqual((first["logicalProcessors"], first["processor"], first == windowsProcesses.hardwareFingerprint()),
      (os.cpu_count(), first["processor"].strip(), True))
    self.assertEqual([sorted({"DriverDesc", "DriverVersion"} & set(adapter)) for adapter in first["displayAdapters"]],
      [["DriverDesc", "DriverVersion"]] * len(first["displayAdapters"]))


if __name__ == "__main__":
  unittest.main()
