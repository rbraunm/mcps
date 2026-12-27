"""The song: the project's song.json. A song is its file and what was measured of the file's sound; the cut's sound
is that file, laid from the timeline's songStart, and nothing more is needed for it. On top of that the file may
hold the beat map (the measured beats, the tempo each stretch of them was tracked at, and where bars run) and the
sections and lyric lines Claude entered. Every time in it is a time in the song. Tempo and bar length may change
along the song: both are lists of stretches, one entry for a plain song."""
import bisect
import os
from fractions import Fraction
from typing import Self

from pydantic import model_validator

from videoEdit import beatAnalysis, sourceProbe
from videoEdit.exactTime import ExactRatio, ExactTime, formatTime
from videoEdit.mediaRoots import MediaReference
from videoEdit.projectFiles import ProjectError, changeModel, isFile, readModel
from videoEdit.sourceLibrary import requireAsLogged
from videoEdit.sourceProbe import MediaFacts
from videoEdit.strictModel import StrictModel

songFileName = "song.json"
putBack = "put the song's file back, or make this file the song with the tool song and replace"
noSong = "the project has no song; the tool song takes its file"
noBeatMap = "the song has no beat map; the tool song with beatsPerBar tracks one"
longestNote = 500


class TempoStretch(StrictModel):
  start: ExactTime
  beatsPerMinute: ExactRatio


class BarStretch(StrictModel):
  """From the beat at start, bars of beatsPerBar beats, until the next stretch starts."""
  start: ExactTime
  beatsPerBar: int


class Section(StrictModel):
  name: str
  start: ExactTime
  end: ExactTime


class LyricLine(StrictModel):
  start: ExactTime
  end: ExactTime
  text: str
  # From when to when each word of the text, parted by spaces, is sung, where that was measured (workOnSound alignLyrics).
  words: list[list[ExactTime]] | None = None

  @model_validator(mode="after")
  def wordsAreItsTexts(self) -> Self:
    times = [time for word in self.words or () for time in word]
    if self.words is not None and (len(self.words) != len(self.text.split()) or any(len(word) != 2 for word in self.words) or
        times != sorted(times) or not self.start <= times[0] or not times[-1] <= self.end):
      raise ValueError(f"the lyric line {self.text[:60]!r} has {len(self.text.split())} words, each with the times it starts and ends at within "
        f"the line, in order; got {[[formatTime(time) for time in word] for word in self.words][:20]}")
    return self


def requireOrderedSpans(spans, kind, duration):
  previousEnd = Fraction(0)
  for span in spans:
    if not previousEnd <= span.start < span.end <= duration:
      raise ValueError(f"the {kind} from {formatTime(span.start)} to {formatTime(span.end)} must start before it ends, "
        f"follow the one before it without overlap, and lie inside the song, which runs from 0 to {formatTime(duration)}")
    previousEnd = span.end


def requireRising(times, kind):
  for earlier, later in zip(times, times[1:]):
    if not earlier < later:
      raise ValueError(f"{kind} must rise; {formatTime(later)} follows {formatTime(earlier)}")


class BeatMap(StrictModel):
  """note says whose count the tempo and the bars are, or how they were settled; confirmed, whether the one whose
  song it is has confirmed them. A tracker's own reading is unconfirmed."""
  tempos: list[TempoStretch]
  beats: list[ExactTime]
  bars: list[BarStretch]
  note: str
  confirmed: bool

  @property
  def standing(self):
    """What a reader of beats is told with them: the tempos and bars, whose reading they are and whether confirmed."""
    told = self.model_dump(mode="json")
    return {name: told[name] for name in ("tempos", "bars", "note", "confirmed")}

  @property
  def downbeats(self):
    """The beats that start a bar: within each bar stretch, every beatsPerBar-th beat from its first."""
    starts = [bisect.bisect_left(self.beats, stretch.start) for stretch in self.bars]
    downbeats = []
    for stretch, first, following in zip(self.bars, starts, [*starts[1:], len(self.beats)]):
      downbeats += self.beats[first:following:stretch.beatsPerBar]
    return downbeats

  def tempoAt(self, time):
    return [stretch.beatsPerMinute for stretch in self.tempos if stretch.start <= time][-1]

  def barLengthAt(self, time):
    return [stretch.beatsPerBar for stretch in self.bars if stretch.start <= time][-1]

  def requireInside(self, duration):
    if not self.beats or self.beats[0] < 0 or self.beats[-1] >= duration:
      raise ValueError(f"beats lie inside the song, which runs from 0 to {formatTime(duration)}; there are "
        f"{len(self.beats)}" + (f", from {formatTime(self.beats[0])} to {formatTime(self.beats[-1])}" if self.beats
        else ""))
    requireRising(self.beats, "beats")
    if len(self.note) > longestNote:
      raise ValueError(f"a beat map's note is at most {longestNote} characters, got {len(self.note)}")
    if not self.tempos or self.tempos[0].start != 0 or self.tempos[-1].start >= duration:
      raise ValueError("tempos are the stretches the beats were tracked in: the first starts at 0 and all start "
        "inside the song")
    requireRising([stretch.start for stretch in self.tempos], "tempo stretches")
    requireRising([stretch.start for stretch in self.bars], "bar stretches")
    for stretch in self.bars:
      if stretch.beatsPerBar < 1:
        raise ValueError(f"beatsPerBar is at least 1, got {stretch.beatsPerBar}")
      if stretch.start not in self.beats:
        raise ValueError(f"a bar stretch starts on a beat; there is no beat at {formatTime(stretch.start)}")


