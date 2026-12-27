"""The models the perception tools lean on: which ones, at which pinned revision, under which licence and how large, and
the process that runs them (modelWorker.py), started when one is needed and ended after idleSeconds without a job, so
that a server that waits holds nothing of the graphics card.

An optional part in two steps: its packages are installed, and the weights are fetched once, by the command fetchLine,
from where their makers publish them into this machine's models folder. Nothing fetches them unasked: until both are
done a tool that can do without models does, and says so in its answer, and one that cannot stops with the line that
is missing. No sound and no picture leaves the machine here."""
import atexit
import importlib.util
import json
import os
import pickle
import struct
import subprocess
import sys
import threading
import urllib.request

from videoEdit.mediaCache import hashOf
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, unfinished

idleSeconds = 90
longestJob = 900
installLine = (".venv\\Scripts\\python.exe -m pip install --only-binary=:all: --index-url "
  "https://download.pytorch.org/whl/cu135 --extra-index-url https://pypi.org/simple -e \".[perception]\"")
fetchLine = ".venv\\Scripts\\python.exe -m videoEdit.modelRunner"
readyFileName = "perceptionModels.json"
neededPackages = ("torch", "torchaudio", "torchvision", "transformers", "PIL")
# memory is what the model was measured to take of the graphics card at work, in MB; size what is fetched, in MB.
models = {
  "separate": {"name": "HDEMUCS_HIGH_MUSDB_PLUS", "revision": "a004b2790d73ffee", "licence": "MIT", "size": 335, "memory": 1300,
    "maker": "Meta, published with torchaudio", "does": "parts a song into drums, bass, voice and the rest",
    "url": "https://download.pytorch.org/torchaudio/models/hdemucs_high_trained.pt",
    "sha256": "a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816"},
  "transcribe": {"name": "openai/whisper-large-v3-turbo", "revision": "41f01f3fe87f28c78e2fbf8b568835947dd65ed9", "licence": "MIT",
    "size": 1620, "memory": 3200, "maker": "OpenAI", "does": "writes down what is said or sung"},
  "align": {"name": "facebook/wav2vec2-large-960h-lv60-self", "revision": "54074b1c16f4de6a5ad59affb4caa8f2ea03a119",
    "licence": "Apache-2.0", "size": 1262, "memory": 3000, "maker": "Meta", "does": "finds when known English words are said or sung"},
  "hear": {"name": "facebook/pe-a-frame-small", "revision": "e5fc71c1f0be50279f52f292390b589780079e13", "licence": "Apache-2.0",
    "size": 1763, "memory": 3600, "maker": "Meta", "does": "tells when a sound described in words is there"},
  "detect": {"name": "IDEA-Research/grounding-dino-tiny", "revision": "a2bb814dd30d776dcf7e30523b00659f4f141c71", "licence": "Apache-2.0",
    "size": 689, "memory": 2300, "maker": "IDEA Research", "does": "finds things described in words in a picture"},
  "read": {"name": "PP-OCRv6 (medium finder, small reader)", "revision": "4236c2b61741a259+fe049fb103f57443", "licence": "Apache-2.0",
    "size": 110, "memory": 900, "maker": "PaddlePaddle", "does": "reads text in a picture",
    "finder": {"name": "PaddlePaddle/PP-OCRv6_medium_det_safetensors", "revision": "4236c2b61741a259c091fd879dcc4edc339e916c"},
    "reader": {"name": "PaddlePaddle/PP-OCRv6_small_rec_safetensors", "revision": "fe049fb103f57443fe8840c54ed06b702f3c1de5"}},
  "depth": {"name": "depth-anything/Depth-Anything-V2-Small-hf", "revision": "5426e4f0f36572d16453bbda7a8389317b1bef99",
    "licence": "Apache-2.0", "size": 99, "memory": 900, "maker": "Depth Anything", "does": "tells what is near and what is far"},
  "look": {"name": "google/siglip2-base-patch16-256", "revision": "3f9f96cb90da5dbc758b01813f2f6f1aee24c1ab", "licence": "Apache-2.0",
    "size": 1536, "memory": 2300, "maker": "Google", "does": "holds pictures against descriptions in words"},
  "liken": {"name": "facebook/dinov2-with-registers-base", "revision": "a1d738ccfa7ae170945f210395d99dde8adb1805",
    "licence": "Apache-2.0", "size": 346, "memory": 1200, "maker": "Meta", "does": "tells whether two pictures show the same thing"},
  "speak": {"name": "gradium/phonon-31m-en", "revision": "a924866d9e6e2ad91fc3c797d3ef28587f021026", "licence": "Apache-2.0", "size": 104,
    "memory": 800, "maker": "Gradium", "does": "speaks English text in one voice"},
}
models["hearAlike"] = models["hear"]


def modelOf(job):
  """What an answer says of the model it rests on."""
  return f"{models[job]['name']} at {models[job]['revision'][:8]}"


def isInstalled():
  return all(importlib.util.find_spec(name) is not None for name in neededPackages)


def fetchedRevisions(tools):
  """{model: revision} of the weights that were fetched whole onto this machine."""
  path = None if tools.modelsFolder is None else os.path.join(tools.modelsFolder, readyFileName)
  if path is None or not os.path.exists(path):
    return {}
  with open(path, encoding="utf-8") as readyFile:
    recorded = json.load(readyFile)
  return {model["name"]: model["revision"] for model in models.values() if recorded.get(model["name"]) == model["revision"] and isThere(tools, model)}


