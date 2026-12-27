"""One tool call's view of a project: its folder, the machine's tools and roots, and the library entries, verified
clips and song it has read so far."""

from videoEdit import colourGrades, cutSound, keyframes, shotStabilizing, shotTime, shotTitles, songMap, sourceLibrary, textStyles
from videoEdit.cutLayers import fittedBox, largestPictureSide, rounded
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError, isFile, projectLight
from videoEdit.timelineEdits import touchedShots
from videoEdit.sourceFrames import displaySize
from videoEdit.timelineModel import Timeline, changeTimeline, entriesOf, loadTimeline


# The pixel formats ffmpeg's minterpolate takes as they are; any other it would first convert, by assumptions of
# its own about what the pixels mean.
generatedFormats = ("yuv420p", "yuv422p", "yuv444p", "yuv410p", "yuv411p", "yuv440p", "yuvj420p", "yuvj422p",
  "yuvj444p", "yuvj411p", "yuvj440p", "yuva420p", "yuva422p", "yuva444p", "gray")


class ProjectContext:
  def __init__(self, tools, roots, folder):
    self.tools = tools
    self.roots = roots
    self.folder = folder
    self.sources = {}
    self.timelines = {}
    self.verified = {}
    self.fonts = {}
    self.styles = None
    self.grades = None
    self.songRead = False
    self.light = None

  def timeline(self, name):
    """A timeline of the project, as its file holds it when this call first reads it."""
    if name not in self.timelines:
      self.timelines[name] = loadTimeline(self.folder, name)
    return self.timelines[name]

  def lightOf(self, track, entry):
    """The space blur, glow and resampling of a shot's picture work in: as the shot states, or its track, or the
    project, whose marker is read once a call."""
    if self.light is None:
      self.light = projectLight(self.folder)
    return entry.light or track.light or self.light

  def shownWithin(self, name):
    """The names of the timelines a timeline shows, itself among them when it comes round to itself, through
    however many others."""
    found, waiting = set(), [name]
    while waiting:
      for take in (take for entry in self.timeline(waiting.pop()).entries for take in entry.takes):
        if take.timeline is not None and take.timeline not in found:
          found.add(take.timeline)
          waiting.append(take.timeline)
    return found

  def shownSize(self, take):
    """(width, height) at which what a take shows is displayed."""
    if not take.showsMedia:
      raise ProjectError(f"take {take.name} is {take.kind}, which shows no source and so has no picture of one's size")
    if take.timeline is not None:
      return self.timeline(take.timeline).width, self.timeline(take.timeline).height
    return displaySize(self.source(take.source).measured.video)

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

  def titleFont(self, font):
    """(the Face of a title's font on this machine, the SHA-256 of its file), found once a call."""
    key = font.model_dump_json()
    if key not in self.fonts:
      self.fonts[key] = shotTitles.resolvedFont(self.tools, self.roots, self.folder, font)
    return self.fonts[key]

  def styledTitle(self, title):
    """A title with what it leaves to its text style stated (textStyles.styled); the project's styles are read
    once a call."""
    if self.styles is None:
      self.styles = textStyles.loadStyles(self.folder)
    if title.style not in self.styles:
      raise ProjectError(f"the title {title.text[:40]!r} names the text style {title.style}, which the project does "
        f"not have; it has {sorted(self.styles)}, and setTextStyle makes one")
    return textStyles.styled(title, self.styles[title.style])

  def grade(self, name):
    """A grade of the project by its name; the project's grades are read once a call."""
    if self.grades is None:
      self.grades = colourGrades.loadGrades(self.folder)
    if name not in self.grades:
      raise ProjectError(f"a shot or a track names the grade {name}, which the project does not have; it has "
        f"{sorted(self.grades)} (setGrade makes one, setColour with grade none takes the name off)")
    return self.grades[name]

  def laidOutTitle(self, timeline, title, output=None):
    """A title as it is drawn in the timeline's own frame, or in the frame of one of the timeline's outputs: with
    its style's look (textStyles.styled) and laid out in that frame (shotTitles.laidOut)."""
    frame, styled = (timeline.width, timeline.height), self.styledTitle(title)
    return shotTitles.laidOut(styled, self.titleFont(styled.font)[0], frame,
      frame if output is None else (output.width, output.height), None if output is None else output.name)

  def song(self):
    """The project's song, or None for a project without one."""
    if not self.songRead:
      hasSong = isFile(songMap.songPath(self.folder))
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
    shot of any length, and its shot plays at speed 1, a still being no other picture faster or slower. A take that
    shows a timeline needs that timeline's frames as a clip's are needed: it runs from 0 to its length."""
    if timeline.isOnSound(entry):
      return self.requireSoundFits(timeline, entry, take)
    if entry.transition is not None and entry.transition.pattern is not None:
      if self.source(entry.transition.pattern).kind != "still":
        raise ProjectError(f"shot {entry.shot} comes in by a wipe whose pattern, {entry.transition.pattern}, is no "
          "still; a pattern is one grey picture")
    if take.isAdjustment:
      return take.sourceIn
    if take.isFill or take.drawing is not None:
      self.requireScaleFits(entry, take, timeline.width, timeline.height)
      return take.sourceIn
    if take.isTitle:
      shotTitles.requireGlyphs(self.titleFont(self.styledTitle(take.title).font)[0], take.title)
      self.requireScaleFits(entry, take, timeline.width, timeline.height)
      return take.sourceIn
    if take.timeline is not None:
      inner, what, source = self.timeline(take.timeline), f"the timeline {take.timeline}", None
      if take.timeline in self.shownWithin(take.timeline):
        raise ProjectError(f"take {take.name} of shot {entry.shot} shows {what}, which shows itself through the "
          "timelines it shows; a timeline is not shown inside itself")
      if inner.length == 0:
        raise ProjectError(f"take {take.name} of shot {entry.shot} shows {what}, which holds no shots")
      if entry.inBetweens != "none":
        raise ProjectError(f"take {take.name} of shot {entry.shot} shows {what}; pictures between frames are "
          "generated from a clip's own frames (inBetweens none)")
      duration = inner.timeOf(inner.length)
    else:
      source, what = self.source(take.source), take.source
      if source.kind == "audio":
        raise ProjectError(f"take {take.name} of shot {entry.shot} uses {take.source}, which is sound without a picture")
      duration = source.duration
    self.requireScaleFits(entry, take, *fittedBox(self.shownSize(take), (timeline.width, timeline.height))[:2])
    if source is not None and source.kind == "still":
      if entry.stabilize is not None:
        shotStabilizing.requireRun(self, entry, source, [0])
      if take.synced or not entry.playsAsItIs or entry.inBetweens != "none":
        raise ProjectError(f"take {take.name} of shot {entry.shot} uses {take.source}, which is a still: it has one "
          "frame, so it is not synced to the song, its shot plays at speed 1 and nothing lies between its frames")
      return take.sourceIn
    first = self.takeIn(timeline, entry, take)
    before, after, heldBefore, heldAfter = timeline.reach(entry)
    reached = (0 if heldBefore else -before, entry.length + (0 if heldAfter else after))
    times = [first + offset for offset in shotTime.offsets(entry.speed, *reached, timeline.frameRate)]
    if min(times) < 0 or max(times) >= duration:
      beyond = "" if reached == (0, entry.length) else ", with the frames its transitions show of it beyond its own"
      raise ProjectError(f"take {take.name} of shot {entry.shot} needs {what} from {formatTime(min(times))} to "
        f"{formatTime(max(times))}{beyond}, and {'it' if source is None else 'the clip'} runs from 0 to "
        f"{formatTime(duration)}")
    if entry.inBetweens != "none":
      if heldBefore or heldAfter:
        raise ProjectError(f"shot {entry.shot} shows generated pictures between its source frames (inBetweens "
          f"{entry.inBetweens}), and a transition holds its edge frame; with generated pictures a transition takes "
          "the source as it goes on (the handle source)")
      self.requireInBetweens(entry, take, source, reached)
    if entry.stabilize is not None:
      shotStabilizing.requireRun(self, entry, source, [self.frameAt(take.source, time) for time in times])
    return first

  def soundStart(self, name):
    """How long after a source's time 0 its sound's first sample plays: nothing for a source that is sound alone,
    whose time 0 is that sample, and for a clip the time by which its sound stream starts after its first frame."""
    measured = self.source(name).measured
    return 0 if measured.video is None else measured.audio.startTime - measured.video.startTime

  def requireSoundFits(self, timeline, entry, take):
    """The source time a take of a shot of a sound track plays on the shot's first frame; stops unless the take's
    source has sound for every frame of the shot and for those a crossfade plays of it beyond them."""
    source = self.source(take.source)
    audio = source.measured.audio
    if audio is None:
      raise ProjectError(f"take {take.name} of shot {entry.shot} uses {take.source}, which has no sound")
    cutSound.requireMixable(audio, take.source)
    first = self.takeIn(timeline, entry, take)
    before, after, _, _ = timeline.reach(entry)
    start = self.soundStart(take.source)
    times = [first + offset for offset in shotTime.offsets(entry.speed, -before, entry.length + after + 1, timeline.frameRate)]
    needed = min(times), max(times)
    if needed[0] < start or needed[1] > start + audio.duration:
      beyond = "" if (before, after) == (0, 0) else ", with what its crossfades play of it beyond its own frames"
      raise ProjectError(f"take {take.name} of shot {entry.shot} needs the sound of {take.source} from "
        f"{formatTime(needed[0])} to {formatTime(needed[1])}{beyond}, and it runs from {formatTime(start)} to "
        f"{formatTime(start + audio.duration)}")
    return first

  def requireScaleFits(self, entry, take, width, height):
    """Stops a shot whose picture, of a fitted size, would at its largest scale be larger than is handled."""
    largest = max(keyframes.levelsOf(entry.value("scale")))
    if max(width, height) * largest > largestPictureSide:
      raise ProjectError(f"take {take.name} of shot {entry.shot} scaled by {formatTime(largest)} is a picture of "
        f"{rounded(width * largest)} by {rounded(height * largest)} pixels; the largest handled is "
        f"{largestPictureSide} a side")

  def requireInBetweens(self, entry, take, source, reached):
    """Stops unless a take's pictures between source frames can be generated: the generator follows the source one
    way through time, and takes the pixels of the formats it knows as they are."""
    speeds = keyframes.valuesOver(entry.speed, *reached)
    if not (all(speed > 0 for speed in speeds) or all(speed < 0 for speed in speeds)):
      raise ProjectError(f"shot {entry.shot} shows generated pictures between its source frames (inBetweens "
        f"{entry.inBetweens}), which needs a speed above 0 on every frame it is shown on, or below 0 on every one; "
        f"it has speeds from {formatTime(min(speeds))} to {formatTime(max(speeds))}")
    if source.measured.video.pixelFormat not in generatedFormats:
      raise ProjectError(f"take {take.name} of shot {entry.shot} uses {take.source}, whose pixels are stored as "
        f"{source.measured.video.pixelFormat}; pictures between frames are generated for {list(generatedFormats)}")

  def brokenTakes(self, timeline, entries):
    """{(shot, take name): why the take cannot fill its shot's frames} for the takes of the given shots, active or
    not, that cannot."""
    broken = {}
    for entry in entries:
      shot = entry.shot
      for take in entry.takes:
        try:
          self.requireFits(timeline, entry, take)
        except ProjectError as error:
          broken[(shot, take.name)] = str(error)
    return broken

  def editTimeline(self, name, operation):
    """Applies an editing operation (opened timeline -> timeline) to a timeline and returns the TimelineChange."""
    return changeTimeline(self.folder, name, operation, lambda change: self.accept(name, change))

  def accept(self, name, change):
    """Stops an edit that leaves a take unable to fill its shot's frames that could fill them before, or makes such a
    take the active one. A take that already could not (its clip was logged again from a shorter file, or is logged no
    more) stands in no edit's way, so the shot can be repaired: by another active take, by removing or slipping the
    take, by trimming the shot."""
    before, after = change.before.bound(self.folder), change.after.bound(self.folder)
    self.timelines[name] = after
    touched = entriesOf(after, {entry.shot for entry in touchedShots(change)})
    after.requireExpressions({entry.shot for entry in touched})
    for take in [take for entry in touched for take in entry.takes if take.timeline is not None]:
      if name in {take.timeline} | self.shownWithin(take.timeline):
        raise ProjectError(f"take {take.name} shows the timeline {take.timeline}, which shows {name} itself; a timeline is "
          "not shown inside itself")
    broken = self.brokenTakes(after, touched)
    if not broken:
      return
    self.timelines[name] = before
    earlier = entriesOf(before, {shot for shot, _ in broken})
    activeBefore = {entry.shot: entry.active for entry in earlier}
    brokenBefore = self.brokenTakes(before, earlier)
    self.timelines[name] = after
    for (shot, takeName), problem in broken.items():
      if (shot, takeName) not in brokenBefore:
        raise ProjectError(problem)
      if after.located(shot)[1].active == takeName != activeBefore[shot]:
        raise ProjectError(f"{problem}; a take that cannot fill its shot is not made the active one")

  def frameOf(self, take, time):
    """The frame of what a take shows that is on screen at a time of it: of its source's video, or of the
    timeline it shows."""
    if not take.showsMedia:
      raise ProjectError(f"take {take.name} is {take.kind}, which shows no source and so no frames of one")
    return self.timeline(take.timeline).frameAt(time) if take.timeline is not None else self.frameAt(take.source, time)

  def frameAt(self, name, time):
    """The frame of a source's video on screen at a time of the source."""
    source = self.source(name)
    video = source.measured.video
    if source.kind == "still":
      return 0
    if video.constantFrameRate:
      return time.numerator * video.frameRate.numerator // (time.denominator * video.frameRate.denominator)
    return self.verifiedSource(name)[1].indexAt(time)

  def startsFrame(self, name, time):
    """Whether a time of a source is the very time one of its frames starts at."""
    video = self.source(name).measured.video
    if video.constantFrameRate:
      return (time * video.frameRate).denominator == 1
    frameTimes = self.verifiedSource(name)[1]
    return frameTimes.timeOf(frameTimes.indexAt(time)) == time

  def sourceTimes(self, timeline, entry, take, first, end):
    """The source time a take shows on each of the timeline's frames first to end - 1."""
    start = self.takeIn(timeline, entry, take)
    return [start + offset for offset in
      shotTime.offsets(entry.speed, first - entry.start, end - entry.start, timeline.frameRate)]

  def framesShown(self, timeline, entry, take, start, first, end):
    """The source frame a take shows on each of the timeline's frames first to end - 1, start being the source time
    on its entry's first frame: the frame on screen at the time the entry's speed has brought it to."""
    return [self.frameOf(take, start + offset) for offset in
      shotTime.offsets(entry.speed, first - entry.start, end - entry.start, timeline.frameRate)]
