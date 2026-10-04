"""The real server over stdio: comfyuiClient, comfyuiMcp, and a manifest staged into a temp folder and run as
python -m comfyuiMcp with its own comfyuiRoot and LOCALAPPDATA. Nothing in the server is replaced; the tests that
reach ComfyUI give it a fake portable whose main.py is the stub ComfyUI serving recorded 0.38 payloads."""
import hashlib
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
from mcp import Client, StdioServerParameters

import comfyFixtures
from comfyuiClient import toolingLayout, windowsProcesses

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
    self.assertEqual(self.server.session(steps), noArguments | {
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
    async def steps(client):
      return ([await callTool(client, name, arguments) for name, arguments in (("describeNodes", {"classTypes": ["KSampler"]}),
        ("runWorkflow", {"workflow": savingWorkflow}), ("profileMachine", None))],
        json.loads((await callTool(client, "getToolingStatus"))[1])["runWorkflow"])

    refusal = f"ComfyUI at {self.server.comfyuiRoot} is missing; run syncTooling"
    self.assertEqual(self.server.session(steps), ([(True, f"Error executing tool {name}: {refusal}", [])
      for name in ("describeNodes", "runWorkflow", "profileMachine")], {"calls": 1, "logFiles": ["runWorkflow.log"]}))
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
