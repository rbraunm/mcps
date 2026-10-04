"""Machine profile staleness, choice, the usable-image gate, and the profiler's runs, on real files, the real manifest,
and the real registry fingerprint. The profiler's ComfyUI is replaced at its boundaries: a child process stand-in and an
HTTP server on 127.0.0.1 answering with payloads recorded from ComfyUI 0.38."""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import anyio
import numpy
from PIL import Image

from comfyDoubles import ComfyProcessDouble, LocalComfyServer, loadPayload
from comfyuiClient import comfyAPI, machineProfile, toolingLayout, toolingManifest, windowsProcesses
from comfyuiClient.machineProfile import ProfileError

manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
benchmarkKeys = ["flux1VAE", "flux2VAE", "klein4B", "qwen3TextEncoder", "sdxlBase", "zImageTurbo"]


class MachineProfileTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.layout = toolingLayout.ToolingLayout(comfyuiRoot=self.folder / "ComfyUI", stateRoot=self.folder / "state")
    self.layout.stateRoot.mkdir()
    self.profile = {"profileFormat": 1, "comfyuiVersion": "0.38.0",
      "benchmarkModels": {key: manifest["models"][key]["sha256"] for key in benchmarkKeys},
      "hardware": windowsProcesses.hardwareFingerprint(), "launchFlags": ["--force-fp16"], "benchmarks": []}

  def writeProfile(self, profile):
    self.layout.machineProfilePath.write_text(json.dumps(profile), encoding="utf-8")

  def changed(self, **fields):
    profile = copy.deepcopy(self.profile)
    profile.update(fields)
    return profile

  def testTheBenchmarkLoadsSixPinnedModels(self):
    self.assertEqual(machineProfile.benchmarkModels(manifest["models"]),
      {key: manifest["models"][key]["sha256"] for key in benchmarkKeys})

  def testACurrentProfileHasNoProblemsAndLoads(self):
    self.writeProfile(self.profile)
    self.assertEqual((machineProfile.profileProblems(self.layout, manifest),
      machineProfile.loadMachineProfile(self.layout, manifest), machineProfile.profileStatus(self.layout, manifest)),
      ([], self.profile, {"state": "current", "reasons": [], "launchFlags": ["--force-fp16"]}))

  def testEachStalenessReasonIsReported(self):
    otherModels = self.profile["benchmarkModels"] | {"klein4B": "b" * 64}
    del otherModels["sdxlBase"]
    otherHardware = self.profile["hardware"] | {"logicalProcessors": 999}
    cases = [
      (self.changed(profileFormat=2), ["profile format 2 is not 1"]),
      (self.changed(comfyuiVersion="0.37.0"), ["profiled ComfyUI 0.37.0, pinned 0.38.0"]),
      (self.changed(benchmarkModels=otherModels), ["benchmark model klein4B changed", "benchmark model sdxlBase changed"]),
      (self.changed(hardware=otherHardware), ["hardware changed since profiling"]),
    ]
    for profile, reasons in cases:
      with self.subTest(reasons=reasons):
        self.writeProfile(profile)
        self.assertEqual(machineProfile.profileProblems(self.layout, manifest), reasons)

  def testAMissingProfileRefusesWithItsAdvice(self):
    with self.assertRaises(ProfileError) as raised:
      machineProfile.loadMachineProfile(self.layout, manifest)
    self.assertEqual((str(raised.exception), machineProfile.profileStatus(self.layout, manifest)),
      ("Machine profile is missing or stale (no machine profile); run profileMachine",
      {"state": "missing", "reasons": ["no machine profile"]}))

  def testAStaleProfileRefusesListingEveryReason(self):
    self.writeProfile(self.changed(comfyuiVersion="0.37.0", hardware={}))
    with self.assertRaises(ProfileError) as raised:
      machineProfile.loadMachineProfile(self.layout, manifest)
    self.assertEqual((str(raised.exception), machineProfile.profileStatus(self.layout, manifest)),
      ("Machine profile is missing or stale (profiled ComfyUI 0.37.0, pinned 0.38.0; hardware changed since profiling); "
      "run profileMachine", {"state": "stale", "reasons": ["profiled ComfyUI 0.37.0, pinned 0.38.0",
      "hardware changed since profiling"]}))

  def testAProfileThatIsNotJSONIsStale(self):
    self.layout.machineProfilePath.write_text("{", encoding="utf-8")
    self.assertEqual(machineProfile.profileStatus(self.layout, manifest), {"state": "stale", "reasons": [
      "the machine profile is not JSON (Expecting property name enclosed in double quotes: line 1 column 2 (char 1))"]})

  def testTheFastestUsableCandidateWinsAndFewerFlagsWinATie(self):
    plain = {"flags": [], "usable": True, "familySeconds": {"zImage": 7.0, "klein": 7.0}}
    forced = {"flags": ["--force-fp16"], "usable": True, "familySeconds": {"zImage": 6.0, "klein": 7.5}}
    broken = {"flags": ["--fast"], "usable": False, "familySeconds": {"zImage": 1.0, "klein": 1.0}}
    self.assertEqual([machineProfile.chooseLaunchFlags(benchmarks) for benchmarks in (
      [plain, forced, broken], [plain, forced | {"familySeconds": {"zImage": 6.0, "klein": 8.0}}],
      [forced, plain | {"familySeconds": {"zImage": 6.0, "klein": 7.5}}])], [["--force-fp16"], [], []])

  def testNoUsableCandidateRefusesWithTheBenchmarks(self):
    benchmarks = [{"flags": [], "usable": False, "reason": "black"}]
    with self.assertRaises(ProfileError) as raised:
      machineProfile.chooseLaunchFlags(benchmarks)
    self.assertEqual(str(raised.exception), f"no launch flags give usable images on this machine: {benchmarks}")

  def testTheProfilerBenchmarksEachCandidateOnAFreshStartAndWritesTheProfile(self):
    (self.layout.comfyuiFolder / "input").mkdir(parents=True)
    (self.layout.comfyuiFolder / "output").mkdir()
    server = LocalComfyServer(self.layout.outputFolder)
    self.addCleanup(server.close)
    server.scripts += [["pending", "in_progress", "completed"]] * 12
    comfyProcess = ComfyProcessDouble(comfyAPI.ComfyClient(server.baseURL))
    progress = []

    async def reportProgress(*report):
      progress.append(report)

    profile = anyio.run(machineProfile.MachineProfiler(comfyProcess, self.layout, manifest, reportProgress,
      lambda *report: progress.append(report)).profile)
    recorded = loadPayload("jobCompleted")
    seconds = round((recorded["execution_end_time"] - recorded["execution_start_time"]) / 1000, 1)
    familySeconds = {"zImage": seconds, "klein": seconds, "sdxlTexture": seconds}
    jobFolders = sorted(self.layout.jobsFolder.iterdir())
    queuedPrefixes = [body["prompt"]["save"]["inputs"]["filename_prefix"] for method, path, body in server.requests
      if path == "/prompt"]
    self.assertEqual(comfyProcess.events, [("stop",), ("start", "profileMachine", ()), ("stop",),
      ("start", "profileMachine", ("--force-fp16",)), ("stop",)])
    self.assertEqual({key: value for key, value in profile.items() if key != "benchmarks"}, {"profileFormat": 1,
      "comfyuiVersion": "0.38.0", "benchmarkModels": self.profile["benchmarkModels"], "hardware": self.profile["hardware"],
      "launchFlags": []})
    self.assertEqual([{key: value for key, value in benchmark.items() if key != "startSeconds"}
      for benchmark in profile["benchmarks"]], [{"flags": [], "usable": True, "familySeconds": familySeconds},
      {"flags": ["--force-fp16"], "usable": True, "familySeconds": familySeconds}])
    self.assertEqual(json.loads(self.layout.machineProfilePath.read_text(encoding="utf-8")), profile)
    self.assertEqual(queuedPrefixes, [f"mcp/{folder.name}/{family}-{run}" for folder in jobFolders
      for family in ("zImage", "klein", "sdxlTexture") for run in ("cold", "warm")])
    self.assertEqual([message for _, _, message in progress if "queued" in message or "starting" in message], [
      message for flags in ("no flags", "--force-fp16") for message in ["starting ComfyUI 0.38.0", *[
        f"benchmarking {flags}: {family} {run} queued ({index} of 6)" for index, (family, run) in enumerate(
        [(family, run) for family in ("zImage", "klein", "sdxlTexture") for run in ("cold", "warm")], 1)]]])
    self.assertEqual([json.loads((folder / "job.json").read_text(encoding="utf-8"))["state"] for folder in jobFolders],
      ["complete", "complete"])

  def testBlackFlatAndDetailedImagesAreJudged(self):
    random = numpy.random.default_rng(1)
    images = {"black.png": numpy.zeros((64, 64, 3), numpy.uint8), "flat.png": numpy.full((64, 64, 3), 128, numpy.uint8),
      "detailed.png": random.integers(0, 256, (64, 64, 3), dtype=numpy.uint8)}
    for name, pixels in images.items():
      Image.fromarray(pixels, "RGB").save(self.folder / name)
    self.assertEqual([machineProfile.imageProblem(self.folder / name) for name in images], [
      "black.png has mean luminance 0.000, outside 0.02-0.98",
      "flat.png has luminance deviation 0.000, under 0.02",
      None,
    ])


if __name__ == "__main__":
  unittest.main()
