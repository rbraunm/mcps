"""The reelwright MCP server: a video editor for Claude. The edit lives as files in the video project's folder; what can be
asked of it is in editSurface, and here are the tools it is asked by."""
import functools
import json
import logging
import os
import re
import shutil

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

import editSurface
from paidWork import PaidWorkError
from projectHistory import HistoryError
from editSurface import discovery, editing, looks, registry
from editSurface.registry import plain
from reelwrightMcp import libraryTools, perceptionTools
from videoEdit import cutReview, projectFiles
from videoEdit.dailyLog import configureLogging
from videoEdit.engine import builtEngine
from videoEdit.exactTime import TimeError, clockTime
from videoEdit.mediaCache import MediaCache
from videoEdit.mediaRoots import rootsFromEnvironment
from videoEdit.mediaTools import MediaError, SettingError, machineFolder, toolsFromEnvironment
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError, checkedProjectFolder, problemsOf

serverName = "reelwright"
cacheFileName = "mediaCache.sqlite3"
# Claude Code cuts the instructions of a server and the description of a tool off after this many characters.
mostCharacters = 2048
mostProjects = 40
firstTools = ("discover", "inspect", "edit", "pictures", "checkTimeline", "renderCut")
log = logging.getLogger("reelwrightMcp")
instructions = (
  "A video editor for Claude. A project is a folder of small files; every tool takes it as projectFolder (createProject makes "
  "one). Clips are only ever read: logSource measures one into the library under a name. A cut is a timeline: tracks as layers "
  "from the bottom, and sound tracks, holding shots on whole frames counted from 0; a shot keeps its number for life.\n"
  "Six tools do most of it. discover finds what there is for a task, by words, and tells an operation, view or reading exactly. "
  "inspect reads (shots on screen, a shot, values, the song, any time or point turned into every other clock). edit changes: "
  "many operations in order as one step, all or nothing, with keep: false to try it, and require for what must stay. "
  "pictures shows, several views in one call, in the answer. checkTimeline finds faults. renderCut renders, as a draft or final.\n"
  "Claude sees stills and hears nothing: look at what an edit touched (pictures: changes), and say what was measured and what was "
  "not looked at. What a viewer and a listener would know is told in words with times: watch (motion, cadence, people, text, what "
  "changes by itself), listen (beat, voice, words, faults), inspectMoment, compareVersions, findMoments (by a description, a picture, "
  "or what is said), and reviewCut for a whole cut; go from the whole to the moment. Every edit is an entry of the project's history, which lists, compares and takes back.\n"
  "Numbers are exact: 0.5, \"1/3\". Frames named first and last both belong. A shot's keyframes count from its first frame, a "
  "track's are the timeline's. Places are pixels of the timeline's frame from its top left corner; a position is counted from "
  "where the shot lies by itself.")


def optionalTime(text):
  return None if text is None else clockTime(text)


