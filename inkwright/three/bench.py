"""Runs inside a Blender that stays open: takes one job after another from its folder, each on a fresh scene with fresh code."""
import json
import os
import pathlib
import runpy
import sys
import time
import traceback
import bpy

from common.workFolders import workRoot

idleSeconds = 2700


def forgetProjectCode():
  roots = [str(pathlib.Path(__file__).resolve().parent).lower(), str(workRoot()).lower()]
  outside = str(workRoot() / "blenderUser").lower()
  for name, module in list(sys.modules.items()):
    source = (getattr(module, "__file__", None) or "").replace("/", "\\").lower()
    if name != "__main__" and any(source.startswith(root) for root in roots) and not source.startswith(outside):
      del sys.modules[name]


def replaceWatched(source, target):
  """Windows refuses the replacement for the instant in which the waiting caller looks at the file."""
  for attempt in range(100):
    try:
      source.replace(target)
      return
    except PermissionError:
      time.sleep(0.02)
  raise PermissionError(f"{target} stayed locked")


def run(job):
  forgetProjectCode()
  if job["blend"]:
    bpy.ops.wm.open_mainfile(filepath=job["blend"])
  elif not job["keep"]:
    bpy.ops.wm.read_homefile(use_empty=True)
  sys.argv = ["blender", "--", *job["arguments"]]
  runpy.run_path(job["script"], run_name="__main__")


def main():
  folder = pathlib.Path(sys.argv[sys.argv.index("--") + 1])
  startPath = list(sys.path)
  lastWork = time.time()
  (folder / "alive.tmp").write_text(str(os.getpid()), encoding="ascii")
  (folder / "alive.tmp").replace(folder / "alive")
  while time.time() - lastWork < idleSeconds:
    jobPath = folder / "job.json"
    if not jobPath.exists():
      time.sleep(0.1)
      continue
    job = json.loads(jobPath.read_text(encoding="utf-8"))
    jobPath.unlink()
    if job["stop"]:
      break
    started = time.time()
    outcome = "ok"
    try:
      run(job)
    except SystemExit as leaving:
      outcome = "ok" if leaving.code in (None, 0) else "failed"
      if outcome == "failed":
        print(leaving.code)
    except Exception:
      traceback.print_exc()
      outcome = "failed"
    sys.path[:] = startPath
    print(f"BENCH {outcome} in {time.time() - started:.1f} s", flush=True)
    sys.stderr.flush()
    (folder / "done.tmp").write_text(json.dumps({"job": job["job"], "outcome": outcome}), encoding="utf-8")
    replaceWatched(folder / "done.tmp", folder / "done")
    lastWork = time.time()
  (folder / "alive").unlink()


main()
