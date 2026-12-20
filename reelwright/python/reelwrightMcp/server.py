"""The reelwright MCP server: a video editor for Claude. The edit lives as files in the video project's folder."""
import logging
import os

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from videoEdit import songMap, songPictures, sourceAnalysis, sourceFrames, sourceLibrary
from videoEdit.dailyLog import configureLogging
from videoEdit.exactTime import TimeError, formatTime, parseTime
from videoEdit.mediaRoots import projectRoot, rootsFromEnvironment
from videoEdit.mediaTools import MediaError, SettingError, toolsFromEnvironment
from videoEdit.projectFiles import ProjectError, checkedProjectFolder, problemsOf
from videoEdit.sourceLibrary import AnalysisSettings

serverName = "reelwright"
log = logging.getLogger("reelwrightMcp")
instructions = (
  "A video editor for Claude. A video project is a folder, usually a git repository, and every tool takes that "
  "folder as projectFolder; the edit lives in the folder's files, so git is its history and any session can pick it "
  "up. Source clips are only ever read. A project names a media file by a root and a path under it, never by a "
  f"folder of this machine: the root \"{projectRoot}\" is the project folder, and other roots are names this machine "
  "maps to folders (listMediaRoots, setMediaRoot). logSource measures a clip into the source library "
  "(sources/<name>.json): duration, frame rate, size, codecs, colour tags and audio, with the file's SHA-256, size "
  "and modified time; annotateSource records what Claude sees in it and which ranges are usable; analyseSource "
  "measures every frame for black frames, frozen frames, sudden frame-difference spikes and shot changes. Claude "
  "sees stills, not motion: grabSourceFrame, sourceContactSheet, sourceFrameStrip and compareSourceFrames write "
  "pictures into the project's review folder and return their paths for Read; every frame is checked to be the one "
  "asked for. A clip whose size or modified time differs from its log entry is refused until it is logged again. "
  "mapSong measures the project's song into song.json: its beats on a 10 ms grid and where its bars run. A beat "
  "tracker follows one pulse of the music and cannot hear which pulse is the beat or which beat starts the bar, so "
  "mapSong returns the candidate tempos and the accent at each possible bar start; a listener settles them, and "
  "mapSong or trackSongRange with a tempo, and setSongBars, record the answer. Tempo and bar length may change "
  "along the song. setSongSections and setSongLyrics record the song's sections and lyric lines; songStrip draws "
  "the waveform with beats, bars and sections. A time is text holding exact seconds, a decimal or a fraction such "
  "as \"12.5\" or \"1001/30000\"; a source's time 0 is its first frame, and a frame is on screen from its own time "
  "until the next frame's.")


def optionalTime(text):
  return None if text is None else parseTime(text)


def sourceDetail(name, entry):
  return {"name": name, "kind": entry.kind, **entry.model_dump(mode="json")}


def sourceSummary(name, entry):
  video = entry.measured.video
  summary = {"name": name, "kind": entry.kind, "file": entry.file.model_dump(), "duration": formatTime(entry.duration),
    "hasAudio": entry.measured.audio is not None, "isAnalysed": entry.analysis is not None,
    "description": entry.description, "tags": entry.tags,
    "usableRanges": entry.model_dump(mode="json")["usableRanges"]}
  if video is not None:
    summary.update(width=video.width, height=video.height, frameRate=formatTime(video.frameRate),
      frameCount=video.frameCount)
  return summary


def findings(entry, frameTimes):
  """An analysis with the time of every frame it names beside the frame."""
  analysis = entry.analysis
  time = lambda frame: formatTime(frameTimes.timeOf(frame))
  runs = lambda found: [{"first": run.first, "last": run.last, "frames": run.last - run.first + 1,
    "start": time(run.first), "end": time(run.last)} for run in found]
  return {"settings": analysis.model_dump(mode="json")["settings"], "blackRuns": runs(analysis.blackRuns),
    "frozenRuns": runs(analysis.frozenRuns),
    "spikes": [{"frame": spike.frame, "time": time(spike.frame), "difference": formatTime(spike.difference),
      "surrounding": formatTime(spike.surrounding), "returns": spike.returns} for spike in analysis.spikes],
    "shotChanges": [{"frame": change.frame, "time": time(change.frame), "score": formatTime(change.score)}
      for change in analysis.shotChanges]}


