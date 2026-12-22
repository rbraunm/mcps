"""One tool call's view of a project: its folder, the machine's tools and roots, and the library entries, verified
clips and song it has read so far."""
import os

from videoEdit import keyframes, songMap, sourceLibrary
from videoEdit.cutLayers import fittedBox, largestPictureSide, rounded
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
    """The project's song, or None for a project without one."""
    if not self.songRead:
      hasSong = os.path.exists(songMap.songPath(self.folder))
      self.songFile = songMap.loadSong(self.folder) if hasSong else None
      self.songRead = True
    return self.songFile

  def takeIn(self, timeline, entry, take):
    """The source time a take shows on its entry's first frame."""
    if not take.synced:
      return take.sourceIn
    sync, song = self.source(take.source).sync, self.song()
    if song is None:
      raise ProjectError(f"take {take.name} of shot {entry.shot} is synced, and the project has no song")
    if sync is None:
      raise ProjectError(f"take {take.name} of shot {entry.shot} is synced, and its source {take.source} has no sync "
        "offset; measure it with measureSourceSync")
    if (sync.song, sync.songStream) != song.sound:
      raise ProjectError(f"the sync offset of {take.source} holds for another song than the project now has; "
        "measure it again")
    return timeline.songTimeOf(entry.start) - sync.songOffset

  def requireFits(self, timeline, entry, take):
    """The source time a take shows on its entry's first frame; stops unless every frame of the entry has a frame
    of the take's source to show. A still has one frame, which is on screen at every time from 0 on: it fills a
    shot of any length, and its shot plays at speed 1, a still being no other picture faster or slower."""
    source = self.source(take.source)
    if source.kind == "audio":
      raise ProjectError(f"take {take.name} of shot {entry.shot} uses {take.source}, which is sound without a picture")
    width, height, _, _ = fittedBox(source.measured.video, (timeline.width, timeline.height))
    largest = max(keyframes.levelsOf(entry.value("scale")))
    if max(width, height) * largest > largestPictureSide:
      raise ProjectError(f"take {take.name} of shot {entry.shot} scaled by {formatTime(largest)} is a picture of "
        f"{rounded(width * largest)} by {rounded(height * largest)} pixels; the largest handled is "
        f"{largestPictureSide} a side")
    if source.kind == "still":
      if take.synced or entry.speed != 1:
        raise ProjectError(f"take {take.name} of shot {entry.shot} uses {take.source}, which is a still: it has one "
          "frame, so it is not synced to the song and its shot plays at speed 1")
      return take.sourceIn
    first = self.takeIn(timeline, entry, take)
    last = first + (entry.length - 1) * entry.speed / timeline.frameRate
    if first < 0 or last >= source.duration:
      raise ProjectError(f"take {take.name} of shot {entry.shot} needs {take.source} from {formatTime(first)} to "
        f"{formatTime(last)}, and the clip runs from 0 to {formatTime(source.duration)}")
    return first

  def brokenTakes(self, timeline, shots):
    """{(shot, take name): why the take cannot fill its shot's frames} for the takes of the given shots, active or
    not, that cannot."""
    broken = {}
    for shot in shots:
      _, entry = timeline.located(shot)
      for take in entry.takes:
        try:
          self.requireFits(timeline, entry, take)
        except ProjectError as error:
          broken[(shot, take.name)] = str(error)
    return broken

  def editTimeline(self, name, operation):
    """Applies an editing operation (timeline -> timeline) to a timeline file under its lock and returns the
    timeline (before, after). An edit may not leave a take unable to fill its shot's frames that could fill them
    before, and may not make such a take the active one; it is then refused with the reason, and the file stays as
    it was. A take that already could not (its clip was logged again from a shorter file, or is logged no more)
    stands in no edit's way, so the shot can be repaired: by another active take, by removing or slipping the
    take, by trimming the shot."""
    def change(before):
      after = Timeline.model_validate(operation(before.model_copy(deep=True)).model_dump(mode="json"))
      touched = touchedShots(before, after)
      activeBefore = {entry.shot: entry.active for entry in before.entries}
      brokenBefore = self.brokenTakes(before, [shot for shot in touched if shot in activeBefore])
      for (shot, takeName), problem in self.brokenTakes(after, touched).items():
        if (shot, takeName) not in brokenBefore:
          raise ProjectError(problem)
        if after.located(shot)[1].active == takeName != activeBefore[shot]:
          raise ProjectError(f"{problem}; a take that cannot fill its shot is not made the active one")
      return after
    return changeTimeline(self.folder, name, change)

  def frameAt(self, name, time):
    """The frame of a source's video on screen at a time of the source."""
    source = self.source(name)
    video = source.measured.video
    if source.kind == "still":
      return 0
    if video.constantFrameRate:
      return time.numerator * video.frameRate.numerator // (time.denominator * video.frameRate.denominator)
    return self.verifiedSource(name)[1].indexAt(time)

  def frameShown(self, timeline, entry, take, start, frame):
    """The source frame a take shows on a frame of the timeline inside its entry, start being the source time on
    the entry's first frame: the frame on screen at start + k * speed / frameRate."""
    return self.frameAt(take.source, start + (frame - entry.start) * entry.speed / timeline.frameRate)
