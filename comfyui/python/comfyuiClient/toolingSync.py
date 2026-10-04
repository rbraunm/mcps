import hashlib
import http.client
import logging
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from comfyuiClient import toolingManifest, toolingStatus
from comfyuiClient.toolingLayout import portableFolderName

log = logging.getLogger(__name__)
downloadChunkBytes = 1024 * 1024
downloadProgressSteps = 50
hashChunkBytes = 8 * 1024 * 1024
httpUserAgent = "comfyuiMcp"
# Each connect and each read; without it a stalled server holds a tool call for as long as the connection lives.
networkTimeoutSeconds = 60
networkAttempts = 3
networkRetryPauseSeconds = 2
extractTimeoutSeconds = 1800
comfyuiAdvice = ("syncTooling never changes the ComfyUI of an adopted root: a repair or a version change is done by hand, "
  "as the README describes")
modelAdvice = "syncTooling never changes a model file that is present: replace it by hand and rerun"


class SyncError(RuntimeError):
  pass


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
    except (urllib.error.URLError, ConnectionError, TimeoutError, http.client.IncompleteRead) as error:
      if not isTransient(error) or number == networkAttempts:
        attempts = f" after {number} attempts" if number > 1 else ""
        raise SyncError(f"{url}: download failed{attempts}: {error!r}") from error
      log.warning("%s: attempt %s of %s failed (%r); trying again", url, number, networkAttempts, error)
      time.sleep(networkRetryPauseSeconds * number)


def downloadVerified(url, pinnedSha256, pinnedSize, destinationPath, reportProgress, label):
  log.info("downloading %s from %s", label, url)

  def attempt(response):
    announcedSize = response.headers["Content-Length"]
    if announcedSize is None or int(announcedSize) != pinnedSize:
      raise SyncError(f"{url}: the server announces {announcedSize} bytes, pinned {pinnedSize}")
    digest = hashlib.sha256()
    receivedBytes = 0
    nextReportBytes = 0
    with destinationPath.open("wb") as destination:
      while chunk := response.read(downloadChunkBytes):
        digest.update(chunk)
        destination.write(chunk)
        receivedBytes += len(chunk)
        if receivedBytes >= nextReportBytes:
          reportProgress(receivedBytes, pinnedSize, f"downloading {label}")
          nextReportBytes += pinnedSize // downloadProgressSteps
    if receivedBytes != pinnedSize:
      raise http.client.IncompleteRead(b"", pinnedSize - receivedBytes)
    return digest.hexdigest()

  actualSha256 = fetchWithRetries(url, attempt)
  if actualSha256 != pinnedSha256:
    raise SyncError(f"{url}: SHA-256 {actualSha256} does not match pinned {pinnedSha256}")


def hashFile(path):
  digest = hashlib.sha256()
  with path.open("rb") as source:
    while chunk := source.read(hashChunkBytes):
      digest.update(chunk)
  return digest.hexdigest()


def requireFreeSpace(folder, neededBytes):
  freeBytes = shutil.disk_usage(folder).free
  if freeBytes < neededBytes:
    raise SyncError(f"{folder} has {freeBytes} bytes free; syncTooling needs {neededBytes} for its downloads")


def recordAction(actions, action):
  log.info("sync %s", action)
  actions.append(action)


def extractArchive(archivePath, extractPath):
  systemRoot = os.environ.get("SystemRoot")
  if not systemRoot:
    raise SyncError("SystemRoot is not set, so System32\\tar.exe cannot be found to extract ComfyUI")
  completed = subprocess.run([str(Path(systemRoot) / "System32" / "tar.exe"), "-xf", str(archivePath), "-C",
    str(extractPath)], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
    timeout=extractTimeoutSeconds, creationflags=subprocess.CREATE_NO_WINDOW)
  if completed.returncode != 0:
    raise SyncError(f"tar.exe could not extract {archivePath.name} (exit {completed.returncode}): "
      f"{completed.stderr.strip()[-500:]}")


