"""The timeline: a project's timelines/<name>.json. Tracks hold entries; an entry is a slot of whole frames on the
timeline (start and length) filled from one of its takes. Every number of frames counts frames of the timeline's
own rate, frame 0 being its first; a time on the timeline is frame / frameRate.

Shots are numbered once and keep their number for life: a number is never given to another entry.

A take is a logged source with a place in it. An unsynced take names that place (sourceIn, the source time shown on
the entry's first frame); a synced take follows the song by its source's measured sync offset, so moving the entry
moves the take's place with it. The source time shown on frame k of an entry is in + k * speed / frameRate, and the
source frame shown is the one on screen at that time.

Tracks are layers, listed from the bottom. A track and an entry each have an opacity; an entry has a transform; and
each is laid over what is below with a blend mode, the entry's own or, where it names none, its track's. Opacity
and every value of a transform are keyframed values (keyframes.py): an entry's count frames from its own first
frame, a track's frames of the timeline.

A transform places the picture of an entry, which is first fitted inside the frame, centred. Its numbers are pixels
of the timeline's frame, x to the right and y down. The anchor is a point of the fitted picture, counted from the
picture's centre. The picture is scaled by scale and turned by rotation degrees clockwise about its anchor, and the
anchor is put position away from where it lay. crop takes pixels of the fitted picture off its four sides."""
import os
from fractions import Fraction
from typing import Self

from pydantic import model_validator

from videoEdit.blendModes import blendModes
from videoEdit.exactTime import ExactRatio, ExactTime, formatTime
from videoEdit.keyframes import Animated, constant
from videoEdit.projectFiles import ProjectError, changeModel, isPlainName, plainNameRule, readModel, requirePlainName
from videoEdit.strictModel import StrictModel

timelinesFolderName = "timelines"
frameSides = (64, 8192)
frameRates = (1, 240)
# An MP4 counts time in whole ticks of a 32-bit time scale, and a render's time scale is a multiple of the rate's
# numerator.
largestRateNumerator = 2 ** 31 - 1
# The most 16 by 16 blocks a frame of the highest H.264 level (6.2) holds: 8192 by 4320 fits, either way up.
largestFrameBlocks = 139264
largestScale = 64
cropSides = ("cropLeft", "cropTop", "cropRight", "cropBottom")
shotValues = ("opacity", "positionX", "positionY", "scale", "rotation", "anchorX", "anchorY", *cropSides)
trackValues = ("opacity",)


class Take(StrictModel):
  name: str
  source: str
  synced: bool
  sourceIn: ExactTime | None
  rejected: bool
  note: str

  @model_validator(mode="after")
  def placeIsStatedOnce(self) -> Self:
    if not isPlainName(self.name):
      raise ValueError(f"a take's name is {plainNameRule}, got {self.name!r}")
    if not isPlainName(self.source):
      raise ValueError(f"take {self.name} names its source as the library does, which is {plainNameRule}, got "
        f"{self.source!r}")
    if self.synced == (self.sourceIn is not None):
      raise ValueError(f"take {self.name} must be synced or have a sourceIn, not both and not neither")
    if self.sourceIn is not None and self.sourceIn < 0:
      raise ValueError(f"take {self.name} has a sourceIn before its source starts")
    return self


def requireLevels(what, keyframes, lowest, highest, rule):
  if any(not lowest <= keyframe.value <= highest for keyframe in keyframes):
    raise ValueError(f"{what} is {rule}, got {[formatTime(keyframe.value) for keyframe in keyframes]}")


def requireOpacity(what, keyframes):
  requireLevels(f"{what}'s opacity", keyframes, 0, 1, "from 0 to 1")


def requireBlend(what, blend):
  if blend not in blendModes:
    raise ValueError(f"{what}'s blend mode is one of {list(blendModes)}, got {blend!r}")


class Transform(StrictModel):
  positionX: Animated
  positionY: Animated
  scale: Animated
  rotation: Animated
  anchorX: Animated
  anchorY: Animated
  cropLeft: Animated
  cropTop: Animated
  cropRight: Animated
  cropBottom: Animated

  @model_validator(mode="after")
  def valuesAreInRange(self) -> Self:
    requireLevels("a scale", self.scale, Fraction(1, largestScale), largestScale,
      f"from 1/{largestScale} to {largestScale}")
    for side in cropSides:
      requireLevels(f"{side}", getattr(self, side), 0, frameSides[1], f"from 0 to {frameSides[1]} pixels")
    return self


def identityTransform():
  return Transform(**{name: constant(Fraction(1 if name == "scale" else 0)) for name in Transform.model_fields})


class Entry(StrictModel):
  shot: int
  start: int
  length: int
  speed: ExactRatio
  takes: list[Take]
  active: str
  opacity: Animated
  blend: str | None
  transform: Transform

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

  def value(self, name):
    """The keyframes of one of the shot's keyframed values."""
    if name not in shotValues:
      raise ProjectError(f"a shot's keyframed values are {list(shotValues)}, got {name!r}")
    return self.opacity if name == "opacity" else getattr(self.transform, name)

  def setValue(self, name, keyframes):
    self.value(name)
    if name == "opacity":
      self.opacity = keyframes
    else:
      setattr(self.transform, name, keyframes)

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
    requireOpacity(f"shot {self.shot}", self.opacity)
    if self.blend is not None:
      requireBlend(f"shot {self.shot}", self.blend)
    return self


