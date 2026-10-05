"""The real server over stdio: comfyuiClient, comfyuiMcp, and a manifest staged into a temp folder and run as
python -m comfyuiMcp with its own comfyuiRoot and LOCALAPPDATA. Nothing in the server is replaced; the tests that
reach ComfyUI give it a fake portable whose main.py is the stub ComfyUI serving recorded 0.38 payloads, and the
finishing tools work on synthetic images in a temp folder."""
import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import anyio
import numpy
from mcp import Client, StdioServerParameters
from PIL import Image, ImageCms, PngImagePlugin

import comfyFixtures
import syntheticImages
from comfyuiClient import discDetection, imageOperations, toolingLayout, windowsProcesses, workflowGraphs

repositoryManifest = json.loads(toolingLayout.manifestPath.read_text(encoding="ascii"))
mebibyte = 1024 * 1024
waitingMessage = "waiting for another comfyui call"
savingWorkflow = {
  "image": {"class_type": "EmptyImage", "inputs": {"width": 64, "height": 64, "batch_size": 1, "color": 0}},
  "save": {"class_type": "SaveImage", "inputs": {"images": ["image", 0], "filename_prefix": "anything"}},
}
staleCodeRefusal = ("comfyui server code changed on disk since this server started ({}); reconnect with /mcp to load "
  "it")
benchmarkKeys = ["flux1VAE", "flux2VAE", "klein4B", "qwen3TextEncoder", "sdxlBase", "zImageTurbo"]
objectInformation = json.loads((Path(__file__).resolve().parent / "fixtures" / "objectInformation038.json").read_text(
  encoding="ascii"))
recordedJob = json.loads((Path(__file__).resolve().parent / "payloads" / "jobCompleted.json").read_text(encoding="ascii"))
recordedSeconds = round((recordedJob["execution_end_time"] - recordedJob["execution_start_time"]) / 1000, 1)
reviewRowPixels = 740
cutOutReference = {"opaqueShareMedian": 0.34, "opaqueShareP10P90": [0.13, 0.61], "partialShareMedian": 0.12}


