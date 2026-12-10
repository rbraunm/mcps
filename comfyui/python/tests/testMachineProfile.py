"""Machine profile staleness, choice, the usable-image gate, and the profiler's runs, on real files, the real manifest,
and the real registry fingerprint. The profiler's ComfyUI is replaced at its boundaries: a child process stand-in and an
HTTP server on 127.0.0.1 answering with payloads recorded from ComfyUI 0.38; one test runs a real ComfyProcess."""
import ast
import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import anyio
import numpy
from PIL import Image

import comfyFixtures
from comfyDoubles import ComfyProcessDouble, LocalComfyServer, loadPayload
from comfyuiClient import comfyAPI, comfyProcess, machineProfile, toolingLayout, toolingManifest, windowsProcesses, \
  workflowGraphs
from comfyuiClient.comfyProcess import ComfyUIRefused
from comfyuiClient.machineProfile import ProfileError

manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
benchmarkKeys = ["flux1VAE", "flux2VAE", "klein4B", "qwen3TextEncoder", "sdxlBase", "zImageTurbo"]
recordedJob = loadPayload("jobCompleted")
recordedSeconds = round((recordedJob["execution_end_time"] - recordedJob["execution_start_time"]) / 1000, 1)
familySeconds = {"zImage": recordedSeconds, "klein": recordedSeconds, "sdxlTexture": recordedSeconds}
completedScripts = [["pending", "in_progress", "completed"]] * 6
failedScripts = [["failed"]] + [["pending"]] * 5
failure = ("benchmarking {}: zImage cold: VAEDecodeTiled (node decode) raised RuntimeError: tiled VAE coding breaks "
  "seamless tiling; lower the size")