class LatelyWorkedOn:
  """The projects worked on on this machine, the last first."""

  def __init__(self, path):
    self.path, self.noted = path, None

  def lately(self):
    held = json.loads(projectFiles.readText(self.path)) if os.path.isfile(self.path) else []
    return [folder for folder in held if os.path.isfile(os.path.join(folder, projectFiles.markerFileName))]

  def note(self, folder):
    if folder != self.noted:
      with projectFiles.lockedFile(f"{self.path}.lock", self.path):
        projectFiles.writeText(self.path, json.dumps([folder, *(other for other in self.lately() if other != folder)][:mostProjects], indent=2) + "\n")
      self.noted = folder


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
  editSurface.load()
  projects = LatelyWorkedOn(os.path.join(ownFolder, "projects.json"))
  if len(instructions) > mostCharacters:
    raise ValueError(f"the instructions have {len(instructions)} characters, of which {mostCharacters} are read")
  server = MCPServer(name=serverName, instructions=instructions)

  def tool(function):
    """Adds a tool: the six that do most of the work are there from the start, the others when they are looked for."""
    description = re.sub(r"\n\s+", "\n", function.__doc__.strip())
    if len(description) > mostCharacters:
      raise ValueError(f"the description of {function.__name__} has {len(description)} characters, of which {mostCharacters} are read")

    @functools.wraps(function)
    def told(*given, **named):
      answer = function(*given, **named)
      # One line of JSON: laid out over lines it would cost a reader twice as much.
      return [json.dumps(answer[0], ensure_ascii=False), *answer[1:]] if isinstance(answer, list) else json.dumps(answer, ensure_ascii=False)
    told.__annotations__ = {**function.__annotations__, "return": list if function.__annotations__["return"] is list else str}
    server.add_tool(told, description=description, structured_output=False, meta={"anthropic/alwaysLoad": True} if function.__name__ in firstTools else None)
    made = server._tool_manager.get_tool(function.__name__)
    # Otherwise an argument there is none of would be dropped without a word.
    made.fn_metadata.arg_model.model_config["extra"] = "forbid"
    made.fn_metadata.arg_model.model_rebuild(force=True)
    made.parameters["additionalProperties"] = False
    return function

  def answered(toolName, where, action):
    token = projectFiles.because.set(toolName)
    try:
      result = action()
    except ValidationError as error:
      log.warning("%s in %s refused: %s", toolName, where, problemsOf(error))
      raise ToolError(problemsOf(error)) from error
    except (ProjectError, HistoryError, PaidWorkError, MediaError, SettingError, TimeError, OSError) as error:
      log.warning("%s in %s failed: %s", toolName, where, error)
      raise ToolError(str(error)) from error
    finally:
      projectFiles.because.reset(token)
    log.info("%s in %s", toolName, where)
    return result

  def inProject(toolName, projectFolder, action):
    def worked():
      folder = checkedProjectFolder(projectFolder)
      projects.note(folder)
      return action(folder)
    return plain(answered(toolName, projectFolder, worked))

  def context(folder):
    return ProjectContext(tools, roots, folder)

  def withPictures(told):
    """An answer with the pictures it names in it, each scaled to what is seen of one."""
    shown = told.pop("shown", [])
    return [told, *(Image(data=data, format="png") for data in shown)]

  @tool
  def discover(words: str | None = None, name: str | None = None, area: str | None = None, limit: int = 8) -> dict:
    """Finds what there is for a task. words: the task in a few words ("paint out a moving mark", "fade the music under speech"):
    returns the operations of edit, the views of pictures, the readings of inspect and the tools that fit, best first. name: one
    of them, or several parted by commas, told exactly: every argument with its type and default, and how it is used. area: all of
    one area by name and purpose. With nothing: the areas, with the names in each."""
    return answered("discover", "the registry", lambda: discovery.discover({tool.name: tool.description for tool in server._tool_manager.list_tools()},
      words, name, area, limit))

  @tool
  def inspect(projectFolder: str, requests: list[dict], timeline: str = "main") -> dict:
    """Reads the project, several things in one call. requests: each {"reading": name, ...its arguments}, answered in order. The
    readings (discover tells each exactly):
    project; timelines; sources (search, tag, kind); source (source); uses (name, kind).
    shots (firstFrame, lastFrame, track, source, limit, cursor): what lies on a stretch, in short; shot (shot): all of one.
    curve (value, shot or track, atFrames, samples); shotTime (shot).
    map (at, shot, point, output): a frame, a time, a time of the song, a source's frame or a point, in every other clock and space.
    song (start, end): sections, lyrics, beats.
    resume: what a session that takes the project up needs; changes (fromEdit): what changed since; unlooked: what no picture has
    shown as it is now; candidates (length): the parts of the footage that suit a need; stale: what was worked out from
    something that has changed since."""
    def read(folder):
      if not requests:
        raise ProjectError("name one or more readings: [{\"reading\": \"shots\", \"firstFrame\": 0, \"lastFrame\": 100}]")
      project, told = context(folder), []
      for asked in requests:
        if not isinstance(asked, dict) or not isinstance(asked.get("reading"), str):
          raise ProjectError(f"a request is {{\"reading\": its name, ...its arguments}}, got {asked!r:.100}")
        given = {key: value for key, value in asked.items() if key != "reading"}
        told.append({"reading": asked["reading"], **asDict(registry.called("reading", asked["reading"], project, given, timeline))})
      return told[0] if len(told) == 1 else {"answers": told}
    return inProject("inspect", projectFolder, read)

  @tool
  def edit(projectFolder: str, operations: list[dict], timeline: str = "main", reason: str | None = None, keep: bool = True, expectedEdit: int | None = None,
      require: dict | None = None, pictures: list[dict] | None = None) -> list:
    """Changes the project by one or many operations in order, as one step: all of it is kept, as one entry of the history, or
    nothing. operations: each {"op": name, ...its arguments}, on timeline unless it states its own.
    Timing: placeShot trimShot slipShot slideShot moveShot splitShot removeShot shiftShotsAfter makeRoom setShotSpeed reverseShot freezeFrame
    setTransition addTake setActiveTake mendJoin. Layers: addTrack setValue setKeyframes animateFraming setMask patchShot followMotion
    stabilizeShot setBlendMode setOutput reframeShot. Colour: setColour setColourRange setLook matchColour correctDrift. Text: placeTitle
    changeTitle placeLyrics. Sound: setSound setMix and more. Project: createTimeline copyTimeline annotateSource setGrade setTextStyle.
    discover finds the others and tells each exactly; a wrong argument is answered with the right ones.
    An operation may carry an id, and a later one take what it made: {"op": "placeShot", "id": "a", ...}, then
    {"op": "setColour", "shot": {"ref": "a.shot"}, ...}.
    keep: false tries it: the same answer, and nothing changed. pictures: views, as for pictures, of the project as the edit leaves
    it, kept or not. expectedEdit: the edit the project was read at; it is refused if others changed it since. require: what must
    hold after, or nothing is kept: {"lengthUnchanged": true, "length": n, "startUnchanged": [shots], "onlyShots": [shots], "noNewGaps":
    true, "cutsAt": [frames]}. reason: why, in a line; the history keeps it.
    Nothing wipes earlier work unless told: such an operation is refused with what would be lost, until it says replace: true.
    Returns the edit's number, what each operation made, the net change shot by shot ([before, after]), which frames, outputs and
    other timelines it touches, and what has gone stale by it."""
    def changed(folder):
      look = None if not pictures else lambda project: looks.pictures(project, timeline, pictures, looks.Budget())
      result = editing.run(context(folder), timeline, operations, reason, expectedEdit, require, keep, look)
      looked = result.pop("look", {})
      return {**result, **({"pictures": looked.pop("views"), **looked} if looked else {})}
    return withPictures(inProject("edit", projectFolder, changed))

  @tool
  def pictures(projectFolder: str, requests: list[dict], timeline: str = "main", mostPictures: int = 6, mostPixels: int = 6000000) -> list:
    """Shows, several views in one call, the pictures in the answer. requests: each {"view": name, ...its arguments} (discover tells
    each exactly). Of the cut: frame (at, region, grid: one frame, close or whole); strip (frames, any list; or at; or shot); sheet
    (track: a contact sheet); cuts (every cut of a stretch as a row); cut, transition, matchCut, join (shot); layers (at: a frame taken
    apart); outputs (at). Of a shot: colour (scopes), look, mask, motion, shotTime, stabilized, title, nested. Of sound: mix, song.
    Of sources: sourceFrame, sourceStrip, sourceSheet, compareSources, motionTrack, matte. changes (fromEdit): only what changed since an
    edit, before and after. without (shot, omit): with and without one decision.
    mostPictures and mostPixels are the call's budget; what does not fit is named under notShown, to be asked for again. Every view
    says what it shows and what it leaves out."""
    return withPictures(inProject("pictures", projectFolder, lambda folder: looks.pictures(context(folder), timeline, requests, looks.Budget(mostPictures, mostPixels))))

  @tool
  def checkTimeline(projectFolder: str, timeline: str = "main", firstFrame: int | None = None, lastFrame: int | None = None, only: list[str] | None = None,
      sinceEdit: int | None = None) -> dict:
    """Measures the cut and sorts what it finds: faults (what a render stops at or shows wrong), toLookAt (what may be meant and is often
    not) and expected (what follows from the edit, counted by kind). only: the full facts of the parts named instead, such as ["cuts"]
    or ["sound"]: gaps, hidden, layered, unseen, blendedOntoBlack, looks, outputs, titles, keyframesOutsideTheirShot, sourceProblems,
    mediaProblems, flaggedFrames, sourcesNotAnalysed, outsideUsableRanges, cuts (each against the nearest beat and bar), reuse,
    shotLengths, conform, retimed, transitions, nested, doubledJoins, sound. sinceEdit: only what was not found at that edit. A stretch is checked up
    to 60 cuts at a time for cuts; nextFirstFrame goes on. It measures; whether a cut is good it cannot say."""
    return inProject("checkTimeline", projectFolder, lambda folder: looks.checked(context(folder), timeline, firstFrame, lastFrame, only, sinceEdit))

  @tool
  def renderCut(projectFolder: str, timeline: str = "main", draft: bool = False, firstFrame: int | None = None, lastFrame: int | None = None, output: str | None = None,
      width: int = 640, into: str | None = None, soundOnly: bool = False) -> dict:
    """Renders the cut, or firstFrame to lastFrame of it, with its sound, to a file. draft: true: small (width pixels), with the time and what is shown burned in, for the owner to give notes against:
    a slot of a film's plan by its name and what stands in it (6.4 layout), any other shot by its number. Otherwise final: every source read whole and checked
    against what was logged, at the timeline's size, or as output, one of its named outputs, at that output's size, framing, encoding
    and loudness. soundOnly: its sound alone, as a WAV file of 24 bits. What an earlier render made and no edit touched comes from
    the cache. Returns the file, how it was encoded, how much was made anew, and the frames no shot covers. into: the full path of an
    .mp4, for the sound alone a .wav, the render is also written to, for others to watch, in place of what lay there."""
    def rendered(folder):
      form = ".wav" if soundOnly else ".mp4"
      if into is not None and (not os.path.isabs(into) or not into.lower().endswith(form)):
        raise ProjectError(f"into is the full path of a file {form}, got {into!r:.200}")
      if soundOnly and draft:
        raise ProjectError("a draft is a picture with its sound; soundOnly renders the sound alone, as it is in the final render")
      end = None if lastFrame is None else lastFrame + 1
      told = cutReview.renderSound(context(folder), timeline, firstFrame, end, output) if soundOnly else (
        cutReview.renderCut(context(folder), timeline, firstFrame, end, width if draft else None, output))
      if into is not None:
        os.makedirs(os.path.dirname(into), exist_ok=True)
        shutil.copyfile(told["file"], into + ".partial")
        os.replace(into + ".partial", into)
        told["into"] = into
      return told
    return inProject("renderCut", projectFolder, rendered)

  libraryTools.register(tool, answered, inProject, context, tools, roots, projects.lately, withPictures)
  perceptionTools.register(tool, inProject, context, withPictures, optionalTime)
  return server


def asDict(value):
  return value if isinstance(value, dict) else {"found": value}
