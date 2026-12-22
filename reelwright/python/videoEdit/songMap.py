"""The song map: the project's song.json, holding the song's measured beats, the tempo each stretch of them was
tracked at, where its bars run, and the sections and lyric lines Claude entered. Every time in it is a time in the
song. Tempo and bar length may change along the song: both are lists of stretches, one entry for a plain song."""
import bisect
import os
from fractions import Fraction
from typing import Self

from pydantic import model_validator

from videoEdit import beatAnalysis, sourceProbe
from videoEdit.exactTime import ExactRatio, ExactTime, formatTime
from videoEdit.mediaRoots import MediaReference
from videoEdit.projectFiles import ProjectError, changeModel, readModel
from videoEdit.sourceLibrary import requireAsLogged
from videoEdit.sourceProbe import MediaFacts
from videoEdit.strictModel import StrictModel

songFileName = "song.json"
putBack = "put the mapped file back, or remove song.json and map this one"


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


class SongMap(StrictModel):
  file: MediaReference
  measured: MediaFacts
  tempos: list[TempoStretch]
  beats: list[ExactTime]
  bars: list[BarStretch]
  sections: list[Section]
  lyrics: list[LyricLine]

  @property
  def duration(self):
    return self.measured.audio.duration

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

  @model_validator(mode="after")
  def partsFitTheSong(self) -> Self:
    if self.measured.audio is None:
      raise ValueError("the song has no audio")
    if not self.beats or self.beats[0] < 0 or self.beats[-1] >= self.duration:
      raise ValueError(f"beats lie inside the song, which runs from 0 to {formatTime(self.duration)}; there are "
        f"{len(self.beats)}" + (f", from {formatTime(self.beats[0])} to {formatTime(self.beats[-1])}" if self.beats
        else ""))
    requireRising(self.beats, "beats")
    if not self.tempos or self.tempos[0].start != 0 or self.tempos[-1].start >= self.duration:
      raise ValueError("tempos are the stretches the beats were tracked in: the first starts at 0 and all start "
        "inside the song")
    requireRising([stretch.start for stretch in self.tempos], "tempo stretches")
    requireRising([stretch.start for stretch in self.bars], "bar stretches")
    for stretch in self.bars:
      if stretch.beatsPerBar < 1:
        raise ValueError(f"beatsPerBar is at least 1, got {stretch.beatsPerBar}")
      if stretch.start not in self.beats:
        raise ValueError(f"a bar stretch starts on a beat; there is no beat at {formatTime(stretch.start)}")
    requireOrderedSpans(self.sections, "section", self.duration)
    requireOrderedSpans(self.lyrics, "lyric line", self.duration)
    return self


def songPath(projectFolder):
  return os.path.join(projectFolder, songFileName)


def loadSong(projectFolder):
  return readModel(songPath(projectFolder), SongMap)


def verifiedSong(tools, roots, projectFolder):
  """The song map and the song's path, refused when the file does not hold the content that was mapped."""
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


def requireSameSong(projectFolder, previous, identity):
  if previous is not None and previous.measured.identity.sha256 != identity.sha256:
    raise ProjectError(f"{songPath(projectFolder)} maps a file with other content ({previous.file.root}: "
      f"{previous.file.path}); a project has one song, so remove that map before mapping another")


def mapSong(tools, roots, projectFolder, file, beatsPerBar, tempo, audioStream=None):
  """Measures the song's sound and writes its map, keeping the sections and lyrics of a map of the same content.
  The measuring comes first; the map is then read, decided on and written under its lock."""
  if not os.path.isabs(file):
    raise ProjectError(f"the song must be given by its full path, got {file!r}")
  requireBarLength(beatsPerBar)
  requireTempo(tempo)
  path = os.path.normpath(file)
  reference = roots.referenceFor(projectFolder, path)
  measured = sourceProbe.measure(tools, path, audioStream=audioStream, soundOnly=True)
  requireSameSong(projectFolder, loadSong(projectFolder) if os.path.exists(songPath(projectFolder)) else None,
    measured.identity)
  analysis = beatAnalysis.analyse(tools, path, measured.audio.stream, measured.audio.duration, beatsPerBar, tempo,
    Fraction(0), None)
  accents = analysis["barPhaseAccents"]
  beats = analysis["beats"]

  def mapped(previous):
    requireSameSong(projectFolder, previous, measured.identity)
    return SongMap(file=reference, measured=measured,
      tempos=[TempoStretch(start=Fraction(0), beatsPerMinute=analysis["tempo"])], beats=beats,
      bars=[BarStretch(start=beats[accents.index(max(accents))], beatsPerBar=beatsPerBar)],
      sections=previous.sections if previous else [], lyrics=previous.lyrics if previous else [])
  song = changeModel(projectFolder, songPath(projectFolder), SongMap, mapped)[1]
  return song, analysis["tempoCandidates"], accents


def withoutRepeats(stretches, value):
  """Stretches in order, without one that only repeats the value of the stretch before it."""
  kept = []
  for stretch in sorted(stretches, key=lambda stretch: stretch.start):
    if not kept or value(kept[-1]) != value(stretch):
      kept.append(stretch)
  return kept


def trackSongRange(tools, roots, projectFolder, start, end, beatsPerBar, tempo):
  """Tracks the beats of one stretch of the song again at its own tempo and bar length, leaving every beat and bar
  outside the stretch as it was."""
  requireBarLength(beatsPerBar)
  requireTempo(tempo)
  measuredSong, path = verifiedSong(tools, roots, projectFolder)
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
    """The map as it is when the tracking is done, with the stretch's beats, tempo and bars replaced: what another
    call wrote in the meantime outside the stretch stays."""
    if song is None or song.measured.identity != measuredSong.measured.identity:
      raise ProjectError("the song was mapped again from other content while this stretch was being tracked; "
        "nothing was written")
    beats = [beat for beat in song.beats if beat < start] + tracked + [beat for beat in song.beats if beat >= stretchEnd]
    outside = lambda stretch: not start <= stretch.start < stretchEnd
    tempos = [stretch for stretch in song.tempos if outside(stretch)] + [
      TempoStretch(start=start, beatsPerMinute=analysis["tempo"])]
    bars = [stretch for stretch in song.bars if outside(stretch)] + [
      BarStretch(start=tracked[accents.index(max(accents))], beatsPerBar=beatsPerBar)]
    if stretchEnd < duration:
      # What follows the stretch keeps its own tempo and its own bar lines, restated where it now resumes.
      tempos.append(TempoStretch(start=stretchEnd, beatsPerMinute=song.tempoAt(stretchEnd)))
      resumed = [downbeat for downbeat in song.downbeats if downbeat >= stretchEnd]
      if resumed:
        bars.append(BarStretch(start=resumed[0], beatsPerBar=song.barLengthAt(resumed[0])))
    return SongMap(file=song.file, measured=song.measured,
      tempos=withoutRepeats(tempos, lambda stretch: stretch.beatsPerMinute), beats=beats,
      bars=sorted({stretch.start: stretch for stretch in bars}.values(), key=lambda stretch: stretch.start),
      sections=song.sections, lyrics=song.lyrics)
  changed = changeModel(projectFolder, songPath(projectFolder), SongMap, retracked)[1]
  return changed, analysis["tempoCandidates"], accents


def changeSong(projectFolder, **changes):
  def changed(song):
    if song is None:
      raise ProjectError(f"{songPath(projectFolder)} does not exist")
    return SongMap.model_validate({**song.model_dump(mode="json"), **changes})
  return changeModel(projectFolder, songPath(projectFolder), SongMap, changed)[1]
