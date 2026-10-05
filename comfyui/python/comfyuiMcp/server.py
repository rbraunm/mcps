"""The comfyui MCP server: runs this workstation's pinned ComfyUI portable on its GPU and keeps the install matched to
its pinned version and models."""
import atexit
import contextlib
import copy
import functools
import inspect
import io
import logging
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Literal

import anyio
import anyio.from_thread
import anyio.to_thread
import numpy
import PIL
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image as PillowImage
from pydantic import BaseModel, ConfigDict

from comfyuiClient import comfyAPI, comfyProcess, discDetection, generationRuns, imageOperations, jobFolders, \
  machineProfile, outputFiles, previewSheets, textureOperations, textureSurfaces, toolingLayout, toolingLog, \
  toolingManifest, toolingStatus, toolingSync, workflowGraphs
from comfyuiClient.comfyProcess import ComfyUIError, LaunchSettings
from comfyuiClient.generationRuns import GenerationError
from comfyuiClient.machineProfile import ProfileError
from comfyuiClient.toolingManifest import ManifestError
from comfyuiClient.toolingSync import SyncError

log = logging.getLogger(__name__)
serverPackageFolders = {Path(__file__).resolve().parent, Path(toolingLayout.__file__).resolve().parent}
idleStopSeconds = 600
workflowNodesRange = (1, 200)
workflowImagesLimit = 8
workflowTimeoutRange = (30, 1500)
describeNodesRange = (1, 20)
workflowNodeKeys = {"class_type", "inputs", "_meta"}
saveNodeIDPattern = re.compile(r"[A-Za-z0-9_-]{1,64}")
imagePlaceholderPattern = re.compile(r"\$image(\d+)")
domainErrors = (ManifestError, SyncError, ComfyUIError, comfyAPI.ComfyAPIError, GenerationError, ProfileError)
labelPattern = re.compile(r"[a-z][A-Za-z0-9]{0,47}")
promptLengthRange = (1, 2000)
promptsRange = (1, 16)
variantsRange = (1, 8)
generationImagesLimit = 16
seedLimit = 2 ** 48
sideRange = (256, 2048)
sideMultiple = 16
generationAreaLimit = 2_097_152
generationSteps = {"zImage": ((4, 30), 8), "klein": ((2, 12), 4)}
referencesRange = (0, 3)
generationDeadlineSeconds = 600
exportFormats = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
exportSideRange = (16, 4096)
focusRange = (0, 1)
qualityRange = (50, 100)
defaultQuality = 90
destinationsRange = (1, 4)
medallionSizeRange = (16, 256)
medallionMarginRange = (0, 16)
reviewPathsRange = (1, previewSheets.reviewIconsLimit)
reviewSizesRange = (1, 8)
reviewSizeRange = (8, 256)
reviewBackgroundsRange = (1, 4)
colorPattern = re.compile(r"#[0-9a-fA-F]{6}")
cutOutFormats = {".png": "PNG", ".webp": "WEBP"}
cutOutBoxRange = (16, 4096)
cutOutMarginRange = (0, 512)
alphaThresholdRange = (0.05, 0.95)
textureSide = 1024
trimHeights = {"4:1": 256, "2:1": 512}
finishedReduction = 4
textureStepsRange = (10, 60)
textureCFGRange = (1, 12)
likenessRange = (0, 0.9)
defaultLikeness = 0.5
worldUnitsRange = (1, 1000)
guidesRange = (0, 16)
finishedWidthRange = (16, 1024)
finishedSideMinimum = 16
targetRanges = {"brightness": (0.05, 0.9), "contrast": (0.02, 0.3), "saturation": (0, 1), "largeScaleStd": (0.004, 0.08)}
clippedShareLimit = 0.01
paletteMethod = "Monge-Kantorovich linear transfer of mean and covariance in CIELAB (Pitie and Kokaram 2007)"
rmsTiltRange = (0.02, 0.4)
blurSigmaRange = (0, 2)
normalReference = {"strengthMedian": 7, "strengthP10P90": [2.3, 16.7], "rmsXY": [0.12, 0.14], "meanBlue": 0.989}
litDirection = numpy.array([-1, -1, 1]) / numpy.sqrt(3)
boundaryRange = (0.3, 0.7)
wanderRange = (0, 0.25)
rampRange = (0.1, 0.6)
defaultRamp = 0.3
stitchSeedRange = (0, 2 ** 31 - 1)
stitchReference = {"eqgRampShareMedian": 0.3, "eqgRampShareP10P90": [0.1, 0.62], "classicPureShare": [0.85, 0.98],
  "classicBorderLengthRatio": [3.3, 4.3]}
cutOutReference = {"opaqueShareMedian": 0.34, "opaqueShareP10P90": [0.13, 0.61], "partialShareMedian": 0.12}


def requiredSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SystemExit(f"the comfyui MCP server needs the {name} environment variable")
  if not os.path.isabs(value):
    raise SystemExit(f"the comfyui MCP server needs the {name} environment variable to be an absolute path, got {value!r}")
  return Path(value)


layout = toolingLayout.ToolingLayout(comfyuiRoot=requiredSetting("comfyuiRoot"),
  stateRoot=requiredSetting("LOCALAPPDATA") / "comfyui")
toolingLog.configureLogging(layout.logFolder)
comfyLock = anyio.Lock()
comfy = comfyProcess.ComfyProcess(layout, toolingLayout.repositoryFolder, workflowGraphs.requiredNodeClasses(),
  comfyProcess.readyDeadlineSeconds)
atexit.register(comfy.stop)


@contextlib.asynccontextmanager
async def lifespan(_):
  async with anyio.create_task_group() as group:
    group.start_soon(comfyProcess.stopWhenIdle, comfy, comfyLock, idleStopSeconds)
    try:
      yield {}
    finally:
      group.cancel_scope.cancel()


server = MCPServer(name="comfyui", lifespan=lifespan, instructions=(
  f"Runs the ComfyUI portable at {layout.comfyuiRoot} on this workstation's GPU, bound to 127.0.0.1, and keeps that "
  "install matched to the version and models pinned in this server's toolingManifest.json. ComfyUI starts on the first "
  "call that needs it, with launch flags from the machine profile (profileMachine benchmarks them), and stops "
  f"{idleStopSeconds // 60} minutes after the last such call or at stopComfyUI; call stopComfyUI when a session's "
  "image work is done, since it holds GPU memory and pinned RAM. It loads custom nodes only from this server's "
  "customNodes folder. getToolingStatus never starts ComfyUI. syncTooling installs a missing portable and checks and "
  "downloads the pinned models; it changes nothing else in the root, because the owner also uses that install by hand. "
  "Purpose-built tools come first; runWorkflow is the fallback for what no tool covers: it is logged and counted in "
  "getToolingStatus, and when it covers the same kind of job twice, propose a tool. describeNodes shows node classes' "
  "inputs for writing such a graph. Make images with generateImages, then finish them into files at absolute "
  "destinations with cutMedallion (round icons), cutOut (a subject on transparency, fitted to a box), and exportImage "
  "(crops at exact sizes); reviewIcons shows icons at the sizes they are displayed. Make zone textures with "
  "generateTextures (SDXL, seamless), finishTexture (EQ's size, brightness, contrast, and palette, optionally guided by "
  "a zone's own textures), deriveNormalMap, and stitchTransition (one-way strips). The README's asset recipes say "
  "which tools make each kind of asset. Batch work by model, since switching model families reloads 7-15 GB, and judge "
  "results in pictures."))


def loadedServerSources():
  """Every source file this server process has imported from its own packages."""
  return sorted({Path(module.__file__).resolve() for module in list(sys.modules.values())
    if getattr(module, "__file__", None) and Path(module.__file__).resolve().parent in serverPackageFolders})


def sourceSignature(path):
  """Size and modification time, or None once the file is gone."""
  try:
    state = path.stat()
  except FileNotFoundError:
    return None
  return (state.st_size, state.st_mtime_ns)


def sourceSignatures(paths):
  return {f"{path.parent.name}/{path.name}": sourceSignature(path) for path in paths}


def requireCurrentServerCode():
  current = sourceSignatures(serverSourcePaths)
  changed = sorted(name for name, signature in current.items() if serverSourceFingerprint[name] != signature)
  if changed:
    raise ToolError(f"comfyui server code changed on disk since this server started ({', '.join(changed)}); reconnect "
      "with /mcp to load it")


def refuseUnknownArguments(tool):
  """The MCP SDK drops arguments a tool does not take, so a misspelled parameter would silently keep its default."""
  class StrictArguments(tool.fn_metadata.arg_model):
    model_config = ConfigDict(extra="forbid")
  tool.fn_metadata.arg_model = StrictArguments
  tool.parameters["additionalProperties"] = False


def guardedTool(**options):
  """server.tool that refuses unknown arguments and first refuses to run outdated server code."""
  def decorate(function):
    if inspect.iscoroutinefunction(function):
      @functools.wraps(function)
      async def guarded(*arguments, **keywordArguments):
        requireCurrentServerCode()
        return await function(*arguments, **keywordArguments)
    else:
      @functools.wraps(function)
      def guarded(*arguments, **keywordArguments):
        requireCurrentServerCode()
        return function(*arguments, **keywordArguments)
    server.tool(**options)(guarded)
    refuseUnknownArguments(server._tool_manager.get_tool(options.get("name", function.__name__)))
    return guarded
  return decorate


def progressReporter(context):
  def reportProgress(progress, total, message):
    anyio.from_thread.run(context.report_progress, progress, total, message)
  return reportProgress


@contextlib.asynccontextmanager
async def heldComfyLock(context):
  if comfyLock.locked():
    await context.report_progress(0, None, "waiting for another comfyui call")
  async with comfyLock:
    yield


@contextlib.contextmanager
def reportedAsToolError():
  try:
    yield
  except domainErrors as error:
    raise ToolError(str(error)) from error


