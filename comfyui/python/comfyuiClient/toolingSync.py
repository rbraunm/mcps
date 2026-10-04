import hashlib
import http.client
import logging
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from comfyuiClient import toolingManifest, toolingStatus
from comfyuiClient.toolingLayout import portableFolderName

log = logging.getLogger(__name__)
downloadChunkBytes = 1024 * 1024
hashChunkBytes = 8 * 1024 * 1024
progressSteps = 50
httpUserAgent = "comfyuiMcp"
# Each connect and each read; without it a stalled server holds a tool call for as long as the connection lives.
networkTimeoutSeconds = 60
networkAttempts = 3
networkRetryPauseSeconds = 2
extractTimeoutSeconds = 1800
extractPollSeconds = 1
# Measured on the 0.38.0 portable: its 1.99 GB 7z extracts to 4.38 GB, and both sit in the staging folder at once.
extractedSizeRatio = 2.3
comfyuiAdvice = ("syncTooling never changes the ComfyUI of an adopted root: a repair or a version change is done by hand, "
  "as the README describes")
modelAdvice = "syncTooling never changes a model file that is present: replace it by hand and rerun"


class SyncError(RuntimeError):
  pass


class SyncCancelled(Exception):
  pass


class SyncProgress:
  """One call's bytes downloaded and hashed of all it plans, reported only as they rise, as MCP requires; and its cancel."""

  def __init__(self, reportProgress, plannedBytes, cancelRequested):
    self.reportProgress = reportProgress
    self.plannedBytes = plannedBytes
    self.cancelRequested = cancelRequested
    self.finishedBytes = 0
    self.reportedBytes = 0

  def requireNotCancelled(self):
    if self.cancelRequested.is_set():
      raise SyncCancelled()

  def report(self, doneBytes, message):
    self.requireNotCancelled()
    if doneBytes > self.reportedBytes:
      self.reportProgress(doneBytes, self.plannedBytes, message)
      self.reportedBytes = doneBytes

  def item(self, itemBytes, message):
    return ItemProgress(self, itemBytes, message)


class ItemProgress:
  """One download or hash, reported after each chunk that crosses a 1/progressSteps step."""

  def __init__(self, progress, itemBytes, message):
    self.progress = progress
    self.itemBytes = itemBytes
    self.message = message
    self.startBytes = progress.finishedBytes
    self.nextReportBytes = 0

  def advance(self, itemDoneBytes):
    self.progress.requireNotCancelled()
    # An item's end is left to the next report, so a report made between items (extracting) still rises.
    if self.nextReportBytes <= itemDoneBytes < self.itemBytes:
      self.progress.report(self.startBytes + itemDoneBytes, self.message)
      self.nextReportBytes = itemDoneBytes + self.itemBytes // progressSteps

  def finish(self):
    self.progress.finishedBytes = self.startBytes + self.itemBytes


def isTransient(error):
  """A reset, a stall, a cut-off body, or a server error; not a missing file, a refused request, or a bad address."""
  if isinstance(error, urllib.error.HTTPError):
    return error.code >= 500
  if isinstance(error, urllib.error.URLError):
    return isinstance(error.reason, (ConnectionError, TimeoutError))
  return isinstance(error, (ConnectionError, TimeoutError, http.client.IncompleteRead))


def fetchWithRetries(url, attempt):
  """attempt(response) on a fresh response, again after a transient network failure, networkAttempts times in all."""
  request = urllib.request.Request(url, headers={"User-Agent": httpUserAgent})
  for number in range(1, networkAttempts + 1):
    try:
      with urllib.request.urlopen(request, timeout=networkTimeoutSeconds) as response:
        return attempt(response)
    except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as error:
      if isinstance(error, urllib.error.HTTPError):
        error.close()
      if not isTransient(error) or number == networkAttempts:
        attempts = f" after {number} attempts" if number > 1 else ""
        raise SyncError(f"{url}: download failed{attempts}: {error!r}") from error
      log.warning("%s: attempt %s of %s failed (%r); trying again", url, number, networkAttempts, error)
      time.sleep(networkRetryPauseSeconds * number)


