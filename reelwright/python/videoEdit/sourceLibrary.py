"""The source library: one file per logged clip in the project's sources folder, holding what was measured about the
clip's file and what Claude judged about its content. The clip's file is only ever read."""
import os
from typing import Self

from pydantic import model_validator

from videoEdit import sourceProbe
from videoEdit.exactTime import ExactRatio, ExactTime, formatTime
from videoEdit.mediaRoots import MediaReference
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, changeModel, namesIn, readModel, requirePlainName
from videoEdit.sourceProbe import MediaFacts
from videoEdit.strictModel import StrictModel

sourcesFolderName = "sources"
logAgain = "log it again with replace"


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


class Condition(StrictModel):
  """The state a clip is in (clipCondition.py): its noise in levels, its blocks as a ratio, its banding and its flicker in
  percent, its drift in levels."""
  noise: ExactRatio
  blocks: ExactRatio
  banding: ExactRatio
  flicker: ExactRatio
  drift: ExactRatio


class Analysis(StrictModel):
  settings: AnalysisSettings
  blackRuns: list[FrameRun]
  frozenRuns: list[FrameRun]
  spikes: list[Spike]
  shotChanges: list[ShotChange]
  condition: Condition


class SyncMeasure(StrictModel):
  """How clear a measured place was: how alike the take's sound and the song were there, and at the best other
  place."""
  strength: ExactRatio
  runnerUp: ExactRatio


class Sync(StrictModel):
  """Where a take sits against the song: the song time at which the source's time 0 plays, and the sound it holds
  for (the song's content and its audio stream). measured tells how clear the match was when the offset was
  measured from the take's own sound, and is null for an offset that was stated instead."""
  song: str
  songStream: int
  songOffset: ExactTime
  measured: SyncMeasure | None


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
  requirePlainName(name, "a source's name")
  return os.path.join(projectFolder, sourcesFolderName, f"{name}.json")


def loggedNames(projectFolder):
  return namesIn(projectFolder, sourcesFolderName)


def loadSource(projectFolder, name):
  path = entryPath(projectFolder, name)
  if name not in loggedNames(projectFolder):
    raise ProjectError(f"no source named {name} is logged in {projectFolder}")
  return readModel(path, SourceEntry)


def requireOneSpelling(projectFolder, name):
  """Stops when the name is logged in another letter case: Windows would hold both in one file."""
  others = [logged for logged in loggedNames(projectFolder) if logged.lower() == name.lower() and logged != name]
  if others:
    raise ProjectError(f"a source named {others[0]} is already logged; names differ by more than letter case")


def logSource(tools, roots, projectFolder, file, name, replace, videoStream=None, audioStream=None, fieldOrder=None):
  """Measures a file into the library. The measuring is done first and takes as long as the file is long; the
  entry is then read, decided on and written under its lock."""
  if not os.path.isabs(file):
    raise ProjectError(f"the clip must be given by its full path, got {file!r}")
  path = entryPath(projectFolder, name)
  requireOneSpelling(projectFolder, name)
  reference = roots.referenceFor(projectFolder, os.path.normpath(file))
  measured = sourceProbe.measure(tools, os.path.normpath(file), videoStream, audioStream, fieldOrder=fieldOrder)

  def logged(previous):
    requireOneSpelling(projectFolder, name)
    if previous and not replace:
      same = "the same content" if previous.measured.identity.sha256 == measured.identity.sha256 else "other content"
      raise ProjectError(f"a source named {name} is already logged, from a file with {same} "
        f"({previous.file.root}: {previous.file.path}); replace must be set to measure it again")
    return SourceEntry(file=reference, measured=measured, analysis=None, sync=None,
      description=previous.description if previous else "", tags=previous.tags if previous else [],
      usableRanges=previous.usableRanges if previous else [])
  return changeModel(projectFolder, path, SourceEntry, logged)[1]


