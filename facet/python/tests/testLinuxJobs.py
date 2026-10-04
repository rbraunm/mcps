"""Runs the real runner and launcher scripts with Git for Windows' bash; only the SFTP file access is replaced."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from facetClient.linuxJobs import launcherScript, readJob, runnerScript, syntaxExitCode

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

  def isRunnerAlive(self, pid, name):
    return self.runnerAlive


class JobScriptTests(unittest.TestCase):
  def setUp(self):
    self.bash = gitBashPath()
    self.home = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, self.home)
    self.directory = os.path.join(self.home, "job")
    os.mkdir(self.directory)

  def runJob(self, entries):
    for entry, text in enumerate(entries, 1):
      pathlib.Path(self.directory, f"{entry}.sh").write_bytes(text.encode("utf-8"))
    pathlib.Path(self.directory, "runner.sh").write_bytes(runnerScript(len(entries)).encode("utf-8"))
    completed = subprocess.run([self.bash, "runner.sh", pathlib.Path(self.directory).as_posix()], cwd=self.directory,
      env={**os.environ, "HOME": pathlib.Path(self.home).as_posix()}, timeout=60)
    result = readJob(LocalFiles(), self.directory, jobName, 4096)
    self.assertEqual(completed.returncode, result["steps"][-1]["exitCode"])
    return result

  def outputs(self, result):
    return [(step["exitCode"], step["stdout"], step["stderr"]) for step in result["steps"]]

  def testStateCarriesFromEntryToEntry(self):
    result = self.runJob(["mkdir work && cd work\ngreeting=hello", "sayIt() { echo \"$greeting from $(basename \"$PWD\")\"; }",
      "sayIt"])
    self.assertEqual(result["state"], "completed")
    self.assertEqual(self.outputs(result), [(0, "", ""), (0, "", ""), (0, "hello from work\n", "")])
    self.assertNotIn("skipped", result)

  def testJobStopsAfterTheFirstFailingEntry(self):
    result = self.runJob(["echo first", "echo oops >&2; exit 3", "echo never"])
    self.assertEqual(result["state"], "failed")
    self.assertEqual(self.outputs(result), [(0, "first\n", ""), (3, "", "oops\n")])
    self.assertEqual(result["skipped"], 1)

  def testEntryStatusIsItsLastCommand(self):
    result = self.runJob(["false\necho still here", "set -e\nfalse\necho not reached"])
    self.assertEqual(self.outputs(result), [(0, "still here\n", ""), (1, "", "")])

  def testExitZeroInsideAnEntryEndsTheJobAsCompletedWithSkips(self):
    result = self.runJob(["exit 0", "echo never"])
    self.assertEqual((result["state"], result["skipped"]), ("completed", 1))

  def testEntriesStartInHomeWithStdinClosed(self):
    result = self.runJob(['[ "$PWD" = "$(cd "$HOME" && pwd)" ] && echo in home\ncat'])
    self.assertEqual(self.outputs(result), [(0, "in home\n", "")])

  def testJobWithoutFinishOrLiveRunnerIsLost(self):
    for name, content in (("1.sh", "sleep 100\n"), ("2.sh", "echo next\n"), ("1.stdout", ""), ("1.stderr", ""),
        ("pid", "4242\n"), ("started", "2026-10-03T12:00:00Z\n")):
      pathlib.Path(self.directory, name).write_text(content)
    result = readJob(LocalFiles(runnerAlive=False), self.directory, jobName, 4096)
    self.assertEqual((result["state"], result["skipped"], self.outputs(result)), ("lost", 1, [(None, "", "")]))
    running = readJob(LocalFiles(runnerAlive=True), self.directory, jobName, 4096)
    self.assertEqual((running["state"], "skipped" in running), ("running", False))

  def testLauncherRejectsEveryEntryThatDoesNotParseBeforeRunningAny(self):
    script = launcherScript(jobName, "bash", ["touch ran", "if true; then echo", "echo fine", "case x in"])
    completed = subprocess.run([self.bash, "-s"], input=script.encode("utf-8"), capture_output=True,
      env={**os.environ, "HOME": pathlib.Path(self.home).as_posix()}, timeout=60)
    self.assertEqual(completed.returncode, syntaxExitCode)
    reported = [line.split(":")[0] for line in completed.stdout.decode("utf-8").splitlines() if line.startswith("entry ")]
    self.assertEqual(reported, ["entry 2", "entry 4"])
    self.assertEqual(os.listdir(os.path.join(self.home, ".facet", "jobs")), [])


if __name__ == "__main__":
  unittest.main()
