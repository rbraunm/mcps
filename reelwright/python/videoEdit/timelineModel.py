"""The timeline: a project's timelines/<name>.json. Tracks hold entries; an entry is a slot of whole frames on the
timeline (start and length) filled from one of its takes. Every number of frames counts frames of the timeline's
own rate, frame 0 being its first; a time on the timeline is frame / frameRate.

Shots are numbered once and keep their number for life: a number is never given to another entry.

A take shows a logged source, or another timeline of the project as if it were a clip (its frames are that
timeline's frames as a render has them, at its own frame rate and size, opaque, without its sound), from a place
in it. An unsynced take names that place (sourceIn, the source time shown on
the entry's first frame); a synced take follows the song by its source's measured sync offset, so moving the entry
moves the take's place with it. An entry's speed is a keyframed value, source seconds per second of the timeline on
each of its frames: every frame shows the source time of the frame before it plus that frame's speed over the frame
rate (shotTime.py), and the source frame shown is the one on screen at that time. With inBetweens "blend" or
"motion" the frames whose time falls between two source frames are pictures generated from the frames around them.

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
from videoEdit.keyframes import Animated, easings, levelsOf, mostFrames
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
# How far, in pixels of the frame, a picture's anchor may lie from its centre and the anchor be moved: eight times
# the largest frame's side, far beyond where any of a picture is still in the frame.
largestOffset = 8 * frameSides[1]
# Ten thousand turns either way.
largestRotation = 3600000
# Source seconds per second of the timeline: an hour of source in a twenty-fifth of a second.
largestSpeed = 90000
# A take's place in its source, in seconds either side of the source's start: as far as the longest timeline runs
# at one frame a second. A clip holds no time before its start; a still holds its one frame at every time.
largestSourceTime = mostFrames
cropSides = ("cropLeft", "cropTop", "cropRight", "cropBottom")
shotValues = ("opacity", "positionX", "positionY", "scale", "rotation", "anchorX", "anchorY", *cropSides, "speed")
inBetweenKinds = ("none", "blend", "motion")
# How the edge of a wipe travels: to the right means that the incoming shot is uncovered from the left.
wipeKinds = ("wipeRight", "wipeLeft", "wipeDown", "wipeUp", "lumaWipe")
transitionKinds = ("crossfade", "dipToBlack", "dipToWhite", *wipeKinds)
transitionPlaces = ("centred", "endsAtCut", "startsAtCut")
handleKinds = ("source", "hold")
trackValues = ("opacity",)


class Take(StrictModel):
  name: str
  source: str | None
  timeline: str | None
  synced: bool
  sourceIn: ExactTime | None
  rejected: bool
  note: str

  @model_validator(mode="after")
  def placeIsStatedOnce(self) -> Self:
    if not isPlainName(self.name):
      raise ValueError(f"a take's name is {plainNameRule}, got {self.name!r}")
    if (self.source is None) == (self.timeline is None):
      raise ValueError(f"take {self.name} shows a logged source or another timeline of the project: one of the two")
    shown = self.timeline if self.source is None else self.source
    if not isPlainName(shown):
      raise ValueError(f"take {self.name} names its source as the library does, and a timeline by its name, which is "
        f"{plainNameRule}, got {shown!r}")
    if self.timeline is not None and self.synced:
      raise ValueError(f"take {self.name} shows the timeline {self.timeline}, which has no place against the song of "
        "its own; a take is synced through its source's measured offset")
    if self.synced == (self.sourceIn is not None):
      raise ValueError(f"take {self.name} must be synced or have a sourceIn, not both and not neither")
    if self.sourceIn is not None and abs(self.sourceIn) > largestSourceTime:
      raise ValueError(f"take {self.name} has a sourceIn within {largestSourceTime} seconds of its source's start, "
        f"got {formatTime(self.sourceIn)}")
    return self


def requireLevels(what, value, lowest, highest, rule):
  if any(not lowest <= level <= highest for level in levelsOf(value)):
    raise ValueError(f"{what} is {rule}, got {[formatTime(level) for level in levelsOf(value)]}")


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
    for name in ("positionX", "positionY", "anchorX", "anchorY"):
      requireLevels(f"{name}", getattr(self, name), -largestOffset, largestOffset,
        f"from -{largestOffset} to {largestOffset} pixels")
    requireLevels("a rotation", self.rotation, -largestRotation, largestRotation,
      f"from -{largestRotation} to {largestRotation} degrees")
    return self


def transitionReach(place, frames):
  """(how many frames before its cut, how many after) a transition of a number of frames lies at a place about the
  cut; of an odd number about the cut, the one more lies after it."""
  if place not in transitionPlaces:
    raise ProjectError(f"a transition's place is one of {list(transitionPlaces)}, got {place!r}")
  before = {"centred": frames // 2, "endsAtCut": frames, "startsAtCut": 0}[place]
  return before, frames - before


class Transition(StrictModel):
  """How a shot comes in from the shot before it on its track, fromShot, which ends where it starts: over frames
  frames, lying about that cut by place. The transition takes frames of each shot beyond the cut: before the cut
  the incoming shot is shown before its own first frame, after it the outgoing shot beyond its own last; a handle
  says what a shot shows there, its source going on at its own speed (source) or its edge frame held (hold), and
  is None for a shot of which the transition's place needs nothing beyond its own frames."""
  fromShot: int
  kind: str
  frames: int
  place: str
  easing: str
  softness: ExactRatio | None
  pattern: str | None
  outgoingHandle: str | None
  incomingHandle: str | None

  @property
  def before(self):
    return transitionReach(self.place, self.frames)[0]

  @property
  def after(self):
    return transitionReach(self.place, self.frames)[1]

  @model_validator(mode="after")
  def partsAgree(self) -> Self:
    if self.kind not in transitionKinds or self.place not in transitionPlaces or self.easing not in easings:
      raise ValueError(f"a transition's kind is one of {list(transitionKinds)}, its place one of "
        f"{list(transitionPlaces)} and its easing one of {list(easings)}, got {self.kind!r}, {self.place!r} and "
        f"{self.easing!r}")
    if not 1 <= self.frames <= mostFrames:
      raise ValueError(f"a transition lasts at least one frame and at most {mostFrames}, got {self.frames}")
    if (self.softness is not None) != (self.kind in wipeKinds) or (self.softness is not None
        and not 0 <= self.softness <= 1):
      raise ValueError(f"a wipe has a softness from 0 to 1 and no other transition has one; this {self.kind} has "
        f"{None if self.softness is None else formatTime(self.softness)}")
    if (self.pattern is not None) != (self.kind == "lumaWipe") or (self.pattern is not None
        and not isPlainName(self.pattern)):
      raise ValueError("a lumaWipe names the logged still that is its pattern, as the library names it, and no other "
        f"transition names one; this {self.kind} has {self.pattern!r}")
    for what, handle, needed in (("outgoing", self.outgoingHandle, self.after), ("incoming", self.incomingHandle,
        self.before)):
      if (handle is None) != (needed == 0) or (handle is not None and handle not in handleKinds):
        raise ValueError(f"a transition's {what}Handle is one of {list(handleKinds)} where the transition shows the "
          f"{what} shot beyond its own frames and null where it does not; this one shows {needed} such frames and "
          f"has {handle!r}")
    return self