def isThere(tools, model):
  """Whether a model's files are where they were fetched to: a clean-up of the hub's folder may have taken them."""
  if "url" in model:
    return os.path.exists(weightsFile(tools, model))
  parts = (model["finder"], model["reader"]) if "finder" in model else (model,)
  return all(os.path.isdir(os.path.join(tools.modelsFolder, "hub", f"models--{part['name'].replace('/', '--')}", "snapshots", part["revision"])) for part in parts)


def whatIsMissing(tools):
  """Why the models cannot be asked on this machine, with the line that changes it; None where they can."""
  if not isInstalled():
    return f"the packages of the optional perception part are not installed; from the reelwright folder: {installLine}"
  there = fetchedRevisions(tools)
  missing = [model for model in models.values() if there.get(model["name"]) != model["revision"]]
  if missing:
    size = sum(model["size"] for model in {model["name"]: model for model in missing}.values())
    return f"the weights of {len({model['name'] for model in missing})} models are not on this machine; from the reelwright folder this fetches them ({size / 1000:.1f} GB): {fetchLine}"
  return None


def requireModels(tools, what):
  if missing := whatIsMissing(tools):
    raise ProjectError(f"{what} needs models: {missing}")


class ModelRunner:
  """The one worker process of this server, and who may talk to it."""

  def __init__(self):
    self.process, self.guard, self.timer, self.complaints = None, threading.Lock(), None, None

  def started(self):
    if self.process is None or self.process.poll() is not None:
      environment = {**os.environ, "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1", "TRANSFORMERS_VERBOSITY": "error",
        "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "HF_HOME": self.folder}
      self.process = subprocess.Popen([sys.executable, "-m", "videoEdit.modelWorker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
    return self.process

  def stop(self):
    with self.guard:
      self.end()

  def end(self):
    if self.process is not None:
      self.process.kill()
      self.process.wait()
      self.process = None

  def run(self, tools, job, **arguments):
    """The answer of a job, run in the worker."""
    requireModels(tools, f"what {models[job]['does']}")
    self.folder = tools.modelsFolder
    model = {**models[job], "folder": os.path.join(tools.modelsFolder, "hub")}
    if "url" in model:
      model["file"] = weightsFile(tools, model)
    with self.guard:
      if self.timer is not None:
        self.timer.cancel()
      process = self.started()
      overdue = threading.Timer(longestJob, process.kill)
      overdue.start()
      try:
        body = pickle.dumps((job, {"model": model, **arguments}), protocol=5)
        process.stdin.write(struct.pack("<Q", len(body)) + body)
        process.stdin.flush()
        head = process.stdout.read(8)
        if len(head) < 8:
          raise OSError(f"it ended without an answer, or took longer than {longestJob} seconds")
        done, told = pickle.loads(process.stdout.read(struct.unpack("<Q", head)[0]))
      except OSError as error:
        self.end()
        raise MediaError(f"the process that runs the models failed at {model['name']}: {error}") from error
      finally:
        overdue.cancel()
      self.timer = threading.Timer(idleSeconds, self.stop)
      self.timer.daemon = True
      self.timer.start()
    if not done:
      kind, reason = told
      if kind == "missing":
        raise ProjectError(f"{model['name']} cannot be loaded ({reason}); from the reelwright folder: {installLine}")
      raise MediaError(f"{model['name']} failed: {reason}")
    return told


def weightsFile(tools, model):
  return os.path.join(tools.modelsFolder, "torchaudio", os.path.basename(model["url"]))


def fetchAll(tools, say):
  """Fetches the weights of every model, each at its pinned revision, and records which are there whole."""
  from huggingface_hub import snapshot_download
  there = fetchedRevisions(tools)
  for model in {model["name"]: model for model in models.values()}.values():
    if there.get(model["name"]) == model["revision"]:
      say(f"there: {model['name']}")
      continue
    say(f"fetching {model['name']} ({model['size']} MB, {model['licence']}), which {model['does']}")
    if "url" in model:
      path = weightsFile(tools, model)
      os.makedirs(os.path.dirname(path), exist_ok=True)
      if not os.path.exists(path) or hashOf(path) != model["sha256"]:
        with unfinished(path) as partial:
          urllib.request.urlretrieve(model["url"], partial)
          if hashOf(partial) != model["sha256"]:
            raise MediaError(f"what {model['url']} gave is not the file it should be; nothing was kept")
    for part in (model.get("finder"), model.get("reader")) if "finder" in model else () if "url" in model else (model,):
      snapshot_download(part["name"], revision=part["revision"], cache_dir=os.path.join(tools.modelsFolder, "hub"),
        ignore_patterns=["*.onnx", "onnx/*", "*.msgpack", "*.h5", "original/*", "*.gguf", "*.pdparams"])
    there[model["name"]] = model["revision"]
    with unfinished(os.path.join(tools.modelsFolder, readyFileName)) as partial, open(partial, "w", encoding="utf-8") as readyFile:
      json.dump(there, readyFile, indent=2)


runner = ModelRunner()
atexit.register(runner.stop)


def main():
  from videoEdit.mediaCache import MediaCache
  from videoEdit.mediaTools import machineFolder, toolsFromEnvironment
  if not isInstalled():
    raise SystemExit(whatIsMissing(toolsFromEnvironment(os.environ, MediaCache(os.path.join(machineFolder(os.environ), "mediaCache.sqlite3")))))
  fetchAll(toolsFromEnvironment(os.environ, MediaCache(os.path.join(machineFolder(os.environ), "mediaCache.sqlite3"))), print)


if __name__ == "__main__":
  main()
