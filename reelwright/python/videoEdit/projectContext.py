"""One tool call's view of a project: its folder, the machine's tools and roots, and the library entries, verified
clips and song map it has read so far."""
import os

from videoEdit import songMap, sourceLibrary
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineEdits import touchedShots
from videoEdit.timelineModel import Timeline, changeTimeline


class ProjectContext:
  def __init__(self, tools, roots, folder):
    self.tools = tools
    self.roots = roots
    self.folder = folder
    self.sources = {}
    self.verified = {}
    self.songRead = False

  def source(self, name):
    if name not in self.sources:
      self.sources[name] = sourceLibrary.loadSource(self.folder, name)
    return self.sources[name]

  def sourcePath(self, name):
    return self.roots.resolve(self.folder, self.source(name).file)

  def verifiedSource(self, name):
    """(path, frame times) of a source's clip, checked once to hold the content that was logged."""
    if name not in self.verified:
      entry, path = self.source(name), self.sourcePath(name)
      sourceLibrary.requireAsLogged(self.tools, path, entry.measured.identity, name, sourceLibrary.logAgain)
      self.verified[name] = (path, sourceLibrary.frameTimesAsLogged(self.tools, path, entry, name))
    return self.verified[name]

  def song(self):
    """The song map, or None for a project without one."""
    if not self.songRead:
      hasSong = os.path.exists(songMap.songPath(self.folder))
      self.songMap = songMap.loadSong(self.folder) if hasSong else None
      self.songRead = True
    return self.songMap

  def takeIn(self, timeline, entry, take):
    """The source time a take shows on its entry's first frame."""
    if not take.synced:
      return take.sourceIn
    sync, song = self.source(take.source).sync, self.song()
    if song is None:
      raise ProjectError(f"take {take.name} of shot {entry.shot} is synced, and the project has no song map")
    if sync is None:
      raise ProjectError(f"take {take.name} of shot {entry.shot} is synced, and its source {take.source} has no sync "
        "offset; measure it with measureSourceSync")
    if sync.song != song.measured.identity.sha256:
      raise ProjectError(f"the sync offset of {take.source} was measured against another song; measure it again")
    return timeline.songTimeOf(entry.start) - sync.songOffset

  def requireFits(self, timeline, entry, take):
    """The source time a take shows on its entry's first frame; stops unless every frame of the entry has a frame
    of the take's source to show."""
    source = self.source(take.source)
    if source.kind != "video":
      raise ProjectError(f"take {take.name} of shot {entry.shot} uses {take.source}, which is {source.kind}, not video")
    first = self.takeIn(timeline, entry, take)
    last = first + (entry.length - 1) * entry.speed / timeline.frameRate
    if first < 0 or last >= source.duration:
      raise ProjectError(f"take {take.name} of shot {entry.shot} needs {take.source} from {formatTime(first)} to "
        f"{formatTime(last)}, and the clip runs from 0 to {formatTime(source.duration)}")
    return first

  def requireShotsFit(self, timeline, shots):
    """Stops unless every take of the given shots, active or not, can fill its shot's frames."""
    for shot in shots:
      _, entry = timeline.located(shot)
      for take in entry.takes:
        self.requireFits(timeline, entry, take)

  def editTimeline(self, name, operation):
    """Applies an editing operation (timeline -> timeline) to a timeline file under its lock and returns the
    timeline (before, after). Every take of every shot the edit touched must have source frames for all of the
    shot's frames; an edit that leaves one without is refused with the reason, and the file stays as it was."""
    def change(before):
      after = Timeline.model_validate(operation(before.model_copy(deep=True)).model_dump(mode="json"))
      self.requireShotsFit(after, touchedShots(before, after))
      return after
    return changeTimeline(self.folder, name, change)

  def frameAt(self, name, time):
    """The frame of a source's video on screen at a time of the source."""
    video = self.source(name).measured.video
    if video.constantFrameRate:
      return time.numerator * video.frameRate.numerator // (time.denominator * video.frameRate.denominator)
    return self.verifiedSource(name)[1].indexAt(time)

  def frameShown(self, timeline, entry, take, start, frame):
    """The source frame a take shows on a frame of the timeline inside its entry, start being the source time on
    the entry's first frame: the frame on screen at start + k * speed / frameRate."""
    return self.frameAt(take.source, start + (frame - entry.start) * entry.speed / timeline.frameRate)
