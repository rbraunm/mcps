import json
import logging
import time

import anyio
import anyio.to_thread
import numpy
from PIL import Image

from comfyuiClient import generationRuns, jobFolders, outputFiles, windowsProcesses, workflowGraphs
from comfyuiClient.comfyProcess import ComfyUIError, ComfyUIRefused, LaunchSettings

log = logging.getLogger(__name__)
profileFormat = 1
profileKeys = ("benchmarkModels", "benchmarks", "comfyuiVersion", "hardware", "launchFlags", "profileFormat")
launchCandidates = ((), ("--force-fp16",))
benchmarkSide = 512
benchmarkPrompt = "a weathered stone wall with patches of moss, even daylight"
benchmarkNegativePrompt = "text, watermark"
# The warm run needs another seed: an identical graph would be answered from ComfyUI's cache without sampling.
benchmarkRuns = (("cold", 1), ("warm", 2))
benchmarkDeadlineSeconds = 600
referenceSide = 1024
usableLuminanceRange = (0.02, 0.98)
usableLuminanceDeviation = 0.02
staleAdvice = "run profileMachine"


class ProfileError(RuntimeError):
  pass


def benchmarkGraphs(modelPins, referenceImage, seed, prefixFor):
  """Each benchmarked family's graph at 512 px: zImage, klein with one reference, and the tiled SDXL texture."""
  files = workflowGraphs.modelFiles(modelPins)
  return {
    "zImage": workflowGraphs.zImageGraph(files, benchmarkPrompt, benchmarkSide, benchmarkSide, seed, 8,
      prefixFor("zImage")),
    "klein": workflowGraphs.kleinGraph(files, benchmarkPrompt, [referenceImage], benchmarkSide, benchmarkSide, seed, 4,
      prefixFor("klein")),
    "sdxlTexture": workflowGraphs.sdxlTextureGraph(files, benchmarkPrompt, benchmarkNegativePrompt,
      (benchmarkSide, benchmarkSide), "both", seed, 10, 6.5, prefixFor("sdxlTexture")),
  }


def benchmarkModels(modelPins):
  """{key: sha256} of every pinned model the benchmark loads; a change to any of them makes the profile stale."""
  graphs = benchmarkGraphs(modelPins, "mcp/reference.png", 1, lambda family: family)
  keys = sorted({key for graph in graphs.values() for key in workflowGraphs.modelKeysOf(graph, modelPins)})
  return {key: modelPins[key]["sha256"] for key in keys}


def profileProblems(layout, manifest):
  path = layout.machineProfilePath
  if not path.is_file():
    return ["no machine profile"]
  try:
    profile = json.loads(path.read_text(encoding="utf-8"))
  except ValueError as error:
    return [f"the machine profile is not JSON ({error})"]
  if not isinstance(profile, dict):
    return ["the machine profile is not a JSON object"]
  if profile.get("profileFormat") != profileFormat:
    return [f"profile format {profile.get('profileFormat')} is not {profileFormat}"]
  if sorted(profile) != list(profileKeys):
    return [f"the machine profile has the keys {sorted(profile)}, not {list(profileKeys)}"]
  problems = []
  # The flags are appended to ComfyUI's command line, where a later --listen or folder flag would win.
  if profile["launchFlags"] not in [list(candidate) for candidate in launchCandidates]:
    problems.append(f"launch flags {profile['launchFlags']} are not a benchmarked candidate")
  pinnedVersion = manifest["comfyui"]["version"]
  if profile["comfyuiVersion"] != pinnedVersion:
    problems.append(f"profiled ComfyUI {profile['comfyuiVersion']}, pinned {pinnedVersion}")
  pinnedModels = benchmarkModels(manifest["models"])
  for key in sorted(set(pinnedModels) | set(profile["benchmarkModels"])):
    if profile["benchmarkModels"].get(key) != pinnedModels.get(key):
      problems.append(f"benchmark model {key} changed")
  if profile["hardware"] != windowsProcesses.hardwareFingerprint():
    problems.append("hardware changed since profiling")
  return problems


def loadMachineProfile(layout, manifest):
  problems = profileProblems(layout, manifest)
  if problems:
    raise ProfileError(f"Machine profile is missing or stale ({'; '.join(problems)}); {staleAdvice}")
  return json.loads(layout.machineProfilePath.read_text(encoding="utf-8"))


def profileStatus(layout, manifest):
  problems = profileProblems(layout, manifest)
  if not layout.machineProfilePath.is_file():
    return {"state": "missing", "reasons": problems}
  if problems:
    return {"state": "stale", "reasons": problems}
  launchFlags = json.loads(layout.machineProfilePath.read_text(encoding="utf-8"))["launchFlags"]
  return {"state": "current", "reasons": [], "launchFlags": launchFlags}


def imageProblem(path):
  """Why a benchmark image is unusable (black, NaN-black, flat, or blown out), or None."""
  with Image.open(path) as image:
    pixels = numpy.asarray(image.convert("RGB"), dtype=numpy.float64) / 255
  luminance = pixels @ numpy.array([0.2126, 0.7152, 0.0722])
  mean, deviation = float(luminance.mean()), float(luminance.std())
  low, high = usableLuminanceRange
  if not low <= mean <= high:
    return f"{path.name} has mean luminance {mean:.3f}, outside {low}-{high}"
  if deviation < usableLuminanceDeviation:
    return f"{path.name} has luminance deviation {deviation:.3f}, under {usableLuminanceDeviation}"
  return None


