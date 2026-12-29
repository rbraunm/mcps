"""The inkwright MCP server: drawing and animation for Claude. A drawing is data in the project's folder."""
import contextlib
import json
import logging
import os
from typing import Annotated, Literal

import cv2
import numpy
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from projectHistory import Depended, HistoryError
from pydantic import Field

from artwork import handingOver, heads, movies, pictures, reading, studio
from artwork.crew import crew
from artwork.curves import DrawingError
from artwork.edits import Change
from artwork.exposure import unseenOf
from artwork.heads import Face
from artwork.pictures import Panel
from inkwrightMcp.dailyLog import configureLogging
from people import trying
from people.model import BodyPose, Eye
from stage import playing

serverName = "inkwright"
ffmpegVariable = "ffmpegFolder"
quickWidth, quickStep, fullWidth, filmWidth = 480, 2, 960, 1920
log = logging.getLogger("inkwrightMcp")
instructions = (
  "Drawing for Claude. A project is a folder of small JSON files; every tool takes it as projectFolder. A part is a "
  "drawing with named points, paths, constructions, controls and marks, in units of its own, x to the right and y "
  "down, angles in degrees clockwise from the right. A path is knots a curve runs through: \"x,y\", \"name=x,y\", a "
  "landmark \"inner\" or \"inner+2,-1\", a spot on another line \"lid@0.4\"; after it ! makes a corner, >angle the "
  "direction of travel, ~1.5 a straighter curve. Marks are painted in their order: a stroke runs along pieces of "
  "lines with a width for shares of its length, a fill lies within pieces of lines joined end to end (\"-lower\" "
  "runs one backwards, \"upper[inner..peak]\" takes a part of it), a part places another part, paint lays a "
  "picture. clip keeps a mark inside other marks, soft fades its edge, when shows it only for a range of a control. "
  "Constructions are shapes made from numbers: ellipse, blade, band, beside, between. A control's keys hold what "
  "values are when it stands there: {\"0\": {\"paths.upper.knots\": [...], \"marks.iris.opacity\": 0}}. Colours are "
  "named styles, and a palette gives them others for another light; poses are named settings of a part, with drawings "
  "swapped in; sheets place parts in a frame. A shot is an exposure sheet: columns, each with drawings (a part at a setting) from a frame on and moves (x, y, scale, turn, opacity, set.<control>) by keys, looked up on ones, twos or threes, under a camera. play makes it a movie and a sheet of its pictures. Addresses: eye, "
  "eye.marks.upperLine.weight, eye.paths.upper.knots.peak, eye.constructions.iris.width, styles.skin, poses.shout, "
  "sheets.heads, references.front, characters.smith, people.smith, stages.6.4.people.smith.does.@34.face (in a stage people go by who they are, things by what they are, and what is told by frames by @ and the frame). edit makes several changes as one entry of the history and reports what each "
  "touched, what stayed, and where a part is placed; read before it only what the change needs; picture shows "
  "things and references side by side in one window. The quick way to a drawing: importReference a concept picture, "
  "picture it with a grid, and draw all layers in one change with seen, the knots read off that picture in its pixels; "
  "then picture both side by side. head draws a head from a reference with its eyes, brows and mouth taken off the skin, so that tryHead can give it "
    "other faces and other light and hand them to a stage. take draws one thing as it lies in the reference: point at it, name its tones and "
  "what lies beside it. locks draws hair or torn cloth as named locks, root to tip, each with its dark under it and all with the wind as a control. sway gives hair and "
  "cloth to the wind. Before a shot is drawn it is staged and played: seeStage, playStages. A person (people.smith) is a body in space: bones of fixed length, joints with limits, volumes; "
  "tryPoses puts it into poses said by what is meant and measures them, before anything is drawn on it. A character has versions; a shot's cast refuses drawings of another; history lists, compares, takes back and names points.")


@contextlib.contextmanager
def told():
  try:
    yield
  except (DrawingError, Depended, HistoryError) as error:
    log.warning("refused: %s", type(error).__name__)
    raise ToolError(str(error)) from error


def viewOf(library, name):
  """A reference as a view of a sheet beside a body."""
  panel = Panel(of=f"references.{name.removeprefix('references.')}")

  def painted(window, scale):
    picture, _ = pictures.panelPicture(panel.model_copy(update={"window": window}), library, None, round(window[2] * scale))
    return (picture.clip(0, 1) * 255 + 0.5).astype(numpy.uint8)
  return trying.SheetView(name, pictures.windowOf(panel, library), painted)


