"""The real server on the real pinned ComfyUI and GPU: the repository's packages, manifest, custom nodes, and
comfyPaths.yaml staged into a temp folder and run over stdio with comfyuiRoot set to the real install and LOCALAPPDATA
set to a temp folder holding a copy of the real machine profile, so logs and counters are the test's own while outputs
land in the real ComfyUI\\output\\mcp."""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import anyio.from_thread
import numpy
from mcp import Client, StdioServerParameters
from PIL import Image

from comfyuiClient import toolingLayout, toolingManifest, toolingStatus, windowsProcesses, workflowGraphs

seamPercentile = 90
tilingSeamRatio = 1.5
callTimeoutSeconds = 1800
edgeBorderPixels = 4
edgeInteriorMargin = 64


def requiredEnvironment(name):
  value = os.environ.get(name)
  if not value:
    raise RuntimeError(f"the live tests need the {name} environment variable")
  return Path(value)


realRoot = requiredEnvironment("comfyuiRoot")
realProfilePath = requiredEnvironment("LOCALAPPDATA") / "comfyui" / "machineProfile.json"
manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
modelFiles = workflowGraphs.modelFiles(manifest["models"])
realLayout = toolingLayout.ToolingLayout(comfyuiRoot=realRoot, stateRoot=realProfilePath.parent)


def requireLiveConditions():
  """Fail loudly unless the real root has its pins installed, a machine profile exists, and no ComfyUI runs."""
  status = toolingStatus.getToolingStatus(realLayout, manifest)
  notInstalled = [key for key, entry in status["models"]["pinned"].items() if entry["state"] != "installed"]
  if status["comfyui"]["state"] != "installed" or notInstalled:
    raise RuntimeError(f"the live tests need {realRoot} installed with every pin; it is {status['comfyui']['state']} "
      f"and {notInstalled} are not installed")
  if not realProfilePath.is_file():
    raise RuntimeError(f"the live tests need a machine profile at {realProfilePath}; run profileMachine")
  running = windowsProcesses.findComfyUIProcesses()
  if running:
    raise RuntimeError(f"the live tests refuse to run while a ComfyUI runs: {running}")


def seamRatios(rgb):
  """zonewright's seam measure: how much opposite edges differ, across x then y, against the 90th percentile of how
  much neighbouring columns (rows) differ inside the image."""
  ratios = []
  for axis in (1, 0):
    neighbors = numpy.abs(numpy.diff(rgb, axis=axis)).mean(axis=(0 if axis == 1 else 1, 2))
    typical = float(numpy.percentile(neighbors, seamPercentile))
    edge = float(numpy.abs(numpy.take(rgb, 0, axis=axis) - numpy.take(rgb, -1, axis=axis)).mean())
    ratios.append(round(edge / typical, 2) if typical > 1e-6 else None)
  return ratios


def imageSeamRatios(path):
  with Image.open(path) as image:
    return seamRatios(numpy.asarray(image.convert("RGB"), dtype=numpy.float64) / 255)


def edgeErrorRatios(sourcePath, outputPath):
  """How far a VAE round trip misses the source along the left, right, top, and bottom 4 px, against the interior."""
  with Image.open(sourcePath) as source, Image.open(outputPath) as output:
    error = numpy.abs(numpy.asarray(output.convert("RGB"), dtype=numpy.float64)
      - numpy.asarray(source.convert("RGB"), dtype=numpy.float64)).mean(axis=2) / 255
  interior = error[edgeInteriorMargin:-edgeInteriorMargin, edgeInteriorMargin:-edgeInteriorMargin].mean()
  border = edgeBorderPixels
  return [round(float(side.mean() / interior), 3) for side in (error[:, :border], error[:, -border:], error[:border],
    error[-border:])]


def periodicTexture(side, seed):
  """Coloured noise that wraps exactly: a random spectrum on integer frequencies, low-passed and inverted."""
  random = numpy.random.default_rng(seed)
  spectrum = random.normal(size=(side, side, 3)) + 1j * random.normal(size=(side, side, 3))
  frequencies = numpy.fft.fftfreq(side) * side
  lowPass = 1 / (1 + (numpy.hypot(frequencies[:, None], frequencies[None, :]) / 24) ** 2)
  field = numpy.real(numpy.fft.ifft2(spectrum * lowPass[..., None], axes=(0, 1)))
  low, high = field.min(axis=(0, 1)), field.max(axis=(0, 1))
  return Image.fromarray(((field - low) / (high - low) * 255).round().astype(numpy.uint8), "RGB")


