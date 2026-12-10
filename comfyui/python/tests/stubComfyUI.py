"""Stands in for ComfyUI's main.py in a fake portable tree: records how it was launched, prints like ComfyUI, and serves
recorded 0.38 payloads on the --port it is given. stubBehaviour.json beside it picks the mode and the model files it
lists. A queued prompt is recorded in stubPrompts.jsonl and completes at once (in mode slowJobs, after 3 s in progress):
each SaveImage writes a PNG into ComfyUI's output folder, for a RemoveBackground graph a mask as large as its loaded
image (in mode narrowMasks, a column narrower), white over the middle half of each side and black elsewhere, for a
seamless tiling graph a striped texture as large as its latent or loaded image that wraps across x (and down y for
tiling both) and is sloped where it does not wrap (in mode seamedTextures, sloped across x too), and for any other
graph a solid image as large as its latent, coloured by its seed; mode truncatedImages cuts it in half. Each cancel
request is recorded in stubCancels.jsonl."""
import http.server
import json
import math
import os
import struct
import sys
import time
import urllib.parse
import zlib
from pathlib import Path

folder = Path(__file__).resolve().parent
behaviour = json.loads((folder / "stubBehaviour.json").read_text(encoding="utf-8"))
mode = behaviour["mode"]
port = int(sys.argv[sys.argv.index("--port") + 1])
launchesPath = folder / "stubLaunches.jsonl"
promptsPath = folder / "stubPrompts.jsonl"
cancelsPath = folder / "stubCancels.jsonl"
slowJobSeconds = 3
outputFolder = folder / "output"
inputFolder = folder / "input"
queuedGraphs = {}
queuedTimes = {}
launchNumber = len(launchesPath.read_text(encoding="utf-8").splitlines()) + 1 if launchesPath.exists() else 1
with launchesPath.open("a", encoding="utf-8") as launches:
  launches.write(json.dumps({"executable": sys.executable, "argv": sys.argv, "utf8Mode": sys.flags.utf8_mode,
    "noUserSite": sys.flags.no_user_site, "cwd": os.getcwd()}) + "\n")


def say(line):
  print(line, flush=True)


say("\x1b[32m[INFO]\x1b[0m stub starting")
say(" 50%|#####     | 5/10 [00:01<00:01,  4.51it/s]")
say("100%|##########| 10/10 [00:02<00:00,  4.51it/s]")
if mode == "exitAtOnce":
  say("fatal: something broke")
  sys.exit(3)
if mode == "portInUseAlways" or (mode == "portInUseOnce" and launchNumber == 1):
  say(f"Port {port} is already in use on address 127.0.0.1. Please close the other application or use a different port "
    "with --port.")
  sys.exit(1)
if mode == "neverReady":
  say("stub waiting")
  time.sleep(600)
  sys.exit(0)

systemStatistics = json.loads(Path(behaviour["systemStatisticsPath"]).read_text(encoding="utf-8"))
objectInformation = json.loads(Path(behaviour["objectInformationPath"]).read_text(encoding="utf-8"))
if mode == "otherVersion":
  systemStatistics["system"]["comfyui_version"] = "0.37.0"
if mode == "cpuDevice":
  systemStatistics["devices"][0] |= {"type": "cpu", "name": "cpu"}
if mode == "missingNode":
  del objectInformation["SeamlessTilingVAE"]
if mode == "foreignNode":
  objectInformation["SeamlessTilingModel"]["python_module"] = "custom_nodes.seamlessTiling"


