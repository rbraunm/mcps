"""The manifest loader on the repository's manifest and on defective copies written to a temp folder; nothing is
replaced."""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from comfyuiClient import toolingLayout, toolingManifest
from comfyuiClient.toolingManifest import ManifestError

commit = "6fc90a3b1b653e935a0d175e260736de25b84df5"
validManifest = {
  "comfyui": {"version": "0.38.0", "size": 10, "sha256": "a" * 64,
    "url": "https://github.com/Comfy-Org/ComfyUI/releases/download/v0.38.0/ComfyUI_windows_portable_nvidia.7z"},
  "models": {
    "vaeOne": {"folder": "vae", "license": "Apache-2.0", "size": 5, "sha256": "b" * 64,
      "url": f"https://huggingface.co/Comfy-Org/z_image_turbo/resolve/{commit}/split_files/vae/ae.safetensors"},
  },
}
pinKeys = "['folder', 'license', 'sha256', 'size', 'url']"


def withChange(change):
  manifest = copy.deepcopy(validManifest)
  change(manifest)
  return manifest


class RepositoryManifestTests(unittest.TestCase):
  def testRepositoryManifestPinsComfyUIAndTheSevenModels(self):
    manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
    pinnedFiles = {key: (pin["folder"], toolingManifest.fileName(pin), pin["license"])
      for key, pin in manifest["models"].items()}
    self.assertEqual((manifest["comfyui"]["version"], toolingManifest.fileName(manifest["comfyui"])),
      ("0.38.0", "ComfyUI_windows_portable_nvidia.7z"))
    self.assertEqual(pinnedFiles, {
      "birefnet": ("background_removal", "birefnet.safetensors", "MIT"),
      "flux1VAE": ("vae", "ae.safetensors", "Apache-2.0"),
      "flux2VAE": ("vae", "flux2-vae.safetensors", "Apache-2.0"),
      "klein4B": ("diffusion_models", "flux-2-klein-4b.safetensors", "Apache-2.0"),
      "qwen3TextEncoder": ("text_encoders", "qwen_3_4b.safetensors", "Apache-2.0"),
      "sdxlBase": ("checkpoints", "sd_xl_base_1.0.safetensors", "CreativeML-OpenRAIL++-M"),
      "zImageTurbo": ("diffusion_models", "z_image_turbo_bf16.safetensors", "Apache-2.0"),
    })

  def testRepositoryManifestIsSortedTwoSpaceASCIIJSON(self):
    text = toolingLayout.manifestPath.read_bytes().decode("ascii")
    self.assertEqual(text, json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n")


class ManifestDefectTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.manifestPath = self.folder / "toolingManifest.json"

  def load(self, manifest):
    self.manifestPath.write_text(json.dumps(manifest), encoding="ascii")
    return toolingManifest.loadManifest(self.manifestPath)

  def testValidManifestLoadsUnchanged(self):
    self.assertEqual(self.load(validManifest), validManifest)

  def testSameFileNameInTwoFoldersLoads(self):
    def addCheckpoint(manifest):
      manifest["models"]["checkpointOne"] = manifest["models"]["vaeOne"] | {"folder": "checkpoints"}
    manifest = withChange(addCheckpoint)
    self.assertEqual(self.load(manifest), manifest)

  def testEachDefectIsRefusedWithItsExactReason(self):
    def setModel(field, value):
      return lambda manifest: manifest["models"]["vaeOne"].__setitem__(field, value)

    def setComfyUI(field, value):
      return lambda manifest: manifest["comfyui"].__setitem__(field, value)

    def addDuplicate(fileName):
      return lambda manifest: manifest["models"].__setitem__("vaeTwo", manifest["models"]["vaeOne"] | {
        "url": f"https://huggingface.co/other/repo/resolve/{'c' * 40}/{fileName}"})

    cases = [
      (lambda manifest: manifest.__setitem__("extra", {}),
        "the top level must have exactly the keys ['comfyui', 'models'], found ['comfyui', 'extra', 'models']"),
      (lambda manifest: manifest["comfyui"].pop("size"),
        "comfyui must have exactly the keys ['sha256', 'size', 'url', 'version'], found ['sha256', 'url', 'version']"),
      (lambda manifest: manifest["models"]["vaeOne"].pop("license"),
        f"models.vaeOne must have exactly the keys {pinKeys}, found ['folder', 'sha256', 'size', 'url']"),
      (setModel("mirror", "x"),
        f"models.vaeOne must have exactly the keys {pinKeys}, found ['folder', 'license', 'mirror', 'sha256', 'size', "
        "'url']"),
      (setModel("sha256", "b" * 63), f"models.vaeOne.sha256 '{'b' * 63}' is not 64 lowercase hex digits"),
      (setModel("sha256", "B" * 64), f"models.vaeOne.sha256 '{'B' * 64}' is not 64 lowercase hex digits"),
      (setModel("size", 0), "models.vaeOne.size 0 is not a positive integer"),
      (setModel("size", True), "models.vaeOne.size True is not a positive integer"),
      (setComfyUI("size", "10"), "comfyui.size '10' is not a positive integer"),
      (setComfyUI("version", "0.38"), "comfyui.version '0.38' is not MAJOR.MINOR.PATCH"),
      (setComfyUI("url", "https://github.com/Comfy-Org/ComfyUI/releases/download/v0.37.0/ComfyUI_windows_portable_nvidia.7z"),
        "comfyui.url downloads release v0.37.0 but comfyui.version is 0.38.0"),
      (setComfyUI("url", "https://example.com/v0.38.0/ComfyUI_windows_portable_nvidia.7z"),
        "comfyui.url 'https://example.com/v0.38.0/ComfyUI_windows_portable_nvidia.7z' is not a ComfyUI GitHub release "
        "download of a .7z, or a file:/// URL of a .7z"),
      (setComfyUI("url", "file:///C:/archives/ComfyUI.zip"),
        "comfyui.url 'file:///C:/archives/ComfyUI.zip' is not a ComfyUI GitHub release download of a .7z, or a "
        "file:/// URL of a .7z"),
      (setModel("url", "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/vae/ae.safetensors"),
        "models.vaeOne.url 'https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/vae/ae.safetensors' "
        "is not a commit-pinned Hugging Face URL (https://huggingface.co/<owner>/<repo>/resolve/<40-hex commit>/<path>) "
        "or a file:/// URL"),
      (setModel("url", f"https://huggingface.co/Comfy-Org/z_image_turbo/resolve/{commit}/ae.ckpt"),
        "models.vaeOne.url names the file 'ae.ckpt', which is not a .safetensors or .pth file name"),
      (setModel("folder", "loras"),
        "models.vaeOne.folder 'loras' is not one of ['background_removal', 'checkpoints', 'diffusion_models', "
        "'text_encoders', 'vae']"),
      (setModel("license", "CC-BY-NC-4.0"),
        "models.vaeOne.license 'CC-BY-NC-4.0' is not one of the allowed licenses ['Apache-2.0', 'BSD-3-Clause', "
        "'CC0-1.0', 'CreativeML-OpenRAIL++-M', 'CreativeML-OpenRAIL-M', 'MIT']"),
      (lambda manifest: manifest["models"].__setitem__("VaeOne", manifest["models"].pop("vaeOne")),
        "model key 'VaeOne' is not [a-z][A-Za-z0-9]{0,47}"),
      (addDuplicate("ae.safetensors"),
        "models.vaeOne (vae/ae.safetensors) and models.vaeTwo (vae/ae.safetensors) pin the same file"),
      (addDuplicate("AE.safetensors"),
        "models.vaeOne (vae/ae.safetensors) and models.vaeTwo (vae/AE.safetensors) pin the same file"),
    ]
    for change, reason in cases:
      with self.subTest(reason=reason):
        with self.assertRaises(ManifestError) as raised:
          self.load(withChange(change))
        self.assertEqual(str(raised.exception), f"toolingManifest.json: {reason}")

  def testNonASCIIManifestIsRefusedWithThePathAndPosition(self):
    text = json.dumps(validManifest).replace("Apache-2.0", "Apache-2.0\u00e9")
    self.manifestPath.write_bytes(text.encode("utf-8"))
    position = text.index("\u00e9")
    with self.assertRaises(ManifestError) as raised:
      toolingManifest.loadManifest(self.manifestPath)
    self.assertEqual(str(raised.exception), f"{self.manifestPath}: cannot be read as ASCII JSON: 'ascii' codec can't "
      f"decode byte 0xc3 in position {position}: ordinal not in range(128)")


if __name__ == "__main__":
  unittest.main()
