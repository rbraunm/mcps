"""The reelwright MCP server: a video editor for Claude. The edit lives as files in the video project's folder."""
import logging
import os

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from videoEdit import songMap, sourceFrames, sourceLibrary
from videoEdit.dailyLog import configureLogging
from videoEdit.exactTime import TimeError, formatTime, parseTime
from videoEdit.mediaTools import MediaError, SettingError, toolsFromEnvironment
from videoEdit.projectFiles import ProjectError, checkedProjectFolder, problemsOf

serverName = "reelwright"

try:
  tools = toolsFromEnvironment(os.environ)
  if not os.environ.get("LOCALAPPDATA"):
    raise SettingError("LOCALAPPDATA is not set, so the log folder cannot be found")
except SettingError as error:
  raise SystemExit(f"the {serverName} MCP server cannot start: {error}") from error
configureLogging(os.path.join(os.environ["LOCALAPPDATA"], serverName, "logs"), serverName)
log = logging.getLogger("reelwrightMcp")

server = MCPServer(name=serverName, instructions=(
  "A video editor for Claude. A video project is a folder, usually a git repository, and every tool takes that "
  "folder as projectFolder; the edit lives in the folder's files, so git is its history and any session can pick it "
  "up. Source clips are only ever read. logSource measures a clip into the source library (sources/<name>.json): "
  "duration, frame rate, size, codecs and audio, with the file's SHA-256, and annotateSource records what Claude "
  "sees in it and which ranges are usable. Claude sees stills, not motion: sourceContactSheet and grabSourceFrame "
  "write pictures into the project's review folder and return their paths for Read; every frame is checked to be "
  "the one asked for, and a clip whose file changed since it was logged is refused. mapSong measures the project's "
  "song into song.json: its beats on a 10 ms grid and where its bars start. A beat tracker follows one pulse of the "
  "music and cannot hear which pulse is the beat or which beat starts the bar, so mapSong returns the candidate "
  "tempos and the accent at each possible bar start; a listener settles them, and mapSong with tempo or setSongBars "
  "records the answer. setSongSections and setSongLyrics record the song's sections and lyric lines. A time is text "
  "holding exact seconds, a decimal or a fraction such as \"12.5\" or \"1001/30000\"; a source's time 0 is its first "
  "frame, and a frame is on screen from its own time until the next frame's."))


def inProject(toolName, projectFolder, action):
  try:
    folder = checkedProjectFolder(projectFolder)
    result = action(folder)
  except ValidationError as error:
    log.warning("%s in %s refused: %s", toolName, projectFolder, problemsOf(error))
    raise ToolError(problemsOf(error)) from error
  except (ProjectError, MediaError, TimeError, OSError) as error:
    log.warning("%s in %s failed: %s", toolName, projectFolder, error)
    raise ToolError(str(error)) from error
  log.info("%s in %s", toolName, folder)
  return result


def optionalTime(text):
  return None if text is None else parseTime(text)


def sourceDetail(name, entry):
  return {"name": name, "kind": entry.kind, **entry.model_dump(mode="json")}


def sourceSummary(name, entry):
  video = entry.measured.video
  summary = {"name": name, "kind": entry.kind, "file": entry.file, "duration": formatTime(entry.duration),
    "hasAudio": entry.measured.audio is not None, "description": entry.description, "tags": entry.tags,
    "usableRanges": entry.model_dump(mode="json")["usableRanges"]}
  if video is not None:
    summary.update(width=video.width, height=video.height, frameRate=formatTime(video.frameRate),
      frameCount=video.frameCount)
  return summary


def songSummary(song):
  return {"file": song.file, "duration": formatTime(song.duration), "tempo": formatTime(song.tempo),
    "beatCount": len(song.beats), "firstBeat": formatTime(song.beats[0]), "lastBeat": formatTime(song.beats[-1]),
    "beatsPerBar": song.beatsPerBar, "firstDownbeat": song.firstDownbeat,
    "firstDownbeatTime": formatTime(song.downbeats[0]), "barCount": len(song.downbeats),
    "sectionCount": len(song.sections), "lyricLineCount": len(song.lyrics)}


@server.tool()
def logSource(projectFolder: str, file: str, name: str, replace: bool = False) -> dict:
  """Measures a media file and writes it into the project's source library as sources/<name>.json; the file itself
  is only read. file: the clip's full path. name: what the edit calls the clip (letters, digits, dots, hyphens,
  underscores). Returns the entry: kind (video, audio or still) and under measured the file's SHA-256 and size, the
  container, and per stream the codec, frame size, pixel format, pixel aspect, rotation, frame rate and whether it is
  constant, frame count, start time and duration (video), or sample rate, channels, start time and duration of the
  decoded sound (audio). A name already logged is refused unless replace is set, which measures the file again and
  keeps the description, tags and usable ranges."""
  return inProject("logSource", projectFolder,
    lambda folder: sourceDetail(name, sourceLibrary.logSource(tools, folder, file, name, replace)))


