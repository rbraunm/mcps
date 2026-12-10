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

  def testNonTerminatingErrorIsReportedButOnlyAnEscapingErrorFailsTheEntry(self):
    result = self.runJob(["Write-Error 'reported'\n'after the error'", "$ErrorActionPreference = 'Stop'",
      "Write-Error 'oops'\n'never printed'", "'never'"])
    self.assertEqual((result["state"], result["skipped"]), ("failed", 1))
    first, second, third = self.outputs(result)
    self.assertEqual((first[0], first[1], "reported" in first[2]), (0, "after the error", True))
    self.assertEqual(second, (0, "", ""))
    self.assertEqual((third[0], third[1], "oops" in third[2]), (1, "", True))

  def testNativeStderrUnderStopIsReportedAndTheProgramFinishes(self):
    result = self.runJob(["$ErrorActionPreference = 'Stop'\ncmd /c \"echo progress 1>&2 & echo out & exit 0\""])
    self.assertEqual(self.outputs(result), [(0, "out", "progress")])

  def testCaughtErrorRecordIsOutputNotFailure(self):
    result = self.runJob(["try { Get-Item C:\\nothing-here -ErrorAction Stop } catch { $_.Exception.Message }"])
    self.assertEqual((result["state"], result["steps"][0]["exitCode"], "nothing-here" in result["steps"][0]["stdout"]),
      ("completed", 0, True))

  def testStdinIsClosedSoPromptsDoNotHang(self):
    result = self.runJob(["cmd /c \"set /p answer=question: & echo got [%answer%]\""], wait=30)
    self.assertEqual((result["state"], "got" in result["steps"][0]["stdout"]), ("completed", True))

  def testBreakEndsOnlyItsEntry(self):
    result = self.runJob(["1..3 | ForEach-Object { if ($_ -eq 2) { break }; \"item $_\" }\n'after break'", "'next entry'"])
    self.assertEqual(self.outputs(result), [(0, "item 1", ""), (0, "next entry", "")])

  def testExitZeroEndsOnlyItsEntry(self):
    result = self.runJob(["'a'; exit 0; 'skipped'", "'b ran'"])
    self.assertEqual((result["state"], self.outputs(result)), ("completed", [(0, "a", ""), (0, "b ran", "")]))

  def testNoNewlineHostWritesJoinNativeUTF8DecodesAndNativesStartInHome(self):
    result = self.runJob(["Write-Host -NoNewline 'ab'; Write-Host 'cd'", "cmd /c echo caf\u00e9",
      "[System.IO.Directory]::GetCurrentDirectory() -eq (Resolve-Path $HOME).Path"])
    self.assertEqual(self.outputs(result), [(0, "abcd", ""), (0, "caf\u00e9", ""), (0, "True", "")])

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
