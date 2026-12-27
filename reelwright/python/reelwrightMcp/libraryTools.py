"""The tools beside the six: the project, its library, its song and its history, and what leaves it."""
import os
from concurrent.futures import ThreadPoolExecutor

from editSurface import looks, past
from videoEdit import clipCondition, cutReview, otioExport, projectFiles, songMap, sourceAnalysis, sourceLibrary, sourceMattes, sourceMotion, sourceSync, stageFilm
from videoEdit.exactTime import formatTime, parseTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import AnalysisSettings

filesAtOnce = 4
usualLimits = {"blackLevel": 32, "blackShare": "98", "frozenDifference": "0.1", "minimumFrozenFrames": 3, "spikeRatio": "4", "spikeFloor": "2", "shotChangeScore": "10"}


def optionalTime(text):
  return None if text is None else parseTime(text)


def numbers(given):
  return None if given is None else [parseTime(number) for number in given]


def limitsOf(**given):
  """The limits of an analysis: those stated, and the usual ones for the rest."""
  stated = {**usualLimits, **{name: value for name, value in given.items() if value is not None}}
  return AnalysisSettings(**{name: parseTime(value) if isinstance(value, str) else value for name, value in stated.items()})


def findingsOf(entry, frameTimes):
  """An analysis with the time of every frame it names beside the frame."""
  analysis, time = entry.analysis, lambda frame: formatTime(frameTimes.timeOf(frame))
  runs = lambda found: [{"frames": [run.first, run.last], "start": time(run.first), "end": formatTime(frameTimes.endOf(run.last))} for run in found]
  return {"blackRuns": runs(analysis.blackRuns), "frozenRuns": runs(analysis.frozenRuns),
    "spikes": [{"frame": spike.frame, "time": time(spike.frame), "difference": spike.difference, "surrounding": spike.surrounding, "returns": spike.returns}
      for spike in analysis.spikes], "shotChanges": [{"frame": change.frame, "time": time(change.frame)} for change in analysis.shotChanges],
    "condition": {**analysis.model_dump(mode="json")["condition"], "wouldHelp": clipCondition.wouldHelp(analysis.condition)}}


def songSummary(song):
  beatMap = song.beatMap
  if beatMap is not None:
    beatMap = {**beatMap.standing, "beats": len(beatMap.beats), "firstBeat": beatMap.beats[0], "lastBeat": beatMap.beats[-1],
      "barsCounted": len(beatMap.downbeats), "firstDownbeat": beatMap.downbeats[0] if beatMap.downbeats else None}
  return {"file": song.file.model_dump(), "seconds": song.duration, "beatMap": beatMap, "sections": len(song.sections), "lyricLines": len(song.lyrics)}


def withItsPicture(told, picture):
  return {**told, "file": picture["file"], "shown": [looks.asSeen(picture["file"])[0]]}