def songSummary(song):
  downbeats = song.downbeats
  return {"file": song.file.model_dump(), "duration": formatTime(song.duration),
    "tempos": song.model_dump(mode="json")["tempos"], "beatCount": len(song.beats),
    "firstBeat": formatTime(song.beats[0]), "lastBeat": formatTime(song.beats[-1]),
    "bars": song.model_dump(mode="json")["bars"], "barCount": len(downbeats),
    "firstDownbeat": formatTime(downbeats[0]) if downbeats else None, "sectionCount": len(song.sections),
    "lyricLineCount": len(song.lyrics)}


def buildServer(environment):
  """The server for a machine's settings; a missing or wrong setting stops it here with the setting named."""
  try:
    tools = toolsFromEnvironment(environment)
    roots = rootsFromEnvironment(environment)
    if not environment.get("LOCALAPPDATA"):
      raise SettingError("LOCALAPPDATA is not set, so the log folder cannot be found")
  except SettingError as error:
    raise SystemExit(f"the {serverName} MCP server cannot start: {error}") from error
  configureLogging(os.path.join(environment["LOCALAPPDATA"], serverName, "logs"), serverName)
  server = MCPServer(name=serverName, instructions=instructions)

  def inProject(toolName, projectFolder, action):
    try:
      folder = checkedProjectFolder(projectFolder)
      result = action(folder)
    except ValidationError as error:
      log.warning("%s in %s refused: %s", toolName, projectFolder, problemsOf(error))
      raise ToolError(problemsOf(error)) from error
    except (ProjectError, MediaError, SettingError, TimeError, OSError) as error:
      log.warning("%s in %s failed: %s", toolName, projectFolder, error)
      raise ToolError(str(error)) from error
    log.info("%s in %s", toolName, folder)
    return result

  def onMachine(toolName, action):
    try:
      result = action()
    except (ProjectError, SettingError, OSError) as error:
      log.warning("%s failed: %s", toolName, error)
      raise ToolError(str(error)) from error
    log.info("%s", toolName)
    return result

  @server.tool()
  def listMediaRoots() -> dict:
    """This machine's media roots: each name and the folder it maps to. A project's files name media by root and
    path, so the same project works on a machine that maps the same names to its own folders."""
    return onMachine("listMediaRoots", lambda: {"file": roots.path, "roots": roots.folders()})

  @server.tool()
  def setMediaRoot(name: str, folder: str) -> dict:
    """Maps a media root's name to a folder on this machine, in the machine's roots file (outside any project).
    name: letters, digits, dots, hyphens, underscores. folder: an existing folder's full path."""
    return onMachine("setMediaRoot", lambda: {"file": roots.path, "roots": roots.setRoot(name, folder)})

  @server.tool()
  def logSource(projectFolder: str, file: str, name: str, replace: bool = False) -> dict:
    """Measures a media file and writes it into the project's source library as sources/<name>.json; the file itself
    is only read. file: the clip's full path, inside the project or under one of this machine's media roots. name:
    what the edit calls the clip (letters, digits, dots, hyphens, underscores). Returns the entry: kind (video, audio
    or still), file (root and path), and under measured the file's SHA-256, size and modified time, the container,
    and per stream the codec, frame size, pixel format, bit depth, colour tags, pixel aspect, rotation, field order,
    frame rate and whether it is constant, frame count, start time and duration (video), or sample rate, channels,
    start time and duration of the decoded sound (audio). Interlaced, more than 8-bit, high dynamic range and
    multi-stream files are refused with what was found. A name already logged is refused unless replace is set,
    which measures the file again, keeps the description, tags and usable ranges, and drops the analysis."""
    return inProject("logSource", projectFolder,
      lambda folder: sourceDetail(name, sourceLibrary.logSource(tools, roots, folder, file, name, replace)))

  @server.tool()
  def annotateSource(projectFolder: str, name: str, description: str, tags: list[str],
      usableRanges: list[dict]) -> dict:
    """Records what Claude judged about a logged source, replacing what was recorded before. description: what is
    in the clip, in words a later search would use. tags: short labels. usableRanges: the parts worth cutting from,
    each {"start": time, "end": time, "note": text} in the source's own time and inside the clip."""
    return inProject("annotateSource", projectFolder, lambda folder: sourceDetail(name,
      sourceLibrary.annotateSource(folder, name, description, tags, usableRanges)))

  @server.tool()
  def listSources(projectFolder: str, search: str = "") -> list[dict]:
    """The source library: every logged clip with its kind, file, duration, frame size, frame rate, frame count,
    whether it is analysed, description, tags and usable ranges. search: keeps only clips whose name, description
    or tags contain this text, whatever the letter case."""
    def matching(folder):
      wanted = search.lower()
      entries = [(name, sourceLibrary.loadSource(folder, name)) for name in sourceLibrary.loggedNames(folder)]
      return [sourceSummary(name, entry) for name, entry in entries
        if any(wanted in text.lower() for text in (name, entry.description, *entry.tags))]
    return inProject("listSources", projectFolder, matching)

  @server.tool()
  def analyseSource(projectFolder: str, source: str, blackLevel: int = 32, blackShare: str = "98",
      frozenDifference: str = "0.1", minimumFrozenFrames: int = 3, spikeRatio: str = "4", spikeFloor: str = "2",
      shotChangeScore: str = "10") -> dict:
    """Measures every frame of a logged clip in one decode, writes the findings into its library entry with the
    limits used, and returns them with each frame's time. ffmpeg measures, per frame, the share of pixels whose
    brightness is below blackLevel (0 to 255; video black is 16) and the difference from the frame before (mean
    absolute difference in brightness, in percent of full scale). blackRuns: runs of frames at least blackShare percent
    black. frozenRuns: runs of at least minimumFrozenFrames frames showing one picture (each differs from the one
    before by frozenDifference or less). shotChanges: frames where the picture changes and stays changed, by
    ffmpeg's scene score of shotChangeScore or more. spikes: other frames whose difference is at least spikeFloor
    and spikeRatio times surrounding, the level nine in ten of the 12 frames either side stay under, which is how
    an isolated flicker or morph glitch shows while footage that steps on every second or third frame does not;
    returns is true when the frames either side of the spike are alike, as with a single odd frame."""
    def analysed(folder):
      settings = AnalysisSettings(blackLevel=blackLevel, blackShare=parseTime(blackShare),
        frozenDifference=parseTime(frozenDifference), minimumFrozenFrames=minimumFrozenFrames,
        spikeRatio=parseTime(spikeRatio), spikeFloor=parseTime(spikeFloor), shotChangeScore=parseTime(shotChangeScore))
      entry, frameTimes = sourceAnalysis.analyseSource(tools, roots, folder, source, settings)
      return {"name": source, "frameCount": frameTimes.count, **findings(entry, frameTimes)}
    return inProject("analyseSource", projectFolder, analysed)

  @server.tool()
  def grabSourceFrame(projectFolder: str, source: str, time: str | None = None, frame: int | None = None,
      width: int | None = None) -> dict:
    """Writes one frame of a logged source as a PNG in the project's review folder and returns its path, frame
    number and exact time; Read the file to see it. Give exactly one of time (the frame on screen at that time of
    the source) and frame (counted from 0). width: scales the picture to this many pixels wide; left out, it has the
    clip's display size."""
    return inProject("grabSourceFrame", projectFolder, lambda folder: sourceFrames.grabSourceFrame(tools, roots, folder,
      source, optionalTime(time), frame, width))

  @server.tool()
  def sourceContactSheet(projectFolder: str, source: str, columns: int = 5, rows: int = 4, start: str | None = None,
      end: str | None = None, tileWidth: int = 320) -> dict:
    """Writes a contact sheet of a logged source as a PNG in the project's review folder and returns its path and
    its tiles (row, column, frame number, time); Read the file to see it. The tiles are frames spread evenly over
    the clip, or over start to end when given, reading left to right then down, each labelled with its frame number
    and its time in seconds; a range with fewer frames than tiles shows every frame. The clip is decoded once from
    the first tile to the last."""
    return inProject("sourceContactSheet", projectFolder, lambda folder: sourceFrames.sourceContactSheet(tools, roots,
      folder, source, columns, rows, optionalTime(start), optionalTime(end), tileWidth))

  @server.tool()
  def sourceFrameStrip(projectFolder: str, source: str, time: str | None = None, frame: int | None = None,
      before: int = 4, after: int = 4, tileWidth: int = 320) -> dict:
    """Writes consecutive frames of a logged source as one row, a PNG in the project's review folder: the frame at
    time or frame (give exactly one) with the frames before and after it, each labelled with its frame number and
    time. This is how to look at a cut point, a spike or a glitch frame by frame. Near either end of the clip the
    strip shows the frames there are."""
    return inProject("sourceFrameStrip", projectFolder, lambda folder: sourceFrames.sourceFrameStrip(tools, roots,
      folder, source, optionalTime(time), frame, before, after, tileWidth))

  @server.tool()
  def compareSourceFrames(projectFolder: str, sources: list[str], time: str | None = None, frame: int | None = None,
      columns: int = 4, tileWidth: int = 480) -> dict:
    """Writes the same moment of several logged sources side by side, a PNG in the project's review folder, for
    comparing takes: from each source the frame on screen at time, or its frame number frame (give exactly one),
    labelled with the source's name, frame number and time. Tiles read left to right, then down, in the order
    given."""
    return inProject("compareSourceFrames", projectFolder, lambda folder: sourceFrames.compareSourceFrames(tools, roots,
      folder, sources, optionalTime(time), frame, columns, tileWidth))

  @server.tool()
  def mapSong(projectFolder: str, file: str, beatsPerBar: int, tempo: str | None = None) -> dict:
    """Measures the project's song and writes song.json: the song's measured facts, its beats (seconds on a 10 ms
    grid), the tempo they were tracked at and where bars run. file: the song's full path. beatsPerBar: the beats in
    a bar, such as 4. tempo: beats per minute to track at; left out, the tracker estimates one. A tracker can lock
    onto double, half or a cross-rhythm of the pulse a listener would tap, so the result lists tempoCandidates (the
    strongest repeat periods of the song's onsets) to try, and barPhaseAccents: for each of the first beatsPerBar
    beats, the mean low-frequency accent if bars started there. Bars are written as starting at the strongest;
    near-equal accents mean the bar start is a guess for a listener to settle with setSongBars. Mapping the same
    file again replaces beats, tempo and bars and keeps the sections and lyrics."""
    def mapped(folder):
      song, tempoCandidates, accents = songMap.mapSong(tools, roots, folder, file, beatsPerBar, optionalTime(tempo))
      return {**songSummary(song), "tempoCandidates": tempoCandidates, "barPhaseAccents": accents}
    return inProject("mapSong", projectFolder, mapped)

  @server.tool()
  def trackSongRange(projectFolder: str, start: str, beatsPerBar: int, tempo: str | None = None,
      end: str | None = None) -> dict:
    """Tracks one stretch of the mapped song again, for a song whose tempo or bar length changes: the beats from
    start to end (the song's end when left out; both on the 10 ms grid) are replaced by beats tracked at tempo
    (estimated when left out), with bars of beatsPerBar from the strongest accent in the stretch. Beats and bars
    outside the stretch stay exactly as they were. The tracker can drop or misplace a beat next to either end of a
    stretch, so start it in the gap before its first beat and look at the result with songStrip. A change of bar
    length alone needs no tracking: setSongBars records it. Returns the tempo candidates and bar accents of the
    stretch."""
    def tracked(folder):
      song, tempoCandidates, accents = songMap.trackSongRange(tools, roots, folder, parseTime(start),
        optionalTime(end), beatsPerBar, optionalTime(tempo))
      return {**songSummary(song), "tempoCandidates": tempoCandidates, "barPhaseAccents": accents}
    return inProject("trackSongRange", projectFolder, tracked)

  @server.tool()
  def setSongBars(projectFolder: str, bars: list[dict]) -> dict:
    """Records where the song's bars run, as a listener judged it, replacing what was recorded before: each
    {"start": time, "beatsPerBar": count} says that from the beat at that time bars have that many beats, until the
    next entry's start. One entry describes a song with one bar length; a bar of another length is one more entry
    at its first beat and another where the usual length resumes. Each start must be the time of a beat in
    song.json."""
    return inProject("setSongBars", projectFolder, lambda folder: songSummary(songMap.changeSong(folder, bars=bars)))

  @server.tool()
  def setSongSections(projectFolder: str, sections: list[dict]) -> dict:
    """Records the song's sections, replacing those recorded before: each {"name": text, "start": time, "end":
    time} in song time, in order, without overlap."""
    return inProject("setSongSections", projectFolder,
      lambda folder: songSummary(songMap.changeSong(folder, sections=sections)))

  @server.tool()
  def setSongLyrics(projectFolder: str, lyrics: list[dict]) -> dict:
    """Records the song's lyric lines, replacing those recorded before: each {"start": time, "end": time, "text":
    text} in song time, in order, without overlap."""
    return inProject("setSongLyrics", projectFolder,
      lambda folder: songSummary(songMap.changeSong(folder, lyrics=lyrics)))

  @server.tool()
  def songStrip(projectFolder: str, start: str | None = None, end: str | None = None, width: int = 1600,
      rows: int = 1) -> dict:
    """Writes the song's waveform from start to end (the whole song when left out) as a PNG in the project's review
    folder, cut into rows of equal time stacked top to bottom. Each row has time labels in seconds and section
    names on top, the waveform, and below it a grey tick at every beat and a taller white tick at every beat that
    starts a bar; a yellow line crosses the row where a section starts. Returns the path and, per row, its stretch
    of time and every marker with its pixel column."""
    return inProject("songStrip", projectFolder, lambda folder: songPictures.songStrip(tools, roots, folder,
      optionalTime(start), optionalTime(end), width, rows))

  return server