def downloadVerified(url, pinnedSha256, pinnedSize, destinationPath, itemProgress):
  log.info("%s from %s", itemProgress.message, url)

  def attempt(response):
    announcedSize = response.headers["Content-Length"]
    if announcedSize != str(pinnedSize):
      raise SyncError(f"{url}: the server announces {announcedSize} bytes, pinned {pinnedSize}")
    digest = hashlib.sha256()
    receivedBytes = 0
    with destinationPath.open("wb") as destination:
      while chunk := response.read(downloadChunkBytes):
        digest.update(chunk)
        destination.write(chunk)
        receivedBytes += len(chunk)
        itemProgress.advance(receivedBytes)
    # http.client returns an empty read, not IncompleteRead, when a server closes the body early.
    if receivedBytes != pinnedSize:
      raise http.client.IncompleteRead(b"", pinnedSize - receivedBytes)
    return digest.hexdigest()

  actualSha256 = fetchWithRetries(url, attempt)
  if actualSha256 != pinnedSha256:
    raise SyncError(f"{url}: SHA-256 {actualSha256} does not match pinned {pinnedSha256}")
  itemProgress.finish()


def hashFile(path, itemProgress):
  digest = hashlib.sha256()
  hashedBytes = 0
  with path.open("rb") as source:
    while chunk := source.read(hashChunkBytes):
      digest.update(chunk)
      hashedBytes += len(chunk)
      itemProgress.advance(hashedBytes)
  itemProgress.finish()
  return digest.hexdigest()


def requireFreeSpace(folder, neededBytes, purpose):
  freeBytes = shutil.disk_usage(folder).free
  if freeBytes < neededBytes:
    raise SyncError(f"{folder} has {freeBytes} bytes free; syncTooling needs {neededBytes} for {purpose}")


def requireFreeSpaceForModels(layout, missingPins):
  """Each volume that a missing model lands on, after junctions, must hold every missing model bound for it."""
  neededByVolume = {}
  for pin in missingPins:
    folder = layout.modelsFolder / pin["folder"]
    landingFolder = (folder if folder.is_dir() else layout.modelsFolder).resolve()
    volume = landingFolder.stat().st_dev
    volumeFolder, neededBytes = neededByVolume.get(volume, (landingFolder, 0))
    neededByVolume[volume] = (volumeFolder, neededBytes + pin["size"])
  for volumeFolder, neededBytes in neededByVolume.values():
    requireFreeSpace(volumeFolder, neededBytes, "the missing models")


def recordAction(actions, action):
  log.info("sync %s", action)
  actions.append(action)