class StagedServer:
  def __init__(self, folder):
    self.repositoryPath = folder / "repository"
    for package in ("comfyuiClient", "comfyuiMcp"):
      shutil.copytree(toolingLayout.repositoryFolder / "python" / package, self.repositoryPath / "python" / package,
        ignore=shutil.ignore_patterns("__pycache__"))
    self.manifestPath = self.repositoryPath / "toolingManifest.json"
    shutil.copyfile(toolingLayout.manifestPath, self.manifestPath)
    shutil.copytree(toolingLayout.repositoryFolder / "customNodes", self.repositoryPath / "customNodes",
      ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(toolingLayout.repositoryFolder / "comfyPaths.yaml", self.repositoryPath / "comfyPaths.yaml")
    self.localAppData = folder / "localAppData"
    self.comfyuiRoot = folder / "ComfyUI"
    self.environment = {"comfyuiRoot": str(self.comfyuiRoot), "LOCALAPPDATA": str(self.localAppData)}

  def parameters(self):
    return StdioServerParameters(command=sys.executable, args=["-m", "comfyuiMcp"], env=self.environment,
      cwd=str(self.repositoryPath / "python"))

  def session(self, steps):
    async def run():
      async with Client(self.parameters()) as client:
        return await steps(client)
    return anyio.run(run)

  def call(self, toolName, arguments=None):
    """(isError, text, progress) of one call in a fresh server process."""
    async def steps(client):
      return await callTool(client, toolName, arguments)
    return self.session(steps)

  def writeManifest(self, comfyuiPin, modelPins):
    self.manifestPath.unlink()
    comfyFixtures.writeManifest(self.repositoryPath, comfyuiPin, modelPins)

  def logLines(self, name="comfyui.log"):
    return (self.localAppData / "comfyui" / "logs" / name).read_text(encoding="utf-8").splitlines()

  @property
  def layout(self):
    return toolingLayout.ToolingLayout(comfyuiRoot=self.comfyuiRoot, stateRoot=self.localAppData / "comfyui")

  def writeMachineProfile(self, modelPins):
    """A current machine profile for these pins, on this machine's hardware, launching with no flags."""
    self.layout.stateRoot.mkdir(parents=True, exist_ok=True)
    self.layout.machineProfilePath.write_text(json.dumps({"profileFormat": 1, "comfyuiVersion": "0.38.0",
      "benchmarkModels": {key: modelPins[key]["sha256"] for key in benchmarkKeys},
      "hardware": windowsProcesses.hardwareFingerprint(), "launchFlags": [], "benchmarks": []}), encoding="utf-8")

  def startWithout(self, environment):
    return subprocess.run([sys.executable, "-m", "comfyuiMcp"], cwd=self.repositoryPath / "python",
      env={"SystemRoot": os.environ["SystemRoot"]} | environment, stdin=subprocess.DEVNULL, capture_output=True,
      encoding="utf-8", timeout=60)


async def callTool(client, toolName, arguments=None):
  progress = []

  async def recordProgress(done, total, message):
    progress.append((done, total, message))

  result = await client.call_tool(toolName, arguments, progress_callback=recordProgress)
  if len(result.content) != 1 or result.content[0].type != "text":
    raise AssertionError(f"{toolName} returned {result.content}")
  return result.is_error, result.content[0].text, progress


async def callImageTool(client, toolName, arguments):
  """(isError, the result dict or error text, (MIME type, image bytes) or None, progress) of a tool returning an image."""
  progress = []

  async def recordProgress(done, total, message):
    progress.append((done, total, message))

  result = await client.call_tool(toolName, arguments, progress_callback=recordProgress)
  if result.is_error:
    [error] = result.content
    return True, error.text, None, progress
  if [block.type for block in result.content] != ["image", "text"]:
    raise AssertionError(f"{toolName} returned {result.content}")
  image, text = result.content
  return False, json.loads(text.text), (image.mime_type, base64.b64decode(image.data)), progress


def decodedImage(data):
  """The image in data, loaded, with its format; it holds no file open."""
  image = Image.open(io.BytesIO(data))
  image.load()
  return image


def gradientImage(path, width, height):
  """An RGB image whose red rises 0-255 across and green down, saved with a text chunk and an sRGB profile."""
  columns = numpy.broadcast_to((numpy.arange(width) + 0.5) / width, (height, width))
  rows = numpy.broadcast_to(((numpy.arange(height) + 0.5) / height)[:, None], (height, width))
  pixels = numpy.stack([columns, rows, numpy.full((height, width), 0.5)], axis=2)
  information = PngImagePlugin.PngInfo()
  information.add_text("prompt", "{}")
  Image.fromarray(numpy.round(pixels * 255).astype(numpy.uint8), "RGB").save(path, pnginfo=information,
    icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
  return path


def buildLargeModelPin(folder, fileName, mebibytes, modelFolder):
  """A model of mebibytes MiB, written and hashed a MiB at a time, and its file:// pin."""
  digest = hashlib.sha256()
  block = b"m" * mebibyte
  with (folder / fileName).open("wb") as model:
    for _ in range(mebibytes):
      model.write(block)
      digest.update(block)
  return {"url": (folder / fileName).as_uri(), "sha256": digest.hexdigest(), "size": mebibytes * mebibyte,
    "folder": modelFolder, "license": "MIT"}


def touch(path):
  state = path.stat()
  os.utime(path, ns=(state.st_atime_ns, state.st_mtime_ns + 2_000_000_000))


def boundsOf(isInside):
  """(left, top, right, bottom) of the True pixels."""
  rows, columns = numpy.flatnonzero(isInside.any(axis=1)), numpy.flatnonzero(isInside.any(axis=0))
  return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


class ServerToolsTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.server = StagedServer(self.folder)

  def testStatusOnAMissingRootIsExact(self):
    isError, text, progress = self.server.call("getToolingStatus")
    self.assertEqual((isError, progress), (False, []))
    self.assertEqual(json.loads(text), {
      "comfyuiRoot": str(self.server.comfyuiRoot),
      "stateRoot": str(self.server.localAppData / "comfyui"),
      "comfyui": {"pinnedVersion": "0.38.0", "state": "missing"},
      "models": {
        "pinned": {
          "birefnet": {"folder": "background_removal", "file": "birefnet.safetensors", "license": "MIT", "state": "missing"},
          "flux1VAE": {"folder": "vae", "file": "ae.safetensors", "license": "Apache-2.0", "state": "missing"},
          "flux2VAE": {"folder": "vae", "file": "flux2-vae.safetensors", "license": "Apache-2.0", "state": "missing"},
          "klein4B": {"folder": "diffusion_models", "file": "flux-2-klein-4b.safetensors", "license": "Apache-2.0",
            "state": "missing"},
          "qwen3TextEncoder": {"folder": "text_encoders", "file": "qwen_3_4b.safetensors", "license": "Apache-2.0",
            "state": "missing"},
          "sdxlBase": {"folder": "checkpoints", "file": "sd_xl_base_1.0.safetensors",
            "license": "CreativeML-OpenRAIL++-M", "state": "missing"},
          "zImageTurbo": {"folder": "diffusion_models", "file": "z_image_turbo_bf16.safetensors",
            "license": "Apache-2.0", "state": "missing"},
        },
        "unpinned": [],
        "interruptedDownloads": [],
        "extraModelPathsYAML": False,
      },
      "machineProfile": {"state": "missing", "reasons": ["no machine profile"]},
      "process": {"state": "notStarted"},
      "jobs": {"count": 0, "bytes": 0},
      "runWorkflow": {"calls": 0, "logFiles": []},
    })

  def testEachToolAdvertisesExactlyItsArguments(self):
    async def steps(client):
      return {tool.name: tool.input_schema for tool in (await client.list_tools()).tools}

    noArguments = {name: {"type": "object", "properties": {}, "title": f"{name}Arguments", "additionalProperties": False}
      for name in ("getToolingStatus", "syncTooling", "profileMachine", "stopComfyUI")}
    nullableInteger = {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": None}
    nullableNumber = {"anyOf": [{"type": "number"}, {"type": "null"}], "default": None}
    nullableString = {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None}
    surface = {"enum": ["ground", "wall", "roof", "trim"], "title": "Surface", "type": "string"}
    optionalTiling = {"anyOf": [{"enum": ["both", "horizontal"], "type": "string"}, {"type": "null"}], "default": None,
      "title": "Tiling"}
    overwrite = {"default": False, "title": "Overwrite", "type": "boolean"}
    self.assertEqual(self.server.session(steps), noArguments | {
      "generateImages": {"type": "object", "$defs": {"PromptEntry": {"additionalProperties": False, "properties": {
        "label": {"title": "Label", "type": "string"}, "prompt": {"title": "Prompt", "type": "string"},
        "startImage": nullableString | {"title": "Startimage"}, "likeness": nullableNumber | {"title": "Likeness"}},
        "required": ["label", "prompt"], "title": "PromptEntry", "type": "object"}}, "properties": {
        "model": {"enum": ["zImage", "klein"], "title": "Model", "type": "string"},
        "prompts": {"items": {"$ref": "#/$defs/PromptEntry"}, "title": "Prompts", "type": "array"},
        "variants": {"default": 2, "title": "Variants", "type": "integer"}, "seed": nullableInteger | {"title": "Seed"},
        "width": {"default": 1024, "title": "Width", "type": "integer"},
        "height": {"default": 1024, "title": "Height", "type": "integer"}, "steps": nullableInteger | {"title": "Steps"},
        "references": {"default": [], "items": {"type": "string"}, "title": "References", "type": "array"}},
        "required": ["model", "prompts"], "title": "generateImagesArguments", "additionalProperties": False},
      "exportImage": {"type": "object", "properties": {"source": {"title": "Source", "type": "string"},
        "destination": {"title": "Destination", "type": "string"}, "width": {"title": "Width", "type": "integer"},
        "height": {"title": "Height", "type": "integer"}, "focusX": {"default": 0.5, "title": "Focusx", "type": "number"},
        "focusY": {"default": 0.5, "title": "Focusy", "type": "number"}, "quality": nullableInteger | {"title": "Quality"},
        "overwrite": {"default": False, "title": "Overwrite", "type": "boolean"}},
        "required": ["source", "destination", "width", "height"], "title": "exportImageArguments",
        "additionalProperties": False},
      "cutMedallion": {"type": "object", "properties": {"source": {"title": "Source", "type": "string"},
        "destinations": {"items": {"type": "string"}, "title": "Destinations", "type": "array"},
        "size": {"default": 128, "title": "Size", "type": "integer"}, "circle": {"anyOf": [{"items": {"type": "number"},
        "type": "array"}, {"type": "null"}], "default": None, "title": "Circle"},
        "margin": {"default": 1, "title": "Margin", "type": "integer"},
        "overwrite": {"default": False, "title": "Overwrite", "type": "boolean"}},
        "required": ["source", "destinations"], "title": "cutMedallionArguments", "additionalProperties": False},
      "cutOut": {"type": "object", "properties": {"source": {"title": "Source", "type": "string"},
        "destination": {"title": "Destination", "type": "string"},
        "alpha": {"enum": ["backgroundRemoval", "maxChannel"], "title": "Alpha", "type": "string"},
        "box": {"anyOf": [{"items": {"type": "integer"}, "type": "array"}, {"type": "null"}], "default": None,
        "title": "Box"}, "anchor": {"anyOf": [{"enum": ["center", "bottom"], "type": "string"}, {"type": "null"}],
        "default": None, "title": "Anchor"},
        "margin": {"default": 0, "title": "Margin", "type": "integer"},
        "alphaThreshold": {"anyOf": [{"type": "number"}, {"type": "null"}], "default": None, "title": "Alphathreshold"},
        "quality": nullableInteger | {"title": "Quality"},
        "overwrite": {"default": False, "title": "Overwrite", "type": "boolean"}},
        "required": ["source", "destination", "alpha"], "title": "cutOutArguments", "additionalProperties": False},
      "reviewIcons": {"type": "object", "properties": {"paths": {"items": {"type": "string"}, "title": "Paths",
        "type": "array"}, "sizes": {"default": [20, 28, 32, 46, 48], "items": {"type": "integer"}, "title": "Sizes",
        "type": "array"}, "backgrounds": {"default": ["#000000", "#ffffff"], "items": {"type": "string"},
        "title": "Backgrounds", "type": "array"}}, "required": ["paths"], "title": "reviewIconsArguments",
        "additionalProperties": False},
      "generateTextures": {"type": "object", "$defs": {"TexturePromptEntry": {"additionalProperties": False,
        "properties": {"label": {"title": "Label", "type": "string"}, "prompt": {"title": "Prompt", "type": "string"},
        "startImage": nullableString | {"title": "Startimage"}, "likeness": nullableNumber | {"title": "Likeness"}},
        "required": ["label", "prompt"], "title": "TexturePromptEntry", "type": "object"}}, "properties": {
        "surface": surface, "prompts": {"items": {"$ref": "#/$defs/TexturePromptEntry"}, "title": "Prompts",
        "type": "array"}, "variants": {"default": 2, "title": "Variants", "type": "integer"},
        "seed": nullableInteger | {"title": "Seed"}, "tiling": optionalTiling,
        "aspect": {"anyOf": [{"enum": ["4:1", "2:1"], "type": "string"}, {"type": "null"}], "default": None,
        "title": "Aspect"}, "steps": {"default": 30, "title": "Steps", "type": "integer"},
        "cfg": {"default": 6.5, "title": "Cfg", "type": "number"},
        "negativePrompt": nullableString | {"title": "Negativeprompt"},
        "worldUnitsPerRepeat": nullableNumber | {"title": "Worldunitsperrepeat"}},
        "required": ["surface", "prompts"], "title": "generateTexturesArguments", "additionalProperties": False},
      "finishTexture": {"type": "object", "properties": {"source": {"title": "Source", "type": "string"},
        "destination": {"title": "Destination", "type": "string"}, "surface": surface,
        "width": {"default": 256, "title": "Width", "type": "integer"}, "tiling": optionalTiling,
        "guide": {"default": [], "items": {"type": "string"}, "title": "Guide", "type": "array"},
        "brightness": nullableNumber | {"title": "Brightness"}, "contrast": nullableNumber | {"title": "Contrast"},
        "saturation": nullableNumber | {"title": "Saturation"},
        "largeScaleStd": nullableNumber | {"title": "Largescalestd"},
        "worldUnitsPerRepeat": nullableNumber | {"title": "Worldunitsperrepeat"}, "overwrite": overwrite},
        "required": ["source", "destination", "surface"], "title": "finishTextureArguments",
        "additionalProperties": False},
      "deriveNormalMap": {"type": "object", "properties": {"texture": {"title": "Texture", "type": "string"},
        "destination": {"title": "Destination", "type": "string"},
        "rmsTilt": {"default": 0.13, "title": "Rmstilt", "type": "number"},
        "blurSigma": {"default": 0, "title": "Blursigma", "type": "number"},
        "tiling": {"default": "both", "enum": ["both", "horizontal"], "title": "Tiling", "type": "string"},
        "overwrite": overwrite}, "required": ["texture", "destination"], "title": "deriveNormalMapArguments",
        "additionalProperties": False},
      "stitchTransition": {"type": "object", "properties": {"ownTexture": {"title": "Owntexture", "type": "string"},
        "neighborTexture": {"title": "Neighbortexture", "type": "string"},
        "destination": {"title": "Destination", "type": "string"},
        "style": {"default": "soft", "enum": ["soft", "hard"], "title": "Style", "type": "string"},
        "boundary": {"default": 0.5, "title": "Boundary", "type": "number"},
        "wander": {"default": 0.15, "title": "Wander", "type": "number"}, "ramp": nullableNumber | {"title": "Ramp"},
        "seed": {"default": 0, "title": "Seed", "type": "integer"},
        "worldUnitsPerRepeat": nullableNumber | {"title": "Worldunitsperrepeat"}, "overwrite": overwrite},
        "required": ["ownTexture", "neighborTexture", "destination"], "title": "stitchTransitionArguments",
        "additionalProperties": False},
      "describeNodes": {"type": "object", "properties": {"classTypes": {"items": {"type": "string"},
        "title": "Classtypes", "type": "array"}}, "required": ["classTypes"], "title": "describeNodesArguments",
        "additionalProperties": False},
      "runWorkflow": {"type": "object", "properties": {"workflow": {"additionalProperties": True, "title": "Workflow",
        "type": "object"}, "images": {"default": [], "items": {"type": "string"}, "title": "Images", "type": "array"},
        "timeoutSeconds": {"default": 600, "title": "Timeoutseconds", "type": "integer"}}, "required": ["workflow"],
        "title": "runWorkflowArguments", "additionalProperties": False},
    })

  def testStopComfyUIWithNothingRunningSaysNotStarted(self):
    self.assertEqual(self.server.call("stopComfyUI"), (False, json.dumps({"state": "notStarted"}, indent=2), []))

  def testComfyUIToolsOnAMissingRootSayRunSyncToolingAndRunWorkflowIsStillLoggedAndCounted(self):
    sourcePath = self.folder / "crystal.png"
    Image.new("RGB", (64, 64), (200, 30, 40)).save(sourcePath)
    calls = (("describeNodes", {"classTypes": ["KSampler"]}), ("runWorkflow", {"workflow": savingWorkflow}),
      ("profileMachine", None), ("generateImages", {"model": "zImage", "prompts": [{"label": "hero", "prompt": "a hill"}]}),
      ("cutOut", {"source": str(sourcePath), "destination": str(self.folder / "cut.png"), "alpha": "backgroundRemoval"}))

    async def steps(client):
      return ([await callTool(client, name, arguments) for name, arguments in calls],
        json.loads((await callTool(client, "getToolingStatus"))[1])["runWorkflow"])

    refusal = f"ComfyUI at {self.server.comfyuiRoot} is missing; run syncTooling"
    self.assertEqual(self.server.session(steps), ([(True, f"Error executing tool {name}: {refusal}", [])
      for name, _ in calls], {"calls": 1, "logFiles": ["runWorkflow.log"]}))
    self.assertEqual([json.loads(line) for line in self.server.logLines("runWorkflow.log")],
      [{"workflow": savingWorkflow, "images": []}])

  def testComfyUIToolsWithoutAMachineProfileSayRunProfileMachine(self):
    comfyFixtures.buildPortableTree(self.server.comfyuiRoot, "0.38.0")
    isError, text, _ = self.server.call("runWorkflow", {"workflow": savingWorkflow})
    self.assertEqual((isError, text), (True, "Error executing tool runWorkflow: Machine profile is missing or stale (no "
      "machine profile); run profileMachine"))

  def testAGraphsPinnedModelThatIsMissingOrTheWrongSizeIsRefusedNamingItsState(self):
    comfyFixtures.buildPortableTree(self.server.comfyuiRoot, "0.38.0")
    workflow = savingWorkflow | {"checkpoint": {"class_type": "CheckpointLoaderSimple",
      "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}}}

    async def steps(client):
      missing = await callTool(client, "runWorkflow", {"workflow": workflow})
      (self.server.layout.modelsFolder / "checkpoints" / "sd_xl_base_1.0.safetensors").write_bytes(b"x" * 10)
      return [missing, await callTool(client, "runWorkflow", {"workflow": workflow})]

    advice = "getToolingStatus says why, and syncTooling installs missing models"
    self.assertEqual(self.server.session(steps), [
      (True, f"Error executing tool runWorkflow: model sdxlBase is missing; {advice}", []),
      (True, f"Error executing tool runWorkflow: model sdxlBase is sizeMismatch; {advice}", []),
    ])

  def testRunWorkflowAndDescribeNodesRefuseBadArgumentsBeforeAnythingRuns(self):
    image = str(self.folder / "image.png")
    cases = [
      ("runWorkflow", {"workflow": {}}, "workflow node count is 0; it must be 1-200"),
      ("runWorkflow", {"workflow": {"empty": {"class_type": "EmptyImage", "inputs": {}}}}, "workflow has no SaveImage or "
        "SaveImageAdvanced node; outputs are files in the job folder"),
      ("runWorkflow", {"workflow": {"save": {"class_type": "SaveImage"}}}, "workflow node 'save' must be an object with "
        "class_type and inputs (and optionally _meta)"),
      ("runWorkflow", {"workflow": {"9:1": {"class_type": "SaveImage", "inputs": {}}}}, "save node ID '9:1' names its "
        "files, so it must match [A-Za-z0-9_-]{1,64}"),
      ("runWorkflow", {"workflow": savingWorkflow | {"load": {"class_type": "LoadImage", "inputs": {"image": "$image1"}}},
        "images": [image]}, "workflow uses $image1 but images has 1 entries"),
      ("runWorkflow", {"workflow": savingWorkflow, "images": [image]}, "images [0] have no $imageN input in the workflow"),
      ("runWorkflow", {"workflow": savingWorkflow, "images": [image] * 9}, "images count is 9; it must be 0-8"),
      ("runWorkflow", {"workflow": savingWorkflow, "timeoutSeconds": 10}, "timeoutSeconds is 10; it must be 30-1500"),
      ("describeNodes", {"classTypes": []}, "classTypes count is 0; it must be 1-20"),
      ("describeNodes", {"classTypes": ["KSampler", "KSampler"]}, "classTypes ['KSampler', 'KSampler'] repeats a class"),
    ]

    async def steps(client):
      return [await callTool(client, name, arguments) for name, arguments, _ in cases]

    self.assertEqual(self.server.session(steps), [(True, f"Error executing tool {name}: {reason}", [])
      for name, _, reason in cases])
    self.assertFalse((self.server.localAppData / "comfyui" / "logs" / "runWorkflow.log").exists())

  def testImageToolsRefuseBadArgumentsBeforeAnythingRuns(self):
    image = str(self.folder / "image.png")
    prompt = {"label": "gear", "prompt": "a cog"}
    cases = [
      ("generateImages", {"model": "zImage", "prompts": []}, "prompts count is 0; it must be 1-16"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "variants": 9}, "variants is 9; it must be 1-8"),
      ("generateImages", {"model": "zImage", "prompts": [prompt | {"label": f"gear{index}"} for index in range(5)],
        "variants": 4}, "prompts x variants is 5x4 = 20; it must be at most 16"),
      ("generateImages", {"model": "zImage", "prompts": [prompt | {"label": "Gear"}]}, "label 'Gear' names files, so it "
        "must match [a-z][A-Za-z0-9]{0,47}"),
      ("generateImages", {"model": "zImage", "prompts": [prompt, prompt]}, "labels ['gear', 'gear'] repeat a label"),
      ("generateImages", {"model": "zImage", "prompts": [prompt | {"prompt": "   "}]}, "prompt gear length is 0; it "
        "must be 1-2000"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "width": 240}, "width is 240; it must be 256-2048"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "height": 520}, "height is 520; it must be a multiple "
        "of 16"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "width": 2048, "height": 2048}, "width x height is "
        "2048x2048 = 4194304 pixels; it must be at most 2097152"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "steps": 3}, "steps for zImage is 3; it must be 4-30"),
      ("generateImages", {"model": "klein", "prompts": [prompt], "steps": 13}, "steps for klein is 13; it must be 2-12"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "references": [image]}, "references are for klein; "
        "zImage takes none"),
      ("generateImages", {"model": "zImage", "prompts": [prompt | {"startImage": image}]}, "startImage is for klein; "
        "zImage takes none"),
      ("generateImages", {"model": "klein", "prompts": [prompt | {"likeness": 0.5}]}, "prompt gear: likeness is for a "
        "startImage"),
      ("generateImages", {"model": "klein", "prompts": [prompt | {"startImage": image, "likeness": 0.95}]}, "prompt gear "
        "likeness is 0.95; it must be 0-0.9"),
      ("generateImages", {"model": "klein", "prompts": [prompt], "references": [image] * 4}, "references count is 4; it "
        "must be 0-3"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "seed": 2 ** 48 - 1}, "seed is 281474976710655; with "
        "2 variants it must be 0-281474976710654, since variant k uses seed + k"),
      ("generateImages", {"model": "zImage", "prompts": [prompt], "seed": -1, "variants": 1}, "seed is -1; with 1 "
        "variants it must be 0-281474976710655, since variant k uses seed + k"),
      ("exportImage", {"source": image, "destination": image, "width": 8, "height": 64}, "width is 8; it must be "
        "16-4096"),
      ("exportImage", {"source": image, "destination": image, "width": 64, "height": 64, "focusY": 1.5}, "focusY is 1.5; "
        "it must be 0-1"),
      ("exportImage", {"source": image, "destination": image, "width": 64, "height": 64, "quality": 40}, "quality is "
        "40; it must be 50-100"),
      ("cutMedallion", {"source": image, "destinations": []}, "destinations count is 0; it must be 1-4"),
      ("cutMedallion", {"source": image, "destinations": [image], "size": 300}, "size is 300; it must be 16-256"),
      ("cutMedallion", {"source": image, "destinations": [image], "size": 16, "margin": 5}, "margin is 5; for size 16 "
        "it must be at most 4"),
      ("cutMedallion", {"source": image, "destinations": [image], "circle": [1, 2]}, "circle [1.0, 2.0] must be "
        "[cx, cy, r]"),
      ("reviewIcons", {"paths": []}, "paths count is 0; it must be 1-10"),
      ("reviewIcons", {"paths": [image] * 11, "sizes": [8]}, "paths count is 11; it must be 1-10"),
      ("reviewIcons", {"paths": [image], "sizes": [20, 20]}, "sizes [20, 20] repeat a size"),
      ("reviewIcons", {"paths": [image], "sizes": [300]}, "size is 300; it must be 8-256"),
      ("reviewIcons", {"paths": [image], "backgrounds": ["black"]}, "background 'black' must be #rrggbb"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "box": [100]}, "box [100] must be "
        "[width, height]"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "box": [8, 64]}, "box width is 8; it must "
        "be 16-4096"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "box": [64, 5000]}, "box height is "
        "5000; it must be 16-4096"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "anchor": "bottom"}, "anchor bottom "
        "places the subject in a box; pass box or leave anchor out"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "margin": 600}, "margin is 600; it must "
        "be 0-512"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "box": [64, 32], "margin": 16}, "margin "
        "is 16; for box [64, 32] it must be at most 15"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "alphaThreshold": 0.99}, "alphaThreshold "
        "is 0.99; it must be 0.05-0.95"),
      ("cutOut", {"source": image, "destination": image, "alpha": "maxChannel", "quality": 101}, "quality is 101; it "
        "must be 50-100"),
      ("generateTextures", {"surface": "ground", "prompts": []}, "prompts count is 0; it must be 1-16"),
      ("generateTextures", {"surface": "wall", "prompts": [prompt], "aspect": "2:1"}, "aspect is for trim; wall textures "
        "generate at 1024x1024"),
      ("generateTextures", {"surface": "ground", "prompts": [prompt], "steps": 5}, "steps is 5; it must be 10-60"),
      ("generateTextures", {"surface": "ground", "prompts": [prompt], "cfg": 12.5}, "cfg is 12.5; it must be 1-12"),
      ("generateTextures", {"surface": "ground", "prompts": [prompt | {"likeness": 0.5}]}, "prompt gear: likeness is "
        "for a startImage"),
      ("generateTextures", {"surface": "ground", "prompts": [prompt | {"startImage": image, "likeness": 0.95}]},
        "prompt gear likeness is 0.95; it must be 0-0.9"),
      ("generateTextures", {"surface": "ground", "prompts": [prompt], "negativePrompt": "  "}, "negativePrompt length "
        "is 0; it must be 1-2000"),
      ("generateTextures", {"surface": "ground", "prompts": [prompt], "worldUnitsPerRepeat": 0.5}, "worldUnitsPerRepeat "
        "is 0.5; it must be 1-1000"),
      ("finishTexture", {"source": image, "destination": image, "surface": "ground", "width": 300, "brightness": 0.25},
        "width is 300; it must be a power of two, 16-1024"),
      ("finishTexture", {"source": image, "destination": image, "surface": "ground", "width": 2048, "brightness": 0.25},
        "width is 2048; it must be a power of two, 16-1024"),
      ("finishTexture", {"source": image, "destination": image, "surface": "ground", "guide": [image] * 17},
        "guide count is 17; it must be 0-16"),
      ("finishTexture", {"source": image, "destination": image, "surface": "ground", "brightness": 0.95},
        "brightness is 0.95; it must be 0.05-0.9"),
      ("finishTexture", {"source": image, "destination": image, "surface": "ground", "brightness": 0.25,
        "largeScaleStd": 0.1}, "largeScaleStd is 0.1; it must be 0.004-0.08"),
      ("finishTexture", {"source": image, "destination": image, "surface": "wall"}, "brightness is required without a "
        "guide; the README's material table gives EQ's values"),
      ("deriveNormalMap", {"texture": image, "destination": image, "rmsTilt": 0.5}, "rmsTilt is 0.5; it must be "
        "0.02-0.4"),
      ("deriveNormalMap", {"texture": image, "destination": image, "blurSigma": 2.5}, "blurSigma is 2.5; it must be "
        "0-2"),
      ("stitchTransition", {"ownTexture": image, "neighborTexture": image, "destination": image, "boundary": 0.8},
        "boundary is 0.8; it must be 0.3-0.7"),
      ("stitchTransition", {"ownTexture": image, "neighborTexture": image, "destination": image, "wander": 0.3},
        "wander is 0.3; it must be 0-0.25"),
      ("stitchTransition", {"ownTexture": image, "neighborTexture": image, "destination": image, "style": "hard",
        "ramp": 0.2}, "ramp is for style soft; a hard border has a 2 px fringe"),
      ("stitchTransition", {"ownTexture": image, "neighborTexture": image, "destination": image, "ramp": 0.05},
        "ramp is 0.05; it must be 0.1-0.6"),
      ("stitchTransition", {"ownTexture": image, "neighborTexture": image, "destination": image, "seed": -1},
        "seed is -1; it must be 0-2147483647"),
    ]

    async def steps(client):
      return [await callTool(client, name, arguments) for name, arguments, _ in cases]

    self.assertEqual(self.server.session(steps), [(True, f"Error executing tool {name}: {reason}", [])
      for name, _, reason in cases])

  def testAPromptEntryWithAnUnknownKeyIsRefused(self):
    isError, text, _ = self.server.call("generateImages", {"model": "zImage", "prompts": [{"label": "gear",
      "prompt": "a cog", "seed": 3}]})
    self.assertEqual((isError, text.splitlines()[:2]), (True, ["Error executing tool generateImages: 1 validation error "
      "for StrictArguments", "prompts.0.seed"]))

  def testUnknownArgumentsAreRefused(self):
    isError, text, _ = self.server.call("getToolingStatus", {"verbose": True})
    self.assertEqual((isError, text.splitlines()[:3]), (True, [
      "Error executing tool getToolingStatus: 1 validation error for StrictArguments",
      "verbose",
      "  Extra inputs are not permitted [type=extra_forbidden, input_value=True, input_type=bool]",
    ]))

  def testToolsRefuseOnceServerCodeChangesOnDisk(self):
    async def steps(client):
      before = await callTool(client, "getToolingStatus")
      touch(self.server.repositoryPath / "python" / "comfyuiClient" / "toolingStatus.py")
      return before[0], [await callTool(client, name) for name in ("getToolingStatus", "syncTooling")]

    isErrorBefore, after = self.server.session(steps)
    refusal = staleCodeRefusal.format("comfyuiClient/toolingStatus.py")
    self.assertEqual((isErrorBefore, after), (False, [
      (True, f"Error executing tool getToolingStatus: {refusal}", []),
      (True, f"Error executing tool syncTooling: {refusal}", []),
    ]))

  def testToolsRefuseOnceAServerModuleIsRenamedOnDisk(self):
    async def steps(client):
      before = await callTool(client, "getToolingStatus")
      modulePath = self.server.repositoryPath / "python" / "comfyuiClient" / "toolingLog.py"
      modulePath.rename(modulePath.with_name("toolingLogging.py"))
      return before[0], await callTool(client, "getToolingStatus")

    self.assertEqual(self.server.session(steps), (False, (True, "Error executing tool getToolingStatus: "
      f"{staleCodeRefusal.format('comfyuiClient/toolingLog.py')}", [])))

  def testADefectiveManifestIsReportedByBothToolsWithItsReason(self):
    self.server.writeManifest(repositoryManifest["comfyui"] | {"mirror": "x"}, {})

    async def steps(client):
      return [await callTool(client, name) for name in ("getToolingStatus", "syncTooling")]

    reason = ("toolingManifest.json: comfyui must have exactly the keys ['sha256', 'size', 'url', 'version'], found "
      "['mirror', 'sha256', 'size', 'url', 'version']")
    self.assertEqual(self.server.session(steps), [
      (True, f"Error executing tool getToolingStatus: {reason}", []),
      (True, f"Error executing tool syncTooling: {reason}", []),
    ])

  def testSyncInstallsTheRootReportsProgressAndLogsEachAction(self):
    archivePin = comfyFixtures.buildPortableArchive(self.folder, "0.38.0")
    sources = self.folder / "sources"
    sources.mkdir()
    modelPin = comfyFixtures.buildModelPin(sources, "birefnet.safetensors", b"b" * 500, "background_removal")
    self.server.writeManifest(archivePin, {"birefnet": modelPin})
    isError, text, progress = self.server.call("syncTooling")
    result = json.loads(text)
    logLines = self.server.logLines()
    self.assertEqual((isError, result["actions"], result["status"]["comfyui"]["state"]), (False, [
      {"tool": "comfyui", "action": "installed", "version": "0.38.0"},
      {"tool": "model", "action": "downloaded", "key": "birefnet"},
    ], "installed"))
    self.assertEqual(progress, [(archivePin["size"], archivePin["size"] + 500, "extracting ComfyUI 0.38.0")])
    self.assertEqual([line.split(" ", 2)[2] for line in logLines if " sync " in line], [
      "INFO comfyuiClient.toolingSync sync {'tool': 'comfyui', 'action': 'installed', 'version': '0.38.0'}",
      "INFO comfyuiClient.toolingSync sync {'tool': 'model', 'action': 'downloaded', 'key': 'birefnet'}",
    ])

  def testASecondSyncWaitsForTheFirstToFinishAndSaysSo(self):
    comfyFixtures.buildPortableTree(self.server.comfyuiRoot, "0.38.0")
    sources = self.folder / "sources"
    sources.mkdir()
    modelPin = buildLargeModelPin(sources, "large.safetensors", 128, "checkpoints")
    shutil.copyfile(sources / "large.safetensors", self.server.comfyuiRoot / "ComfyUI" / "models" / "checkpoints" /
      "large.safetensors")
    self.server.writeManifest(repositoryManifest["comfyui"], {"large": modelPin})

    async def steps(client):
      events = []
      results = {}

      async def sync(name):
        async def record(done, total, message):
          events.append((name, done, total, message))

        result = await client.call_tool("syncTooling", None, progress_callback=record)
        results[name] = (result.is_error, json.loads(result.content[0].text)["actions"])

      async with anyio.create_task_group() as group:
        group.start_soon(sync, "one")
        group.start_soon(sync, "two")
      return events, results

    events, results = self.server.session(steps)
    waitingEvents = [event for event in events if event[3] == waitingMessage]
    self.assertIn(waitingEvents, ([("one", 0, None, waitingMessage)], [("two", 0, None, waitingMessage)]))
    second = waitingEvents[0][0]
    first = {"one": "two", "two": "one"}[second]
    verifying = [(step * 8 * mebibyte, 128 * mebibyte, "verifying large") for step in range(1, 16)]
    self.assertEqual([event for event in events if event[3] != waitingMessage],
      [(first, *report) for report in verifying] + [(second, *report) for report in verifying])
    self.assertEqual(results, {name: (False, [{"tool": "model", "action": "verified", "key": "large"}])
      for name in ("one", "two")})

  def testACancelledSyncStopsBeforeItsDownloadCompletesAndRemovesThePartialFile(self):
    comfyFixtures.buildPortableTree(self.server.comfyuiRoot, "0.38.0")
    sources = self.folder / "sources"
    sources.mkdir()
    self.server.writeManifest(repositoryManifest["comfyui"],
      {"large": buildLargeModelPin(sources, "large.safetensors", 512, "checkpoints")})

    async def steps(client):
      scope = anyio.CancelScope()
      cancelledProgress = []

      async def cancelOnFirstReport(done, total, message):
        cancelledProgress.append((done, total, message))
        scope.cancel()

      with scope:
        await client.call_tool("syncTooling", None, progress_callback=cancelOnFirstReport)
      isError, text, _ = await callTool(client, "syncTooling")
      return scope.cancelled_caught, cancelledProgress, isError, json.loads(text)["actions"]

    self.assertEqual(self.server.session(steps), (True, [(mebibyte, 512 * mebibyte, "downloading large")], False,
      [{"tool": "model", "action": "downloaded", "key": "large"}]))
    self.assertEqual([line.split(" ", 2)[2] for line in self.server.logLines() if "cancelled" in line],
      ["INFO comfyuiMcp.server syncTooling cancelled"])

  def testSyncOfABrokenRootFailsWithTheReason(self):
    self.server.comfyuiRoot.mkdir()
    isError, text, _ = self.server.call("syncTooling")
    self.assertEqual((isError, text), (True, f"Error executing tool syncTooling: ComfyUI at {self.server.comfyuiRoot} is "
      "broken (python_embeded\\python.exe is missing); syncTooling never changes the ComfyUI of an adopted root: a repair "
      "or a version change is done by hand, as the README describes"))

  def testMissingOrRelativeSettingsStopTheServerNamingThem(self):
    outcomes = [self.server.startWithout(environment) for environment in (
      {"LOCALAPPDATA": str(self.server.localAppData)},
      {"comfyuiRoot": str(self.server.comfyuiRoot)},
      {"LOCALAPPDATA": str(self.server.localAppData), "comfyuiRoot": "ComfyUI"},
    )]
    self.assertEqual([(outcome.returncode, outcome.stdout, outcome.stderr.strip()) for outcome in outcomes], [
      (1, "", "the comfyui MCP server needs the comfyuiRoot environment variable"),
      (1, "", "the comfyui MCP server needs the LOCALAPPDATA environment variable"),
      (1, "", "the comfyui MCP server needs the comfyuiRoot environment variable to be an absolute path, got 'ComfyUI'"),
    ])


