"""The comfyui MCP server: runs this workstation's pinned ComfyUI portable on its GPU and keeps the install matched to
its pinned version and models."""
import atexit
import contextlib
import copy
import functools
import inspect
import logging
import os
import re
import sys
import threading
from pathlib import Path

import anyio
import anyio.from_thread
import anyio.to_thread
import PIL
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image as PillowImage
from pydantic import ConfigDict

from comfyuiClient import comfyAPI, comfyProcess, generationRuns, jobFolders, machineProfile, previewSheets, \
  toolingLayout, toolingLog, toolingManifest, toolingStatus, toolingSync, workflowGraphs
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
  "inputs for writing such a graph. Batch work by model, since switching model families reloads 7-15 GB, and judge "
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
  every call is logged and counted. images are 0-8 absolute paths of RGB, L, or fully opaque RGBA images: each is
  scaled (Lanczos) to a 1024 px long side, cropped under 16 px to multiples of 16, and written to ComfyUI's input folder
  as mcp/<sha256[:16]>.png, and every input whose value is exactly "$imageN" names image N (from 0); a placeholder
  without its image, or an image without its placeholder, is refused. The graph needs a SaveImage or SaveImageAdvanced
  node, whose filename_prefix is replaced so it saves into this call's job folder (ComfyUI\\output\\mcp\\<job>) as
  <nodeID>_00001_.png. timeoutSeconds (30-1500) bounds the run; on timeout it is cancelled. Returns a contact sheet of
  the outputs and job, folder, promptID, outputs (nodeID, path, width, height), seconds, and images (path,
  originalSize, preparedSize, scale, staged). Output nodes other than SaveImage, SaveImageAdvanced, and PreviewImage are
  refused, since they save where this server does not choose; a run that saves more than 40 files, the most a contact
  sheet shows, ends in an error naming the job folder."""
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
        try:
          stagedImages = [await anyio.to_thread.run_sync(jobFolders.stageImage, layout.stagedInputFolder, Path(path))
            for path in images]
        except (ValueError, OSError) as error:
          raise ToolError(str(error)) from error
        settings = await anyio.to_thread.run_sync(prepareComfyUI, "runWorkflow", manifest, modelKeys,
          progressReporter(context))
        described = await anyio.to_thread.run_sync(describeClasses, "runWorkflow",
          sorted({entry["class_type"] for entry in workflow.values()}))
        refuseForeignOutputNodes(workflow, described)
        jobName = jobFolders.newJobName("runWorkflow")
        record = jobFolders.JobRecord(layout.jobsFolder / jobName, "runWorkflow",
          {"images": images, "timeoutSeconds": timeoutSeconds}, settings.comfyuiVersion, settings.launchFlags,
          {key: manifest["models"][key]["sha256"] for key in modelKeys})
        runner = generationRuns.PromptRunner(comfy.client, comfy, "runWorkflow", record, layout.outputFolder,
          timeoutSeconds, context.report_progress)
        [result] = await runner.run([generationRuns.PromptRun("workflow", {},
          preparedGraph(workflow, stagedImages, saveNodeIDs, record.folder))])
    finally:
      comfy.markUsed()
  if len(result["outputs"]) > previewSheets.sheetCellsLimit:
    raise ToolError(f"the workflow saved {len(result['outputs'])} files, more than the {previewSheets.sheetCellsLimit} a "
      f"contact sheet shows; they are in {record.folder}")
  outputs, cells = await anyio.to_thread.run_sync(describeOutputs, result)
  description = {"job": jobName, "folder": str(record.folder), "promptID": result["promptID"], "outputs": outputs,
    "seconds": result["seconds"], "images": stagedImages}
  if not cells:
    return description
  sheet = await anyio.to_thread.run_sync(previewSheets.generationSheet, cells)
  jobFolders.writeAtomically(record.folder / "sheet.jpg", sheet)
  return [Image(data=sheet, format="jpeg"), description]


serverSourcePaths = loadedServerSources()
serverSourceFingerprint = sourceSignatures(serverSourcePaths)
