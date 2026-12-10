import collections
import dataclasses
import datetime
import logging
import re
import socket
import subprocess
import threading
import time

import anyio
import anyio.to_thread

from comfyuiClient import comfyAPI, toolingStatus, windowsProcesses

log = logging.getLogger(__name__)
processLog = logging.getLogger("comfyuiProcess")
mcpNodesName = "comfyuiMcpNodes"
mcpNodesModule = f"custom_nodes.{mcpNodesName}"
listenAddress = "127.0.0.1"
# A cold first start of 0.38.0 on this workstation took about 55 s.
readyDeadlineSeconds = 240
readyPollSeconds = 0.5
readyRequestTimeoutSeconds = 5
exitWaitSeconds = 30
crashExitWaitSeconds = 10
readerJoinSeconds = 10
outputTailLines = 40
portAttempts = 3
portInUseMarker = "is already in use"
progressFramePattern = re.compile(r"\s*\d+%\|")
finishedFramePattern = re.compile(r"\s*100%\|")
terminalColorPattern = re.compile(r"\x1b\[[0-9;]*m")


class ComfyUIError(RuntimeError):
  pass


class ComfyUIRefused(ComfyUIError):
  """A start refused for a reason no launch flag changes: another ComfyUI, a shadowing folder, or failed readiness."""


@dataclasses.dataclass(frozen=True)
class LaunchSettings:
  comfyuiVersion: str
  launchFlags: tuple


def choosePort():
  # ComfyUI never announces a port it was given as 0, so the free port is picked here and passed in.
  with socket.socket() as probe:
    probe.bind((listenAddress, 0))
    return probe.getsockname()[1]


