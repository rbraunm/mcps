import json
import os
import pathlib


def workRoot():
  value = os.environ.get("inkwrightThreeRoot")
  if not value:
    raise RuntimeError("environment variable inkwrightThreeRoot is not set")
  return pathlib.Path(value)


def workFolder(name):
  folder = workRoot() / name
  if not folder.is_dir():
    raise FileNotFoundError(f"work folder {folder} does not exist")
  return folder


def readData(kind, name):
  """The JSON data file <work root>/<kind>/<name>.json."""
  with open(workFolder(kind) / f"{name}.json", encoding="utf-8-sig") as dataFile:
    return json.load(dataFile)
