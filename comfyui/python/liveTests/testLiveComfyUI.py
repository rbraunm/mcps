"""Tier 2: the real server, the real pinned ComfyUI, and the GPU (see liveFixtures). Run from python\\ with comfyuiRoot
set to the install:

  ..\\.venv\\Scripts\\python.exe -m unittest discover -s liveTests -p "test*.py"
"""
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import anyio
import numpy
import requests
from PIL import Image

import liveFixtures
from comfyuiClient import windowsProcesses, workflowGraphs
from liveFixtures import LiveServer, imageSeamRatios, textureWorkflow, tilingSeamRatio

startingMessage = (0, None, "starting ComfyUI 0.38.0")
seamlessEncodeEdgeRatio = 1.08
plainEncodeEdgeRatio = 1.3


def setUpModule():
  liveFixtures.requireLiveConditions()


def isProcessRunning(processID):
  return processID in {entry[0] for entry in windowsProcesses.listProcesses()}


class LiveStartupTests(unittest.TestCase):
  def testTheFirstCallStartsComfyUIWithOnlyThisServersNodesAndStopComfyUIEndsIt(self):
    profile = json.loads(liveFixtures.realProfilePath.read_text(encoding="utf-8"))
    with LiveServer() as server:
      started = time.monotonic()
      isError, described, _, progress = server.call("describeNodes", {"classTypes": ["SeamlessTilingModel",
        "SeamlessTilingVAE"]})
      startSeconds = time.monotonic() - started
      status = server.call("getToolingStatus")[1]
      processLog = (server.logFolder / "comfyuiProcess.log").read_text(encoding="utf-8")
      stopped = server.call("stopComfyUI")[1]
      statusAfterStop = server.call("getToolingStatus")[1]["process"]
    print(f"\nfirst call with a ComfyUI start: {startSeconds:.1f} s; stopComfyUI after {stopped['uptimeSeconds']} s")
    self.assertEqual((isError, progress), (False, [startingMessage]))
    self.assertEqual({name: (entry["python_module"], entry["input"]) for name, entry in described.items()}, {
      "SeamlessTilingModel": ("custom_nodes.comfyuiMcpNodes", {"required": {"model": ["MODEL"]}}),
      "SeamlessTilingVAE": ("custom_nodes.comfyuiMcpNodes", {"required": {"vae": ["VAE"]}}),
    })
    self.assertEqual((status["process"]["state"], status["process"]["launchFlags"], status["process"]["customNodesCurrent"],
      status["machineProfile"]["state"]), ("running", profile["launchFlags"], True, "current"))
    self.assertIn("Skipping seamlessTiling due to disable_all_custom_nodes and whitelist_custom_nodes", processLog)
    importedNodes = [line.split(": ", 1)[1] for line in processLog.splitlines() if " seconds: " in line]
    self.assertEqual(importedNodes, [str(server.repositoryPath / "customNodes" / "comfyuiMcpNodes")])
    self.assertEqual((stopped["state"], stopped["pid"], isProcessRunning(stopped["pid"]), statusAfterStop),
      ("stopped", status["process"]["pid"], False, {"state": "notStarted"}))


