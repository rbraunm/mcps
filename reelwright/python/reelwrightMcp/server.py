"""The reelwright MCP server: a video editor for Claude. The edit lives as files in the video project's folder."""
import logging
import os
from fractions import Fraction

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from reelwrightMcp import perceptionTools
from videoEdit import (clipCondition, colourDrift, colourGrades, colourReview, cutJoins, cutOutputs, cutReview, lookReview, otioExport, shotColour, shotTitles, songMap, songPictures,
  sourceAnalysis, sourceFrames, sourceLibrary, sourceMattes, sourceMotion, sourceSync, shotStabilizing, stabilizeReview,
  textStyles, timelineChecks, timelineEdits, timelineModel)
from videoEdit import projectFiles
from videoEdit.cutLayers import Layers
from videoEdit.dailyLog import configureLogging
from videoEdit.engine import builtEngine
from videoEdit.exactTime import TimeError, formatTime, parseTime
from videoEdit.mediaCache import MediaCache
from videoEdit.mediaRoots import projectRoot, rootsFromEnvironment
from videoEdit.mediaTools import MediaError, SettingError, machineFolder, toolsFromEnvironment
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError, checkedProjectFolder, problemsOf
from videoEdit.sourceLibrary import AnalysisSettings

serverName = "reelwright"
cacheFileName = "mediaCache.sqlite3"
# A result has to stay readable: a cut of hundreds of shots is listed a stretch at a time.
shotsPerListing = 60
log = logging.getLogger("reelwrightMcp")
instructions = (
  "A video editor for Claude. A video project is a folder, usually a git repository, and every tool takes that "
  "folder as projectFolder; the edit lives in the folder's files, so git is its history and any session can pick it "
  "up. createProject makes a folder a project, and every other tool refuses a folder that is not one, and a "
  "project whose marker states another format than this server's, which is never read or converted. Source clips "
  "are only ever read. A project names a media file by a root and a path under it, never by a "
  f"folder of this machine: the root \"{projectRoot}\" is the project folder, and other roots are names this machine "
  "maps to folders (listMediaRoots, setMediaRoot). logSource measures a clip into the source library "
  "(sources/<name>.json): duration, frame rate, size, codecs, colour tags and audio, with the file's SHA-256 and "
  "size; a file with several video or audio streams needs the one to use named; annotateSource records what Claude "
  "sees in it and which ranges are usable; analyseSource "
  "measures every frame for black frames, frozen frames, sudden frame-difference spikes and shot changes. Claude "
  "sees stills, not motion: grabSourceFrame, sourceContactSheet, sourceFrameStrip and compareSourceFrames write "
  "pictures into the project's review folder and return their paths for Read; every frame is checked to be the one "
  "asked for. A clip is known by its content: a copy, a move or a new modified time changes nothing, and a file "
  "holding other content than was logged is refused with both hashes. "
  "setSong makes a file the project's song (song.json); that is all a cut's sound needs. mapSong then tracks the "
  "song's beats on a 10 ms grid and where its bars run, as its beat map: an optional layer that the beat checks "
  "use when it is there and report as absent when it is not. A beat "
  "tracker follows one pulse of the music and cannot hear which pulse is the beat or which beat starts the bar, so "
  "mapSong returns the candidate tempos and the accent at each possible bar start; a listener settles them, and "
  "mapSong or trackSongRange with a tempo, and setSongBars, record the answer. Tempo and bar length may change "
  "along the song. setSongSections and setSongLyrics record the song's sections and lyric lines; songStrip draws "
  "the waveform with beats, bars and sections. A time is text holding exact seconds, a decimal or a fraction such "
  "as \"12.5\" or \"1001/30000\"; a source's time 0 is its first frame, and a frame is on screen from its own time "
  "until the next frame's. The cut is a timeline (timelines/<name>.json, \"main\" unless named): tracks of shots, "
  "each a slot of whole frames filled from one of its takes, counted in frames of the timeline's rate from frame 0. "
  "Shots keep their number for life. A shot's speed is source seconds per timeline second on each of its frames: "
  "its first frame shows its take's sourceIn, and every later frame the source time of the frame before plus that "
  "frame's speed over the frame rate; the source frame shown is the one on screen then. A speed of 0 holds the "
  "picture (freezeFrame holds a frame of a shot for a number of frames), one below 0 plays backwards (reverseShot), "
  "and keyframes of the value speed are a speed ramp; setInBetweens has the frames that fall between two source "
  "frames generated (blended, or by motion) instead of repeated, which no checksum can prove. readShotTime and "
  "shotTimeStrip show what a shot shows on each frame. setTransition makes a shot come in from the shot before it "
  "on its track by a crossfade, a dip to black or white, a wipe in one of four directions or by a grey pattern, "
  "over a number of frames about the cut, each shot shown beyond its own frames by its source going on or by its "
  "edge frame held, as stated, and with the kind cut takes the transition off; transitionStrip shows every frame "
  "of one with what it mixes by, and "
  "matchCutPicture lays the last frame before a cut over the first after it. A shot may show another timeline of "
  "the project in place of a source (placeShot and addTake with nestedTimeline): a sequence used as a clip, compiled "
  "into the same render from the original clips, opaque and without sound; nestedStrip shows it beside the cut. "
  "createTimeline, addTrack and placeShot build "
  "the cut; trimShot, slipShot, slideShot, moveShot, splitShot, removeShot, shiftShotsAfter and setShotSpeed edit "
  "it, each returning what changed by shot number, and an edit that would leave a take without source frames to "
  "show is refused with the reason and changes nothing; a take that already cannot fill its shot (its clip was "
  "logged again from a shorter file) is named in every edit's brokenTakes and stands in no edit's way, so it can "
  "be repaired. addTake, setActiveTake, markTake and removeTake keep "
  "alternates on a shot: the slot belongs to the shot, so every take fills the same frames and swapping moves "
  "nothing. A synced take follows the song by the offset measureSourceSync measured from the clip's own sound, or "
  "by one setSourceSync states where a measurement cannot tell. "
  "listTimelines and listShots read the cut, checkTimeline measures it (gaps, hidden shots, source ranges, flagged "
  "frames, each cut against the nearest beat and bar, reuse, shot lengths, conform); a long cut is listed, checked "
  "and shown on sheets a stretch at a time, each result giving the nextFirstFrame to go on from. grabCutFrame, cutFrameStrip, "
  "cutPointStrip, cutPointSheet and cutContactSheet are pictures of the cut; previewCut renders a small draft with "
  "shot numbers and timecode burned in for the owner to give notes against, and renderCut the final picture, both "
  "with the song from the timeline's songStart. Tracks are layers from the bottom: where shots of several tracks "
  "cover a frame they are laid on one another over black, each by its blend mode (setBlendMode), its own alpha and "
  "its opacity, in R'G'B' in floating point on the graphics card; blur, glow and the resampling of a moved or scaled "
  "picture work on amounts of light in a new project (setLight); a layer laid on with normal at full opacity whose source is opaque and "
  "covers the frame hides what is below. A logged still fills a shot of any length. Opacity and a shot's transform "
  "(position, scale, rotation, anchor, crop, in pixels of the timeline's frame about the fitted, centred picture) "
  "are keyframed values: a number, or keyframes with hold, linear, eased or Bezier interpolation, on frames counted "
  "from the shot's first frame (a track's on timeline frames); setKeyframe sets a keyframe, or without a frame "
  "the number a value has on every frame, removeKeyframe takes one off, animateFraming writes a push-in or pan, "
  "readValueCurve gives a value on every frame as numbers, "
  "moveTrack reorders the layers. A shot's masks say where its picture shows: setMask gives it a rectangle, an "
  "ellipse, an outline through points or another shot's picture as a matte, with a soft edge (feather), inverted, "
  "combined by add, subtract and intersect, every number a keyframed value (mask1.centreX ...) in pixels of the "
  "frame; patchShot paints something out of a shot by laying a copy of it over the place, taken from beside it or "
  "from another frame, inside a soft shape; maskPicture shows a shot's masks over it. setColour gives a shot, "
  "a track, or an adjustment (a shot placed with adjustment true, which works on the frame as the layers below "
  "it built it, where its masks leave it) exposure, contrast, saturation, warmth, curves and the table of a .cube "
  "file, the four numbers keyframed values; matchColour measures a shot against another, writes the curves that "
  "bring it there and returns how far apart they were before and after, which is how clips that do not agree on "
  "colour are brought together; colourPicture shows a shot without and with its settings beside its neighbours, "
  "with each one's mean and spread. setLook gives a shot, a track or an adjustment a look by its name alone, "
  "with numbers that make it look like itself: blur, sharpen, glow, grain (seeded: a frame has the same grain in "
  "every render), vignette, and chromaKey or lumaKey, which take a colour or a brightness out of a shot's picture "
  "as part of its alpha; every number is a keyframed value (glow.strength, key.tolerance ...); shakeShot writes a "
  "seeded camera shake as ordinary keyframes of a shot's position and rotation; lookPicture shows a shot without "
  "and with its looks, and a key as a matte. setOutput makes a named output of a timeline, a frame of another "
  "size or shape (vertical, square, a smaller or larger size) that shows a window of the timeline's frame, fit "
  "with bars or filled and cropped, with a keyframed centre and zoom for the whole output and, as a shot's reframe, "
  "for single shots, and its own encoding and loudness; renderCut and previewCut take an output's name, and "
  "outputPicture shows a frame of every output beside the timeline's with each window drawn on it. "
  "setTextStyle sets, once for the project, how its text looks (font, colours, outline, shadow, box): every "
  "title and lyric line takes the style named project unless it names another or states something itself. "
  "setTitle places a title, a shot whose picture is text drawn in a font of this "
  "machine or a font file, with outline, shadow and box, at a point of the frame, and is a layer like any other "
  "(opacity, transform, masks, transitions, keyframes of title.size and its other numbers); every character of "
  "its text is drawn as it is. placeLyrics places every lyric line of the song as such a title over its line's "
  "time in one call, replacing those an earlier call placed; titleStrip shows a title across its life. A title's "
  "lines break themselves at its width, and a title is laid out again in the frame of every output of its "
  "timeline, after the output's window is taken out of the picture, by its share of that frame (setTitle with "
  "output gives it a layout of its own there), so no window crops a text and one timeline carries the text of "
  "every version. "
  "grabCutFrame with grid draws labelled lines in pixels of the timeline's frame, to read a place off a picture. "
  "The cut's sound is a mix: the song, the shots of sound tracks (addTrack with kind sound, then placeShot with a "
  "source that has sound), and the own sound of picture shots that have it turned on (setSound), each with a gain "
  "in decibels that is a keyframed value and with fades; setTransition with crossfade crossfades two sound shots; "
  "setMix sets the song's gain, has the song duck under the shots of chosen tracks, and sets a loudness target the "
  "whole mix is brought to by one measured gain; mixPicture shows every track, the song and the mix as waveforms "
  "with levels and loudness, and checkTimeline names clipping and silent shots. A sound starts on the very sample "
  "its shot's first frame starts on. "
  "cutLayerSheet shows a frame's layers one by one beside the result, and "
  "shotMotionStrip follows a shot's transform over its frames. Renders are cached per piece (a stretch over which "
  "the same layers reach the screen) under a hash of everything that decides the pixels, so after an edit only "
  "what it touched is rendered again, and every frame of every layer is checked to be the source frame the "
  "timeline names, by the checksum the frame had when its clip was logged. A shot that is resampled by a "
  "transform is placed to a 256th of a pixel, so slow moves and push-ins do not step, and costs about as much as "
  "one more layer: only the part of its picture that the frame shows is resampled. A source's picture is shown "
  "turned and mirrored as its file says (a phone's display matrix, a JPEG's EXIF orientation), and a source with "
  "transparent pixels over a checkerboard. pruneCache removes from the cache what no timeline uses any more. "
  "trackMotion follows a point or a flat thing through a logged clip and keeps where it lies on each frame as a "
  "motion track of the source, with each frame's error and confidence, ending where it is lost; followMotion "
  "writes a track into a shot as keyframes (its position, a mask's place, a reframe's centre), and patchShot "
  "with motion lays a patch that follows a mark. stabilizeShot steadies a shot's camera with ffmpeg's vidstab as "
  "data on the shot, never a new file, and returns the shot's motion measured before and after with a picture "
  "of the camera's path; with measure it only measures. segmentSource (an optional part, which says how to "
  "install it where it is missing) cuts a thing out of a clip with a segmentation model from points or a box on "
  "one frame and logs the matte as a clip; setMask with matteSource makes such a clip, or a matte from any other "
  "tool, a shot's mask. "
  "exportOTIO writes a timeline as an OpenTimelineIO file for another editor (tracks, cuts with source ranges, "
  "takes, dissolves, constant speed, the song and its map as markers) and says what that format cannot carry.")


def optionalTime(text):
  return None if text is None else parseTime(text)


longestKeyframeList = 8


def shortened(result):
  """A result with every list of more than longestKeyframeList keyframes told as its count, its first and its
  last: a value that follows a motion track has a keyframe a frame, and readValueCurve gives them all."""
  if isinstance(result, dict):
    return {key: shortened(value) for key, value in result.items()}
  if isinstance(result, list):
    if len(result) > longestKeyframeList and all(isinstance(member, dict) and {"frame", "value"} <= set(member)
        for member in result):
      return {"keyframes": len(result), "first": result[0], "last": result[-1]}
    return [shortened(member) for member in result]
  return result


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
  # A run's end is the time its last frame leaves the screen, as every other end in a project is: the first time
  # that is no longer inside it.
  runs = lambda found: [{"first": run.first, "last": run.last, "frames": run.last - run.first + 1,
    "start": time(run.first), "end": formatTime(frameTimes.endOf(run.last))} for run in found]
  return {"settings": analysis.model_dump(mode="json")["settings"], "blackRuns": runs(analysis.blackRuns),
    "frozenRuns": runs(analysis.frozenRuns),
    "spikes": [{"frame": spike.frame, "time": time(spike.frame), "difference": formatTime(spike.difference),
      "surrounding": formatTime(spike.surrounding), "returns": spike.returns} for spike in analysis.spikes],
    "shotChanges": [{"frame": change.frame, "time": time(change.frame), "score": formatTime(change.score)}
      for change in analysis.shotChanges],
    "condition": {**analysis.model_dump(mode="json")["condition"], "wouldHelp": clipCondition.wouldHelp(analysis.condition)}}


def songSummary(song):
  """A song in short: its file and length, and its beat map in short, or null where it has none."""
  beatMap = song.beatMap
  if beatMap is not None:
    downbeats = beatMap.downbeats
    beatMap = {**beatMap.standing, "beatCount": len(beatMap.beats), "firstBeat": formatTime(beatMap.beats[0]),
      "lastBeat": formatTime(beatMap.beats[-1]), "barCount": len(downbeats),
      "firstDownbeat": formatTime(downbeats[0]) if downbeats else None}
  return {"file": song.file.model_dump(), "duration": formatTime(song.duration),
    "audioStream": song.measured.audio.stream, "beatMap": beatMap, "sectionCount": len(song.sections),
    "lyricLineCount": len(song.lyrics)}


