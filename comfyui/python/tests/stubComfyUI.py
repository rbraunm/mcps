"""Stands in for ComfyUI's main.py in a fake portable tree: records how it was launched, prints like ComfyUI, and serves
recorded 0.38 payloads on the --port it is given. stubBehaviour.json beside it picks the mode."""
import http.server
import json
import os
import sys
import time
from pathlib import Path

folder = Path(__file__).resolve().parent
behaviour = json.loads((folder / "stubBehaviour.json").read_text(encoding="utf-8"))
mode = behaviour["mode"]
port = int(sys.argv[sys.argv.index("--port") + 1])
launchesPath = folder / "stubLaunches.jsonl"
launchNumber = len(launchesPath.read_text(encoding="utf-8").splitlines()) + 1 if launchesPath.exists() else 1
with launchesPath.open("a", encoding="utf-8") as launches:
  launches.write(json.dumps({"argv": sys.argv, "utf8Mode": sys.flags.utf8_mode, "noUserSite": sys.flags.no_user_site,
    "cwd": os.getcwd()}) + "\n")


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

systemStats = json.loads(Path(behaviour["systemStatsPath"]).read_text(encoding="utf-8"))
objectInfo = json.loads(Path(behaviour["objectInfoPath"]).read_text(encoding="utf-8"))
if mode == "otherVersion":
  systemStats["system"]["comfyui_version"] = "0.37.0"
if mode == "cpuDevice":
  systemStats["devices"][0] |= {"type": "cpu", "name": "cpu"}
if mode == "missingNode":
  del objectInfo["SeamlessTilingVAE"]
if mode == "foreignNode":
  objectInfo["SeamlessTilingModel"]["python_module"] = "custom_nodes.seamlessTiling"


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
      return self.answer(systemStats)
    if self.path == "/object_info":
      return self.answer(objectInfo)
    if self.path.startswith("/api/jobs/") and mode == "dieMidJob" and launchNumber == 1:
      say("stub dying")
      os._exit(5)
    self.answer({"error": "not found"}, 404)

  def log_message(self, format, *arguments):
    pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
say(f"To see the GUI go to: http://127.0.0.1:{port}")
server.serve_forever()