@contextlib.contextmanager
def reportedFileErrors():
  """Refused paths, unreadable or unsuitable images, and failed writes, reported to the caller with their reason."""
  try:
    yield
  except (ValueError, OSError) as error:
    raise ToolError(str(error)) from error


@contextlib.contextmanager
def reportedWithJobFolder(folder):
  """A failed run or failed reading of its results, reported with the job folder that holds what it saved."""
  try:
    yield
  except (ValueError, OSError) as error:
    raise ToolError(f"{error}; the job's files are in {folder}") from error


def requireInRange(name, value, valueRange):
  low, high = valueRange
  if not low <= value <= high:
    raise ToolError(f"{name} is {value}; it must be {low}-{high}")


def requireInstalled(manifest, modelKeys):
  comfyuiStatus = toolingStatus.getComfyUIStatus(layout, manifest["comfyui"]["version"])
  if comfyuiStatus["state"] != "installed":
    raise ToolError(f"ComfyUI at {layout.comfyuiRoot} is {comfyuiStatus['state']}; run syncTooling")
  problems = []
  for key in modelKeys:
    modelStatus = toolingStatus.getModelStatus(layout, manifest["models"][key])
    if modelStatus["state"] != "installed":
      problems.append(f"model {key} is {modelStatus['state']}")
  if problems:
    raise ToolError(f"{'; '.join(problems)}; getToolingStatus says why, and syncTooling installs missing models")


def requestComfyUI(toolName, function, *arguments):
  try:
    return function(*arguments)
  except comfyAPI.ConnectionLost as error:
    comfy.connectionLost(toolName, error)


def prepareComfyUI(toolName, manifest, modelKeys, reportProgress):
  """A running ComfyUI with current launch settings that lists every model the call loads; after requireInstalled."""
  profile = machineProfile.loadMachineProfile(layout, manifest)
  settings = LaunchSettings(manifest["comfyui"]["version"], tuple(profile["launchFlags"]))
  comfy.ensureRunning(toolName, settings, reportProgress)
  for key in modelKeys:
    pin = manifest["models"][key]
    fileName = toolingManifest.fileName(pin)
    if fileName not in requestComfyUI(toolName, comfy.client.modelFiles, pin["folder"]):
      raise ToolError(f"ComfyUI does not list {pin['folder']}/{fileName} (model {key}) although the file is installed")
  return settings


def describeClasses(toolName, classTypes):
  """Each node class's /object_info entry; an unknown class is refused by name."""
  described = {classType: requestComfyUI(toolName, comfy.client.nodeInformation, classType) for classType in classTypes}
  unknown = [classType for classType, information in described.items() if information is None]
  if unknown:
    raise ToolError(f"ComfyUI has no node class {', '.join(repr(classType) for classType in unknown)}")
  return described


@guardedTool()
def getToolingStatus():
  """Compare the ComfyUI portable at comfyuiRoot with the pins in toolingManifest.json, and report the machine profile,
  this server's ComfyUI, its job folders, and runWorkflow use; never starts ComfyUI. comfyui.state is missing, broken
  (with reason), versionMismatch (with reportedVersion), or installed. Each pinned model is missing, sizeMismatch (with
  size), shadowed (shadowedBy names the same-named files ComfyUI would load instead, from models\\unet), or installed,
  judged by size (syncTooling checks hashes). unpinned lists the other files under ComfyUI\\models, apart from
  ComfyUI's put_*_here placeholders and its configs folder; interruptedDownloads lists the partial downloads a stopped
  sync left, which the next sync removes; extraModelPathsYAML says whether ComfyUI\\extra_model_paths.yaml exists, which
  ComfyUI loads at every start and which can put model folders ahead of ComfyUI\\models. machineProfile is missing,
  stale (reasons), or current, with its launchFlags. process is notStarted, running (pid, url, startedUTC, idleSeconds,
  launchFlags, customNodesCurrent), exited (an exit the next ComfyUI call reports), or crashed (lastCrash). jobs counts
  the job folders under ComfyUI\\output\\mcp and their bytes; runWorkflow counts its logged calls."""
  try:
    manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
    return toolingStatus.getToolingStatus(layout, manifest) | {
      "machineProfile": machineProfile.profileStatus(layout, manifest),
      "process": comfy.status(),
      "jobs": jobFolders.jobsUsage(layout.jobsFolder),
      "runWorkflow": toolingLog.countRunWorkflow(layout.logFolder),
    }
  except (ManifestError, OSError) as error:
    raise ToolError(str(error)) from error


@guardedTool()
async def syncTooling(context: Context):
  """Make comfyuiRoot hold what toolingManifest.json pins. A missing root gets the pinned ComfyUI portable, downloaded,
  hash-checked, and extracted beside it. Every present pinned model is checked by its full SHA-256 and every missing
  one is downloaded and checked. Nothing else in the root is changed or removed: a broken or other-version ComfyUI and
  a model file with the wrong size or hash are refused, for the owner to fix by hand. Partial downloads a stopped sync
  left (<file>.download) are removed first. Progress counts the bytes downloaded and hashed; a cancelled sync stops
  within a chunk and removes its partial download. Returns the actions taken and the new status."""
  async with heldComfyLock(context):
    cancelRequested = threading.Event()
    workerStopped = threading.Event()

    def work():
      try:
        return toolingSync.syncTooling(layout, toolingLayout.manifestPath, progressReporter(context), cancelRequested)
      finally:
        workerStopped.set()

    try:
      return await anyio.to_thread.run_sync(work, abandon_on_cancel=True)
    except anyio.get_cancelled_exc_class():
      cancelRequested.set()
      # The lock is held until the worker has stopped and removed its partial download or staging folder.
      with anyio.CancelScope(shield=True):
        await anyio.to_thread.run_sync(workerStopped.wait)
      log.info("syncTooling cancelled")
      raise
    except (ManifestError, SyncError, OSError) as error:
      raise ToolError(str(error)) from error


@guardedTool()
async def profileMachine(context: Context):
  """Benchmark ComfyUI's launch flag candidates (none, and --force-fp16) on this machine and write the machine profile
  that every ComfyUI start takes its flags from. Each candidate gets a fresh ComfyUI and runs zImage, klein with one
  reference, and the tiled SDXL texture graph twice each at 512 px; the warm runs are timed. A candidate is usable only
  when every image finishes with mean luminance 0.02-0.98 and luminance deviation at least 0.02 (black or NaN fp16
  output fails); a candidate that fails to start, crashes, or fails a prompt is unusable with that error as its reason,
  while another running ComfyUI stops the call. The fastest usable candidate wins, fewer flags on a tie. Stops this
  server's ComfyUI first and leaves it stopped, cancelled or not; takes several minutes. Needs the install and the
  benchmarked models installed. Returns the profile: profileFormat, comfyuiVersion, benchmarkModels (key: sha256),
  hardware, launchFlags, and benchmarks (flags, usable, startSeconds, familySeconds, reason)."""
  async with heldComfyLock(context):
    try:
      with reportedAsToolError():
        manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
        await anyio.to_thread.run_sync(requireInstalled, manifest, list(machineProfile.benchmarkModels(manifest["models"])))
        profiler = machineProfile.MachineProfiler(comfy, layout, manifest, context.report_progress,
          progressReporter(context))
        return await profiler.profile()
    finally:
      comfy.markUsed()


@guardedTool()
async def stopComfyUI(context: Context):
  """Stop this server's ComfyUI now, giving back its GPU memory and pinned RAM; the next call that needs ComfyUI starts
  it again. Returns state stopped with pid, exitCode, and uptimeSeconds, or state notStarted. A ComfyUI that already
  exited on its own is reported as the error it is."""
  async with heldComfyLock(context):
    with reportedAsToolError():
      await anyio.to_thread.run_sync(comfy.requireAlive, "stopComfyUI")
      return await anyio.to_thread.run_sync(comfy.stop)


@guardedTool()
async def describeNodes(context: Context, classTypes: list[str]):
  """The /object_info entry of each of 1-20 node classes (inputs with their types, ranges and options, outputs,
  category), for writing a runWorkflow graph. Starts ComfyUI if it is not running. An unknown class is refused by
  name."""
  requireInRange("classTypes count", len(classTypes), describeNodesRange)
  if len(set(classTypes)) != len(classTypes):
    raise ToolError(f"classTypes {classTypes} repeats a class")
  async with heldComfyLock(context):
    try:
      with reportedAsToolError():
        manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
        await anyio.to_thread.run_sync(requireInstalled, manifest, [])
        await anyio.to_thread.run_sync(prepareComfyUI, "describeNodes", manifest, [], progressReporter(context))
        return await anyio.to_thread.run_sync(describeClasses, "describeNodes", classTypes)
    finally:
      comfy.markUsed()


def validateWorkflow(workflow):
  requireInRange("workflow node count", len(workflow), workflowNodesRange)
  for nodeID, entry in workflow.items():
    if not isinstance(entry, dict) or not {"class_type", "inputs"} <= set(entry) <= workflowNodeKeys:
      raise ToolError(f"workflow node {nodeID!r} must be an object with class_type and inputs (and optionally _meta)")
    if not isinstance(entry["class_type"], str) or not isinstance(entry["inputs"], dict):
      raise ToolError(f"workflow node {nodeID!r} needs a class_type string and an inputs object")
  saveNodeIDs = [nodeID for nodeID, entry in workflow.items() if entry["class_type"] in workflowGraphs.saveNodeClasses]
  if not saveNodeIDs:
    raise ToolError(f"workflow has no {' or '.join(workflowGraphs.saveNodeClasses)} node; outputs are files in the job "
      "folder")
  for nodeID in saveNodeIDs:
    if not saveNodeIDPattern.fullmatch(nodeID):
      raise ToolError(f"save node ID {nodeID!r} names its files, so it must match {saveNodeIDPattern.pattern}")
  return saveNodeIDs