class ComfyProcess:
  """The ComfyUI child this server owns: one at a time, on 127.0.0.1, inside a kill-on-close Job Object."""

  def __init__(self, layout, repositoryFolder, requiredNodeClasses, readyDeadlineSeconds):
    self.layout = layout
    self.repositoryFolder = repositoryFolder
    self.requiredNodeClasses = tuple(sorted(requiredNodeClasses))
    self.readyDeadlineSeconds = readyDeadlineSeconds
    self.stateLock = threading.Lock()
    self.process = None
    self.job = None
    self.readerThread = None
    self.client = None
    self.launchSettings = None
    self.customNodesFingerprint = None
    self.startedUTC = None
    self.startedMonotonic = None
    self.lastUsedMonotonic = None
    self.lastCrash = None
    self.outputTail = collections.deque(maxlen=outputTailLines)

  @property
  def customNodesFolder(self):
    return self.repositoryFolder / "customNodes"

  @property
  def comfyPathsPath(self):
    return self.repositoryFolder / "comfyPaths.yaml"

  def currentCustomNodesFingerprint(self):
    return {path.relative_to(self.customNodesFolder).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns)
      for path in sorted(self.customNodesFolder.rglob("*.py"))}

  def launchCommand(self, port, launchFlags):
    # Custom nodes load only from the repository's comfyuiMcpNodes, whatever else the owner keeps in custom_nodes.
    return [str(self.layout.pythonPath), "-X", "utf8", "-s", str(self.layout.mainPath), "--listen", listenAddress,
      "--port", str(port), "--extra-model-paths-config", str(self.comfyPathsPath), "--disable-all-custom-nodes",
      "--whitelist-custom-nodes", mcpNodesName, "--disable-api-nodes", *launchFlags]

  def tailText(self):
    return "\n".join(self.outputTail)

  def readOutput(self, process):
    for line in process.stdout:
      line = terminalColorPattern.sub("", line).rstrip()
      if not line or (progressFramePattern.match(line) and not finishedFramePattern.match(line)):
        continue
      processLog.info(line)
      self.outputTail.append(line)

  def isRunning(self):
    process = self.process
    return process is not None and process.poll() is None

  def launch(self, port, launchSettings):
    command = self.launchCommand(port, launchSettings.launchFlags)
    log.info("starting ComfyUI: %s", subprocess.list2cmdline(command))
    job = windowsProcesses.KillOnCloseJob()
    self.outputTail.clear()
    fingerprint = self.currentCustomNodesFingerprint()
    try:
      process = subprocess.Popen(command, cwd=self.layout.comfyuiRoot, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
    except BaseException:
      job.close()
      raise
    try:
      job.assign(process.pid)
    except BaseException:
      process.kill()
      process.wait(exitWaitSeconds)
      job.close()
      raise
    readerThread = threading.Thread(target=self.readOutput, args=(process,), daemon=True)
    readerThread.start()
    with self.stateLock:
      self.process = process
      self.job = job
      self.readerThread = readerThread
      self.client = comfyAPI.ComfyClient(f"http://{listenAddress}:{port}")
      self.launchSettings = launchSettings
      self.customNodesFingerprint = fingerprint
      self.startedUTC = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
      self.startedMonotonic = time.monotonic()
      self.lastUsedMonotonic = self.startedMonotonic

  def discardProcess(self):
    """Forget a child that has exited, once its output is read to the end."""
    self.readerThread.join(readerJoinSeconds)
    self.process.stdout.close()
    with self.stateLock:
      self.job.close()
      self.process = None
      self.job = None
      self.readerThread = None
      self.client = None
      self.launchSettings = None
      self.customNodesFingerprint = None
      self.startedUTC = None
      self.startedMonotonic = None

  def killProcess(self):
    """Kill the child and wait for it to exit; its exit code."""
    self.process.kill()
    try:
      return self.process.wait(exitWaitSeconds)
    except subprocess.TimeoutExpired as error:
      raise ComfyUIError(f"ComfyUI (pid {self.process.pid}) did not exit within {exitWaitSeconds} s of being killed") \
        from error

  def killAndDiscard(self):
    self.killProcess()
    self.discardProcess()

  def waitUntilAnswering(self):
    """None once ComfyUI answers, or the exit code of a child that exits first."""
    deadline = time.monotonic() + self.readyDeadlineSeconds
    while True:
      exitCode = self.process.poll()
      if exitCode is not None:
        return exitCode
      try:
        self.client.systemStatistics(readyRequestTimeoutSeconds)
        return None
      except comfyAPI.ConnectionLost:
        pass
      if time.monotonic() > deadline:
        self.killAndDiscard()
        raise ComfyUIError(f"ComfyUI did not answer within {self.readyDeadlineSeconds} s, so it was stopped. Last "
          f"output:\n{self.tailText()}")
      time.sleep(readyPollSeconds)

  def readinessProblem(self, launchSettings):
    systemStatistics = self.client.systemStatistics()
    reportedVersion = systemStatistics["system"]["comfyui_version"]
    if reportedVersion != launchSettings.comfyuiVersion:
      return f"ComfyUI reports version {reportedVersion}, pinned {launchSettings.comfyuiVersion}"
    device = systemStatistics["devices"][0]
    if device["type"] != "cuda":
      return f"ComfyUI runs on {device['name']} ({device['type']}), not a CUDA GPU"
    # ComfyUI only logs a custom node that fails to import; a missing class makes that failure loud.
    objectInformation = self.client.objectInformation()
    missingClasses = [name for name in self.requiredNodeClasses if name not in objectInformation]
    if missingClasses:
      return f"ComfyUI lacks the node classes {missingClasses}"
    foreignClasses = [f"{name} comes from {objectInformation[name]['python_module']}"
      for name in self.requiredNodeClasses if objectInformation[name]["python_module"].startswith("custom_nodes.")
      and objectInformation[name]["python_module"] != mcpNodesModule]
    if foreignClasses:
      return f"{'; '.join(foreignClasses)}, not {mcpNodesModule}"
    return None

  def refuseOtherComfyUI(self):
    # The version probe runs the same interpreter; its lock keeps a probe in flight from being taken for a ComfyUI.
    with toolingStatus.versionProbeLock:
      running = windowsProcesses.findComfyUIProcesses()
    if running:
      processID, imagePath = running[0]
      raise ComfyUIRefused(f"a ComfyUI is already running (pid {processID}, {imagePath}); it holds GPU memory; close "
        "it first")
    # The whitelist matches custom node folders by name, so a folder of this name there would load as well.
    shadowingFolder = self.layout.comfyuiFolder / "custom_nodes" / mcpNodesName
    if shadowingFolder.exists():
      raise ComfyUIRefused(f"{shadowingFolder} would load alongside this server's {self.customNodesFolder / mcpNodesName}; "
        "rename or remove it")

  def failStart(self, error):
    """Stop or forget a starting child whose answer was an error, and report the error with the child's last output."""
    exitCode = self.process.poll()
    if exitCode is None:
      self.killAndDiscard()
      outcome = "it was stopped"
    else:
      self.discardProcess()
      outcome = f"it exited with code {exitCode}"
    log.error("ComfyUI failed while starting (%s); %s; last output:\n%s", error, outcome, self.tailText())
    raise ComfyUIError(f"ComfyUI failed while starting ({error}); {outcome}. Last output:\n{self.tailText()}") \
      from error

  def startProcess(self, launchSettings):
    self.refuseOtherComfyUI()
    for attempt in range(1, portAttempts + 1):
      port = choosePort()
      self.launch(port, launchSettings)
      try:
        exitCode = self.waitUntilAnswering()
      except comfyAPI.ComfyAPIError as error:
        self.failStart(error)
      if exitCode is None:
        break
      self.discardProcess()
      tail = self.tailText()
      # Another process can take the port between choosing it and ComfyUI binding it.
      if exitCode == 1 and portInUseMarker in tail and attempt < portAttempts:
        log.warning("ComfyUI port %s was taken before ComfyUI bound it (attempt %s of %s); trying another port", port,
          attempt, portAttempts)
        continue
      log.error("ComfyUI exited with code %s while starting; last output:\n%s", exitCode, tail)
      raise ComfyUIError(f"ComfyUI did not start (exit code {exitCode}). Last output:\n{tail}")
    try:
      problem = self.readinessProblem(launchSettings)
    except comfyAPI.ComfyAPIError as error:
      self.failStart(error)
    if problem is not None:
      self.killAndDiscard()
      log.error("ComfyUI failed its readiness checks: %s", problem)
      raise ComfyUIRefused(f"{problem}; ComfyUI was stopped. Last output:\n{self.tailText()}")
    self.lastCrash = None
    self.markUsed()
    log.info("ComfyUI %s running: pid %s, port %s, launch flags %s, ready in %.1f s", launchSettings.comfyuiVersion,
      self.process.pid, port, list(launchSettings.launchFlags), time.monotonic() - self.startedMonotonic)

  def handleCrash(self, toolName):
    """Report and forget a child that has exited."""
    exitCode = self.process.poll()
    self.discardProcess()
    self.lastCrash = {"exitCode": exitCode, "during": toolName, "lastOutput": list(self.outputTail)}
    log.error("ComfyUI exited with code %s during %s; last output:\n%s", exitCode, toolName, self.tailText())
    raise ComfyUIError(f"ComfyUI exited with code {exitCode} during {toolName}; the next call starts a fresh one. Last "
      f"output:\n{self.tailText()}")

  def requireAlive(self, toolName):
    if self.process is not None and self.process.poll() is not None:
      self.handleCrash(toolName)

  def connectionLost(self, toolName, error):
    """A dropped request: a crash once the child has exited, otherwise the error itself, the child left running."""
    try:
      self.process.wait(crashExitWaitSeconds)
    except subprocess.TimeoutExpired:
      log.error("%s during %s; ComfyUI pid %s still runs and was left running", error, toolName, self.process.pid)
      raise ComfyUIError(f"{error} during {toolName}; ComfyUI (pid {self.process.pid}) still runs and was left "
        "running") from error
    log.error("%s during %s", error, toolName)
    self.handleCrash(toolName)

  def restartReason(self, launchSettings):
    if self.currentCustomNodesFingerprint() != self.customNodesFingerprint:
      return "custom node code changed"
    if launchSettings != self.launchSettings:
      return "launch settings changed"
    return None

  def ensureRunning(self, toolName, launchSettings, reportProgress):
    """Start ComfyUI, or restart it on changed custom node code or launch settings; report a crash first."""
    self.requireAlive(toolName)
    if self.process is None:
      reportProgress(0, None, f"starting ComfyUI {launchSettings.comfyuiVersion}")
      self.startProcess(launchSettings)
      return
    reason = self.restartReason(launchSettings)
    if reason is None:
      return
    reportProgress(0, None, f"restarting ComfyUI: {reason}")
    log.info("restarting ComfyUI: %s", reason)
    self.stop()
    self.startProcess(launchSettings)

  def stop(self):
    """Kill the child; ComfyUI has no shutdown route and recovers its database on the next start."""
    if self.process is None:
      return {"state": "notStarted"}
    pid = self.process.pid
    uptimeSeconds = round(time.monotonic() - self.startedMonotonic, 1)
    exitCode = self.killProcess()
    self.discardProcess()
    log.info("stopped ComfyUI pid %s (exit code %s) after %s s", pid, exitCode, uptimeSeconds)
    return {"state": "stopped", "pid": pid, "exitCode": exitCode, "uptimeSeconds": uptimeSeconds}

  def markUsed(self):
    self.lastUsedMonotonic = time.monotonic()

  def idleSeconds(self):
    """Seconds since the last ComfyUI call ended, or None while no ComfyUI runs."""
    if not self.isRunning():
      return None
    return time.monotonic() - self.lastUsedMonotonic

  def status(self):
    with self.stateLock:
      process = self.process
      if process is None:
        return {"state": "crashed", "lastCrash": self.lastCrash} if self.lastCrash else {"state": "notStarted"}
      exitCode = process.poll()
      if exitCode is not None:
        return {"state": "exited", "pid": process.pid, "exitCode": exitCode}
      return {"state": "running", "pid": process.pid, "url": self.client.baseURL, "startedUTC": self.startedUTC,
        "idleSeconds": round(time.monotonic() - self.lastUsedMonotonic), "launchFlags": list(self.launchSettings.launchFlags),
        "customNodesCurrent": self.currentCustomNodesFingerprint() == self.customNodesFingerprint}


async def stopWhenIdle(comfyProcess, comfyLock, idleStopSeconds):
  """Stops ComfyUI once idleStopSeconds pass after the last ComfyUI call, giving the GPU and pinned RAM back."""
  while True:
    idleSeconds = comfyProcess.idleSeconds()
    if idleSeconds is None or idleSeconds < idleStopSeconds:
      await anyio.sleep(idleStopSeconds if idleSeconds is None else idleStopSeconds - idleSeconds)
      continue
    stopFailed = False
    async with comfyLock:
      idleSeconds = comfyProcess.idleSeconds()
      if idleSeconds is not None and idleSeconds >= idleStopSeconds:
        try:
          stopped = await anyio.to_thread.run_sync(comfyProcess.stop)
          log.info("stopped ComfyUI after %.0f s idle: %s", idleSeconds, stopped)
        except ComfyUIError as error:
          # No call waits on the watcher, so its failure is logged and the stop tried again after another idle period.
          log.error("the idle stop failed; it is tried again in %s s: %s", idleStopSeconds, error)
          stopFailed = True
    if stopFailed:
      await anyio.sleep(idleStopSeconds)
