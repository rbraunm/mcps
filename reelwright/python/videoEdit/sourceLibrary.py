"""The source library: one file per logged clip in the project's sources folder, holding what was measured about the
clip's file and what Claude judged about its content. The clip's file is only ever read."""
import os
import re
from pathlib import Path
from typing import Self

from pydantic import model_validator

from videoEdit import sourceProbe
from videoEdit.exactTime import ExactTime, formatTime
from videoEdit.projectFiles import ProjectError, readModel, writeModel
from videoEdit.sourceProbe import MediaFacts, StrictModel

sourcesFolderName = "sources"
sourceName = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class UsableRange(StrictModel):
  start: ExactTime
  end: ExactTime
  note: str


class SourceEntry(StrictModel):
  file: str
  measured: MediaFacts
  description: str
  tags: list[str]
  usableRanges: list[UsableRange]

  @property
  def duration(self):
    primary = self.measured.video or self.measured.audio
    return primary.duration

  @property
  def kind(self):
    if self.measured.video is None:
      return "audio"
    return "still" if self.measured.video.frameCount == 1 and self.measured.audio is None else "video"

  @model_validator(mode="after")
  def rangesLieInsideTheClip(self) -> Self:
    for usable in self.usableRanges:
      if not 0 <= usable.start < usable.end <= self.duration:
        raise ValueError(f"the usable range {formatTime(usable.start)} to {formatTime(usable.end)} is not inside the "
          f"clip, which runs from 0 to {formatTime(self.duration)}")
    return self


def entryPath(projectFolder, name):
  if not sourceName.match(name):
    raise ProjectError(f"a source name is letters, digits, dots, hyphens and underscores, starting with a letter or "
      f"digit, got {name!r}")
  return os.path.join(projectFolder, sourcesFolderName, f"{name}.json")


def loggedNames(projectFolder):
  folder = os.path.join(projectFolder, sourcesFolderName)
  if not os.path.isdir(folder):
    return []
  return sorted(fileName[:-len(".json")] for fileName in os.listdir(folder) if fileName.endswith(".json"))


def loadSource(projectFolder, name):
  path = entryPath(projectFolder, name)
  if name not in loggedNames(projectFolder):
    raise ProjectError(f"no source named {name} is logged in {projectFolder}")
  return readModel(path, SourceEntry)


def mediaPath(projectFolder, entry):
  return os.path.normpath(os.path.join(projectFolder, entry.file))


def storedFile(projectFolder, file):
  """The clip's path as the entry keeps it: relative to the project when the clip is inside it, else in full."""
  filePath, folderPath = Path(file), Path(projectFolder)
  return (filePath.relative_to(folderPath) if filePath.is_relative_to(folderPath) else filePath).as_posix()


def logSource(tools, projectFolder, file, name, replace):
  if not os.path.isabs(file):
    raise ProjectError(f"the clip must be given by its full path, got {file!r}")
  path = entryPath(projectFolder, name)
  sameNames = [logged for logged in loggedNames(projectFolder) if logged.lower() == name.lower()]
  if sameNames and sameNames != [name]:
    raise ProjectError(f"a source named {sameNames[0]} is already logged; names differ by more than letter case")
  previous = readModel(path, SourceEntry) if sameNames else None
  measured = sourceProbe.measure(tools, os.path.normpath(file)).facts
  if previous and not replace:
    same = "the same file" if previous.measured.identity == measured.identity else "a different file"
    raise ProjectError(f"a source named {name} is already logged, from {same} ({previous.file}); "
      "replace must be set to measure it again")
  entry = SourceEntry(file=storedFile(projectFolder, os.path.normpath(file)), measured=measured,
    description=previous.description if previous else "", tags=previous.tags if previous else [],
    usableRanges=previous.usableRanges if previous else [])
  writeModel(path, entry)
  return entry


def annotateSource(projectFolder, name, description, tags, usableRanges):
  entry = loadSource(projectFolder, name)
  annotated = SourceEntry(file=entry.file, measured=entry.measured, description=description, tags=tags,
    usableRanges=[UsableRange.model_validate(usable) for usable in usableRanges])
  writeModel(entryPath(projectFolder, name), annotated)
  return annotated


def verifiedSource(tools, projectFolder, name):
  """The entry, its clip's path and the clip's frame times (None without video), refused when the file is no longer
  the one that was logged."""
  entry = loadSource(projectFolder, name)
  path = mediaPath(projectFolder, entry)
  if not os.path.isfile(path):
    raise ProjectError(f"{path}, logged as {name}, is not there")
  if sourceProbe.identityOf(path) != entry.measured.identity:
    raise ProjectError(f"{path} is not the file logged as {name}: its content has changed; log it again with replace "
      "if the change is meant")
  return entry, path, sourceProbe.frameTimesOf(tools, path) if entry.measured.video else None