def roundTripWorkflow(isTiledEncode):
  """The SDXL VAE's encode of image 0, through the seamless VAE or the plain one, decoded by the seamless VAE."""
  node = workflowGraphs.node
  return {
    "checkpoint": node("CheckpointLoaderSimple", ckpt_name=modelFiles["sdxlBase"]),
    "tileVAE": node("SeamlessTilingVAE", vae=["checkpoint", 2]),
    "load": node("LoadImage", image="$image0"),
    "encode": node("VAEEncode", pixels=["load", 0], vae=["tileVAE", 0] if isTiledEncode else ["checkpoint", 2]),
    "decode": node("VAEDecode", samples=["encode", 0], vae=["tileVAE", 0]),
    "save": node("SaveImage", images=["decode", 0], filename_prefix="replacedByRunWorkflow"),
  }


def textureWorkflow(seed, isTiled, size=1024, steps=20):
  graph = workflowGraphs.sdxlTextureGraph(modelFiles, "seamless tileable texture of mossy cobblestones, top-down, even "
    "lighting", "seams, border, frame, text, watermark, perspective, horizon, strong shadows, vignette", size, seed, steps,
    6.5, "replacedByRunWorkflow")
  if isTiled:
    return graph
  del graph["tileModel"], graph["tileVAE"]
  graph["sampler"]["inputs"]["model"] = ["checkpoint", 0]
  graph["decode"]["inputs"]["vae"] = ["checkpoint", 2]
  return graph


def touch(path):
  state = path.stat()
  os.utime(path, ns=(state.st_atime_ns, state.st_mtime_ns + 2_000_000_000))


class LiveServer:
  """One server process for the life of a with block, called from synchronous tests through a blocking portal."""

  def __init__(self):
    self.folder = Path(tempfile.mkdtemp(prefix="comfyuiLive"))
    self.repositoryPath = self.folder / "repository"
    for package in ("comfyuiClient", "comfyuiMcp"):
      shutil.copytree(toolingLayout.repositoryFolder / "python" / package, self.repositoryPath / "python" / package,
        ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(toolingLayout.repositoryFolder / "customNodes", self.repositoryPath / "customNodes",
      ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("toolingManifest.json", "comfyPaths.yaml"):
      shutil.copyfile(toolingLayout.repositoryFolder / name, self.repositoryPath / name)
    self.localAppData = self.folder / "localAppData"
    (self.localAppData / "comfyui").mkdir(parents=True)
    shutil.copyfile(realProfilePath, self.localAppData / "comfyui" / "machineProfile.json")
    self.parameters = StdioServerParameters(command=sys.executable, args=["-m", "comfyuiMcp"],
      cwd=str(self.repositoryPath / "python"), env={"comfyuiRoot": str(realRoot), "LOCALAPPDATA": str(self.localAppData),
      "SystemRoot": os.environ["SystemRoot"]})

  @property
  def nodeFilePath(self):
    return self.repositoryPath / "customNodes" / "comfyuiMcpNodes" / "__init__.py"

  @property
  def logFolder(self):
    return self.localAppData / "comfyui" / "logs"

  def __enter__(self):
    self.portalManager = anyio.from_thread.start_blocking_portal()
    self.portal = self.portalManager.__enter__()
    self.clientManager = self.portal.wrap_async_context_manager(Client(self.parameters))
    self.client = self.clientManager.__enter__()
    return self

  def __exit__(self, *exception):
    try:
      self.clientManager.__exit__(*exception)
    finally:
      self.portalManager.__exit__(*exception)
      deadline = time.monotonic() + 30
      while any(path.startswith(str(realRoot)) for _, path in windowsProcesses.findComfyUIProcesses()):
        if time.monotonic() > deadline:
          raise RuntimeError("the server's ComfyUI outlived it")
        time.sleep(0.5)
      shutil.rmtree(self.folder, ignore_errors=True)

  def callForImages(self, toolName, arguments=None):
    """(isError, the JSON result or error text, each image's (MIME type, base64 text), progress) of one call."""
    progress = []

    async def record(done, total, message):
      progress.append((done, total, message))

    result = self.portal.call(self.client.call_tool, toolName, arguments, callTimeoutSeconds, record)
    texts = [block.text for block in result.content if block.type == "text"]
    images = [(block.mime_type, block.data) for block in result.content if block.type == "image"]
    if len(texts) != 1:
      raise AssertionError(f"{toolName} returned {result.content}")
    payload = texts[0] if result.is_error else json.loads(texts[0])
    return result.is_error, payload, images, progress

  def call(self, toolName, arguments=None):
    """(isError, the JSON result or error text, the image count, progress) of one call."""
    isError, payload, images, progress = self.callForImages(toolName, arguments)
    return isError, payload, len(images), progress

  def runWorkflowCalls(self):
    path = self.logFolder / "runWorkflow.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
