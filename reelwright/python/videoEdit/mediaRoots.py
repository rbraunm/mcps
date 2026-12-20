"""Where media lives. A project names every media file by a root and a path under it, so its files hold no folder of
any one machine: the root "project" is the project's own folder, and every other root is a name this machine maps to
a folder in a file kept outside git."""
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Self

from pydantic import model_validator

from videoEdit.mediaTools import SettingError
from videoEdit.projectFiles import ProjectError
from videoEdit.strictModel import StrictModel

mediaRootsFileVariable = "mediaRootsFile"
projectRoot = "project"
rootName = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class MediaReference(StrictModel):
  root: str
  path: str

  @model_validator(mode="after")
  def pathStaysUnderItsRoot(self) -> Self:
    if not rootName.match(self.root):
      raise ValueError(f"a media root's name is letters, digits, dots, hyphens and underscores, got {self.root!r}")
    parts = PurePosixPath(self.path).parts
    if not parts or "\\" in self.path or PurePosixPath(self.path).is_absolute() or ".." in parts or ":" in parts[0]:
      raise ValueError(f"a media path is relative to its root, with forward slashes and no '..', got {self.path!r}")
    return self


class MediaRoots:
  """The machine's roots file, read afresh at every use so that a root added to it needs no restart."""

  def __init__(self, path):
    self.path = path
    self.folders()

  def folders(self):
    try:
      with open(self.path, encoding="utf-8") as rootsFile:
        folders = json.load(rootsFile)
    except (OSError, ValueError) as error:
      raise SettingError(f"the media roots file {self.path} cannot be read: {error}") from error
    if not isinstance(folders, dict) or not all(isinstance(folder, str) and os.path.isabs(folder) and rootName.match(name)
        and name != projectRoot for name, folder in folders.items()):
      raise SettingError(f"the media roots file {self.path} must hold one JSON object of root names (letters, digits, "
        f"dots, hyphens, underscores; not \"{projectRoot}\") to full folder paths")
    return folders

  def folderOf(self, projectFolder, root):
    if root == projectRoot:
      return projectFolder
    folders = self.folders()
    if root not in folders:
      raise ProjectError(f"the media root {root} is not mapped to a folder on this machine; {self.path} maps "
        f"{sorted(folders)}")
    return folders[root]

  def resolve(self, projectFolder, reference):
    return os.path.normpath(os.path.join(self.folderOf(projectFolder, reference.root), reference.path))

  def referenceFor(self, projectFolder, file):
    """The reference that names a file: under the project when it lies there, else under the deepest root holding it."""
    filePath = Path(file)
    holders = [(projectRoot, projectFolder)] if filePath.is_relative_to(projectFolder) else sorted(
      ((name, folder) for name, folder in self.folders().items() if filePath.is_relative_to(folder)),
      key=lambda holder: -len(Path(holder[1]).parts))
    if not holders:
      raise ProjectError(f"{file} lies neither in the project nor under a media root of this machine; {self.path} "
        f"maps {sorted(self.folders())}")
    name, folder = holders[0]
    return MediaReference(root=name, path=filePath.relative_to(folder).as_posix())

  def setRoot(self, name, folder):
    if not rootName.match(name) or name == projectRoot:
      raise ProjectError(f"a media root's name is letters, digits, dots, hyphens and underscores, and not "
        f"\"{projectRoot}\", got {name!r}")
    if not os.path.isabs(folder) or not os.path.isdir(folder):
      raise ProjectError(f"a media root maps to an existing folder given by its full path, got {folder!r}")
    folders = {**self.folders(), name: os.path.normpath(folder)}
    partial = f"{self.path}.partial"
    with open(partial, "w", encoding="utf-8", newline="\n") as rootsFile:
      rootsFile.write(json.dumps(dict(sorted(folders.items())), indent=2, ensure_ascii=False) + "\n")
    os.replace(partial, self.path)
    return folders


def rootsFromEnvironment(environment):
  path = environment.get(mediaRootsFileVariable)
  if not path or not os.path.isabs(path):
    raise SettingError(f"the {mediaRootsFileVariable} environment variable must name, by its full path, the file that "
      "maps this machine's media roots to folders")
  return MediaRoots(path)
