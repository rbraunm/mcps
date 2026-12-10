"""syncTooling on real files: a real 7z built with System32's bsdtar, served from file:// pins, really downloaded,
hash-checked, extracted, and renamed into place. Only the network is replaced: a local HTTP server on 127.0.0.1 port
0 misbehaves in the ways the retry tests name."""
import contextlib
import hashlib
import http.server
import os
import re
import shutil
import socket
import struct
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

import comfyFixtures
from comfyuiClient import toolingSync
from comfyuiClient.toolingLayout import ToolingLayout
from comfyuiClient.toolingSync import SyncCancelled, SyncError

comfyuiAdvice = ("syncTooling never changes the ComfyUI of an adopted root: a repair or a version change is done by "
  "hand, as the README describes")
modelAdvice = "syncTooling never changes a model file that is present: replace it by hand and rerun"
vaeBytes = b"v" * 200
zImageBytes = b"z" * 100
mebibyte = 1024 * 1024
hugeSize = 10 ** 15


class ToolingSyncTests(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.archiveFolder = Path(tempfile.mkdtemp())
    cls.archivePin = comfyFixtures.buildPortableArchive(cls.archiveFolder, "0.38.0")

  @classmethod
  def tearDownClass(cls):
    shutil.rmtree(cls.archiveFolder)

  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    (self.folder / "parent").mkdir()
    self.layout = ToolingLayout(comfyuiRoot=self.folder / "parent" / "ComfyUI", stateRoot=self.folder / "state")
    self.sources = self.folder / "sources"
    self.sources.mkdir()
    self.modelPins = {
      "vaeOne": comfyFixtures.buildModelPin(self.sources, "ae.safetensors", vaeBytes, "vae", "Apache-2.0"),
      "zImage": comfyFixtures.buildModelPin(self.sources, "z.safetensors", zImageBytes, "diffusion_models"),
    }
    self.progress = []
    self.cancelRequested = threading.Event()

  def reportProgress(self, progress, total, message):
    self.progress.append((progress, total, message))

  def sync(self, archivePin=None, modelPins=None):
    manifestPath = comfyFixtures.writeManifest(self.folder, archivePin or self.archivePin, modelPins or self.modelPins)
    return toolingSync.syncTooling(self.layout, manifestPath, self.reportProgress, self.cancelRequested)

  def syncError(self, **pins):
    with self.assertRaises(SyncError) as raised:
      self.sync(**pins)
    return str(raised.exception)

  def archivePinOf(self, folderName, build):
    """The pin of an archive that build writes into a folder of its own."""
    folder = self.folder / folderName
    folder.mkdir()
    return build(folder)

  def adoptedRoot(self, version="0.38.0"):
    """A hand-used install: the pinned VAE present, the Z-Image model missing, and the owner's own files around."""
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, version)
    comfyuiFolder = self.layout.comfyuiFolder
    (comfyuiFolder / "models" / "vae" / "ae.safetensors").write_bytes(vaeBytes)
    (comfyuiFolder / "models" / "loras").mkdir()
    (comfyuiFolder / "models" / "loras" / "style.safetensors").write_bytes(b"lora")
    (comfyuiFolder / "custom_nodes" / "seamlessTiling").mkdir(parents=True)
    (comfyuiFolder / "custom_nodes" / "seamlessTiling" / "__init__.py").write_text("", encoding="ascii")
    (comfyuiFolder / "input").mkdir()
    (comfyuiFolder / "input" / "todSheet.png").write_bytes(b"png")
    (comfyuiFolder / "output" / "poc").mkdir(parents=True)
    (comfyuiFolder / "output" / "poc" / "first.png").write_bytes(b"png")
    return comfyFixtures.snapshotTree(self.layout.comfyuiRoot)

  def modelPath(self, key):
    pin = self.modelPins[key]
    return self.layout.modelPath(pin["folder"], pin["url"].rsplit("/", 1)[1])

  def testMissingRootGetsThePinnedPortableAndEveryModel(self):
    self.assertLess(self.archivePin["size"], toolingSync.downloadChunkBytes)
    result = self.sync()
    self.assertEqual(result["actions"], [
      {"tool": "comfyui", "action": "installed", "version": "0.38.0"},
      {"tool": "model", "action": "downloaded", "key": "vaeOne"},
      {"tool": "model", "action": "downloaded", "key": "zImage"},
    ])
    self.assertEqual(self.progress, [(self.archivePin["size"], self.archivePin["size"] + 300, "extracting ComfyUI 0.38.0")])
    self.assertEqual((result["status"]["comfyui"]["state"],
      {key: entry["state"] for key, entry in result["status"]["models"]["pinned"].items()},
      result["status"]["models"]["unpinned"]), ("installed", {"vaeOne": "installed", "zImage": "installed"}, []))
    self.assertEqual((self.modelPath("vaeOne").read_bytes(), self.modelPath("zImage").read_bytes()), (vaeBytes, zImageBytes))
    self.assertEqual(sorted(entry.name for entry in self.layout.comfyuiRoot.parent.iterdir()), ["ComfyUI"])

  def testAdoptedRootIsVerifiedAndOnlyGainsTheMissingModel(self):
    before = self.adoptedRoot()
    result = self.sync()
    after = comfyFixtures.snapshotTree(self.layout.comfyuiRoot)
    newFile = "ComfyUI/models/diffusion_models/z.safetensors"
    self.assertEqual(result["actions"], [
      {"tool": "model", "action": "verified", "key": "vaeOne"},
      {"tool": "model", "action": "downloaded", "key": "zImage"},
    ])
    self.assertEqual(self.progress, [])
    self.assertEqual({name: entry for name, entry in after.items() if name != newFile}, before)
    self.assertEqual(after[newFile][::2], (100, hashlib.sha256(zImageBytes).hexdigest()))
    self.assertEqual(result["status"]["models"]["unpinned"], ["loras/style.safetensors"])

  def testSecondSyncOnlyVerifiesAndChangesNothing(self):
    self.adoptedRoot()
    self.sync()
    before = comfyFixtures.snapshotTree(self.layout.comfyuiRoot)
    self.progress.clear()
    result = self.sync()
    self.assertEqual(result["actions"], [
      {"tool": "model", "action": "verified", "key": "vaeOne"},
      {"tool": "model", "action": "verified", "key": "zImage"},
    ])
    self.assertEqual(self.progress, [])
    self.assertEqual(comfyFixtures.snapshotTree(self.layout.comfyuiRoot), before)

  def testBrokenRootIsRefusedAndLeftUntouched(self):
    self.layout.comfyuiRoot.mkdir()
    (self.layout.comfyuiRoot / "notes.txt").write_text("mine", encoding="ascii")
    before = comfyFixtures.snapshotTree(self.layout.comfyuiRoot)
    self.assertEqual(self.syncError(), f"ComfyUI at {self.layout.comfyuiRoot} is broken (python_embeded\\python.exe is "
      f"missing); {comfyuiAdvice}")
    self.assertEqual(comfyFixtures.snapshotTree(self.layout.comfyuiRoot), before)

  def testRootOfAnotherVersionIsRefusedAndLeftUntouched(self):
    before = self.adoptedRoot("0.37.0")
    self.assertEqual(self.syncError(), f"ComfyUI at {self.layout.comfyuiRoot} is versionMismatch (it reports 0.37.0, "
      f"pinned 0.38.0); {comfyuiAdvice}")
    self.assertEqual(comfyFixtures.snapshotTree(self.layout.comfyuiRoot), before)

  def testModelOfTheWrongSizeIsRefusedBeforeAnyDownload(self):
    self.adoptedRoot()
    self.modelPath("vaeOne").write_bytes(b"v" * 199)
    before = comfyFixtures.snapshotTree(self.layout.comfyuiRoot)
    self.assertEqual(self.syncError(), f"{self.modelPath('vaeOne')} is 199 bytes, pinned 200; {modelAdvice}")
    self.assertEqual((comfyFixtures.snapshotTree(self.layout.comfyuiRoot), self.progress), (before, []))

  def testModelWithTheWrongHashIsRefusedBeforeAnyDownload(self):
    self.adoptedRoot()
    self.modelPath("vaeOne").write_bytes(b"w" * 200)
    before = comfyFixtures.snapshotTree(self.layout.comfyuiRoot)
    self.assertEqual(self.syncError(), f"{self.modelPath('vaeOne')} has SHA-256 {hashlib.sha256(b'w' * 200).hexdigest()}, "
      f"pinned {self.modelPins['vaeOne']['sha256']}; {modelAdvice}")
    self.assertEqual((comfyFixtures.snapshotTree(self.layout.comfyuiRoot), self.progress), (before, []))

  def testDownloadWithTheWrongHashLeavesNoPartialFile(self):
    before = self.adoptedRoot()
    badPins = self.modelPins | {"zImage": self.modelPins["zImage"] | {"sha256": "0" * 64}}
    self.assertEqual(self.syncError(modelPins=badPins), f"{self.modelPins['zImage']['url']}: SHA-256 "
      f"{self.modelPins['zImage']['sha256']} does not match pinned {'0' * 64}")
    self.assertEqual(comfyFixtures.snapshotTree(self.layout.comfyuiRoot), before)

  def testDownloadOfTheWrongSizeIsRefusedAndLeavesNoPartialFile(self):
    before = self.adoptedRoot()
    badPins = self.modelPins | {"zImage": self.modelPins["zImage"] | {"size": 101}}
    self.assertEqual(self.syncError(modelPins=badPins),
      f"{self.modelPins['zImage']['url']}: the server announces 100 bytes, pinned 101")
    self.assertEqual(comfyFixtures.snapshotTree(self.layout.comfyuiRoot), before)

  def testArchiveWithTheWrongHashLeavesNoRootAndNoStaging(self):
    badArchivePin = self.archivePin | {"sha256": "0" * 64}
    self.assertEqual(self.syncError(archivePin=badArchivePin),
      f"{self.archivePin['url']}: SHA-256 {self.archivePin['sha256']} does not match pinned {'0' * 64}")
    self.assertEqual(list(self.layout.comfyuiRoot.parent.iterdir()), [])

  def testRootWhoseParentIsMissingIsRefused(self):
    self.layout = ToolingLayout(comfyuiRoot=self.folder / "absent" / "ComfyUI", stateRoot=self.layout.stateRoot)
    self.assertEqual(self.syncError(), f"{self.folder / 'absent'} does not exist; the folder that holds comfyuiRoot must "
      "exist")
    self.assertFalse((self.folder / "absent").exists())

  def testProgressRisesThroughHashesAndDownloadsEveryFiftiethButNeverAtAnItemsEnd(self):
    self.adoptedRoot()
    bigBytes = b"b" * (17 * mebibyte)
    pins = {
      "big": comfyFixtures.buildModelPin(self.sources, "big.safetensors", bigBytes, "checkpoints"),
      "small": comfyFixtures.buildModelPin(self.sources, "small.safetensors", b"s" * (3 * mebibyte), "vae"),
    }
    (self.layout.modelsFolder / "checkpoints" / "big.safetensors").write_bytes(bigBytes)
    result = self.sync(modelPins=pins)
    self.assertEqual(result["actions"], [
      {"tool": "model", "action": "verified", "key": "big"},
      {"tool": "model", "action": "downloaded", "key": "small"},
    ])
    self.assertEqual(self.progress, [
      (8 * mebibyte, 20 * mebibyte, "verifying big"),
      (16 * mebibyte, 20 * mebibyte, "verifying big"),
      (18 * mebibyte, 20 * mebibyte, "downloading small"),
      (19 * mebibyte, 20 * mebibyte, "downloading small"),
    ])

  def testCancelStopsADownloadWithinAChunkAndLeavesNoPartialFile(self):
    before = self.adoptedRoot()
    pins = {"small": comfyFixtures.buildModelPin(self.sources, "small.safetensors", b"s" * (3 * mebibyte), "vae")}
    manifestPath = comfyFixtures.writeManifest(self.folder, self.archivePin, pins)

    def cancelOnFirstReport(progress, total, message):
      self.reportProgress(progress, total, message)
      self.cancelRequested.set()

    with self.assertRaises(SyncCancelled):
      toolingSync.syncTooling(self.layout, manifestPath, cancelOnFirstReport, self.cancelRequested)
    self.assertEqual((self.progress, comfyFixtures.snapshotTree(self.layout.comfyuiRoot)),
      ([(mebibyte, 3 * mebibyte, "downloading small")], before))

  def testPartialDownloadAStoppedSyncLeftIsRemovedAndTheModelDownloaded(self):
    before = self.adoptedRoot()
    self.layout.partialModelPath("diffusion_models", "z.safetensors").write_bytes(b"z" * 40)
    result = self.sync()
    after = comfyFixtures.snapshotTree(self.layout.comfyuiRoot)
    newFile = "ComfyUI/models/diffusion_models/z.safetensors"
    self.assertEqual(result["actions"], [
      {"tool": "model", "action": "removedInterruptedDownload", "key": "zImage"},
      {"tool": "model", "action": "verified", "key": "vaeOne"},
      {"tool": "model", "action": "downloaded", "key": "zImage"},
    ])
    self.assertEqual(({name: entry for name, entry in after.items() if name != newFile}, after[newFile][::2]),
      (before, (100, hashlib.sha256(zImageBytes).hexdigest())))
    self.assertEqual(result["status"]["models"]["interruptedDownloads"], [])

  def testStagingFolderAnInterruptedInstallLeftIsRemovedAndTheRootInstalled(self):
    (self.layout.stagingPath / "extracted").mkdir(parents=True)
    (self.layout.stagingPath / "extracted" / "partial.bin").write_bytes(b"p")
    result = self.sync()
    self.assertEqual(result["actions"][:2], [
      {"tool": "comfyui", "action": "removedInterruptedInstall", "folder": str(self.layout.stagingPath)},
      {"tool": "comfyui", "action": "installed", "version": "0.38.0"},
    ])
    self.assertEqual(sorted(entry.name for entry in self.layout.comfyuiRoot.parent.iterdir()), ["ComfyUI"])

  def testArchiveWithAnotherTopFolderLeavesNoRootAndNoStaging(self):
    otherPin = self.archivePinOf("otherArchive", lambda folder: comfyFixtures.buildPortableArchive(folder, "0.38.0", "Other"))
    self.assertEqual(self.syncError(archivePin=otherPin),
      "ComfyUI_windows_portable_nvidia.7z holds ['Other'], not the single folder ComfyUI_windows_portable")
    self.assertEqual(list(self.layout.comfyuiRoot.parent.iterdir()), [])

  def testArchiveTarCannotReadLeavesNoRootAndNoStaging(self):
    def buildJunk(folder):
      (folder / "ComfyUI_windows_portable_nvidia.7z").write_bytes(b"not an archive at all")
      return comfyFixtures.filePin(folder / "ComfyUI_windows_portable_nvidia.7z") | {"version": "0.38.0"}

    self.assertEqual(self.syncError(archivePin=self.archivePinOf("junkArchive", buildJunk)),
      "tar.exe could not extract ComfyUI_windows_portable_nvidia.7z (exit 1): tar.exe: Error opening archive: "
      "Unrecognized archive format")
    self.assertEqual(list(self.layout.comfyuiRoot.parent.iterdir()), [])

  def testInstallWithoutSystemRootIsRefusedLeavingNoStaging(self):
    with unittest.mock.patch.dict(os.environ):
      del os.environ["SystemRoot"]
      message = self.syncError()
    self.assertEqual(message, "SystemRoot is not set, so System32\\tar.exe cannot be found to extract ComfyUI")
    self.assertEqual(list(self.layout.comfyuiRoot.parent.iterdir()), [])

  def testInstallNeedingMoreSpaceThanTheVolumeHasIsRefusedBeforeAnyDownload(self):
    message = self.syncError(archivePin=self.archivePin | {"size": hugeSize})
    neededBytes = hugeSize + round(hugeSize * toolingSync.extractedSizeRatio) + 300
    self.assertRegex(message, rf"^{re.escape(str(self.layout.comfyuiRoot.parent))} has \d+ bytes free; syncTooling needs "
      rf"{neededBytes} for the ComfyUI archive, its extracted tree, and the models$")
    self.assertEqual((list(self.layout.comfyuiRoot.parent.iterdir()), self.progress), ([], []))

  def testModelsNeedingMoreSpaceThanTheirVolumeHasAreRefusedBeforeAnyHash(self):
    before = self.adoptedRoot()
    hugePin = comfyFixtures.buildModelPin(self.sources, "huge.safetensors", b"h", "checkpoints") | {"size": hugeSize}
    message = self.syncError(modelPins=self.modelPins | {"huge": hugePin})
    landingFolder = (self.layout.modelsFolder / "checkpoints").resolve()
    self.assertRegex(message, rf"^{re.escape(str(landingFolder))} has \d+ bytes free; syncTooling needs {hugeSize + 100} "
      "for the missing models$")
    self.assertEqual((comfyFixtures.snapshotTree(self.layout.comfyuiRoot), self.progress), (before, []))


