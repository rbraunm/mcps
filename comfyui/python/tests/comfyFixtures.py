"""Builders for fake ComfyUI portable trees, pins, and manifests; the interpreter in a fake tree is Python's own venv
launcher pointed at this Python, so the real version probe runs a real interpreter."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from comfyuiClient import windowsProcesses

testsFolder = Path(__file__).resolve().parent
venvLauncherPath = Path(sys.base_prefix) / "Lib" / "venv" / "scripts" / "nt" / "venvlauncher.exe"
placeholderFiles = {
  "background_removal": "put_background_removal_models_here",
  "checkpoints": "put_checkpoints_here",
  "diffusion_models": "put_diffusion_model_files_here",
  "text_encoders": "put_text_encoder_files_here",
  "vae": "put_vae_here",
}


def buildPortableTree(root, version):
  """The parts of ComfyUI_windows_portable the tooling reads, with ComfyUI's model placeholders and configs."""
  (root / "python_embeded").mkdir(parents=True)
  shutil.copyfile(venvLauncherPath, root / "python_embeded" / "python.exe")
  (root / "pyvenv.cfg").write_text(f"home = {sys.base_prefix}\n", encoding="ascii")
  comfyuiFolder = root / "ComfyUI"
  comfyuiFolder.mkdir()
  (comfyuiFolder / "main.py").write_text("", encoding="ascii")
  (comfyuiFolder / "comfyui_version.py").write_text(f'__version__ = "{version}"\n', encoding="ascii")
  for folder, placeholder in placeholderFiles.items():
    (comfyuiFolder / "models" / folder).mkdir(parents=True)
    (comfyuiFolder / "models" / folder / placeholder).write_text("", encoding="ascii")
  (comfyuiFolder / "models" / "configs").mkdir()
  (comfyuiFolder / "models" / "configs" / "v1-inference.yaml").write_text("model: {}\n", encoding="ascii")
  return root


def installStubComfyUI(layout, mode, modelFiles):
  """Make a fake portable tree's main.py the stub ComfyUI, in mode and listing modelFiles ({folder: [file names]})."""
  shutil.copyfile(testsFolder / "stubComfyUI.py", layout.mainPath)
  (layout.comfyuiFolder / "stubBehaviour.json").write_text(json.dumps({"mode": mode, "modelFiles": modelFiles,
    "systemStatisticsPath": str(testsFolder / "payloads" / "systemStatistics.json"),
    "objectInformationPath": str(testsFolder / "fixtures" / "objectInformation038.json"),
    "jobCompletedPath": str(testsFolder / "payloads" / "jobCompleted.json"),
    "jobInProgressPath": str(testsFolder / "payloads" / "jobInProgress.json")}), encoding="utf-8")


def stubLaunches(layout):
  return [json.loads(line) for line in
    (layout.comfyuiFolder / "stubLaunches.jsonl").read_text(encoding="utf-8").splitlines()]


def stubPrompts(layout):
  """Every POST /prompt body the stub ComfyUI received, in order."""
  return [json.loads(line) for line in
    (layout.comfyuiFolder / "stubPrompts.jsonl").read_text(encoding="utf-8").splitlines()]


def stubCancels(layout):
  """Every POST /api/jobs/cancel body the stub ComfyUI received, in order."""
  return [json.loads(line) for line in
    (layout.comfyuiFolder / "stubCancels.jsonl").read_text(encoding="utf-8").splitlines()]


def requireNoComfyUIRunning():
  """Tests that start a ComfyUI child fail at once while any ComfyUI runs, since the server refuses to start one then."""
  running = windowsProcesses.findComfyUIProcesses()
  if running:
    raise RuntimeError(f"these tests start ComfyUI children, which are refused while a ComfyUI runs: {running}")


def buildPortableArchive(folder, version, topFolderName="ComfyUI_windows_portable"):
  """A real 7z of a portable tree, made with System32's bsdtar, and its pin."""
  stagingPath = folder / "archiveStaging"
  buildPortableTree(stagingPath / topFolderName, version)
  archivePath = folder / "ComfyUI_windows_portable_nvidia.7z"
  subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32" / "tar.exe"), "--format", "7zip", "-cf",
    str(archivePath), "-C", str(stagingPath), topFolderName], check=True, capture_output=True)
  shutil.rmtree(stagingPath)
  return filePin(archivePath) | {"version": version}


def filePin(path):
  data = path.read_bytes()
  return {"url": path.as_uri(), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def buildModelPin(folder, fileName, data, modelFolder, license="MIT"):
  """A model file served from a file:// URL, and its pin."""
  (folder / fileName).write_bytes(data)
  return filePin(folder / fileName) | {"folder": modelFolder, "license": license}


def writeManifest(folder, comfyuiPin, modelPins):
  manifestPath = folder / "toolingManifest.json"
  manifestPath.write_text(json.dumps({"comfyui": comfyuiPin, "models": modelPins}, indent=2, sort_keys=True) + "\n",
    encoding="ascii")
  return manifestPath


def snapshotTree(root):
  """Every folder and file under root, with each file's size, modification time, and bytes' SHA-256."""
  snapshot = {}
  for path in sorted(root.rglob("*")):
    relativeName = path.relative_to(root).as_posix()
    if path.is_dir():
      snapshot[relativeName] = "folder"
    else:
      snapshot[relativeName] = (path.stat().st_size, path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
  return snapshot