class SongMap(StrictModel):
  file: MediaReference
  measured: MediaFacts
  beatMap: BeatMap | None
  sections: list[Section]
  lyrics: list[LyricLine]

  @property
  def duration(self):
    return self.measured.audio.duration

  @property
  def sound(self):
    """What the beat map, the sections, the lyrics and every sync offset are of: a content and a stream of it."""
    return self.measured.identity.sha256, self.measured.audio.stream

  @model_validator(mode="after")
  def partsFitTheSong(self) -> Self:
    if self.measured.audio is None:
      raise ValueError("the song has no audio")
    if self.beatMap is not None:
      self.beatMap.requireInside(self.duration)
    requireOrderedSpans(self.sections, "section", self.duration)
    requireOrderedSpans(self.lyrics, "lyric line", self.duration)
    return self


def songPath(projectFolder):
  return os.path.join(projectFolder, songFileName)


def loadSong(projectFolder):
  if not isFile(songPath(projectFolder)):
    raise ProjectError(noSong)
  return readModel(songPath(projectFolder), SongMap)


def requireBeatMap(song):
  if song.beatMap is None:
    raise ProjectError(noBeatMap)
  return song.beatMap


def verifiedSong(tools, roots, projectFolder):
  """The song and its file's path, refused when the file does not hold the content the song was set from."""
  song = loadSong(projectFolder)
  path = roots.resolve(projectFolder, song.file)
  requireAsLogged(tools, path, song.measured.identity, "the song", putBack)
  return song, path


def requireTempo(tempo):
  if tempo is not None and not beatAnalysis.tempoRange[0] <= tempo <= beatAnalysis.tempoRange[1]:
    raise ProjectError(f"a tempo is {beatAnalysis.tempoRange[0]} to {beatAnalysis.tempoRange[1]} beats per minute, "
      f"got {formatTime(tempo)}")


def requireBarLength(beatsPerBar):
  if beatsPerBar < 1:
    raise ProjectError(f"beatsPerBar is at least 1, got {beatsPerBar}")


def setSong(tools, roots, projectFolder, file, replace, audioStream=None):
  """Makes a file the project's song: measures its sound and writes song.json. That is all a cut's sound needs; no
  beat is tracked. The same sound set again (from wherever the file now lies) keeps its beat map, sections and
  lyrics; another sound is refused unless replace is set, and then starts without them, since they were of the
  other."""
  if not os.path.isabs(file):
    raise ProjectError(f"the song must be given by its full path, got {file!r}")
  path = os.path.normpath(file)
  reference = roots.referenceFor(projectFolder, path)
  measured = sourceProbe.measure(tools, path, audioStream=audioStream, soundOnly=True)

  def named(previous):
    fresh = SongMap(file=reference, measured=measured, beatMap=None, sections=[], lyrics=[])
    if previous is None:
      return fresh
    if previous.sound == fresh.sound:
      return SongMap(file=reference, measured=measured, beatMap=previous.beatMap, sections=previous.sections,
        lyrics=previous.lyrics)
    if not replace:
      raise ProjectError(f"the project's song is another sound ({previous.file.root}: {previous.file.path}, audio "
        f"stream {previous.measured.audio.stream}); replace must be set to make this one the song, which drops the "
        "beat map, sections and lyrics of the other and leaves every measured sync offset to be measured again")
    return fresh
  return changeModel(projectFolder, songPath(projectFolder), SongMap, named)[1]


def unchanged(song, measuredSong, what):
  """The song as it is under the lock, refused when it is no longer the sound a measurement was made of."""
  if song is None or song.sound != measuredSong.sound:
    raise ProjectError(f"the project's song was set to another sound while {what}; nothing was written")
  return song


