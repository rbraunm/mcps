"""ComfyProcess with real child processes, a real Job Object, and real port choice: the child is a stub main.py in a fake
portable tree whose interpreter is Python's own venv launcher, serving recorded 0.38 payloads. Nothing in ComfyProcess
is replaced."""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import anyio

import comfyFixtures
from comfyuiClient import comfyAPI, comfyProcess, toolingLayout, toolingLog, toolingStatus, windowsProcesses, \
  workflowGraphs
from comfyuiClient.comfyProcess import ComfyUIError, LaunchSettings

settings = LaunchSettings("0.38.0", ("--force-fp16",))
startingMessage = (0, None, "starting ComfyUI 0.38.0")
stubOpening = "[INFO] stub starting\n100%|##########| 10/10 [00:02<00:00,  4.51it/s]"
unknownPromptID = "00000000-0000-4000-8000-000000000000"
ownerScript = """
import sys
from pathlib import Path
from comfyuiClient import comfyProcess, toolingLayout, workflowGraphs
layout = toolingLayout.ToolingLayout(comfyuiRoot=Path(sys.argv[1]), stateRoot=Path(sys.argv[2]))
process = comfyProcess.ComfyProcess(layout, Path(sys.argv[3]), workflowGraphs.requiredNodeClasses(), 240)
process.ensureRunning("ownerScript", comfyProcess.LaunchSettings("0.38.0", ()), lambda *report: None)
print(process.process.pid, flush=True)
sys.stdin.read()
"""


def touch(path):
  state = path.stat()
  os.utime(path, ns=(state.st_atime_ns, state.st_mtime_ns + 2_000_000_000))


def isProcessRunning(processID):
  return processID in {entry[0] for entry in windowsProcesses.listProcesses()}