class Track(StrictModel):
  name: str
  opacity: Animated
  blend: str
  entries: list[Entry]

  def value(self, name):
    if name not in trackValues:
      raise ProjectError(f"a track's keyframed values are {list(trackValues)}, got {name!r}")
    return self.opacity

  def setValue(self, name, keyframes):
    self.value(name)
    self.opacity = keyframes

  @model_validator(mode="after")
  def layerIsValid(self) -> Self:
    requireOpacity(f"track {self.name}", self.opacity)
    requireBlend(f"track {self.name}", self.blend)
    return self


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

  def blendOf(self, track, entry):
    """The blend mode an entry is laid over what is below it with: its own, or its track's."""
    return track.blend if entry.blend is None else entry.blend

  def trackOf(self, entry):
    return next(track for track in self.tracks if any(other is entry for other in track.entries))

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

  def stretch(self, first, end):
    """(first frame, frame after the last) of a stretch of the cut, each the cut's own where it is None."""
    first, end = 0 if first is None else first, self.length if end is None else end
    if not 0 <= first < end <= self.length:
      raise ProjectError(f"frames {first} to {end - 1} are not a stretch of the cut, which has frames 0 to "
        f"{self.length - 1}" if self.length else "the timeline holds no shots, so its cut has no stretch")
    return first, end

  @model_validator(mode="after")
  def tracksAndShotsAreConsistent(self) -> Self:
    if not frameRates[0] <= self.frameRate <= frameRates[1] or self.frameRate.numerator > largestRateNumerator:
      raise ValueError(f"a timeline's frame rate is {frameRates[0]} to {frameRates[1]} frames a second, as a fraction "
        f"with a numerator of at most {largestRateNumerator}, got {formatTime(self.frameRate)}")
    if any(not frameSides[0] <= side <= frameSides[1] or side % 2 for side in (self.width, self.height)):
      raise ValueError(f"a timeline's width and height are even, from {frameSides[0]} to {frameSides[1]} pixels, got "
        f"{self.width} by {self.height}")
    blocks = -(-self.width // 16) * -(-self.height // 16)
    if blocks > largestFrameBlocks:
      raise ValueError(f"a timeline's frame holds at most {largestFrameBlocks} blocks of 16 by 16 pixels, the most "
        f"H.264 has a level for, as 8192 by 4320 does; {self.width} by {self.height} holds {blocks}")
    if self.nextShot < 1:
      raise ValueError(f"nextShot is the number the next new shot gets, 1 or more, got {self.nextShot}")
    names = [track.name for track in self.tracks]
    if len(set(names)) != len(names) or not all(isPlainName(name) for name in names):
      raise ValueError(f"a track's name is {plainNameRule}, and each is used once, got {names}")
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
  requirePlainName(name, "a timeline's name")
  return os.path.join(projectFolder, timelinesFolderName, f"{name}.json")


def timelineNames(projectFolder):
  folder = os.path.join(projectFolder, timelinesFolderName)
  if not os.path.isdir(folder):
    return []
  return sorted(fileName[:-len(".json")] for fileName in os.listdir(folder) if fileName.endswith(".json"))


def requireTimeline(projectFolder, name):
  """Stops unless a timeline of exactly this name exists: Windows would open main.json for Main."""
  path = timelinePath(projectFolder, name)
  if name not in timelineNames(projectFolder):
    raise ProjectError(f"the project has no timeline named {name}; it has {timelineNames(projectFolder)}")
  return path


def loadTimeline(projectFolder, name):
  return readModel(requireTimeline(projectFolder, name), Timeline)


def newTimeline(projectFolder, name, content):
  """Writes a timeline under a name no timeline has yet, in any letter case."""
  path = timelinePath(projectFolder, name)

  def created(existing):
    taken = [other for other in timelineNames(projectFolder) if other.lower() == name.lower()]
    if existing is not None or taken:
      raise ProjectError(f"the project already has a timeline named {taken[0] if taken else name}")
    return content
  return changeModel(projectFolder, path, Timeline, created)[1]


def createTimeline(projectFolder, name, frameRate, width, height, songStart):
  return newTimeline(projectFolder, name,
    Timeline(frameRate=frameRate, width=width, height=height, songStart=songStart, nextShot=1, tracks=[]))


def copyTimeline(projectFolder, name, copyName):
  """Writes a timeline again under another name, shot numbers and all, for trying another cut beside it."""
  return newTimeline(projectFolder, copyName, loadTimeline(projectFolder, name))


def changeTimeline(projectFolder, name, change):
  """Applies change(timeline) -> timeline under the file's lock, so two servers editing one project take turns and
  neither writes over an edit it has not read; returns (before, after). A change that raises leaves the file as it
  was."""
  path = requireTimeline(projectFolder, name)

  def changed(timeline):
    if timeline is None:
      raise ProjectError(f"the timeline {name} was removed while it was being changed")
    return change(timeline)
  return changeModel(projectFolder, path, Timeline, changed)