def mapSong(tools, roots, projectFolder, beatsPerBar, tempo, note, confirmed):
  """Tracks the beats of the project's song and writes them as its beat map, replacing the one it had. The tracking
  comes first; the song is then read, checked to be the sound that was tracked, and written under its lock."""
  requireBarLength(beatsPerBar)
  requireTempo(tempo)
  measuredSong, path = verifiedSong(tools, roots, projectFolder)
  analysis = beatAnalysis.analyse(tools, path, measuredSong.measured.audio.stream, measuredSong.duration, beatsPerBar,
    tempo, Fraction(0), None)
  accents = analysis["barPhaseAccents"]
  beats = analysis["beats"]

  def mapped(song):
    song = unchanged(song, measuredSong, "its beats were being tracked").model_copy()
    song.beatMap = BeatMap(tempos=[TempoStretch(start=Fraction(0), beatsPerMinute=analysis["tempo"])], beats=beats,
      bars=[BarStretch(start=beats[accents.index(max(accents))], beatsPerBar=beatsPerBar)], note=note,
      confirmed=confirmed)
    return song
  song = changeModel(projectFolder, songPath(projectFolder), SongMap, mapped)[1]
  return song, analysis["tempoCandidates"], accents


def withoutRepeats(stretches, value):
  """Stretches in order, without one that only repeats the value of the stretch before it."""
  kept = []
  for stretch in sorted(stretches, key=lambda stretch: stretch.start):
    if not kept or value(kept[-1]) != value(stretch):
      kept.append(stretch)
  return kept


def trackSongRange(tools, roots, projectFolder, start, end, beatsPerBar, tempo, note, confirmed):
  """Tracks the beats of one stretch of the song again at its own tempo and bar length, leaving every beat and bar
  outside the stretch as it was; the map's note and confirmed stay where they are given as None."""
  requireBarLength(beatsPerBar)
  requireTempo(tempo)
  measuredSong, path = verifiedSong(tools, roots, projectFolder)
  requireBeatMap(measuredSong)
  duration = measuredSong.duration
  stretchEnd = duration if end is None else end
  if not 0 <= start < stretchEnd <= duration:
    raise ProjectError(f"the stretch {formatTime(start)} to {formatTime(stretchEnd)} is not inside the song, which "
      f"runs from 0 to {formatTime(duration)}")
  analysis = beatAnalysis.analyse(tools, path, measuredSong.measured.audio.stream, duration, beatsPerBar, tempo, start,
    None if stretchEnd == duration else end)
  accents = analysis["barPhaseAccents"]
  tracked = [beat for beat in analysis["beats"] if beat < stretchEnd]

  def retracked(song):
    """The song as it is when the tracking is done, with the stretch's beats, tempo and bars replaced: what another
    call wrote in the meantime outside the stretch stays."""
    song = unchanged(song, measuredSong, "this stretch was being tracked").model_copy()
    beatMap = requireBeatMap(song)
    beats = [beat for beat in beatMap.beats if beat < start] + tracked + [
      beat for beat in beatMap.beats if beat >= stretchEnd]
    outside = lambda stretch: not start <= stretch.start < stretchEnd
    tempos = [stretch for stretch in beatMap.tempos if outside(stretch)] + [
      TempoStretch(start=start, beatsPerMinute=analysis["tempo"])]
    bars = [stretch for stretch in beatMap.bars if outside(stretch)] + [
      BarStretch(start=tracked[accents.index(max(accents))], beatsPerBar=beatsPerBar)]
    if stretchEnd < duration:
      # What follows the stretch keeps its own tempo and its own bar lines, restated where it now resumes.
      tempos.append(TempoStretch(start=stretchEnd, beatsPerMinute=beatMap.tempoAt(stretchEnd)))
      resumed = [downbeat for downbeat in beatMap.downbeats if downbeat >= stretchEnd]
      if resumed:
        bars.append(BarStretch(start=resumed[0], beatsPerBar=beatMap.barLengthAt(resumed[0])))
    song.beatMap = BeatMap(tempos=withoutRepeats(tempos, lambda stretch: stretch.beatsPerMinute), beats=beats,
      bars=sorted({stretch.start: stretch for stretch in bars}.values(), key=lambda stretch: stretch.start),
      note=beatMap.note if note is None else note, confirmed=beatMap.confirmed if confirmed is None else confirmed)
    return song
  changed = changeModel(projectFolder, songPath(projectFolder), SongMap, retracked)[1]
  return changed, analysis["tempoCandidates"], accents


def changeSong(projectFolder, **changes):
  """Replaces fields of the song (its sections, its lyrics) under its lock."""
  def changed(song):
    if song is None:
      raise ProjectError(noSong)
    return SongMap.model_validate({**song.model_dump(mode="json"), **changes})
  return changeModel(projectFolder, songPath(projectFolder), SongMap, changed)[1]


def changeBeatMap(projectFolder, **changes):
  """Replaces fields of the song's beat map (its bars) under the song's lock."""
  def changed(song):
    if song is None:
      raise ProjectError(noSong)
    return SongMap.model_validate({**song.model_dump(mode="json"),
      "beatMap": {**requireBeatMap(song).model_dump(mode="json"), **changes}})
  return changeModel(projectFolder, songPath(projectFolder), SongMap, changed)[1]