class ComfyProcessTests(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    comfyFixtures.requireNoComfyUIRunning()

  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
    self.layout = toolingLayout.ToolingLayout(comfyuiRoot=self.folder / "ComfyUI", stateRoot=self.folder / "state")
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    (self.layout.comfyuiFolder / "custom_nodes").mkdir()
    self.repositoryFolder = self.folder / "repository"
    nodesFolder = self.repositoryFolder / "customNodes" / "comfyuiMcpNodes"
    nodesFolder.mkdir(parents=True)
    shutil.copyfile(toolingLayout.repositoryFolder / "customNodes" / "comfyuiMcpNodes" / "__init__.py",
      nodesFolder / "__init__.py")
    shutil.copyfile(toolingLayout.repositoryFolder / "comfyPaths.yaml", self.repositoryFolder / "comfyPaths.yaml")
    loggerNames = (None, "comfyuiProcess", "runWorkflow")
    previousHandlers = {name: logging.getLogger(name).handlers[:] for name in loggerNames}
    toolingLog.configureLogging(self.layout.logFolder)
    self.addCleanup(self.restoreLogs, previousHandlers)
    self.progress = []
    self.process = self.comfyProcess(240)

  def restoreLogs(self, previousHandlers):
    for name, handlers in previousHandlers.items():
      for handler in logging.getLogger(name).handlers:
        handler.close()
      logging.getLogger(name).handlers = handlers

  def comfyProcess(self, readyDeadlineSeconds):
    process = comfyProcess.ComfyProcess(self.layout, self.repositoryFolder, workflowGraphs.requiredNodeClasses(),
      readyDeadlineSeconds)
    self.addCleanup(process.stop)
    return process

  def setMode(self, mode):
    comfyFixtures.installStubComfyUI(self.layout, mode, {})

  def launches(self):
    return comfyFixtures.stubLaunches(self.layout)

  def reportProgress(self, *report):
    self.progress.append(report)

  def ensureRunning(self, launchSettings=settings, toolName="describeNodes"):
    self.process.ensureRunning(toolName, launchSettings, self.reportProgress)

  def logLines(self):
    return (self.layout.logFolder / "comfyui.log").read_text(encoding="utf-8").splitlines()

  def testLaunchUsesThePortableInterpreterAndOnlyThisServersCustomNodes(self):
    self.setMode("ready")
    self.ensureRunning()
    [launch] = self.launches()
    port = int(launch["argv"][launch["argv"].index("--port") + 1])
    self.assertEqual(launch, {"executable": str(self.layout.pythonPath), "argv": [str(self.layout.mainPath), "--listen",
      "127.0.0.1", "--port", str(port),
      "--extra-model-paths-config", str(self.repositoryFolder / "comfyPaths.yaml"), "--disable-all-custom-nodes",
      "--whitelist-custom-nodes", "comfyuiMcpNodes", "--disable-api-nodes", "--force-fp16"], "utf8Mode": 1,
      "noUserSite": 1, "cwd": str(self.layout.comfyuiRoot)})
    status = self.process.status()
    self.assertEqual((self.progress, status["state"], status["url"], status["launchFlags"], status["customNodesCurrent"],
      isProcessRunning(status["pid"])), ([startingMessage], "running", f"http://127.0.0.1:{port}", ["--force-fp16"], True,
      True))

  def testAChildThatExitsAtOnceIsReportedWithItsExitCodeAndLastOutput(self):
    self.setMode("exitAtOnce")
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning()
    self.assertEqual(str(raised.exception), f"ComfyUI did not start (exit code 3). Last output:\n{stubOpening}\n"
      "fatal: something broke")
    self.assertEqual(self.process.status(), {"state": "notStarted"})

  def testAPortTakenBeforeComfyUIBindsItIsRetriedOnAnotherPort(self):
    self.setMode("portInUseOnce")
    self.ensureRunning()
    ports = [launch["argv"][launch["argv"].index("--port") + 1] for launch in self.launches()]
    warnings = [line.split(" ", 3)[3] for line in self.logLines() if " WARNING " in line]
    self.assertEqual((len(ports), ports[0] != ports[1], self.process.status()["state"]), (2, True, "running"))
    self.assertEqual(warnings, [f"comfyuiClient.comfyProcess ComfyUI port {ports[0]} was taken before ComfyUI bound it "
      "(attempt 1 of 3); trying another port"])

  def testAPortTakenOnEveryAttemptFailsAfterThreeLaunches(self):
    self.setMode("portInUseAlways")
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning()
    launchPorts = [launch["argv"][launch["argv"].index("--port") + 1] for launch in self.launches()]
    self.assertEqual(str(raised.exception), f"ComfyUI did not start (exit code 1). Last output:\n{stubOpening}\nPort "
      f"{launchPorts[-1]} is already in use on address 127.0.0.1. Please close the other application or use a different "
      "port with --port.")
    self.assertEqual(len(launchPorts), 3)

  def testAChildThatNeverAnswersIsKilledAtTheDeadline(self):
    self.setMode("neverReady")
    self.process = self.comfyProcess(2)
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning()
    self.assertEqual(str(raised.exception), f"ComfyUI did not answer within 2 s, so it was stopped. Last output:\n"
      f"{stubOpening}\nstub waiting")
    self.assertEqual([entry for entry in windowsProcesses.findComfyUIProcesses()
      if entry[1].startswith(str(self.folder))], [])

  def testAnErrorAnswerWhileStartingStopsTheChildAndReportsItWithTheLastOutput(self):
    self.setMode("objectInformationFails")
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning()
    port = self.launches()[0]["argv"][4]
    reason = ('ComfyUI failed while starting (ComfyUI answered GET /object_info with HTTP 500: {"error": "stub '
      'object_info failure"}); it was stopped')
    lastOutput = f"{stubOpening}\nTo see the GUI go to: http://127.0.0.1:{port}"
    self.assertEqual(str(raised.exception), f"{reason}. Last output:\n{lastOutput}")
    self.assertEqual((self.process.status(), [entry for entry in windowsProcesses.findComfyUIProcesses()
      if entry[1].startswith(str(self.folder))]), ({"state": "notStarted"}, []))
    self.assertEqual([line.split(" ", 3)[3] for line in self.logLines() if " ERROR " in line],
      [f"comfyuiClient.comfyProcess {reason}; last output:"])

  def assertRefusedAndStopped(self, mode, reason):
    self.setMode(mode)
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning()
    port = self.launches()[0]["argv"][4]
    self.assertEqual(str(raised.exception), f"{reason}; ComfyUI was stopped. Last output:\n{stubOpening}\nTo see the GUI "
      f"go to: http://127.0.0.1:{port}")
    self.assertEqual((self.process.status(), [entry for entry in windowsProcesses.findComfyUIProcesses()
      if entry[1].startswith(str(self.folder))]), ({"state": "notStarted"}, []))

  def testAMissingNodeClassStopsTheChild(self):
    self.assertRefusedAndStopped("missingNode", "ComfyUI lacks the node classes ['SeamlessTilingVAE']")

  def testANodeClassFromAnotherCustomNodeStopsTheChild(self):
    self.assertRefusedAndStopped("foreignNode", "SeamlessTilingModel comes from custom_nodes.seamlessTiling, not "
      "custom_nodes.comfyuiMcpNodes")

  def testAnotherComfyUIVersionStopsTheChild(self):
    self.assertRefusedAndStopped("otherVersion", "ComfyUI reports version 0.37.0, pinned 0.38.0")

  def testAComfyUIWithoutCUDAStopsTheChild(self):
    self.assertRefusedAndStopped("cpuDevice", "ComfyUI runs on cpu (cpu), not a CUDA GPU")

  def testAChildThatDiesDuringACallIsReportedAndTheNextCallStartsAFreshOne(self):
    self.setMode("dieMidJob")
    self.ensureRunning()
    firstProcessID = self.process.status()["pid"]
    with self.assertRaises(comfyAPI.ConnectionLost) as dropped:
      self.process.client.getJob(unknownPromptID)
    with self.assertRaises(ComfyUIError) as raised:
      self.process.connectionLost("runWorkflow", dropped.exception)
    port = self.launches()[0]["argv"][4]
    lastOutput = [*stubOpening.split("\n"), f"To see the GUI go to: http://127.0.0.1:{port}", "stub dying"]
    self.assertEqual(str(raised.exception), "ComfyUI exited with code 5 during runWorkflow; the next call starts a fresh "
      "one. Last output:\n" + "\n".join(lastOutput))
    self.assertEqual(self.process.status(), {"state": "crashed", "lastCrash": {"exitCode": 5, "during": "runWorkflow",
      "lastOutput": lastOutput}})
    self.assertEqual([line.split(" ", 3)[3] for line in self.logLines() if " ERROR " in line][0],
      f"comfyuiClient.comfyProcess {dropped.exception} during runWorkflow")
    self.ensureRunning()
    self.assertEqual((self.process.status()["state"], self.process.status()["pid"] != firstProcessID), ("running", True))

  def testADroppedRequestToAChildThatStillRunsIsReportedAndLeavesItRunning(self):
    self.setMode("dropJobRequests")
    self.ensureRunning()
    processID = self.process.status()["pid"]
    with self.assertRaises(comfyAPI.ConnectionLost) as dropped:
      self.process.client.getJob(unknownPromptID)
    with self.assertRaises(ComfyUIError) as raised:
      self.process.connectionLost("runWorkflow", dropped.exception)
    self.assertEqual(str(raised.exception), f"{dropped.exception} during runWorkflow; ComfyUI (pid {processID}) still "
      "runs and was left running")
    status = self.process.status()
    self.assertEqual((status["state"], status["pid"], isProcessRunning(processID)), ("running", processID, True))

  def testAChildKilledBetweenCallsIsReportedByTheNextCallAndTheCallAfterStartsAFreshOne(self):
    self.setMode("ready")
    self.ensureRunning()
    processID = self.process.status()["pid"]
    subprocess.run(["taskkill", "/F", "/PID", str(processID)], capture_output=True, check=True)
    time.sleep(1)
    self.assertEqual(self.process.status(), {"state": "exited", "pid": processID, "exitCode": 1})
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning(toolName="runWorkflow")
    port = self.launches()[0]["argv"][4]
    lastOutput = [*stubOpening.split("\n"), f"To see the GUI go to: http://127.0.0.1:{port}"]
    self.assertEqual(str(raised.exception), "ComfyUI exited with code 1 during runWorkflow; the next call starts a fresh "
      "one. Last output:\n" + "\n".join(lastOutput))
    self.assertEqual(self.process.status(), {"state": "crashed", "lastCrash": {"exitCode": 1, "during": "runWorkflow",
      "lastOutput": lastOutput}})
    self.ensureRunning()
    status = self.process.status()
    self.assertEqual((status["state"], status["pid"] != processID, len(self.launches())), ("running", True, 2))

  def testChangedCustomNodeCodeRestartsComfyUIAndSaysSo(self):
    self.setMode("ready")
    self.ensureRunning()
    firstProcessID = self.process.status()["pid"]
    touch(self.repositoryFolder / "customNodes" / "comfyuiMcpNodes" / "__init__.py")
    currentBefore = self.process.status()["customNodesCurrent"]
    self.ensureRunning()
    status = self.process.status()
    self.assertEqual((currentBefore, self.progress, status["customNodesCurrent"], status["pid"] != firstProcessID,
      isProcessRunning(firstProcessID)), (False, [startingMessage, (0, None, "restarting ComfyUI: custom node code changed")],
      True, True, False))

  def testChangedLaunchFlagsRestartComfyUIAndSaysSo(self):
    self.setMode("ready")
    self.ensureRunning(LaunchSettings("0.38.0", ()))
    self.ensureRunning()
    self.assertEqual((self.progress, [launch["argv"][11:] for launch in self.launches()]),
      ([startingMessage, (0, None, "restarting ComfyUI: launch settings changed")], [[], ["--force-fp16"]]))

  def testUnchangedSettingsKeepTheRunningComfyUI(self):
    self.setMode("ready")
    self.ensureRunning()
    self.ensureRunning()
    self.assertEqual((self.progress, len(self.launches())), ([startingMessage], 1))

  def testAnotherRunningComfyUIIsRefused(self):
    self.setMode("ready")
    other = subprocess.Popen([str(self.layout.pythonPath), "-c", "import time; time.sleep(120)"],
      creationflags=subprocess.CREATE_NO_WINDOW)
    self.addCleanup(other.wait)
    self.addCleanup(other.kill)
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning()
    self.assertEqual(str(raised.exception), f"a ComfyUI is already running (pid {other.pid}, {self.layout.pythonPath}); "
      "it holds GPU memory; close it first")

  def testAVersionProbeInFlightIsNotTakenForAnotherComfyUI(self):
    self.setMode("ready")
    versionPath = self.layout.comfyuiFolder / "comfyui_version.py"
    versionPath.write_text("import time\ntime.sleep(3)\n" + versionPath.read_text(encoding="ascii"), encoding="ascii")
    probed = []
    probe = threading.Thread(target=lambda: probed.append(toolingStatus.probeComfyUIVersion(self.layout)))
    probe.start()
    self.addCleanup(probe.join)
    deadline = time.monotonic() + 30
    while not [entry for entry in windowsProcesses.findComfyUIProcesses() if entry[1] == str(self.layout.pythonPath)]:
      if time.monotonic() > deadline:
        self.fail("the version probe never started")
      time.sleep(0.05)
    self.ensureRunning()
    probe.join()
    self.assertEqual((probed, self.process.status()["state"]), ([("0.38.0", None)], "running"))

  def testAChildDiesWithAServerThatIsKilledWithoutStoppingIt(self):
    self.setMode("ready")
    owner = subprocess.Popen([sys.executable, "-c", ownerScript, str(self.layout.comfyuiRoot), str(self.layout.stateRoot),
      str(self.repositoryFolder)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="ascii",
      creationflags=subprocess.CREATE_NO_WINDOW)
    self.addCleanup(owner.wait)
    self.addCleanup(owner.stdin.close)
    self.addCleanup(owner.stdout.close)
    childID = int(owner.stdout.readline())
    self.addCleanup(subprocess.run, ["taskkill", "/F", "/T", "/PID", str(childID)], capture_output=True)
    runningBefore = isProcessRunning(childID)
    subprocess.run(["taskkill", "/F", "/PID", str(owner.pid)], capture_output=True, check=True)
    deadline = time.monotonic() + 10
    while isProcessRunning(childID) and time.monotonic() < deadline:
      time.sleep(0.1)
    self.assertEqual((runningBefore, isProcessRunning(childID)), (True, False))

  def testACustomNodeFolderOfTheSameNameInTheRootIsRefused(self):
    self.setMode("ready")
    shadowingFolder = self.layout.comfyuiFolder / "custom_nodes" / "comfyuiMcpNodes"
    shadowingFolder.mkdir()
    with self.assertRaises(ComfyUIError) as raised:
      self.ensureRunning()
    self.assertEqual(str(raised.exception), f"{shadowingFolder} would load alongside this server's "
      f"{self.repositoryFolder / 'customNodes' / 'comfyuiMcpNodes'}; rename or remove it")

  def testStopKillsTheChildAndReportsIt(self):
    self.setMode("ready")
    self.ensureRunning()
    processID = self.process.status()["pid"]
    stopped = self.process.stop()
    self.assertEqual((stopped["state"], stopped["pid"], stopped["exitCode"], self.process.status(),
      isProcessRunning(processID), self.process.stop()), ("stopped", processID, 1, {"state": "notStarted"}, False,
      {"state": "notStarted"}))

  def testTheIdleWatcherStopsComfyUIIdleSecondsAfterTheLastCall(self):
    self.setMode("ready")
    self.ensureRunning()
    processID = self.process.status()["pid"]

    async def watch():
      lock = anyio.Lock()
      started = time.monotonic()
      async with anyio.create_task_group() as group:
        group.start_soon(comfyProcess.stopWhenIdle, self.process, lock, 2)
        await anyio.sleep(1)
        self.process.markUsed()
        while self.process.isRunning():
          await anyio.sleep(0.1)
        stoppedAfter = time.monotonic() - started
        group.cancel_scope.cancel()
      return stoppedAfter

    stoppedAfter = anyio.run(watch)
    idleLines = [line.split(" ", 3)[3] for line in self.logLines() if "idle" in line]
    self.assertEqual((3 <= stoppedAfter < 4, isProcessRunning(processID), len(idleLines),
      idleLines[0].startswith("comfyuiClient.comfyProcess stopped ComfyUI after 2 s idle: {'state': 'stopped', 'pid': "
      f"{processID}, 'exitCode': 1")), (True, False, 1, True))


if __name__ == "__main__":
  unittest.main()