def buildServer(environment):
  machine = environment.get("LOCALAPPDATA", "")
  if not os.path.isabs(machine):
    raise SystemExit("LOCALAPPDATA is not set, so the folder for this machine's log cannot be found")
  ffmpeg = os.path.join(environment.get(ffmpegVariable, ""), "ffmpeg.exe")
  if not os.path.isabs(ffmpeg) or not os.path.isfile(ffmpeg):
    raise SystemExit(f"the {ffmpegVariable} environment variable must name the folder holding ffmpeg.exe")
  configureLogging(os.path.join(machine, serverName, "logs"), serverName)
  server = MCPServer(serverName, instructions=instructions)

  def noted(opened, result):
    """An answer as one line of JSON, with what opening the project found when it found something."""
    notes = opened.history.takeNotes()
    return json.dumps({"found": notes, **result} if notes else result, ensure_ascii=False)

  @server.tool(structured_output=False)
  def createProject(projectFolder: str) -> str:
    """Makes a folder a project of drawings, with a history of its own."""
    with told():
      studio.createProject(projectFolder)
    return json.dumps({"project": projectFolder})

  @server.tool(structured_output=False)
  def importReference(projectFolder: str, name: str, file: str, reason: str,
      crop: tuple[int, int, int, int] | None = None, origin: tuple[float, float] = (0, 0), pixelsPerUnit: float = 1,
      about: str = "", clear: bool = False, part: str | None = None) -> str:
    """Copies a picture, or its crop [left, top, width, height] in pixels, into the project to draw from. origin is
    the pixel of the crop where the drawing's 0,0 lies, and pixelsPerUnit how many of its pixels make a unit. A whole
    drawing made elsewhere on a plain even ground comes in with clear, which takes that ground away, and with part,
    the name of a part that then shows it where it lies: a column exposes that part on its frames like any other."""
    with told():
      opened = studio.openProject(projectFolder)
      report = opened.importReference(name, file, crop, origin, pixelsPerUnit, about, reason, clear, part)
      return noted(opened, {"edit": report["edit"], "reference": f"references.{name}"})

  @server.tool(structured_output=False)
  def read(projectFolder: str, what: list[str] = [], whole: bool = False, like: str | None = None) -> str:
    """Reads things by address. Without one, how many things of each kind the project has, and with like those whose name holds it, a line each; a part gives
    its outline (names, controls with their ranges, marks in order) and with whole everything in it; an address inside a part gives that value."""
    with told():
      opened = studio.openProject(projectFolder)
      with opened.library() as library:
        result = {address: reading.readAddress(library, opened.dependencies, address, whole) for address in what} \
          if what else reading.overview(library, opened.history.last, like)
      return noted(opened, result)

  @server.tool(structured_output=False)
  def edit(projectFolder: str, reason: str, changes: Annotated[list[Change], Field(min_length=1)], dryRun: bool = False,
      expected: int | None = None, look: list[Panel] = [], width: int = 480) -> list:
    """Makes changes in order as one step: all of them or none. put makes or replaces a thing whole, set changes one
    value (to, times or plus), remove, copy. times and plus also change the values a control's keys hold, unless keys
    is leave. bend turns what lies beyond a line of a part, as at a joint; carry gives a part the control that carries
    it into another drawing of the same layers, for the drawings in between. In a stage put makes the lists on the way that were left unsaid. look shows each panel before and after.
    reason is one line, the note this answers. expected is the edit the project was last read at."""
    with told():
      opened = studio.openProject(projectFolder)
      report, before, after = opened.edit(reason, changes, dryRun, expected, pictures.neededBy(look))
      if not look:
        return [noted(opened, report)]
      path, _ = pictures.makeComparison(opened, before, after, look, width)
      return [Image(path=path), noted(opened, {"picture": path, **report})]

  @server.tool(structured_output=False)
  def picture(projectFolder: str, panels: Annotated[list[Panel], Field(min_length=1, max_length=40)], columns: int = 4,
      width: int | None = None, window: tuple[float, float, float, float] | None = None) -> list:
    """One picture of panels side by side, each width pixels wide, 1920 across all of a row when left out, and showing window, [left, top, width, height] in
    units; without one, a part shows all of itself, a sheet its frame and a reference its picture. A panel is of a part,
    sheets.<name> or references.<name>, at a set of controls and poses, as it is or at an edit; its view is plain,
    lines (paths, knots and landmarks by name), silhouette, grey or mirror; over lays it on another thing (how: mix,
    difference, under), grid draws lines at that many units with their numbers, and ground is the colour behind what is
    drawn, white unless said: a dark drawing is judged on dark."""
    with told():
      opened = studio.openProject(projectFolder)
      path, shown = pictures.makePicture(opened, panels, columns, width or filmWidth // min(columns, len(panels)), window)
      return [Image(path=path), noted(opened, {"picture": path, "panels": shown})]

  @server.tool(structured_output=False)
  def beside(projectFolder: str, of: str, aims: Annotated[list[str], Field(max_length=4)] = [], frame: int | None = None) -> list:
    """A drawing to be judged: of, a part, a sheet or a frame of a shot, as large as the film shows it, 1920 wide; the same as it was when it was last kept, if it
    was; and what it is aimed at side by side, references by name: its concept picture and the look's anchor. The kept one stays unless the new one is clearly nearer to
    what it is aimed at: a tie is the old one's. To keep the new one, history with do keep and thing; to go back, history with do takeBack, at the point told here, and thing.
    of somebody, people.<who>: the heads of his sheet in one row, each as large as the others, joined to the neck at one height, with level lines across them all: the same
    man has his eyes, nose, mouth and chin on the same lines in every view that is seen from the same height."""
    with told():
      opened = studio.openProject(projectFolder)
      made, kept = pictures.besideOf(opened, of, frame, aims, filmWidth)
      return [*(Image(path=path) for path in made), noted(opened, {"pictures": made, "kept": kept or "never kept yet"})]

  @server.tool(structured_output=False)
  def tryPoses(projectFolder: str, person: str, poses: list[BodyPose] = [],
      eyes: Annotated[list[Eye], Field(max_length=8)] = [], halfway: Annotated[int, Field(ge=0, le=5)] = 0,
      blind: bool = False, height: Annotated[int, Field(ge=60, le=1400)] = 330,
      columns: Annotated[int, Field(ge=1, le=12)] = 6, beside: list[Panel] = [], sheet: list[str] = []) -> list:
    """Puts a person into poses and shows them together: small and black, as a stranger would have to read them, and as
    bodies, his left side warm and his right cool, a standing man height pixels tall, seen from the eye each pose names, or from
    each of eyes. Lengths are heads. With each pose come facts, measured as it is seen first. halfway adds so many bodies on the way from each pose to the next, by the way its hands name; blind a picture of the black figures
    alone, shuffled, and which is which; sheet names references that show him, one for each eye, imported in head lengths with 0,0 on the ground under him: each stands before
    his body at the same size, the feet on one line, with the outline of the body in red over it; beside lays other pictures in a row above them. Without poses, those the person has. A pose out of reach is refused alone and says
    by how much."""
    with told():
      opened = studio.openProject(projectFolder)
      with opened.library() as library:
        known = library.person(person)
        views = [viewOf(library, name) for name in sheet]
        picture, facts, blindly = trying.tried(known, poses or known.poses, eyes, halfway, height, columns, views)
      if beside:
        above = cv2.imdecode(numpy.fromfile(pictures.makePicture(opened, beside, columns, round(picture.shape[1] / columns) - pictures.gap, None)[0], numpy.uint8), cv2.IMREAD_COLOR)[..., ::-1]
        picture = trying.stacked([above, picture])
      path = pictures.writePNG(opened.folder, picture, "poses")
      result = {"picture": path, "poses": facts}
      if blind:
        result["blind"] = {"picture": pictures.writePNG(opened.folder, blindly[0], "blind"), "order": blindly[1]}
      return [Image(path=path), noted(opened, result)]

  @server.tool(structured_output=False)
  def tryHead(projectFolder: str, head: str, faces: Annotated[list[Face], Field(min_length=1, max_length=8)], large: Annotated[int, Field(ge=120, le=1200)] = 420,
      into: str | None = None, who: str | None = None, tall: Annotated[int, Field(ge=60, le=2000)] = 700) -> list:
    """Shows faces of a head drawn by the change head: in a row after the picture it was drawn from, large pixels high, and below as small as in a film 240 wide,
    where a stranger has to read them. A face is poses of the head, or controls set. into, the folder heads of a stage, writes each face, which then needs a name, for the
    stage: <name>.png clear and without its shadow, <name> shadow.png, and <name>.json with who he is, where in it the head sits on the neck, how many pixels make a head
    and from where it is seen; tall is how many that are."""
    with told():
      opened = studio.openProject(projectFolder)
      if into is not None and (who is None or any(face.name is None for face in faces)):
        raise DrawingError("what is handed to a stage needs who he is and a name for each face")
      with opened.library() as library:
        reference = library.part(head).drawnFrom
        library.sealed([head, *([f"references.{reference.reference}"] if reference else [])], [pose for face in faces for pose in face.poses])
      picture = heads.shown(library, head, [(face.poses, face.set) for face in faces], large)
      written = [heads.handedOver(library, head, face.poses, face.set, who, into, tall, face.name) for face in faces] if into is not None else []
      path = pictures.writePNG(opened.folder, picture, head)
      return [Image(path=path), noted(opened, {"picture": path, **({"written": written} if written else {})})]

  @server.tool(structured_output=False)
  def headsBetween(projectFolder: str, first: str, second: str, count: Annotated[int, Field(ge=1, le=24)], into: str, who: str, name: str,
      tall: Annotated[int, Field(ge=60, le=2000)] = 700) -> dict:
    """Writes count drawings between two faces, poses of two heads, for a stage: somebody grows older or becomes another. The heads are drawn with points of the same
    names, crown among them: eyes' corners, nose, corners of the mouth, chin, ear, neck. These move over, the colours change, and the second head comes down over the first
    from the crown. The drawings are name1, name2 and on, as tryHead writes a face."""
    with told():
      opened = studio.openProject(projectFolder)
      with opened.library() as library:
        library.sealed([library.pose(pose).part for pose in (first, second)], [first, second])
      return noted(opened, {"written": heads.handedOverBetween(library, first, second, count, who, into, tall, name)})

  @server.tool(structured_output=False)
  def play(projectFolder: str, shot: str, quick: bool = True, width: int | None = None, sheetWidth: int = 300, columns: int = 6,
      movie: bool = True, clear: bool = False, into: str | None = None) -> list:
    """Works a shot out: a movie of it, a sheet of every different picture with its frame and how long it stays, and
    its exposure sheet as text. quick shows it small, 480 pixels wide, and a new picture on every second frame at most, to judge
    the movement by; without it every frame is painted, 960 wide unless width says otherwise. clear makes the movie a .mov with an alpha channel, to lay over something else. into, a
    folder, hands the shot over in place of the movie: every column, and the landscape behind and before them, as a film of
    its own at that width with an alpha channel, and layers.json, which an editor lays them by. What gives light (a
    column with isLight or a fire, a part with a halo) is named there and comes without its halo; the camera is in every film."""
    with told():
      crew.gather()
      opened = studio.openProject(projectFolder)
      with opened.library() as library:
        unseen = unseenOf(library, shot)
        library.sealed([f"shots.{shot}"], [])
      stated = library.shot(shot)
      isQuick = quick or into is not None
      states = movies.framesOf(library, stated, quickStep if isQuick else 1)
      painted = movies.paintedFrames(library, shot, states, (width or (quickWidth if quick else fullWidth)) if movie and into is None else sheetWidth, clear)
      path, count = movies.drawingSheet(opened.folder, shot, states, painted, columns, sheetWidth)
      result = {"sheet": path, "pictures": count, "frames": stated.length, "exposures": movies.chart(stated),
        **({"slidings": found} if (found := movies.slidings(stated, movies.framesOf(library, stated))) else {}), **({"notSeen": unseen} if unseen
        else {})}
      if into is not None:
        result = {"into": into, "layers": handingOver.handOver(library, shot, into, width or fullWidth, ffmpeg), **result}
      elif movie:
        result = {"movie": movies.writeMovie(opened.folder, shot, ffmpeg, stated, states, painted, clear), **result}
      return [Image(path=path), noted(opened, result)]

  @server.tool(structured_output=False)
  def seeStage(folder: str, places: str, name: str, frames: list[int], width: int = 640, version: str = "stages") -> list:
    """Frames of the layout of one staged shot, folder/stages/<name>.json: people drawn as figures where they wear what a figure draws and as plain ones where not, each with the head of his sheet (people/<who>.json, drawn) where
    the slot sees him from the side it is drawn from, place, things, light and all that changes by then. A layout says
    who is where, what he does and from where it is seen; it is never the film's picture. For work on a stage: change its file and look again. version: the folder
    in folder with the stage files; places: the folder of the places. Tells what playStages tells of it."""
    with told():
      if not 1 <= len(frames) <= 12:
        raise DrawingError("one to twelve frames are seen at once")
      path, lines = playing.seen(folder, places, name, frames, width, version)
      return [Image(path=path), json.dumps({"picture": path, "told": lines}, ensure_ascii=False)]

  @server.tool(structured_output=False)
  def playStages(folder: str, places: str, names: list[str] | None = None, sideBySide: bool = False, width: int = 640,
      version: str = "stages") -> list:
    """Plays the layouts of staged shots: folder/stages/<name>.json, with the people of folder/people and the places <place>.json in the folder places. Each
    becomes a small film on twos, folder/played/<name>.mp4, with <name>.json beside it: how far the eye goes from drawing to drawing, and for drawing heads who is seen how large, from which side and with which head (that of his sheet, a picture, or his own in space); without names all
    are played. A stage that cannot be played is a red card that says why. Returns by name where the line between two people is
    crossed and where the eye had to go elsewhere, and for up to six shots a sheet of them a third of a second
    apart. sideBySide: also one film with the named ones beside each other, for unlike stagings of a shot (6.4 and 6.4b).
    version: another folder of stage files in folder, played into played/<version>."""
    with told():
      crew.gather()
      into = os.path.join(folder, "played") if version == "stages" else os.path.join(folder, "played", version)
      lines, played, refused = playing.playedInto(folder, places, names, into, ffmpeg, width, version)
      result = {**({"NOT WHOLE, refused": refused} if refused else {}), "played": len(played), "into": into, "told": lines}
      if sideBySide:
        if len(played) not in (2, 3):
          raise DrawingError("two or three shots are laid side by side: name them")
        result["sideBySide"] = playing.besideOneAnother(into, played, ffmpeg)
      if len(played) > 6:
        return [json.dumps(result, ensure_ascii=False)]
      path = playing.sheetOf(into, played)
      return [Image(path=path), json.dumps({**result, "sheet": path}, ensure_ascii=False)]

  @server.tool(structured_output=False)
  def export(projectFolder: str, of: str, width: int, poses: list[str] = [], set: dict[str, float] = {},
      clear: bool = True) -> str:
    """The drawing alone as a PNG of a width in pixels, transparent where nothing is drawn if clear."""
    with told():
      opened = studio.openProject(projectFolder)
      with opened.library() as library:
        library.sealed([of], poses)
      return noted(opened, {"picture": pictures.exportPicture(opened, of, poses, set, width, clear)})

  @server.tool(structured_output=False)
  def history(projectFolder: str, do: Literal["list", "difference", "takeBack", "undo", "namePoint", "keep"] = "list",
      thing: str | None = None, at: int | str | None = None, to: int | str | None = None, edits: list[int] = [],
      name: str | None = None, reason: str | None = None, limit: int = 20) -> str:
    """list gives the edits, newest first, all or those of one thing; difference what differs between edit or point at
    and to; takeBack brings the project, or one thing, back to how it was at an edit or point; undo takes back single
    edits and leaves later ones standing; namePoint names the state at an edit, or now; keep names the state as it is now the one thing is kept at, which beside
    then shows next to what comes after. Taking back is itself an edit."""
    with told():
      opened = studio.openProject(projectFolder)
      if do == "keep":
        needed(thing=thing)
        return noted(opened, {"kept": opened.history.keep(thing)})
      result = historyAnswer(opened, do, thing and studio.thingFile(thing), at, to, edits, name, reason, limit)
      return noted(opened, result)
  return server


def historyAnswer(opened, do, thing, at, to, edits, name, reason, limit):
  history = opened.history
  if do == "list":
    return {"edits": [{"edit": entry.edit, "reason": entry.reason, "time": entry.time, "touched":
      [f"{studio.nameOf(path)}{'' if how == 'changed' else ' ' + how}" for path, how in entry.touched.items()],
      **({"points": entry.points} if entry.points else {})} for entry in history.entries(limit, thing)]}
  if do == "difference":
    needed(at=at, to=to)
    return {"changes": studio.told(history.difference(at, to, thing))}
  if do == "takeBack":
    needed(at=at)
    return {"edit": history.takeBack(at, thing, reason)}
  if do == "undo":
    return {"edit": history.undo(edits, reason)}
  needed(name=name)
  return {"point": name, "edit": history.namePoint(name, at)}


def needed(**given):
  absent = [name for name, value in given.items() if value is None]
  if absent:
    raise DrawingError(f"this needs {', '.join(absent)}")
