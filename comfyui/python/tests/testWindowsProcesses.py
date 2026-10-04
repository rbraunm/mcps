"""Process enumeration, the kill-on-close Job Object, and the registry fingerprint, on real processes and the real
registry, which the fingerprint test reads independently through reg.exe. The ComfyUI-shaped processes run Python's
venv launcher copied to a fake python_embeded\\python.exe."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import comfyFixtures
from comfyuiClient import windowsProcesses

processorsKey = r"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System\CentralProcessor"
displayAdaptersKey = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
registryValuePattern = re.compile(r" {4}(?P<name>\S+) {4}(?P<type>REG_\w+) {4}(?P<data>.*)")


def isProcessRunning(processID):
  return processID in {entry[0] for entry in windowsProcesses.listProcesses()}


def registryQuery(key):
  """(values as {name: data}, subkey names) of a key, as reg.exe prints them."""
  lines = subprocess.run(["reg", "query", key], capture_output=True, encoding="utf-8", errors="replace",
    check=True).stdout.splitlines()
  values = {}
  for line in lines:
    if match := registryValuePattern.fullmatch(line):
      values[match["name"]] = int(match["data"], 16) if match["type"] == "REG_QWORD" else match["data"]
  subkeys = [line.rsplit("\\", 1)[1] for line in lines if line.startswith(key + "\\")]
  return values, subkeys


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

  def testTheHardwareFingerprintIsWhatRegExeReadsFromTheRegistry(self):
    _, processorSubkeys = registryQuery(processorsKey)
    processorValues, _ = registryQuery(f"{processorsKey}\\0")
    _, adapterSubkeys = registryQuery(displayAdaptersKey)
    adapters = []
    for subkey in adapterSubkeys:
      if re.fullmatch(r"\d{4}", subkey):
        values, _ = registryQuery(f"{displayAdaptersKey}\\{subkey}")
        adapters.append({name: values[name] for name in ("DriverDesc", "DriverVersion", "HardwareInformation.qwMemorySize")
          if name in values})
    self.assertEqual(windowsProcesses.hardwareFingerprint(), {"logicalProcessors": len(processorSubkeys),
      "processor": processorValues["ProcessorNameString"].strip(),
      "displayAdapters": sorted(adapters, key=lambda adapter: json.dumps(adapter, sort_keys=True))})


if __name__ == "__main__":
  unittest.main()