def register(tool, answered, inProject, context, tools, roots, projectsHere, withPictures):
  @tool
  def createProject(projectFolder: str) -> dict:
    """Makes a folder a project by writing its marker, reelwright.json; the folder itself is made when only it is missing. Every other
    tool refuses a folder without the marker."""
    return answered("createProject", projectFolder, lambda: {"projectFolder": projectFiles.createProject(projectFolder),
      "next": "logSource for each clip; then edit with createTimeline"})

  @tool
  def machine(root: str | None = None, folder: str | None = None) -> dict:
    """This machine: its media roots, names that stand for folders outside a project so that a project names its clips the same on every
    machine, and the projects worked on here lately, the last first. With root, a name, and folder, a full path, a root is set, for
    every project on this machine. edit: bringFrom brings clips, grades, text styles and timelines over from another project."""
    def told():
      if (root is None) != (folder is None):
        raise ProjectError("a media root is set by its name (root) and its folder together")
      return {"mediaRoots": roots.folders() if root is None else roots.setRoot(root, folder), "projects": projectsHere()}
    return answered("machine", "this machine", told)

  @tool
  def logSource(projectFolder: str, file: str | None = None, name: str | None = None, files: dict[str, str] | None = None, description: str | None = None,
      tags: list[str] | None = None, analyse: bool = False, replace: bool = False, videoStream: int | None = None, audioStream: int | None = None,
      fieldOrder: str | None = None) -> dict:
    """Measures media files into the project's library: clips, stills or sounds; the files are only read. file, its full path inside the
    project or under a media root, with name; or files, {name: path}, several at once side by side. Every frame is decoded once.
    description and tags: what is in it, in words a later search would use (edit: annotateSource writes them later). analyse: also
    look for black, frozen and flickering frames, cuts inside, noise and drift (analyseSource). A file of several video or audio
    streams needs videoStream or audioStream, its number in the file; one wrongly taken for interlaced, fieldOrder "progressive".
    replace: measures a name again, keeping its notes. Refused with the reason: interlaced and high dynamic range video, damaged
    files; of several files the others are logged all the same."""
    def logged(folder, name, file):
      sourceLibrary.logSource(tools, roots, folder, file, name, replace, videoStream, audioStream, fieldOrder)
      noted = {field: value for field, value in (("description", description), ("tags", tags)) if value is not None}
      if noted:
        sourceLibrary.changeSource(folder, name, **noted)
      entry = sourceLibrary.loadSource(folder, name)
      found = {"analysis": findingsOf(*sourceAnalysis.analyseSource(tools, roots, folder, name, limitsOf()))} if analyse and entry.kind == "video" else {}
      video, audio = entry.measured.video, entry.measured.audio
      return {"source": name, "kind": entry.kind, "seconds": entry.duration, **({} if video is None else {"frame": [video.width, video.height],
        "frameRate": video.frameRate, "frames": video.frameCount, **({} if video.constantFrameRate else {"constantFrameRate": False}),
        **({} if video.opaque else {"opaque": False})}), **({} if audio is None else {"sound": {"sampleRate": audio.sampleRate, "channels": audio.channels}}), **found}

    def asOneEdit(folder, name, file):
      return projectFiles.changeProject(folder, lambda edit: logged(folder, name, file), f"log {name}")[0]

    def tried(folder, name, file):
      try:
        return asOneEdit(folder, name, file)
      except (ProjectError, MediaError) as error:
        return {"source": name, "refused": str(error)}

    def every(folder):
      if (files is None) == (file is None) or (file is None) != (name is None):
        raise ProjectError("give file and name, or files, {name: path}")
      if files is None:
        return asOneEdit(folder, name, file)
      with ThreadPoolExecutor(max_workers=filesAtOnce) as pool:
        return {"logged": list(pool.map(lambda pair: tried(folder, *pair), files.items()))}
    return inProject("logSource", projectFolder, every)

  @tool
  def analyseSource(projectFolder: str, source: str, blackLevel: int | None = None, blackShare: str | None = None, frozenDifference: str | None = None,
      minimumFrozenFrames: int | None = None, spikeRatio: str | None = None, spikeFloor: str | None = None, shotChangeScore: str | None = None) -> dict:
    """Measures every frame of a logged clip and keeps what it finds in the library: blackRuns, frozenRuns, spikes (a frame that differs far
    more from the one before than its surroundings do: a flicker or a glitch; returns: the picture is the same again after it), shotChanges,
    and condition: noise, blocks, banding, flicker and drift in levels, with the looks that would help. The limits: a frame is black
    when blackShare percent (98) of its pixels lie under blackLevel (32); frozen when it differs by frozenDifference percent (0.1) or
    less over minimumFrozenFrames (3); a spike at spikeRatio (4) times its surroundings and spikeFloor percent (2); a shot change
    at a score of shotChangeScore (10)."""
    def analysed(folder):
      entry, frameTimes = sourceAnalysis.analyseSource(tools, roots, folder, source, limitsOf(blackLevel=blackLevel, blackShare=blackShare,
        frozenDifference=frozenDifference, minimumFrozenFrames=minimumFrozenFrames, spikeRatio=spikeRatio, spikeFloor=spikeFloor, shotChangeScore=shotChangeScore))
      return {"source": source, "frames": frameTimes.count, **findingsOf(entry, frameTimes)}
    return inProject("analyseSource", projectFolder, analysed)

  @tool
  def trackMotion(projectFolder: str, source: str, motion: str, frame: int | None = None, point: list[str] | None = None, corners: list[list[str]] | None = None,
      size: int | None = None, against: str | None = None, errorLimit: str | None = None, leastConfidence: str | None = None, firstFrame: int | None = None,
      lastFrame: int | None = None, remove: bool = False) -> list:
    """Follows a thing through a logged clip and keeps where it is on every frame as a motion track named motion, for followMotion and
    patchShot. frame: the clip's frame it starts on, with point [x, y], or corners, four of [x, y] round a flat thing, in pixels of the
    clip's picture (pictures: sourceFrame with grid). size: the side of the square about a point, 41, about the size of the thing.
    against: start (errors do not add up; a thing that changes its look is lost) or previous (followed, and errors add up). It ends
    where the error passes errorLimit pixels (1) or the confidence falls under leastConfidence, and says so: it never guesses. Returns
    the track in short with its picture. remove takes a track off."""
    def followed(folder):
      project = context(folder)
      if remove:
        sourceMotion.removeMotion(project, source, motion)
        return {"source": source, "removed": motion}
      if frame is None or (point is None) == (corners is None):
        raise ProjectError("a track starts on frame, from point, [x, y], or corners, four of [x, y]; pictures: motionTrack shows one that is there")
      sourceMotion.trackMotion(project, source, motion, "point" if corners is None else "plane", frame, numbers(point),
        None if corners is None else [numbers(corner) for corner in corners], sourceMotion.usualSquare if size is None and corners is None else size,
        sourceMotion.againstChoices[0] if against is None else against, optionalTime(errorLimit), optionalTime(leastConfidence), firstFrame, lastFrame)
      return withItsPicture({"source": source, **sourceMotion.described(motion, sourceMotion.trackNamed(project, source, motion))},
        sourceMotion.motionPicture(project, source, motion, 8, 240))
    return withPictures(inProject("trackMotion", projectFolder, followed))

  @tool
  def segmentSource(projectFolder: str, source: str, matte: str, frame: int, points: list[list[str]] | None = None, excluded: list[list[str]] | None = None,
      box: list[str] | None = None, firstFrame: int | None = None, lastFrame: int | None = None, model: str = "tiny", replace: bool = False) -> list:
    """Cuts a thing out of a logged clip with a segmentation model (SAM 2.1): named on one frame of the clip by points on it, excluded points
    beside it, or a box [left, top, width, height] in the clip's pixels, it is followed from firstFrame to lastFrame. The result is a grey
    clip, white where the thing is, logged as the source matte; edit: setMask with matteSource makes it a shot's mask. model: tiny, small,
    basePlus or large, from the fastest to the most careful. An optional part: without it the tool says how to install it, and the
    model is fetched once. Returns its share of the picture, where the thing was not found, and a picture."""
    def segmented(folder):
      project = context(folder)
      _, told = sourceMattes.segmentSource(project, source, matte, frame, [numbers(point) for point in points or []], [numbers(point) for point in excluded or []],
        numbers(box), firstFrame, lastFrame, model, replace)
      return withItsPicture(told, sourceMattes.mattePicture(project, source, matte, told["firstFrame"], told["lastFrame"], 8, 240))
    return withPictures(inProject("segmentSource", projectFolder, segmented))

  @tool
  def song(projectFolder: str, file: str | None = None, beatsPerBar: int | None = None, tempo: str | None = None, start: str | None = None, end: str | None = None,
      note: str | None = None, confirmed: bool | None = None, audioStream: int | None = None, replace: bool = False) -> dict:
    """The project's song. file: makes a sound file, or a clip's sound, the song; another one than it has only with replace: true, which
    drops its beat map, sections and lyrics. beatsPerBar: tracks its beats and keeps them as its beat map, at tempo in beats a minute or
    at the one the tracker estimates; with start (and end) only that stretch is tracked again, for a song whose tempo or meter changes.
    A tracker cannot hear which pulse is the beat nor which beat starts a bar: tempoCandidates and barPhaseAccents are what speaks for
    each, and someone who listens settles them (edit: setSongBars). note: whose count it is; confirmed: whether the song's owner agreed.
    With neither file nor beatsPerBar the song is told in short; inspect: song tells it whole."""
    def sung(folder):
      if file is not None:
        songMap.setSong(tools, roots, folder, file, replace, audioStream)
      extra = {}
      if beatsPerBar is not None:
        _, tempos, accents = songMap.mapSong(tools, roots, folder, beatsPerBar, optionalTime(tempo), note or "", bool(confirmed)) if start is None else (
          songMap.trackSongRange(tools, roots, folder, parseTime(start), optionalTime(end), beatsPerBar, optionalTime(tempo), note, confirmed))
        extra = {"tempoCandidates": tempos, "barPhaseAccents": accents}
      return {**songSummary(songMap.loadSong(folder)), **extra}
    return inProject("song", projectFolder, sung)

  @tool
  def measureSourceSync(projectFolder: str, source: str, minimumStrength: str = "0.2", minimumLead: str = "0.05") -> dict:
    """Measures where a clip lies against the song from the clip's own sound, to the sample, and records it, so that takes of it can follow
    the song (placeShot with synced). strength: how alike the two are there, from 0 to 1; runnerUp: the best other place. Under
    minimumStrength, or with a lead under minimumLead, nothing is recorded and both places are told; edit: setSourceSync states one."""
    return inProject("measureSourceSync", projectFolder, lambda folder: {"source": source, **sourceSync.measureSourceSync(tools, roots, folder, source,
      parseTime(minimumStrength), parseTime(minimumLead)).model_dump(mode="json")["sync"]})

  @tool
  def history(projectFolder: str, limit: int = 20, timeline: str | None = None, compare: list[int | str] | None = None, takeBack: list[int] | None = None,
      to: int | str | None = None, only: str | None = None, name: str | None = None, reason: str | None = None) -> dict:
    """The project's edits. With nothing: the last ones with their reasons, those of one timeline with timeline. compare: [from] or [from,
    to], edits by number or named points: what differs. takeBack: [edits]: undoes just these and leaves the later ones standing; where a
    later edit changed the same place it is refused and both are named. to: an edit or point: brings the whole project back to how it was
    then, or only one file, such as timelines/main.json. name: names this state, or the one given by to, as a point. Every taking back is a
    new edit and can be taken back itself."""
    return inProject("history", projectFolder, lambda folder: past.history(folder, limit, timeline, compare, takeBack, to, only, name, reason))

  @tool
  def exportOTIO(projectFolder: str, timeline: str = "main") -> dict:
    """Writes a timeline as an OpenTimelineIO file, renders/<timeline>/<timeline>.otio, for another editor: tracks, cuts with their source
    ranges, takes, dissolves, constant speed, the song and its map as markers. What the format has no place for (masks, colour, looks,
    titles, keyframes, the mix, outputs) is listed under notCarried. It is read back and compared before it is kept; no other editor
    has opened it."""
    return inProject("exportOTIO", projectFolder, lambda folder: otioExport.exportOTIO(context(folder), timeline))

  @tool
  def playFilm(projectFolder: str, stages: str, timeline: str = "main", into: str | None = None, cuesOnly: bool = False, start: str | None = None, end: str | None = None,
      versions: list[str] | None = None, concepts: str | None = None) -> dict:
    """Joins the planned film from its stages, before anything is drawn. stages: the folder inkwright's playStages plays; its films lie in stages/played.
    First cuesOnly: writes stages/cues.json, what is sung in each slot on which frame, by which stages name their moments. Then, played: one film with the song,
    into (a full path .mp4), all of it or from start to end (seconds), with what nobody chooses to look at: strips of the whole a third of a second
    apart, a line of how much moves, for each slot what share stands still, the longest stretch without change and how much of it the eye moves, the
    two weakest, where one flat colour fills the picture. A film with a refused slot is named NOT WHOLE. versions: folders in stages/played with
    other stagings ("" the usual ones), one after another. concepts: a file {"slot": ["picture.png", ...]}, full paths: each slot beside its pictures."""
    def played(folder):
      if cuesOnly:
        return stageFilm.writeCues(folder, context(folder).timeline(timeline), stages)
      if into is None or not os.path.isabs(into) or not into.lower().endswith(".mp4"):
        raise ProjectError(f"into is the full path of a file .mp4, got {into!r:.200}")
      return stageFilm.joined(context(folder), timeline, stages, into, concepts, optionalTime(start), optionalTime(end), tuple(versions or ("",)))
    return inProject("playFilm", projectFolder, played)

  @tool
  def pruneCache(projectFolder: str) -> dict:
    """Removes from the render cache what no timeline, as it stands now, is made of, and what a stopped process left half made. It is made
    again when asked for; nothing that cannot be made again is touched."""
    return inProject("pruneCache", projectFolder, lambda folder: cutReview.pruneCache(context(folder)))
