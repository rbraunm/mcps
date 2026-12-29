"""Runs a Python script in background Blender: own user folder, temp on the work drive, below-normal priority."""
import contextlib
import os
import pathlib
import subprocess
import sys

usage = "usage: blenderRun.py [--render] [--blend file.blend] script.py [script arguments]"


def requiredPath(variable):
  value = os.environ.get(variable)
  if not value:
    raise SystemExit(f"environment variable {variable} is not set")
  path = pathlib.Path(value)
  if not path.exists():
    raise SystemExit(f"environment variable {variable} names {path}, which does not exist")
  return path


def main():
  arguments = sys.argv[1:]
  render = False
  blendFile = None
  while arguments and arguments[0] in ("--render", "--blend"):
    if arguments[0] == "--render":
      render = True
      arguments = arguments[1:]
    else:
      if len(arguments) < 2:
        raise SystemExit(usage)
      blendFile = arguments[1]
      arguments = arguments[2:]
  if not arguments:
    raise SystemExit(usage)
  workRoot = requiredPath("inkwrightThreeRoot")
  blender = requiredPath("inkwrightThreeBlender")
  packages = pathlib.Path(__file__).resolve().parent / "python"
  sys.path.insert(0, str(packages))
  from common import renderLock
  environment = dict(os.environ)
  environment["BLENDER_USER_RESOURCES"] = str(workRoot / "blenderUser")
  environment["TEMP"] = str(workRoot / "tmp")
  environment["TMP"] = str(workRoot / "tmp")
  released = os.environ.get("inkwrightThreeRelease")
  environment["PYTHONPATH"] = os.pathsep.join(([str(pathlib.Path(released) / "python")] if released else []) + [str(packages)])
  command = [str(blender), "--background"]
  if blendFile:
    command.append(blendFile)
  command += ["--python-use-system-env", "--python-exit-code", "1", "--python", arguments[0], "--"] + arguments[1:]
  with renderLock.rendering() if render else contextlib.nullcontext():
    if render:
      environment[renderLock.heldVariable] = "1"
    finished = subprocess.run(command, env=environment, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
  sys.exit(finished.returncode)


main()
