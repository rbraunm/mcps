"""Stand-ins for ComfyUI's boundaries: an HTTP server on 127.0.0.1:0 answering with payloads recorded from ComfyUI 0.38
(liveTests\\recordFixtures.py), and the child process a run watches."""
import http.server
import json
import threading
import urllib.parse
from pathlib import Path

import numpy
from PIL import Image

from comfyuiClient.comfyProcess import ComfyUIError

payloadsFolder = Path(__file__).resolve().parent / "payloads"
terminalStates = ("completed", "failed", "cancelled", "vanished")


def loadPayload(name):
  return json.loads((payloadsFolder / f"{name}.json").read_text(encoding="ascii"))


def withJobID(payload, promptID):
  return json.loads(json.dumps(payload).replace(payload["id"], promptID))


class LocalComfyServer:
  """Answers like ComfyUI 0.38. Each queued prompt walks its script of job states, one state per GET; a completed one
  gets its SaveImage files written under outputFolder, named as ComfyUI names them."""

  def __init__(self, outputFolder):
    self.outputFolder = outputFolder
    self.requests = []
    self.scripts = []
    self.jobs = {}
    self.answers = {}
    self.number = 0
    self.lock = threading.Lock()
    server = self

    class Handler(http.server.BaseHTTPRequestHandler):
      def respond(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

      def handle(self):
        try:
          super().handle()
        except ConnectionError:
          pass

      def do_GET(self):
        self.respond(*server.answer("GET", self.path, None))

      def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.respond(*server.answer("POST", self.path, body))

      def log_message(self, format, *arguments):
        pass

    self.httpServer = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    self.thread = threading.Thread(target=self.httpServer.serve_forever, daemon=True)
    self.thread.start()

  @property
  def baseURL(self):
    return f"http://127.0.0.1:{self.httpServer.server_address[1]}"

  def close(self):
    self.httpServer.shutdown()
    self.httpServer.server_close()

  def answer(self, method, path, body):
    with self.lock:
      self.requests.append((method, path, body))
      if (method, path) in self.answers:
        return self.answers[(method, path)]
      if (method, path) == ("POST", "/prompt"):
        return self.queue(body)
      if (method, path) == ("POST", "/api/jobs/cancel"):
        return self.cancel(body["job_ids"])
      if method == "GET" and path.startswith("/api/jobs/"):
        return self.jobState(path.rsplit("/", 1)[1])
      if method == "GET" and path.startswith("/object_info/"):
        classType = urllib.parse.unquote(path.rsplit("/", 1)[1])
        return 200, loadPayload("nodeInfoKSampler") if classType == "KSampler" else loadPayload("nodeInfoUnknown")
      if (method, path) == ("GET", "/system_stats"):
        return 200, loadPayload("systemStats")
      if (method, path) == ("GET", "/models/vae"):
        return 200, loadPayload("modelsVAE")
      return 404, {"error": "not found"}

  def queue(self, body):
    self.number += 1
    self.jobs[body["prompt_id"]] = {"graph": body["prompt"], "states": list(self.scripts.pop(0)), "step": 0}
    return 200, {"node_errors": {}, "number": self.number, "prompt_id": body["prompt_id"]}

  def currentState(self, promptID):
    job = self.jobs[promptID]
    return job["states"][min(job["step"], len(job["states"]) - 1)]

  def cancel(self, promptIDs):
    cancelled = False
    for promptID in promptIDs:
      state = self.currentState(promptID) if promptID in self.jobs else "vanished"
      if state in terminalStates:
        continue
      job = self.jobs[promptID]
      job["states"], job["step"] = ["vanished" if state == "pending" else "cancelled"], 0
      cancelled = True
    return 200, {"cancelled": cancelled}

  def jobState(self, promptID):
    if promptID not in self.jobs:
      return 404, {"error": "Job not found"}
    state = self.currentState(promptID)
    self.jobs[promptID]["step"] += 1
    if state == "vanished":
      return 404, {"error": "Job not found"}
    if state == "pending":
      return 200, withJobID(loadPayload("jobPending"), promptID)
    if state == "in_progress":
      return 200, withJobID(loadPayload("jobInProgress"), promptID)
    if state == "failed":
      return 200, withJobID(loadPayload("jobFailed"), promptID)
    if state == "cancelled":
      return 200, withJobID(loadPayload("jobCancelled"), promptID)
    return 200, withJobID(loadPayload("jobCompleted"), promptID) | {"outputs": self.saveOutputs(promptID)}

  def saveOutputs(self, promptID):
    outputs = {}
    for nodeID, entry in self.jobs[promptID]["graph"].items():
      if entry["class_type"] != "SaveImage":
        continue
      subfolder, prefix = entry["inputs"]["filename_prefix"].rsplit("/", 1)
      fileName = f"{prefix}_00001_.png"
      path = self.outputFolder / subfolder / fileName
      if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(numpy.random.default_rng(len(self.jobs)).integers(0, 256, (48, 64, 3), dtype=numpy.uint8),
          "RGB").save(path)
      outputs[nodeID] = {"images": [{"filename": fileName, "subfolder": subfolder.replace("/", "\\"), "type": "output"}]}
    return outputs


class ChildDouble:
  """The ComfyUI child as a run sees it: alive until told otherwise."""

  def __init__(self):
    self.alive = True
    self.lostDuring = []

  def isRunning(self):
    return self.alive

  def requireAlive(self, toolName):
    if not self.alive:
      raise ComfyUIError(f"ComfyUI exited with code 5 during {toolName}")

  def connectionLost(self, toolName):
    self.lostDuring.append(toolName)
    self.alive = False
    raise ComfyUIError(f"ComfyUI exited with code 5 during {toolName}")

  def tailText(self):
    return "last line"


class ComfyProcessDouble(ChildDouble):
  """The ComfyProcess a profiler drives: starts and stops are recorded, and its client talks to a LocalComfyServer."""

  def __init__(self, client):
    super().__init__()
    self.client = client
    self.events = []

  def ensureRunning(self, toolName, launchSettings, reportProgress):
    reportProgress(0, None, f"starting ComfyUI {launchSettings.comfyuiVersion}")
    self.events.append(("start", toolName, launchSettings.launchFlags))

  def stop(self):
    self.events.append(("stop",))
    return {"state": "notStarted"}
