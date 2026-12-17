"""The song map: the project's song.json, holding the song's measured beats, where its bars start, and the sections
and lyric lines Claude entered. Every time in it is a time in the song."""
import os
from fractions import Fraction
from typing import Self

from pydantic import model_validator

from videoEdit import beatAnalysis, sourceProbe
from videoEdit.exactTime import ExactRatio, ExactTime, formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, readModel, writeModel
from videoEdit.sourceLibrary import storedFile
from videoEdit.sourceProbe import MediaFacts, StrictModel

songFileName = "song.json"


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


class SongMap(StrictModel):
  file: str
  measured: MediaFacts
  tempo: ExactRatio
  beatsPerBar: int
  firstDownbeat: int
  beats: list[ExactTime]
  sections: list[Section]
  lyrics: list[LyricLine]

  @property
  def duration(self):
    return self.measured.audio.duration

  @property
  def downbeats(self):
    return self.beats[self.firstDownbeat::self.beatsPerBar]

  @model_validator(mode="after")
  def partsFitTheSong(self) -> Self:
    if self.measured.audio is None:
      raise ValueError("the song has no audio")
    if self.beatsPerBar < 1:
      raise ValueError(f"beatsPerBar is at least 1, got {self.beatsPerBar}")
    if not 0 <= self.firstDownbeat < self.beatsPerBar:
      raise ValueError(f"firstDownbeat is the number of the first beat that starts a bar, 0 to {self.beatsPerBar - 1}, "
        f"got {self.firstDownbeat}")
    if len(self.beats) < self.beatsPerBar:
      raise ValueError(f"the song has {len(self.beats)} beats, fewer than one bar of {self.beatsPerBar}")
    if self.beats[0] < 0 or self.beats[-1] >= self.duration:
      raise ValueError(f"beats lie inside the song, which runs from 0 to {formatTime(self.duration)}; they run from "
        f"{formatTime(self.beats[0])} to {formatTime(self.beats[-1])}")
    for earlier, later in zip(self.beats, self.beats[1:]):
      if not earlier < later:
        raise ValueError(f"beats must rise; {formatTime(later)} follows {formatTime(earlier)}")
    requireOrderedSpans(self.sections, "section", self.duration)
    requireOrderedSpans(self.lyrics, "lyric line", self.duration)
    return self


def songPath(projectFolder):
  return os.path.join(projectFolder, songFileName)


def loadSong(projectFolder):
  return readModel(songPath(projectFolder), SongMap)


def mapSong(tools, projectFolder, file, beatsPerBar, tempo):
  """Measures the song and writes its map, keeping the sections and lyrics of a map of the same file."""
  if not os.path.isabs(file):
    raise ProjectError(f"the song must be given by its full path, got {file!r}")
  if beatsPerBar < 1:
    raise ProjectError(f"beatsPerBar is at least 1, got {beatsPerBar}")
  if tempo is not None and not beatAnalysis.tempoRange[0] <= tempo <= beatAnalysis.tempoRange[1]:
    raise ProjectError(f"a tempo is {beatAnalysis.tempoRange[0]} to {beatAnalysis.tempoRange[1]} beats per minute, "
      f"got {formatTime(tempo)}")
  path = os.path.normpath(file)
  measured = sourceProbe.measure(tools, path).facts
  if measured.audio is None:
    raise MediaError(f"{path} has no audio")
  previous = loadSong(projectFolder) if os.path.exists(songPath(projectFolder)) else None
  if previous and previous.measured.identity != measured.identity:
    raise ProjectError(f"{songPath(projectFolder)} maps a different file ({previous.file}); a project has one song, "
      "so remove that map before mapping another")
  analysis = beatAnalysis.analyse(tools, path, beatsPerBar, tempo)
  accents = analysis["barPhaseAccents"]
  song = SongMap(file=storedFile(projectFolder, path), measured=measured, tempo=analysis["tempo"],
    beatsPerBar=beatsPerBar, firstDownbeat=accents.index(max(accents)), beats=analysis["beats"],
    sections=previous.sections if previous else [], lyrics=previous.lyrics if previous else [])
  writeModel(songPath(projectFolder), song)
  return song, analysis["tempoCandidates"], accents


def changeSong(projectFolder, **changes):
  song = loadSong(projectFolder)
  changed = SongMap.model_validate({**song.model_dump(mode="json"), **changes})
  writeModel(songPath(projectFolder), changed)
  return changed