@contextlib.contextmanager
def localWebServer(behaviours, body):
  """Serves body at any path; each request takes the next behaviour: reset, missing, serverError, short (half the
  body, then a clean close), garbage (no HTTP status line), badLength, or serve."""
  requests = []

  class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
      behaviour = behaviours[min(len(requests), len(behaviours) - 1)]
      requests.append(self.path)
      if behaviour == "reset":
        # A zero linger makes close send a reset, as a server dropping the connection does.
        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.connection.close()
      elif behaviour == "missing":
        self.send_error(404)
      elif behaviour == "serverError":
        self.send_error(503)
      elif behaviour == "garbage":
        self.wfile.write(b"NOT HTTP\r\n\r\n")
      else:
        self.send_response(200)
        self.send_header("Content-Length", "1e3" if behaviour == "badLength" else str(len(body)))
        self.end_headers()
        self.wfile.write(body[:len(body) // 2] if behaviour == "short" else body)

    def log_message(self, *arguments):
      pass

  server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
  threading.Thread(target=server.serve_forever, daemon=True).start()
  try:
    yield f"http://127.0.0.1:{server.server_port}/model.safetensors", requests
  finally:
    server.shutdown()
    server.server_close()


class DownloadRetryTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.destinationPath = self.folder / "model.safetensors"
    self.body = b"m" * 1000
    self.progress = []

  def download(self, url):
    progress = toolingSync.SyncProgress(lambda done, total, message: self.progress.append((done, total, message)),
      len(self.body), threading.Event())
    toolingSync.downloadVerified(url, hashlib.sha256(self.body).hexdigest(), len(self.body), self.destinationPath,
      progress.item(len(self.body), "downloading probe"))

  def retryWarnings(self, logged):
    return [line.split(" failed (")[0] for line in logged.output]

  def testOneResetIsRetriedWithAWarningAndTheDownloadCompletes(self):
    with localWebServer(["reset", "serve"], self.body) as (url, requests):
      with self.assertLogs("comfyuiClient.toolingSync", "WARNING") as logged:
        self.download(url)
    self.assertEqual((len(requests), self.destinationPath.read_bytes(), self.progress, self.retryWarnings(logged)),
      (2, self.body, [], [f"WARNING:comfyuiClient.toolingSync:{url}: attempt 1 of 3"]))

  def testOneServerErrorIsRetriedWithAWarningAndTheDownloadCompletes(self):
    with localWebServer(["serverError", "serve"], self.body) as (url, requests):
      with self.assertLogs("comfyuiClient.toolingSync", "WARNING") as logged:
        self.download(url)
    self.assertEqual((len(requests), self.destinationPath.read_bytes(), self.retryWarnings(logged)),
      (2, self.body, [f"WARNING:comfyuiClient.toolingSync:{url}: attempt 1 of 3"]))

  def testABodyCutShortIsRetriedAndProgressDoesNotFallBack(self):
    with localWebServer(["short", "serve"], self.body) as (url, requests):
      with self.assertLogs("comfyuiClient.toolingSync", "WARNING") as logged:
        self.download(url)
    self.assertEqual((len(requests), self.destinationPath.read_bytes(), self.progress, self.retryWarnings(logged)),
      (2, self.body, [(500, 1000, "downloading probe")], [f"WARNING:comfyuiClient.toolingSync:{url}: attempt 1 of 3"]))

  def testAResponseThatIsNotHTTPFailsAtOnceNamingIt(self):
    with localWebServer(["garbage"], self.body) as (url, requests):
      with self.assertRaises(SyncError) as raised:
        self.download(url)
    self.assertEqual((len(requests), str(raised.exception)),
      (1, f"{url}: download failed: BadStatusLine('NOT HTTP\\r\\n')"))

  def testAMalformedContentLengthIsRefusedAtOnce(self):
    with localWebServer(["badLength"], self.body) as (url, requests):
      with self.assertRaises(SyncError) as raised:
        self.download(url)
    self.assertEqual((len(requests), str(raised.exception)), (1, f"{url}: the server announces 1e3 bytes, pinned 1000"))

  def testResetsOnEveryAttemptFailAfterThreeAttemptsNamingTheReason(self):
    with localWebServer(["reset"], self.body) as (url, requests):
      with self.assertRaises(SyncError) as raised, self.assertLogs("comfyuiClient.toolingSync", "WARNING") as logged:
        self.download(url)
    self.assertEqual((len(requests), self.retryWarnings(logged)), (3, [
      f"WARNING:comfyuiClient.toolingSync:{url}: attempt 1 of 3", f"WARNING:comfyuiClient.toolingSync:{url}: attempt 2 of 3"]))
    self.assertRegex(str(raised.exception), rf"^{re.escape(url)}: download failed after 3 attempts: ConnectionResetError\(")

  def testMissingFileFailsAtOnce(self):
    with localWebServer(["missing"], self.body) as (url, requests):
      with self.assertRaises(SyncError) as raised:
        self.download(url)
    self.assertEqual((len(requests), str(raised.exception)), (1, f"{url}: download failed: <HTTPError 404: 'Not Found'>"))


if __name__ == "__main__":
  unittest.main()