def writePNG(path, rows):
  """An RGB PNG of rows of RGB bytes, written with the standard library, since the fake portable has no Pillow."""
  def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

  header = struct.pack(">IIBBBBB", len(rows[0]) // 3, len(rows), 8, 2, 0, 0, 0)
  pixels = zlib.compress(b"".join(b"\x00" + row for row in rows))
  data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
  path.write_bytes(data[:len(data) // 2] if mode == "truncatedImages" else data)


def wave(count, cycles, amplitude, wraps):
  """count levels of a sine of cycles periods that wraps exactly, or a slope across amplitude * 2 that does not."""
  if wraps:
    return [round(amplitude * math.sin(2 * math.pi * cycles * index / count)) for index in range(count)]
  return [round(-amplitude + 2 * amplitude * index / (count - 1)) for index in range(count)]


def textureRows(width, height, seed, tiling):
  """Stripes of luma 128 +- 70 tinted (1, 0.8, 0.6), phase-shifted by the seed; a row is built once per level."""
  shift = seed % width
  columns = wave(width, 64, 40, True)
  columns = columns[shift:] + columns[:shift]
  if mode == "seamedTextures":
    columns = [column + slope for column, slope in zip(columns, wave(width, 0, 20, False))]
  offsets = wave(height, 32, 30, tiling == "both")
  rowsByOffset = {offset: bytes(channel for column in columns for channel in (128 + column + offset,
    round((128 + column + offset) * 0.8), round((128 + column + offset) * 0.6))) for offset in set(offsets)}
  return [rowsByOffset[offset] for offset in offsets]


def savedRows(graph):
  inputs = {entry["class_type"]: entry["inputs"] for entry in graph.values()}
  if "SeamlessTilingModel" in inputs:
    if "EmptyLatentImage" in inputs:
      width, height = inputs["EmptyLatentImage"]["width"], inputs["EmptyLatentImage"]["height"]
    else:
      width, height = struct.unpack(">II", (inputFolder / inputs["LoadImage"]["image"]).read_bytes()[16:24])
    return textureRows(width, height, inputs["KSampler"]["seed"], inputs["SeamlessTilingModel"]["tiling"])
  if "RemoveBackground" in inputs:
    width, height = struct.unpack(">II", (inputFolder / inputs["LoadImage"]["image"]).read_bytes()[16:24])
    if mode == "narrowMasks":
      width -= 1
    left, right, top, bottom = width // 4, width - width // 4, height // 4, height - height // 4
    black, white = b"\x00\x00\x00", b"\xff\xff\xff"
    middle = black * left + white * (right - left) + black * (width - right)
    return [middle if top <= row < bottom else black * width for row in range(height)]
  width, height = next((entry["width"], entry["height"]) for entry in inputs.values() if "batch_size" in entry)
  seed = next(entry.get("seed", entry.get("noise_seed")) for entry in inputs.values()
    if "seed" in entry or "noise_seed" in entry)
  return [bytes((seed * 37 % 256, seed * 91 % 256, 128)) * width] * height


def recordedJob(path, promptID):
  recorded = json.loads(Path(path).read_text(encoding="utf-8"))
  return json.loads(json.dumps(recorded).replace(recorded["id"], promptID))


def completedJob(promptID):
  graph = queuedGraphs[promptID]
  outputs = {}
  for nodeID, entry in graph.items():
    if entry["class_type"] != "SaveImage":
      continue
    subfolder, prefix = entry["inputs"]["filename_prefix"].rsplit("/", 1)
    fileName = f"{prefix}_00001_.png"
    (outputFolder / subfolder).mkdir(parents=True, exist_ok=True)
    writePNG(outputFolder / subfolder / fileName, savedRows(graph))
    outputs[nodeID] = {"images": [{"filename": fileName, "subfolder": subfolder.replace("/", "\\"), "type": "output"}]}
  return recordedJob(behaviour["jobCompletedPath"], promptID) | {"outputs": outputs}


class Handler(http.server.BaseHTTPRequestHandler):
  def answer(self, payload, status=200):
    body = json.dumps(payload).encode("utf-8")
    self.send_response(status)
    self.send_header("Content-Type", "application/json")
    self.send_header("Content-Length", str(len(body)))
    self.end_headers()
    self.wfile.write(body)

  def do_GET(self):
    if self.path == "/system_stats":
      return self.answer(systemStatistics)
    if self.path == "/object_info":
      if mode == "objectInformationFails":
        return self.answer({"error": "stub object_info failure"}, 500)
      return self.answer(objectInformation)
    if self.path.startswith("/object_info/"):
      classType = urllib.parse.unquote(self.path.rsplit("/", 1)[1])
      return self.answer({classType: objectInformation[classType]} if classType in objectInformation else {})
    if self.path.startswith("/models/"):
      return self.answer(behaviour["modelFiles"].get(urllib.parse.unquote(self.path.rsplit("/", 1)[1]), []))
    if self.path.startswith("/api/jobs/") and self.path.rsplit("/", 1)[1] in queuedGraphs:
      promptID = self.path.rsplit("/", 1)[1]
      if mode == "slowJobs" and time.monotonic() - queuedTimes[promptID] < slowJobSeconds:
        return self.answer(recordedJob(behaviour["jobInProgressPath"], promptID))
      return self.answer(completedJob(promptID))
    if self.path.startswith("/api/jobs/") and mode == "dieMidJob" and launchNumber == 1:
      say("stub dying")
      os._exit(5)
    if self.path.startswith("/api/jobs/") and mode == "dropJobRequests":
      self.close_connection = True
      return None
    self.answer({"error": "not found"}, 404)

  def do_POST(self):
    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
    if self.path == "/prompt":
      with promptsPath.open("a", encoding="utf-8") as prompts:
        prompts.write(json.dumps(body) + "\n")
      queuedGraphs[body["prompt_id"]] = body["prompt"]
      queuedTimes[body["prompt_id"]] = time.monotonic()
      return self.answer({"prompt_id": body["prompt_id"], "number": len(queuedGraphs), "node_errors": {}})
    if self.path == "/api/jobs/cancel":
      with cancelsPath.open("a", encoding="utf-8") as cancels:
        cancels.write(json.dumps(body) + "\n")
      return self.answer({"cancelled": False})
    self.answer({"error": "not found"}, 404)

  def log_message(self, format, *arguments):
    pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
say(f"To see the GUI go to: http://127.0.0.1:{port}")
server.serve_forever()
