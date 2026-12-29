"""Sends a script to a named Blender that stays open between jobs, starting it when it is not there, and shows its output."""
import ctypes
import json
import os
import pathlib
import subprocess
import sys
import time
import uuid

usage = "usage: benchRun.py <bench name> (--stop | [--keep | --blend file.blend] script.py [script arguments])"


def running(folder):
  alive = folder / "alive"
  if not alive.exists():
    return False
  handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(alive.read_text(encoding="ascii")))
  if not handle:
    return False
  code = ctypes.c_ulong()
  ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
  ctypes.windll.kernel32.CloseHandle(handle)
  return code.value == 259


def readWatched(path):
  """Windows refuses the reading for the instant in which the bench replaces the file."""
  for attempt in range(100):
    try:
      return path.read_text(encoding="utf-8")
    except PermissionError:
      time.sleep(0.02)
  raise PermissionError(f"{path} stayed locked")


def start(folder):
  for name in ("alive", "job.json", "done"):
    (folder / name).unlink(missing_ok=True)
  here = pathlib.Path(__file__).resolve().parent
  with open(folder / "log.txt", "wb") as log:
    process = subprocess.Popen([sys.executable, str(here / "blenderRun.py"), str(here / "bench.py"), str(folder)],
      stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
  while not running(folder):
    if process.poll() is not None:
      raise SystemExit((folder / "log.txt").read_text(encoding="utf-8", errors="replace"))
    time.sleep(0.1)


def main():
  if len(sys.argv) < 3:
    raise SystemExit(usage)
  arguments = sys.argv[2:]
  folder = pathlib.Path(os.environ["inkwrightThreeRoot"]) / "tmp" / "bench" / sys.argv[1]
  folder.mkdir(parents=True, exist_ok=True)
  job = {"job": uuid.uuid4().hex, "stop": arguments[0] == "--stop", "keep": False, "blend": None, "script": None, "arguments": []}
  if not job["stop"]:
    if arguments[0] == "--keep":
      job["keep"] = True
      arguments = arguments[1:]
    elif arguments[0] == "--blend":
      job["blend"] = str(pathlib.Path(arguments[1]).resolve(strict=True))
      arguments = arguments[2:]
    if not arguments:
      raise SystemExit(usage)
    job["script"], job["arguments"] = str(pathlib.Path(arguments[0]).resolve(strict=True)), arguments[1:]
  if not running(folder):
    if job["stop"]:
      return
    start(folder)
  log = folder / "log.txt"
  offset = log.stat().st_size
  done = folder / "done"
  lastDone = done.stat().st_mtime_ns if done.exists() else 0
  waiting = folder / "job.tmp"
  waiting.write_text(json.dumps(job), encoding="utf-8")
  waiting.replace(folder / "job.json")
  outcome = None
  while outcome is None and running(folder):
    time.sleep(0.1)
    # Windows refuses the bench to replace a file somebody reads: open the result only once it is new.
    if done.exists() and done.stat().st_mtime_ns != lastDone:
      result = json.loads(readWatched(done))
      if result["job"] != job["job"]:
        raise SystemExit(f"bench {sys.argv[1]} answered another job; two callers share one bench")
      outcome = result["outcome"]
    with open(log, "rb") as output:
      output.seek(offset)
      text = output.read()
    offset += len(text)
    sys.stdout.write(text.decode("utf-8", errors="replace"))
    sys.stdout.flush()
  sys.exit(0 if outcome == "ok" or job["stop"] else 1)


main()
