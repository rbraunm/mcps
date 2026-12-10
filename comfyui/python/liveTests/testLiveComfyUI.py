"""Tier 2: the real server, the real pinned ComfyUI, and the GPU (see liveFixtures). Run from python\\ with comfyuiRoot
set to the install:

  ..\\.venv\\Scripts\\python.exe -m unittest discover -s liveTests -p "test*.py"
"""
import base64
import hashlib
import io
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
from comfyuiClient import discDetection, windowsProcesses, workflowGraphs
from liveFixtures import LiveServer, imageSeamRatios, textureWorkflow, tilingSeamRatio

startingMessage = (0, None, "starting ComfyUI 0.38.0")
heroPrompt = "a painterly fantasy landscape of rolling green hills under a pale sky, no text"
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
    tiling = [["both", "horizontal"], {"default": "both"}]
    self.assertEqual({name: (entry["python_module"], entry["input"]) for name, entry in described.items()}, {
      "SeamlessTilingModel": ("custom_nodes.comfyuiMcpNodes", {"required": {"model": ["MODEL"], "tiling": tiling}}),
      "SeamlessTilingVAE": ("custom_nodes.comfyuiMcpNodes", {"required": {"vae": ["VAE"], "tiling": tiling}}),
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


  def testHorizontalTilingWrapsAcrossOnly(self):
    graph = textureWorkflow(54, True, size=(1024, 256), tiling="horizontal")
    with LiveServer() as server:
      started = time.monotonic()
      isError, result, _, _ = server.call("runWorkflow", {"workflow": graph})
      seconds = time.monotonic() - started
    if isError:
      self.fail(result)
    [output] = result["outputs"]
    seams = imageSeamRatios(output["path"])
    print(f"\nhorizontal tiling at 1024x256: seams {seams}, {seconds:.1f} s, {output['path']}")
    self.assertEqual((output["width"], output["height"]), (1024, 256))
    self.assertLessEqual(seams[0], tilingSeamRatio)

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
      "tileVAE": node("SeamlessTilingVAE", vae=["vae", 0], tiling="both"),
      "latent": node("EmptySD3LatentImage", width=512, height=512, batch_size=1),
      "decode": node("VAEDecodeTiled", samples=["latent", 0], vae=["tileVAE", 0], tile_size=512, overlap=64,
        temporal_size=64, temporal_overlap=8),
      "save": node("SaveImage", images=["decode", 0], filename_prefix="replacedByRunWorkflow"),
    }
    with LiveServer() as server:
      isError, text, _, _ = server.call("runWorkflow", {"workflow": workflow})
    self.assertEqual((isError, text), (True, "Error executing tool runWorkflow: workflow: VAEDecodeTiled (node decode) "
      "raised RuntimeError: tiled VAE coding breaks seamless tiling; lower the size"))


def imagePixels(path):
  with Image.open(path) as image:
    return numpy.asarray(image.convert("RGB"), dtype=numpy.int16)


def decodedSize(base64Text):
  with Image.open(io.BytesIO(base64.b64decode(base64Text))) as image:
    return image.format, image.size


class LiveGenerationTests(unittest.TestCase):
  def testZImageAt512StartsComfyUIAndReturnsTheSheetAndBothVariants(self):
    with LiveServer() as server:
      started = time.monotonic()
      isError, result, images, progress = server.callForImages("generateImages", {"model": "zImage",
        "prompts": [{"label": "hero", "prompt": heroPrompt}], "variants": 2, "seed": 1000, "width": 512, "height": 512})
      seconds = time.monotonic() - started
    if isError:
      self.fail(result)
    [(mimeType, sheet)] = images
    print(f"\nzImage 512 px, two variants with a ComfyUI start: {seconds:.1f} s; per image "
      f"{[image['seconds'] for image in result['images']]} s in ComfyUI; sheet {len(sheet)} base64 characters")
    self.assertEqual(progress[:2], [startingMessage, (0, 2, "hero seed 1000 queued (1 of 2)")])
    self.assertEqual([(image["label"], image["seed"], image["width"], image["height"], Path(image["path"]).name)
      for image in result["images"]], [("hero", 1000, 512, 512, "hero-1000_00001_.png"),
      ("hero", 1001, 512, 512, "hero-1001_00001_.png")])
    self.assertEqual((mimeType, decodedSize(sheet), (Path(result["folder"]) / "sheet.jpg").is_file()),
      ("image/jpeg", ("JPEG", (1024, 532)), True))
    self.assertGreater(int(numpy.abs(imagePixels(result["images"][0]["path"]) -
      imagePixels(result["images"][1]["path"])).max()), 32)

  def testTheSameSeedAfterStopComfyUIGivesTheSamePixels(self):
    arguments = {"model": "zImage", "prompts": [{"label": "hero", "prompt": heroPrompt}], "variants": 1, "seed": 4242,
      "width": 512, "height": 512}
    with LiveServer() as server:
      isError, first, _, _ = server.call("generateImages", arguments)
      stopped = server.call("stopComfyUI")[1]
      started = time.monotonic()
      isErrorAgain, second, _, progress = server.call("generateImages", arguments)
      secondSeconds = time.monotonic() - started
    if isError or isErrorAgain:
      self.fail((first, second))
    difference = numpy.abs(imagePixels(first["images"][0]["path"]) - imagePixels(second["images"][0]["path"]))
    print(f"\ndeterminism: max difference {int(difference.max())}/255, mean {difference.mean():.4f}, "
      f"{int((difference > 0).sum())} differing channel values; rerun with a fresh ComfyUI {secondSeconds:.1f} s")
    self.assertEqual((stopped["state"], progress[0], first["images"][0]["seed"], second["images"][0]["seed"]),
      ("stopped", startingMessage, 4242, 4242))
    self.assertEqual(int(difference.max()), 0)

  def testKleinWithASmallReferenceStagesItByContentAndReportsItsScale(self):
    folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, folder)
    referencePath = folder / "medallion.png"
    rows, columns = numpy.mgrid[0:94, 0:95]
    disc = (numpy.hypot(columns - 47, rows - 47) < 40)[..., None]
    Image.fromarray(numpy.where(disc, numpy.array([200, 160, 40]), numpy.array([130, 95, 50])).astype(numpy.uint8),
      "RGB").save(referencePath)
    with LiveServer() as server:
      started = time.monotonic()
      isError, result, _, _ = server.call("generateImages", {"model": "klein", "prompts": [{"label": "medallion",
        "prompt": "the same gold coin with a raised rim, front view"}], "variants": 1, "seed": 7, "width": 512,
        "height": 512, "references": [str(referencePath)]})
      seconds = time.monotonic() - started
    if isError:
      self.fail(result)
    [reference] = result["references"]
    stagedPath = liveFixtures.realLayout.stagedInputFolder / reference["staged"].split("/", 1)[1]
    [image] = result["images"]
    with Image.open(image["path"]) as saved:
      queuedGraph = json.loads(saved.text["prompt"])
      savedSize = saved.size
    print(f"\nklein 512 px with one reference and a ComfyUI start: {seconds:.1f} s ({image['seconds']} s in ComfyUI); "
      f"staged {reference['staged']}")
    self.assertEqual(reference, {"path": str(referencePath), "originalSize": [95, 94], "preparedSize": [1024, 1008],
      "scale": 10.779, "staged": f"mcp/{hashlib.sha256(stagedPath.read_bytes()).hexdigest()[:16]}.png"})
    self.assertEqual((queuedGraph["load0"]["inputs"]["image"], savedSize, (image["width"], image["height"])),
      (reference["staged"], (512, 512), (512, 512)))


