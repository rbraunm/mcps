"""The timeline: a project's timelines/<name>.json. Tracks hold entries; an entry is a slot of whole frames on the
timeline (start and length) filled from one of its takes. Every number of frames counts frames of the timeline's
own rate, frame 0 being its first; a time on the timeline is frame / frameRate.

Shots are numbered once and keep their number for life: a number is never given to another entry.

A take is a logged source with a place in it. An unsynced take names that place (sourceIn, the source time shown on
the entry's first frame); a synced take follows the song by its source's measured sync offset, so moving the entry
moves the take's place with it. The source time shown on frame k of an entry is in + k * speed / frameRate, and the
source frame shown is the one on screen at that time."""
import contextlib
import msvcrt
import os
import re
from fractions import Fraction
from typing import Self

from pydantic import model_validator

from videoEdit.exactTime import ExactRatio, ExactTime, formatTime
from videoEdit.projectFiles import ProjectError, readModel, writeModel
from videoEdit.strictModel import StrictModel

timelinesFolderName = "timelines"
itemName = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class Take(StrictModel):
  name: str
  source: str
  synced: bool
  sourceIn: ExactTime | None
  rejected: bool
  note: str

  @model_validator(mode="after")
  def placeIsStatedOnce(self) -> Self:
    if not itemName.match(self.name):
      raise ValueError(f"a take's name is letters, digits, dots, hyphens and underscores, got {self.name!r}")
    if self.synced == (self.sourceIn is not None):
      raise ValueError(f"take {self.name} must be synced or have a sourceIn, not both and not neither")
    if self.sourceIn is not None and self.sourceIn < 0:
      raise ValueError(f"take {self.name} has a sourceIn before its source starts")
    return self


class Entry(StrictModel):
  shot: int
  start: int
  length: int
  speed: ExactRatio
  takes: list[Take]
  active: str

  @property
  def end(self):
    return self.start + self.length

  @property
  def activeTake(self):
    return next(take for take in self.takes if take.name == self.active)

  def take(self, name):
    found = [take for take in self.takes if take.name == name]
    if not found:
      raise ProjectError(f"shot {self.shot} has no take named {name}; it has {[take.name for take in self.takes]}")
    return found[0]

  @model_validator(mode="after")
  def slotAndTakesAgree(self) -> Self:
    if self.start < 0 or self.length < 1:
      raise ValueError(f"shot {self.shot} must start at frame 0 or later and last at least one frame")
    if self.speed <= 0:
      raise ValueError(f"shot {self.shot} has speed {formatTime(self.speed)}; a speed is above 0")
    names = [take.name for take in self.takes]
    if not names or len(set(names)) != len(names):
      raise ValueError(f"shot {self.shot} needs at least one take and no two of one name, got {names}")
    if self.active not in names:
      raise ValueError(f"shot {self.shot}'s active take {self.active} is not one of {names}")
    if self.activeTake.rejected:
      raise ValueError(f"shot {self.shot}'s active take {self.active} is marked rejected")
    if self.speed != 1 and any(take.synced for take in self.takes):
      raise ValueError(f"shot {self.shot} has a synced take, which plays at speed 1, and speed {formatTime(self.speed)}")
    return self


class Track(StrictModel):
  name: str
  entries: list[Entry]


class Timeline(StrictModel):
  frameRate: ExactRatio
  width: int
  height: int
  songStart: int
  nextShot: int
  tracks: list[Track]

  @property
  def entries(self):
    return [entry for track in self.tracks for entry in track.entries]

  @property
  def length(self):
    return max((entry.end for entry in self.entries), default=0)

  def track(self, name):
    found = [track for track in self.tracks if track.name == name]
    if not found:
      raise ProjectError(f"the timeline has no track named {name}; it has {[track.name for track in self.tracks]}")
    return found[0]

  def located(self, shot):
    """(track, entry) of a shot number."""
    for track in self.tracks:
      for entry in track.entries:
        if entry.shot == shot:
          return track, entry
    raise ProjectError(f"the timeline has no shot {shot}")

  def timeOf(self, frame):
    return frame / self.frameRate

  def songTimeOf(self, frame):
    return (frame - self.songStart) / self.frameRate

  def frameAt(self, time):
    """The frame on screen at a time of the timeline."""
    return time.numerator * self.frameRate.numerator // (time.denominator * self.frameRate.denominator)

  @model_validator(mode="after")
  def tracksAndShotsAreConsistent(self) -> Self:
    if self.frameRate <= 0 or self.width < 2 or self.height < 2 or self.width % 2 or self.height % 2:
      raise ValueError("a timeline has a frame rate above 0 and an even width and height of at least 2")
    names = [track.name for track in self.tracks]
    if len(set(names)) != len(names) or not all(itemName.match(name) for name in names):
      raise ValueError(f"track names are letters, digits, dots, hyphens and underscores, each used once, got {names}")
    shots = [entry.shot for entry in self.entries]
    if len(set(shots)) != len(shots) or any(not 1 <= shot < self.nextShot for shot in shots):
      raise ValueError(f"shot numbers are used once each and lie below nextShot ({self.nextShot}), got {sorted(shots)}")
    for track in self.tracks:
      for earlier, later in zip(track.entries, track.entries[1:]):
        if later.start < earlier.end:
          raise ValueError(f"on track {track.name} shot {later.shot} starts at frame {later.start}, before shot "
            f"{earlier.shot} ends at frame {earlier.end}; a track's entries are in order and do not overlap")
    return self


def timelinePath(projectFolder, name):
  if not itemName.match(name):
    raise ProjectError(f"a timeline's name is letters, digits, dots, hyphens and underscores, got {name!r}")
  return os.path.join(projectFolder, timelinesFolderName, f"{name}.json")


def loadTimeline(projectFolder, name):
  path = timelinePath(projectFolder, name)
  if not os.path.exists(path):
    raise ProjectError(f"the project has no timeline named {name} ({path})")
  return readModel(path, Timeline)


@contextlib.contextmanager
def lockedTimeline(projectFolder, name):
  """Holds the timeline's lock for a read-change-write, so two servers editing one project take turns and neither
  writes over an edit it has not read. The lock is the operating system's and ends with the process that holds it."""
  path = timelinePath(projectFolder, name)
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with open(f"{path}.lock", "a+b") as lockFile:
    lockFile.seek(0)
    msvcrt.locking(lockFile.fileno(), msvcrt.LK_LOCK, 1)
    try:
      yield path
    finally:
      lockFile.seek(0)
      msvcrt.locking(lockFile.fileno(), msvcrt.LK_UNLCK, 1)


def createTimeline(projectFolder, name, frameRate, width, height, songStart):
  with lockedTimeline(projectFolder, name) as path:
    if os.path.exists(path):
      raise ProjectError(f"the project already has a timeline named {name}")
    timeline = Timeline(frameRate=frameRate, width=width, height=height, songStart=songStart, nextShot=1, tracks=[])
    writeModel(path, timeline)
  return timeline


def changeTimeline(projectFolder, name, change):
  """Applies change(timeline) -> timeline under the lock, checks the result whole and writes it whole; returns
  (before, after). A change that raises leaves the file as it was."""
  with lockedTimeline(projectFolder, name) as path:
    before = loadTimeline(projectFolder, name)
    after = Timeline.model_validate(change(before.model_copy(deep=True)).model_dump(mode="json"))
    writeModel(path, after)
  return before, after
