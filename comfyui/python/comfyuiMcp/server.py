"""The comfyui MCP server: keeps this workstation's ComfyUI portable install matched to its pinned version and models."""
import contextlib
import functools
import inspect
import logging
import os
import sys
import threading
from pathlib import Path

import anyio
import anyio.from_thread
import anyio.to_thread
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ConfigDict

from comfyuiClient import toolingLayout, toolingLog, toolingStatus, toolingSync
from comfyuiClient.toolingManifest import ManifestError
from comfyuiClient.toolingSync import SyncError

log = logging.getLogger(__name__)
serverPackageFolders = {Path(__file__).resolve().parent, Path(toolingLayout.__file__).resolve().parent}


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

server = MCPServer(name="comfyui", instructions=(
  f"Keeps the ComfyUI portable install at {layout.comfyuiRoot} matched to its version and models as pinned in this "
  "server's toolingManifest.json. getToolingStatus compares that install with the pins and never starts ComfyUI. "
  "syncTooling installs the pinned portable when the folder is missing, verifies every present pinned model by its "
  "SHA-256, and downloads missing ones; it never changes or removes anything else there but its own partial downloads, "
  "because the owner also uses that install by hand, so a ComfyUI version change and any unpinned model files are the "
  "owner's to handle."))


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


@guardedTool()
def getToolingStatus():
  """Compare the ComfyUI portable at comfyuiRoot with the pins in toolingManifest.json. comfyui.state is missing,
  broken (with reason), versionMismatch (with reportedVersion), or installed. Each pinned model is missing,
  sizeMismatch (with size), shadowed (shadowedBy names the same-named files ComfyUI would load instead, from
  models\\unet), or installed, judged by size (syncTooling checks hashes). unpinned lists the other files under
  ComfyUI\\models, apart from ComfyUI's put_*_here placeholders and its configs folder; interruptedDownloads lists the
  partial downloads a stopped sync left, which the next sync removes; extraModelPathsYAML says whether
  ComfyUI\\extra_model_paths.yaml exists, which ComfyUI loads at every start and which can put model folders ahead of
  ComfyUI\\models."""
  try:
    return toolingStatus.getToolingStatus(layout, toolingLayout.manifestPath)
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


serverSourcePaths = loadedServerSources()
serverSourceFingerprint = sourceSignatures(serverSourcePaths)