class ServerFinishingTests(unittest.TestCase):
  """cutMedallion, exportImage, reviewIcons, and cutOut with maxChannel through the server on synthetic images; no
  ComfyUI is involved."""

  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.server = StagedServer(self.folder)
    self.coinPath = syntheticImages.saveImage(self.folder / "coin.png",
      syntheticImages.coin(512, (250.0, 262.0), 180.0, (12, 16)))
    for gender in ("male", "female"):
      (self.folder / gender).mkdir()
    self.destinations = [str(self.folder / gender / "gearKnight.png") for gender in ("male", "female")]

  def testCutMedallionWritesOneIconToEachDestinationAndReturnsAReview(self):
    async def steps(client):
      return await callImageTool(client, "cutMedallion", {"source": str(self.coinPath), "destinations": self.destinations})

    isError, result, (mimeType, review), _ = self.server.session(steps)
    written = [Path(path).read_bytes() for path in self.destinations]
    icon = decodedImage(written[0])
    alpha = numpy.asarray(icon)[..., 3]
    self.assertEqual((isError, result), (False, {"circle": [250.0, 262.0, 180.0], "residual": 0.11, "rimCoverage": 1.0,
      "size": 128, "bytes": len(written[0]), "destinations": self.destinations}))
    self.assertEqual((written[0] == written[1], icon.format, icon.mode, icon.size, icon.info), (True, "PNG", "RGBA",
      (128, 128), {}))
    # The disc's edge falls one pixel in, so alpha rises across the first two pixels of the middle row.
    self.assertEqual((int(alpha[0, 0]), int(alpha[127, 127]), int(alpha[64, 64]), bool(alpha[64, 0] < alpha[64, 1] < 255),
      int(alpha[64, 2])), (0, 0, 255, True, 255))
    self.assertEqual((mimeType, decodedImage(review).size), ("image/png", (512 + 8 + reviewRowPixels, 512)))

  def testCutMedallionHonoursAGivenCircleAndRefusesToReplaceUnlessAsked(self):
    async def steps(client):
      first = await callImageTool(client, "cutMedallion", {"source": str(self.coinPath),
        "destinations": self.destinations[:1], "circle": [250, 262, 150], "size": 64, "margin": 0})
      firstWritten = Path(self.destinations[0]).read_bytes()
      refused = await callImageTool(client, "cutMedallion", {"source": str(self.coinPath),
        "destinations": self.destinations[:1]})
      replaced = await callImageTool(client, "cutMedallion", {"source": str(self.coinPath),
        "destinations": self.destinations[:1], "overwrite": True})
      return first, firstWritten, refused, replaced

    first, firstWritten, refused, replaced = self.server.session(steps)
    icon = decodedImage(firstWritten)
    pixels = numpy.asarray(icon)
    expected = numpy.asarray(imageOperations.toImage(discDetection.cutDisc(imageOperations.readImage(self.coinPath),
      (250.0, 262.0, 150.0), 64, 0)))
    self.assertEqual((first[0], first[1]), (False, {"circle": [250.0, 262.0, 150.0], "residual": None,
      "rimCoverage": None, "size": 64, "bytes": len(firstWritten), "destinations": self.destinations[:1]}))
    self.assertEqual((icon.mode, icon.size, bool((pixels == expected).all()),
      round(float(pixels[..., 3].sum()) / 255 / (numpy.pi * 32 ** 2), 2)), ("RGBA", (64, 64), True, 1.0))
    self.assertEqual(refused[:2], (True, f"Error executing tool cutMedallion: destination {self.destinations[0]} exists; "
      "pass overwrite=true to replace it"))
    replacedBytes = Path(self.destinations[0]).read_bytes()
    self.assertEqual((replaced[0], decodedImage(replacedBytes).size), (False, (128, 128)))
    self.assertEqual([line.split(" ", 2)[2] for line in self.server.logLines() if "replaced" in line],
      [f"WARNING comfyuiClient.outputFiles replaced {self.destinations[0]} ({len(replacedBytes)} bytes)"])

  def testCutMedallionRefusesAnImageWithoutADiscAndACircleOutsideTheImage(self):
    flatPath = self.folder / "flat.png"
    Image.new("RGB", (256, 256), (120, 90, 40)).save(flatPath)

    async def steps(client):
      return [await callTool(client, "cutMedallion", {"source": source, "destinations": self.destinations[:1]} | extra)
        for source, extra in ((str(flatPath), {}), (str(self.coinPath), {"circle": [250, 262, 300]}),
        ("coin.png", {}))]

    self.assertEqual(self.server.session(steps), [
      (True, "Error executing tool cutMedallion: no clean disc: the image is all background; pass circle=[cx, cy, r] in "
        "source pixels", []),
      (True, "Error executing tool cutMedallion: the circle [250.0, 262.0, 300.0] does not lie inside the 512x512 image",
        []),
      (True, "Error executing tool cutMedallion: source path 'coin.png' must be absolute", []),
    ])
    self.assertEqual(list((self.folder / "male").iterdir()), [])

  def testExportImageCropsAroundTheFocusScalesDownAndWritesNoMetadata(self):
    sourcePath = gradientImage(self.folder / "hero.png", 800, 600)
    exports = [("hero.webp", {"width": 400, "height": 300}), ("left.png", {"width": 300, "height": 300, "focusX": 0.0}),
      ("right.jpg", {"width": 300, "height": 300, "focusX": 1.0, "quality": 95})]

    async def steps(client):
      return [await callImageTool(client, "exportImage", {"source": str(sourcePath),
        "destination": str(self.folder / name)} | extra) for name, extra in exports]

    results = self.server.session(steps)
    images = [decodedImage((self.folder / name).read_bytes()) for name, _ in exports]
    self.assertEqual([(isError, result) for isError, result, _, _ in results], [(False, {"path": str(self.folder / name),
      "width": extra["width"], "height": extra["height"], "bytes": (self.folder / name).stat().st_size, "scale": 0.5})
      for name, extra in exports])
    self.assertEqual([(image.format, image.size, sorted(set(image.info) & {"icc_profile", "exif", "xmp", "prompt"}))
      for image in images], [("WEBP", (400, 300), []), ("PNG", (300, 300), []), ("JPEG", (300, 300), [])])
    self.assertEqual(images[1].info, {})
    redEnds = [[int(numpy.asarray(image)[150, column, 0]) for column in (0, 299)] for image in images[1:]]
    self.assertEqual([[abs(value - expected) <= 2 for value, expected in zip(ends, target)]
      for ends, target in zip(redEnds, ([0, 191], [64, 255]))], [[True, True], [True, True]])
    self.assertEqual([(mimeType, decodedImage(preview).size) for _, _, (mimeType, preview), _ in results],
      [("image/jpeg", (400, 300)), ("image/jpeg", (300, 300)), ("image/jpeg", (300, 300))])

  def testExportImageKeepsTransparencyInPNGAndWebP(self):
    sourcePath = self.folder / "cutout.png"
    Image.fromarray(numpy.round(syntheticImages.coin(256, (128.0, 128.0), 100.0, None, ground=None) * 255).astype(
      numpy.uint8), "RGBA").save(sourcePath)

    async def steps(client):
      return [await callImageTool(client, "exportImage", {"source": str(sourcePath),
        "destination": str(self.folder / name), "width": 128, "height": 128}) for name in ("cutout2.png", "cutout.webp")]

    results = self.server.session(steps)
    images = [decodedImage((self.folder / name).read_bytes()) for name in ("cutout2.png", "cutout.webp")]
    self.assertEqual([isError for isError, _, _, _ in results], [False, False])
    self.assertEqual([(image.format, image.mode, image.getpixel((0, 0))[3], image.getpixel((127, 127))[3],
      image.getpixel((64, 64))[3]) for image in images], [("PNG", "RGBA", 0, 0, 255), ("WEBP", "RGBA", 0, 0, 255)])

  def testExportImageRefusesAnUpscaleTransparencyInJPEGAndQualityForPNG(self):
    sourcePath = gradientImage(self.folder / "hero.png", 800, 600)
    transparentPath = self.folder / "cutout.png"
    Image.new("RGBA", (64, 64), (10, 20, 30, 128)).save(transparentPath)
    cases = [
      ({"source": str(sourcePath), "destination": str(self.folder / "big.png"), "width": 1600, "height": 600},
        "exporting 800x600 to 1600x600 would upscale 2.00x; generate larger"),
      ({"source": str(transparentPath), "destination": str(self.folder / "cutout.jpg"), "width": 32, "height": 32},
        f"{transparentPath} has transparent pixels, which JPEG cannot hold; export to .png or .webp"),
      ({"source": str(sourcePath), "destination": str(self.folder / "hero2.png"), "width": 32, "height": 32,
        "quality": 90}, "quality is for .jpg, .jpeg, .webp; PNG is lossless"),
      ({"source": str(sourcePath), "destination": str(self.folder / "hero.gif"), "width": 32, "height": 32},
        f"destination {self.folder / 'hero.gif'} must end in .png, .jpg, .jpeg, .webp"),
    ]

    async def steps(client):
      return [await callTool(client, "exportImage", arguments) for arguments, _ in cases]

    self.assertEqual(self.server.session(steps), [(True, f"Error executing tool exportImage: {reason}", [])
      for _, reason in cases])
    self.assertEqual(sorted(path.name for path in self.folder.iterdir() if path.is_file()), ["coin.png", "cutout.png",
      "hero.png"])

  def emissiveRectangle(self):
    """An orange rectangle at (50, 40)-(150, 240) on a 300x300 black ground with noise up to 3/255."""
    random = numpy.random.default_rng(8)
    pixels = random.integers(0, 4, (300, 300, 3)).astype(numpy.uint8)
    pixels[40:240, 50:150] = (200, 100, 50)
    path = self.folder / "crystal.png"
    Image.fromarray(pixels, "RGB").save(path)
    return path

  def testCutOutWithMaxChannelFitsTheSubjectStandingInTheBoxAndBleedsUnderTheTransparency(self):
    sourcePath = self.emissiveRectangle()
    destinations = [self.folder / "crystalCut.png", self.folder / "crystalCut.webp"]

    async def steps(client):
      return [await callImageTool(client, "cutOut", {"source": str(sourcePath), "destination": str(destination),
        "alpha": "maxChannel", "box": [64, 128], "anchor": "bottom", "margin": 4} | extra)
        for destination, extra in zip(destinations, ({}, {"quality": 80}))]

    results = self.server.session(steps)
    images = [decodedImage(path.read_bytes()) for path in destinations]
    pixels = numpy.asarray(images[0])
    alpha = pixels[..., 3]
    self.assertEqual([(isError, result) for isError, result, _, _ in results], [(False, {"path": str(path), "width": 64,
      "height": 128, "bytes": path.stat().st_size, "transparentShare": 0.152,
      "opaqueShare": round(float((alpha >= 128).mean()), 3),
      "partialShare": round(float(((alpha > 0) & (alpha < 255)).mean()), 3), "reference": cutOutReference,
      "subjectBox": [50, 40, 150, 240], "scale": 0.56, "blackPoint": 3, "job": None, "mask": None})
      for path in destinations])
    # The orange subject's brightest channel is 200 of 255, so maxChannel leaves it translucent: partial, yet visible.
    self.assertEqual((round(float((alpha >= 128).mean()), 3), round(float(((alpha > 0) & (alpha < 255)).mean()), 3)),
      (0.766, 0.848))
    self.assertEqual([(image.format, image.mode, image.size, sorted(set(image.info) & {"icc_profile", "exif", "xmp"}))
      for image in images], [("PNG", "RGBA", (64, 128), []), ("WEBP", "RGBA", (64, 128), [])])
    self.assertEqual((images[0].info, boundsOf(pixels[..., 3] >= 128), pixels[64, 32].tolist(), pixels[0, 0].tolist(),
      pixels[127, 63].tolist()), ({}, (4, 12, 60, 124), [255, 126, 61, 199], [255, 126, 61, 0], [255, 126, 61, 0]))
    self.assertEqual([(mimeType, decodedImage(preview).size) for _, _, (mimeType, preview), _ in results],
      [("image/jpeg", (3 * 64 + 16, 128))] * 2)
    self.assertEqual([line.split(" ", 2)[2] for line in self.server.logLines() if " cutOut " in line], [
      f"INFO comfyuiMcp.server cutOut {sourcePath} with maxChannel: subject (50, 40, 150, 240) at scale 0.560, black "
      f"point 3, into {destination}" for destination in destinations])

  def testCutOutRefusesTransparencyANonBlackBackgroundQualityForPNGOtherFormatsAndAnEnlargement(self):
    sourcePath = self.emissiveRectangle()
    transparentPath = self.folder / "cutout.png"
    Image.new("RGBA", (64, 64), (10, 20, 30, 128)).save(transparentPath)
    whitePath = self.folder / "white.png"
    Image.new("RGB", (64, 64), (255, 255, 255)).save(whitePath)
    cases = [
      ({"source": str(transparentPath), "destination": str(self.folder / "a.png"), "alpha": "maxChannel"},
        f"{transparentPath} has transparent pixels; cutOut makes the alpha, so flatten it first"),
      ({"source": str(whitePath), "destination": str(self.folder / "b.png"), "alpha": "maxChannel"},
        "the background is not black: the border's brightest channel is 255/255, over 16/255; use "
        "alpha=backgroundRemoval"),
      ({"source": str(sourcePath), "destination": str(self.folder / "c.png"), "alpha": "maxChannel", "quality": 90},
        "quality is for .webp; PNG is lossless"),
      ({"source": str(sourcePath), "destination": str(self.folder / "d.jpg"), "alpha": "maxChannel"},
        f"destination {self.folder / 'd.jpg'} must end in .png, .webp"),
      ({"source": str(sourcePath), "destination": str(self.folder / "e.png"), "alpha": "maxChannel", "box": [400, 1000]},
        "fitting the 100x200 subject into 400x1000 would upscale 4.00x; generate larger or pass a smaller box"),
    ]

    async def steps(client):
      return [await callTool(client, "cutOut", arguments) for arguments, _ in cases]

    self.assertEqual(self.server.session(steps), [(True, f"Error executing tool cutOut: {reason}", [])
      for _, reason in cases])
    self.assertEqual(sorted(path.name for path in self.folder.iterdir() if path.is_file()), ["coin.png", "crystal.png",
      "cutout.png", "white.png"])

  def testCutOutRefusesAnExistingDestinationUnlessToldToReplaceIt(self):
    sourcePath = self.emissiveRectangle()
    destination = self.folder / "crystalCut.png"
    destination.write_bytes(b"old")
    arguments = {"source": str(sourcePath), "destination": str(destination), "alpha": "maxChannel"}

    async def steps(client):
      refused = await callTool(client, "cutOut", arguments)
      kept = destination.read_bytes()
      return refused, kept, await callImageTool(client, "cutOut", arguments | {"overwrite": True})

    refused, kept, (isError, result, _, _) = self.server.session(steps)
    replacedBytes = destination.read_bytes()
    self.assertEqual((refused, kept), ((True, f"Error executing tool cutOut: destination {destination} exists; pass "
      "overwrite=true to replace it", []), b"old"))
    self.assertEqual((isError, result["subjectBox"], decodedImage(replacedBytes).size), (False, [50, 40, 150, 240],
      (100, 200)))
    self.assertEqual([line.split(" ", 2)[2] for line in self.server.logLines() if "replaced" in line],
      [f"WARNING comfyuiClient.outputFiles replaced {destination} ({len(replacedBytes)} bytes)"])

  def testReviewIconsShowsEachIconAtTruePixelSizeAndNamesRowsAndColumns(self):
    iconPath = self.folder / "red.png"
    Image.new("RGBA", (64, 64), (255, 0, 0, 255)).save(iconPath)

    async def steps(client):
      return await callImageTool(client, "reviewIcons", {"paths": [str(iconPath), str(self.coinPath)],
        "sizes": [20, 32], "backgrounds": ["#000000"]})

    isError, result, (mimeType, sheet), _ = self.server.session(steps)
    image = decodedImage(sheet)
    redPixels = int((numpy.asarray(image) == (255, 0, 0)).all(axis=2).sum())
    self.assertEqual((isError, result), (False, {"rows": [str(iconPath), str(self.coinPath)],
      "columns": ["20 px on #000000", "32 px on #000000", "32 px at 4x on #000000"]}))
    self.assertEqual((mimeType, image.size, redPixels), ("image/png", (128 + 76 + 8 + 144 + 8, 312),
      20 * 20 + 32 * 32 + 128 * 128))


