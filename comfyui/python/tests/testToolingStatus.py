"""getToolingStatus on real files in a temp folder; the version probe runs a real interpreter (Python's venv launcher
in the fake portable's python_embeded). Nothing is replaced."""
import shutil
import tempfile
import unittest
from pathlib import Path

import comfyFixtures
from comfyuiClient import toolingManifest, toolingStatus
from comfyuiClient.toolingLayout import ToolingLayout


class ToolingStatusTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.layout = ToolingLayout(comfyuiRoot=self.folder / "ComfyUI", stateRoot=self.folder / "state")
    sources = self.folder / "sources"
    sources.mkdir()
    self.modelPins = {
      "textEncoder": comfyFixtures.buildModelPin(sources, "encoder.safetensors", b"e" * 300, "text_encoders"),
      "vaeOne": comfyFixtures.buildModelPin(sources, "ae.safetensors", b"v" * 200, "vae", "Apache-2.0"),
      "zImage": comfyFixtures.buildModelPin(sources, "z.safetensors", b"z" * 100, "diffusion_models"),
    }
    comfyuiPin = {"version": "0.38.0", "url": "file:///C:/absent/ComfyUI_windows_portable_nvidia.7z", "sha256": "a" * 64,
      "size": 10}
    self.manifestPath = comfyFixtures.writeManifest(self.folder, comfyuiPin, self.modelPins)

  def status(self):
    return toolingStatus.getToolingStatus(self.layout, toolingManifest.loadManifest(self.manifestPath))

  def expectedStatus(self, comfyui, modelStates, unpinned, interruptedDownloads=(), extraModelPathsYAML=False):
    files = {"textEncoder": ("text_encoders", "encoder.safetensors", "MIT"), "vaeOne": ("vae", "ae.safetensors", "Apache-2.0"),
      "zImage": ("diffusion_models", "z.safetensors", "MIT")}
    return {
      "comfyuiRoot": str(self.layout.comfyuiRoot),
      "stateRoot": str(self.layout.stateRoot),
      "comfyui": {"pinnedVersion": "0.38.0"} | comfyui,
      "models": {
        "pinned": {key: {"folder": folder, "file": file, "license": license} | modelStates[key]
          for key, (folder, file, license) in files.items()},
        "unpinned": unpinned,
        "interruptedDownloads": list(interruptedDownloads),
        "extraModelPathsYAML": extraModelPathsYAML,
      },
    }

  def allMissing(self):
    return {key: {"state": "missing"} for key in self.modelPins}

  def testMissingRootIsMissingWithEveryModelMissing(self):
    self.assertEqual(self.status(), self.expectedStatus({"state": "missing"}, self.allMissing(), []))

  def testEmptyRootIsBrokenWithoutItsInterpreter(self):
    self.layout.comfyuiRoot.mkdir()
    self.assertEqual(self.status(), self.expectedStatus(
      {"state": "broken", "reason": "python_embeded\\python.exe is missing"}, self.allMissing(), []))

  def testRootWhoseInterpreterCannotRunIsBrokenWithTheReason(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    self.layout.pythonPath.write_bytes(b"")
    self.assertEqual(self.status(), self.expectedStatus({"state": "broken", "reason": "python_embeded\\python.exe could "
      "not be run: [WinError 193] %1 is not a valid Win32 application"}, self.allMissing(), []))

  def testRootWithoutMainIsBroken(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    self.layout.mainPath.unlink()
    self.assertEqual(self.status(), self.expectedStatus(
      {"state": "broken", "reason": "ComfyUI\\main.py is missing"}, self.allMissing(), []))

  def testRootWithoutModelsFolderIsBroken(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    shutil.rmtree(self.layout.modelsFolder)
    self.assertEqual(self.status(), self.expectedStatus(
      {"state": "broken", "reason": "ComfyUI\\models is missing"}, self.allMissing(), []))

  def testRootWithoutVersionModuleIsBrokenWithTheProbeError(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    (self.layout.comfyuiFolder / "comfyui_version.py").unlink()
    self.assertEqual(self.status(), self.expectedStatus(
      {"state": "broken", "reason": "the version probe exited 1: ModuleNotFoundError: No module named 'comfyui_version'"},
      self.allMissing(), []))

  def testRootReportingSomethingOtherThanAVersionIsBroken(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "dev")
    self.assertEqual(self.status(), self.expectedStatus(
      {"state": "broken", "reason": "the version probe printed 'dev'"}, self.allMissing(), []))

  def testRootOfAnotherVersionIsVersionMismatch(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.37.0")
    self.assertEqual(self.status(), self.expectedStatus(
      {"state": "versionMismatch", "reportedVersion": "0.37.0"}, self.allMissing(), []))

  def testInstalledRootJudgesModelsBySizeAndListsOnlyRealUnpinnedFiles(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    models = self.layout.modelsFolder
    (models / "vae" / "ae.safetensors").write_bytes(b"x" * 200)
    (models / "diffusion_models" / "z.safetensors").write_bytes(b"z" * 99)
    (models / "vae" / "extra.safetensors").write_bytes(b"1")
    (models / "loras" / "styles").mkdir(parents=True)
    (models / "loras" / "styles" / "ink.safetensors").write_bytes(b"2")
    (models / "vae_approx").mkdir()
    (models / "vae_approx" / "taesd_decoder.safetensors").write_bytes(b"3")
    (models / "loras" / "put_loras_here").write_text("", encoding="ascii")
    self.assertEqual(self.status(), self.expectedStatus({"state": "installed"}, {
      "textEncoder": {"state": "missing"},
      "vaeOne": {"state": "installed"},
      "zImage": {"state": "sizeMismatch", "size": 99},
    }, ["loras/styles/ink.safetensors", "vae/extra.safetensors", "vae_approx/taesd_decoder.safetensors"]))

  def testSameNamedFileInUnetShadowsThePinnedDiffusionModel(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    models = self.layout.modelsFolder
    (models / "diffusion_models" / "z.safetensors").write_bytes(b"z" * 100)
    (models / "unet").mkdir()
    (models / "unet" / "z.safetensors").write_bytes(b"other")
    (models / "clip").mkdir()
    (models / "clip" / "encoder.safetensors").write_bytes(b"later")
    (models / "text_encoders" / "encoder.safetensors").write_bytes(b"e" * 300)
    self.assertEqual(self.status(), self.expectedStatus({"state": "installed"}, {
      "textEncoder": {"state": "installed"},
      "vaeOne": {"state": "missing"},
      "zImage": {"state": "shadowed", "shadowedBy": ["unet/z.safetensors"]},
    }, ["clip/encoder.safetensors", "unet/z.safetensors"]))

  def testInterruptedDownloadsAndTheExtraModelPathsFileAreReported(self):
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    (self.layout.modelsFolder / "diffusion_models" / "z.safetensors.download").write_bytes(b"z" * 40)
    (self.layout.modelsFolder / "vae" / "other.safetensors.download").write_bytes(b"o")
    self.layout.extraModelPathsPath.write_text("comfyui:\n  is_default: true\n", encoding="ascii")
    self.assertEqual(self.status(), self.expectedStatus({"state": "installed"}, self.allMissing(),
      ["vae/other.safetensors.download"], ["diffusion_models/z.safetensors.download"], True))


if __name__ == "__main__":
  unittest.main()
