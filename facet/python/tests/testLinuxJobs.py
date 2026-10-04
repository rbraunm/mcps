"""Runs the real supervisor, entries, and launcher scripts with Git for Windows' bash; only SFTP is replaced."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest

from facetClient.linuxJobs import (entriesScript, launcherScript, readJob, runnerIsJobCheck, runnerScript,
  startFailedExitCode, syntaxExitCode)

jobName = "20261003T120000Z-abcdef"


def gitBashPath():
  execPath = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
  bashPath = pathlib.Path(execPath).parents[2] / "usr" / "bin" / "bash.exe"
  if not bashPath.exists():
    raise RuntimeError(f"no Git for Windows bash at {bashPath}")
  return str(bashPath)


class LocalFiles:
  def __init__(self, runnerAlive=False):
    self.runnerAlive = runnerAlive

  def names(self, directory):
    return set(os.listdir(directory))

  def size(self, path):
    return os.path.getsize(path)

  def readRange(self, path, offset, length):
    with open(path, "rb") as localFile:
      localFile.seek(offset)
      return localFile.read(length)

  def readText(self, path):
    with open(path, "rb") as localFile:
      return localFile.read().decode("utf-8").strip()

  def readTextIfPresent(self, path):
    return self.readText(path) if os.path.exists(path) else None

  def isRunnerAlive(self, pid, name):
    return self.runnerAlive


class ScriptTests(unittest.TestCase):
  def setUp(self):
    self.bash = gitBashPath()
    self.home = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, self.home)
    self.environment = {**os.environ, "HOME": pathlib.Path(self.home).as_posix()}


class JobScriptTests(ScriptTests):
  def setUp(self):
    super().setUp()
    self.directory = os.path.join(self.home, "job")
    os.mkdir(self.directory)

  def runJob(self, entries):
    for entry, text in enumerate(entries, 1):
      pathlib.Path(self.directory, f"{entry}.sh").write_bytes(text.encode("utf-8"))
    pathlib.Path(self.directory, "entries.sh").write_bytes(entriesScript(len(entries)).encode("utf-8"))
    pathlib.Path(self.directory, "runner.sh").write_bytes(runnerScript("bash", len(entries)).encode("utf-8"))
    subprocess.run([self.bash, "runner.sh", pathlib.Path(self.directory).as_posix(), "0022"], cwd=self.directory,
      env=self.environment, timeout=60)
    return readJob(LocalFiles(), self.directory, jobName, 4096)

  def outputs(self, result):
    return [(step["exitCode"], step["stdout"], step["stderr"]) for step in result["steps"]]

  def testStateCarriesFromEntryToEntry(self):
    result = self.runJob(["mkdir work && cd work\ngreeting=hello",
      "sayIt() { echo \"$greeting from $(basename \"$PWD\")\"; }", "sayIt"])
    self.assertEqual((result["state"], result["entries"]), ("completed", 3))
    self.assertEqual(self.outputs(result), [(0, "", ""), (0, "", ""), (0, "hello from work\n", "")])
    self.assertNotIn("skipped", result)

  def testJobStopsAfterTheFirstFailingEntry(self):
    result = self.runJob(["echo first", "echo oops >&2; exit 3", "echo never"])
    self.assertEqual((result["state"], result["skipped"]), ("failed", 1))
    self.assertEqual(self.outputs(result), [(0, "first\n", ""), (3, "", "oops\n")])

  def testEntryStatusIsItsLastCommand(self):
    result = self.runJob(["false\necho still here", "set -e\nfalse\necho not reached"])
    self.assertEqual(self.outputs(result), [(0, "still here\n", ""), (1, "", "")])

  def testSetEInOneEntryCarriesIntoTheNext(self):
    result = self.runJob(["set -e", "false\necho not reached"])
    self.assertEqual(self.outputs(result), [(0, "", ""), (1, "", "")])

  def testExitZeroInsideAnEntryEndsTheJobAsCompletedWithSkips(self):
    result = self.runJob(["exit 0", "echo never"])
    self.assertEqual((result["state"], result["skipped"], self.outputs(result)), ("completed", 1, [(0, "", "")]))

  def testEntrysOwnExitTrapDoesNotStopTheJobBeingRecorded(self):
    result = self.runJob(["trap 'echo cleaned' EXIT; echo work", "echo second"])
    self.assertEqual((result["state"], self.outputs(result)), ("completed", [(0, "work\n", ""), (0, "second\n", "")]))

  def testExecInAnEntryRecordsTheReplacingCommandsStatus(self):
    result = self.runJob(["echo before; exec sh -c 'exit 7'", "echo never"])
    self.assertEqual((result["state"], result["skipped"], self.outputs(result)), ("failed", 1, [(7, "before\n", "")]))

  def testEntriesRunWithTheCallersUmaskAndNoPositionalParameters(self):
    result = self.runJob(["umask; echo $#"])
    self.assertEqual(self.outputs(result), [(0, "0022\n0\n", "")])

  def testEntriesStartInHomeWithStdinClosed(self):
    result = self.runJob(['[ "$PWD" = "$(cd "$HOME" && pwd)" ] && echo in home\ncat'])
    self.assertEqual(self.outputs(result), [(0, "in home\n", "")])

  def testUnfinishedJobIsRunningWhileItsSupervisorLivesAndLostOtherwise(self):
    for name, content in (("1.sh", "sleep 100\n"), ("2.sh", "echo next\n"), ("1.stdout", ""), ("pid", "4242\n"),
        ("started", "2026-10-03T12:00:00Z\n")):
      pathlib.Path(self.directory, name).write_text(content)
    lost = readJob(LocalFiles(runnerAlive=False), self.directory, jobName, 4096)
    self.assertEqual((lost["state"], lost["skipped"], self.outputs(lost)), ("lost", 1, [(None, "", "")]))
    running = readJob(LocalFiles(runnerAlive=True), self.directory, jobName, 4096)
    self.assertEqual((running["state"], "skipped" in running), ("running", False))

  def testJobFolderWithoutAPidIsLostRatherThanAnError(self):
    pathlib.Path(self.directory, "1.sh").write_text("true\n")
    self.assertEqual(readJob(LocalFiles(), self.directory, jobName, None)["state"], "lost")


class RunnerIdentityTests(ScriptTests):
  def identify(self, background):
    check = runnerIsJobCheck("facetPid", jobName)
    script = (f"{background} > /dev/null 2>&1 & facetPid=$!; sleep 1; "
      f"if ! {check}; then echo refused; else echo matched; fi; kill $facetPid")
    return subprocess.run([self.bash, "-c", script], capture_output=True, text=True, timeout=60).stdout.strip()

  def testProcessWithoutTheJobNameIsRefusedEvenUnderNegation(self):
    self.assertEqual(self.identify("sleep 30"), "refused")

  def testTheJobsOwnSupervisorIsRecognized(self):
    self.assertEqual(self.identify(f"bash -c 'sleep 30; true' {jobName}"), "matched")


class LauncherTests(ScriptTests):
  def setUp(self):
    super().setUp()
    stubs = os.path.join(self.home, "stubs")
    os.mkdir(stubs)
    pathlib.Path(stubs, "setsid").write_text("#!/bin/sh\necho setsid stub refuses >&2\nexit 1\n", newline="\n")
    self.environment["PATH"] = pathlib.Path(stubs).as_posix() + ":/usr/bin"
    self.jobs = os.path.join(self.home, ".facet", "jobs")

  def launch(self, entries):
    return subprocess.run([self.bash, "-s"], input=launcherScript(jobName, "bash", entries).encode("utf-8"),
      capture_output=True, env=self.environment, timeout=60)

  def testEveryEntryThatDoesNotParseIsReportedAndNothingIsLeft(self):
    completed = self.launch(["touch ran", "if true; then echo", "echo fine", "case x in"])
    reported = [line.split(":")[0] for line in completed.stdout.decode("utf-8").splitlines() if line.startswith("entry ")]
    self.assertEqual((completed.returncode, reported, os.listdir(self.jobs)),
      (syntaxExitCode, ["entry 2", "entry 4"], []))

  def testExtglobEntryPassesTheParseCheckAndAFailedStartLeavesNothing(self):
    completed = self.launch(["shopt -s extglob\nls -d !(nothing)"])
    self.assertEqual((completed.returncode, completed.stdout, os.listdir(self.jobs)), (startFailedExitCode, b"", []))
    self.assertIn(b"setsid stub refuses", completed.stderr)

  def testPruneRemovesOldFinishedAndOldLostJobsOnly(self):
    old = time.time() - 8 * 24 * 3600
    for name, files in (("20260901T000000Z-000001", {"finished": "x"}), ("20260901T000000Z-000002", {}),
        ("20261002T000000Z-000003", {"finished": "x"})):
      folder = os.path.join(self.jobs, name)
      os.makedirs(folder)
      for fileName, content in files.items():
        pathlib.Path(folder, fileName).write_text(content)
        if name.startswith("20260901"):
          os.utime(os.path.join(folder, fileName), (old, old))
      if name.startswith("20260901"):
        os.utime(folder, (old, old))
    self.launch(["true"])
    self.assertEqual(sorted(os.listdir(self.jobs)), ["20261002T000000Z-000003"])


if __name__ == "__main__":
  unittest.main()
