"""The models the perception tools lean on: which ones, at which pinned revision, under which licence and how large, and
the process that runs them (modelWorker.py), started when one is needed and ended after idleSeconds without a job, so
that a server that waits holds nothing of the graphics card.

An optional part: without its packages every measure that needs a model stops with the line that installs them, and what
needs none works as before. The weights are fetched once from where their makers publish them into this machine's
models folder. No sound and no picture leaves the machine here."""
import atexit
import importlib.util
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
installLine = (".venv\\Scripts\\python.exe -m pip install --only-binary=:all: --index-url "
  "https://download.pytorch.org/whl/cu135 --extra-index-url https://pypi.org/simple -e \".[perception]\"")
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
}
models["hearAlike"] = models["hear"]


def modelOf(job):
  """What an answer says of the model it rests on."""
  return f"{models[job]['name']} at {models[job]['revision'][:8]}"


def isInstalled():
  return all(importlib.util.find_spec(name) is not None for name in neededPackages)


def requireInstalled(what):
  if not isInstalled():
    raise ProjectError(f"{what} needs models, which are an optional part of this server and are not installed; from the "
      f"reelwright folder: {installLine}")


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
    requireInstalled(models[job]["does"])
    if tools.modelsFolder is None:
      raise ProjectError("this machine has no folder for the models' weights: LOCALAPPDATA is not set")
    self.folder = tools.modelsFolder
    model = {**models[job], "folder": os.path.join(tools.modelsFolder, "hub")}
    if "url" in model:
      model["file"] = fetched(tools, model)
    with self.guard:
      if self.timer is not None:
        self.timer.cancel()
      process = self.started()
      try:
        body = pickle.dumps((job, {"model": model, **arguments}), protocol=5)
        process.stdin.write(struct.pack("<Q", len(body)) + body)
        process.stdin.flush()
        head = process.stdout.read(8)
        if len(head) < 8:
          raise OSError("it ended without an answer")
        done, told = pickle.loads(process.stdout.read(struct.unpack("<Q", head)[0]))
      except OSError as error:
        self.end()
        raise MediaError(f"the process that runs the models failed at {model['name']}: {error}") from error
      self.timer = threading.Timer(idleSeconds, self.stop)
      self.timer.daemon = True
      self.timer.start()
    if not done:
      kind, reason = told
      if kind == "missing":
        raise ProjectError(f"{model['name']} cannot be loaded ({reason}); from the reelwright folder: {installLine}")
      raise MediaError(f"{model['name']} failed: {reason}")
    return told


def fetched(tools, model):
  """The path of a weights file that is no model of the hub, fetched once and held to its published hash."""
  path = os.path.join(tools.modelsFolder, "torchaudio", os.path.basename(model["url"]))
  if not os.path.exists(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with unfinished(path) as partial:
      urllib.request.urlretrieve(model["url"], partial)
      if hashOf(partial) != model["sha256"]:
        raise MediaError(f"what {model['url']} gave is not the file it should be; nothing was kept")
  return path


runner = ModelRunner()
atexit.register(runner.stop)