def refuseForeignOutputNodes(workflow, described):
  foreign = [f"{nodeID} ({entry['class_type']})" for nodeID, entry in workflow.items()
    if described[entry["class_type"]]["output_node"] and entry["class_type"] not in workflowGraphs.allowedOutputClasses]
  if foreign:
    raise ToolError(f"workflow nodes {', '.join(foreign)} are output nodes that save where this server does not choose; "
      f"runWorkflow allows only {', '.join(workflowGraphs.allowedOutputClasses)}")


def imagePlaceholders(workflow):
  return {int(placeholder.group(1)) for entry in workflow.values() for value in entry["inputs"].values()
    if isinstance(value, str) and (placeholder := imagePlaceholderPattern.fullmatch(value))}


def preparedGraph(workflow, stagedImages, saveNodeIDs, jobFolder):
  """The graph as queued: each "$imageN" input names the staged image N and each save node saves into the job folder."""
  graph = copy.deepcopy(workflow)
  for entry in graph.values():
    for name, value in entry["inputs"].items():
      if isinstance(value, str) and (placeholder := imagePlaceholderPattern.fullmatch(value)):
        entry["inputs"][name] = stagedImages[int(placeholder.group(1))]["staged"]
  for nodeID in saveNodeIDs:
    graph[nodeID]["inputs"]["filename_prefix"] = jobFolders.filenamePrefix(jobFolder, nodeID)
  return graph


def describeOutputs(result):
  """Each saved file with its size, and the sheet cells of the ones Pillow reads."""
  outputs = []
  cells = []
  for output in result["outputs"]:
    try:
      with PillowImage.open(output["path"]) as image:
        image.load()
        size = image.size
        cells.append((image.copy(), output["nodeID"]))
    except PIL.UnidentifiedImageError:
      size = (None, None)
    outputs.append({"nodeID": output["nodeID"], "path": str(output["path"]), "width": size[0], "height": size[1]})
  return outputs, cells


@guardedTool()
async def runWorkflow(context: Context, workflow: dict, images: list[str] = [], timeoutSeconds: int = 600):
  """Run an API-format ComfyUI graph (1-200 nodes, each {class_type, inputs}) for a job no purpose-built tool covers;
  every call is logged and counted. images are 0-8 absolute paths of RGB, RGBA, or L images without transparency:
  each is turned upright by its EXIF orientation, scaled (Lanczos) to a 1024 px long side, cropped under 16 px to
  multiples of 16, and written to ComfyUI's input folder as mcp/<sha256[:16]>.png, and every input whose value is
  exactly "$imageN" names image N (from 0); a placeholder without its image, or an image without its placeholder, is
  refused. The graph needs a SaveImage or SaveImageAdvanced node, whose filename_prefix is replaced so it saves into
  this call's job folder (ComfyUI\\output\\mcp\\<job>) as <nodeID>_00001_.png. timeoutSeconds (30-1500) bounds the
  run; on timeout it is cancelled. Returns a contact sheet of the outputs and job, folder, promptID, outputs (nodeID,
  path, width, height), seconds, and images (path, originalSize, preparedSize, scale, staged). Output nodes other than
  SaveImage, SaveImageAdvanced, and PreviewImage are refused, since they save where this server does not choose; a run
  that saves more than 40 files, the most a contact sheet shows, ends in an error naming the job folder."""
  saveNodeIDs = validateWorkflow(workflow)
  requireInRange("images count", len(images), (0, workflowImagesLimit))
  requireInRange("timeoutSeconds", timeoutSeconds, workflowTimeoutRange)
  placeholders = imagePlaceholders(workflow)
  missingImages = sorted(index for index in placeholders if index >= len(images))
  if missingImages:
    raise ToolError(f"workflow uses {', '.join(f'$image{index}' for index in missingImages)} but images has "
      f"{len(images)} entries")
  unusedImages = [index for index in range(len(images)) if index not in placeholders]
  if unusedImages:
    raise ToolError(f"images {unusedImages} have no $imageN input in the workflow")
  toolingLog.recordRunWorkflow(workflow, images)
  async with heldComfyLock(context):
    try:
      with reportedAsToolError():
        manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
        modelKeys = workflowGraphs.modelKeysOf(workflow, manifest["models"])
        await anyio.to_thread.run_sync(requireInstalled, manifest, modelKeys)
        with reportedFileErrors():
          stagedImages = [await anyio.to_thread.run_sync(jobFolders.stageImage, layout.stagedInputFolder, path)
            for path in images]
        settings = await anyio.to_thread.run_sync(prepareComfyUI, "runWorkflow", manifest, modelKeys,
          progressReporter(context))
        described = await anyio.to_thread.run_sync(describeClasses, "runWorkflow",
          sorted({entry["class_type"] for entry in workflow.values()}))
        refuseForeignOutputNodes(workflow, described)
        jobName = jobFolders.newJobName("runWorkflow")
        with reportedFileErrors():
          record = jobFolders.JobRecord(layout.jobsFolder / jobName, "runWorkflow",
            {"images": images, "timeoutSeconds": timeoutSeconds}, settings.comfyuiVersion, settings.launchFlags,
            {key: manifest["models"][key]["sha256"] for key in modelKeys})
        runner = generationRuns.PromptRunner(comfy.client, comfy, "runWorkflow", record, layout.outputFolder,
          timeoutSeconds, context.report_progress)
        with reportedWithJobFolder(record.folder):
          [result] = await runner.run([generationRuns.PromptRun("workflow", {},
            preparedGraph(workflow, stagedImages, saveNodeIDs, record.folder))])
    finally:
      comfy.markUsed()
  if len(result["outputs"]) > previewSheets.sheetCellsLimit:
    raise ToolError(f"the workflow saved {len(result['outputs'])} files, more than the {previewSheets.sheetCellsLimit} a "
      f"contact sheet shows; they are in {record.folder}")
  with reportedWithJobFolder(record.folder):
    outputs, cells = await anyio.to_thread.run_sync(describeOutputs, result)
    description = {"job": jobName, "folder": str(record.folder), "promptID": result["promptID"], "outputs": outputs,
      "seconds": result["seconds"], "images": stagedImages}
    if not cells:
      return description
    sheet = await anyio.to_thread.run_sync(previewSheets.generationSheet, cells)
    outputFiles.writeAtomically(record.folder / "sheet.jpg", sheet)
  return [Image(data=sheet, format="jpeg"), description]


class PromptEntry(BaseModel):
  model_config = ConfigDict(extra="forbid")
  label: str
  prompt: str
  startImage: str | None = None
  likeness: float | None = None


def subjectsOf(prompts):
  """(label, stripped prompt) of each entry: labels match [a-z][A-Za-z0-9]{0,47} and are unique within the call."""
  labels = [entry.label for entry in prompts]
  for label in labels:
    if not labelPattern.fullmatch(label):
      raise ToolError(f"label {label!r} names files, so it must match {labelPattern.pattern}")
  if len(set(labels)) != len(labels):
    raise ToolError(f"labels {labels} repeat a label")
  subjects = []
  for entry in prompts:
    prompt = entry.prompt.strip()
    requireInRange(f"prompt {entry.label} length", len(prompt), promptLengthRange)
    subjects.append((entry.label, prompt))
  return subjects


def requireGenerationSize(width, height):
  for name, value in (("width", width), ("height", height)):
    requireInRange(name, value, sideRange)
    if value % sideMultiple:
      raise ToolError(f"{name} is {value}; it must be a multiple of {sideMultiple}")
  if width * height > generationAreaLimit:
    raise ToolError(f"width x height is {width}x{height} = {width * height} pixels; it must be at most "
      f"{generationAreaLimit}")


def resolveSeed(seed, variants):
  """The first variant's seed; variant k uses seed + k, so every subject in a call shares the variants' noise."""
  if seed is None:
    return secrets.randbelow(seedLimit - variantsRange[1])
  if not 0 <= seed <= seedLimit - variants:
    raise ToolError(f"seed is {seed}; with {variants} variants it must be 0-{seedLimit - variants}, since variant k "
      "uses seed + k")
  return seed


def resolveSteps(model, steps):
  stepsRange, defaultSteps = generationSteps[model]
  if steps is None:
    return defaultSteps
  requireInRange(f"steps for {model}", steps, stepsRange)
  return steps


def generationGraph(model, files, prompt, referenceImages, width, height, seed, steps, filenamePrefix, start=None):
  if model == "zImage":
    return workflowGraphs.zImageGraph(files, prompt, width, height, seed, steps, filenamePrefix)
  if start is None:
    return workflowGraphs.kleinGraph(files, prompt, referenceImages, width, height, seed, steps, filenamePrefix)
  return workflowGraphs.kleinGraph(files, prompt, referenceImages, width, height, seed, steps, filenamePrefix,
    start["staged"], round(1 - start["likeness"], 4))


def stageStartImage(source, width, height, likeness):
  """A klein start image staged like a reference; it sets the output size, so it must prepare to width x height."""
  staged = jobFolders.stageImage(layout.stagedInputFolder, source)
  if staged["preparedSize"] != [width, height]:
    preparedWidth, preparedHeight = staged["preparedSize"]
    raise ValueError(f"startImage {staged['path']} prepares to {preparedWidth}x{preparedHeight}; pass width "
      f"{preparedWidth} and height {preparedHeight}")
  return staged | {"likeness": likeness}


def describeGenerated(results):
  """Each generated image's entry and its contact sheet cell."""
  images = []
  cells = []
  for result in results:
    if len(result["outputs"]) != 1:
      raise ValueError(f"{result['label']} seed {result['seed']} saved {len(result['outputs'])} files, not one")
    path = result["outputs"][0]["path"]
    with PillowImage.open(path) as image:
      image.load()
      cells.append((image.copy(), f"{result['label']} {result['seed']}"))
      width, height = image.size
    images.append({"label": result["label"], "seed": result["seed"], "path": str(path), "width": width,
      "height": height, "seconds": result["seconds"]})
  return images, cells