class ServerComfyUITests(unittest.TestCase):
  """Calls that start ComfyUI, here the stub ComfyUI in a fake portable with a current machine profile."""

  @classmethod
  def setUpClass(cls):
    comfyFixtures.requireNoComfyUIRunning()

  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.server = StagedServer(self.folder)
    comfyFixtures.buildPortableTree(self.server.comfyuiRoot, "0.38.0")
    (self.server.layout.comfyuiFolder / "custom_nodes").mkdir()
    (self.server.layout.comfyuiFolder / "input").mkdir()
    (self.server.layout.comfyuiFolder / "output").mkdir()
    comfyFixtures.installStubComfyUI(self.server.layout, "ready", {})
    self.server.writeMachineProfile(repositoryManifest["models"])

  def runningChildren(self):
    deadline = time.monotonic() + 10
    while True:
      running = [entry for entry in windowsProcesses.findComfyUIProcesses() if entry[1].startswith(str(self.folder))]
      if not running or time.monotonic() > deadline:
        return running
      time.sleep(0.1)

  def testDescribeNodesGivesEachClassFromComfyUIRefusesAnUnknownOneByNameAndLeavesNoChild(self):
    async def steps(client):
      return [await callTool(client, "describeNodes", {"classTypes": classTypes})
        for classTypes in (["KSampler", "SaveImage"], ["KSampler", "NoSuchNode"])]

    (isError, described, progress), refused = self.server.session(steps)
    self.assertEqual((isError, json.loads(described), progress), (False, {"KSampler": objectInformation["KSampler"],
      "SaveImage": objectInformation["SaveImage"]}, [(0, None, "starting ComfyUI 0.38.0")]))
    self.assertEqual((refused, self.runningChildren()), ((True, "Error executing tool describeNodes: ComfyUI has no node "
      "class 'NoSuchNode'", []), []))

  def testAGraphModelComfyUIDoesNotListIsRefused(self):
    sources = self.folder / "sources"
    sources.mkdir()
    modelPins = {key: comfyFixtures.buildModelPin(sources, pin["url"].rsplit("/", 1)[1], key.encode("ascii") * 10,
      pin["folder"]) for key, pin in repositoryManifest["models"].items()}
    self.server.writeManifest(repositoryManifest["comfyui"], modelPins)
    self.server.writeMachineProfile(modelPins)
    shutil.copyfile(sources / "sd_xl_base_1.0.safetensors",
      self.server.layout.modelsFolder / "checkpoints" / "sd_xl_base_1.0.safetensors")
    workflow = savingWorkflow | {"checkpoint": {"class_type": "CheckpointLoaderSimple",
      "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}}}
    isError, text, _ = self.server.call("runWorkflow", {"workflow": workflow})
    self.assertEqual((isError, text), (True, "Error executing tool runWorkflow: ComfyUI does not list "
      "checkpoints/sd_xl_base_1.0.safetensors (model sdxlBase) although the file is installed"))

  def testOutputNodesOtherThanTheSaveAndPreviewClassesAreRefusedBeforeAnythingIsQueued(self):
    workflow = savingWorkflow | {"animation": {"class_type": "SaveAnimatedWEBP", "inputs": {"images": ["image", 0],
      "filename_prefix": "ComfyUI", "fps": 6.0, "lossless": False, "quality": 80, "method": "default"}},
      "preview": {"class_type": "PreviewImage", "inputs": {"images": ["image", 0]}}}
    isError, text, _ = self.server.call("runWorkflow", {"workflow": workflow})
    self.assertEqual((isError, text, self.server.layout.jobsFolder.exists()), (True, "Error executing tool runWorkflow: "
      "workflow nodes animation (SaveAnimatedWEBP) are output nodes that save where this server does not choose; "
      "runWorkflow allows only SaveImage, SaveImageAdvanced, PreviewImage", False))

  def installModels(self, keys, mode="ready"):
    """Pins for every model, files for keys installed in the fake root and listed by the stub ComfyUI in mode."""
    sources = self.folder / "sources"
    sources.mkdir()
    modelPins = {key: comfyFixtures.buildModelPin(sources, pin["url"].rsplit("/", 1)[1], key.encode("ascii") * 10,
      pin["folder"]) for key, pin in repositoryManifest["models"].items()}
    self.server.writeManifest(repositoryManifest["comfyui"], modelPins)
    self.server.writeMachineProfile(modelPins)
    listed = {}
    for key in keys:
      fileName = modelPins[key]["url"].rsplit("/", 1)[1]
      (self.server.layout.modelsFolder / modelPins[key]["folder"]).mkdir(exist_ok=True)
      shutil.copyfile(sources / fileName, self.server.layout.modelsFolder / modelPins[key]["folder"] / fileName)
      listed.setdefault(modelPins[key]["folder"], []).append(fileName)
    comfyFixtures.installStubComfyUI(self.server.layout, mode, listed)
    return modelPins

  def testKleinWithAReferenceQueuesEachPromptAndVariantAndReturnsTheSheetImagesAndStagedReference(self):
    modelPins = self.installModels(["klein4B", "qwen3TextEncoder", "flux2VAE"])
    referencePath = self.folder / "aluvian.png"
    rows, columns = numpy.mgrid[0:94, 0:95]
    Image.fromarray(numpy.stack([rows * 2, columns * 2, (rows + columns) % 256], axis=2).astype(numpy.uint8),
      "RGB").save(referencePath)
    prompts = [{"label": "gearKnight", "prompt": "  a cog wheel enclosing a visor  "},
      {"label": "undead", "prompt": "a crowned skull"}]

    async def steps(client):
      return await callImageTool(client, "generateImages", {"model": "klein", "prompts": prompts, "variants": 2,
        "seed": 5, "width": 512, "height": 768, "references": [str(referencePath)]})

    isError, result, (mimeType, sheet), progress = self.server.session(steps)
    if isError:
      self.fail(result)
    jobFolder = self.server.layout.jobsFolder / result["job"]
    [stagedPath] = list(self.server.layout.stagedInputFolder.iterdir())
    staged = f"mcp/{stagedPath.name}"
    runs = [("gearKnight", "a cog wheel enclosing a visor", 5), ("gearKnight", "a cog wheel enclosing a visor", 6),
      ("undead", "a crowned skull", 5), ("undead", "a crowned skull", 6)]
    queued = comfyFixtures.stubPrompts(self.server.layout)
    self.assertRegex(result["job"], r"\d{8}-\d{6}-\d{6}-generateImages")
    self.assertEqual(progress, [(0, None, "starting ComfyUI 0.38.0")] + [(0, 4, f"{label} seed {seed} queued ({index} of 4)")
      for index, (label, _, seed) in enumerate(runs, 1)] + [(index, 4, f"{label} seed {seed} done in {recordedSeconds} s "
      f"({index} of 4)") for index, (label, _, seed) in enumerate(runs, 1)])
    self.assertEqual({key: value for key, value in result.items() if key != "seconds"}, {"job": result["job"],
      "folder": str(jobFolder), "model": "klein",
      "images": [{"label": label, "seed": seed, "path": str(jobFolder / f"{label}-{seed}_00001_.png"), "width": 512,
        "height": 768, "seconds": recordedSeconds} for label, _, seed in runs],
      "references": [{"path": str(referencePath), "originalSize": [95, 94], "preparedSize": [1024, 1008],
        "scale": 10.779, "staged": staged}]})
    self.assertEqual(stagedPath.name, f"{hashlib.sha256(stagedPath.read_bytes()).hexdigest()[:16]}.png")
    files = workflowGraphs.modelFiles(modelPins)
    self.assertEqual([body["prompt"] for body in queued], [workflowGraphs.kleinGraph(files, prompt, [staged], 512, 768,
      seed, 4, f"mcp/{result['job']}/{label}-{seed}") for label, prompt, seed in runs])
    self.assertEqual(json.loads((jobFolder / "job.json").read_text(encoding="utf-8")), {"tool": "generateImages",
      "arguments": {"model": "klein", "prompts": [{"label": "gearKnight", "prompt": "a cog wheel enclosing a visor",
      "startImage": None, "likeness": None}, {"label": "undead", "prompt": "a crowned skull", "startImage": None,
      "likeness": None}], "variants": 2, "seed": 5, "width": 512, "height": 768,
      "steps": 4, "references": [str(referencePath)]}, "comfyuiVersion": "0.38.0", "launchFlags": [],
      "models": {key: modelPins[key]["sha256"] for key in ("flux2VAE", "klein4B", "qwen3TextEncoder")},
      "state": "complete", "prompts": [{"label": label, "seed": seed, "promptID": body["prompt_id"],
      "outputs": [{"nodeID": "save", "file": f"{label}-{seed}_00001_.png"}], "seconds": recordedSeconds}
      for (label, _, seed), body in zip(runs, queued)]})
    self.assertEqual((mimeType, decodedImage(sheet).size, (jobFolder / "sheet.jpg").read_bytes() == sheet),
      ("image/jpeg", (1024, 1064), True))

  def testZImageWithoutASeedReportsTheRandomSeedEverySubjectShares(self):
    self.installModels(["zImageTurbo", "qwen3TextEncoder", "flux1VAE"])

    async def steps(client):
      return await callImageTool(client, "generateImages", {"model": "zImage", "prompts": [{"label": "hero",
        "prompt": "rolling hills"}, {"label": "crystal", "prompt": "a red crystal"}], "variants": 1, "width": 256,
        "height": 256})

    isError, result, (_, sheet), _ = self.server.session(steps)
    if isError:
      self.fail(result)
    seeds = [image["seed"] for image in result["images"]]
    queuedSeeds = [body["prompt"]["sampler"]["inputs"]["seed"] for body in comfyFixtures.stubPrompts(self.server.layout)]
    self.assertEqual((seeds[0] == seeds[1], queuedSeeds, 0 <= seeds[0] < 2 ** 48 - 8, result["references"]),
      (True, seeds, True, []))
    self.assertEqual(decodedImage(sheet).size, (1024, 532))

  def testASheetOfSeveralVariantsHasARowPerPromptAndAColumnPerVariantSeed(self):
    self.installModels(["zImageTurbo", "qwen3TextEncoder", "flux1VAE"])
    labels = ["hero", "crystal", "tower"]

    async def steps(client):
      return await callImageTool(client, "generateImages", {"model": "zImage", "prompts": [{"label": label,
        "prompt": f"a {label}"} for label in labels], "variants": 2, "seed": 5, "width": 256, "height": 256})

    isError, result, (_, sheet), _ = self.server.session(steps)
    if isError:
      self.fail(result)
    image = decodedImage(sheet)
    pixels = numpy.asarray(image).astype(int)
    seedColors = {seed: (seed * 37 % 256, seed * 91 % 256, 128) for seed in (5, 6)}
    cellSide, rowHeight = 502, 522
    cellSeeds = [[min(seedColors, key=lambda seed: numpy.abs(pixels[row * rowHeight + cellSide // 2,
      column * cellSide + cellSide // 2] - seedColors[seed]).sum()) for column in range(2)] for row in range(3)]
    self.assertEqual(([(entry["label"], entry["seed"]) for entry in result["images"]], image.size, cellSeeds),
      ([(label, seed) for label in labels for seed in (5, 6)], (1004, 1566), [[5, 6], [5, 6], [5, 6]]))

  def testAnUnreadableSavedImageIsReportedWithItsReasonAndTheJobFolder(self):
    self.installModels(["zImageTurbo", "qwen3TextEncoder", "flux1VAE"], "truncatedImages")
    isError, text, _ = self.server.call("generateImages", {"model": "zImage", "prompts": [{"label": "hero",
      "prompt": "rolling hills"}], "variants": 1, "seed": 5, "width": 256, "height": 256})
    [jobFolder] = list(self.server.layout.jobsFolder.iterdir())
    self.assertEqual((isError, text.startswith("Error executing tool generateImages: image file is truncated"),
      text.endswith(f"; the job's files are in {jobFolder}"),
      json.loads((jobFolder / "job.json").read_text(encoding="utf-8"))["state"], sorted(path.name
      for path in jobFolder.iterdir())), (True, True, True, "complete", ["hero-5_00001_.png", "job.json"]))

  def testATransparentReferenceIsRefusedBeforeComfyUIStarts(self):
    self.installModels(["klein4B", "qwen3TextEncoder", "flux2VAE"])
    referencePath = self.folder / "cutout.png"
    Image.new("RGBA", (64, 64), (10, 20, 30, 128)).save(referencePath)
    isError, text, progress = self.server.call("generateImages", {"model": "klein", "prompts": [{"label": "gear",
      "prompt": "a cog"}], "references": [str(referencePath)]})
    self.assertEqual((isError, text, progress, self.server.layout.jobsFolder.exists()), (True, "Error executing tool "
      f"generateImages: image {referencePath} has transparent pixels; flatten it first", [], False))

  def testCutOutWithBackgroundRemovalStagesTheSourceAtItsSizeAndTakesAlphaFromTheSavedMask(self):
    modelPins = self.installModels(["birefnet"])
    sourcePath = self.folder / "foliage.png"
    rows, columns = numpy.mgrid[0:120, 0:200]
    source = numpy.stack([rows * 2, columns, (rows + columns) % 256], axis=2).astype(numpy.uint8)
    Image.fromarray(source, "RGB").save(sourcePath)
    destination = self.folder / "foliageCut.png"

    async def steps(client):
      return await callImageTool(client, "cutOut", {"source": str(sourcePath), "destination": str(destination),
        "alpha": "backgroundRemoval", "margin": 2})

    isError, result, (mimeType, preview), progress = self.server.session(steps)
    if isError:
      self.fail(result)
    jobFolder = self.server.layout.jobsFolder / result["job"]
    [stagedPath] = list(self.server.layout.stagedInputFolder.iterdir())
    [queued] = comfyFixtures.stubPrompts(self.server.layout)
    written = decodedImage(destination.read_bytes())
    pixels = numpy.asarray(written)
    with Image.open(stagedPath) as staged:
      stagedPixels = numpy.asarray(staged)
    self.assertRegex(result["job"], r"\d{8}-\d{6}-\d{6}-cutOut")
    self.assertEqual(result, {"path": str(destination), "width": 104, "height": 64, "bytes": destination.stat().st_size,
      "transparentShare": round(1 - 100 * 60 / (104 * 64), 3), "opaqueShare": round(100 * 60 / (104 * 64), 3),
      "partialShare": 0.0, "reference": cutOutReference, "subjectBox": [50, 30, 150, 90], "scale": 1.0,
      "blackPoint": None, "job": result["job"], "mask": str(jobFolder / "mask_00001_.png")})
    self.assertEqual(progress, [(0, None, "starting ComfyUI 0.38.0"), (0, 1, "mask queued (1 of 1)"),
      (1, 1, f"mask done in {recordedSeconds} s (1 of 1)")])
    self.assertEqual((queued["prompt"], bool((stagedPixels == source).all())), (workflowGraphs.backgroundRemovalGraph(
      workflowGraphs.modelFiles(modelPins), f"mcp/{stagedPath.name}", (200, 120), f"mcp/{result['job']}/mask"), True))
    self.assertEqual((written.mode, written.size, bool((pixels[2:-2, 2:-2, :3] == source[30:90, 50:150]).all()),
      int(pixels[2:-2, 2:-2, 3].min()), int(pixels[:2, :, 3].max()), int(pixels[:, -2:, 3].max())),
      ("RGBA", (104, 64), True, 255, 0, 0))
    self.assertEqual(json.loads((jobFolder / "job.json").read_text(encoding="utf-8")), {"tool": "cutOut",
      "arguments": {"source": str(sourcePath), "destination": str(destination), "alpha": "backgroundRemoval", "box": None,
      "anchor": None, "margin": 2, "alphaThreshold": None, "quality": None}, "comfyuiVersion": "0.38.0",
      "launchFlags": [], "models": {"birefnet": modelPins["birefnet"]["sha256"]}, "state": "complete",
      "prompts": [{"label": "mask", "promptID": queued["prompt_id"], "outputs": [{"nodeID": "save",
      "file": "mask_00001_.png"}], "seconds": recordedSeconds}]})
    self.assertEqual((mimeType, decodedImage(preview).size), ("image/jpeg", (3 * 104 + 16, 64)))

  def glowingSquare(self):
    """A bright square on an 80x60 black ground, which both alpha methods can cut."""
    pixels = numpy.zeros((60, 80, 3), numpy.uint8)
    pixels[20:40, 30:50] = (230, 180, 90)
    path = self.folder / "glow.png"
    Image.fromarray(pixels, "RGB").save(path)
    return path

  def testABackgroundRemovalWaitsForTheLockAMaxChannelCutOutDoesNotAndEachRestartsTheIdleClock(self):
    self.installModels(["birefnet"], "slowJobs")
    sourcePath = self.glowingSquare()

    async def steps(client):
      finished = []
      progress = {name: [] for name in ("first", "second", "glow")}
      firstQueued = anyio.Event()

      async def cut(name, alpha):
        async def record(done, total, message):
          progress[name].append((done, total, message))
          if name == "first" and message == "mask queued (1 of 1)":
            firstQueued.set()

        result = await client.call_tool("cutOut", {"source": str(sourcePath),
          "destination": str(self.folder / f"{name}Cut.png"), "alpha": alpha}, progress_callback=record)
        finished.append((name, result.is_error))

      async with anyio.create_task_group() as group:
        group.start_soon(cut, "first", "backgroundRemoval")
        await firstQueued.wait()
        group.start_soon(cut, "second", "backgroundRemoval")
        group.start_soon(cut, "glow", "maxChannel")
      process = json.loads((await callTool(client, "getToolingStatus"))[1])["process"]
      return finished, progress, process["idleSeconds"]

    finished, progress, idleSeconds = self.server.session(steps)
    run = [(0, 1, "mask queued (1 of 1)"), (0, 1, "mask running (1 of 1)"),
      (1, 1, f"mask done in {recordedSeconds} s (1 of 1)")]
    self.assertEqual(finished, [("glow", False), ("first", False), ("second", False)])
    self.assertEqual(progress, {"first": [(0, None, "starting ComfyUI 0.38.0")] + run,
      "second": [(0, None, waitingMessage)] + run, "glow": []})
    # ComfyUI started over two 3 s jobs ago, so only the second call's end can make it this fresh.
    self.assertLessEqual(idleSeconds, 1)

  def testACancelledBackgroundRemovalMarksItsJobCancelledCancelsItsPromptAndFreesTheLock(self):
    self.installModels(["birefnet"], "slowJobs")
    sourcePath = self.glowingSquare()

    async def steps(client):
      scope = anyio.CancelScope()

      async def cancelOnceQueued(done, total, message):
        if message == "mask queued (1 of 1)":
          scope.cancel()

      with scope:
        await client.call_tool("cutOut", {"source": str(sourcePath), "destination": str(self.folder / "cancelled.png"),
          "alpha": "backgroundRemoval"}, progress_callback=cancelOnceQueued)
      after = await callImageTool(client, "cutOut", {"source": str(sourcePath),
        "destination": str(self.folder / "after.png"), "alpha": "backgroundRemoval"})
      return scope.cancelled_caught, after

    cancelled, (isError, result, _, _) = self.server.session(steps)
    [cancelledFolder] = [folder for folder in self.server.layout.jobsFolder.iterdir() if folder.name != result["job"]]
    cancelledPrompt, _ = comfyFixtures.stubPrompts(self.server.layout)
    record = json.loads((cancelledFolder / "job.json").read_text(encoding="utf-8"))
    self.assertEqual((cancelled, isError, record["state"], record["prompts"], (self.folder / "cancelled.png").exists(),
      (self.folder / "after.png").exists()), (True, False, "cancelled", [], False, True))
    self.assertEqual(comfyFixtures.stubCancels(self.server.layout), [{"job_ids": [cancelledPrompt["prompt_id"]]}])

  def testAnUnreadableMaskIsReportedWithItsReasonAndTheJobFolder(self):
    self.installModels(["birefnet"], "truncatedImages")
    destination = self.folder / "glowCut.png"
    isError, text, _ = self.server.call("cutOut", {"source": str(self.glowingSquare()), "destination": str(destination),
      "alpha": "backgroundRemoval"})
    [jobFolder] = list(self.server.layout.jobsFolder.iterdir())
    self.assertEqual((isError, text, destination.exists()), (True, "Error executing tool cutOut: image file is "
      f"truncated; the job's files are in {jobFolder}", False))

  def testAMaskOfAnotherSizeIsReportedWithTheJobFolder(self):
    self.installModels(["birefnet"], "narrowMasks")
    destination = self.folder / "glowCut.png"
    isError, text, _ = self.server.call("cutOut", {"source": str(self.glowingSquare()), "destination": str(destination),
      "alpha": "backgroundRemoval"})
    [jobFolder] = list(self.server.layout.jobsFolder.iterdir())
    self.assertEqual((isError, text, destination.exists()), (True, "Error executing tool cutOut: the mask is 79x60, "
      f"not the source's 80x60; the job's files are in {jobFolder}", False))

  def testEachComfyUICallRestartsTheIdleClock(self):
    async def steps(client):
      await callTool(client, "describeNodes", {"classTypes": ["KSampler"]})
      await anyio.sleep(4)
      idleAfterWait = json.loads((await callTool(client, "getToolingStatus"))[1])["process"]["idleSeconds"]
      await callTool(client, "describeNodes", {"classTypes": ["KSampler"]})
      idleAfterCall = json.loads((await callTool(client, "getToolingStatus"))[1])["process"]["idleSeconds"]
      return idleAfterWait, idleAfterCall

    idleAfterWait, idleAfterCall = self.server.session(steps)
    self.assertEqual((idleAfterWait >= 4, idleAfterCall <= 1), (True, True))


if __name__ == "__main__":
  unittest.main()