def withoutStartSeconds(benchmarks):
  return [{key: value for key, value in benchmark.items() if key != "startSeconds"} for benchmark in benchmarks]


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

  def profiler(self, scripts, reportProgress=None):
    """A profiler whose ComfyProcess stand-in talks to a LocalComfyServer running scripts, one per queued prompt."""
    (self.layout.comfyuiFolder / "input").mkdir(parents=True)
    (self.layout.comfyuiFolder / "output").mkdir()
    server = LocalComfyServer(self.layout.outputFolder)
    self.addCleanup(server.close)
    server.scripts += scripts
    self.comfyProcess = ComfyProcessDouble(comfyAPI.ComfyClient(server.baseURL))
    self.server = server
    self.progress = []

    async def recordProgress(*report):
      self.progress.append(report)

    return machineProfile.MachineProfiler(self.comfyProcess, self.layout, manifest, reportProgress or recordProgress,
      lambda *report: self.progress.append(report))

  def jobStates(self):
    return [json.loads((folder / "job.json").read_text(encoding="utf-8"))["state"]
      for folder in sorted(self.layout.jobsFolder.iterdir())]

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
    withoutHardware = copy.deepcopy(self.profile)
    del withoutHardware["hardware"]
    cases = [
      ([self.profile], ["the machine profile is not a JSON object"]),
      (self.changed(profileFormat=2), ["profile format 2 is not 1"]),
      (withoutHardware, ["the machine profile has the keys ['benchmarkModels', 'benchmarks', 'comfyuiVersion', "
        "'launchFlags', 'profileFormat'], not ['benchmarkModels', 'benchmarks', 'comfyuiVersion', 'hardware', "
        "'launchFlags', 'profileFormat']"]),
      (self.changed(launchFlags=["--listen", "0.0.0.0"]), ["launch flags ['--listen', '0.0.0.0'] are not a benchmarked "
        "candidate"]),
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
    profile = anyio.run(self.profiler(completedScripts * 2).profile)
    jobFolders = sorted(self.layout.jobsFolder.iterdir())
    queuedPrefixes = [body["prompt"]["save"]["inputs"]["filename_prefix"] for method, path, body in self.server.requests
      if path == "/prompt"]
    self.assertEqual(self.comfyProcess.events, [("stop",), ("start", "profileMachine", ()), ("stop",),
      ("start", "profileMachine", ("--force-fp16",)), ("stop",)])
    self.assertEqual({key: value for key, value in profile.items() if key != "benchmarks"}, {"profileFormat": 1,
      "comfyuiVersion": "0.38.0", "benchmarkModels": self.profile["benchmarkModels"], "hardware": self.profile["hardware"],
      "launchFlags": []})
    self.assertEqual(withoutStartSeconds(profile["benchmarks"]), [{"flags": [], "usable": True,
      "familySeconds": familySeconds}, {"flags": ["--force-fp16"], "usable": True, "familySeconds": familySeconds}])
    self.assertEqual(json.loads(self.layout.machineProfilePath.read_text(encoding="utf-8")), profile)
    self.assertEqual(queuedPrefixes, [f"mcp/{folder.name}/{family}-{run}" for folder in jobFolders
      for family in ("zImage", "klein", "sdxlTexture") for run in ("cold", "warm")])
    self.assertEqual([message for _, _, message in self.progress if "queued" in message], [
      f"benchmarking {flags}: {family} {run} queued ({index} of 6)" for flags in ("no flags", "--force-fp16")
      for index, (family, run) in enumerate([(family, run) for family in ("zImage", "klein", "sdxlTexture")
      for run in ("cold", "warm")], 1)])
    self.assertEqual(self.jobStates(), ["complete", "complete"])

  def testACandidateWhosePromptFailsIsUnusableWithTheWholeReasonAndTheOtherWins(self):
    profile = anyio.run(self.profiler(failedScripts + completedScripts).profile)
    self.assertEqual((profile["launchFlags"], withoutStartSeconds(profile["benchmarks"])), (["--force-fp16"], [
      {"flags": [], "usable": False, "familySeconds": {}, "reason": failure.format("no flags")},
      {"flags": ["--force-fp16"], "usable": True, "familySeconds": familySeconds}]))
    self.assertEqual((self.comfyProcess.events[-3:], self.jobStates()), ([("stop",),
      ("start", "profileMachine", ("--force-fp16",)), ("stop",)], ["failed", "complete"]))

  def testNoUsableCandidateFailsWithEveryReasonAndWritesNoProfile(self):
    with self.assertRaises(ProfileError) as raised:
      anyio.run(self.profiler(failedScripts * 2).profile)
    heading, benchmarks = str(raised.exception).split(": ", 1)
    self.assertEqual((heading, withoutStartSeconds(ast.literal_eval(benchmarks))), ("no launch flags give usable images "
      "on this machine", [{"flags": [], "usable": False, "familySeconds": {}, "reason": failure.format("no flags")},
      {"flags": ["--force-fp16"], "usable": False, "familySeconds": {}, "reason": failure.format("--force-fp16")}]))
    self.assertEqual((self.layout.machineProfilePath.exists(), self.comfyProcess.events[-1], self.jobStates()),
      (False, ("stop",), ["failed", "failed"]))

  def testACancelledProfileStopsComfyUIAndMarksTheJobCancelled(self):
    scopes = []

    async def cancelOnceRunning(*report):
      if report[2] == "benchmarking no flags: zImage cold running (1 of 6)":
        scopes[0].cancel()

    profiler = self.profiler([["in_progress"]] * 6, cancelOnceRunning)

    async def profileUntilCancelled():
      with anyio.CancelScope() as scope:
        scopes.append(scope)
        await profiler.profile()
      return scope.cancelled_caught

    self.assertEqual((anyio.run(profileUntilCancelled), self.comfyProcess.events, self.jobStates(),
      self.layout.machineProfilePath.exists()), (True, [("stop",), ("start", "profileMachine", ()), ("stop",)],
      ["cancelled"], False))

  def testAnotherRunningComfyUIStopsTheProfileWithItsOwnReason(self):
    comfyFixtures.requireNoComfyUIRunning()
    comfyFixtures.buildPortableTree(self.layout.comfyuiRoot, "0.38.0")
    (self.layout.comfyuiFolder / "input").mkdir()
    process = comfyProcess.ComfyProcess(self.layout, toolingLayout.repositoryFolder, workflowGraphs.requiredNodeClasses(),
      comfyProcess.readyDeadlineSeconds)
    self.addCleanup(process.stop)
    other = subprocess.Popen([str(self.layout.pythonPath), "-c", "import time; time.sleep(120)"],
      creationflags=subprocess.CREATE_NO_WINDOW)
    self.addCleanup(other.wait)
    self.addCleanup(other.kill)

    async def ignoreProgress(*report):
      pass

    with self.assertRaises(ComfyUIRefused) as raised:
      anyio.run(machineProfile.MachineProfiler(process, self.layout, manifest, ignoreProgress, lambda *report: None).profile)
    self.assertEqual((str(raised.exception), process.status(), self.layout.machineProfilePath.exists()),
      (f"a ComfyUI is already running (pid {other.pid}, {self.layout.pythonPath}); it holds GPU memory; close it first",
      {"state": "notStarted"}, False))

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