def installComfyui(layout, comfyuiPin, modelBytes, reportProgress):
  """Download and extract the pinned portable beside the root, on its volume, then rename it into place."""
  rootParent = layout.comfyuiRoot.parent
  if not rootParent.is_dir():
    raise SyncError(f"{rootParent} does not exist; the folder that holds comfyuiRoot must exist")
  requireFreeSpace(rootParent, comfyuiPin["size"] + modelBytes)
  label = f"ComfyUI {comfyuiPin['version']}"
  with tempfile.TemporaryDirectory(dir=rootParent, prefix=f"{layout.comfyuiRoot.name}-staging-") as stagingFolder:
    stagingPath = Path(stagingFolder)
    archivePath = stagingPath / toolingManifest.fileName(comfyuiPin)
    downloadVerified(comfyuiPin["url"], comfyuiPin["sha256"], comfyuiPin["size"], archivePath, reportProgress, label)
    reportProgress(0, None, f"extracting {label}")
    extractPath = stagingPath / "extracted"
    extractPath.mkdir()
    extractArchive(archivePath, extractPath)
    topEntries = sorted(entry.name for entry in extractPath.iterdir())
    if topEntries != [portableFolderName]:
      raise SyncError(f"{archivePath.name} holds {topEntries}, not the single folder {portableFolderName}")
    (extractPath / portableFolderName).rename(layout.comfyuiRoot)


def downloadModel(layout, key, pin, reportProgress):
  """Download beside the destination and rename it into place, so the folder never holds a partial model."""
  destinationPath = layout.modelPath(pin["folder"], toolingManifest.fileName(pin))
  destinationPath.parent.mkdir(exist_ok=True)
  handle, partialName = tempfile.mkstemp(dir=destinationPath.parent, prefix=f"{destinationPath.name}.",
    suffix=".download")
  os.close(handle)
  partialPath = Path(partialName)
  try:
    downloadVerified(pin["url"], pin["sha256"], pin["size"], partialPath, reportProgress, key)
    partialPath.rename(destinationPath)
  finally:
    partialPath.unlink(missing_ok=True)


def syncModels(layout, modelPins, reportProgress, actions):
  pinnedStatus = toolingStatus.getModelsStatus(layout, modelPins)["pinned"]
  pinnedPath = {key: layout.modelPath(pin["folder"], toolingManifest.fileName(pin)) for key, pin in modelPins.items()}
  wrongSizes = [f"{pinnedPath[key]} is {entry['size']} bytes, pinned {modelPins[key]['size']}"
    for key, entry in pinnedStatus.items() if entry["state"] == "sizeMismatch"]
  if wrongSizes:
    raise SyncError(f"{'; '.join(wrongSizes)}; {modelAdvice}")
  presentKeys = [key for key, entry in pinnedStatus.items() if entry["state"] == "installed"]
  missingKeys = [key for key, entry in pinnedStatus.items() if entry["state"] == "missing"]
  requireFreeSpace(layout.modelsFolder, sum(modelPins[key]["size"] for key in missingKeys))
  wrongHashes = []
  for index, key in enumerate(presentKeys):
    reportProgress(index, len(presentKeys), f"verifying {key}")
    actualSha256 = hashFile(pinnedPath[key])
    if actualSha256 == modelPins[key]["sha256"]:
      recordAction(actions, {"tool": "model", "action": "verified", "key": key})
    else:
      wrongHashes.append(f"{pinnedPath[key]} has SHA-256 {actualSha256}, pinned {modelPins[key]['sha256']}")
  if wrongHashes:
    raise SyncError(f"{'; '.join(wrongHashes)}; {modelAdvice}")
  for key in missingKeys:
    downloadModel(layout, key, modelPins[key], reportProgress)
    recordAction(actions, {"tool": "model", "action": "downloaded", "key": key})


def describeState(status):
  if status["state"] == "versionMismatch":
    return f"it reports {status['reportedVersion']}, pinned {status['pinnedVersion']}"
  return status["reason"]


def syncTooling(layout, manifestPath, reportProgress):
  """Install the pinned portable when the root is missing, verify present pinned models, and download missing ones.
  Nothing else in the root is ever changed or removed."""
  manifest = toolingManifest.loadManifest(manifestPath)
  comfyuiPin = manifest["comfyui"]
  actions = []
  comfyuiStatus = toolingStatus.getComfyuiStatus(layout, comfyuiPin["version"])
  if comfyuiStatus["state"] == "missing":
    installComfyui(layout, comfyuiPin, sum(pin["size"] for pin in manifest["models"].values()), reportProgress)
    recordAction(actions, {"tool": "comfyui", "action": "installed", "version": comfyuiPin["version"]})
    comfyuiStatus = toolingStatus.getComfyuiStatus(layout, comfyuiPin["version"])
  if comfyuiStatus["state"] != "installed":
    raise SyncError(f"ComfyUI at {layout.comfyuiRoot} is {comfyuiStatus['state']} ({describeState(comfyuiStatus)}); "
      f"{comfyuiAdvice}")
  syncModels(layout, manifest["models"], reportProgress, actions)
  return {"actions": actions, "status": toolingStatus.getToolingStatus(layout, manifestPath)}