def changeSource(projectFolder, name, measuredFrom=None, **changes):
  """Changes fields of an entry under its lock. measuredFrom is the identity of the content a measurement was made
  from: when the entry has since been logged again from other content, the measurement is not of it and nothing is
  written."""
  def changed(entry):
    if entry is None or name not in loggedNames(projectFolder):
      raise ProjectError(f"no source named {name} is logged in {projectFolder}")
    if measuredFrom is not None and entry.measured.identity != measuredFrom:
      raise ProjectError(f"{name} was logged again from other content while it was being measured, so what was "
        "measured is not of the clip it now names; nothing was written")
    return SourceEntry.model_validate({**entry.model_dump(mode="json"), **changes})
  return changeModel(projectFolder, entryPath(projectFolder, name), SourceEntry, changed)[1]


def annotateSource(projectFolder, name, description, tags, usableRanges):
  return changeSource(projectFolder, name, description=description, tags=tags, usableRanges=usableRanges)


def usersOf(projectFolder, name):
  """[(timeline, shot)] of the shots of a project that name a source, in a take or as the pattern of a wipe."""
  from videoEdit.timelineModel import loadTimeline, timelineNames
  return [(timeline, entry.shot) for timeline in timelineNames(projectFolder) for entry in loadTimeline(projectFolder, timeline).allEntries
    if any(take.source == name for take in entry.takes) or (entry.transition is not None and entry.transition.pattern == name)]


def removeSource(projectFolder, name):
  loadSource(projectFolder, name)
  users = usersOf(projectFolder, name)
  if users:
    raise ProjectError(f"{name} is still shown by {len(users)} shots, the first of them shot {users[0][1]} of the timeline {users[0][0]}")
  changeModel(projectFolder, entryPath(projectFolder, name), SourceEntry, lambda held: None)


def renameSource(projectFolder, name, to):
  from videoEdit.timelineModel import changeTimeline
  entry, users = loadSource(projectFolder, name), usersOf(projectFolder, name)
  requireOneSpelling(projectFolder, to)
  if to in loggedNames(projectFolder):
    raise ProjectError(f"a source named {to} is already logged")
  changeModel(projectFolder, entryPath(projectFolder, to), SourceEntry, lambda held: entry)

  def renamed(shots):
    def change(cut):
      for shot in shots:
        held = cut.located(shot)[1]
        for take in held.takes:
          take.source = to if take.source == name else take.source
        if held.transition is not None and held.transition.pattern == name:
          held.transition.pattern = to
      return cut
    return change
  for timeline in dict.fromkeys(timeline for timeline, _ in users):
    changeTimeline(projectFolder, timeline, renamed([shot for other, shot in users if other == timeline]))
  changeModel(projectFolder, entryPath(projectFolder, name), SourceEntry, lambda held: None)


def requireAsLogged(tools, path, identity, what, remedy):
  """Stops unless the file holds the content that was logged. A file this machine has already read whole at its
  present size and modified time is not read again; any other is hashed here, so a copy, a move or a touch of the
  same content passes, and other content stops the tool with both hashes."""
  if not os.path.isfile(path):
    raise ProjectError(f"{path}, logged as {what}, is not there")
  sha256, size = tools.cache.contentOf(path)
  if sha256 != identity.sha256:
    raise ProjectError(f"{path} does not hold what was logged as {what}: that had the SHA-256 {identity.sha256} and "
      f"{identity.size} bytes, and this has {sha256} and {size} bytes; {remedy}")


def verifiedSource(tools, roots, projectFolder, name):
  """The entry, its clip's path and the clip's frame times (None without video)."""
  entry = loadSource(projectFolder, name)
  path = roots.resolve(projectFolder, entry.file)
  requireAsLogged(tools, path, entry.measured.identity, name, logAgain)
  return entry, path, frameTimesAsLogged(tools, path, entry, name)


def frameTimesAsLogged(tools, path, entry, name):
  """The frame times of a verified clip's video, from this machine's media cache or measured into it now; they must
  be the frames its entry was logged with."""
  video = entry.measured.video
  if video is None:
    return None
  frameTimes = sourceProbe.knownFrameTimes(tools, path, entry.measured.identity.sha256, video.stream)
  found = (frameTimes.count, frameTimes.duration, frameTimes.frameRate, frameTimes.isConstant)
  if found != (video.frameCount, video.duration, video.frameRate, video.constantFrameRate):
    raise MediaError(f"{path} reads on this machine as {found[0]} frames over {formatTime(found[1])} seconds, and "
      f"was logged as {name} with {video.frameCount} frames over {formatTime(video.duration)}; {logAgain}")
  return frameTimes