def chooseLaunchFlags(benchmarks):
  """The usable candidate with the fewest warm seconds in all; fewer flags win a tie."""
  usable = [benchmark for benchmark in benchmarks if benchmark["usable"]]
  if not usable:
    raise ProfileError(f"no launch flags give usable images on this machine: {benchmarks}")
  return min(usable, key=lambda benchmark: (sum(benchmark["familySeconds"].values()), len(benchmark["flags"])))["flags"]


def syntheticReference():
  """A fixed colorful pattern standing in for a reference image."""
  axis = numpy.linspace(0, 1, referenceSide)
  red = numpy.outer(numpy.sin(axis * 9) * 0.5 + 0.5, numpy.ones(referenceSide))
  green = numpy.outer(numpy.ones(referenceSide), numpy.cos(axis * 7) * 0.5 + 0.5)
  blue = (red + green) / 2
  return Image.fromarray((numpy.stack([red, green, blue], axis=2) * 255).astype(numpy.uint8), "RGB")


def flagsText(flags):
  return " ".join(flags) if flags else "no flags"


class MachineProfiler:
  """Benchmarks each launch candidate on a fresh ComfyUI and writes machineProfile.json with the fastest usable one."""

  def __init__(self, comfyProcess, layout, manifest, reportProgress, reportBlockingProgress):
    self.comfyProcess = comfyProcess
    self.layout = layout
    self.manifest = manifest
    self.reportProgress = reportProgress
    self.reportBlockingProgress = reportBlockingProgress

  async def profile(self):
    await anyio.to_thread.run_sync(self.comfyProcess.stop)
    referenceImage = jobFolders.writeStagedImage(self.layout.stagedInputFolder, syntheticReference())
    benchmarks = [await self.benchmark(flags, referenceImage) for flags in launchCandidates]
    profile = {
      "profileFormat": profileFormat,
      "comfyuiVersion": self.manifest["comfyui"]["version"],
      "benchmarkModels": benchmarkModels(self.manifest["models"]),
      "hardware": windowsProcesses.hardwareFingerprint(),
      "launchFlags": list(chooseLaunchFlags(benchmarks)),
      "benchmarks": benchmarks,
    }
    outputFiles.writeAtomically(self.layout.machineProfilePath, (json.dumps(profile, indent=2) + "\n").encode("utf-8"))
    log.info("machine profile written: launch flags %s; benchmarks %s", profile["launchFlags"], benchmarks)
    return profile

  async def benchmark(self, flags, referenceImage):
    benchmark = {"flags": list(flags), "usable": False, "startSeconds": None, "familySeconds": {}}
    settings = LaunchSettings(self.manifest["comfyui"]["version"], tuple(flags))
    try:
      started = time.monotonic()
      await anyio.to_thread.run_sync(self.comfyProcess.ensureRunning, "profileMachine", settings,
        self.reportBlockingProgress)
      benchmark["startSeconds"] = round(time.monotonic() - started, 1)
      results = await self.runFamilies(flags, settings, referenceImage)
      problems = [problem for result in results for output in result["outputs"]
        if (problem := imageProblem(output["path"])) is not None]
      benchmark["familySeconds"] = {result["family"]: result["seconds"] for result in results if result["run"] == "warm"}
      benchmark["usable"] = not problems
      if problems:
        benchmark["reason"] = "; ".join(problems)
    except ComfyUIRefused:
      raise
    except (ComfyUIError, generationRuns.GenerationError) as error:
      benchmark["reason"] = str(error)
    finally:
      with anyio.CancelScope(shield=True):
        await anyio.to_thread.run_sync(self.comfyProcess.stop)
    log.info("benchmark %s: %s", flagsText(flags), benchmark)
    return benchmark

  async def runFamilies(self, flags, settings, referenceImage):
    jobFolder = self.layout.jobsFolder / jobFolders.newJobName("profileMachine")
    graphsByRun = {run: benchmarkGraphs(self.manifest["models"], referenceImage, seed,
      lambda family, run=run: jobFolders.filenamePrefix(jobFolder, f"{family}-{run}")) for run, seed in benchmarkRuns}
    # Each family's cold run comes right before its warm run, so the warm run finds its models loaded.
    prompts = [generationRuns.PromptRun(f"benchmarking {flagsText(flags)}: {family} {run}",
      {"family": family, "run": run, "seed": seed}, graphsByRun[run][family])
      for family in graphsByRun["cold"] for run, seed in benchmarkRuns]
    record = jobFolders.JobRecord(jobFolder, "profileMachine", {"launchFlags": list(flags)},
      settings.comfyuiVersion, flags, benchmarkModels(self.manifest["models"]))
    runner = generationRuns.PromptRunner(self.comfyProcess.client, self.comfyProcess, "profileMachine", record,
      self.layout.outputFolder, benchmarkDeadlineSeconds, self.reportProgress)
    return await runner.run(prompts)