def extractArchive(archivePath, extractPath, progress):
  systemRoot = os.environ.get("SystemRoot")
  if not systemRoot:
    raise SyncError("SystemRoot is not set, so System32\\tar.exe cannot be found to extract ComfyUI")
  deadline = time.monotonic() + extractTimeoutSeconds
  with subprocess.Popen([str(Path(systemRoot) / "System32" / "tar.exe"), "-xf", str(archivePath), "-C",
      str(extractPath)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8",
      errors="replace", creationflags=subprocess.CREATE_NO_WINDOW) as process:
    while True:
      try:
        _, errorText = process.communicate(timeout=extractPollSeconds)
        break
      except subprocess.TimeoutExpired:
        cancelled = progress.cancelRequested.is_set()
        if cancelled or time.monotonic() > deadline:
          process.kill()
          process.communicate()
          if cancelled:
            raise SyncCancelled()
          raise SyncError(f"tar.exe did not finish extracting {archivePath.name} in {extractTimeoutSeconds} s")
  if process.returncode != 0:
    raise SyncError(f"tar.exe could not extract {archivePath.name} (exit {process.returncode}): "
      f"{errorText.strip()[-500:]}")


def installComfyUI(layout, comfyuiPin, modelBytes, progress, actions):
  """Download and extract the pinned portable beside the root, on its volume, then rename it into place."""
  rootParent = layout.comfyuiRoot.parent
  if not rootParent.is_dir():
    raise SyncError(f"{rootParent} does not exist; the folder that holds comfyuiRoot must exist")
  stagingPath = layout.stagingPath
  if stagingPath.exists():
    shutil.rmtree(stagingPath)
    recordAction(actions, {"tool": "comfyui", "action": "removedInterruptedInstall", "folder": str(stagingPath)})
  requireFreeSpace(rootParent, comfyuiPin["size"] + round(comfyuiPin["size"] * extractedSizeRatio) + modelBytes,
    "the ComfyUI archive, its extracted tree, and the models")
  label = f"ComfyUI {comfyuiPin['version']}"
  stagingPath.mkdir()
  try:
    archivePath = stagingPath / toolingManifest.fileName(comfyuiPin)
    downloadVerified(comfyuiPin["url"], comfyuiPin["sha256"], comfyuiPin["size"], archivePath,
      progress.item(comfyuiPin["size"], f"downloading {label}"))
    progress.report(progress.finishedBytes, f"extracting {label}")
    extractPath = stagingPath / "extracted"
    extractPath.mkdir()
    extractArchive(archivePath, extractPath, progress)
    topEntries = sorted(entry.name for entry in extractPath.iterdir())
    if topEntries != [portableFolderName]:
      raise SyncError(f"{archivePath.name} holds {topEntries}, not the single folder {portableFolderName}")
    (extractPath / portableFolderName).rename(layout.comfyuiRoot)
  finally:
    shutil.rmtree(stagingPath)


def downloadModel(layout, key, pin, progress):
  """Download beside the destination and rename it into place, so the folder never holds a partial model."""
  fileName = toolingManifest.fileName(pin)
  destinationPath = layout.modelPath(pin["folder"], fileName)
  partialPath = layout.partialModelPath(pin["folder"], fileName)
  destinationPath.parent.mkdir(exist_ok=True)
  try:
    downloadVerified(pin["url"], pin["sha256"], pin["size"], partialPath, progress.item(pin["size"], f"downloading {key}"))
    partialPath.rename(destinationPath)
  finally:
    partialPath.unlink(missing_ok=True)


def syncModels(layout, modelPins, progress, actions):
  pinnedStatus = toolingStatus.getModelsStatus(layout, modelPins)["pinned"]
  pinnedPath = {key: layout.modelPath(pin["folder"], toolingManifest.fileName(pin)) for key, pin in modelPins.items()}
  wrongSizes = [f"{pinnedPath[key]} is {entry['size']} bytes, pinned {modelPins[key]['size']}"
    for key, entry in pinnedStatus.items() if entry["state"] == "sizeMismatch"]
  if wrongSizes:
    raise SyncError(f"{'; '.join(wrongSizes)}; {modelAdvice}")
  for key, pin in sorted(modelPins.items()):
    partialPath = layout.partialModelPath(pin["folder"], toolingManifest.fileName(pin))
    if partialPath.is_file():
      partialPath.unlink()
      recordAction(actions, {"tool": "model", "action": "removedInterruptedDownload", "key": key})
  presentKeys = [key for key, entry in pinnedStatus.items() if entry["state"] in ("installed", "shadowed")]
  missingKeys = [key for key, entry in pinnedStatus.items() if entry["state"] == "missing"]
  requireFreeSpaceForModels(layout, [modelPins[key] for key in missingKeys])
  wrongHashes = []
  for key in presentKeys:
    actualSha256 = hashFile(pinnedPath[key], progress.item(modelPins[key]["size"], f"verifying {key}"))
    if actualSha256 == modelPins[key]["sha256"]:
      recordAction(actions, {"tool": "model", "action": "verified", "key": key})
    else:
      wrongHashes.append(f"{pinnedPath[key]} has SHA-256 {actualSha256}, pinned {modelPins[key]['sha256']}")
  if wrongHashes:
    raise SyncError(f"{'; '.join(wrongHashes)}; {modelAdvice}")
  for key in missingKeys:
    downloadModel(layout, key, modelPins[key], progress)
    recordAction(actions, {"tool": "model", "action": "downloaded", "key": key})


def describeState(status):
  if status["state"] == "versionMismatch":
    return f"it reports {status['reportedVersion']}, pinned {status['pinnedVersion']}"
  return status["reason"]


def syncTooling(layout, manifestPath, reportProgress, cancelRequested):
  """Install a missing root, verify present pinned models, and download missing ones; nothing else in a root changes."""
  manifest = toolingManifest.loadManifest(manifestPath)
  comfyuiPin = manifest["comfyui"]
  modelBytes = sum(pin["size"] for pin in manifest["models"].values())
  actions = []
  comfyuiStatus = toolingStatus.getComfyUIStatus(layout, comfyuiPin["version"])
  installing = comfyuiStatus["state"] == "missing"
  progress = SyncProgress(reportProgress, modelBytes + (comfyuiPin["size"] if installing else 0), cancelRequested)
  if installing:
    installComfyUI(layout, comfyuiPin, modelBytes, progress, actions)
    recordAction(actions, {"tool": "comfyui", "action": "installed", "version": comfyuiPin["version"]})
    comfyuiStatus = toolingStatus.getComfyUIStatus(layout, comfyuiPin["version"])
  if comfyuiStatus["state"] != "installed":
    raise SyncError(f"ComfyUI at {layout.comfyuiRoot} is {comfyuiStatus['state']} ({describeState(comfyuiStatus)}); "
      f"{comfyuiAdvice}")
  syncModels(layout, manifest["models"], progress, actions)
  return {"actions": actions, "status": toolingStatus.getToolingStatus(layout, manifestPath)}
