"""A video project is a folder; its files are JSON that git tracks, read and written whole and checked on every read."""
import json
import os

from pydantic import ValidationError

reviewFolderName = "review"


class ProjectError(Exception):
  pass


def problemsOf(validationError):
  """A pydantic validation error as one line naming each field and what is wrong with it."""
  return "; ".join(f"{'.'.join(str(part) for part in problem['loc']) or 'value'}: {problem['msg']}"
    for problem in validationError.errors())


def checkedProjectFolder(folder):
  if not os.path.isabs(folder) or not os.path.isdir(folder):
    raise ProjectError(f"the project folder must be an existing folder given by its full path, got {folder!r}")
  return os.path.normpath(folder)


def readModel(path, model):
  try:
    with open(path, encoding="utf-8") as projectFile:
      return model.model_validate_json(projectFile.read())
  except FileNotFoundError as error:
    raise ProjectError(f"{path} does not exist") from error
  except ValidationError as error:
    raise ProjectError(f"{path} is not valid: {problemsOf(error)}") from error


def writeModel(path, content):
  os.makedirs(os.path.dirname(path), exist_ok=True)
  text = json.dumps(content.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
  partial = f"{path}.partial"
  with open(partial, "w", encoding="utf-8", newline="\n") as projectFile:
    projectFile.write(text)
  os.replace(partial, path)


def reviewFolder(projectFolder, *parts):
  """A folder for pictures made for review."""
  return derivedFolder(projectFolder, reviewFolderName, *parts)


def derivedFolder(projectFolder, name, *parts):
  """A folder of the project for what is made from its files (pictures, renders, the render cache); it keeps itself
  out of git."""
  root = os.path.join(projectFolder, name)
  os.makedirs(root, exist_ok=True)
  ignoreFile = os.path.join(root, ".gitignore")
  if not os.path.exists(ignoreFile):
    with open(ignoreFile, "w", encoding="ascii", newline="\n") as ignore:
      ignore.write("*\n")
  folder = os.path.join(root, *parts)
  os.makedirs(folder, exist_ok=True)
  return folder