class LiveSeamlessTilingTests(unittest.TestCase):
  def testTheTiledGraphTilesTheSameGraphWithoutTheNodesDoesNotAndTilingAgainStillTiles(self):
    graphs = [textureWorkflow(51, True), textureWorkflow(51, False), textureWorkflow(52, True)]
    results = []
    with LiveServer() as server:
      for graph in graphs:
        callsBefore = server.call("getToolingStatus")[1]["runWorkflow"]["calls"]
        started = time.monotonic()
        isError, result, imageCount, _ = server.call("runWorkflow", {"workflow": graph})
        seconds = time.monotonic() - started
        if isError:
          self.fail(result)
        callsAfter = server.call("getToolingStatus")[1]["runWorkflow"]["calls"]
        [output] = result["outputs"]
        results.append({"seams": imageSeamRatios(output["path"]), "calls": callsAfter - callsBefore,
          "image": imageCount, "size": (output["width"], output["height"]), "seconds": seconds,
          "comfyuiSeconds": result["seconds"], "path": output["path"]})
      loggedGraphs = [call["workflow"] for call in server.runWorkflowCalls()]
    for label, result in zip(("tiled", "untiled", "tiled again"), results):
      print(f"\n{label}: seams {result['seams']}, {result['seconds']:.1f} s ({result['comfyuiSeconds']} s in ComfyUI), "
        f"{result['path']}")
    tiled, untiled, tiledAgain = results
    self.assertEqual([(result["calls"], result["image"], result["size"]) for result in results],
      [(1, 1, (1024, 1024))] * 3)
    self.assertEqual(loggedGraphs, graphs)
    self.assertLessEqual(max(tiled["seams"]), tilingSeamRatio)
    self.assertGreater(untiled["seams"][0], tilingSeamRatio)
    self.assertLessEqual(max(tiledAgain["seams"]), tilingSeamRatio)


  def testEncodingThroughTheSeamlessVAEMissesTheEdgesNoMoreThanTheInteriorAndThePlainVAEMissesThemMore(self):
    folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, folder)
    sourcePath = folder / "periodic.png"
    liveFixtures.periodicTexture(1024, 7).save(sourcePath)
    ratios = {}
    with LiveServer() as server:
      for isTiledEncode in (True, False):
        isError, result, _, _ = server.call("runWorkflow", {"workflow": liveFixtures.roundTripWorkflow(isTiledEncode),
          "images": [str(sourcePath)]})
        if isError:
          self.fail(result)
        ratios[isTiledEncode] = liveFixtures.edgeErrorRatios(sourcePath, result["outputs"][0]["path"])
    print(f"\nedge error against the interior (left, right, top, bottom): seamless encode {ratios[True]}, plain encode "
      f"{ratios[False]}")
    self.assertLessEqual(max(ratios[True]), seamlessEncodeEdgeRatio)
    self.assertGreaterEqual(min(ratios[False]), plainEncodeEdgeRatio)

  def testTheSeamlessVAERefusesTiledDecoding(self):
    node = workflowGraphs.node
    workflow = {
      "vae": node("VAELoader", vae_name=liveFixtures.modelFiles["flux1VAE"]),
      "tileVAE": node("SeamlessTilingVAE", vae=["vae", 0]),
      "latent": node("EmptySD3LatentImage", width=512, height=512, batch_size=1),
      "decode": node("VAEDecodeTiled", samples=["latent", 0], vae=["tileVAE", 0], tile_size=512, overlap=64,
        temporal_size=64, temporal_overlap=8),
      "save": node("SaveImage", images=["decode", 0], filename_prefix="replacedByRunWorkflow"),
    }
    with LiveServer() as server:
      isError, text, _, _ = server.call("runWorkflow", {"workflow": workflow})
    self.assertEqual((isError, text), (True, "Error executing tool runWorkflow: workflow: VAEDecodeTiled (node decode) "
      "raised RuntimeError: tiled VAE coding breaks seamless tiling; lower the size"))


class LiveRunWorkflowImageTests(unittest.TestCase):
  def testAnImageIsStagedByContentQueuedUnderItsStagedNameAndSavedAtItsPreparedSize(self):
    folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, folder)
    sourcePath = folder / "reference.png"
    rows, columns = numpy.mgrid[0:94, 0:95]
    Image.fromarray(numpy.stack([rows * 2, columns * 2, (rows + columns) % 256], axis=2).astype(numpy.uint8),
      "RGB").save(sourcePath)
    workflow = {"load": workflowGraphs.node("LoadImage", image="$image0"),
      "save": workflowGraphs.node("SaveImage", images=["load", 0], filename_prefix="replacedByRunWorkflow")}
    with LiveServer() as server:
      isError, result, imageCount, _ = server.call("runWorkflow", {"workflow": workflow, "images": [str(sourcePath)]})
    if isError:
      self.fail(result)
    [staged] = result["images"]
    stagedPath = liveFixtures.realLayout.stagedInputFolder / staged["staged"].split("/", 1)[1]
    [output] = result["outputs"]
    with Image.open(output["path"]) as saved, Image.open(stagedPath) as stagedImage:
      queuedGraph = json.loads(saved.text["prompt"])
      pixelDifference = int(numpy.abs(numpy.asarray(saved.convert("RGB"), dtype=numpy.int16)
        - numpy.asarray(stagedImage, dtype=numpy.int16)).max())
    self.assertEqual(staged, {"path": str(sourcePath), "originalSize": [95, 94], "preparedSize": [1024, 1008],
      "scale": 10.779, "staged": f"mcp/{hashlib.sha256(stagedPath.read_bytes()).hexdigest()[:16]}.png"})
    self.assertEqual((queuedGraph["load"]["inputs"]["image"], (output["width"], output["height"]), pixelDifference,
      imageCount), (staged["staged"], (1024, 1008), 0, 1))


