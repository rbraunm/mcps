import dataclasses
import logging
import time
import uuid

import anyio
import anyio.to_thread

from comfyuiClient import comfyAPI
from comfyuiClient.comfyProcess import ComfyUIError

log = logging.getLogger(__name__)
pollSeconds = 0.5
clientID = str(uuid.uuid4())


class GenerationError(RuntimeError):
  pass


@dataclasses.dataclass(frozen=True)
class PromptRun:
  """One graph to queue: description names it in progress and errors, entry is its job.json identity."""
  description: str
  entry: dict
  graph: dict
  promptID: str = dataclasses.field(default_factory=lambda: str(uuid.uuid4()))


def describeFailure(description, error):
  text = (f"{description}: {error['node_type']} (node {error['node_id']}) raised {error['exception_type']}: "
    f"{error['exception_message'].strip()}")
  if error["exception_type"].endswith("OutOfMemoryError"):
    return text + "; lower width/height or the number of references"
  return text


def isSavedFile(item):
  """A file entry in a node's output folder; ComfyUI's temp folder holds previews, and other entries are values."""
  return isinstance(item, dict) and item.get("type") == "output"


def savedFiles(job, outputFolder, jobFolder):
  """(node ID, path) of every file the job saved, whatever its media key."""
  files = []
  for nodeID, nodeOutputs in job["outputs"].items():
    items = [item for media in nodeOutputs.values() if isinstance(media, list) for item in media if isSavedFile(item)]
    for item in items:
      path = outputFolder / item["subfolder"] / item["filename"]
      if path.resolve().parent != jobFolder.resolve():
        raise GenerationError(f"node {nodeID} saved {path}, outside the job folder {jobFolder}")
      files.append((nodeID, path))
  return files


class PromptRunner:
  """Queues a call's prompts up front under its own prompt IDs, then follows them in order, writing job.json."""

  def __init__(self, client, child, toolName, record, outputFolder, deadlineSeconds, reportProgress):
    self.client = client
    self.child = child
    self.toolName = toolName
    self.record = record
    self.outputFolder = outputFolder
    self.deadlineSeconds = deadlineSeconds
    self.reportProgress = reportProgress
    self.queuedIDs = []
    self.savedPaths = []

  async def request(self, function, *arguments):
    try:
      return await anyio.to_thread.run_sync(function, *arguments)
    except comfyAPI.ConnectionLost as error:
      await anyio.to_thread.run_sync(self.child.connectionLost, self.toolName, error)

  async def cancelQueued(self):
    """Cancel the call's prompts in ComfyUI; a failure is logged, as the error that led here is the one to report."""
    try:
      await self.request(self.client.cancelJobs, self.queuedIDs)
    except (comfyAPI.ComfyAPIError, ComfyUIError) as error:
      log.error("%s could not cancel prompts %s in ComfyUI: %s", self.toolName, self.queuedIDs, error)

  async def run(self, prompts):
    try:
      for index, prompt in enumerate(prompts, 1):
        await self.request(self.client.queuePrompt, prompt.graph, prompt.promptID, clientID)
        self.queuedIDs.append(prompt.promptID)
        log.info("%s queued %s as prompt %s", self.toolName, prompt.description, prompt.promptID)
        await self.reportProgress(0, len(prompts), f"{prompt.description} queued ({index} of {len(prompts)})")
      results = [await self.follow(prompt, index, len(prompts)) for index, prompt in enumerate(prompts, 1)]
    except anyio.get_cancelled_exc_class():
      self.record.finish("cancelled")
      with anyio.CancelScope(shield=True):
        await self.cancelQueued()
      log.info("%s cancelled; cancelled prompts %s in ComfyUI", self.toolName, self.queuedIDs)
      raise
    except BaseException:
      self.record.finish("failed")
      if self.queuedIDs and self.child.isRunning():
        await self.cancelQueued()
      raise
    self.record.finish("complete")
    return results

  async def follow(self, prompt, index, total):
    started = time.monotonic()
    reportedRunning = False
    while True:
      await anyio.to_thread.run_sync(self.child.requireAlive, self.toolName)
      job = await self.request(self.client.getJob, prompt.promptID)
      if job is None:
        raise GenerationError(f"prompt {prompt.promptID} ({prompt.description}) vanished from ComfyUI")
      status = job["status"]
      if status == "completed":
        return await self.collect(prompt, job, index, total)
      if status == "failed":
        raise GenerationError(describeFailure(prompt.description, job["execution_error"]) + self.savedPathsText())
      if status == "cancelled":
        raise GenerationError(f"{prompt.description} (prompt {prompt.promptID}) was cancelled outside this call"
          + self.savedPathsText())
      if status == "in_progress" and not reportedRunning:
        await self.reportProgress(index - 1, total, f"{prompt.description} running ({index} of {total})")
        reportedRunning = True
      if time.monotonic() - started > self.deadlineSeconds:
        raise GenerationError(f"{prompt.description} did not finish within {self.deadlineSeconds} s and was cancelled"
          f"{self.savedPathsText()}. Last output:\n{self.child.tailText()}")
      await anyio.sleep(pollSeconds)

  async def collect(self, prompt, job, index, total):
    files = savedFiles(job, self.outputFolder, self.record.folder)
    seconds = round((job["execution_end_time"] - job["execution_start_time"]) / 1000, 1)
    self.record.addPrompt(prompt.entry | {"promptID": prompt.promptID,
      "outputs": [{"nodeID": nodeID, "file": path.name} for nodeID, path in files], "seconds": seconds})
    self.savedPaths += [path for _, path in files]
    log.info("%s %s (prompt %s) done in %s s: %s", self.toolName, prompt.description, prompt.promptID, seconds,
      [str(path) for _, path in files])
    await self.reportProgress(index, total, f"{prompt.description} done in {seconds} s ({index} of {total})")
    return prompt.entry | {"promptID": prompt.promptID, "outputs": [{"nodeID": nodeID, "path": path} for nodeID, path in files],
      "seconds": seconds}

  def savedPathsText(self):
    if not self.savedPaths:
      return ""
    return f"; already saved: {', '.join(str(path) for path in self.savedPaths)}"