@server.tool()
def annotateSource(projectFolder: str, name: str, description: str, tags: list[str], usableRanges: list[dict]) -> dict:
  """Records what Claude judged about a logged source, replacing what was recorded before. description: what is in
  the clip, in words a later search would use. tags: short labels. usableRanges: the parts worth cutting from, each
  {"start": time, "end": time, "note": text} in the source's own time and inside the clip."""
  return inProject("annotateSource", projectFolder, lambda folder: sourceDetail(name,
    sourceLibrary.annotateSource(folder, name, description, tags, usableRanges)))


@server.tool()
def listSources(projectFolder: str, search: str = "") -> list[dict]:
  """The source library: every logged clip with its kind, file, duration, frame size, frame rate, frame count,
  description, tags and usable ranges. search: keeps only clips whose name, description or tags contain this text,
  whatever the letter case."""
  def matching(folder):
    wanted = search.lower()
    entries = [(name, sourceLibrary.loadSource(folder, name)) for name in sourceLibrary.loggedNames(folder)]
    return [sourceSummary(name, entry) for name, entry in entries
      if any(wanted in text.lower() for text in (name, entry.description, *entry.tags))]
  return inProject("listSources", projectFolder, matching)


@server.tool()
def grabSourceFrame(projectFolder: str, source: str, time: str | None = None, frame: int | None = None,
    width: int | None = None) -> dict:
  """Writes one frame of a logged source as a PNG in the project's review folder and returns its path, frame number
  and exact time; Read the file to see it. Give exactly one of time (the frame on screen at that time of the source)
  and frame (counted from 0). width: scales the picture to this many pixels wide; left out, it has the clip's display
  size."""
  return inProject("grabSourceFrame", projectFolder, lambda folder: sourceFrames.grabSourceFrame(tools, folder, source,
    optionalTime(time), frame, width))


@server.tool()
def sourceContactSheet(projectFolder: str, source: str, columns: int = 5, rows: int = 4, start: str | None = None,
    end: str | None = None, tileWidth: int = 320) -> dict:
  """Writes a contact sheet of a logged source as a PNG in the project's review folder and returns its path and its
  tiles (row, column, frame number, time); Read the file to see it. The tiles are frames spread evenly over the clip,
  or over start to end when given, reading left to right then down, each labelled with its frame number and its time
  in seconds; a range with fewer frames than tiles shows every frame."""
  return inProject("sourceContactSheet", projectFolder, lambda folder: sourceFrames.sourceContactSheet(tools, folder,
    source, columns, rows, optionalTime(start), optionalTime(end), tileWidth))


@server.tool()
def mapSong(projectFolder: str, file: str, beatsPerBar: int, tempo: str | None = None) -> dict:
  """Measures the project's song and writes song.json: the song's measured facts, its beats (seconds on a 10 ms
  grid) and where bars start. file: the song's full path. beatsPerBar: the beats in a bar, such as 4. tempo: beats
  per minute to track at; left out, the tracker estimates one. A tracker can lock onto double, half or a
  cross-rhythm of the pulse a listener would tap, so the result lists tempoCandidates (the strongest repeat periods
  of the song's onsets) to try, and barPhaseAccents: for each of the first beatsPerBar beats, the mean low-frequency
  accent if bars started there. The strongest is written as firstDownbeat; near-equal accents mean the bar start is
  a guess for a listener to settle with setSongBars. Mapping the same file again replaces the beats and keeps the
  sections and lyrics."""
  def mapped(folder):
    song, tempoCandidates, accents = songMap.mapSong(tools, folder, file, beatsPerBar, optionalTime(tempo))
    return {**songSummary(song), "tempoCandidates": tempoCandidates, "barPhaseAccents": accents}
  return inProject("mapSong", projectFolder, mapped)


@server.tool()
def setSongBars(projectFolder: str, beatsPerBar: int, downbeat: int) -> dict:
  """Records where the song's bars start, as a listener judged it. beatsPerBar: the beats in a bar. downbeat: the
  number of any beat (counted from 0 in song.json's beats) that starts a bar."""
  def changed(folder):
    if beatsPerBar < 1 or downbeat < 0:
      raise ProjectError(f"beatsPerBar is at least 1 and downbeat at least 0, got {beatsPerBar} and {downbeat}")
    return songSummary(songMap.changeSong(folder, beatsPerBar=beatsPerBar, firstDownbeat=downbeat % beatsPerBar))
  return inProject("setSongBars", projectFolder, changed)


@server.tool()
def setSongSections(projectFolder: str, sections: list[dict]) -> dict:
  """Records the song's sections, replacing those recorded before: each {"name": text, "start": time, "end": time}
  in song time, in order, without overlap."""
  return inProject("setSongSections", projectFolder,
    lambda folder: songSummary(songMap.changeSong(folder, sections=sections)))


@server.tool()
def setSongLyrics(projectFolder: str, lyrics: list[dict]) -> dict:
  """Records the song's lyric lines, replacing those recorded before: each {"start": time, "end": time, "text": text}
  in song time, in order, without overlap."""
  return inProject("setSongLyrics", projectFolder, lambda folder: songSummary(songMap.changeSong(folder, lyrics=lyrics)))