class LiveTextureTests(unittest.TestCase):
  def testGenerateTexturesFromTextAndFromAStartImageTile(self):
    folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, folder)
    startPath = folder / "periodic.png"
    liveFixtures.periodicTexture(256, 11).save(startPath)
    calls = [("text", {"surface": "ground", "prompts": [{"label": "cobble", "prompt": "worn grey cobblestones with "
      "moss in the joints"}], "variants": 1, "seed": 61, "worldUnitsPerRepeat": 16}),
      ("startImage", {"surface": "wall", "prompts": [{"label": "plaster", "prompt": "rough whitewashed plaster wall",
      "startImage": str(startPath), "likeness": 0.5}], "variants": 1, "seed": 62})]
    results = {}
    with LiveServer() as server:
      for name, arguments in calls:
        started = time.monotonic()
        isError, result, imageCount, _ = server.call("generateTextures", arguments)
        if isError:
          self.fail(result)
        results[name] = (result, imageCount, time.monotonic() - started)
    for name, (result, _, seconds) in results.items():
      [image] = result["images"]
      print(f"\ngenerateTextures {name}: {seconds:.1f} s ({image['seconds']} s in ComfyUI), seams {image['seamRatios']}, "
        f"finished {image['finished']}, {image['path']}")
    for name, (result, imageCount, _) in results.items():
      [image] = result["images"]
      self.assertEqual((imageCount, image["width"], image["height"], result["finishedSize"]), (1, 1024, 1024,
        [256, 256]))
      self.assertLessEqual(max(image["seamRatios"]), tilingSeamRatio)
    self.assertEqual(results["startImage"][0]["images"][0]["startImage"], str(startPath))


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


class LiveCutOutTests(unittest.TestCase):
  def testBackgroundRemovalOfARedDiscOnWhiteFindsTheDiscWithIoUOfAtLeast098AndCutsAlongItsMask(self):
    folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, folder)
    sourcePath = folder / "redDisc.png"
    coverage = discDetection.circleCoverage((768, 768), (384.0, 384.0, 240.0))[..., None]
    source = numpy.round((1 - coverage) * 255 + coverage * numpy.array([200, 20, 30])).astype(numpy.uint8)
    Image.fromarray(source, "RGB").save(sourcePath)
    with LiveServer() as server:
      started = time.monotonic()
      isError, result, imageCount, progress = server.call("cutOut", {"source": str(sourcePath),
        "destination": str(folder / "redDiscCut.png"), "alpha": "backgroundRemoval"})
      seconds = time.monotonic() - started
    if isError:
      self.fail(result)
    with Image.open(result["mask"]) as maskImage, Image.open(result["path"]) as cutImage:
      mask = numpy.asarray(maskImage.convert("RGB"))[..., 0]
      cut = numpy.asarray(cutImage)
    disc, found = coverage[..., 0] >= 0.5, mask >= 128
    intersectionOverUnion = float((disc & found).sum() / (disc | found).sum())
    left, top, right, bottom = result["subjectBox"]
    print(f"\nbackground removal of a 768 px red disc with a ComfyUI start: {seconds:.1f} s; mask IoU "
      f"{intersectionOverUnion:.4f}; subject {result['subjectBox']}")
    self.assertEqual((imageCount, progress[0], progress[-1][2].startswith("mask done in"), (result["width"],
      result["height"]), cut.shape), (1, startingMessage, True, (right - left, bottom - top), (bottom - top, right - left, 4)))
    self.assertGreaterEqual(intersectionOverUnion, 0.98)
    self.assertEqual((bool((cut[..., 3] == mask[top:bottom, left:right]).all()),
      bool((cut[..., :3][cut[..., 3] > 0] == source[top:bottom, left:right][cut[..., 3] > 0]).all())), (True, True))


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