class LiveCancelTests(unittest.TestCase):
  def testCancellingRunWorkflowEmptiesComfyUIsQueueAndMarksTheJobCancelled(self):
    with LiveServer() as server:
      server.call("describeNodes", {"classTypes": ["KSampler"]})
      comfyuiURL = server.call("getToolingStatus")[1]["process"]["url"]
      jobsBefore = set(liveFixtures.realLayout.jobsFolder.iterdir())
      cancelledProgress = []

      async def cancelOnceRunning():
        scope = anyio.CancelScope()

        async def record(done, total, message):
          cancelledProgress.append((done, total, message))
          if message.startswith("workflow running"):
            scope.cancel()

        with scope:
          await server.client.call_tool("runWorkflow", {"workflow": textureWorkflow(53, True, steps=60)},
            liveFixtures.callTimeoutSeconds, record)
        return scope.cancelled_caught

      started = time.monotonic()
      cancelled = server.portal.call(cancelOnceRunning)
      deadline = time.monotonic() + 30
      while True:
        queue = requests.get(f"{comfyuiURL}/queue", timeout=10).json()
        [jobFolder] = set(liveFixtures.realLayout.jobsFolder.iterdir()) - jobsBefore
        jobState = json.loads((jobFolder / "job.json").read_text(encoding="utf-8"))["state"]
        if (queue["queue_running"], queue["queue_pending"], jobState) == ([], [], "cancelled") or time.monotonic() > deadline:
          break
        time.sleep(0.5)
      emptiedSeconds = time.monotonic() - started
      afterwards = server.call("describeNodes", {"classTypes": ["KSampler"]})
    print(f"\ncancel: queue empty and job cancelled {emptiedSeconds:.1f} s after the call began")
    self.assertEqual((cancelled, cancelledProgress), (True, [(0, 1, "workflow queued (1 of 1)"),
      (0, 1, "workflow running (1 of 1)")]))
    self.assertEqual((queue["queue_running"], queue["queue_pending"], jobState), ([], [], "cancelled"))
    self.assertEqual((afterwards[0], startingMessage in afterwards[3]), (False, False))


class LiveRecoveryTests(unittest.TestCase):
  def testAKilledComfyUIIsReportedAndTheNextCallStartsAFreshOne(self):
    with LiveServer() as server:
      server.call("describeNodes", {"classTypes": ["KSampler"]})
      processID = server.call("getToolingStatus")[1]["process"]["pid"]
      subprocess.run(["taskkill", "/F", "/PID", str(processID)], capture_output=True, check=True)
      time.sleep(1)
      crashed = server.call("describeNodes", {"classTypes": ["KSampler"]})
      crashStatus = server.call("getToolingStatus")[1]["process"]
      started = time.monotonic()
      recovered = server.call("describeNodes", {"classTypes": ["KSampler"]})
      recoverySeconds = time.monotonic() - started
      newProcessID = server.call("getToolingStatus")[1]["process"]["pid"]
    print(f"\nrecovery start after the crash: {recoverySeconds:.1f} s")
    self.assertEqual((crashed[0], crashed[1].split(". Last output:")[0]), (True, "Error executing tool describeNodes: "
      "ComfyUI exited with code 1 during describeNodes; the next call starts a fresh one"))
    self.assertEqual((crashStatus["state"], crashStatus["lastCrash"]["exitCode"], crashStatus["lastCrash"]["during"]),
      ("crashed", 1, "describeNodes"))
    self.assertEqual((recovered[0], recovered[3], newProcessID != processID), (False, [startingMessage], True))

  def testChangedCustomNodeCodeRestartsComfyUIOnTheNextCall(self):
    with LiveServer() as server:
      server.call("describeNodes", {"classTypes": ["KSampler"]})
      processID = server.call("getToolingStatus")[1]["process"]["pid"]
      liveFixtures.touch(server.nodeFilePath)
      staleStatus = server.call("getToolingStatus")[1]["process"]
      started = time.monotonic()
      restarted = server.call("describeNodes", {"classTypes": ["SeamlessTilingModel"]})
      restartSeconds = time.monotonic() - started
      freshStatus = server.call("getToolingStatus")[1]["process"]
    print(f"\nrestart for changed custom node code: {restartSeconds:.1f} s")
    self.assertEqual((staleStatus["customNodesCurrent"], restarted[0], restarted[3]),
      (False, False, [(0, None, "restarting ComfyUI: custom node code changed")]))
    self.assertEqual((freshStatus["customNodesCurrent"], freshStatus["pid"] != processID, isProcessRunning(processID)),
      (True, True, False))


if __name__ == "__main__":
  unittest.main()
