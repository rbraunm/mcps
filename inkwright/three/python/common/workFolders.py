import json
import os
import pathlib

releaseVariable = "inkwrightThreeRelease"


def folderFrom(variable):
  value = os.environ.get(variable)
  if not value:
    raise RuntimeError(f"environment variable {variable} is not set")
  return pathlib.Path(value)


def workRoot():
  return folderFrom("inkwrightThreeRoot")


def workFolder(name):
  folder = workRoot() / name
  if not folder.is_dir():
    raise FileNotFoundError(f"work folder {folder} does not exist")
  return folder


def dataFolder(kind):
  """The folder of a kind of data: the released copy when a run works from a release that holds it, the one being worked on otherwise."""
  if releaseVariable in os.environ and (folderFrom(releaseVariable) / kind).is_dir():
    return folderFrom(releaseVariable) / kind
  return workFolder(kind)


def readData(kind, name):
  """The JSON data file <kind>/<name>.json."""
  with open(dataFolder(kind) / f"{name}.json", encoding="utf-8-sig") as dataFile:
    return json.load(dataFile)
