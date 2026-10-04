"""The real server over stdio: comfyuiClient, comfyuiMcp, and a manifest staged into a temp folder and run as
python -m comfyuiMcp with its own comfyuiRoot and LOCALAPPDATA. Nothing is replaced."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters

import comfyFixtures
from comfyuiClient import toolingLayout

repositoryManifest = json.loads(toolingLayout.manifestPath.read_text(encoding="ascii"))


class StagedServer:
  def __init__(self, folder):
    self.repositoryPath = folder / "repository"
    for package in ("comfyuiClient", "comfyuiMcp"):
      shutil.copytree(toolingLayout.repositoryFolder / "python" / package, self.repositoryPath / "python" / package,
        ignore=shutil.ignore_patterns("__pycache__"))
    self.manifestPath = self.repositoryPath / "toolingManifest.json"
    shutil.copyfile(toolingLayout.manifestPath, self.manifestPath)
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


def touch(path):
  state = path.stat()
  os.utime(path, ns=(state.st_atime_ns, state.st_mtime_ns + 2_000_000_000))


class ServerToolsTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.server = StagedServer(self.folder)

  def testStatusOnAnEmptyRootIsExact(self):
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
      },
    })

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
      after = await callTool(client, "syncTooling")
      return before[0], after

    isErrorBefore, (isErrorAfter, text, progress) = self.server.session(steps)
    self.assertEqual((isErrorBefore, isErrorAfter, text, progress), (False, True, "Error executing tool syncTooling: "
      "comfyui server code changed on disk since this server started (comfyuiClient/toolingStatus.py); reconnect with "
      "/mcp to load it", []))

  def testSyncInstallsTheRootReportsProgressAndLogsEachAction(self):
    archivePin = comfyFixtures.buildPortableArchive(self.folder, "0.38.0")
    sources = self.folder / "sources"
    sources.mkdir()
    modelPin = comfyFixtures.buildModelPin(sources, "birefnet.safetensors", b"b" * 500, "background_removal")
    self.server.manifestPath.unlink()
    comfyFixtures.writeManifest(self.server.repositoryPath, archivePin, {"birefnet": modelPin})
    isError, text, progress = self.server.call("syncTooling")
    result = json.loads(text)
    logLines = (self.server.localAppData / "comfyui" / "logs" / "comfyui.log").read_text(encoding="utf-8").splitlines()
    self.assertEqual((isError, result["actions"], result["status"]["comfyui"]["state"]), (False, [
      {"tool": "comfyui", "action": "installed", "version": "0.38.0"},
      {"tool": "model", "action": "downloaded", "key": "birefnet"},
    ], "installed"))
    self.assertEqual(progress, [
      (archivePin["size"], archivePin["size"], "downloading ComfyUI 0.38.0"),
      (0, None, "extracting ComfyUI 0.38.0"),
      (500, 500, "downloading birefnet"),
    ])
    self.assertEqual([line.split(" ", 2)[2] for line in logLines if " sync " in line], [
      "INFO comfyuiClient.toolingSync sync {'tool': 'comfyui', 'action': 'installed', 'version': '0.38.0'}",
      "INFO comfyuiClient.toolingSync sync {'tool': 'model', 'action': 'downloaded', 'key': 'birefnet'}",
    ])

  def testASecondSyncWaitsForTheFirstAndSaysSo(self):
    comfyFixtures.buildPortableTree(self.server.comfyuiRoot, "0.38.0")
    sources = self.folder / "sources"
    sources.mkdir()
    modelBytes = b"c" * (128 * 1024 * 1024)
    modelPin = comfyFixtures.buildModelPin(sources, "large.safetensors", modelBytes, "checkpoints")
    (self.server.comfyuiRoot / "ComfyUI" / "models" / "checkpoints" / "large.safetensors").write_bytes(modelBytes)
    self.server.manifestPath.unlink()
    comfyFixtures.writeManifest(self.server.repositoryPath, repositoryManifest["comfyui"], {"large": modelPin})

    async def steps(client):
      results = []

      async def sync():
        results.append(await callTool(client, "syncTooling"))

      async with anyio.create_task_group() as group:
        group.start_soon(sync)
        group.start_soon(sync)
      return results

    results = sorted(self.server.session(steps), key=lambda result: len(result[2]))
    self.assertEqual([(isError, json.loads(text)["actions"], progress) for isError, text, progress in results], [
      (False, [{"tool": "model", "action": "verified", "key": "large"}], [(0, 1, "verifying large")]),
      (False, [{"tool": "model", "action": "verified", "key": "large"}],
        [(0, None, "waiting for another comfyui call"), (0, 1, "verifying large")]),
    ])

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


if __name__ == "__main__":
  unittest.main()