@guardedTool()
async def generateImages(context: Context, model: Literal["zImage", "klein"], prompts: list[PromptEntry],
    variants: int = 2, seed: int | None = None, width: int = 1024, height: int = 1024, steps: int | None = None,
    references: list[str] = []):
  """Generate images from text: model zImage (Z-Image Turbo, text only) or klein (FLUX.2 klein 4B, which also follows
  0-3 reference images). prompts are 1-16 {label, prompt, startImage, likeness}: label names the files
  ([a-z][A-Za-z0-9]{0,47}, unique) and prompt is 1-2000 characters. startImage (klein only) is an absolute path of an
  image to refine, prepared like a reference, which must prepare to width x height; likeness (0-0.9, default 0.5) keeps
  that much of it: sampling runs only the last 1 - likeness of the steps from it, so a refinement can feed the next.
  Each prompt gets variants (1-8) images, at most 16 in all; variant k uses seed + k, so
  every subject in the call shares each variant's noise. seed is 0 to 2^48 - variants, or omitted for a random one,
  which is reported. width and height are multiples of 16, 256-2048, at most 2,097,152 pixels. steps defaults to 8 for
  zImage (4-30) and 4 for klein (2-12). references (klein only) are absolute paths of RGB, RGBA, or L images without
  transparency: each is turned upright by its EXIF orientation, scaled (Lanczos) to a 1024 px long side, cropped under
  16 px to multiples of 16, and written to ComfyUI's input folder as mcp/<sha256[:16]>.png; scale shows how far a small
  one was enlarged. Images are saved in this call's job folder (ComfyUI\\output\\mcp\\<job>) as
  <label>-<seed>_00001_.png, whose PNG prompt chunk holds the full graph. Returns a contact sheet in prompt order (with
  more than one variant, a row per prompt and a column per variant; with one, a grid of up to four columns) and job,
  folder, model, seconds, images (label, seed, path, width, height, seconds), and references (path, originalSize,
  preparedSize, scale, staged). Starts ComfyUI if needed; each image has 600 s."""
  requireInRange("prompts count", len(prompts), promptsRange)
  requireInRange("variants", variants, variantsRange)
  if len(prompts) * variants > generationImagesLimit:
    raise ToolError(f"prompts x variants is {len(prompts)}x{variants} = {len(prompts) * variants}; it must be at most "
      f"{generationImagesLimit}")
  subjects = subjectsOf(prompts)
  requireGenerationSize(width, height)
  steps = resolveSteps(model, steps)
  if model == "zImage" and references:
    raise ToolError("references are for klein; zImage takes none")
  if model == "zImage" and any(entry.startImage is not None for entry in prompts):
    raise ToolError("startImage is for klein; zImage takes none")
  likenesses = startLikenesses(prompts)
  requireInRange("references count", len(references), referencesRange)
  seed = resolveSeed(seed, variants)
  seeds = [seed + variant for variant in range(variants)]
  started = time.monotonic()
  async with heldComfyLock(context):
    try:
      with reportedAsToolError():
        manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
        files = workflowGraphs.modelFiles(manifest["models"])
        modelKeys = workflowGraphs.modelKeysOf(generationGraph(model, files, subjects[0][1], references, width, height,
          seed, steps, "sample"), manifest["models"])
        await anyio.to_thread.run_sync(requireInstalled, manifest, modelKeys)
        with reportedFileErrors():
          stagedReferences = [await anyio.to_thread.run_sync(jobFolders.stageImage, layout.stagedInputFolder, path)
            for path in references]
          starts = {entry.label: None if entry.startImage is None else await anyio.to_thread.run_sync(
            stageStartImage, entry.startImage, width, height, likeness) for entry, likeness in zip(prompts, likenesses)}
        settings = await anyio.to_thread.run_sync(prepareComfyUI, "generateImages", manifest, modelKeys,
          progressReporter(context))
        jobName = jobFolders.newJobName("generateImages")
        with reportedFileErrors():
          record = jobFolders.JobRecord(layout.jobsFolder / jobName, "generateImages", {"model": model,
            "prompts": [{"label": label, "prompt": prompt, "startImage": entry.startImage, "likeness": likeness}
            for (label, prompt), entry, likeness in zip(subjects, prompts, likenesses)], "variants": variants,
            "seed": seed, "width": width, "height": height, "steps": steps, "references": references},
            settings.comfyuiVersion, settings.launchFlags, {key: manifest["models"][key]["sha256"] for key in modelKeys})
        referenceImages = [staged["staged"] for staged in stagedReferences]
        log.info("generateImages job %s: model %s, labels %s, seeds %s, %sx%s, %s steps, references %s", jobName, model,
          [label for label, _ in subjects], seeds, width, height, steps, referenceImages)
        runs = [generationRuns.PromptRun(f"{label} seed {imageSeed}", {"label": label, "seed": imageSeed},
          generationGraph(model, files, prompt, referenceImages, width, height, imageSeed, steps,
          jobFolders.filenamePrefix(record.folder, f"{label}-{imageSeed}"), starts[label])) for label, prompt in subjects
          for imageSeed in seeds]
        runner = generationRuns.PromptRunner(comfy.client, comfy, "generateImages", record, layout.outputFolder,
          generationDeadlineSeconds, context.report_progress)
        with reportedWithJobFolder(record.folder):
          results = await runner.run(runs)
    finally:
      comfy.markUsed()
  with reportedWithJobFolder(record.folder):
    images, cells = await anyio.to_thread.run_sync(describeGenerated, results)
    sheet = await anyio.to_thread.run_sync(previewSheets.generationSheet, cells, variants if variants > 1 else None)
    outputFiles.writeAtomically(record.folder / "sheet.jpg", sheet)
  return [Image(data=sheet, format="jpeg"), {"job": jobName, "folder": str(record.folder), "model": model,
    "seconds": round(time.monotonic() - started, 1), "images": images, "references": stagedReferences}]


class TexturePromptEntry(BaseModel):
  model_config = ConfigDict(extra="forbid")
  label: str
  prompt: str
  startImage: str | None = None
  likeness: float | None = None