def identityTransform():
  return Transform(**{name: Fraction(1 if name == "scale" else 0) for name in Transform.model_fields})


class Entry(StrictModel):
  shot: int
  start: int
  length: int
  speed: Animated
  inBetweens: str
  takes: list[Take]
  active: str
  opacity: Animated
  blend: str | None
  transform: Transform
  transition: Transition | None

  @property
  def end(self):
    return self.start + self.length

  @property
  def activeTake(self):
    return next(take for take in self.takes if take.name == self.active)

  @property
  def playsAsItIs(self):
    """Whether the shot plays at the speed 1 on every frame."""
    return all(level == 1 for level in levelsOf(self.speed))

  def take(self, name):
    found = [take for take in self.takes if take.name == name]
    if not found:
      raise ProjectError(f"shot {self.shot} has no take named {name}; it has {[take.name for take in self.takes]}")
    return found[0]

  def value(self, name):
    """One of the shot's keyframed values: a number or keyframes."""
    if name not in shotValues:
      raise ProjectError(f"a shot's keyframed values are {list(shotValues)}, got {name!r}")
    return getattr(self, name) if name in ("opacity", "speed") else getattr(self.transform, name)

  def setValue(self, name, keyframes):
    self.value(name)
    if name in ("opacity", "speed"):
      setattr(self, name, keyframes)
    else:
      setattr(self.transform, name, keyframes)

  @model_validator(mode="after")
  def slotAndTakesAgree(self) -> Self:
    if self.start < 0 or self.length < 1 or self.end > mostFrames:
      raise ValueError(f"shot {self.shot} must start at frame 0 or later, last at least one frame and end by frame "
        f"{mostFrames}, the most a timeline runs for; it starts at {self.start} and lasts {self.length}")
    requireLevels(f"shot {self.shot}'s speed", self.speed, -largestSpeed, largestSpeed,
      f"from -{largestSpeed} to {largestSpeed}")
    if self.inBetweens not in inBetweenKinds:
      raise ValueError(f"shot {self.shot}'s inBetweens is one of {list(inBetweenKinds)}, got {self.inBetweens!r}")
    names = [take.name for take in self.takes]
    if not names or len(set(names)) != len(names):
      raise ValueError(f"shot {self.shot} needs at least one take and no two of one name, got {names}")
    if self.active not in names:
      raise ValueError(f"shot {self.shot}'s active take {self.active} is not one of {names}")
    if self.activeTake.rejected:
      raise ValueError(f"shot {self.shot}'s active take {self.active} is marked rejected")
    if not self.playsAsItIs and any(take.synced for take in self.takes):
      raise ValueError(f"shot {self.shot} has a synced take, which plays at speed 1, and speed "
        f"{' to '.join(formatTime(level) for level in dict.fromkeys(levelsOf(self.speed)))}")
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

  def located(self, shot):
    """(track, entry) of a shot number."""
    for track in self.tracks:
      for entry in track.entries:
        if entry.shot == shot:
          return track, entry
    raise ProjectError(f"the timeline has no shot {shot}")

  def reach(self, entry):
    """(how many frames before its first, how many after its last, whether its first frame is held before, whether
    its last is held after) the transitions at a shot's two ends show of it beyond its own frames."""
    entries = self.located(entry.shot)[0].entries
    place = next(place for place, other in enumerate(entries) if other.shot == entry.shot)
    into = entry.transition
    out = entries[place + 1].transition if place + 1 < len(entries) else None
    out = out if out is not None and out.fromShot == entry.shot else None
    return (into.before if into else 0, out.after if out else 0, bool(into) and into.incomingHandle == "hold",
      bool(out) and out.outgoingHandle == "hold")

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
    if not -mostFrames <= self.songStart <= mostFrames:
      raise ValueError(f"songStart lies within {mostFrames} frames of the timeline's first, got {self.songStart}")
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
      for earlier, later in zip([None, *track.entries], track.entries):
        into = later.transition
        if into is not None and (earlier is None or earlier.shot != into.fromShot or earlier.end != later.start):
          raise ValueError(f"shot {later.shot} comes in by a transition from shot {into.fromShot}, which does not end "
            f"on its track where shot {later.shot} starts, at frame {later.start}; a transition lies between two "
            "shots that touch, and an edit that parts them or puts another shot between them is refused: take the "
            "transition off first (setTransition with the kind cut)")
      for entry, following in zip(track.entries, [*track.entries[1:], None]):
        taken = [(f"into it from shot {entry.transition.fromShot}", entry.transition.after)] if entry.transition else []
        if following is not None and following.transition is not None:
          taken.append((f"out of it to shot {following.shot}", following.transition.before))
        if sum(frames for _, frames in taken) > entry.length:
          raise ValueError(f"shot {entry.shot} is {entry.length} frames long, and "
            + " and ".join(f"the transition {where} lies on {frames} of them" for where, frames in taken)
            + "; a transition's frames lie inside its two shots, and two transitions share none")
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
