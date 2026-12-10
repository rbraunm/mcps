import os
import re
import subprocess
import threading

from comfyuiClient import toolingManifest

versionProbeTimeoutSeconds = 60
versionProbeCode = "import sys; sys.path.insert(0, sys.argv[1]); import comfyui_version; print(comfyui_version.__version__)"
placeholderPattern = re.compile(r"put_\w+_here")
unreportedModelFolders = ("configs",)
# ComfyUI's folder_paths searches these folders before a pinned folder and loads the first file of a name it finds.
earlierSearchFolders = {"diffusion_models": ("unet",)}
versionProbeLock = threading.Lock()


def probeComfyUIVersion(layout):
  """The version the root's own interpreter imports, or the reason it imported none."""
  try:
    with versionProbeLock:
      completed = subprocess.run([str(layout.pythonPath), "-B", "-s", "-X", "utf8", "-c", versionProbeCode,
        str(layout.comfyuiFolder)], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
        timeout=versionProbeTimeoutSeconds, creationflags=subprocess.CREATE_NO_WINDOW)
  except subprocess.TimeoutExpired:
    return None, f"the version probe did not finish in {versionProbeTimeoutSeconds} s"
  except OSError as error:
    return None, f"{layout.pythonPath.relative_to(layout.comfyuiRoot)} could not be run: {error}"
  reportedVersion = completed.stdout.strip()
  if completed.returncode != 0:
    lastLine = (completed.stderr.strip().splitlines() or [""])[-1]
    return None, f"the version probe exited {completed.returncode}: {lastLine}"
  if not toolingManifest.versionPattern.fullmatch(reportedVersion):
    return None, f"the version probe printed {reportedVersion!r}"
  return reportedVersion, None


def getComfyUIStatus(layout, pinnedVersion):
  status = {"pinnedVersion": pinnedVersion}
  if not layout.comfyuiRoot.exists():
    return status | {"state": "missing"}
  for requiredFile in (layout.pythonPath, layout.mainPath):
    if not requiredFile.is_file():
      return status | {"state": "broken", "reason": f"{requiredFile.relative_to(layout.comfyuiRoot)} is missing"}
  if not layout.modelsFolder.is_dir():
    return status | {"state": "broken", "reason": f"{layout.modelsFolder.relative_to(layout.comfyuiRoot)} is missing"}
  reportedVersion, problem = probeComfyUIVersion(layout)
  if problem is not None:
    return status | {"state": "broken", "reason": problem}
  if reportedVersion != pinnedVersion:
    return status | {"state": "versionMismatch", "reportedVersion": reportedVersion}
  return status | {"state": "installed"}


def isReportedModelFile(relativePath):
  if placeholderPattern.fullmatch(relativePath.name):
    return False
  return not (len(relativePath.parts) > 1 and relativePath.parts[0] in unreportedModelFolders)


def findUnpinnedModelFiles(layout, ownPaths):
  if not layout.modelsFolder.is_dir():
    return []
  ownNames = {os.path.normcase(str(path)) for path in ownPaths}
  unpinned = []
  for path in layout.modelsFolder.rglob("*"):
    relativePath = path.relative_to(layout.modelsFolder)
    if path.is_file() and os.path.normcase(str(path)) not in ownNames and isReportedModelFile(relativePath):
      unpinned.append(relativePath.as_posix())
  return sorted(unpinned)


def findShadows(layout, folder, fileName):
  """The files ComfyUI would load instead of a pinned model."""
  return [f"{earlierFolder}/{fileName}" for earlierFolder in earlierSearchFolders.get(folder, ())
    if layout.modelPath(earlierFolder, fileName).is_file()]


def getModelStatus(layout, pin):
  fileName = toolingManifest.fileName(pin)
  path = layout.modelPath(pin["folder"], fileName)
  entry = {"folder": pin["folder"], "file": fileName, "license": pin["license"]}
  shadows = findShadows(layout, pin["folder"], fileName)
  if not path.is_file():
    return entry | {"state": "missing"}
  if path.stat().st_size != pin["size"]:
    return entry | {"state": "sizeMismatch", "size": path.stat().st_size}
  if shadows:
    return entry | {"state": "shadowed", "shadowedBy": shadows}
  return entry | {"state": "installed"}


def getModelsStatus(layout, modelPins):
  pinned = {}
  ownPaths = []
  interruptedDownloads = []
  for key, pin in sorted(modelPins.items()):
    fileName = toolingManifest.fileName(pin)
    partialPath = layout.partialModelPath(pin["folder"], fileName)
    ownPaths += [layout.modelPath(pin["folder"], fileName), partialPath]
    if partialPath.is_file():
      interruptedDownloads.append(partialPath.relative_to(layout.modelsFolder).as_posix())
    pinned[key] = getModelStatus(layout, pin)
  return {
    "pinned": pinned,
    "unpinned": findUnpinnedModelFiles(layout, ownPaths),
    "interruptedDownloads": sorted(interruptedDownloads),
    "extraModelPathsYAML": layout.extraModelPathsPath.is_file(),
  }


def getToolingStatus(layout, manifest):
  return {
    "comfyuiRoot": str(layout.comfyuiRoot),
    "stateRoot": str(layout.stateRoot),
    "comfyui": getComfyUIStatus(layout, manifest["comfyui"]["version"]),
    "models": getModelsStatus(layout, manifest["models"]),
  }