def textureSizes(surface, aspect):
  """The generation size and the finished size a quarter of it, both (width, height)."""
  if surface != "trim" and aspect is not None:
    raise ToolError(f"aspect is for trim; {surface} textures generate at {textureSide}x{textureSide}")
  height = trimHeights[aspect or "4:1"] if surface == "trim" else textureSide
  return (textureSide, height), (textureSide // finishedReduction, height // finishedReduction)


def startLikenesses(prompts):
  """Each entry's likeness: none without a start image, else the given one (0-0.9) or 0.5."""
  likenesses = []
  for entry in prompts:
    if entry.startImage is None:
      if entry.likeness is not None:
        raise ToolError(f"prompt {entry.label}: likeness is for a startImage")
      likenesses.append(None)
      continue
    likeness = defaultLikeness if entry.likeness is None else entry.likeness
    requireInRange(f"prompt {entry.label} likeness", likeness, likenessRange)
    likenesses.append(likeness)
  return likenesses


def prepareStartImage(source, size, tiling):
  """A start image checked to have the generation's aspect and to tile where the texture tiles, wrap-resized to size,
  and staged."""
  sourcePath = outputFiles.requireSourceFile(source, "startImage")
  rgb = textureOperations.readTexture(sourcePath)
  height, width = rgb.shape[:2]
  if width * size[1] != height * size[0]:
    raise ValueError(f"startImage {sourcePath} is {width}x{height}; it must have the generation's {size[0]}x{size[1]} "
      "aspect")
  failures = textureOperations.seamFailures(textureOperations.seamRatios(rgb), tiling)
  if failures:
    raise ValueError(f"startImage {sourcePath} does not tile ({', '.join(failures)}); a start image must tile where the "
      "texture tiles")
  staged = jobFolders.writeStagedImage(layout.stagedInputFolder,
    imageOperations.toImage(textureOperations.wrapResize(rgb, size, tiling)))
  return {"path": str(sourcePath), "originalSize": [width, height], "staged": staged}


def finishedFacts(rgb, worldUnitsPerRepeat):
  """measureTexture of a finished-size texture without its seams, with texel density and feature size in world units
  when the repeat is given."""
  facts = textureOperations.measureTexture(rgb)
  del facts["seamRatios"]
  if worldUnitsPerRepeat is not None:
    facts |= {"texelsPerUnit": round(rgb.shape[1] / worldUnitsPerRepeat, 2),
      "featureSizeUnits": round(worldUnitsPerRepeat / facts["medianFrequency"], 2)}
  return facts


def describeTextures(results, starts, tiling, finishedSize, worldUnitsPerRepeat):
  """Each generated texture's entry, its sheet cell (the finished-size texture tiled), and its seam failures."""
  images, cells, failures = [], [], []
  for result in results:
    if len(result["outputs"]) != 1:
      raise ValueError(f"{result['label']} seed {result['seed']} saved {len(result['outputs'])} files, not one")
    path = result["outputs"][0]["path"]
    rgb = imageOperations.readImage(path)[..., :3]
    seams = textureOperations.seamRatios(rgb)
    failed = textureOperations.seamFailures(seams, tiling)
    if failed:
      failures.append(f"{result['label']} seed {result['seed']} ({', '.join(failed)})")
    finished = textureOperations.wrapResize(rgb, finishedSize, tiling)
    cells.append((imageOperations.toImage(textureOperations.tiled(finished, tiling)),
      f"{result['label']} {result['seed']}"))
    start = starts[result["label"]]
    images.append({"label": result["label"], "seed": result["seed"], "path": str(path), "width": rgb.shape[1],
      "height": rgb.shape[0], "seconds": result["seconds"], "startImage": None if start is None else start["path"],
      "likeness": None if start is None else start["likeness"], "seamRatios": seams,
      "finished": finishedFacts(finished, worldUnitsPerRepeat)})
  return images, cells, failures


def textureGraph(files, definition, prompt, negativePrompt, size, tiling, seed, steps, cfg, filenamePrefix, start):
  if start is None:
    return workflowGraphs.sdxlTextureGraph(files, definition["prefix"] + prompt, negativePrompt, size, tiling, seed,
      steps, cfg, filenamePrefix)
  return workflowGraphs.sdxlTextureGraph(files, definition["prefix"] + prompt, negativePrompt, size, tiling, seed, steps,
    cfg, filenamePrefix, start["staged"], round(1 - start["likeness"], 4))


@guardedTool()
async def generateTextures(context: Context, surface: Literal["ground", "wall", "roof", "trim"],
    prompts: list[TexturePromptEntry], variants: int = 2, seed: int | None = None,
    tiling: Literal["both", "horizontal"] | None = None, aspect: Literal["4:1", "2:1"] | None = None, steps: int = 30,
    cfg: float = 6.5, negativePrompt: str | None = None, worldUnitsPerRepeat: float | None = None):
  """Generate seamless textures with SDXL and seamless tiling, 1024 px wide. surface sets the framing put before each
  prompt and the default negative prompt: ground (top-down), wall (straight-on front elevation: plaster, timber, stone
  courses, planks), roof (shingles or tiles in rows), or trim (a horizontal band: beams, cornices, friezes). tiling is
  both or horizontal (wrapping across x only), by default horizontal for trim and both otherwise. Ground, wall, and roof
  generate 1024x1024; trim 1024x256, or 1024x512 with aspect 2:1. prompts are 1-16 {label, prompt, startImage,
  likeness}: label names the files ([a-z][A-Za-z0-9]{0,47}, unique), prompt is 1-2000 characters, and startImage (an
  absolute path of an opaque texture with the generation's aspect that tiles where the texture tiles, such as a guide
  texture) makes it image to image: it is wrap-resized to the generation size and encoded through the seamless VAE, and
  likeness (0-0.9, default 0.5) keeps that much of it (denoise 1 - likeness). Each prompt gets variants (1-8) images,
  at most 16 in all; variant k uses seed + k. steps 10-60, cfg 1-12. A texture whose seam ratio on an axis it tiles is
  over 1.5 fails the call, naming it; the files stay in the job folder. Returns a contact sheet of the textures at the
  finished size (a quarter: 256x256, 256x64, 256x128) tiled 2x2 (3 across for horizontal), then job, folder, surface,
  tiling, size, finishedSize, seconds, images (label, seed, path, width, height, seconds, startImage, likeness,
  seamRatios, and finished: brightness, contrast, saturation, largeScaleStd, octaveShares, medianFrequency measured on
  the finished-size wrap-downsample, with texelsPerUnit and featureSizeUnits when worldUnitsPerRepeat (1-1000) is
  given), and reference (EQ's medians for the surface)."""
  requireInRange("prompts count", len(prompts), promptsRange)
  requireInRange("variants", variants, variantsRange)
  if len(prompts) * variants > generationImagesLimit:
    raise ToolError(f"prompts x variants is {len(prompts)}x{variants} = {len(prompts) * variants}; it must be at most "
      f"{generationImagesLimit}")
  subjects = subjectsOf(prompts)
  likenesses = startLikenesses(prompts)
  definition = textureSurfaces.surfaces[surface]
  tiling = tiling or definition["tiling"]
  size, finishedSize = textureSizes(surface, aspect)
  requireInRange("steps", steps, textureStepsRange)
  requireInRange("cfg", cfg, textureCFGRange)
  if negativePrompt is None:
    negativePrompt = definition["negativePrompt"]
  else:
    negativePrompt = negativePrompt.strip()
    requireInRange("negativePrompt length", len(negativePrompt), promptLengthRange)
  if worldUnitsPerRepeat is not None:
    requireInRange("worldUnitsPerRepeat", worldUnitsPerRepeat, worldUnitsRange)
  seed = resolveSeed(seed, variants)
  seeds = [seed + variant for variant in range(variants)]
  started = time.monotonic()
  async with heldComfyLock(context):
    try:
      with reportedAsToolError():
        manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
        files = workflowGraphs.modelFiles(manifest["models"])
        modelKeys = workflowGraphs.modelKeysOf(textureGraph(files, definition, "sample", negativePrompt, size, tiling,
          seed, steps, cfg, "sample", None), manifest["models"])
        await anyio.to_thread.run_sync(requireInstalled, manifest, modelKeys)
        starts = {}
        with reportedFileErrors():
          for entry, likeness in zip(prompts, likenesses):
            starts[entry.label] = None if entry.startImage is None else (await anyio.to_thread.run_sync(
              prepareStartImage, entry.startImage, size, tiling)) | {"likeness": likeness}
        settings = await anyio.to_thread.run_sync(prepareComfyUI, "generateTextures", manifest, modelKeys,
          progressReporter(context))
        jobName = jobFolders.newJobName("generateTextures")
        with reportedFileErrors():
          record = jobFolders.JobRecord(layout.jobsFolder / jobName, "generateTextures", {"surface": surface,
            "prompts": [{"label": label, "prompt": prompt, "startImage": entry.startImage, "likeness": likeness}
            for (label, prompt), entry, likeness in zip(subjects, prompts, likenesses)], "variants": variants,
            "seed": seed, "tiling": tiling, "size": list(size), "steps": steps, "cfg": cfg,
            "negativePrompt": negativePrompt, "worldUnitsPerRepeat": worldUnitsPerRepeat},
            settings.comfyuiVersion, settings.launchFlags, {key: manifest["models"][key]["sha256"] for key in modelKeys})
        log.info("generateTextures job %s: surface %s, tiling %s, labels %s, seeds %s, %sx%s, %s steps, cfg %s, starts %s",
          jobName, surface, tiling, [label for label, _ in subjects], seeds, size[0], size[1], steps, cfg,
          {label: start["staged"] for label, start in starts.items() if start is not None})
        runs = [generationRuns.PromptRun(f"{label} seed {imageSeed}", {"label": label, "seed": imageSeed},
          textureGraph(files, definition, prompt, negativePrompt, size, tiling, imageSeed, steps, cfg,
          jobFolders.filenamePrefix(record.folder, f"{label}-{imageSeed}"), starts[label]))
          for label, prompt in subjects for imageSeed in seeds]
        runner = generationRuns.PromptRunner(comfy.client, comfy, "generateTextures", record, layout.outputFolder,
          generationDeadlineSeconds, context.report_progress)
        with reportedWithJobFolder(record.folder):
          results = await runner.run(runs)
    finally:
      comfy.markUsed()
  with reportedWithJobFolder(record.folder):
    images, cells, failures = await anyio.to_thread.run_sync(describeTextures, results, starts, tiling, finishedSize,
      worldUnitsPerRepeat)
  if failures:
    raise ToolError(f"seamless tiling failed, seam ratios over {textureOperations.tilingSeamRatio}: "
      f"{'; '.join(failures)}; the job's files are in {record.folder}")
  with reportedWithJobFolder(record.folder):
    sheet = await anyio.to_thread.run_sync(previewSheets.generationSheet, cells, variants if variants > 1 else None)
    outputFiles.writeAtomically(record.folder / "sheet.jpg", sheet)
  return [Image(data=sheet, format="jpeg"), {"job": jobName, "folder": str(record.folder), "surface": surface,
    "tiling": tiling, "size": list(size), "finishedSize": list(finishedSize),
    "seconds": round(time.monotonic() - started, 1), "images": images, "reference": definition["reference"]}]


def writtenImage(data):
  """Encoded image bytes back as RGBA floats, so a preview shows exactly what was written."""
  with PillowImage.open(io.BytesIO(data)) as image:
    return numpy.asarray(image.convert("RGBA"), dtype=numpy.float64) / 255


def encodingQuality(imageFormat, quality, formats):
  """The quality to encode imageFormat with: none for PNG, which refuses one, else quality or the default."""
  if imageFormat != "PNG":
    return defaultQuality if quality is None else quality
  if quality is not None:
    lossySuffixes = [suffix for suffix, name in formats.items() if name != "PNG"]
    raise ValueError(f"quality is for {', '.join(lossySuffixes)}; PNG is lossless")
  return None


def writeImage(values, destinationPaths, imageFormat, quality, overwrite):
  """RGB or RGBA floats encoded and written to every destination; the bytes written."""
  data = imageOperations.encodeImage(imageOperations.toImage(values), imageFormat, quality)
  outputFiles.writeDestinations(destinationPaths, data, overwrite)
  return data


@guardedTool()
def exportImage(source: str, destination: str, width: int, height: int, focusX: float = 0.5, focusY: float = 0.5,
    quality: int | None = None, overwrite: bool = False):
  """Crop and scale an image to exactly width x height (each 16-4096) and write it to destination (.png, .jpg, .jpeg,
  or .webp) with no metadata. The crop covers the target aspect, centred on focusX, focusY (0-1 across and down) as far
  as the image allows, then Lanczos scales it down; an upscale is refused (generate larger instead). quality (50-100,
  default 90) is for .jpg and .webp. Transparency is kept in PNG and WebP and refused for JPEG. destination is absolute
  in an existing folder; an existing file is replaced only with overwrite. Returns a preview (over dark, light, and a
  checkerboard when transparent) and path, width, height, bytes, and scale (output pixels per source pixel)."""
  requireInRange("width", width, exportSideRange)
  requireInRange("height", height, exportSideRange)
  requireInRange("focusX", focusX, focusRange)
  requireInRange("focusY", focusY, focusRange)
  if quality is not None:
    requireInRange("quality", quality, qualityRange)
  with reportedFileErrors():
    sourcePath = outputFiles.requireSourceFile(source, "source")
    destinationPath = outputFiles.checkDestination(destination, tuple(exportFormats), overwrite)
    imageFormat = exportFormats[destinationPath.suffix.lower()]
    encodedQuality = encodingQuality(imageFormat, quality, exportFormats)
    rgba = imageOperations.readImage(sourcePath)
    keepsTransparency = imageOperations.hasTransparency(rgba)
    if keepsTransparency and imageFormat == "JPEG":
      raise ToolError(f"{sourcePath} has transparent pixels, which JPEG cannot hold; export to .png or .webp")
    sourceWidth, sourceHeight = imageOperations.imageSize(rgba)
    box, reduction = imageOperations.coverBox((sourceWidth, sourceHeight), (width, height), focusX, focusY)
    if reduction < 1:
      raise ToolError(f"exporting {sourceWidth}x{sourceHeight} to {width}x{height} would upscale {1 / reduction:.2f}x; "
        "generate larger")
    exported = imageOperations.resizePremultiplied(rgba, (width, height), box)
    data = writeImage(exported if keepsTransparency else exported[..., :3], [destinationPath], imageFormat,
      encodedQuality, overwrite)
  preview = previewSheets.imagePreview(writtenImage(data))
  return [Image(data=preview, format="jpeg"), {"path": str(destinationPath), "width": width, "height": height,
    "bytes": len(data), "scale": round(1 / reduction, 3)}]


@guardedTool()
def cutMedallion(source: str, destinations: list[str], size: int = 128, circle: list[float] | None = None,
    margin: int = 1, overwrite: bool = False):
  """Cut a round coin out of an image into a square RGBA PNG icon, transparent outside the disc, and write the same file
  to each of 1-4 destinations (absolute .png paths in existing folders, such as both gender folders of an icon pack;
  existing files are replaced only with overwrite). The disc spans size - 2 * margin pixels of a size x size icon (size
  16-256, margin 0-16 and at most size / 4). The rim is where the coin, brighter or more coloured than what lies
  outside it, ends: a drop shadow only darkens the background, so it is left out, and a coin seen slightly from below
  is cut at its face. The rim is fitted by least squares; a fit whose rim is found within 3% of the circle on under 85%
  of it, or that runs past the image, is refused, and so is an image with no rim. circle [cx, cy, r] in source pixels
  (pixel i spans i to i+1) replaces the detection. Returns a review (the source with the circle drawn on it, and the
  icon at 20, 28, 32, 46, and 48 px on black and white plus 32 px magnified) and circle, residual (RMS px from the
  circle), rimCoverage (share of the circle where the rim was found), size, bytes, and destinations; residual and
  rimCoverage are null for a given circle."""
  requireInRange("destinations count", len(destinations), destinationsRange)
  requireInRange("size", size, medallionSizeRange)
  requireInRange("margin", margin, medallionMarginRange)
  if 4 * margin > size:
    raise ToolError(f"margin is {margin}; for size {size} it must be at most {size // 4}")
  if circle is not None and len(circle) != 3:
    raise ToolError(f"circle {circle} must be [cx, cy, r]")
  with reportedFileErrors():
    sourcePath = outputFiles.requireSourceFile(source, "source")
    destinationPaths = [outputFiles.checkDestination(destination, (".png",), overwrite) for destination in destinations]
    outputFiles.requireDistinct(destinationPaths)
    rgba = imageOperations.readImage(sourcePath)
    if circle is None:
      detection = discDetection.findDisc(rgba)
      chosenCircle = detection["circle"]
      residual, rimCoverage = round(detection["residual"], 2), round(detection["rimCoverage"], 3)
    else:
      chosenCircle, residual, rimCoverage = tuple(circle), None, None
      discDetection.requireInside(chosenCircle, imageOperations.imageSize(rgba))
    data = writeImage(discDetection.cutDisc(rgba, chosenCircle, size, margin), destinationPaths, "PNG", None, overwrite)
  review = previewSheets.medallionReview(rgba, chosenCircle, writtenImage(data), destinationPaths[0].stem)
  return [Image(data=review, format="png"), {"circle": [round(value, 1) for value in chosenCircle],
    "residual": residual, "rimCoverage": rimCoverage, "size": size, "bytes": len(data),
    "destinations": [str(path) for path in destinationPaths]}]


def readCutOutSource(source, destination, quality, overwrite):
  """The source as RGBA floats, the checked destination, its format and encoding quality; refuses transparency."""
  sourcePath = outputFiles.requireSourceFile(source, "source")
  destinationPath = outputFiles.checkDestination(destination, tuple(cutOutFormats), overwrite)
  imageFormat = cutOutFormats[destinationPath.suffix.lower()]
  encodedQuality = encodingQuality(imageFormat, quality, cutOutFormats)
  rgba = imageOperations.readImage(sourcePath)
  if imageOperations.hasTransparency(rgba):
    raise ValueError(f"{sourcePath} has transparent pixels; cutOut makes the alpha, so flatten it first")
  return sourcePath, rgba, destinationPath, imageFormat, encodedQuality


def stageSource(rgba):
  return jobFolders.writeStagedImage(layout.stagedInputFolder, imageOperations.toImage(rgba[..., :3]))


async def removeBackground(context, sourcePath, rgba, arguments):
  """The job name, its folder, and the mask BiRefNet saved there for the source, staged at its own size to match."""
  sourceSize = imageOperations.imageSize(rgba)
  async with heldComfyLock(context):
    try:
      with reportedAsToolError():
        manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
        files = workflowGraphs.modelFiles(manifest["models"])
        modelKeys = workflowGraphs.modelKeysOf(workflowGraphs.backgroundRemovalGraph(files, "sample.png", sourceSize,
          "sample"), manifest["models"])
        await anyio.to_thread.run_sync(requireInstalled, manifest, modelKeys)
        with reportedFileErrors():
          staged = await anyio.to_thread.run_sync(stageSource, rgba)
        settings = await anyio.to_thread.run_sync(prepareComfyUI, "cutOut", manifest, modelKeys,
          progressReporter(context))
        jobName = jobFolders.newJobName("cutOut")
        with reportedFileErrors():
          record = jobFolders.JobRecord(layout.jobsFolder / jobName, "cutOut", arguments, settings.comfyuiVersion,
            settings.launchFlags, {key: manifest["models"][key]["sha256"] for key in modelKeys})
        log.info("cutOut job %s: background removal of %s, staged as %s", jobName, sourcePath, staged)
        runner = generationRuns.PromptRunner(comfy.client, comfy, "cutOut", record, layout.outputFolder,
          generationDeadlineSeconds, context.report_progress)
        with reportedWithJobFolder(record.folder):
          [result] = await runner.run([generationRuns.PromptRun("mask", {"label": "mask"},
            workflowGraphs.backgroundRemovalGraph(files, staged, sourceSize, jobFolders.filenamePrefix(record.folder,
            "mask")))])
    finally:
      comfy.markUsed()
  if len(result["outputs"]) != 1:
    raise ToolError(f"the background removal saved {len(result['outputs'])} files, not one; they are in {record.folder}")
  return jobName, record.folder, result["outputs"][0]["path"]


def readMaskCutout(rgba, maskPath):
  return imageOperations.maskCutout(rgba, imageOperations.readImage(maskPath))


@guardedTool()
async def cutOut(context: Context, source: str, destination: str, alpha: Literal["backgroundRemoval", "maxChannel"],
    box: list[int] | None = None, anchor: Literal["center", "bottom"] | None = None, margin: int = 0,
    alphaThreshold: float | None = None, quality: int | None = None, overwrite: bool = False):
  """Cut a subject out of an opaque image (absolute path; RGB, RGBA without transparency, or L, turned upright by its
  EXIF orientation) into an RGBA file at destination (.png, or .webp with quality 50-100, default 90), with no
  metadata. alpha maxChannel lifts an emissive subject off black: the border ring's brightest channel value is the black
  point, levels map it to 0, alpha is the brightest channel left and colour is divided by it, so the cutout laid over
  black is the levelled source exactly and every background pixel at or under the black point is transparent; a black
  point over 16/255 is refused (the background is not black). alpha backgroundRemoval runs BiRefNet in ComfyUI on the
  source at its own size (starting ComfyUI if needed) and takes alpha from its mask, saved in a job folder
  (ComfyUI\\output\\mcp\\<job>). The cutout is trimmed to its subject (the pixels at alphaThreshold or above, or every
  visible one), then with box [width, height] (each 16-4096) contain-fitted (an enlargement is refused) inside margin
  (0-512) px on every side, centred (anchor center, the default) or with anchor bottom centred across and standing
  margin px above the bottom; without box (which anchor needs) it keeps its size with margin px of transparency around
  it. alphaThreshold (0.05-0.95) makes alpha binary after the fit, an opaque maxChannel pixel showing the levelled
  source (the cutout over black); without it soft alpha is kept. Colour under transparent pixels is filled from the
  nearest visible colours, so linear filtering never darkens the edge. destination is absolute in an existing folder;
  an existing file is replaced only with overwrite. Returns a preview over dark, light, and a checkerboard, and path,
  width, height, bytes, transparentShare, opaqueShare (alpha at least 0.5), and partialShare (alpha between 0 and 1) of
  the written pixels with EQ's foliage cards as reference, subjectBox (left, top, right, bottom in source pixels), scale,
  blackPoint (maxChannel, in levels of 255), and job and mask (backgroundRemoval); the others are null."""
  if box is not None:
    if len(box) != 2:
      raise ToolError(f"box {box} must be [width, height]")
    requireInRange("box width", box[0], cutOutBoxRange)
    requireInRange("box height", box[1], cutOutBoxRange)
    anchor = "center" if anchor is None else anchor
  elif anchor is not None:
    raise ToolError(f"anchor {anchor} places the subject in a box; pass box or leave anchor out")
  requireInRange("margin", margin, cutOutMarginRange)
  if box is not None and 2 * margin >= min(box):
    raise ToolError(f"margin is {margin}; for box {box} it must be at most {(min(box) - 1) // 2}")
  if alphaThreshold is not None:
    requireInRange("alphaThreshold", alphaThreshold, alphaThresholdRange)
  if quality is not None:
    requireInRange("quality", quality, qualityRange)
  with reportedFileErrors():
    sourcePath, rgba, destinationPath, imageFormat, encodedQuality = await anyio.to_thread.run_sync(readCutOutSource,
      source, destination, quality, overwrite)
  job = jobFolder = maskPath = blackPoint = None
  if alpha == "maxChannel":
    with reportedFileErrors():
      cutout, blackPoint = await anyio.to_thread.run_sync(imageOperations.maxChannelCutout, rgba)
  else:
    job, jobFolder, maskPath = await removeBackground(context, sourcePath, rgba, {"source": str(sourcePath),
      "destination": str(destinationPath), "alpha": alpha, "box": box, "anchor": anchor, "margin": margin,
      "alphaThreshold": alphaThreshold, "quality": quality})
    with reportedWithJobFolder(jobFolder):
      cutout = await anyio.to_thread.run_sync(readMaskCutout, rgba, maskPath)
  with reportedFileErrors():
    finished, bounds, scale = await anyio.to_thread.run_sync(imageOperations.finishCutout, cutout,
      alpha == "maxChannel", box, anchor, margin, alphaThreshold)
    data = await anyio.to_thread.run_sync(writeImage, finished, [destinationPath], imageFormat, encodedQuality,
      overwrite)
  written = await anyio.to_thread.run_sync(writtenImage, data)
  height, width = written.shape[:2]
  log.info("cutOut %s with %s: subject %s at scale %.3f, black point %s, into %s", sourcePath, alpha, bounds, scale,
    blackPoint, destinationPath)
  preview = await anyio.to_thread.run_sync(previewSheets.imagePreview, written)
  return [Image(data=preview, format="jpeg"), {"path": str(destinationPath), "width": width, "height": height,
    "bytes": len(data), "transparentShare": round(float((written[..., 3] == 0).mean()), 3),
    "opaqueShare": round(float((written[..., 3] >= 0.5).mean()), 3),
    "partialShare": round(float(((written[..., 3] > 0) & (written[..., 3] < 1)).mean()), 3), "reference": cutOutReference,
    "subjectBox": list(bounds), "scale": round(scale, 3), "blackPoint": blackPoint, "job": job,
    "mask": None if maskPath is None else str(maskPath)}]


def requireOptionalRange(name, value, valueRange):
  if value is not None:
    requireInRange(name, value, valueRange)


def readPowerOfTwoTexture(text, role):
  """An opaque texture whose sides are powers of two, as RGB floats, and its path."""
  path = outputFiles.requireSourceFile(text, role)
  rgb = textureOperations.readTexture(path)
  height, width = rgb.shape[:2]
  if not (textureOperations.isPowerOfTwo(width) and textureOperations.isPowerOfTwo(height)):
    raise ValueError(f"{role} {path} is {width}x{height}; its sides must be powers of two")
  return path, rgb


def guideTextures(paths, longSide):
  """The guide textures as RGB floats, each wrap-downsampled to the finished texture's long side when larger."""
  guides = []
  for text in paths:
    rgb = textureOperations.readTexture(outputFiles.requireSourceFile(text, "guide"))
    height, width = rgb.shape[:2]
    scale = longSide / max(width, height)
    if scale < 1:
      rgb = textureOperations.wrapResize(rgb, (max(1, round(width * scale)), max(1, round(height * scale))), "both")
    guides.append(rgb)
  return guides


def resolvedTargets(surface, guideTargets, arguments):
  """Each target's value and where it came from: the argument, else the guide, else the surface's EQG default (which
  brightness, required without a guide, has none of)."""
  defaults = textureSurfaces.defaultTargets(surface)
  targets = {}
  for name in textureSurfaces.targetNames:
    if arguments[name] is not None:
      targets[name] = {"value": arguments[name], "source": "argument"}
    elif guideTargets is not None:
      targets[name] = {"value": guideTargets[name], "source": "guide"}
    else:
      targets[name] = {"value": defaults[name], "source": "eqgDefault"}
  return targets


def checkedTexture(values, tiling, role):
  """8-bit RGB of float colours, refused unless it tiles on the tiling axes; with its pixels as floats."""
  image = imageOperations.toImage(values)
  pixels = numpy.asarray(image, dtype=numpy.float64) / 255
  failures = textureOperations.seamFailures(textureOperations.seamRatios(pixels), tiling)
  if failures:
    raise ValueError(f"the {role} does not tile ({', '.join(failures)}); start from a texture that tiles")
  return image, pixels


@guardedTool()
def finishTexture(source: str, destination: str, surface: Literal["ground", "wall", "roof", "trim"], width: int = 256,
    tiling: Literal["both", "horizontal"] | None = None, guide: list[str] = [], brightness: float | None = None,
    contrast: float | None = None, saturation: float | None = None, largeScaleStd: float | None = None,
    worldUnitsPerRepeat: float | None = None, overwrite: bool = False):
  """Finish a generated texture into an EQ texture: an 8-bit RGB PNG at destination (absolute, existing folder; replaced
  only with overwrite) with no metadata. source is an opaque texture whose sides are powers of two; it is wrap-resized
  (Lanczos) to width (a power of two, 16-1024, at most the source's; the height keeps the source's aspect), its
  large-scale shading flattened to at most largeScaleStd, then set to contrast (luma deviation), brightness (luma
  mean), and saturation (mean HSV saturation). surface (ground, wall, roof, trim) sets tiling (horizontal for trim, else
  both; seams are checked only on the axes that tile) and the default targets, EQ's own medians for the surface. guide
  is 0-16 absolute paths of a zone's own opaque textures (zonewright's findAssets and getAsset give each texture's
  file): each target then comes from the guides' median, measured the same way at the finished size, and the colour
  palette is mapped onto the guides' by the Monge-Kantorovich linear transfer of mean and covariance in CIELAB. A target
  passed as an argument overrides the guide's: brightness 0.05-0.9 (required without a guide; the README's material
  table), contrast 0.02-0.3, saturation 0-1, largeScaleStd 0.004-0.08. Refused when the targets push over 1% of channel
  values out of range or the result does not tile. Returns a preview (tiled 2x2, or 3 across for horizontal) and path,
  width, height, bytes, seamRatios, brightness, contrast, saturation, largeScaleStd, octaveShares, medianFrequency,
  clippedShare, targets (each value and source: argument, guide, or eqgDefault), guide, palette (the method, or null),
  texelsPerUnit and featureSizeUnits (with worldUnitsPerRepeat, 1-1000, else null), and reference (EQ's medians)."""
  if not textureOperations.isPowerOfTwo(width) or not finishedWidthRange[0] <= width <= finishedWidthRange[1]:
    raise ToolError(f"width is {width}; it must be a power of two, {finishedWidthRange[0]}-{finishedWidthRange[1]}")
  requireInRange("guide count", len(guide), guidesRange)
  arguments = {"brightness": brightness, "contrast": contrast, "saturation": saturation, "largeScaleStd": largeScaleStd}
  for name, value in arguments.items():
    requireOptionalRange(name, value, targetRanges[name])
  requireOptionalRange("worldUnitsPerRepeat", worldUnitsPerRepeat, worldUnitsRange)
  if not guide and brightness is None:
    raise ToolError("brightness is required without a guide; the README's material table gives EQ's values")
  tiling = tiling or textureSurfaces.surfaces[surface]["tiling"]
  with reportedFileErrors():
    sourcePath, rgb = readPowerOfTwoTexture(source, "source")
    destinationPath = outputFiles.checkDestination(destination, (".png",), overwrite)
    failures = textureOperations.seamFailures(textureOperations.seamRatios(rgb), tiling)
    if failures:
      raise ValueError(f"source {sourcePath} does not tile ({', '.join(failures)}); finish a texture that tiles where it "
        "should")
    sourceHeight, sourceWidth = rgb.shape[:2]
    if width > sourceWidth:
      raise ValueError(f"width {width} is wider than the source's {sourceWidth}; finishing never enlarges")
    height = width * sourceHeight // sourceWidth
    if height < finishedSideMinimum:
      raise ValueError(f"width {width} makes the {sourceWidth}x{sourceHeight} source {width}x{height}; both sides must be "
        f"at least {finishedSideMinimum}")
    resized = textureOperations.wrapResize(rgb, (width, height), tiling)
    guideTargets = None
    if guide:
      guideTargets, guideMean, guideCovariance = textureOperations.guideStatistics(guideTextures(guide, max(width,
        height)))
      resized = textureOperations.transferPalette(resized, guideMean, guideCovariance)
    targets = resolvedTargets(surface, guideTargets, arguments)
    finished, clippedShare = textureOperations.finishToTargets(resized, {name: target["value"]
      for name, target in targets.items()})
    if clippedShare > clippedShareLimit:
      raise ValueError(f"the targets push {clippedShare:.1%} of channel values out of range, over "
        f"{clippedShareLimit:.0%}; ease brightness, contrast, or saturation")
    image, pixels = checkedTexture(finished, tiling, "finished texture")
    data = imageOperations.encodeImage(image, "PNG")
    outputFiles.writeDestinations([destinationPath], data, overwrite)
  facts = textureOperations.measureTexture(pixels)
  log.info("finishTexture %s for %s at %sx%s with %s guides, targets %s, into %s", sourcePath, surface, width, height,
    len(guide), {name: target["value"] for name, target in targets.items()}, destinationPath)
  preview = previewSheets.panelsPreview([textureOperations.tiled(pixels, tiling)], True)
  densities = {"texelsPerUnit": None, "featureSizeUnits": None} if worldUnitsPerRepeat is None else {
    "texelsPerUnit": round(width / worldUnitsPerRepeat, 2),
    "featureSizeUnits": round(worldUnitsPerRepeat / facts["medianFrequency"], 2)}
  return [Image(data=preview, format="jpeg"), {"path": str(destinationPath), "width": width, "height": height,
    "bytes": len(data)} | facts | {"clippedShare": round(clippedShare, 4), "targets": targets, "guide": guide,
    "palette": paletteMethod if guide else None} | densities | {
    "reference": textureSurfaces.surfaces[surface]["reference"]}]


def litPreview(diffuse, normals):
  """The diffuse lit by the decoded normals from the top-left, scaled so a flat normal leaves it unchanged."""
  shading = numpy.clip(normals @ litDirection, 0, None) / litDirection[2]
  return diffuse * shading[..., None]


@guardedTool()
def deriveNormalMap(texture: str, destination: str, rmsTilt: float = 0.13, blurSigma: float = 0,
    tiling: Literal["both", "horizontal"] = "both", overwrite: bool = False):
  """Derive a normal map from a finished diffuse texture (absolute path, opaque, tiling on the tiling axes) into an
  8-bit RGB PNG at destination (absolute, existing folder; replaced only with overwrite), the way EQ's own normals are
  made: n = normalize(-k dL/dx, -k dL/dy, 1) from the sRGB luma L, optionally blurred with wrap (blurSigma 0-2 px), with
  central differences that wrap on the axes that tile (tiling both, or horizontal for a trim or transition strip), in
  the DirectX convention (green points down the image), stored as n * 0.5 + 0.5 with blue. k is solved so the RMS of
  the normals' x and y is rmsTilt (0.02-0.4, default 0.13, EQG ground's level); a diffuse that needs k outside 1-40 is
  refused as too flat or too busy. Returns a preview (the map tiled, and the diffuse lit from the top-left through it)
  and path, width, height, bytes, strength (k), rmsXY, meanBlue, seamRatios, and reference (EQ's)."""
  requireInRange("rmsTilt", rmsTilt, rmsTiltRange)
  requireInRange("blurSigma", blurSigma, blurSigmaRange)
  with reportedFileErrors():
    texturePath = outputFiles.requireSourceFile(texture, "texture")
    destinationPath = outputFiles.checkDestination(destination, (".png",), overwrite)
    rgb = textureOperations.readTexture(texturePath)
    failures = textureOperations.seamFailures(textureOperations.seamRatios(rgb), tiling)
    if failures:
      raise ValueError(f"texture {texturePath} does not tile ({', '.join(failures)}); wrapped differences need a texture "
        "that tiles")
    normals, strength = textureOperations.normalMap(rgb, rmsTilt, blurSigma, tiling)
    encoded = textureOperations.encodeNormals(normals)
    data = imageOperations.encodeImage(PillowImage.fromarray(encoded, "RGB"), "PNG")
    outputFiles.writeDestinations([destinationPath], data, overwrite)
  decoded = textureOperations.decodeNormals(encoded)
  log.info("deriveNormalMap %s with strength %.2f into %s", texturePath, strength, destinationPath)
  preview = previewSheets.panelsPreview([textureOperations.tiled(encoded / 255, tiling),
    textureOperations.tiled(litPreview(rgb, decoded), tiling)], False)
  return [Image(data=preview, format="jpeg"), {"path": str(destinationPath), "width": rgb.shape[1],
    "height": rgb.shape[0], "bytes": len(data), "strength": round(strength, 2),
    "rmsXY": [round(float(numpy.sqrt((decoded[..., axis] ** 2).mean())), 3) for axis in (0, 1)],
    "meanBlue": round(float(decoded[..., 2].mean()), 3),
    "seamRatios": textureOperations.seamRatios(encoded / 255), "reference": normalReference}]


@guardedTool()
def stitchTransition(ownTexture: str, neighborTexture: str, destination: str, style: Literal["soft", "hard"] = "soft",
    boundary: float = 0.5, wander: float = 0.15, ramp: float | None = None, seed: int = 0,
    worldUnitsPerRepeat: float | None = None, overwrite: bool = False):
  """Stitch a one-way transition strip for zonewright's paintTransition from two finished textures of the same
  power-of-two size that tile across x: pixel for pixel, unshifted, the bottom rows the neighbour's (the border side)
  and the top rows the own texture's, the last 1/16 of the rows at each edge pure. Ground to ground, or ground at the
  bottom and a wall at the top for a wall-foot strip. The border runs at boundary (0.3-0.7 of the height from the
  bottom), wandering up to wander (0-0.25) along a curve that repeats across the width, so the strip tiles along the
  border. style soft (EQG) mixes the two through a grainy ramp ramp tall (0.1-0.6 of the height, default 0.3); style
  hard (classic) cuts a ragged border with a 2 px fringe. seed (0-2^31-1) picks the curve and grain. The border band
  must stay inside the pure edges. Writes an 8-bit RGB PNG at destination (absolute, existing folder; replaced only
  with overwrite). Returns a preview (own, strip, neighbour, and mask, each 3 across) and path, width, height, bytes,
  seamRatios [along, across], pureShare, rampShare (rows holding mixed pixels), borderLengthRatio, reference, and
  paintTransition (worldUnitsPerRepeat, given here as the bases' repeat, 1-1000; width = repeat x height / width; and
  widthPerRepeat)."""
  requireInRange("boundary", boundary, boundaryRange)
  requireInRange("wander", wander, wanderRange)
  if style == "hard" and ramp is not None:
    raise ToolError("ramp is for style soft; a hard border has a 2 px fringe")
  ramp = defaultRamp if ramp is None else ramp
  requireInRange("ramp", ramp, rampRange)
  requireInRange("seed", seed, stitchSeedRange)
  requireOptionalRange("worldUnitsPerRepeat", worldUnitsPerRepeat, worldUnitsRange)
  with reportedFileErrors():
    ownPath, own = readPowerOfTwoTexture(ownTexture, "ownTexture")
    neighborPath, neighbor = readPowerOfTwoTexture(neighborTexture, "neighborTexture")
    destinationPath = outputFiles.checkDestination(destination, (".png",), overwrite)
    if own.shape != neighbor.shape:
      raise ValueError(f"ownTexture is {own.shape[1]}x{own.shape[0]} and neighborTexture {neighbor.shape[1]}x"
        f"{neighbor.shape[0]}; finish both at the same size, since the stitch is pixel for pixel")
    for role, path, rgb in (("ownTexture", ownPath, own), ("neighborTexture", neighborPath, neighbor)):
      failures = textureOperations.seamFailures(textureOperations.seamRatios(rgb), "horizontal")
      if failures:
        raise ValueError(f"{role} {path} does not tile across x ({', '.join(failures)}); the strip tiles along the border "
          "only if both do")
    height, width = own.shape[:2]
    low, high = textureOperations.borderBand(style, boundary, wander, ramp, height)
    margin = textureOperations.stitchEdgeMargin
    if low < margin or high > 1 - margin:
      rampText = f" and ramp {ramp}" if style == "soft" else ""
      raise ValueError(f"boundary {boundary} with wander {wander}{rampText} puts the border band at {low:.3f}-{high:.3f} "
        f"of the height; it must stay within {margin}-{1 - margin}")
    mask, borderRows = textureOperations.transitionMask((width, height), style, boundary, wander, ramp, seed)
    image, pixels = checkedTexture(textureOperations.stitch(own, neighbor, mask), "horizontal", "strip")
    data = imageOperations.encodeImage(image, "PNG")
    outputFiles.writeDestinations([destinationPath], data, overwrite)
  log.info("stitchTransition %s over %s, %s, boundary %s, wander %s, ramp %s, seed %s, into %s", ownPath, neighborPath,
    style, boundary, wander, ramp, seed, destinationPath)
  preview = previewSheets.panelsPreview([textureOperations.tiled(panel, "horizontal") for panel in (own, pixels,
    neighbor, numpy.repeat(mask[..., None], 3, axis=2))], True)
  return [Image(data=preview, format="jpeg"), {"path": str(destinationPath), "width": width, "height": height,
    "bytes": len(data), "seamRatios": textureOperations.seamRatios(pixels)} | textureOperations.stitchFacts(mask,
    borderRows) | {"reference": stitchReference, "paintTransition": {"worldUnitsPerRepeat": worldUnitsPerRepeat,
    "width": None if worldUnitsPerRepeat is None else round(worldUnitsPerRepeat * height / width, 3),
    "widthPerRepeat": height / width}}]


@guardedTool()
def reviewIcons(paths: list[str], sizes: list[int] = list(previewSheets.reviewSizes),
    backgrounds: list[str] = list(previewSheets.reviewBackgrounds)):
  """A review sheet of 1-10 icons (absolute paths of RGB, RGBA, or L images) at true pixel size: one row per icon, each
  of sizes (1-8 distinct, each 8-256 px) on each of backgrounds (1-4 #rrggbb), then 32 px magnified 4x
  nearest-neighbour on the first background. A sheet over 1568 px on a side is refused, since it would be shown
  scaled; split the call. Returns the PNG sheet and rows (the paths, top to bottom) and columns (left to right)."""
  requireInRange("paths count", len(paths), reviewPathsRange)
  requireInRange("sizes count", len(sizes), reviewSizesRange)
  for size in sizes:
    requireInRange("size", size, reviewSizeRange)
  if len(set(sizes)) != len(sizes):
    raise ToolError(f"sizes {sizes} repeat a size")
  requireInRange("backgrounds count", len(backgrounds), reviewBackgroundsRange)
  for background in backgrounds:
    if not colorPattern.fullmatch(background):
      raise ToolError(f"background {background!r} must be #rrggbb")
  with reportedFileErrors():
    icons = [(imageOperations.readImage(outputFiles.requireSourceFile(path, "icon")), Path(path).stem) for path in paths]
    sheet = previewSheets.iconReviewSheet(icons, sizes, backgrounds)
  return [Image(data=sheet, format="png"), {"rows": paths, "columns": previewSheets.reviewColumns(sizes, backgrounds)}]


serverSourcePaths = loadedServerSources()
serverSourceFingerprint = sourceSignatures(serverSourcePaths)
