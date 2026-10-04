"""Runs the real launcher, supervisor, entries, snapshot, and cancel scripts with this machine's Windows PowerShell 5.1
(jobs start through Win32_Process.Create as they do remotely); only the WinRM transport is replaced."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from facetClient.inventory import Host
from facetClient.linuxJobs import EntriesRejected
from facetClient.windowsJobs import WindowsJobs
from facetClient.winrmConnection import WindowsCommandError


class LocalPowerShell:
  def __init__(self, appData):
    self.appData = appData
    self.host = Host(name="local", address="localhost", operatingSystem="windows", shell=None, domain=None,
      purpose=None)

  def runScript(self, script, parameters=None):
    scriptPath = os.path.join(self.appData, "script.ps1")
    parametersPath = os.path.join(self.appData, "parameters.json")
    with open(scriptPath, "w", encoding="utf-8-sig") as scriptFile:
      scriptFile.write(script)
    with open(parametersPath, "w", encoding="utf-8") as parametersFile:
      json.dump(parameters or {}, parametersFile)
    splat = (f"$values = @{{}}; (Get-Content -Raw -LiteralPath '{parametersPath}' | ConvertFrom-Json).psobject.Properties |"
      f" ForEach-Object {{ $values[$_.Name] = $_.Value }}; & '{scriptPath}' @values")
    completed = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
      "-Command", splat], capture_output=True, env={**os.environ, "LOCALAPPDATA": self.appData}, timeout=600)
    if completed.returncode != 0:
      raise WindowsCommandError(completed.stderr.decode("utf-8", errors="replace"))
    return completed.stdout.decode("utf-8").strip()


class WindowsJobTests(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.appData = tempfile.mkdtemp()
    cls.jobs = WindowsJobs(LocalPowerShell(cls.appData))

  @classmethod
  def tearDownClass(cls):
    shutil.rmtree(cls.appData, ignore_errors=True)

  def runJob(self, entries, wait=60):
    return self.jobs.read(self.jobs.start(entries), wait, 4096)

  def outputs(self, result):
    return [(step["exitCode"], step["stdout"].strip(), step["stderr"].strip()) for step in result["steps"]]

  def testStateCarriesFromEntryToEntry(self):
    result = self.runJob(["$greeting = 'hello'\nfunction Get-Greeting { \"$greeting from $(Split-Path -Leaf $PWD)\" }",
      "New-Item -ItemType Directory -Force work | Out-Null\nSet-Location work", "Get-Greeting"])
    self.assertEqual((result["state"], self.outputs(result)),
      ("completed", [(0, "", ""), (0, "", ""), (0, "hello from work", "")]))

  def testPowerShellErrorFailsTheEntryAndStopsTheJob(self):
    result = self.runJob(["'first'", "Write-Error 'oops'\n'after the error'", "'never'"])
    self.assertEqual((result["state"], result["skipped"]), ("failed", 1))
    self.assertEqual(self.outputs(result)[0], (0, "first", ""))
    exitCode, stdout, stderr = self.outputs(result)[1]
    self.assertEqual((exitCode, stdout, stderr.splitlines()[0].endswith("2.ps1 : oops")), (1, "after the error", True))

  def testNativeStderrIsOutputNotFailureButNativeExitCodeIs(self):
    result = self.runJob(["cmd /c \"echo progress 1>&2 & exit 0\"", "cmd /c exit 3", "'never'"])
    self.assertEqual(self.outputs(result), [(0, "", "progress"), (3, "", "")])

  def testThrowAndExitEndTheJobWithTheirCodes(self):
    thrown = self.runJob(["throw 'broken'"])
    self.assertEqual((thrown["steps"][0]["exitCode"], "broken" in thrown["steps"][0]["stderr"]), (1, True))
    exited = self.runJob(["'before'; exit 7", "'never'"])
    self.assertEqual((exited["state"], exited["skipped"], self.outputs(exited)), ("failed", 1, [(7, "before", "")]))

  def testObjectsHostWarningsAndUnicodeBecomeText(self):
    result = self.runJob(["[pscustomobject]@{ Name = 'caf\u00e9'; Size = 42 } | Format-Table -AutoSize",
      "Write-Host 'from host'; Write-Warning 'careful'"])
    table, host = result["steps"]
    self.assertEqual(table["stdout"].split(), ["Name", "Size", "----", "----", "caf\u00e9", "42"])
    self.assertEqual((host["stdout"].strip(), host["stderr"].strip()), ("from host", "WARNING: careful"))

  def testEntriesThatDoNotParseAreAllReportedAndNothingRuns(self):
    with self.assertRaises(EntriesRejected) as raised:
      self.jobs.start(["New-Item ran", "if ($true) {", "'fine'", "function ("])
    reported = [line.split(":")[0] for line in str(raised.exception).splitlines()[1:]]
    self.assertEqual(sorted(set(reported)), ["entry 2", "entry 4"])
    self.assertFalse(os.path.exists(os.path.join(os.path.expanduser("~"), "ran")))

  def testRunningJobIsReportedThenCancelled(self):
    jobName = self.jobs.start(["'begun'", "Start-Sleep -Seconds 300", "'never'"])
    running = self.jobs.read(jobName, 3, 4096)
    self.assertEqual((running["state"], self.outputs(running)[0], running["steps"][1]["exitCode"]),
      ("running", (0, "begun", ""), None))
    cancelled = self.jobs.cancel(jobName)
    self.assertEqual((cancelled["state"], cancelled["skipped"], cancelled["steps"][0]["exitCode"]), ("cancelled", 1, 0))
    self.assertIsNotNone(cancelled["steps"][1]["exitCode"])

  def testListShowsJobsWithTheirStates(self):
    jobName = self.jobs.start(["'listed'"])
    self.jobs.read(jobName, 60, None)
    listed = {job["jobID"]: job for job in self.jobs.list()}
    self.assertEqual((listed[f"local/{jobName}"]["state"], listed[f"local/{jobName}"]["entries"]), ("completed", 1))


if __name__ == "__main__":
  unittest.main()
