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
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, readModel, writeModel
from videoEdit.sourceLibrary import requireAsLogged
from videoEdit.sourceProbe import MediaFacts
from videoEdit.strictModel import StrictModel

songFileName = "song.json"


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


def verifiedSong(roots, projectFolder):
  """The song map and the song's path, refused when the file is not as it was when mapped."""
  song = loadSong(projectFolder)
  path = roots.resolve(projectFolder, song.file)
  requireAsLogged(path, song.measured.identity, "the song")
  return song, path


def requireTempo(tempo):
  if tempo is not None and not beatAnalysis.tempoRange[0] <= tempo <= beatAnalysis.tempoRange[1]:
    raise ProjectError(f"a tempo is {beatAnalysis.tempoRange[0]} to {beatAnalysis.tempoRange[1]} beats per minute, "
      f"got {formatTime(tempo)}")


def requireBarLength(beatsPerBar):
  if beatsPerBar < 1:
    raise ProjectError(f"beatsPerBar is at least 1, got {beatsPerBar}")


def mapSong(tools, roots, projectFolder, file, beatsPerBar, tempo):
  """Measures the song and writes its map, keeping the sections and lyrics of a map of the same file."""
  if not os.path.isabs(file):
    raise ProjectError(f"the song must be given by its full path, got {file!r}")
  requireBarLength(beatsPerBar)
  requireTempo(tempo)
  path = os.path.normpath(file)
  reference = roots.referenceFor(projectFolder, path)
  measured = sourceProbe.measure(tools, path).facts
  if measured.audio is None:
    raise MediaError(f"{path} has no audio")
  previous = loadSong(projectFolder) if os.path.exists(songPath(projectFolder)) else None
  if previous and previous.measured.identity.sha256 != measured.identity.sha256:
    raise ProjectError(f"{songPath(projectFolder)} maps a file with other content ({previous.file.root}: "
      f"{previous.file.path}); a project has one song, so remove that map before mapping another")
  analysis = beatAnalysis.analyse(tools, path, beatsPerBar, tempo, Fraction(0), None)
  accents = analysis["barPhaseAccents"]
  beats = analysis["beats"]
  song = SongMap(file=reference, measured=measured,
    tempos=[TempoStretch(start=Fraction(0), beatsPerMinute=analysis["tempo"])], beats=beats,
    bars=[BarStretch(start=beats[accents.index(max(accents))], beatsPerBar=beatsPerBar)],
    sections=previous.sections if previous else [], lyrics=previous.lyrics if previous else [])
  writeModel(songPath(projectFolder), song)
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
  song, path = verifiedSong(roots, projectFolder)
  stretchEnd = song.duration if end is None else end
  if not 0 <= start < stretchEnd <= song.duration:
    raise ProjectError(f"the stretch {formatTime(start)} to {formatTime(stretchEnd)} is not inside the song, which "
      f"runs from 0 to {formatTime(song.duration)}")
  analysis = beatAnalysis.analyse(tools, path, beatsPerBar, tempo, start, None if stretchEnd == song.duration else end)
  accents = analysis["barPhaseAccents"]
  tracked = [beat for beat in analysis["beats"] if beat < stretchEnd]
  beats = [beat for beat in song.beats if beat < start] + tracked + [beat for beat in song.beats if beat >= stretchEnd]
  outside = lambda stretch: not start <= stretch.start < stretchEnd
  tempos = [stretch for stretch in song.tempos if outside(stretch)] + [
    TempoStretch(start=start, beatsPerMinute=analysis["tempo"])]
  bars = [stretch for stretch in song.bars if outside(stretch)] + [
    BarStretch(start=tracked[accents.index(max(accents))], beatsPerBar=beatsPerBar)]
  if stretchEnd < song.duration:
    # What follows the stretch keeps its own tempo and its own bar lines, restated where it now resumes.
    tempos.append(TempoStretch(start=stretchEnd, beatsPerMinute=song.tempoAt(stretchEnd)))
    resumed = [downbeat for downbeat in song.downbeats if downbeat >= stretchEnd]
    if resumed:
      bars.append(BarStretch(start=resumed[0], beatsPerBar=song.barLengthAt(resumed[0])))
  changed = SongMap(file=song.file, measured=song.measured,
    tempos=withoutRepeats(tempos, lambda stretch: stretch.beatsPerMinute), beats=beats,
    bars=sorted({stretch.start: stretch for stretch in bars}.values(), key=lambda stretch: stretch.start),
    sections=song.sections, lyrics=song.lyrics)
  writeModel(songPath(projectFolder), changed)
  return changed, analysis["tempoCandidates"], accents


def changeSong(projectFolder, **changes):
  song = loadSong(projectFolder)
  changed = SongMap.model_validate({**song.model_dump(mode="json"), **changes})
  writeModel(songPath(projectFolder), changed)
  return changed
