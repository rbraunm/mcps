"""The source library: one file per logged clip in the project's sources folder, holding what was measured about the
clip's file and what Claude judged about its content. The clip's file is only ever read."""
import os
import re
from typing import Self

from pydantic import model_validator

from videoEdit import sourceProbe
from videoEdit.exactTime import ExactRatio, ExactTime, formatTime
from videoEdit.mediaRoots import MediaReference
from videoEdit.projectFiles import ProjectError, readModel, writeModel
from videoEdit.sourceProbe import MediaFacts
from videoEdit.strictModel import StrictModel

sourcesFolderName = "sources"
sourceName = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class UsableRange(StrictModel):
  start: ExactTime
  end: ExactTime
  note: str


class AnalysisSettings(StrictModel):
  blackLevel: int
  blackShare: ExactRatio
  frozenDifference: ExactRatio
  minimumFrozenFrames: int
  spikeRatio: ExactRatio
  spikeFloor: ExactRatio
  shotChangeScore: ExactRatio


class FrameRun(StrictModel):
  first: int
  last: int


class Spike(StrictModel):
  frame: int
  difference: ExactRatio
  surrounding: ExactRatio
  returns: bool


class ShotChange(StrictModel):
  frame: int
  score: ExactRatio


class Analysis(StrictModel):
  settings: AnalysisSettings
  blackRuns: list[FrameRun]
  frozenRuns: list[FrameRun]
  spikes: list[Spike]
  shotChanges: list[ShotChange]


class Sync(StrictModel):
  """Where a take sits against the song: the song time at which the source's time 0 plays, measured from the
  take's own sound, with the song it was measured against and how clear the match was."""
  song: str
  songOffset: ExactTime
  strength: ExactRatio
  runnerUp: ExactRatio


class SourceEntry(StrictModel):
  file: MediaReference
  measured: MediaFacts
  analysis: Analysis | None
  sync: Sync | None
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
  def partsLieInsideTheClip(self) -> Self:
    for usable in self.usableRanges:
      if not 0 <= usable.start < usable.end <= self.duration:
        raise ValueError(f"the usable range {formatTime(usable.start)} to {formatTime(usable.end)} is not inside the "
          f"clip, which runs from 0 to {formatTime(self.duration)}")
    if self.analysis is not None:
      if self.measured.video is None:
        raise ValueError("an analysis belongs to a source with video")
      frameCount = self.measured.video.frameCount
      runs = [(run.first, run.last) for run in self.analysis.blackRuns + self.analysis.frozenRuns]
      frames = [found.frame for found in self.analysis.spikes + self.analysis.shotChanges]
      if any(not 0 <= first <= last < frameCount for first, last in runs) or any(
          not 0 <= frame < frameCount for frame in frames):
        raise ValueError(f"the analysis names a frame outside the clip, which has frames 0 to {frameCount - 1}")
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


def logSource(tools, roots, projectFolder, file, name, replace):
  if not os.path.isabs(file):
    raise ProjectError(f"the clip must be given by its full path, got {file!r}")
  path = entryPath(projectFolder, name)
  sameNames = [logged for logged in loggedNames(projectFolder) if logged.lower() == name.lower()]
  if sameNames and sameNames != [name]:
    raise ProjectError(f"a source named {sameNames[0]} is already logged; names differ by more than letter case")
  previous = readModel(path, SourceEntry) if sameNames else None
  reference = roots.referenceFor(projectFolder, os.path.normpath(file))
  measured = sourceProbe.measure(tools, os.path.normpath(file)).facts
  if previous and not replace:
    same = "the same content" if previous.measured.identity.sha256 == measured.identity.sha256 else "other content"
    raise ProjectError(f"a source named {name} is already logged, from a file with {same} "
      f"({previous.file.root}: {previous.file.path}); replace must be set to measure it again")
  entry = SourceEntry(file=reference, measured=measured, analysis=None, sync=None,
    description=previous.description if previous else "", tags=previous.tags if previous else [],
    usableRanges=previous.usableRanges if previous else [])
  writeModel(path, entry)
  return entry


def changeSource(projectFolder, name, **changes):
  entry = loadSource(projectFolder, name)
  changed = SourceEntry.model_validate({**entry.model_dump(mode="json"), **changes})
  writeModel(entryPath(projectFolder, name), changed)
  return changed


def annotateSource(projectFolder, name, description, tags, usableRanges):
  return changeSource(projectFolder, name, description=description, tags=tags, usableRanges=usableRanges)


def requireAsLogged(path, identity, what):
  """Stops unless the file has the size and modified time it had when it was logged. Its content is not read:
  the full hash is for a final render."""
  if not os.path.isfile(path):
    raise ProjectError(f"{path}, logged as {what}, is not there")
  size, modified = sourceProbe.stampOf(path)
  if (size, modified) != (identity.size, identity.modified):
    raise ProjectError(f"{path} is not as it was when logged as {what}: it had {identity.size} bytes modified "
      f"{identity.modified} and now has {size} bytes modified {modified}; log it again with replace")


def verifiedSource(tools, roots, projectFolder, name):
  """The entry, its clip's path and the clip's frame times (None without video)."""
  entry = loadSource(projectFolder, name)
  path = roots.resolve(projectFolder, entry.file)
  requireAsLogged(path, entry.measured.identity, name)
  return entry, path, sourceProbe.frameTimesOf(tools, path) if entry.measured.video else None