def buildServer(environment):
  """The server for a machine's settings; a missing or wrong setting stops it here with the setting named."""
  try:
    roots = rootsFromEnvironment(environment)
    ownFolder = machineFolder(environment)
    tools = toolsFromEnvironment(environment, MediaCache(os.path.join(ownFolder, cacheFileName)))
    builtEngine()
  except (SettingError, MediaError) as error:
    raise SystemExit(f"the {serverName} MCP server cannot start: {error}") from error
  configureLogging(os.path.join(ownFolder, "logs"), serverName)
  server = MCPServer(name=serverName, instructions=instructions + perceptionTools.instructions)

  def inFolder(toolName, projectFolder, action):
    try:
      result = action()
    except ValidationError as error:
      log.warning("%s in %s refused: %s", toolName, projectFolder, problemsOf(error))
      raise ToolError(problemsOf(error)) from error
    except (ProjectError, MediaError, SettingError, TimeError, OSError) as error:
      log.warning("%s in %s failed: %s", toolName, projectFolder, error)
      raise ToolError(str(error)) from error
    log.info("%s in %s", toolName, projectFolder)
    return result

  def inProject(toolName, projectFolder, action):
    return inFolder(toolName, projectFolder, lambda: action(checkedProjectFolder(projectFolder)))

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
  def createProject(projectFolder: str) -> dict:
    """Makes a folder a reelwright project by writing its marker file, reelwright.json. projectFolder: the folder's
    full path; it is made when only it is missing and the folder that holds it exists. Every other tool refuses a
    folder without the marker, so a mistyped path never starts a second project. Its light is linear (setLight)."""
    return inFolder("createProject", projectFolder, lambda: {"projectFolder": projectFiles.createProject(projectFolder),
      "marker": projectFiles.markerFileName})

  @server.tool()
  def logSource(projectFolder: str, file: str, name: str, replace: bool = False, videoStream: int | None = None,
      audioStream: int | None = None, fieldOrder: str | None = None) -> dict:
    """Measures a media file and writes it into the project's source library as sources/<name>.json; the file itself
    is only read. file: the clip's full path, inside the project or under one of this machine's media roots. name:
    what the edit calls the clip (letters, digits, dots, hyphens, underscores). Every frame is decoded once, so
    logging takes as long as decoding the clip. Returns the entry: kind (video, audio or still), file (root and
    path), and under measured the file's SHA-256 and size, the container, and per stream its number in the file, the
    codec, frame size, pixel format, bit depth, colour tags, pixel aspect, rotation and mirrored (the quarter turns
    counter-clockwise and the mirroring left to right by which the file says its picture is shown: a phone's display
    matrix, a JPEG's EXIF orientation; every picture and render shows it so), opaque (whether every pixel of every
    frame is opaque, as its pixels are and not as its format could be), field order, frame rate and whether it is
    constant, frame count, start time and duration (video), or sample rate, channels, start time and duration of the
    decoded sound (audio). The frames counted are those a decode puts out. A file with more than one video or audio
    stream is refused with its streams listed until videoStream or audioStream names, by its number in the file, the
    one this source uses. A clip is taken as interlaced when its file says so or, whatever the file says or leaves
    out, when more of its frames hold two fields of different moments than one; fieldOrder progressive states that
    a look at its frames shows none. Interlaced, more than 8-bit and high dynamic range video, a CMYK JPEG or TIFF, a TIFF of
    several pages and a file ffmpeg reports errors in are refused with what was found. An animated GIF, PNG or WebP
    is a clip of its frames at their own times. A name already logged is refused unless replace is set, which
    measures the file again, keeps the description, tags and usable ranges, and drops the analysis."""
    return inProject("logSource", projectFolder, lambda folder: sourceDetail(name,
      sourceLibrary.logSource(tools, roots, folder, file, name, replace, videoStream, audioStream, fieldOrder)))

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
    limits used, and returns them with each frame's time; a run's start is the time of its first frame and its end
    the time its last frame leaves the screen, so a range from a run's end starts on the first frame after it.
    ffmpeg measures, per frame, the share of pixels whose brightness is below blackLevel (0 to 255; video black is
    16, at whatever range the clip is stored) and the difference from the frame before (mean absolute difference in
    brightness, in percent of full scale). A clip of one frame is refused. blackRuns: runs of frames at least blackShare percent
    black. frozenRuns: runs of at least minimumFrozenFrames frames showing one picture (each differs from the one
    before by frozenDifference or less). shotChanges: frames where the picture changes and stays changed, by
    ffmpeg's scene score of shotChangeScore or more. spikes: other frames whose difference is at least spikeFloor
    and spikeRatio times surrounding, the level nine in ten of the 12 frames either side stay under, which is how
    an isolated flicker or morph glitch shows while footage that steps on every second or third frame does not;
    returns is true when the frames either side of the spike are alike, as with a single odd frame. condition: the
    state the clip is in, and under wouldHelp the looks of setLook that would clean it: noise (its standard deviation
    in levels, in the flat parts; from 1.5 on denoise helps), blocks (how many times other steps the step across
    the edges of a compressed clip's blocks is; from 3 deblock), banding (the percent of slow gradients that
    rise in steps of two levels or more; from 25 deband) and flicker (how much the whole picture's brightness
    pulses from frame to frame, in percent; from 0.6 deflicker)."""
    def analysed(folder):
      settings = AnalysisSettings(blackLevel=blackLevel, blackShare=parseTime(blackShare),
        frozenDifference=parseTime(frozenDifference), minimumFrozenFrames=minimumFrozenFrames,
        spikeRatio=parseTime(spikeRatio), spikeFloor=parseTime(spikeFloor), shotChangeScore=parseTime(shotChangeScore))
      entry, frameTimes = sourceAnalysis.analyseSource(tools, roots, folder, source, settings)
      return {"name": source, "frameCount": frameTimes.count, **findings(entry, frameTimes)}
    return inProject("analyseSource", projectFolder, analysed)

  @server.tool()
  def trackMotion(projectFolder: str, source: str, motion: str | None = None, frame: int | None = None,
      point: list[str] | None = None, corners: list[list[str]] | None = None, size: int | None = None,
      against: str | None = None, errorLimit: str | None = None, leastConfidence: str | None = None,
      firstFrame: int | None = None, lastFrame: int | None = None, remove: bool = False, tiles: int = 8,
      tileWidth: int = 240) -> dict:
    """Follows a thing through a logged clip and keeps where it lies on each frame as a motion track of the source,
    named motion; followMotion then writes it into any shot that shows the clip as ordinary keyframes, and
    patchShot takes one for a patch that follows a mark. frame: the frame of the clip the track starts on, with
    point, [x, y], for a point track, or corners, four of [x, y] going round a flat thing, for a plane track, in
    pixels of the source's picture from its top left corner (grabSourceFrame with grid shows them). size: the
    side, odd, of the square about a point that is followed, 41 when left out; give the size of the thing or
    less, since a square that holds the thing and its background follows neither. From the start frame the clip
    is followed forwards to lastFrame and backwards to firstFrame, the clip's ends when left out. against: start
    (taken when left out: each frame is matched against the start frame's own pixels: errors do not add up, and a
    thing that changes its look is lost) or previous (each frame against the one before: a thing that changes is followed, and
    errors add up). Every frame has an error in pixels (a point's: how far the match comes back from where it
    started when followed back; a plane's: how far its features lie from the homography fitted to them) and a
    confidence from 0 to 1 (a point's: how alike its square is to the start frame's; a plane's: the share of its
    features that agree). The track ends on the first frame whose error is above errorLimit (1 pixel when left
    out) or whose confidence is under leastConfidence (0.6 for a point, 0.5 for a plane), and says so as
    lostBefore or lostAfter with the frame and the reason: it is never carried on by guessing. The frames are
    decoded as every picture of a source is, each proven by the checksum it was logged with. Returns the track in
    short and a picture: frames spread over the track, each whole with the point or the plane's outline drawn on
    it, and under each the place close up, labelled with error and confidence; a frame on which the track was
    lost is the last tile, in red. With motion and no frame, the picture of the track as it is kept; with remove,
    the track is taken off, and nothing else is taken; with a source alone, its tracks in short, and nothing else
    is taken."""
    def followed(folder):
      project = context(folder)
      measuring = [name for name, given in (("frame", frame), ("point", point), ("corners", corners), ("size", size),
        ("against", against), ("errorLimit", errorLimit), ("leastConfidence", leastConfidence), ("firstFrame", firstFrame),
        ("lastFrame", lastFrame)) if given is not None]
      sourceMotion.requirePicture(tiles, tileWidth)
      if motion is None:
        if measuring or remove:
          raise ProjectError("name the motion track: motion; a source alone tells its tracks and takes nothing else, "
            f"got {[*measuring, *['remove'] * remove]}")
        return {"source": source, "motions": [sourceMotion.described(name, track)
          for name, track in sorted(sourceMotion.tracksOf(project, source).items())]}
      if remove:
        if measuring:
          raise ProjectError(f"remove takes the motion track off and goes with nothing else, got {measuring}")
        sourceMotion.removeMotion(project, source, motion)
        return {"source": source, "removed": motion}
      if frame is not None:
        if (point is None) == (corners is None) or (corners is not None and size is not None):
          raise ProjectError("a track starts from point, [x, y], with the size of the square about it, or from "
            "corners, four of [x, y], which take no size")
        sourceMotion.trackMotion(project, source, motion, "point" if corners is None else "plane", frame, numbers(point),
          None if corners is None else [numbers(corner) for corner in corners],
          sourceMotion.usualSquare if size is None and corners is None else size,
          sourceMotion.againstChoices[0] if against is None else against, optionalTime(errorLimit),
          optionalTime(leastConfidence), firstFrame, lastFrame)
      elif measuring:
        raise ProjectError("a track is measured from frame, the frame of the clip it starts on; without it the track "
          f"as it is kept is shown, and nothing else is taken, got {measuring}")
      return {"source": source, **sourceMotion.described(motion, sourceMotion.trackNamed(project, source, motion)),
        "picture": sourceMotion.motionPicture(project, source, motion, tiles, tileWidth)}
    return inProject("trackMotion", projectFolder, followed)

  @server.tool()
  def segmentSource(projectFolder: str, source: str, matte: str, frame: int | None = None,
      points: list[list[str]] | None = None, excluded: list[list[str]] | None = None, box: list[str] | None = None,
      firstFrame: int | None = None, lastFrame: int | None = None, model: str = "tiny", replace: bool = False,
      tiles: int = 8, tileWidth: int = 240) -> dict:
    """Cuts a thing out of a logged clip with a segmentation model (SAM 2.1): the thing is named on one frame, the
    model follows it through the clip, and the result is a matte, a grey clip that is white where the thing is,
    written into the project's mattes folder and logged as the source named matte; setMask with matteSource then
    makes it a shot's mask in one call. frame: the frame of the clip the thing is named on, by points on it (each
    [x, y]), points beside it that are not it (excluded), and, or, a box round it ([left, top, width, height]),
    in pixels of the source's picture (grabSourceFrame with grid shows them); one point in the middle of a thing
    with clear edges is often enough, a box helps where the thing has parts, an excluded point takes away what
    came along. firstFrame, lastFrame: the frames of the clip it is followed over, the whole clip when left out;
    the matte has every frame of the clip and is black outside them. model: tiny (taken), small, basePlus or
    large, from the fastest to the most careful. replace: makes a matte again under the name it has. The frames
    the model sees are proven by the checksums the clip was logged with; the matte is white inside the model's
    line and black outside with an edge one pixel wide, is known by its content from then on like any clip, and
    its description states the clip, the model and the prompts it was made from. This part is optional: without
    PyTorch, torchvision and transformers installed the tool stops with the line that installs them, and the
    model's weights are fetched once into this machine's models folder. Returns the matte's share of the picture
    (on the prompt's frame, least and most), the frames on which the thing was not found, the device the model ran
    on, and a picture: frames spread over the stretch, each with the matte's line drawn on it, and under each what
    the matte keeps of it over a checkerboard. Without frame nothing is segmented: the picture is of the logged
    clip named matte over the source, which is how a matte made by any other tool (a grey clip with the source's
    frames one for one, logged with logSource) is looked at before setMask takes it."""
    def segmented(folder):
      project = context(folder)
      sourceMattes.requirePicture(tiles, tileWidth)
      if frame is None:
        if any(given is not None for given in (points, excluded, box)) or replace or model != "tiny":
          raise ProjectError("a thing is named on frame, the frame of the clip the prompts are on; without it the "
            "matte as it is logged is shown, and only firstFrame and lastFrame are taken")
        return {"source": source, "matte": matte, "picture": sourceMattes.mattePicture(project, source, matte, firstFrame,
          lastFrame, tiles, tileWidth)}
      _, told = sourceMattes.segmentSource(project, source, matte, frame, [numbers(point) for point in points or []],
        [numbers(point) for point in excluded or []], numbers(box), firstFrame, lastFrame, model, replace)
      return {**told, "picture": sourceMattes.mattePicture(project, source, matte, told["firstFrame"], told["lastFrame"],
        tiles, tileWidth)}
    return inProject("segmentSource", projectFolder, segmented)

  @server.tool()
  def grabSourceFrame(projectFolder: str, source: str, time: str | None = None, frame: int | None = None,
      width: int | None = None, grid: int | None = None) -> dict:
    """Writes one frame of a logged source as a PNG in the project's review folder and returns its path, frame
    number and exact time; Read the file to see it. A source with transparent pixels is shown over a grey
    checkerboard and named under overCheckerboard, as in every picture of sources. Give exactly one of time (the
    frame on screen at that time of the source) and frame (counted from 0). width: scales the picture to this many
    pixels wide; left out, it has the clip's display size. grid: draws a line every so many pixels of the source's
    picture, across and down, each labelled with its coordinate (x from the left, y from the top), so that a place
    can be read off the picture as numbers; the lines lie at least 32 pixels of the picture apart."""
    return inProject("grabSourceFrame", projectFolder, lambda folder: sourceFrames.grabSourceFrame(tools, roots, folder,
      source, optionalTime(time), frame, width, grid))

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
  def setSong(projectFolder: str, file: str, replace: bool = False, audioStream: int | None = None) -> dict:
    """Makes a file the project's song and writes song.json with its measured facts. That is all the sound of a
    cut needs: a render lays the song under the cut from the timeline's songStart, whether or not its beats are
    mapped. file: the song's full path; of a file with a picture only the sound is used. audioStream: the number
    in the file of the stream that is the song, needed when the file has more than one. Song time counts from the
    first sample of the sound. Setting the same sound again, from wherever its file now lies, keeps the beat map,
    sections and lyrics. Another sound is refused unless replace is set; it then starts without them, and every
    sync offset measured against the old song has to be measured again."""
    return inProject("setSong", projectFolder, lambda folder: songSummary(songMap.setSong(tools, roots, folder, file,
      replace, audioStream)))

  @server.tool()
  def mapSong(projectFolder: str, beatsPerBar: int, tempo: str | None = None, note: str = "",
      confirmed: bool = False) -> dict:
    """Tracks the beats of the project's song and writes them into song.json as its beat map: the beats (seconds on
    a 10 ms grid), the tempo they were tracked at and where bars run. The beat map is a layer on top of the song:
    checkTimeline measures cuts against it and songStrip draws it when it is there, and both say so when it is
    not. beatsPerBar: the beats in a bar, such as 4. tempo: beats per minute to track at; left out, the tracker
    estimates one. A tracker can lock onto double, half or a cross-rhythm of the pulse a listener would tap, so
    the result lists tempoCandidates (the strongest repeat periods of the song's onsets) to try, and
    barPhaseAccents: for each of the first beatsPerBar beats, the mean low-frequency accent if bars started there.
    Bars are written as starting at the strongest; near-equal accents mean the bar start is a guess for a listener
    to settle with setSongBars. A song whose beats the tracker cannot follow is refused with how many it found,
    and stays the song. note: whose count the tempo and bars are, or how they were settled, as "counted by ear by
    the editor"; confirmed: whether the one whose song it is has confirmed them (a tracker's own reading is not).
    Both are kept in the beat map and told wherever beats are read: by every song tool's result, by checkTimeline
    beside its cuts and by songStrip in its picture, so a cut is never held to a beat without it being known whose
    beat that is. Mapping again replaces beats, tempo, bars, note and confirmed and keeps the sections and
    lyrics."""
    def mapped(folder):
      song, tempoCandidates, accents = songMap.mapSong(tools, roots, folder, beatsPerBar, optionalTime(tempo), note,
        confirmed)
      return {**songSummary(song), "tempoCandidates": tempoCandidates, "barPhaseAccents": accents}
    return inProject("mapSong", projectFolder, mapped)

  @server.tool()
  def trackSongRange(projectFolder: str, start: str, beatsPerBar: int, tempo: str | None = None,
      end: str | None = None, note: str | None = None, confirmed: bool | None = None) -> dict:
    """Tracks one stretch of the song's beat map again, for a song whose tempo or bar length changes: the beats from
    start to end (the song's end when left out; both on the 10 ms grid) are replaced by beats tracked at tempo
    (estimated from the stretch when left out), with bars of beatsPerBar from the strongest accent in the stretch.
    Beats and bars outside the stretch stay exactly as they were. The stretch is tracked together with three seconds
    of the song either side of it, so the beats at its ends are placed as surely as those inside. A change of bar
    length alone needs no tracking: setSongBars records it. note, confirmed: the beat map's, as for mapSong; left
    out, each stays as it was. Returns the tempo candidates and bar accents of the stretch."""
    def tracked(folder):
      song, tempoCandidates, accents = songMap.trackSongRange(tools, roots, folder, parseTime(start),
        optionalTime(end), beatsPerBar, optionalTime(tempo), note, confirmed)
      return {**songSummary(song), "tempoCandidates": tempoCandidates, "barPhaseAccents": accents}
    return inProject("trackSongRange", projectFolder, tracked)

  @server.tool()
  def setSongBars(projectFolder: str, bars: list[dict] | None = None, note: str | None = None,
      confirmed: bool | None = None) -> dict:
    """Records a listener's judgement of the song's beat map; what is left out stays as it was. bars: where the
    song's bars run, replacing what was recorded before: each {"start": time, "beatsPerBar": count} says that
    from the beat at that time bars have that many beats, until the next entry's start. One entry describes a song
    with one bar length; a bar of another length is one more entry at its first beat and another where the usual
    length resumes. Each start must be the time of a beat of the song's beat map, which mapSong tracks. note:
    whose count the tempo and bars are, or how they were settled; confirmed: whether the one whose song it is has
    confirmed them (as for mapSong): this is how a confirmation is recorded without tracking again."""
    def judged(folder):
      changes = {name: value for name, value in (("bars", bars), ("note", note), ("confirmed", confirmed))
        if value is not None}
      if not changes:
        raise ProjectError("setSongBars takes at least one of bars, note and confirmed")
      return songSummary(songMap.changeBeatMap(folder, **changes))
    return inProject("setSongBars", projectFolder, judged)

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
    starts a bar; a yellow line crosses the row where a section starts. A song without a beat map is drawn without
    ticks, and beatMap is null; with one, beatMap holds its tempos, bars, note and confirmed, and a line
    under the last row says the same: the tempo and bar length there, whose count they are and whether confirmed. Returns the path and, per row, its stretch of time and every marker with its
    pixel column."""
    return inProject("songStrip", projectFolder, lambda folder: songPictures.songStrip(tools, roots, folder,
      optionalTime(start), optionalTime(end), width, rows))

  def context(folder):
    return ProjectContext(tools, roots, folder)

  def edited(toolName, projectFolder, timeline, operation, named=None):
    """Applies an editing operation to a timeline file and returns what it changed, by shot number, and the takes
    of the shots it touched that cannot fill their shot, which were so before it. named(timeline before the edit)
    gives what else the result states."""
    def inFolder(folder):
      project = context(folder)
      before, after = project.editTimeline(timeline, operation)
      difference = timelineEdits.changesBetween(before, after)
      broken = project.brokenTakes(after, timelineEdits.touchedShots(before, after, difference))
      return {"timeline": timeline, "frames": after.length, **({} if named is None else named(before)),
        **difference, "brokenTakes": [{"shot": shot, "take": take,
          "isActive": after.located(shot)[1].active == take, "problem": problem}
          for (shot, take), problem in broken.items()]}
    return inProject(toolName, projectFolder, inFolder)

  def startFrame(cut, start, atSongTime):
    """A frame given as a number, or as the frame that starts nearest a time of the song, the later of two equally
    near."""
    if (start is None) == (atSongTime is None):
      raise ProjectError("give exactly one of start and atSongTime")
    if start is not None:
      return start
    place = parseTime(atSongTime) * cut.frameRate + Fraction(1, 2)
    return cut.songStart + place.numerator // place.denominator

  def takeFrom(name, source, sourceIn, synced, nestedTimeline, adjustment=False, colour=None):
    if adjustment or colour is not None:
      if source is not None or nestedTimeline is not None or sourceIn is not None or synced or (adjustment and colour):
        raise ProjectError("an adjustment has no picture of its own and a colour none but itself: each goes without "
          "source, nestedTimeline, sourceIn and synced, and without the other")
      return timelineEdits.newTake(name, None, Fraction(0), False, None, colour)
    if source is None and nestedTimeline is None:
      raise ProjectError("a shot shows a logged source (source), another timeline (nestedTimeline) or a colour "
        "(colour), or is an adjustment: give one")
    return timelineEdits.newTake(name, source, optionalTime(sourceIn), synced, nestedTimeline)

  def placedSpeed(cut, length, sourceIn, speed, sourceOut):
    """A new shot's speed: as given, 1 when nothing is given, or the speed that shows the source from sourceIn up
    to sourceOut over the shot's frames."""
    if sourceOut is None:
      return parseTime("1" if speed is None else speed)
    if speed is not None or sourceIn is None:
      raise ProjectError("sourceOut stands in for speed and goes with a sourceIn; a synced take plays at speed 1")
    return timelineEdits.fittedSpeed(cut, length, parseTime(sourceIn), parseTime(sourceOut))

  def wholeLength(folder, cut, track, source, sourceIn, speed):
    """The frames of a new shot that is given no length: as many as its source has from sourceIn to its end. On a
    picture track those are the frames that each have a frame of the clip to show at the shot's speed; on a sound
    track, the whole frames the source's sound fills."""
    if source is None:
      raise ProjectError("a shot shows a logged source (source), another timeline (nestedTimeline) or a colour "
        "(colour), or is an adjustment: give one")
    entry, start = sourceLibrary.loadSource(folder, source), parseTime(sourceIn)
    if cut.isSoundTrack(cut.track(track)):
      if entry.measured.audio is None:
        raise ProjectError(f"{source} has no sound to fill a shot of a sound track with")
      left = context(folder).soundStart(source) + entry.measured.audio.duration - start
      frames = int(left * cut.frameRate // 1)
    else:
      pace = parseTime("1" if speed is None else speed)
      if entry.kind != "video" or pace <= 0:
        raise ProjectError(f"{source} is a {entry.kind} played at the speed {formatTime(pace)}: only a clip that plays "
          "forwards has an end to run to, so this shot needs its length in frames")
      frames = -int(-(entry.duration - start) * cut.frameRate / pace // 1)
    if frames < 1:
      raise ProjectError(f"nothing of {source} lies from {formatTime(start)} on to fill a frame with; it runs for "
        f"{formatTime(entry.duration)}")
    return frames

  def shownBy(project, cut, entry):
    """What a shot's active take shows: the source time on its first frame and its first and last source frame, or
    why it cannot show."""
    if entry.shot in cut.soundShots:
      try:
        return {"sound": True, "sourceIn": formatTime(project.requireFits(cut, entry, entry.activeTake))}
      except (ProjectError, MediaError) as error:
        return {"sound": True, "problem": str(error)}
    if entry.isAdjustment:
      return {"adjustment": True}
    if entry.activeTake.isFill:
      return {"colour": entry.activeTake.fill}
    if entry.title is not None:
      try:
        project.requireFits(cut, entry, entry.activeTake)
      except (ProjectError, MediaError) as error:
        return {"title": True, "problem": str(error)}
      return {"title": True}
    try:
      sourceIn, first, last = timelineChecks.shownBy(project, cut, entry, entry.activeTake)
      return {"sourceIn": formatTime(sourceIn), "sourceFrames": [first, last]}
    except (ProjectError, MediaError) as error:
      return {"problem": str(error)}

  @server.tool()
  def createTimeline(projectFolder: str, frameRate: str, width: int, height: int, songStart: int = 0,
      timeline: str = "main") -> dict:
    """Creates an empty timeline, timelines/<timeline>.json. frameRate: frames per second, exact, such as "24" or
    "30000/1001", from 1 to 240. width, height: the frame, in even pixels from 64 to 8192 and no larger than 8192
    by 4320 either way up. songStart: the timeline frame on which the song's first sample plays (negative when the
    cut starts inside the song)."""
    def created(folder):
      timelineModel.createTimeline(folder, timeline, parseTime(frameRate), width, height, songStart)
      return {"timeline": timeline, "file": timelineModel.timelinePath(folder, timeline)}
    return inProject("createTimeline", projectFolder, created)

  @server.tool()
  def copyTimeline(projectFolder: str, timeline: str, copy: str) -> dict:
    """Writes a timeline again under another name, with its shots and their numbers, for trying another cut beside
    it. Renders of shots the two share come from the same cache."""
    def copied(folder):
      timelineModel.copyTimeline(folder, timeline, copy)
      return {"timeline": copy, "file": timelineModel.timelinePath(folder, copy)}
    return inProject("copyTimeline", projectFolder, copied)

  @server.tool()
  def listTimelines(projectFolder: str) -> list[dict]:
    """The project's timelines: each name with its frame rate, frame size, songStart, tracks, outputs (each
    with its size), number of shots and length."""
    def listed(folder):
      cuts = [(name, timelineModel.loadTimeline(folder, name)) for name in timelineModel.timelineNames(folder)]
      return [{"timeline": name, "frameRate": formatTime(cut.frameRate), "width": cut.width, "height": cut.height,
        "songStart": cut.songStart, "tracks": [track.name for track in cut.tracks],
        "soundTracks": [track.name for track in cut.soundTracks],
        "outputs": [{"name": output.name, "width": output.width, "height": output.height} for output in cut.outputs],
        "shots": len(cut.allEntries),
        "frames": cut.length, "seconds": formatTime(cut.timeOf(cut.length))} for name, cut in cuts]
    return inProject("listTimelines", projectFolder, listed)

  @server.tool()
  def setSongStart(projectFolder: str, frame: int, timeline: str = "main") -> dict:
    """Sets the timeline frame on which the song's time 0 plays. Shots stay on their frames; synced takes, which
    follow the song, show a different stretch of their sources."""
    return edited("setSongStart", projectFolder, timeline, lambda cut: timelineEdits.setSongStart(cut, frame))

  @server.tool()
  def addTrack(projectFolder: str, name: str, kind: str = "picture", timeline: str = "main") -> dict:
    """Adds an empty track. kind picture (taken when left out): a track above the other picture tracks, with
    opacity 1 and the blend mode normal; picture tracks are layers from the bottom, and where they hold shots on
    the same frames each is laid on those below. kind sound: a sound track, beside the picture tracks: its shots
    (placeShot with a logged source that has sound, a sound file or a clip) play that source's sound and show
    nothing; every sound track is added into the mix, and their order is only that of the rows of mixPicture. A
    track's name is used once among all tracks."""
    return edited("addTrack", projectFolder, timeline, lambda cut: timelineEdits.addTrack(cut, name, kind))

  @server.tool()
  def removeTrack(projectFolder: str, name: str, timeline: str = "main") -> dict:
    """Removes a track that holds no shots."""
    return edited("removeTrack", projectFolder, timeline, lambda cut: timelineEdits.removeTrack(cut, name))

  @server.tool()
  def moveTrack(projectFolder: str, name: str, position: int, timeline: str = "main") -> dict:
    """Puts a track at another place among the layers: position 0 is the bottom, and the tracks that were at or
    above that place move up by one. Tracks are layers: where shots of several tracks cover a frame, they are laid
    on one another from the bottom. A sound track is moved among the sound tracks, which changes the order of the
    rows of mixPicture and nothing that is heard."""
    return edited("moveTrack", projectFolder, timeline, lambda cut: timelineEdits.moveTrack(cut, name, position))

  @server.tool()
  def setBlendMode(projectFolder: str, mode: str | None, shot: int | None = None, track: str | None = None,
      timeline: str = "main") -> dict:
    """Sets the blend mode with which a track's shots, or one shot, are laid on the layers below (give exactly one
    of shot and track). mode: normal, add, average, multiply, screen, overlay, hardLight, softLight, darken, lighten,
    difference, exclusion, subtract, divide, burn, dodge, vividLight, linearLight, pinLight, hardMix, reflect, glow,
    heat, freeze, negation, phoenix, extremity, grainMerge, grainExtract, multiply128, softDifference, geometric,
    harmonic, hardOverlay, and, or, xor; each is an exact formula of the level below and the layer's level, per
    channel of R'G'B' as it is shown, which the README lists. A shot's mode null means its track's. Whatever the mode,
    the blend is then merged onto what is below by the layer's alpha times its opacity. The stack starts from
    black, so the lowest layer of a frame blends with black."""
    return edited("setBlendMode", projectFolder, timeline, lambda cut: timelineEdits.setBlend(cut, shot, track, mode))

  @server.tool()
  def setLight(projectFolder: str, light: str | None, shot: int | None = None, track: str | None = None,
      timeline: str = "main") -> dict:
    """Sets how blur, glow and the resampling of a moved, turned or scaled picture mix pixels: linear, on amounts of
    light, as a lens does, so bright things glow and spread and an edge between bright and dark keeps its weight; or
    display, on the levels as they are shown, darker and flatter. For the whole project, with neither shot nor track
    given (a new project has linear); for a track's shots or for one shot, where null means what stands over it. All
    else (opacity, fades, blend modes, titles, colour, sharpening) works on the levels as shown whatever this says."""
    if shot is None and track is None:
      return inProject("setLight", projectFolder, lambda folder: dict(zip(("before", "after"), projectFiles.setProjectLight(folder,
        light))))
    return edited("setLight", projectFolder, timeline, lambda cut: timelineEdits.setLight(cut, shot, track, light))

  @server.tool()
  def setKeyframe(projectFolder: str, value: str, level: str, frame: int | None = None,
      interpolation: str | None = None, bezier: list[str] | None = None, shot: int | None = None,
      track: str | None = None, timeline: str = "main") -> dict:
    """Sets a keyframed value of a shot or of a track (give exactly one of shot and track; neither for songGain, the
    song's gain in decibels, and for an output's framing, output.<name>.centreX, output.<name>.centreY and
    output.<name>.zoom, on frames of the timeline; a shot's reframe for an output is reframe.<name>.centreX and so
    on, with the shot): with frame, one keyframe
    of it; with frame left out, the number level on every frame, whatever keyframes it had going, which is how a
    value that does not change is set (an opacity of "0.5", a scale of "1.2"). value: for a shot opacity,
    positionX, positionY, scale, rotation, anchorX, anchorY, cropLeft, cropTop, cropRight, cropBottom, speed
    (source seconds per timeline second on that frame: keyframes of it are a speed ramp, 0 holds the picture, below
    0 runs backwards), exposure, contrast, saturation or warmth (its colour settings, as setColour states them),
    a number of its look as setLook states them (blur, sharpen, glow.strength, glow.threshold, glow.radius,
    grain.amount, vignette.amount, vignette.radius, vignette.softness, key.tolerance, key.softness, key.despill;
    a track has the same of its own look),
    a value of one of its masks as setMask names them (mask1.centreX, mask1.feather, mask2.x3), of its title
    (title.size, title.outline, title.shadowX, title.shadowY, title.shadowBlur, title.shadowOpacity,
    title.boxPadding, title.boxOpacity), or gain (its sound's, in decibels, as setSound states it); for a track
    opacity, exposure, contrast, saturation, warmth or gain. frame: for a shot, counted from the shot's first frame (0); for a
    track, a frame of the timeline; it may lie outside the shot. level: the value on that frame, exact, such as
    "0.5" or "1/3". interpolation, with a frame: how the value goes on to the next keyframe: hold (stays until the
    next keyframe's frame), linear (taken when left out), easeIn (x * x), easeOut (1 - (1 - x) * (1 - x)),
    easeInOut (x * x * (3 - 2 * x)), or bezier with bezier: the four numbers x1, y1, x2, y2 of a cubic Bezier curve
    from (0, 0) to (1, 1), each from 0 to 1. A keyframe on a frame that has one replaces it. A value that was a
    number becomes this one keyframe: the number is gone, so a change over time needs a keyframe for where it
    starts as well. Before the first keyframe a value is the first one's, from the last one on the last one's.
    Opacity is 0 to 1 and multiplies
    the track's with the shot's; the transform values are pixels of the timeline's frame (x to the right, y down),
    scale a factor from 1/64 to 64, rotation degrees clockwise (positions and anchors from -65536 to 65536, rotation
    from -3600000 to 3600000, speed from -90000 to 90000): the picture, fitted inside the frame and centred, is
    scaled and turned about its anchor (a point counted from the picture's centre) and moved by position; crop takes
    pixels of the fitted picture off a side."""
    def keyed(cut):
      if frame is None:
        if interpolation is not None or bezier is not None:
          raise ProjectError("an interpolation says how a value leaves a keyframe; without a frame the value is one "
            "number on every frame and takes none")
        return timelineEdits.clearKeyframes(cut, shot, track, value, parseTime(level))
      return timelineEdits.setKeyframe(cut, shot, track, value, frame, parseTime(level),
        "linear" if interpolation is None else interpolation,
        None if bezier is None else [parseTime(number) for number in bezier])
    return edited("setKeyframe", projectFolder, timeline, keyed)

  @server.tool()
  def removeKeyframe(projectFolder: str, value: str, frame: int, shot: int | None = None, track: str | None = None,
      timeline: str = "main") -> dict:
    """Removes the keyframe on a frame from a keyframed value of a shot or a track. A value's only keyframe is not
    removed: setKeyframe without a frame makes the value a number."""
    return edited("removeKeyframe", projectFolder, timeline,
      lambda cut: timelineEdits.removeKeyframe(cut, shot, track, value, frame))

  @server.tool()
  def animateFraming(projectFolder: str, shot: int, fromFraming: list[str], toFraming: list[str],
      firstFrame: int | None = None, lastFrame: int | None = None, interpolation: str = "linear",
      bezier: list[str] | None = None, timeline: str = "main") -> dict:
    """Writes the keyframes of a push-in, a pull-out or a pan on a shot: its scale, positionX and positionY get two
    keyframes each, replacing whatever they held, so that the frame shows fromFraming on firstFrame and toFraming
    on lastFrame (frames of the shot; its first and last when left out). A framing is [left, top, width]: a
    rectangle of the timeline's frame as the shot lies in it without a transform, in pixels, its height following
    from the frame's shape; [0, 0, the frame's width] is the whole frame, and a narrower rectangle is a closer
    framing. Scale and position move by interpolation between the two (as for setKeyframe), so every point of the
    picture moves in a straight line. The shot's rotation must be 0 and its anchor not keyframed."""
    return edited("animateFraming", projectFolder, timeline, lambda cut: timelineEdits.animateFraming(cut, shot,
      tuple(parseTime(number) for number in fromFraming), tuple(parseTime(number) for number in toFraming), firstFrame,
      lastFrame, interpolation, None if bezier is None else [parseTime(number) for number in bezier]))

  def numbers(given):
    return None if given is None else [parseTime(number) for number in given]

  def maskFrom(shape, combine, inverted, space, feather, centre, size, rotation, points, curved, matteShot,
      matteChannel):
    return timelineEdits.newMask(shape, combine, inverted, space, optionalTime(feather), numbers(centre), numbers(size),
      optionalTime(rotation), None if points is None else [numbers(point) for point in points], curved, matteShot,
      matteChannel)

  @server.tool()
  def setMask(projectFolder: str, shot: int, shape: str, mask: int | None = None, centre: list[str] | None = None,
      size: list[str] | None = None, rotation: str | None = None, points: list[list[str]] | None = None,
      curved: bool | None = None, matteShot: int | None = None, matteChannel: str | None = None,
      feather: str | None = None, inverted: bool | None = None, combine: str | None = None, space: str | None = None,
      matteSource: str | None = None, timeline: str = "main") -> dict:
    """Sets one of a shot's masks: where the shot's picture shows. A masked shot hides nothing below it. mask: the
    number, from 1, of the mask this one replaces; left out, the mask is added after the shot's others. shape:
    rectangle or ellipse, with centre [x, y], size [width, height] and rotation (degrees clockwise about the
    centre, 0 when left out); outline, with points, three to 64 of [x, y], joined into a closed shape by straight
    lines or, with curved true, by a smooth curve through them; matte, with matteShot, another shot of the
    timeline, whose picture as its transform places it gives the level: its matteChannel brightness (taken when
    left out; black takes away, white shows, times the shot's alpha) or alpha, whatever that shot's opacity, so a
    matte is kept off the screen by an opacity of 0, and black where that shot does not lie; or matte with
    matteSource in place of matteShot, a logged clip that has the frames of the shot's own clip one for one at its
    size (a matte from segmentSource, or a grey clip made by any other tool and logged): the clip is laid as a
    shot of its own on a track above, over the shot's frames, with its speed, place in the source and transform
    and with the opacity 0, and made the matte in the same edit (its number is returned as matteShot); or none, which takes
    the mask numbered mask off and goes with nothing else. Every number is in pixels of the timeline's frame, x to the right and y down from
    the frame's top left corner. space: picture (taken when left out: the mask is drawn on the shot as it lies in
    the frame without its transform, and moves, scales and turns with it) or frame (the mask stays where it is
    drawn whatever the shot's transform). feather: the width in pixels over which the edge goes from nothing to
    all, half either side of the shape's line; 0 (taken when left out) is an edge one pixel wide. inverted: the
    mask shows what lies outside it. combine: how this mask changes what the masks before it left, in levels of
    255: add (taken when left out: max of the two), subtract (min of what was left and 255 less the mask) or intersect (min of the
    two); the first mask adds to nothing, or subtracts from and intersects with everything. The centre, size,
    rotation, feather and every point are keyframed values: setKeyframe with value mask1.centreX, mask1.centreY,
    mask1.width, mask1.height, mask1.rotation, mask1.feather, or mask1.x1, mask1.y1, mask1.x2 ... for an
    outline's points (the first number is the mask's). maskPicture shows the masks over the shot."""
    def masked(cut):
      if shape == "none":
        given = [name for name, said in (("centre", centre), ("size", size), ("rotation", rotation), ("points", points),
          ("curved", curved), ("matteShot", matteShot), ("matteChannel", matteChannel), ("feather", feather),
          ("inverted", inverted), ("combine", combine), ("space", space), ("matteSource", matteSource)) if said is not None]
        if given:
          raise ProjectError(f"the shape none takes a mask off and goes with nothing but its number, got {given}")
        return timelineEdits.setMask(cut, shot, mask, None)
      if matteSource is not None:
        given = [name for name, said in (("centre", centre), ("size", size), ("rotation", rotation), ("points", points),
          ("curved", curved), ("matteShot", matteShot), ("feather", feather), ("space", space)) if said is not None]
        if shape != "matte" or given:
          raise ProjectError("matteSource goes with the shape matte, its matteChannel, inverted and combine, and "
            f"stands in matteShot's place; got the shape {shape!r:.40}" + (f" and {given}" if given else ""))
        if matteChannel is not None and matteChannel not in timelineModel.matteChannels:
          raise ProjectError(f"matteChannel is one of {list(timelineModel.matteChannels)}, got {matteChannel!r:.60}")
        project = context(checkedProjectFolder(projectFolder))
        own = cut.located(shot)[1].activeTake.source
        if own is not None:
          sourceMattes.requireMatteOf(sourceFrames.clipOf(tools, roots, project.folder, own),
            sourceFrames.clipOf(tools, roots, project.folder, matteSource))
        return timelineEdits.matteFromSource(cut, shot, mask, matteSource, matteChannel,
          bool(inverted), "add" if combine is None else combine)
      return timelineEdits.setMask(cut, shot, mask, maskFrom(shape, "add" if combine is None else combine,
        bool(inverted), space, feather, centre, size, rotation, points, curved, matteShot, matteChannel))
    return edited("setMask", projectFolder, timeline, masked, None if matteSource is None else
      lambda before: {"matteShot": before.nextShot})

  @server.tool()
  def patchShot(projectFolder: str, shot: int, centre: list[str], size: list[str], takenFrom: list[str] | None = None,
      heldFrame: int | None = None, firstFrame: int | None = None, lastFrame: int | None = None,
      centreAtEnd: list[str] | None = None, mirrored: bool = False, shape: str = "ellipse",
      feather: str | None = None, rotation: str | None = None, track: str | None = None,
      replaces: list[int] | None = None, motion: str | None = None, timeline: str = "main") -> dict:
    """Paints something out of a shot by laying a patch over it: a new shot on the same frames, a copy of the shot
    (its takes, speed, transform, opacity), that shows only inside a soft shape, an ellipse or a rectangle with
    centre [x, y], size [width, height] and rotation in pixels of the timeline's frame, which stays in the frame.
    Inside it the patch shows the shot's own picture from another place, another moment, or both. takenFrom: [x,
    y], the point of the frame whose surroundings are laid on the centre: the patch is the shot moved by centre
    less takenFrom, so clean sky from beside a mark covers the mark and moves as the shot moves. heldFrame: a
    frame of the timeline whose picture of the shot the patch holds on every frame (speed 0), as a frame from
    before the mark appears. firstFrame, lastFrame: the frames of the timeline the patch lies on, the shot's own
    first and last when left out, for a mark that is there for part of the shot. centreAtEnd: [x, y], where the
    shape's centre is on the patch's last frame: it then goes evenly from centre on the patch's first frame to
    there, for a mark that drifts through the frame, and what is laid on it is taken from the same distance away
    all along. mirrored: a second patch, taken from the point opposite takenFrom across the centre, is laid over
    the first at half its opacity (its number is returned as mirroredPatchShot), so the place is filled with the mean
    of its two sides: a sky that grows evenly lighter across the place is filled at the lightness in between,
    where one side alone leaves a darker or lighter spot. feather: the soft edge in pixels, a quarter of the shape's smaller side when left
    out. The patch goes on track, which must lie above the shot's, or when left out on the track just above the
    shot's where that has the frames free, else on a new track put there. Returns its number as patchShot; it is
    an ordinary shot with one mask (mask1), so setKeyframe moves the mask (mask1.centreX ...) or the patch
    (positionX ...) over time, setMask reshapes it, and maskPicture shows it. replaces: the numbers of patches of
    this shot (from earlier calls, a mirrored one included) that this call lays its patch in place of: they are
    removed in the same edit, which is how a patch is tried again with another size, feather, source or path
    (grabCutFrame and cutFrameStrip with region show the place close up). motion: a motion track of the shot's
    clip (trackMotion) that the shape follows in place of centreAtEnd: centre is where the shape lies on the
    patch's first frame, and on every later frame it is moved as the tracked thing moved since, a keyframe a
    frame, through the shot's own speed and transform; every frame of the patch must show a frame the track
    reaches. The result then tells keyframes in short (readValueCurve has them all)."""
    said = {}

    def patched(cut):
      width, height = numbers(size) if len(size) == 2 else (None, None)
      soft = min(width, height) / 4 if feather is None and width is not None else optionalTime(feather)
      if motion is not None and centreAtEnd is not None:
        raise ProjectError("a patch's shape follows a motion track or goes evenly to centreAtEnd, not both")
      patches = [cut.nextShot, *([cut.nextShot + 1] if mirrored else [])]
      laid = timelineEdits.patchShot(cut, shot, maskFrom(shape, "add", False, "frame", None if soft is None else
        formatTime(soft), centre, size, rotation, None, None, None, None), numbers(takenFrom), heldFrame, track,
        firstFrame, lastFrame, numbers(centreAtEnd), mirrored, replaces or ())
      for patch in patches if motion is not None else []:
        laid, said["followed"] = sourceMotion.followMotion(Layers(context(checkedProjectFolder(projectFolder)), laid),
          laid, patch, shot, motion, "mask1", None, None)
      return laid
    result = edited("patchShot", projectFolder, timeline, patched, lambda before: {"patchShot": before.nextShot,
      **({"mirroredPatchShot": before.nextShot + 1} if mirrored else {})})
    return result if motion is None else shortened({**result, **said})

  @server.tool()
  def mendJoin(projectFolder: str, shot: int, drop: int | None = None, length: str = "hold", ease: int = 0,
      inBetweens: str = "motion", measure: bool = False, tileWidth: int = 240, timeline: str = "main") -> dict:
    """Mends the cut at a shot's first frame where one clip was made to start on the picture the other ends on, as
    generated clips are pinned: the shared picture plays twice there and the motion hitches (checkTimeline lists such
    cuts under doubledJoins). With shot alone, the later shot, the doubled frames are found by comparing the pictures
    either side (near-equal ones, each clip having been encoded apart) and dropped. drop: how many frames, 0 to 3, in
    place of as many as are found. length: hold (taken), the cut keeps its length and every shot its frames: the later
    shot shows its clip from the first frame that is not doubled, and where the clip has no frame left for the shot's
    end its speed is lowered by the little that lets it end on the same frame; or ripple, the later shot loses the
    doubled frames and what follows on its track moves earlier, so the cut is that much shorter. ease: over how many
    frames either side of the cut the speed is eased too (12 is a good first try, 24 dips less; 0 for none), as
    ordinary keyframes of each shot's speed that make the motion run on through the cut: what a clip lost by
    slowing down into the shared picture is made up over those frames, and the shots keep their lengths.
    readValueCurve shows the keyframes, and setShotSpeed takes them off. inBetweens, with ease: how the frames show
    that then fall between two of a clip's, motion (taken), blend, or none, which repeats and skips frames and is a
    worse hitch than the one mended, unless the drawing itself is held on twos. measure: writes nothing and shows what the call would do. Returns droppedFrames, and one picture: four
    frames either side of the cut before and after, a row each, every frame labelled with how far the picture as
    rendered moves into it (the mean optical flow, in pixels of the frame), and under before and after those motions over twelve
    frames either side, the motion at the cut and leastMotionShare, the least motion of three frames in a row as a
    share of the mean: near 0 the picture comes to a stand at the join, near 1 the motion runs on."""
    def mended(folder):
      project, before = context(folder), timelineModel.loadTimeline(folder, timeline)
      operation = lambda cut: cutJoins.joined(project, cut, shot, drop, length, ease, inBetweens)[0]
      count = cutJoins.joined(project, before.model_copy(deep=True), shot, drop, length, ease, inBetweens)
      after, difference = count[0], {}
      if not measure:
        _, after = project.editTimeline(timeline, operation)
        difference = timelineEdits.changesBetween(before, after)
      return shortened({"timeline": timeline, "written": not measure, "droppedFrames": count[1], "frames": after.length,
        **difference, "picture": cutJoins.joinPicture(project, timeline, before, after, shot, tileWidth)})
    return inProject("mendJoin", projectFolder, mended)

  @server.tool()
  def stabilizeShot(projectFolder: str, shot: int, smoothing: int | None = None, shakiness: int | None = None,
      accuracy: int | None = None, edges: str | None = None, zoom: str | None = None, firstFrame: int | None = None,
      lastFrame: int | None = None, off: bool = False, measure: bool = False, tiles: int = 6, tileWidth: int = 320,
      timeline: str = "main") -> dict:
    """Steadies a shot's camera with ffmpeg's vidstab, as data on the shot: with shot alone, at settings that suit
    most hand-held and generated wobble. Nothing is baked: every render steadies the clip's own frames again, each
    proven by its logged checksum before it is moved, and the measure of the clip's motion is kept in the project's
    cache, never as a source. smoothing: over how many frames either side the camera's path is smoothed, 10 when
    left out; more follows only the slowest moves, and 0 holds the camera where it was on the run's first frame.
    shakiness (1 to 10, 5) and accuracy (shakiness to 15, 15): how large the shake is taken to be and how closely
    the clip is looked at. edges: what shows where a moved frame leaves its own frame uncovered. zoom (taken): the
    picture is enlarged once for the whole run, by the least that hides the edge on all but the most extreme
    frames, so no border moves in the picture and none is black; keep: no zoom, the edge filled by vidstab from
    the picture's own edge and the frames before. zoom: a further enlargement in
    percent, -50 to 50. firstFrame, lastFrame: the run, frames of the clip that are steadied as one (the path is
    smoothed and the zoom found over exactly these); when left out, the frames the shot shows now, or the run it
    had. The shot shows the steadied frame wherever it showed the clip's, at any speed, split, trimmed inwards or
    as a patch; an edit that would have it show a frame outside its run is refused until the run is set again
    (stabilizeShot with the shot alone keeps the settings). off: takes the stabilizing off. measure: writes
    nothing, and measures the shot as it is and as the settings given would make it. A stabilized shot has one
    take, no generated in-betweens, and no motion track is followed through it. Returns the shot's motion
    measured before and after, apart from vidstab (corner features followed from each frame to the next by optical
    flow, in pixels of the timeline's frame: meanMove and largestMove, how far a frame lies from the one before,
    and meanJolt, how much that move changes from frame to frame, which is the shake itself), and one picture: the
    camera's path across and down, as the clip has it in red and steadied in green, over frames of the shot as
    they are and steadied, every tile under the same fixed grid."""
    def steadied(cut):
      given = {name: value for name, value in (("smoothing", smoothing), ("shakiness", shakiness), ("accuracy", accuracy),
        ("edges", edges), ("zoom", optionalTime(zoom))) if value is not None}
      if measure and not (given or off or firstFrame is not None or lastFrame is not None):
        return cut
      return shotStabilizing.stabilized(Layers(context(checkedProjectFolder(projectFolder)), cut), cut, shot, given,
        firstFrame, lastFrame, off)

    def measured(folder):
      stabilizeReview.requirePicture(tiles, tileWidth)
      cut = steadied(timelineModel.loadTimeline(folder, timeline))
      return {"timeline": timeline, "written": False, "stabilize": None if cut.located(shot)[1].stabilize is None
        else cut.located(shot)[1].stabilize.model_dump(mode="json"),
        **stabilizeReview.stabilizePicture(context(folder), cut, timeline, shot, tiles, tileWidth)}
    if measure:
      return inProject("stabilizeShot", projectFolder, measured)
    inProject("stabilizeShot", projectFolder, lambda folder: stabilizeReview.requirePicture(tiles, tileWidth))
    result = edited("stabilizeShot", projectFolder, timeline, steadied)
    return {**result, **inProject("stabilizeShot", projectFolder, lambda folder: stabilizeReview.stabilizePicture(
      context(folder), timelineModel.loadTimeline(folder, timeline), timeline, shot, tiles, tileWidth))}

  @server.tool()
  def followMotion(projectFolder: str, shot: int, motion: str, value: str = "transform", ofShot: int | None = None,
      firstFrame: int | None = None, lastFrame: int | None = None, timeline: str = "main") -> dict:
    """Writes a motion track (trackMotion) into a shot as ordinary keyframes, one a frame, so that something of
    the shot moves as the tracked thing does. motion: a track of the clip that ofShot shows, ofShot being the shot
    through which the track is mapped into the timeline's frame (its source frame on each frame, its fitted
    picture's place, its transform) and shot itself when left out: a title, an overlay or a patch on another
    track names the shot under it. value: what follows. transform: the shot's position, so its picture (a title,
    a layer) moves with the thing; with a plane track also its scale and rotation. mask<N>: one of the shot's
    masks in the space frame, its centre (an outline's every point), and with a plane track its width, height
    and rotation. reframe.<output>: the centre of the shot's reframe for an output, so a vertical version's
    window follows a subject. On the first frame followed the value keeps what it held there, so place it on that
    frame first; on every later frame it is moved as the thing moved since: by a point's displacement, or by the
    similarity (a move, a turn, one scale) that fits a plane's four corners best. A shot's transform has no corner
    pin, so a plane's perspective is not carried, and cornersFromTheFit says how many pixels the corners lie from
    the similarity at worst. firstFrame, lastFrame: the frames of the timeline followed, those both shots lie on
    when left out; a frame on which ofShot shows a frame of the clip that the track does not reach (where it was
    lost, or was not followed) is refused with the frames the track does reach. The values' earlier keyframes are
    replaced. The result tells keyframes in short; readValueCurve has them all."""
    said = {}

    def followed(cut):
      after, said["followed"] = sourceMotion.followMotion(Layers(context(checkedProjectFolder(projectFolder)), cut),
        cut, shot, shot if ofShot is None else ofShot, motion, value, firstFrame, lastFrame)
      return after
    result = edited("followMotion", projectFolder, timeline, followed)
    return shortened({**result, **said})

  titleNumbers = (*timelineModel.titleValues, "x", "y", "width")
  titleWords = (*timelineModel.titleColours, "align", "verticalAlign")
  fontWords = ("font", "fontFile", "bold", "italic")

  def styleNamed(folder, name):
    """A text style of the project by its name."""
    styles = textStyles.loadStyles(folder)
    if name not in styles:
      raise ProjectError(f"the project has no text style named {name!r:.120}; it has {sorted(styles)}, and "
        "setTextStyle makes one")
    return styles[name]

  def titleFont(folder, held, font, fontFile, bold, italic):
    """The font a title tool was given, or None where it names none: a family with its bold and italic, a font
    file known by what it holds now, or the family of the font held, a title's own or its style's, with another
    bold or italic."""
    if font is not None and fontFile is not None:
      raise ProjectError("a title's font is a family by name (font) or a font file by its path (fontFile), not both")
    if fontFile is not None:
      if bold or italic:
        raise ProjectError("a font file is one face; bold and italic choose among the faces of a family")
      if not os.path.isfile(fontFile):
        raise ProjectError(f"{fontFile} is not a file; fontFile is the full path of a .ttf, .otf or .ttc font")
      shotTitles.faceOf(fontFile)
      sha256, size = tools.cache.contentOf(fontFile)
      return timelineModel.TitleFont(family=None, bold=False, italic=False,
        file=timelineModel.FontFile(file=roots.referenceFor(folder, fontFile), sha256=sha256, size=size))
    if font is None and bold is None and italic is None:
      return None
    family = font if font is not None else held.family
    if family is None:
      raise ProjectError("the font so far is a font file, which is one face; name a family (font) for bold or italic")
    was = held if held.file is None else None
    return timelineModel.TitleFont(family=family, file=None, bold=(was.bold if was else False) if bold is None else bold,
      italic=(was.italic if was else False) if italic is None else italic)

  def titleStyle(style):
    """(the fields of a title as numbers and words, the font arguments) of the style a title tool was given, each
    under the name setTitle takes it by."""
    known = (*titleNumbers, *titleWords, *fontWords)
    unknown = [name for name in style if name not in known]
    if unknown:
      raise ProjectError(f"a title's style is given by {list(known)}, got {unknown[:8]}")
    fields = {}
    for name, value in style.items():
      if value is None:
        continue
      if name in titleNumbers:
        if not isinstance(value, str):
          raise ProjectError(f"a title's {name} is a number as text, such as \"64\", got {value!r:.40}")
        fields[name] = parseTime(value)
      elif name in titleWords or name in ("font", "fontFile"):
        if not isinstance(value, str):
          raise ProjectError(f"a title's {name} is text, got {value!r:.40}")
        fields[name] = value
      elif not isinstance(value, bool):
        raise ProjectError(f"a title's {name} is true or false, got {value!r:.40}")
      else:
        fields[name] = value
    return ({name: value for name, value in fields.items() if name not in fontWords},
      [fields.get(name) for name in fontWords])

  @server.tool()
  def setTextStyle(projectFolder: str, textStyle: str = "project", font: str | None = None, fontFile: str | None = None,
      bold: bool | None = None, italic: bool | None = None, colour: str | None = None, outline: str | None = None,
      outlineColour: str | None = None, shadowX: str | None = None, shadowY: str | None = None,
      shadowBlur: str | None = None, shadowOpacity: str | None = None, shadowColour: str | None = None,
      boxPadding: str | None = None, boxOpacity: str | None = None, boxColour: str | None = None,
      remove: bool = False) -> dict:
    """Sets a text style of the project: how its text looks, said once (textStyles.json). Every title and lyric
    line names a style, project unless it names another, and takes from it whatever it does not state itself:
    its font, its colours, its outline, its shadow and its box. So one call restyles all the text that follows a
    style, in every timeline and every output, and no title has to be touched; a title's own number or colour
    (setTitle) stands over the style for that title alone. textStyle: the style's name; project is the one new
    titles and placeLyrics take, and it always exists. What is left out stays as the style has it; a new style
    starts as the project's own is. font: a family of this machine's fonts by name, with bold and italic choosing
    among its faces, or fontFile: the full path of a font file, as setTitle takes them. colour, outlineColour,
    shadowColour, boxColour: #RRGGBB. The lengths are shares of the size of the text that takes them, so one
    style serves a large title and a small caption alike: outline (the outline's width; 0 to 0.5, 0 for none),
    shadowX and shadowY (how far right and down the shadow lies; -2 to 2), shadowBlur (how soft it is, the
    standard deviation of its blur; 0 to 2), boxPadding (how far a box behind the lines reaches beyond them; 0
    to 4). shadowOpacity and boxOpacity: 0 to 1 (0: none). Until it is set, project is Franklin Gothic Medium
    in a warm white (#F5F0E6) with a thin outline that is nearly black (a twenty-fourth of the size, #14110F) and
    a soft black shadow straight below the letters (an eighteenth of the size down, blurred by a ninth, at 0.7),
    without a box. remove: takes a style off, which no title may name any more; for project it puts the style
    back as it is when nothing was set. With nothing but textStyle the styles are told as they are and nothing is
    written. Returns the style, every style of the project by name, and usedBy: how many titles of each timeline
    name the style. titleStrip and outputPicture show the result."""
    def styled(folder):
      given = {name: said for name, said in (("colour", colour), ("outlineColour", outlineColour),
        ("shadowColour", shadowColour), ("boxColour", boxColour)) if said is not None}
      given.update({name: parseTime(said) for name, said in (("outline", outline), ("shadowX", shadowX),
        ("shadowY", shadowY), ("shadowBlur", shadowBlur), ("shadowOpacity", shadowOpacity), ("boxPadding", boxPadding),
        ("boxOpacity", boxOpacity)) if said is not None})
      fontGiven = (font, fontFile, bold, italic)
      if remove:
        if given or any(said is not None for said in fontGiven):
          raise ProjectError("remove takes a text style off and goes with nothing but its name")
        textStyles.removeStyle(folder, textStyle)
      else:
        styles = textStyles.loadStyles(folder)
        held = styles[textStyle] if textStyle in styles else styles[textStyles.projectStyle]
        stated = titleFont(folder, held.font, *fontGiven)
        if stated is not None:
          given["font"] = stated
        if given:
          # A style is set only as its titles can be drawn with it: its font is one this machine has, with a glyph
          # for every character of the titles that take it.
          face = shotTitles.resolvedFont(tools, roots, folder, held.model_copy(update=given).font)[0]
          for timeline, shot in textStyles.usedBy(folder, textStyle):
            title = timelineModel.loadTimeline(folder, timeline).located(shot)[1].title
            if title.font is None:
              shotTitles.requireGlyphs(face, title)
          textStyles.setStyle(folder, textStyle, given)
      styles = textStyles.loadStyles(folder)
      users = {}
      for timeline, _ in textStyles.usedBy(folder, textStyle):
        users[timeline] = users.get(timeline, 0) + 1
      return {"textStyle": textStyle, **({"style": textStyles.described(styleNamed(folder, textStyle))}
        if textStyle in styles else {}), "styles": {name: textStyles.described(style) for name, style in styles.items()},
        "usedBy": users}
    return inProject("setTextStyle", projectFolder, styled)

  @server.tool()
  def setTitle(projectFolder: str, shot: int | None = None, track: str | None = None, start: int | None = None,
      atSongTime: str | None = None, length: int | None = None, text: str | None = None, textStyle: str | None = None,
      font: str | None = None,
      fontFile: str | None = None, bold: bool | None = None, italic: bool | None = None, size: str | None = None,
      colour: str | None = None, outline: str | None = None, outlineColour: str | None = None,
      shadowX: str | None = None, shadowY: str | None = None, shadowBlur: str | None = None,
      shadowOpacity: str | None = None, shadowColour: str | None = None, boxPadding: str | None = None,
      boxOpacity: str | None = None, boxColour: str | None = None, x: str | None = None, y: str | None = None,
      width: str | None = None, align: str | None = None, verticalAlign: str | None = None, fadeIn: int | None = None,
      fadeOut: int | None = None, follow: list[str] | None = None, output: str | None = None, scale: str | None = None,
      timeline: str = "main") -> dict:
    """Places a title, or changes one. A title is a shot whose picture is text on a transparent frame: a layer like
    any other, with its track and slot, opacity, transform, masks, colour settings, blend mode and transitions, and
    every edit a shot takes. Without shot: a new title on track from start (or atSongTime, the frame starting
    nearest that time of the song) for length frames, which must be free; returns its number as shot. With shot:
    that title is changed, and what is left out stays as it is. text: the lines, parted by line feeds; every other
    character is drawn as it is (apostrophes, quotes, colons, percent signs, braces, backslashes, accented and
    non-Latin letters), and a character the font has no glyph for is refused, as are tabs and other characters
    without a picture. How a title looks is its text style's (setTextStyle): textStyle names it, project when a new
    title names none, and the title takes the style's font, colours, outline, shadow and box. Each of these that
    is given here is the title's own from then on and stands over the style for this title alone: font: a family
    of this machine's fonts by name (every Windows has Arial, Arial Black, Calibri, Cambria, Comic Sans MS,
    Consolas, Courier New, Franklin Gothic Medium, Georgia, Impact, Segoe UI, Tahoma, Times New Roman, Trebuchet
    MS and Verdana; a name this machine lacks is refused with the families it has), with bold and italic choosing
    among its faces; or fontFile: the full path of a .ttf, .otf or .ttc file in the project or under a media root,
    known by its content from then on, which is the same on every machine. colour, outlineColour, shadowColour,
    boxColour: #RRGGBB. outline: the width of the outline around the letters, shadowX, shadowY: how far right and
    down the shadow of letters and outline lies, shadowBlur: how soft it is (the standard deviation of the blur),
    boxPadding: how far a box behind the lines reaches beyond them on every side, all in pixels of the timeline's
    frame; shadowOpacity, boxOpacity: 0 to 1. follow: the names among font, colour, outlineColour, shadowColour,
    boxColour, outline, shadowX, shadowY, shadowBlur, boxPadding, shadowOpacity and boxOpacity that the title
    leaves to its style again. size: the font's size in pixels of the timeline's frame, the height of its em
    square (capitals are about seven tenths of it); a twelfth of the frame's height when a new title names none.
    x, y: the point of the frame the text stands at, in its
    pixels from the top left corner (the middle of the frame); align: left, centre or right, which of the lines'
    ends or their middle lies on x (centre); verticalAlign: top, middle or bottom, whether the first line's top,
    the lines' middle or the last line's bottom lies on y (middle). A line is as tall as its font says whatever
    letters it holds, so lines of different words stand at one height. width: the widest a line may be, in pixels
    of the frame (nine tenths of the frame's width): a line that is wider is broken between words, by the widths
    the font's file gives its letters; "0" for lines that are never broken. A title is laid out again in the
    frame of each of the timeline's outputs, after the output's window is taken out of the picture: its point
    takes the same share of the way across and down that frame, its width the same share of the frame's width,
    its size and other lengths the same share of the frame's height, and its lines are broken again; so a text is
    never cropped by a window, and in an output the titles are the top layers. output, with shot: gives the title
    a layout of its own in that output, x, y and width then being pixels of the output's frame and standing in
    for what the rule gives, and scale multiplying its size and lengths there; with output and none of the four
    the layout is taken off. outputPicture shows a frame in every output's frame side by side; checkTimeline
    names, per output, a title that reaches the frame's edge. fadeIn, fadeOut: frames over which the
    title comes in and goes out, written as keyframes of the shot's opacity in place of what it had ((j + 1) / (n
    + 1) on frame j of n, so its first and last frame already show it); left out for a new title, it is there
    from its first frame to its last. size, and outline, shadowX, shadowY, shadowBlur, shadowOpacity, boxPadding
    and boxOpacity once the title states them itself, are keyframed values: setKeyframe with value title.size,
    title.outline and so on; each is rounded to a whole pixel of the drawing, so a keyframed size steps by pixels,
    and a title that grows evenly is the shot's scale. grabCutFrame with grid shows where x and y lie; titleStrip
    shows a title across its life."""
    given = {name: said for name, said in (("size", size), ("colour", colour), ("outline", outline),
      ("outlineColour", outlineColour), ("shadowX", shadowX), ("shadowY", shadowY), ("shadowBlur", shadowBlur),
      ("shadowOpacity", shadowOpacity), ("shadowColour", shadowColour), ("boxPadding", boxPadding),
      ("boxOpacity", boxOpacity), ("boxColour", boxColour), ("x", x), ("y", y), ("align", align),
      ("verticalAlign", verticalAlign), ("font", font), ("fontFile", fontFile), ("bold", bold), ("italic", italic),
      ("width", width))}

    def titled(cut):
      fields, fontGiven = titleStyle(given)
      folder = checkedProjectFolder(projectFolder)
      if output is not None:
        others = [name for name, said in {**given, "text": text, "track": track, "start": start, "atSongTime": atSongTime,
          "length": length, "fadeIn": fadeIn, "fadeOut": fadeOut, "textStyle": textStyle, "follow": follow}.items()
          if said is not None and name not in ("x", "y", "width")]
        if shot is None or others:
          raise ProjectError("with output a title's layout in that output is set: it goes with shot and with x, y, "
            f"width and scale, in pixels of the output's frame, and with nothing else; got {others[:8] or 'no shot'}")
        return timelineEdits.setTitleLayout(cut, shot, output, {**{name: fields[name] for name in ("x", "y", "width")
          if name in fields}, **({} if scale is None else {"scale": parseTime(scale)})})
      if scale is not None:
        raise ProjectError("scale is a title's size in one output against what the rule gives it there: it goes with "
          "output; size is the title's size")
      if textStyle is not None:
        styleNamed(folder, textStyle)
        fields["style"] = textStyle
      if shot is not None:
        if track is not None or start is not None or atSongTime is not None or length is not None:
          raise ProjectError("with shot a title is changed where it lies; track, start, atSongTime and length place "
            "a new one (moveShot and trimShot move and trim a title like any shot)")
        held = cut.located(shot)[1].title
        base = None if held is None else held.font if held.font is not None else styleNamed(folder,
          fields.get("style", held.style)).font
        return timelineEdits.changeTitle(cut, shot, text, None if held is None else titleFont(folder, base, *fontGiven),
          fields, fadeIn, fadeOut, follow or ())
      if track is None or length is None:
        raise ProjectError("a new title needs its track, its first frame (start or atSongTime) and its length; "
          "with shot an existing title is changed")
      base = styleNamed(folder, fields.get("style", textStyles.projectStyle)).font
      return timelineEdits.placeTitle(cut, track, startFrame(cut, start, atSongTime), length,
        timelineEdits.titleWith(cut, text, titleFont(folder, base, *fontGiven), fields, follow=follow or ()), fadeIn or 0,
        fadeOut or 0)
    return edited("setTitle", projectFolder, timeline, titled, lambda before: {"shot": before.nextShot if shot is None
      else shot})

  @server.tool()
  def placeLyrics(projectFolder: str, track: str, style: dict | None = None, firstLine: int | None = None,
      lastLine: int | None = None, lead: int = 0, hold: int = 0, fadeIn: int = 3, fadeOut: int = 3,
      outputs: dict | None = None, textStyle: str = "project", remove: bool = False, timeline: str = "main") -> dict:
    """Places the song's lyric lines (setSongLyrics) as titles on a track, each over its line's time, in one style,
    in place of every title an earlier placeLyrics put on that track; titles placed any other way stay. A line's
    first frame is the frame that starts nearest its start in the song (through the timeline's songStart), and it
    ends before the frame that starts nearest its end. firstLine, lastLine: the lines to place, counted from 1 (all
    when left out). lead, hold: frames a line shows before its start and after its end, up to where the next line
    comes in. fadeIn, fadeOut: frames over which each line comes in and goes out, as keyframes of its shot's
    opacity (3 each; a line too short for them takes what frames it has). textStyle: the text style of the
    project the lines take their look from (setTextStyle), project unless named, which is the one the titles
    take: lines and titles then share a font, colours, outline and shadow, and setTextStyle changes them
    together. style: {name: value} of what every line states itself, by the names setTitle takes and each as
    there: font, fontFile, bold, italic, size, colour, outline, outlineColour, shadowX, shadowY, shadowBlur,
    shadowOpacity, shadowColour, boxPadding, boxOpacity, boxColour, x, y, width, align, verticalAlign. What is
    left out of size and place is a caption: an eighteenth of the frame's height in size, its lines centred and
    broken at nine tenths of the frame's width, the last line's bottom a tenth of the frame's height above the
    frame's bottom edge. Every
    line is laid out again in each output's frame, as setTitle says; outputs: {output: {x, y, width, scale}}, each
    a number as text, gives every line that layout of its own in an output, as setTitle with output does for one. A line that would lie wholly before frame 0, or that leaves no
    frame before the next comes in, is left out and named under skippedLines; a line whose own times round to
    less than a frame is given one frame. The titles are ordinary shots
    afterwards (setTitle, setKeyframe, moveShot, trimShot, removeShot), told here in short as placedLines (line,
    shot, firstFrame, frames) with replacedShots, the titles of an earlier call taken away; each knows the line it was placed for
    (lyricLine), which is how the next placeLyrics finds and replaces it. remove: true takes every title that
    placeLyrics placed on the track away again and places none (replacedShots names them); it goes with the track
    alone. checkTimeline names the titles that
    reach an edge of the frame: a line too long for it, to be broken with a line feed in setSongLyrics or set
    smaller."""
    skipped = []

    def placed(cut):
      folder = checkedProjectFolder(projectFolder)
      if remove:
        if style or outputs or firstLine is not None or lastLine is not None or (lead, hold, fadeIn, fadeOut,
            textStyle) != (0, 0, 3, 3, textStyles.projectStyle):
          raise ProjectError("remove takes the track's lyric lines away and goes with the track alone")
        skipped.clear()
        return timelineEdits.placeLyrics(cut, track, [], None, 0, 0, 0, 0, skipped)
      song = songMap.loadSong(folder)
      first, last = 1 if firstLine is None else firstLine, len(song.lyrics) if lastLine is None else lastLine
      if not 1 <= first <= last <= len(song.lyrics):
        raise ProjectError(f"the song has {len(song.lyrics)} lyric lines, numbered from 1 (setSongLyrics records "
          f"them); got lines {first} to {last}")
      fields, fontGiven = titleStyle(style or {})
      layouts = {}
      for name, stated in (outputs or {}).items():
        if not isinstance(stated, dict) or any(key not in timelineEdits.layoutValues or not isinstance(value, str)
            for key, value in stated.items()):
          raise ProjectError(f"outputs is {{output: {{name: number as text}}}} with the names "
            f"{list(timelineEdits.layoutValues)}, got {stated!r:.120} for {name!r:.60}")
        layouts[name] = {key: parseTime(value) for key, value in stated.items()}
      size = fields.get("size", Fraction(cut.height, 18))
      caption = {"size": size, "y": Fraction(cut.height * 9, 10), "verticalAlign": "bottom", "style": textStyle, **fields}
      font = titleFont(folder, styleNamed(folder, textStyle).font, *fontGiven)
      frameOf = lambda time: cut.songStart + int((time * cut.frameRate + Fraction(1, 2)) // 1)
      lines = [(number, frameOf(line.start), max(frameOf(line.end), frameOf(line.start) + 1), line.text)
        for number, line in enumerate(song.lyrics, 1) if first <= number <= last]
      skipped.clear()
      def titled(text, number):
        title = timelineEdits.titleWith(cut, text, font, caption, lyricLine=number)
        title.layouts = timelineEdits.titleLayouts(cut, layouts)
        return title
      return timelineEdits.placeLyrics(cut, track, lines, titled, lead, hold, fadeIn, fadeOut, skipped)
    result = edited("placeLyrics", projectFolder, timeline, placed)
    # Each title in full is over a thousand characters: a song's lines are told by number, shot and frames, and
    # listShots has the rest.
    return {**{name: value for name, value in result.items() if name not in ("added", "removed")},
      "placedLines": [{"line": found["title"]["lyricLine"], "shot": found["shot"], "firstFrame": found["start"],
        "frames": found["length"]} for found in result["added"]],
      "replacedShots": [found["shot"] for found in result["removed"]], "skippedLines": skipped}

  @server.tool()
  def setSound(projectFolder: str, shot: int | None = None, track: str | None = None, on: bool | None = None,
      gain: str | None = None, fadeIn: int | None = None, fadeOut: int | None = None, timeline: str = "main") -> dict:
    """Sets the sound of a shot, or the gain of a track (give exactly one of shot and track). A shot of a picture
    track has its own source's sound off until it is turned on here: on true (or a gain or a fade), and on false
    turns it off again. Its sound then follows its picture: the mix's sample on which the shot's first frame starts
    plays the source's sound at the source time that frame shows, and so on sample for sample, through every trim,
    slip and move. That holds for a shot that plays at speed 1 on every frame; sound is refused, with the reason,
    for a shot at another speed, a reversed or a held one, a shot with generated in-betweens, a title, an
    adjustment and a shot that shows a timeline (place the clip's sound as a shot of its own on a sound track
    instead). freezeFrame leaves the held frames silent. A shot of a sound track always has its sound. gain:
    decibels, from -96 to 24, 0 leaving the sound as it is, on every frame; it is a keyframed value (setKeyframe
    with value gain and a shot or a track; the value on a frame holds on the sample the frame starts on, and
    between two frames the decibels go evenly). A shot's gain and its track's add up. fadeIn, fadeOut: frames over
    which the shot's sound rises evenly from silence at its first sample and falls evenly to silence at its end;
    together at most the shot's length. A crossfade between two sound shots that touch is setTransition with the
    kind crossfade on the later one: over its frames the earlier sound, going on beyond its end, is multiplied by
    sqrt(1 - p) and the later one, starting before its start, by sqrt(p), p being the transition's progress, so
    their powers add up to one; a picture transition does the same to its two shots' own sound. What is left out
    stays. mixPicture shows the result; checkTimeline names a shot with sound on whose source has none."""
    return edited("setSound", projectFolder, timeline, lambda cut: timelineEdits.setSound(cut, shot, track, on,
      optionalTime(gain), fadeIn, fadeOut))

  @server.tool()
  def setMix(projectFolder: str, songGain: str | None = None, duckUnder: list[str] | None = None,
      duckBy: str | None = None, duckFall: int | None = None, duckRise: int | None = None, loudness: str | None = None,
      truePeak: str | None = None, timeline: str = "main") -> dict:
    """Sets what the mix does with the song and with its own level; what is left out stays. songGain: the song's
    gain in decibels on every frame, -96 to 24 (a keyframed value: setKeyframe with value songGain and neither shot
    nor track, on frames of the timeline). duckUnder: the tracks under whose shots the song ducks (sound tracks, or
    picture tracks for their shots whose own sound is on); an empty list takes the ducking off. The rule: under
    every such shot the song is down by duckBy decibels (12 unless given); it falls there evenly, in decibels,
    over the duckFall frames before the shot's first sample (a quarter of a second unless given), so that it is
    already down when the shot starts, and rises again over the duckRise frames after the shot's last sample (half
    a second); where several shots are near, the deepest counts. What triggers it is the shot's frames on the
    timeline, not the level of what is heard, so the same edit always gives the same mix. loudness: a target for
    the whole cut's integrated loudness in LUFS, -70 to 0 (-14 is what music streaming plays at, -23 what European
    broadcast asks for), or none to take it off. With a target, ffmpeg's ebur128 measures the whole cut's mix, and
    every sample of every render and preview is multiplied by one gain: the target less the measured loudness, or
    less where that would lift the true peak above truePeak, decibels of full scale (-1 unless given). Nothing
    else is done to the dynamics: there is no limiter and no compressor. mixPicture shows the mix and gives the
    measured loudness, true peak and gain; checkTimeline names the frames where the mix goes beyond full scale."""
    def mixed(cut):
      if songGain is None and duckUnder is None and duckBy is None and duckFall is None and duckRise is None and (
          loudness is None and truePeak is None):
        raise ProjectError("give what to set: songGain, the ducking (duckUnder, duckBy, duckFall, duckRise) or the "
          "loudness (loudness, truePeak)")
      return timelineEdits.setMix(cut, optionalTime(songGain), duckUnder, optionalTime(duckBy), duckFall, duckRise,
        False if loudness == "none" else optionalTime(loudness), optionalTime(truePeak))
    return edited("setMix", projectFolder, timeline, mixed)

  def pointsOf(curve):
    if curve is None:
      return None
    if any(not isinstance(point, list) or len(point) != 2 for point in curve):
      raise ProjectError("a curve is a list of points, each [in, out] in levels from 0 to 255")
    return [[parseTime(level) for level in point] for point in curve]

  def tableOf(folder, lut):
    """The colour table a .cube file is set as: where it lies, and what it holds now."""
    if lut is None:
      return None
    if lut == "none":
      return False
    if not os.path.isfile(lut):
      raise ProjectError(f"{lut} is not a file; lut is the full path of a .cube file, or none to take the table off")
    shotColour.readCube(lut)
    sha256, size = tools.cache.contentOf(lut)
    return timelineModel.ColourTable(file=roots.referenceFor(folder, lut), sha256=sha256, size=size)

  def wheel(levels):
    """The three numbers of a wheel, given as one for all or as one for red, green and blue."""
    if len(levels) not in (1, 3):
      raise ProjectError(f"lift, gamma and gain are each one number, or three for red, green and blue, got {len(levels)}")
    return [parseTime(level) for level in (levels if len(levels) == 3 else levels * 3)]

  @server.tool()
  def setColour(projectFolder: str, shot: int | None = None, track: str | None = None, exposure: str | None = None,
      contrast: str | None = None, saturation: str | None = None, warmth: str | None = None, tint: str | None = None,
      hue: str | None = None, vibrance: str | None = None, highlights: str | None = None, shadows: str | None = None,
      lift: list[str] | None = None, gamma: list[str] | None = None, gain: list[str] | None = None,
      curves: dict[str, list[list[str]] | None] | None = None, smooth: bool | None = None, lut: str | None = None,
      grade: str | None = None, greyAt: list[str] | None = None, balance: bool = False, reset: bool = False,
      timeline: str = "main") -> dict:
    """Sets colour settings of a shot or of a whole track (give exactly one of shot and track); what is left out
    stays as it is, or with reset goes back to changing nothing. A shot's settings change its own picture; a
    track's change the picture of every shot on it, after the shot's own; the settings of an adjustment (a shot
    placed with adjustment: true) change the frame as the layers below it have built it, where its masks leave it
    and at its opacity. They work on R'G'B' at full range, each channel as x from 0 to 1, in this order,
    nothing cut off in between, with y = 0.2126 red + 0.7152 green + 0.0722 blue: curves; warmth (-4 to 4): red up
    and blue down, 19 percent at 1; tint (-4 to 4): towards magenta, below 0 towards green; exposure (-8 to 8), stops
    of light; shadows (-1 to 1): the dark parts opened or closed, black and white staying; highlights (-1 to 1): below
    0 brings back what lies at and beyond white, the lower half untouched; contrast (0 to 8) about the middle level;
    lift, gamma, gain: each one number, or three for red, green and blue: lift (-1 to 1, 0) moves the dark end and
    leaves white, gain (0 to 8, 1) the bright end and leaves black, gamma (0.1 to 10, 1) the middle, so a colour in
    the shadows is a lift such as ["0", "0.02", "0.05"]; hue (-180 to 180): every colour turned by degrees at its
    brightness; saturation (0 to 8); vibrance (-1 to 4): saturation for what is pale, least for what is colourful
    already; the ranges of setColourRange; the result brought into 0 to 1; then lut. Each number is a keyframed value:
    setKeyframe with its name, a wheel's as gain.red, and a shot or a track; here each is set to one number on every
    frame. curves:
    {"master": points, "red": points, "green": points, "blue": points}, any of the four, each two to 64 points
    [in, out] in levels from 0 to 255 in rising order of in, joined by straight lines, or with smooth by a smooth
    curve through them that makes no hump of its own, and flat beyond the first
    and the last; a channel goes through its own curve and then the master; null for a curve makes it the
    straight line again. grade: the name of a grade of the project (setGrade), whose settings then apply before these,
    now and whenever it is changed; none takes it off. greyAt, for a shot: [x, y] or [x, y, frame], a place of the
    frame that should be grey: the gain that makes it so, its brightness kept, is measured there (the mean of 16 by
    16 pixels) and set. balance: the same by measurement alone, from the palest twentieth of the shot's pixels, refused
    where the shot holds no grey to go by; both return balancedBy. lut: the full path of a .cube file (a 1D table, or a 3D table of up to 129 a side), in
    the project or under a media root; it is known by its content from then on, and a file that holds other
    content stops a render; none takes it off. The README lists the formulas. colourPicture shows a shot with and without its settings beside its
    neighbours, with scopes."""
    def balancing(folder):
      if greyAt is None and not balance:
        return None
      if shot is None or gain is not None or (greyAt is not None and balance):
        raise ProjectError("greyAt and balance measure a shot's own picture and set its gain: one of the two goes with a "
          "shot, and without gain")
      return colourReview.balanceOf(context(folder), timeline, shot, numbers(greyAt))
    balanced = inProject("setColour", projectFolder, balancing)

    def coloured(cut):
      folder = checkedProjectFolder(projectFolder)
      given = {name: parseTime(number) for name, number in (("exposure", exposure), ("contrast", contrast),
        ("saturation", saturation), ("warmth", warmth), ("tint", tint), ("hue", hue), ("vibrance", vibrance),
        ("highlights", highlights), ("shadows", shadows)) if number is not None}
      wheels = {name: wheel(levels) for name, levels in (("lift", lift), ("gamma", gamma), ("gain", gain)) if levels is not None}
      if balanced is not None:
        wheels["gain"] = balanced[0]
      if not (given or wheels or curves or smooth is not None or lut is not None or grade is not None or reset):
        raise ProjectError("give a number, a wheel, curves, a lut, a grade, greyAt or balance to set, or reset")
      if grade is not None and grade != "none":
        colourGrades.gradeNamed(folder, grade)
      return timelineEdits.setColour(cut, shot, track, given, {name: pointsOf(curve) for name, curve in
        (curves or {}).items()}, tableOf(folder, lut), reset, wheels, smooth, False if grade == "none" else grade)
    result = edited("setColour", projectFolder, timeline, coloured)
    return {**result, **({} if balanced is None else {"balancedBy": {**balanced[1],
      "gain": [formatTime(level) for level in balanced[0]]}})}

  @server.tool()
  def setColourRange(projectFolder: str, shot: int | None = None, track: str | None = None, range: int | None = None,
      at: list[str] | None = None, hue: str | None = None, hueWidth: str | None = None,
      saturations: list[str] | None = None, brightnesses: list[str] | None = None, softness: str | None = None,
      exposure: str | None = None, warmth: str | None = None, tint: str | None = None, turn: str | None = None,
      saturation: str | None = None, off: bool = False, timeline: str = "main") -> dict:
    """Changes one range of colour of a shot's or a track's picture alone, as part of its colour settings: skin, a sky,
    one costume. Without range a new one is made and its number returned as range; with it that one is changed, and
    what is left out stays. Which colours lie in it: at, for a shot, [x, y] or [x, y, frame]: a place of the frame
    whose colour the range is laid about, in the picture before its settings (its hue within 40 degrees in all, its
    saturation and brightness within 0.3 either way), returned as pickedColour; or by numbers, which stand over what
    at gives: hue, the middle in degrees (0 red, 60 yellow, 120 green, 240 blue), and hueWidth, how many degrees
    across (360 for every hue); saturations and brightnesses, the lowest and the highest of each, 0 to 1 (saturation is
    (max - min) / max of the three channels); softness, over how much beyond those bounds the change falls off, 0 to 1
    (0.1; of 180 degrees for the hue). What is done to them, each a keyframed value (setKeyframe with range1.exposure,
    range1.hue ...): exposure in stops, warmth, tint, turn (degrees by which their hue is turned) and saturation. A
    range works on the colours as the settings before it leave them, and ranges follow one another. off takes the
    range numbered off. For a shot the picture of what lies in the range is returned as picture (colourPicture with
    range makes it again): the shot before and after, the matte, white for what is wholly changed, and the shot with
    all else in grey. Look at the matte: a sky and a blue cloak of one hue are parted by a mask on an adjustment, not by
    a range."""
    made = []

    def ranged(cut):
      change = {name: parseTime(number) for name, number in (("exposure", exposure), ("warmth", warmth), ("tint", tint),
        ("hue", turn), ("saturation", saturation)) if number is not None}
      bounds = dict(found or {})
      bounds.update({name: parseTime(number) for name, number in (("hue", hue), ("hueWidth", hueWidth), ("softness", softness))
        if number is not None})
      bounds.update({name: numbers(levels) for name, levels in (("saturations", saturations), ("brightnesses", brightnesses))
        if levels is not None})
      if not off and not bounds and not change:
        raise ProjectError("say which colours lie in the range (at, hue, saturations, brightnesses) and what is done to them "
          "(exposure, warmth, tint, turn, saturation)")
      cut = timelineEdits.setColourRange(cut, shot, track, range, bounds, change, off)
      held = timelineEdits.owner(cut, shot, track)[0].colour.ranges
      made[:] = [None if off else range or len(held)]
      return cut

    def pick(folder):
      if at is None:
        return None, None
      if shot is None or off:
        raise ProjectError("at takes the range's colours from a shot's own picture: it goes with a shot, and not with off")
      picked = colourReview.pickedColour(context(folder), timeline, shot, numbers(at))
      return picked, colourReview.rangeAbout(picked)
    picked, found = inProject("setColourRange", projectFolder, pick)
    result = edited("setColourRange", projectFolder, timeline, ranged)
    picture = None if shot is None or off else inProject("setColourRange", projectFolder, lambda folder:
      colourReview.colourPicture(context(folder), timeline, shot, None, None,
      min(480, timelineModel.loadTimeline(folder, timeline).width), None, made[0])["file"])
    return {**result, "range": made[0], **({} if picked is None else {"pickedColour": picked}),
      **({} if picture is None else {"picture": picture})}

  @server.tool()
  def setGrade(projectFolder: str, grade: str | None = None, fromShot: int | None = None, fromTrack: str | None = None,
      cube: bool = False, remove: bool = False, timeline: str = "main") -> dict:
    """Keeps a shot's or a track's colour settings as a grade of the project under a name (grades.json), which setColour
    with grade then gives to any shot or track of any timeline: they name it, so grading once more and keeping it under
    the same name regrades them all. fromShot, fromTrack: whose own settings become the grade, in place of what the
    name held; they stay on the shot as they are (setColour with reset and grade has it follow the grade instead).
    Settings with keyframes or that name a grade themselves are refused: a grade has no frames of its own and stands
    alone. cube: also writes the grade as a .cube file, a 3D table of 33 entries a channel that other programs read
    (grades/<name>.cube in the project), returned as cubeFile. remove: takes a grade off the project, refused while
    something names it. With nothing but the folder, or with a grade alone, nothing is written but a cube. Returns the
    grades by name with their settings, and usedBy."""
    def kept(folder):
      if grade is None:
        if fromShot is not None or fromTrack is not None or cube or remove:
          raise ProjectError("name the grade: grade")
      elif remove:
        if fromShot is not None or fromTrack is not None or cube:
          raise ProjectError("remove takes a grade off and goes with its name alone")
        colourGrades.removeGrade(folder, grade)
      elif fromShot is not None or fromTrack is not None:
        owned, _ = timelineEdits.owner(timelineModel.loadTimeline(folder, timeline), fromShot, fromTrack)
        colourGrades.setGrade(folder, grade, owned.colour)
      else:
        colourGrades.gradeNamed(folder, grade)
      grades = colourGrades.loadGrades(folder)
      written = {} if not cube or remove else {"cubeFile": colourReview.writeCube(context(folder), grade)}
      return {"grades": {name: timelineEdits.describedColour(colour) for name, colour in grades.items()}, **written,
        **({} if grade is None or remove else {"usedBy": colourGrades.usedBy(folder, grade)})}
    return inProject("setGrade", projectFolder, kept)

  @server.tool()
  def matchColour(projectFolder: str, toShot: int, shot: int | None = None, track: str | None = None,
      method: str = "meanAndSpread", frames: int = 5,
      frame: int | None = None, toFrame: int | None = None, region: list[str] | None = None,
      toRegion: list[str] | None = None, timeline: str = "main") -> dict:
    """Matches a shot's colour to another shot's by measurement, and writes the result into the shot's colour
    settings as curves, in place of whatever settings it had, where setColour can read and change them. Both
    shots are measured as their transform places them in the frame, in R'G'B' at full range, every pixel weighed
    by the alpha it is laid on with (so a masked shot is measured through its mask): shot without its own colour
    settings, toShot with them, neither with its track's (two shots of one track get the same from it). frames:
    how many frames spread evenly over each shot are measured (5); or frame and toFrame: the one frame of the
    timeline to measure of each. region, toRegion: [left, top, width, height], a rectangle of the frame in its
    pixels to measure inside, as the sky or a face that both shots hold; left out, the whole frame. method: mean
    (per channel every level is moved by toMean - mean: the safe match from a region that holds a narrow range of
    levels, whose spread says little about the rest of the frame), meanAndSpread (taken when left out: per channel the straight line that gives the shot the mean and the standard deviation of
    toShot: out = toMean + (in - mean) * toSpread / spread, a slope held from 1/16 to 16) or quantiles (per
    channel the curve through the levels below which 1, 5, 10, 25, 50, 75, 90, 95 and 99 percent of each shot's
    pixels lie, carried on to 0 and 255: a histogram match, which also follows a different tone curve and fits
    two shots of the same things; shots of different things are better matched by meanAndSpread, or inside a
    region), tone (the line of meanAndSpread from the two pictures' brightness alone, the same for red, green and
    blue: the shot gets toShot's lightness and contrast and keeps its own colour balance, which is the match
    for pictures of different places, as where a painted still meets a clip; a per-channel match there tints
    greys) or measure (nothing is written: both shots are measured as they render now, the shot with its own
    settings, and asItRenders holds the shot's mean, spread and distance from toShot: the look before a match, to
    see by the measured picture that two regions hold the same thing, and the check after one). Returns reference (the mean and spread toShot has), before and after (the shot's mean and spread
    per channel, and distance: how far its colours are from toShot's in levels, the mean distance between the
    levels at which equal shares of the two pictures' pixels lie below, per channel and their mean; after is
    measured from the shot as it then renders), the curves written, and measured: a picture of the first frame
    measured of each shot, cut to its region, side by side: Read it to see that the two measures were taken from
    the same things. colourPicture shows the result. track, in place of shot: every shot of the track that shows a
    picture is so matched to toShot, one after another, and the result gives each one's distance before and after;
    look at them all with cutContactSheet: shots of different things are not made alike by one reference."""
    def matched(folder):
      project = context(folder)
      if (shot is None) == (track is None):
        raise ProjectError("give exactly one of shot and track: what is matched to toShot")
      if track is not None:
        cut = timelineModel.loadTimeline(folder, timeline)
        held = cut.track(track)
        others = [] if cut.isSoundTrack(held) else [entry.shot for entry in held.entries if entry.shot != toShot
          and entry.activeTake.showsMedia]
        if not others or frame is not None:
          raise ProjectError(f"track {track} holds no other shot with a picture to match" if not others else
            "frame names one frame of one shot; a whole track is measured over frames of each")
        found = []
        for other in others:
          _, report = colourReview.matchColour(context(folder), timeline, other, toShot, method, frames, None, toFrame,
            numbers(region), numbers(toRegion))
          found.append({"shot": other, **({"before": report["before"]["distance"], "after": report["after"]["distance"]}
            if method != "measure" else {"asItRenders": report["asItRenders"]["distance"]}), "measured": report["measured"]})
        return {"timeline": timeline, "toShot": toShot, "method": method, "matched": found}
      (before, after), report = colourReview.matchColour(project, timeline, shot, toShot, method, frames, frame, toFrame,
        numbers(region), numbers(toRegion))
      return {"timeline": timeline, **report, **timelineEdits.changesBetween(before, after)}
    return inProject("matchColour", projectFolder, matched)

  @server.tool()
  def correctDrift(projectFolder: str, shot: int, still: str | None = None, toShot: int | None = None,
      region: list[str] | None = None, toRegion: list[str] | None = None, method: str = "tone", measure: bool = False,
      off: bool = False, tileWidth: int = 320, timeline: str = "main") -> dict:
    """Corrects a clip whose colour, brightness or contrast slides away over its length, as generated clips do that
    start on style and leave it: with shot alone, every frame is brought back to the clip's own start. Every frame is
    measured as 16 by 9 tiles, each held against itself at the start, and the line per channel that most of them
    agree on is taken, so a figure that enters or a light in one part of the picture is not taken for drift; along the
    clip the correction is straight between a few knots a second apart, fitted to the frames that agree, so a flash
    bends nothing and it cannot pulse. It is written as ordinary keyframes of the shot's lift and gain (lift.red to
    gain.blue, in place of the wheels the shot held), which readValueCurve reads and setKeyframe changes. A clip whose
    camera travels far shows other things than at its start, which is no drift: give a region, or judge the picture.
    still, a logged still such as a style frame, or toShot: what the clip's start is brought to on top, by one line for
    the whole shot: method tone (taken: lightness and contrast, the colour balance kept, for pictures of different
    things) or meanAndSpread (each channel). region: [left, top, width, height] of the timeline's frame to measure in;
    toRegion the same of the still's own pixels or of toShot's frame. measure: writes nothing. off: takes the
    correction, the shot's wheels, off again. analyseSource gives a whole clip's drift in levels. Returns drift, how
    far the shot strays from its start at its worst in levels before and after, by channel at the last frame, the
    knots, and a picture: the clip's colour over time as it is and corrected, beside the still, over frames from along
    the shot without and with the correction."""
    def corrected(folder):
      if off:
        if still is not None or toShot is not None or region is not None or toRegion is not None or measure:
          raise ProjectError("off takes the correction off and goes with the shot alone")
        before, after = context(folder).editTimeline(timeline, lambda cut: colourDrift.setWheels(cut, shot, None))
        return {"timeline": timeline, **timelineEdits.changesBetween(before, after)}
      return shortened(colourDrift.correctDrift(context(folder), timeline, shot, still, toShot, numbers(region),
        numbers(toRegion), method, measure, tileWidth))
    return inProject("correctDrift", projectFolder, corrected)

  @server.tool()
  def setLook(projectFolder: str, look: str, shot: int | None = None, track: str | None = None, amount: str | None = None,
      threshold: str | None = None, radius: str | None = None, blend: str | None = None, size: str | None = None,
      seed: int | None = None, softness: str | None = None, colour: str | None = None, tolerance: str | None = None,
      despill: str | None = None, colourAt: list[str] | None = None, off: bool = False,
      timeline: str = "main") -> dict:
    """Gives a shot or a whole track a look (give exactly one of shot and track), or changes one it has: what is
    left out stays as it is, and for a look that was not there is what makes it look like itself on this timeline,
    so look alone is enough. A shot's looks change its own picture; a track's change the picture of every shot on
    it, after the shot's own; those of an adjustment (placeShot with adjustment true) change the frame as the
    layers below it built it, where its masks leave it and at its opacity, which is how a look is laid over a
    whole stretch of a cut. Lengths are pixels of the timeline's frame. look, with the numbers it takes:
    blur: amount, the standard deviation of a Gaussian blur (a sixtieth of the frame's height).
    sharpen: amount, how many times the difference from a slightly blurred picture is added back (0.5).
    glow: what lies above threshold of full scale (0.6) in each channel, times amount (0.6, up to 4), blurred by
    radius (a thirty-sixth of the frame's height) and laid back on the picture by blend, screen (taken) or add.
    grain: film grain of amount levels standard deviation (3.7) added to red, green and blue alike, in grains of
    size pixels (1 at 1080 lines), another on every frame, decided by seed (1) and the timeline's frame number
    alone, so a frame has the same grain in every render, piece and picture.
    vignette: darkens towards the corners by amount (0.4) of the level, half of that at radius (0.8: 0 is the
    frame's centre, 1 its corners), over softness (0.6) of that distance.
    chromaKey: takes away what is of colour (#RRGGBB; #00FF00) by its hue and saturation whatever its brightness:
    wholly within tolerance of it, coming back over softness beyond, and takes the key's green or blue out of what
    stays by despill (1; 0 for none, and for a colour with more red than green and blue). In place of colour,
    colourAt [x, y] takes the colour from the shot's own picture: the mean of the 16 by 16 pixels of the frame
    about that point on the shot's middle frame, or with [x, y, frame] on that frame of the timeline, returned as
    pickedColour; grabCutFrame with grid gives the point. Tolerance and softness are distances in the colour plane,
    and left out they follow from the colour: 0.36 and 0.24 of how far it lies from grey (0.15 and 0.1 for pure
    green, less for a dark or pale colour), so that greys stay. lumaKey: takes away what is as bright as colour (#000000, so the
    dark; #FFFFFF takes the bright), within tolerance (0.1) and softness (0.1) of full scale.
    Five looks clean a clip: they work on the clip's own frames before anything else, for a shot that shows a logged
    clip or for a track whose shots do, each by an amount that stays over the shot: denoise (amount: the noise's
    standard deviation in levels; left out for a shot it is measured from the clip and returned as measuredNoise,
    and a clip with too little to matter is refused; what stands still is meaned over nine frames, then the rest is
    smoothed within the frame, drawn lines being kept), deband (steps of up to amount levels in slow gradients, 3),
    deblock (what hard compression left, 2), lines (drawn lines sharpened by amount, 1.2, flat colour and its noise
    untouched), deflicker (the share of the clip's pulse in brightness taken out, 1). analyseSource says which of
    them a clip needs. A key becomes part of
    the layer's alpha before its colour settings, like a mask, so a keyed shot hides nothing below it; an
    adjustment has no picture to key. The order is key, colour settings, blur, sharpen, glow, vignette, grain,
    then masks and opacity. off true takes the named look off; the look none takes every look off. Each number is
    a keyframed value: setKeyframe with value blur, sharpen, glow.strength, glow.threshold, glow.radius,
    grain.amount, vignette.amount, vignette.radius, vignette.softness, key.tolerance, key.softness or key.despill
    and a shot or a track (a shot's on its own frames, a track's on the timeline's). The README states each look's
    formula. lookPicture shows a shot without and with its looks, and a
    key as a matte; shakeShot writes a camera shake."""
    def pick(folder):
      if colour is not None or shot is None or look != "chromaKey":
        raise ProjectError("colourAt takes a chroma key's colour from a shot's own picture: it goes with a shot and "
          "the look chromaKey, in place of colour")
      return colourReview.pickedColour(context(folder), timeline, shot, numbers(colourAt))
    picked = None if colourAt is None else inProject("setLook", projectFolder, pick)

    def measuredNoise(folder):
      if off or amount is not None or shot is None or look != "denoise":
        return None
      entry = timelineModel.loadTimeline(folder, timeline).located(shot)[1]
      if entry.activeTake.source is None or (entry.look.clean is not None and entry.look.clean.denoise):
        return None
      noise = clipCondition.conditionOf(context(folder), entry.activeTake.source).noise
      if noise < clipCondition.helped["denoise"][1]:
        raise ProjectError(f"{entry.activeTake.source} has a noise of {formatTime(noise)} levels, too little for a "
          "denoise to help: it would only soften what is drawn; amount sets one all the same")
      return noise
    noise = inProject("setLook", projectFolder, measuredNoise)

    def looked(cut):
      given = {name: parseTime(number) for name, number in (("amount", amount), ("threshold", threshold),
        ("radius", radius), ("size", size), ("softness", softness), ("tolerance", tolerance), ("despill", despill))
        if number is not None}
      given.update({name: said for name, said in (("blend", blend), ("seed", seed), ("colour", picked or colour))
        if said is not None})
      if noise is not None:
        given["amount"] = noise
      return timelineEdits.setLook(cut, shot, track, look, given, off)
    result = edited("setLook", projectFolder, timeline, looked)
    return {**result, **({} if picked is None else {"pickedColour": picked}),
      **({} if noise is None else {"measuredNoise": formatTime(noise)})}

  @server.tool()
  def shakeShot(projectFolder: str, shot: int, amount: str | None = None, rotation: str | None = None,
      period: int | None = None, seed: int = 1, firstFrame: int | None = None, lastFrame: int | None = None,
      cover: bool = True, timeline: str = "main") -> dict:
    """Writes a camera shake into a shot as ordinary keyframes of its positionX, positionY and rotation, on top of
    whatever those held (a push-in stays a push-in), so every tool that reads or edits keyframes works on it.
    amount: how far the picture moves each way, in pixels of the timeline's frame (a 120th of the frame's height
    when left out). rotation: how far it turns each way, in degrees (0.25; 0 for none). period: the frames from one
    knot of the shake to the next (a sixth of a second): a short period is a fast shake. At knot j, on frame
    firstFrame + j * period of the shot and on lastFrame, each of the three is out by its reach times a number
    from -1 to 1 in thousandths that seed, the axis and j decide (the first four bytes of the SHA-256 of
    "reelwright shake <seed> <x, y or turn> <j>" as a whole number, modulo 2001, less 1000, over 1000), and
    between two knots it goes from one to the other by easeInOut; the same seed gives the same shake. firstFrame,
    lastFrame: the frames of the shot it runs over, the whole shot when left out; where it starts or ends inside
    the shot it does so at rest. A value that was a number gets a keyframe a knot; one that was keyframed gets a
    keyframe on every frame, each what it held there plus the shake. cover (taken): the shot's scale is multiplied
    by the factor, returned as scaledBy, at which a picture that filled the frame still fills it however the shake
    moves and turns it; without it the frame's edges show black. setKeyframe without a frame makes a value a
    number again, which takes its shake off. shotMotionStrip shows the result."""
    factor = []

    def shaken(cut):
      reach = Fraction(cut.height, 120) if amount is None else parseTime(amount)
      turn = Fraction(1, 4) if rotation is None else parseTime(rotation)
      shaking = timelineEdits.shakeShot(cut, shot, reach, turn, max(1, int(cut.frameRate / 6 + Fraction(1, 2)))
        if period is None else period, seed, firstFrame, lastFrame, cover)
      factor[:] = [timelineEdits.shakeCover(cut, reach, turn) if cover else Fraction(1)]
      return shaking
    result = edited("shakeShot", projectFolder, timeline, shaken)
    return {**result, "scaledBy": formatTime(factor[0])}

  @server.tool()
  def readValueCurve(projectFolder: str, value: str, shot: int | None = None, track: str | None = None,
      firstFrame: int | None = None, lastFrame: int | None = None, timeline: str = "main") -> dict:
    """A keyframed value of a shot or a track (or, with neither, songGain) as numbers: its keyframes, and under values its exact value on every
    frame from firstFrame to lastFrame, with the same as decimals. The frames are the ones the value's keyframes
    count: a shot's own from its first (the whole shot when left out), the timeline's for a track (the whole cut).
    At most 2000 frames a call."""
    return inProject("readValueCurve", projectFolder, lambda folder: cutReview.valueCurve(context(folder), timeline,
      shot, track, value, firstFrame, None if lastFrame is None else lastFrame + 1))

  @server.tool()
  def readShotTime(projectFolder: str, shot: int, firstFrame: int | None = None, lastFrame: int | None = None,
      timeline: str = "main") -> dict:
    """What a shot's active take shows on each of its frames from firstFrame to lastFrame, counted from the shot's
    first frame (the whole shot when left out; at most 2000 a call): speeds (the speed on the frame), sourceTimes
    (exact) and sourceFrames (the frame of the source on screen at that time), and for a shot with generated
    in-betweens isSourceFrame, false where the frame is a generated picture."""
    return inProject("readShotTime", projectFolder, lambda folder: cutReview.shotTimes(context(folder), timeline, shot,
      firstFrame, None if lastFrame is None else lastFrame + 1))

  @server.tool()
  def placeShot(projectFolder: str, track: str, length: int | None = None, source: str | None = None, start: int | None = None,
      atSongTime: str | None = None, sourceIn: str | None = None, synced: bool = False, speed: str | None = None,
      sourceOut: str | None = None, mode: str = "place", ripple: str = "track", take: str = "a",
      nestedTimeline: str | None = None, adjustment: bool = False, colour: str | None = None,
      untilSongTime: str | None = None, timeline: str = "main") -> dict:
    """Puts a new shot on a track and returns its number as shot. start: its first frame, or atSongTime: a time of
    the song, the frame starting nearest which is its first (give exactly one). length: frames; or, in its place,
    untilSongTime: a time of the song, the frame starting nearest which is the first frame after the shot, so a
    shot placed from a plan's in and out times needs no frame arithmetic and meets the next one placed from that
    time; with both left out for a
    logged clip or sound, the shot runs to its source's end, from sourceIn or, with that left out too, from the
    source's start: the whole clip or the whole sound. On a sound track (addTrack with
    kind sound) the shot plays the sound of source, a logged sound file or clip, and shows nothing. source: a logged
    clip with video, or a logged still, whose one frame fills a shot of any length (at speed 1, whatever its
    sourceIn: a still has no head, and its shot trims at its start as freely as at its end); or, in its place,
    nestedTimeline: another timeline of the project, shown as if it were a clip: its frames are that timeline's
    frames as a render has them (black where it has no shot, opaque, without its sound), at its own frame rate and
    size, sourceIn being a time of it from 0 to its length. It is compiled into the same render from the original
    clips, so a change of that timeline shows here at the next render; a timeline that shows itself, directly or
    through others, is refused. Or adjustment: true, in place of both: a shot with no picture of its own, whose
    colour settings (setColour) are applied to the frame as the layers below it have built it, where its masks
    leave it, at its opacity and by its blend mode; it goes without sourceIn, speed and transform. Or colour:
    #RRGGBB, in place of all three: a shot of that one colour, every pixel of the frame, opaque (white to end on,
    black, a flash), a layer like any other that fades by its opacity, takes masks, a blend mode and a transform
    and comes in by a transition; it needs its length. sourceIn: the
    source time shown on the shot's first frame, the source's start (0) when left out; or synced: true for a
    take that follows the song by the clip's measured sync offset (not both). speed: source seconds per
    timeline second, such as "0.5" or "8/5", 1 when left out, 0 for a held picture, below 0 for backwards; or
    sourceOut: the source time the shot stops short of, which sets the speed that fits sourceIn to sourceOut into
    the shot's frames. Frame k of the shot shows the source frame on screen at sourceIn + k * speed / frameRate.
    mode: place (the frames must be free), overwrite (what is there gives way: covered shots go, shots across an
    edge are trimmed, a shot across the whole range is split around it), or insert (everything from start on moves
    later by length; a shot across start is split there). ripple: track or all, which tracks an insert moves. take:
    the name of the shot's first take. The shot starts with opacity 1, its track's blend mode and no transform. A
    source without a picture, or one that has no frame for one of the shot's frames, is refused."""
    def placed(cut):
      first, own = startFrame(cut, start, atSongTime), adjustment or colour is not None
      if untilSongTime is not None:
        if length is not None:
          raise ProjectError("a shot's end is given by length or by untilSongTime, not both")
        frames = startFrame(cut, None, untilSongTime) - first
        if frames < 1:
          raise ProjectError(f"the frame that starts nearest {untilSongTime} of the song is frame {first + frames}, and "
            f"the shot starts on frame {first}: untilSongTime lies at least a frame after the shot's start")
      elif length is None and (sourceOut is not None or synced or nestedTimeline is not None or own):
        raise ProjectError("length may be left out for a logged clip or sound, which then runs to its source's end; "
          "a shot with a sourceOut, a synced take, a timeline, a colour or an adjustment needs its length in frames, "
          "or untilSongTime")
      # A shot given no place in its source starts at the source's start.
      startsAt = "0" if sourceIn is None and not synced and not own else sourceIn
      if untilSongTime is None:
        frames = length if length is not None else wholeLength(checkedProjectFolder(projectFolder), cut, track, source,
          startsAt, speed)
      return timelineEdits.placeShot(cut, track, first, frames, takeFrom(take, source,
        startsAt, synced, nestedTimeline, adjustment, colour), placedSpeed(cut, frames, startsAt, speed, sourceOut), mode, ripple)
    return edited("placeShot", projectFolder, timeline, placed, lambda before: {"shot": before.nextShot})

  @server.tool()
  def removeShot(projectFolder: str, shot: int, closeGap: bool = False, ripple: str = "track",
      timeline: str = "main") -> dict:
    """Removes a shot. closeGap: later shots move earlier by its length (on its track, or on all with ripple
    all); without it the frames stay empty."""
    return edited("removeShot", projectFolder, timeline,
      lambda cut: timelineEdits.removeShot(cut, shot, closeGap, ripple))

  @server.tool()
  def trimShot(projectFolder: str, shot: int, edge: str, frames: int, mode: str = "trim", ripple: str = "track",
      timeline: str = "main") -> dict:
    """Moves one edge of a shot by frames (positive is later). edge: start or end. mode: trim (nothing else moves, so
    lengthening needs free frames), ripple (the shot changes length and everything after it moves to match; its own
    first frame stays), or roll (the shot touching that edge gives or takes the frames, so only the cut moves). The
    picture on every frame the shot keeps stays the same."""
    return edited("trimShot", projectFolder, timeline,
      lambda cut: timelineEdits.trimShot(cut, shot, edge, frames, mode, ripple))

  @server.tool()
  def slipShot(projectFolder: str, shot: int, by: str, take: str | None = None, timeline: str = "main") -> dict:
    """Shows a different stretch of the source in the same slot: moves a take's sourceIn by a source time (negative
    is earlier). take: which take, the active one when left out. A synced take cannot slip."""
    return edited("slipShot", projectFolder, timeline, lambda cut: timelineEdits.slipShot(cut, shot, take, parseTime(by)))

  @server.tool()
  def slideShot(projectFolder: str, shot: int, frames: int, timeline: str = "main") -> dict:
    """Moves a shot by frames between its neighbours without changing what it shows: a shot touching it gives or
    takes the frames at that edge, and where there is a gap the gap does."""
    return edited("slideShot", projectFolder, timeline, lambda cut: timelineEdits.slideShot(cut, shot, frames))

  @server.tool()
  def moveShot(projectFolder: str, shot: int, start: int | None = None, atSongTime: str | None = None,
      track: str | None = None, timeline: str = "main") -> dict:
    """Moves a shot to another first frame (start, or the frame nearest atSongTime) and, when given, another track.
    The frames it lands on must be free."""
    return edited("moveShot", projectFolder, timeline,
      lambda cut: timelineEdits.moveShot(cut, shot, startFrame(cut, start, atSongTime), track))

  @server.tool()
  def splitShot(projectFolder: str, shot: int, frame: int, timeline: str = "main") -> dict:
    """Cuts a shot in two at a timeline frame inside it. The earlier half keeps the shot's number; the later half,
    which starts on that frame, is a new shot with the same takes, its number returned as newShot. Every frame
    shows what it showed before."""
    return edited("splitShot", projectFolder, timeline, lambda cut: timelineEdits.splitShot(cut, shot, frame),
      lambda before: {"newShot": before.nextShot})

  @server.tool()
  def setShotSpeed(projectFolder: str, shot: int, speed: str | None = None, sourceOut: str | None = None,
      timeline: str = "main") -> dict:
    """Plays a shot's source at one speed on every frame, in the same frames; what each take shows on the shot's
    first frame stays, and whatever keyframes the speed had go. speed: source seconds per timeline second: "0.5" is
    half speed, "0" holds the first frame's picture for the whole shot (a freeze), and a speed below 0 plays the
    source backwards from that picture; or sourceOut: the source time the shot stops short of, which sets the speed
    that fits the active take from its sourceIn to there into the shot's frames, backwards when sourceOut lies
    before sourceIn (give exactly one). Frame k of a shot shows the source time of frame k - 1 plus the speed on
    frame k - 1 over the frame rate; a speed that changes over the shot (a speed ramp) is keyframed with setKeyframe
    and the value speed, and readShotTime gives the source time and frame on every frame. A source time before the
    clip's start or at or after its end on any frame is refused. A shot with a synced take plays at speed 1."""
    return edited("setShotSpeed", projectFolder, timeline, lambda cut: timelineEdits.setShotSpeed(cut, shot,
      optionalTime(speed), optionalTime(sourceOut)))

  @server.tool()
  def reverseShot(projectFolder: str, shot: int, timeline: str = "main") -> dict:
    """Plays a shot's frames in the opposite order, in the same frames of the timeline: its speed changes sign and
    every take starts on the source time the shot ended on, so the picture of its last frame is now on its first.
    For a shot at one speed; a keyframed speed is turned round by its keyframes. A shot with a synced take is
    refused."""
    return edited("reverseShot", projectFolder, timeline, lambda cut: timelineEdits.reverseShot(cut, shot))

  @server.tool()
  def freezeFrame(projectFolder: str, shot: int, frame: int, frames: int, ripple: str = "track",
      timeline: str = "main") -> dict:
    """Holds the picture a shot shows on a frame of the timeline for frames frames before the shot goes on from
    it, as ordinary shots: the shot is split at frame (unless that is its first), everything from there on moves
    later by frames (on its track, or on all with ripple all, where a shot of another track that lies across the
    frame is split there too), and a new shot of speed 0 fills the frames between with the source time that frame
    showed, placed, faded and blended as on that frame. Returns the new shot's number as freezeShot; the later
    half of the split shot takes the number after it. A shot with a synced take, and one with generated pictures
    between its frames, is refused. A stretch of one shot is held without splitting it by keyframes of its speed
    with the value 0."""
    return edited("freezeFrame", projectFolder, timeline, lambda cut: timelineEdits.freezeFrame(cut, shot, frame,
      frames, ripple), lambda before: {"freezeShot": before.nextShot})

  @server.tool()
  def setInBetweens(projectFolder: str, shot: int, kind: str, timeline: str = "main") -> dict:
    """Sets what a shot shows on a frame whose source time falls between two frames of its source, as in slow
    motion or on a timeline of a higher frame rate than the clip's. kind: none (the source frame on screen at that
    time, so frames repeat), blend (the two source frames either side mixed by how far between them the time lies)
    or motion (a picture ffmpeg's minterpolate makes by following what moves between the two frames). With blend
    and motion a frame whose source time is exactly a source frame's still shows that frame, proven by its
    checksum like every other; the pictures between are generated, not source frames: nothing proves their
    content, motion can tear or smear where things cross or change shape, and they are to be looked at
    (shotTimeStrip, cutFrameStrip). motion costs 0.65 to 1.4 s a frame of the shot for a clip of 1920 by 1080, in
    previews and pictures too. Needs a speed above 0 on every frame of the shot, or below 0 on every frame, and a
    clip stored in a planar YUV or grey format; a transition takes such a shot's source as it goes on, not a held
    frame."""
    return edited("setInBetweens", projectFolder, timeline, lambda cut: timelineEdits.setInBetweens(cut, shot, kind))

  @server.tool()
  def shiftShotsAfter(projectFolder: str, frame: int, frames: int, track: str | None = None,
      timeline: str = "main") -> dict:
    """Moves every shot that starts at or after a frame by frames (positive is later), on one track or, with track
    left out, on all. A move that would run into an earlier shot is refused."""
    return edited("shiftShotsAfter", projectFolder, timeline,
      lambda cut: timelineEdits.shiftAfter(cut, frame, frames, track))

  @server.tool()
  def setTransition(projectFolder: str, shot: int, kind: str, frames: int | None = None, place: str | None = None,
      easing: str | None = None, softness: str | None = None, pattern: str | None = None,
      outgoingHandle: str | None = None, incomingHandle: str | None = None, timeline: str = "main") -> dict:
    """Sets how a shot comes in from the shot that ends where it starts on its track: by a transition, in place of
    the cut or of the transition it had, or with the kind cut by a cut again, which takes its transition off and
    goes with no other argument. frames: how long a transition lasts. place: centred about the cut (taken when left
    out; of an odd number of frames the one more lies after it), endsAtCut or startsAtCut. Frame j of its n frames,
    counted from 0, lies at x = (j + 1) / (n + 1) of the way, so neither end is full: the frame before it is all the
    outgoing shot and the frame after it all the incoming one. easing: linear (taken when left out), easeIn (x * x),
    easeOut or easeInOut makes the progress p of x. kind: crossfade (the incoming picture at the
    opacity p over the outgoing one);
    dipToBlack, dipToWhite (to the colour over the first half of the way, and from it
    over the second half); wipeRight, wipeLeft, wipeDown, wipeUp (the incoming shot is uncovered by an edge that
    travels that way) and lumaWipe (the pixels switch in the order of the grey levels of pattern, a logged still
    stretched to the frame, dark first). softness, for a wipe, from 0 (a hard edge) to 1: the share of the way
    over which a pixel goes from one shot to the other. What is mixed is the frame as it stands up to this track
    with the outgoing shot on it and the same with the incoming shot on it, so each shot keeps its blend mode,
    opacity, transform and alpha, and the layers above lie on the result. The transition shows each shot beyond
    its own frames, the outgoing one after the cut and the incoming one before it: outgoingHandle and
    incomingHandle say what it shows there, source (its source going on at its own speed, which the clip must
    hold: left out, this is taken) or hold (its edge frame held). The transition's frames must lie inside its two
    shots. It goes where the cut goes (a roll, a slide, a ripple); an edit that would part its two shots or put
    another between them is refused until the kind cut takes it off; removing either shot takes it off."""
    def changed(cut):
      if kind == "cut":
        given = [name for name, said in (("frames", frames), ("place", place), ("easing", easing),
          ("softness", softness), ("pattern", pattern), ("outgoingHandle", outgoingHandle),
          ("incomingHandle", incomingHandle)) if said is not None]
        if given:
          raise ProjectError(f"the kind cut takes a shot's transition off and goes with nothing else, got {given}")
        return timelineEdits.removeTransition(cut, shot)
      if frames is None:
        raise ProjectError(f"a {kind} lasts a number of frames: give frames")
      return timelineEdits.setTransition(cut, shot, kind, frames, "centred" if place is None else place,
        "linear" if easing is None else easing, optionalTime(softness), pattern, outgoingHandle, incomingHandle)
    return edited("setTransition", projectFolder, timeline, changed)

  @server.tool()
  def addTake(projectFolder: str, shot: int, take: str, source: str | None = None, sourceIn: str | None = None,
      synced: bool = False, nestedTimeline: str | None = None, timeline: str = "main") -> dict:
    """Adds an alternate take to a shot without making it active. Each take has its own place in its own source
    (sourceIn, or synced), or in the timeline it shows in place of a source (nestedTimeline, as for placeShot); the
    shot's slot on the timeline and its speed belong to the shot, so every take fills the same frames, and a take
    whose source cannot fill them is refused."""
    return edited("addTake", projectFolder, timeline,
      lambda cut: timelineEdits.addTake(cut, shot, takeFrom(take, source, sourceIn, synced, nestedTimeline)))

  @server.tool()
  def setActiveTake(projectFolder: str, shot: int, take: str, timeline: str = "main") -> dict:
    """Makes another of a shot's takes the one that shows. Nothing else on the timeline moves. A take that cannot
    fill the shot's frames is not made active."""
    return edited("setActiveTake", projectFolder, timeline, lambda cut: timelineEdits.setActiveTake(cut, shot, take))

  @server.tool()
  def markTake(projectFolder: str, shot: int, take: str, rejected: bool, note: str, timeline: str = "main") -> dict:
    """Records a verdict on a take: rejected or not, with a note saying why. A rejected take stays on the shot; the
    active take cannot be the rejected one."""
    return edited("markTake", projectFolder, timeline,
      lambda cut: timelineEdits.markTake(cut, shot, take, rejected, note))

  @server.tool()
  def removeTake(projectFolder: str, shot: int, take: str, timeline: str = "main") -> dict:
    """Takes an alternate off a shot. The active take cannot be removed; make another active first."""
    return edited("removeTake", projectFolder, timeline, lambda cut: timelineEdits.removeTake(cut, shot, take))

  @server.tool()
  def measureSourceSync(projectFolder: str, source: str, minimumStrength: str = "0.2", minimumLead: str = "0.05") -> dict:
    """Measures where a clip sits against the project's song from the clip's own sound, and records it in the
    clip's library entry: songOffset, the song time at which the clip's first frame plays, to the sample at 48 kHz.
    Under measured, strength is how alike the clip's sound and that stretch of the song are (1 is the same sound at
    any loudness, 0 unrelated sound) and runnerUp the same for the best other place, at least 50 ms away; both are
    measured at 48 kHz. A place can be the answer when at least half of the clip's sound, or of the song's, lies on
    the other there, silence counting for nothing; places with less, down to an eighth, are still compared. A
    strength under minimumStrength, or one that leads runnerUp by less than minimumLead (a stretch the song
    repeats, or a place that cannot be the answer and is as alike), is refused with both places and numbers, and
    nothing is recorded: setSourceSync then records the offset a look or a listen settles. Synced takes of this
    source follow the song: frame f of the timeline shows the clip's frame on screen at (f - songStart) / frameRate
    - songOffset."""
    def measured(folder):
      entry = sourceSync.measureSourceSync(tools, roots, folder, source, parseTime(minimumStrength),
        parseTime(minimumLead))
      return {"name": source, **entry.model_dump(mode="json")["sync"]}
    return inProject("measureSourceSync", projectFolder, measured)

  @server.tool()
  def setSourceSync(projectFolder: str, source: str, songOffset: str) -> dict:
    """Records a stated sync offset in a clip's library entry: songOffset, the song time at which the clip's first
    frame plays (negative when the clip starts before the song). For a clip whose place measureSourceSync cannot
    tell from sound; the entry's sync then has measured null, which marks the offset as given, not measured."""
    def stated(folder):
      entry = sourceSync.setSourceSync(folder, source, parseTime(songOffset))
      return {"name": source, **entry.model_dump(mode="json")["sync"]}
    return inProject("setSourceSync", projectFolder, stated)

  @server.tool()
  def listShots(projectFolder: str, firstFrame: int | None = None, lastFrame: int | None = None,
      timeline: str = "main") -> dict:
    """The timeline as it stands: its settings, its picture tracks from the bottom, its sound tracks and what its
    mix does (the song's gain, the ducking, the loudness target), and the shots, of picture and sound tracks, that start between
    firstFrame and lastFrame (all of them when left out), in order of their first frame, each with its number,
    track, first and last frame, length, its time on the timeline and in the song, speed, its takes with the active
    one named, its blend mode (null for its track's), its opacity and the values of its transform (each a number,
    or its keyframes), and under shows what the active take shows: the source time on the shot's first frame and its first
    and last source frame, or the problem that keeps it from showing. At most mostShotsListed shots (60) are listed:
    shotsFollowing counts the rest and nextFirstFrame is the firstFrame that continues the list."""
    def listed(folder):
      cut = timelineModel.loadTimeline(folder, timeline)
      project = context(folder)
      starting = sorted(((entry.start, level, track, entry) for level, track in enumerate(cut.allTracks)
        for entry in track.entries if (firstFrame is None or entry.start >= firstFrame)
        and (lastFrame is None or entry.start <= lastFrame)), key=lambda found: found[:2])
      shown, following = starting[:shotsPerListing], starting[shotsPerListing:]
      # Shots of several tracks that start on one frame stay on one page, so that the next page repeats none.
      while following and shown[-1][0] == following[0][0] and shown[0][0] != following[0][0]:
        following.insert(0, shown.pop())
      return {"timeline": timeline, "frameRate": formatTime(cut.frameRate), "width": cut.width, "height": cut.height,
        "songStart": cut.songStart, "frames": cut.length, "seconds": formatTime(cut.timeOf(cut.length)),
        "tracks": [timelineEdits.describedTrack(track) for track in cut.tracks],
        "soundTracks": [timelineEdits.describedTrack(track) for track in cut.soundTracks],
        "mix": timelineEdits.describedMix(cut), "outputs": [cutOutputs.described(output) for output in cut.outputs],
        "shots": [{"shot": entry.shot,
          "track": track.name,
          "firstFrame": entry.start, "lastFrame": entry.end - 1, "frames": entry.length,
          "time": formatTime(cut.timeOf(entry.start)), "songTime": formatTime(cut.songTimeOf(entry.start)),
          **{key: value for key, value in timelineEdits.described(track, entry).items()
          if key not in ("track", "start", "length")}, "shows": shownBy(project, cut, entry)}
          for _, _, track, entry in shown], "mostShotsListed": shotsPerListing, "shotsFollowing": len(following),
        "nextFirstFrame": following[0][0] if following else None}
    return inProject("listShots", projectFolder, listed)

  @server.tool()
  def checkTimeline(projectFolder: str, firstFrame: int | None = None, lastFrame: int | None = None,
      only: list[str] | None = None, timeline: str = "main") -> dict:
    """Measures the cut between firstFrame and lastFrame (the whole cut when left out) and returns facts, not
    judgements, about the shots that have frames there. only: the names of the parts of the result wanted, such
    as ["gaps", "cuts"] or ["sound"]: a layered cut's whole result runs to many thousands of characters, most of
    them its cuts, and a question is usually about one part; what says how far the check went (frames, firstFrame,
    lastFrame, cutsFollowing, nextFirstFrame) always comes with it. gaps: frames no shot covers (black in a render). hidden:
    shots, or parts of them, under a shot of a later track that hides everything below it (laid on with normal at
    full opacity, every pixel of its source opaque, its picture covering the frame), with the frames and that shot.
    layered: the stretches where more than one layer reaches the screen, with the shots from the bottom and their
    blend modes. unseen: shots on frames where nothing of them can reach a pixel though nothing hides them, by why:
    opacity (0), crop (nothing left of the picture), outsideFrame (the transform puts the picture outside the
    frame), betweenPixels (the picture is under a pixel across there and no pixel's centre lies in it); wholeShot
    says whether that holds for all of the shot. blendedOntoBlack: stretches whose lowest layer has another blend
    mode than normal, so it blends with black. looks: shots that have a look, their own (own) or their track's
    (ofTrack), by the looks' names, and isKeyed for a shot of whose picture a key takes part away. outputs: per
    output of the timeline its size, reframedShots (the shots in the stretch whose reframe decides its framing),
    framesReachingBeyondTheFrame (where its window lies partly outside the timeline's frame and the output is
    black there), mostPixelsOfTheOutputPerPixelOfTheFrame (above 1 the output enlarges the picture) and
    textProblems, what a render of the output would stop at because its titles cannot be laid on its frame (a
    shot that is no title above one). titles: per title its text, ink (where its drawing reaches in the frame),
    reachesFrameEdge (a text that does not fit and is cut off there), lines where its width broke them, and the
    same per output under outputs, of the title as it is laid out in that output's frame.
    keyframesOutsideTheirShot: keyframes on frames before a shot's first
    or after its last, which shape the value inside the shot. sourceProblems: takes, active or not, whose source is
    not logged, is not video, or has no frame for part of the shot. mediaProblems: sources, and the song, whose file
    is missing on this machine or holds other content than was logged: what a render would stop at. flaggedFrames:
    what the clip's analysis marked (black, frozen, spike, shotChange) among the source frames an active take shows
    on screen, with those sourceFrames and the cutFrames of the timeline that show them; frames under a shot of a
    later track are not looked at. sourcesNotAnalysed lists clips on screen with no analysis. outsideUsableRanges:
    shots whose frames, on screen or hidden, show source time outside every usable range annotated on their clip.
    cuts: every change of what shows, with its time in the song, the shots on screen before and after it from the
    bottom layer up (a cut is where a layer that reaches the screen starts or ends), and, where the song has a beat
    map (beatMap: its tempos and bars with its note, whose count they are, and confirmed, whether the song's
    owner has confirmed them; null without one), its distance from the nearest beat and the nearest bar start (after it when positive) in
    seconds and in frames; isNearestFrame is true when no frame starts nearer that beat or bar. reuse: sources shown
    by more than one shot of the whole cut, and the pairs of shots that show source frames in common, with how many:
    the pairs that hold a shot of the stretch checked, and of more than twenty the twenty that share the most
    frames, pairsNotListed counting the rest.
    shotLengths: the shortest and the longest with their shots, and the median. conform: how each used source
    differs from the timeline's rate, size and shape, which the render makes up for by showing the source frame on
    screen at each moment and by fitting the picture inside the frame, and its primaries and transfer curve where
    they are tagged otherwise than the render states, which are not converted. retimed: shots that do not simply
    play at speed 1, each with its speed, the frames on which it shows an earlier source time than the frame before
    (backwards) or the same (held), and for a shot with generated in-betweens how many of its frames are source
    frames and how many generated. transitions: per shot that comes in by one, what it is, its cutFrame and first
    and last frame, what each handle shows of its shot beyond the shot's own frames (kind, frames, and the first and
    last source frame reached), and what is doubtful: shorterShots (its shots that are shorter than it),
    framesShowingOneSourceFrameOnBothSides and sourceFramesOnBothSides (where both shots are of one source: a mix of
    a picture with itself, or frames already on screen), and flaggedInHandles (what the analysis marked among the
    source frames the handles reach). A cut that a transition lies about names it under transitions. nested: shots
    that show another timeline, with the lowest and highest of its frames shown, how its rate and frame differ from
    this timeline's, and its takes that cannot fill their shots, which a render would stop at. At most
    mostCutsChecked cuts (60) are checked at once: the result's lastFrame is then the frame before the next cut,
    cutsFollowing counts the cuts left, and nextFirstFrame is the firstFrame that goes on."""
    def checked(folder):
      found = timelineChecks.checkTimeline(context(folder), timelineModel.loadTimeline(folder, timeline), firstFrame,
        None if lastFrame is None else lastFrame + 1)
      if only is None:
        return found
      unknown = [name for name in only if name not in found]
      if unknown:
        raise ProjectError(f"checkTimeline's result has no part named {unknown}; its parts are {list(found)}")
      return {name: value for name, value in found.items() if name in (*only, *timelineChecks.extent)}
    return inProject("checkTimeline", projectFolder, checked)

  @server.tool()
  def grabCutFrame(projectFolder: str, time: str | None = None, frame: int | None = None, width: int | None = None,
      grid: int | None = None, region: list[int] | None = None, timeline: str = "main") -> dict:
    """Writes one frame of the cut as a PNG in the project's review folder: the frame numbered frame, or on screen at
    time of the timeline (give exactly one). width: a smaller picture from a draft render; left out, the frame comes
    from the final-quality render at the timeline's size. grid: draws a line every so many pixels of the timeline's
    frame, across and down, each labelled with its coordinate (x from the left, y from the top) whatever the
    picture's own width, so that the place for a mask, a patch, a title or a framing can be read off the picture
    as the numbers those tools take; the lines lie at least 32 pixels of the picture apart. region: [left, top,
    width, height] in pixels of the timeline's frame: the picture shows that part of the frame alone, at the frame's
    own pixels or, with width, that many pixels wide: the close look by which a paint-out, a mask's edge, a
    title's outline or a key is judged."""
    return inProject("grabCutFrame", projectFolder, lambda folder: cutReview.grabCutFrame(context(folder), timeline,
      optionalTime(time), frame, width, grid, region))

  @server.tool()
  def cutFrameStrip(projectFolder: str, time: str | None = None, frame: int | None = None, before: int | None = None,
      after: int | None = None, tileWidth: int = 320, step: int | None = None, columns: int | None = None,
      grid: int | None = None, region: list[int] | None = None, shot: int | None = None, output: str | None = None,
      timeline: str = "main") -> dict:
    """Writes frames of the cut as one picture, each labelled with its shot number, frame number and time. Around a
    frame or time: before frames before it and after frames after it (4 each when left out), consecutive, or with
    step every step-th frame. Or through one shot: with shot, from the shot's first frame to its last at every
    step-th frame, the last always shown (left out, the step that gives at most twelve tiles); shot goes without
    time, frame, before and after. Either follows something through a shot in one picture (a mark that drifts, a
    move, a change of light). The tiles lie in one row, or columns to a row. grid: lines every so many pixels of
    the timeline's frame on every tile, each labelled with its coordinate, to read off as numbers where a thing is
    on each frame (the centre of a mask or a patch and where it ends, a region). region: [left, top, width, height]
    in pixels of the timeline's frame: every tile shows that part of the frame alone, tileWidth wide (at most the
    region's own width), so a small thing is seen close on many frames at once. output: the name of one of the
    timeline's outputs; every frame is then a pair of tiles at one height, as in cutContactSheet with output: the
    timeline's own frame, bright where that output's window keeps it and dimmed where the window crops it away,
    with the window's line drawn, and beside it that frame of the output (tileWidth is then the width of the
    output's tile, columns counts pairs and, left out, is as many pairs as lie within 3840 pixels). With shot and
    step this is the picture by which a reframe that moves is timed: where the window is empty, and where what
    the shot is about happens outside it, shows frame by frame. The middle of every motion track (trackMotion) of
    the shots on screen is boxed in cyan on the timeline's frame and named under it where the window does not hold
    it; each tile of the result lists them under tracked, with inTheWindow. grid then rules the timeline's tile;
    region does not go with output. Near either end of the cut a strip about a frame shows the frames there are."""
    return inProject("cutFrameStrip", projectFolder, lambda folder: cutReview.cutFrameStrip(context(folder), timeline,
      optionalTime(time), frame, before, after, tileWidth, step, columns, grid, region, shot, output))

  @server.tool()
  def cutPointStrip(projectFolder: str, shot: int, frames: int = 3, tileWidth: int = 320,
      timeline: str = "main") -> dict:
    """Writes the cut at a shot's first frame as one row: the frames of the cut just before it and the shot's own
    first frames, each labelled with its shot number, frame number and time."""
    return inProject("cutPointStrip", projectFolder, lambda folder: cutReview.cutPointStrip(context(folder), timeline,
      shot, frames, tileWidth))

  @server.tool()
  def cutPointSheet(projectFolder: str, firstFrame: int | None = None, lastFrame: int | None = None, frames: int = 2,
      rows: int = 6, tileWidth: int = 320, timeline: str = "main") -> dict:
    """Writes every cut between firstFrame and lastFrame (the whole cut when left out) as a row of a sheet: frames
    frames before the cut on the left and frames from it on on the right, so the cuts run down the middle; each
    tile is labelled with its shot number, frame number and time. Returns the cuts by row with the shots either
    side. A stretch with more cuts than rows is shown up to the last row: cutsFollowing counts the rest and
    nextFirstFrame is the firstFrame that continues the sheet."""
    return inProject("cutPointSheet", projectFolder, lambda folder: cutReview.cutPointSheet(context(folder), timeline,
      firstFrame, None if lastFrame is None else lastFrame + 1, frames, rows, tileWidth))

  @server.tool()
  def cutContactSheet(projectFolder: str, columns: int = 6, rows: int = 5, firstFrame: int | None = None,
      lastFrame: int | None = None, tileWidth: int = 320, grid: int | None = None, track: str | None = None,
      output: str | None = None, timeline: str = "main") -> dict:
    """Writes a contact sheet of the cut: one tile per stretch of a shot that shows between firstFrame and lastFrame
    (the whole cut when left out), in cut order, each the middle frame of what is seen of the shot there, labelled
    with its shot number, frame number and time. A sheet holds columns times rows tiles, at most 100. A stretch
    with more is shown up to the last tile: shotsFollowing counts the rest and nextFirstFrame is the firstFrame
    that continues the sheet. grid: lines every so many pixels of the timeline's frame on every tile, each
    labelled with its coordinate: the picture from which regions that several shots hold (a sky, a face) are read
    off for matchColour. track: one tile for each shot of that track instead, the frame of the cut in the middle
    of the shot: on a cut with patches, adjustments, titles and lyric lines, whose every start and end is a new
    stretch, this is the sheet of the pictures themselves, one tile a shot of the picture track. output: every frame
    is shown as a pair of tiles at one height: the timeline's own frame, bright where that output's window keeps it
    and dimmed where the window crops it away, with the window's line drawn; and beside it that frame of the
    output, its text laid out in its own frame (tileWidth is then the width of the output's tile, 216 for a tile of
    216 by 384 of a vertical one, and columns counts pairs). With track this is the one picture by which an
    output's reframing is judged shot by shot: a face the window cuts through shows half bright and half dimmed.
    grid then rules the timeline's tile, to read a better centre off for setOutput with shot. Each tile of the
    result has the window, its centre and zoom there, the shot whose reframe decides (byShot) and
    shareOfTheFrameShown."""
    return inProject("cutContactSheet", projectFolder, lambda folder: cutReview.cutContactSheet(context(folder),
      timeline, columns, rows, firstFrame, None if lastFrame is None else lastFrame + 1, tileWidth, grid, track, output))

  @server.tool()
  def cutLayerSheet(projectFolder: str, time: str | None = None, frame: int | None = None, tileWidth: int = 320,
      timeline: str = "main") -> dict:
    """Writes the layers of one frame of the cut as a row: each layer that reaches the screen alone over a grey
    checkerboard, as it is laid on the stack (placed by its transform, faded by its opacity; transparent where the
    checkerboard shows), from the bottom layer on the left, and last the frame as the render has it. Each layer is
    labelled with its shot and track and with its blend mode and opacity. Returns the layers by
    column, and under hidden the shots that cover the frame and are hidden by a layer above."""
    return inProject("cutLayerSheet", projectFolder, lambda folder: cutReview.cutLayerSheet(context(folder), timeline,
      optionalTime(time), frame, tileWidth))

  @server.tool()
  def maskPicture(projectFolder: str, shot: int, time: str | None = None, frame: int | None = None,
      tileWidth: int = 480, grid: int | None = None, timeline: str = "main") -> dict:
    """Writes a shot's masks on one frame of the cut as four tiles in a row: the shot's picture as its transform
    places it, over a checkerboard, dimmed where the masks take it away (so a soft edge shows as a ramp) with the
    line of every drawn shape in yellow; what the masks leave of it as black and white, white showing; the shot as
    it is laid on the stack, the checkerboard showing through what is taken away; and the frame as the render has
    it. frame or time: a frame of the timeline inside the shot; left out, the shot's middle frame. grid: draws on every tile a line every so many
    pixels of the timeline's frame, labelled with its coordinate, as grabCutFrame does. Returns each mask with the
    numbers it has on that frame."""
    return shortened(inProject("maskPicture", projectFolder, lambda folder: cutReview.maskPicture(context(folder),
      timeline, shot, optionalTime(time), frame, tileWidth, grid)))

  @server.tool()
  def colourPicture(projectFolder: str, shot: int, time: str | None = None, frame: int | None = None,
      tileWidth: int = 480, scopes: list[str] | None = None, range: int | None = None, timeline: str = "main") -> dict:
    """Writes a shot's colour on one frame beside its neighbours' as tiles in a row: the last frame of the shot
    before it on its track, the shot without its own colour settings, the shot with them, and the first frame of
    the shot after it; each as its transform places it, over a checkerboard, with its own colour settings and
    without its track's, labelled with the mean and the spread (standard deviation) of its red, green and blue
    in levels, which is what shows a mismatch between shots that follow each other. frame or time: a frame of
    the timeline inside the shot; left out, its middle frame. scopes: any of waveform (the brightness of every
    pixel upwards over the picture's width), parade (the same of red, green and blue side by side), histogram (how
    many pixels hold each level of the three) and vectorscope (every pixel's hue as its direction and its colourfulness
    as its distance from the middle, the six full colours boxed at three quarters, with the line that skin of every
    lightness lies about), each a further row with that scope of each tile. range: one of the shot's ranges of colour
    by its number (setColourRange): a last row shows its matte, white for what is wholly changed, and the shot with all
    else in grey. Returns each tile's mean and spread, and distanceToTheShotBefore and distanceToTheShotAfter: how far
    the shot's colours are from that neighbour's, without and with its settings, as matchColour measures it."""
    return inProject("colourPicture", projectFolder, lambda folder: colourReview.colourPicture(context(folder), timeline,
      shot, optionalTime(time), frame, tileWidth, scopes, range))

  @server.tool()
  def lookPicture(projectFolder: str, shot: int, time: str | None = None, frame: int | None = None,
      tileWidth: int = 480, region: list[str] | None = None, timeline: str = "main") -> dict:
    """Writes a shot's looks on one frame of the cut as tiles in a row: the frame as the render composites it
    without the looks of the shot and of its track, and the frame with them, labelled with what each look is on
    that frame (for an adjustment, the frame below it without and with what it does). For a keyed shot two tiles
    stand between them: what the key leaves of the shot as black and white, white staying, and the shot as it is
    laid on the stack, keyed, coloured, masked and faded, over a checkerboard; the last tile then shows it over
    the layers below. A second row shows a part of the frame close up, at the timeline's own size and enlarged
    pixel by pixel: without the looks, with them, and the difference made visible, which is where grain, a
    sharpening or a clip's cleaning is judged. region: that part, [left, top, width, height] in pixels of the
    timeline's frame; left out, the part a sixth of the frame across that the looks change most. frame or time: a
    frame of the timeline inside the shot; left out, its middle frame. Returns the tiles' columns, the region shown
    and by how many times the difference is, and each look with its numbers on that frame."""
    return inProject("lookPicture", projectFolder, lambda folder: lookReview.lookPicture(context(folder), timeline, shot,
      optionalTime(time), frame, tileWidth, numbers(region)))

  @server.tool()
  def mixPicture(projectFolder: str, firstFrame: int | None = None, lastFrame: int | None = None, width: int = 1600,
      timeline: str = "main") -> dict:
    """Writes the cut's sound from firstFrame to lastFrame (the whole cut when left out) as waveforms, one row
    under another over the same frames: a row for each sound track, one for each picture track with shots whose
    own sound is on, one for the song, and last the mix as a render has it. A row shows its sound as it enters
    the mix, after gains, fades and ducking: under each column the peak of its samples as a bar about the row's
    middle, full scale reaching the row's top and bottom, red where it lies beyond full scale; a yellow line for
    the level the sound was multiplied by (0 at the row's bottom, levelLineTop decibels at its top), which is where
    a fade, a crossfade and the song's ducking show as shapes; a white line where each shot starts and a grey one
    where it ends. Over each row its name and peak, and each shot's number with its gain in decibels on its first
    frame and its fades in frames; over the mix its peak, its integrated loudness in LUFS and its true peak, as
    ffmpeg's ebur128 measures the stretch shown, and the gain that brought it there where the timeline has a
    loudness target. On top, frame numbers and seconds. Returns the rows with their pixel rows and peaks, each
    shot's columns, gain, fades and peak (and why it is silent, where it is), how far the song ducks and under
    which shots, and for the mix its peak, the frames in which it goes beyond full scale, its loudness and true
    peak, and normalising: the gain, whether the true peak limit held it back, and the loudness and true peak of
    the whole cut that follow."""
    return inProject("mixPicture", projectFolder, lambda folder: cutReview.mixPicture(context(folder), timeline,
      firstFrame, None if lastFrame is None else lastFrame + 1, width))

  @server.tool()
  def titleStrip(projectFolder: str, shot: int, frames: int = 5, tileWidth: int = 320, output: str | None = None,
      timeline: str = "main") -> dict:
    """Writes a title across its life, in two rows: on top the frame of the cut before its shot, frames spread
    evenly from the shot's first to its last (frames of them, 2 to 12) with the middle of the first and of the last
    change of its opacity, where it comes in and goes out, and the frame after the shot, each as the render has it
    and labelled before, with its opacity, or after; under each of the shot's own frames the title
    alone as it is laid on the stack (placed by the shot's transform, masked, faded) over a checkerboard, labelled
    with its size there and with whether its drawing reaches an edge of the frame, where a line too long is cut
    off. Returns the tiles, the text as its lines stand once its width has broken them, and per frame of the shot
    the title's numbers, its opacity and ink: the left, top, right and bottom its letters, outline, shadow
    and box reach to, in pixels of the frame, before the shot's transform. output: the name of one of the
    timeline's outputs; the strip is then of that output's frame, in which the title is laid out again, and its
    numbers are that frame's pixels (tileWidth is then the width of a tile of that frame)."""
    return inProject("titleStrip", projectFolder, lambda folder: cutReview.titleStrip(context(folder), timeline, shot,
      frames, tileWidth, output))

  @server.tool()
  def shotMotionStrip(projectFolder: str, shot: int, frames: int = 5, tileWidth: int = 320,
      timeline: str = "main") -> dict:
    """Writes a shot at frames spread evenly from its first to its last, in two rows, to follow a keyframed
    transform: on top each frame of the cut as the render has it, and under it the shot's own picture before its
    transform over a checkerboard, with a yellow outline of what the frame shows of it on that frame; the lower
    tiles all show the same stretch of the untransformed frame, wide enough for the picture and every outline
    (view, in pixels of the timeline). Each lower tile is labelled with the shot's scale, rotation, position and
    opacity there; the result gives every value of the transform on each of the frames, exact."""
    return inProject("shotMotionStrip", projectFolder, lambda folder: cutReview.shotMotionStrip(context(folder),
      timeline, shot, frames, tileWidth))

  @server.tool()
  def transitionStrip(projectFolder: str, shot: int, columns: int = 8, tileWidth: int = 320,
      firstFrame: int | None = None, timeline: str = "main") -> dict:
    """Writes the transition a shot comes in by, frame by frame, in rows of columns tiles: the frame of the cut
    before it, every frame of it and the frame after it, each labelled with its layers (the transition as 3>4),
    its frame and time, and with what the transition mixes by there: the incoming shot's opacity for a
    crossfade, the colour's and then the incoming shot's for a dip, the share of the way for a wipe. The
    result gives each tile's exact progress. A picture holds 100 tiles: a longer transition is shown
    from firstFrame on, and nextFirstFrame continues it."""
    return inProject("transitionStrip", projectFolder, lambda folder: cutReview.transitionStrip(context(folder), timeline,
      shot, columns, tileWidth, firstFrame))

  @server.tool()
  def matchCutPicture(projectFolder: str, shot: int, fromShot: int | None = None, tileWidth: int = 480,
      timeline: str = "main") -> dict:
    """Writes the cut at a shot's first frame as a match cut is judged, four tiles in a row: the last frame of the
    shot before it; the shot's own first frame; the two laid over each other half and half; and their difference,
    black where they are alike. Each shot is shown as its transform places it in the frame, over black and at full
    opacity, whatever its opacity and whatever transition lies on the cut. The shot before is the one that ends on
    the same track where the shot starts, or fromShot when given, for a cut across tracks or shots that do not
    touch. Returns the frame and the source frame of each side."""
    return inProject("matchCutPicture", projectFolder, lambda folder: cutReview.matchCutPicture(context(folder), timeline,
      shot, fromShot, tileWidth))

  @server.tool()
  def nestedStrip(projectFolder: str, shot: int, frames: int = 5, tileWidth: int = 320, timeline: str = "main") -> dict:
    """Writes a shot that shows another timeline at frames spread evenly from its first to its last, in two rows:
    on top the frame of the cut as the render has it, and under it the frame of the shown timeline that the shot
    shows there, as that timeline's own render has it, labelled with that timeline's shots and its frame number
    and time. The result gives, per tile, the cut's frame and the shown timeline's frame and shots."""
    return inProject("nestedStrip", projectFolder, lambda folder: cutReview.nestedStrip(context(folder), timeline, shot,
      frames, tileWidth))

  @server.tool()
  def shotTimeStrip(projectFolder: str, shot: int, frames: int = 6, tileWidth: int = 320,
      timeline: str = "main") -> dict:
    """Writes a shot's own source picture (before its transform and opacity, over a checkerboard) at frames spread
    evenly from its first to its last as one row, to follow its speed: each tile is labelled with the shot and the
    frame of the cut, with the source frame and source time shown there ("made after f12" where the picture is
    generated between source frames 12 and 13), and with the speed on that frame. The result gives each tile's
    exact speed, source time and source frame."""
    return inProject("shotTimeStrip", projectFolder, lambda folder: cutReview.shotTimeStrip(context(folder), timeline,
      shot, frames, tileWidth))

  @server.tool()
  def setOutput(projectFolder: str, output: str, shape: str | None = None, size: int | None = None,
      width: int | None = None, height: int | None = None, framing: str | None = None, centre: list[str] | None = None,
      zoom: str | None = None, shot: int | None = None, centreAtEnd: list[str] | None = None,
      scaler: str | None = None, quality: str | None = None,
      bitrate: int | None = None, preset: str | None = None, pixelFormat: str | None = None,
      soundBitrate: int | None = None, loudness: str | None = None, truePeak: str | None = None, remove: bool = False,
      timeline: str = "main") -> dict:
    """Makes a named output of a timeline, or changes one: a frame of another size or shape that shows a window of
    the timeline's frame, with its own encoding and sound. renderCut and previewCut render an output by its name;
    without one they render the timeline as itself, which needs no output. What is left out stays as it is, and
    for a new output is the usual, so setOutput(output="vertical") alone is a 1080 by 1920 frame filled from the
    middle of the timeline's. A new output needs its frame: shape, one of wide (16:9), vertical (9:16), square, or
    across:down as whole numbers such as 4:5, with size, its shorter side in pixels (1080 when left out; 720, 1080,
    1440 and 2160 are the usual ones); or width and height, even numbers; or an output named wide, vertical or
    square takes that shape. framing: with the zoom 1, fit shows the whole frame, with black bars where the shapes
    differ, and fill shows as much of it as fills the output, the rest cropped away (fill is taken for a new output
    of another shape than the timeline's, fit for one of the same). centre: [x, y], the point of the timeline's
    frame, in its pixels, that lies in the middle of the output's (the frame's middle); zoom: how much larger than
    fit or fill the frame is shown (1; from 1/64 to 64). Pixel (X, Y) of an output w by h shows the timeline's frame
    at centre + (X + 1/2 - w / 2, Y + 1/2 - h / 2) / k, k being min or max of (w / W, h / H) for fit or fill, times
    zoom, and is black where that lies outside the frame. With shot, centre and zoom are that shot's reframe for
    the output: on the shot's own frames they stand in the place of the output's own framing (of several such shots
    on a frame the one on the highest track decides), which is how a vertical cut follows its subject shot by shot;
    centreAtEnd, [x, y], with centre and shot: the centre then goes evenly from centre on the shot's first frame
    to there on its last, to follow what moves through the shot; remove with shot takes the reframe off, and
    nothing else goes with shot. All of these are keyframed values:
    setKeyframe with value output.<name>.centreX, output.<name>.centreY or output.<name>.zoom and neither shot nor
    track (on the timeline's frames), or reframe.<name>.centreX and so on with the shot (on the shot's frames).
    scaler: how the timeline's frame is brought to the output's size: bicubic (taken), lanczos
    (sharper, with some ringing at hard edges), spline or bilinear (softest). An output that shows the frame larger
    than it is, is an enlargement by that scaler and holds no more detail than the timeline's frame; nothing here
    invents detail. The picture is H.264 (libx264) at quality, x264's constant rate factor from 0 to 51 (16 when
    left out; lower is better and larger, 18 to 23 is usual for the web, and 0 is lossless, which few players take), or at bitrate in kilobits a second (one
    pass, held piece by piece), one of the two; preset: veryfast, faster, fast, medium (taken), slow, slower or
    veryslow, slower ones giving a smaller file at the same quality; pixelFormat: yuv420p (taken; what every player
    and site takes), yuv422p or yuv444p. Colour tags follow the frame's size as for every render: BT.709 for a
    frame at least 1280 wide or more than 576 high, else BT.601, limited range. The sound is the timeline's mix in
    AAC at soundBitrate kilobits a second (256), brought to loudness, a target in LUFS with truePeak as setMix takes
    them (-14 is what music streaming plays at, -16 a common target for short vertical video), or with none to the
    timeline's own target. remove without shot takes the output off, with every shot's reframe for it.
    outputPicture shows a frame of every output beside the timeline's with each window drawn on it."""
    def changed(cut):
      others = [name for name, said in (("shape", shape), ("size", size), ("width", width), ("height", height),
        ("framing", framing), ("scaler", scaler), ("quality", quality), ("bitrate", bitrate), ("preset", preset),
        ("pixelFormat", pixelFormat), ("soundBitrate", soundBitrate), ("loudness", loudness), ("truePeak", truePeak))
        if said is not None]
      placed = centre is not None or zoom is not None or centreAtEnd is not None
      if shot is not None:
        if others or remove == placed:
          raise ProjectError("with shot, centre, centreAtEnd and zoom are that shot's reframe for the output, and "
            f"remove takes it off; give some of them, or remove alone; got {others or ('both' if placed else 'neither')}")
        return timelineEdits.setReframe(cut, shot, output, numbers(centre), optionalTime(zoom), numbers(centreAtEnd))
      if centreAtEnd is not None:
        raise ProjectError("centreAtEnd is for a shot's reframe: it goes with shot")
      if remove:
        if others or placed:
          raise ProjectError(f"remove takes the output off and goes with nothing else, got {[*others, *['centre or zoom'] * placed]}")
        return timelineEdits.removeOutput(cut, output)
      given = {name: said for name, said in (("framing", framing), ("zoom", optionalTime(zoom)), ("scaler", scaler),
        ("quality", optionalTime(quality)), ("bitrate", bitrate), ("preset", preset), ("pixelFormat", pixelFormat),
        ("soundBitrate", soundBitrate)) if said is not None}
      if centre is not None:
        if len(centre) != 2:
          raise ProjectError(f"centre is the two numbers x and y of a point of the timeline's frame, got {len(centre)}")
        given["centreX"], given["centreY"] = numbers(centre)
      return timelineEdits.setOutput(cut, output, shape, size, width, height, given,
        False if loudness == "none" else optionalTime(loudness), optionalTime(truePeak))
    return edited("setOutput", projectFolder, timeline, changed)

  @server.tool()
  def outputPicture(projectFolder: str, time: str | None = None, frame: int | None = None, tileHeight: int = 360,
      outputs: list[str] | None = None, grid: int | None = None, timeline: str = "main") -> dict:
    """Writes one frame of the cut as each of the timeline's outputs shows it, tiles in a row at one height: first
    the timeline's own frame with the window of every output drawn on it as a rectangle in a colour of its own
    (yellow, cyan, pink, green, orange, white, in the outputs' order), then that frame of each output as a draft
    of its render, labelled with its size, its framing and zoom there, the shot whose reframe decides, and the share
    of the timeline's frame it shows. What a crop loses is what lies outside its rectangle; with one output
    shown that part of the timeline's frame is dimmed. frame or time: the
    frame of the timeline (give exactly one). outputs: the names of those to show, at most six; all when left out.
    grid: draws on the timeline's frame a line every so many of its pixels, labelled with its coordinate, as
    grabCutFrame does, to read a reframing's centre off.
    Returns, per output, its framing on that frame (centreX, centreY, zoom, byShot), its window [left, top, width,
    height] in pixels of the timeline's frame, shareOfTheFrameShown, whether the window reachesBeyondTheFrame
    (black in the output), and pixelsOfTheOutputPerPixelOfTheFrame: above 1 the output enlarges the frame."""
    return inProject("outputPicture", projectFolder, lambda folder: cutReview.outputPicture(context(folder), timeline,
      optionalTime(time), frame, tileHeight, outputs, grid))

  @server.tool()
  def previewCut(projectFolder: str, firstFrame: int | None = None, lastFrame: int | None = None, width: int = 640,
      output: str | None = None, timeline: str = "main") -> dict:
    """Renders a draft of the cut, or of firstFrame to lastFrame of it, for the owner to watch and give notes
    against: width pixels wide, with the song, and on every frame the shot's number large and under it the timeline
    frame and the time as minutes, seconds and milliseconds; a frame on which several layers reach the screen
    carries their numbers from the bottom up, as 12+47, and a frame no shot covers is black and carries a dash. A
    note such as "47 runs long" then names one shot. A width too small to carry the shot number and the clock is
    refused with the smallest that does. output: the name of one of the timeline's outputs (setOutput), whose frame
    the draft then shows, width being at most that output's; left out, the timeline as itself. Returns the file,
    renders/<timeline>/preview.mp4 (preview.<first>-<last>.mp4 for a stretch; under
    renders/<timeline>/outputs/<output>/ for an output), how the picture and sound are encoded, how many pieces
    were rendered now and how many came from the cache, the groups a long cut was
    joined through and how many of them were joined now, cacheFilesThatFailedTheirProof (files of the cache that
    no longer had the size they were kept with, thrown away and made again), whether the cut has sound (hasSound:
    the project has a song), and framesWithoutAShot."""
    return inProject("previewCut", projectFolder, lambda folder: cutReview.renderCut(context(folder), timeline,
      firstFrame, None if lastFrame is None else lastFrame + 1, width, output))

  @server.tool()
  def renderCut(projectFolder: str, firstFrame: int | None = None, lastFrame: int | None = None,
      output: str | None = None, timeline: str = "main") -> dict:
    """Renders the cut, or firstFrame to lastFrame of it, with its sound: as the timeline itself, at its own size
    and final quality (H.264 at x264's constant rate factor 16, preset medium, 4:2:0, AAC at 256 kilobits a
    second), as renders/<timeline>/cut.mp4 (cut.<first>-<last>.mp4 for a stretch); or, with output, as one of its
    named outputs (setOutput), at that output's size, framing, encoding and loudness, as
    renders/<timeline>/outputs/<output>/cut.mp4. The result's encoding states what was used, with the colour tags
    and, where a loudness target holds, normalising: the gain that brought the whole cut's mix to it, whether the
    true peak limit held the gain back, and the loudness and true peak that follow, or the note that the mix could
    not be measured (too quiet or too short) and was left as it is.
    The pieces of each output are kept in the cache under their own keys, so rendering one output never renders
    another's again. Every source used, and the song, is
    first read whole and checked against the SHA-256 it was logged with, once per render, before any piece is
    made. Shots already rendered that way and unchanged come from the cache, so after an edit only what it touched
    is rendered again before the join; a file of the cache whose content is no longer what it was kept with is
    thrown away and made again, and counted in cacheFilesThatFailedTheirProof. A cut of 32 pieces or more is
    joined through groups of its pieces, kept in the cache too: groups counts them and groupsJoined those joined
    now. framesWithoutAShot counts the frames no shot covers, which are black."""
    return inProject("renderCut", projectFolder, lambda folder: cutReview.renderCut(context(folder), timeline,
      firstFrame, None if lastFrame is None else lastFrame + 1, None, output))

  @server.tool()
  def exportOTIO(projectFolder: str, timeline: str = "main") -> dict:
    """Writes a timeline as an OpenTimelineIO file, renders/<timeline>/<timeline>.otio, for an editor that reads
    one (DaVinci Resolve imports .otio): plain JSON in the schema OpenTimelineIO 0.18 documents. It carries what
    that format has a place for: the picture tracks from the bottom, the sound tracks and the song as tracks, in
    frames of the timeline's rate; every shot that shows a logged source as a clip on its frames with the source
    time of its first frame, and its takes as the clip's media references under their names, the active one named
    as active; a shot that shows another timeline as a clip that refers to that timeline's file; a constant speed
    as a LinearTimeWarp and a held picture as a FreezeFrame; a crossfade as a dissolve between its two clips, and
    any other transition as one of the type Custom named by its kind; the song's beats, bars, sections and lyric
    lines as markers on the song's clip, at their times of the song. Media is named by this machine's resolved
    paths, as file URLs, not by media roots, so the file is this machine's. NOT carried, there being no place for
    it: masks and mattes; colour settings and looks; titles, adjustments and shots of one colour, which are gaps
    named by their shot; keyframes of any value; blend modes, opacity and transforms; the mix (gains, fades,
    ducking, loudness, a picture shot's own sound); outputs and reframes; speed ramps (written at their mean
    speed) and generated in-betweens; what a nested timeline holds; how a transition other than a crossfade
    looks. The result lists these under notCarried, by shot number where the timeline has such shots. The file is
    read back from its JSON after it is written and has to say what the timeline says, clip by clip, or it is
    removed and the call refused. Nothing here has opened the file in DaVinci Resolve."""
    return inProject("exportOTIO", projectFolder, lambda folder: otioExport.exportOTIO(context(folder), timeline))

  @server.tool()
  def pruneCache(projectFolder: str) -> dict:
    """Removes from the project's render cache (cache/) every piece, group and encoded sound that no render of a
    whole timeline of the project, as the timelines stand now, is joined from, and what a stopped process left half
    made in the review, renders and cache folders. Pieces of earlier states of the cut and of stretches rendered
    alone go; they are rendered again when asked for. Refused while another call is making pictures or renders.
    Returns the files and bytes removed and kept, and under notNamed, per timeline, each reason a shot of it cannot
    be rendered as it stands (a take that no longer fits, a colour table or a font file that is not there): such a
    shot has no piece, so its pieces went with the others."""
    return inProject("pruneCache", projectFolder, lambda folder: cutReview.pruneCache(context(folder)))

  perceptionTools.register(server, inProject, context, optionalTime)
  return server
