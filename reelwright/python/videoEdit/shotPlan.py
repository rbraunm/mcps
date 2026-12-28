"""The plan of a film on its timeline: every planned shot is a shot of a track, a slot with its name in the plan, what it is to
show, the words over it and whether that is settled, and holds its place with a stand-in until the real picture is there. The
stand-in is a timeline of its own (standIn-<name>), so that a clip framed, slowed or drawn on for want of better leaves nothing
of that on the slot; when a real picture comes it goes in beside it as the active take, at its own size and speed.

Real pictures come in rounds and at two stages, held (a drawing that stands for the slot's length) and moving (the shot), each
from a folder of its own, under their names in the plan: a film or a picture whose file's name begins with it ("5.3 the
thrust.mov"); several held drawings of one slot as 5.3a, 5.3b and so on, shown one after another; or a folder so
named with layers and layers.json, from the back to the front:

  {"layers": [{"file": "sky.mov", "away": 4000}, {"file": "figure.mov", "away": 0, "lightFrom": "ribbon"},
    {"file": "ribbon.mov", "away": 0, "blend": "screen", "name": "ribbon"}],
   "camera": {"x": [[0, -40], [60, 40]], "focus": 0},
   "operations": [{"op": "setEffect", "shot": {"ref": "figure.shot"}, "kind": "softness"}]}

inkwright's play writes such a folder. A layer with "isLight": true gives light: a copy of it lies under it as <name>Glow, with the
look celGlow, and operations may name it (another colour of light, a light falling on a figure).

away is how many pixels behind the frame's plane a layer stands (sceneSpace.py), lightFrom the layer whose light falls on it,
and the camera's numbers are one each or keyframes [frame, value]. operations are those of an edit, worked on the layers' own timeline
once they lie there, a layer's shot and track named as {"ref": "figure.shot"} and {"ref": "figure.track"}: all that makes the shot
out of its layers stands beside them, and a layer drawn anew falls into it. A folder or several drawings become a
timeline. The files are copied into the project's folder drawn. Every picture brought in is a take of its own, moving-2 the second moving one; what changed in the folder since is a
new take, and the older ones stay."""
import dataclasses
import hashlib
import json
import os
import re
import shutil
from fractions import Fraction

from videoEdit import layerOperations, songMap, sourceLibrary, timelineEdits, timelineModel
from videoEdit.cutLayers import Layers
from videoEdit.keyframes import Keyframe
from videoEdit.projectFiles import ProjectError, isFile

filmEndings = (".mov", ".mp4", ".mkv", ".webm", ".png", ".tif", ".tiff", ".jpg")
stillEndings = (".png", ".tif", ".tiff", ".jpg")
layersFile, drawnFolder = "layers.json", "drawn"
standInName, standInKinds, drawnStages = "standIn", ("clip", "concept picture"), ("held", "layout", "moving")
drawnAs = {"held": "rough drawing", "layout": "layout", "moving": "moving"}


class Unpainted(ProjectError):
  """A camera that looks past the edge of what is painted."""


def slots(timeline):
  """(track, entry) of every planned shot, in the order of the film."""
  return sorted(((track, entry) for track in timeline.allTracks for entry in track.entries if entry.plan is not None),
    key=lambda found: found[1].start)


def slot(timeline, name):
  found = [(track, entry) for track, entry in slots(timeline) if entry.plan.name == name]
  if not found:
    raise ProjectError(f"the plan has no shot {name!r:.40}; it has {[entry.plan.name for _, entry in slots(timeline)][:80]}")
  return timeline.located(found[0][1].shot)


def standing(entry):
  """What stands in a slot: moving, a rough drawing, or what kind of stand-in; final for a take that is neither."""
  take = entry.activeTake
  return drawnAs[take.stage] if take.stage in drawnStages else "final" if take.stage == "" else "card" if take.title is not None else take.note or "stand-in"


@dataclasses.dataclass
class Row:
  """A row of the plan's tables: when it starts and ends, and what it says by the fields of a planned shot."""
  start: Fraction
  end: Fraction
  said: dict


# How the heading of a column begins, and what it holds.
columns = {"#": "name", "in": "in", "out": "out", "lyric": "words", "words": "words", "picture": "shows", "staging": "staging", "animation": "animation", "state": "state", "like": "like"}
timePattern = re.compile(r"(\d+):(\d\d(?:\.\d+)?)")


def timeOf(text, where):
  found = timePattern.search(text)
  if not found:
    raise ProjectError(f"{where} has no time such as 1:05.82, but {text!r:.40}")
  return int(found[1]) * 60 + Fraction(found[2])


def rowsOf(path):
  """The shots of a plan, from every table of the file that has a #, an In, an Out and a picture."""
  if not os.path.isabs(path) or not isFile(path):
    raise ProjectError(f"the plan is a Markdown file by its full path, got {path!r:.200}")
  rows, heads = [], None
  with open(path, encoding="utf-8") as file:
    for line in file:
      cells = [cell.strip().replace("**", "") for cell in line.strip().strip("|").split("|")] if line.startswith("|") else []
      if not cells:
        heads = None
      elif heads is None:
        heads = [next((field for start, field in columns.items() if cell.lower().startswith(start)), None) for cell in cells]
      elif {"name", "in", "out", "shows"} <= set(heads) and not set("".join(cells)) <= set(":- "):
        said = {field: cell for field, cell in zip(heads, cells) if field}
        start, end = (timeOf(said.pop(edge), f"{said['name']}, {edge}") for edge in ("in", "out"))
        if "like" in said:
          said["like"] = [name.strip() for name in said["like"].split(",") if name.strip()]
        rows.append(Row(start, end, said))
  if not rows:
    raise ProjectError(f"{path} has no table with the columns #, In, Out and picture")
  late = [after.said["name"] for before, after in zip(rows, rows[1:]) if after.start < before.start or after.end <= after.start]
  if late or len({row.said["name"] for row in rows}) != len(rows):
    raise ProjectError(f"the plan gives its shots in order, each once, and longer than nothing: look at {late or 'names that come twice'}")
  return rows


def plannedOf(row, timeline, first, length, before):
  """The slot as the plan has it, with what the plan has no column for as it was."""
  points = []
  for sentence in re.split(r"(?<=[.;:!?])\s+", row.said["shows"]):
    for found in re.finditer(r"\((\d+:\d\d(?:\.\d+)?)\)", sentence):
      frame = timeline.songStart + round(timeOf(found[1], row.said["name"]) * timeline.frameRate) - first
      if 0 <= frame < length:
        points.append(timelineModel.PlannedPoint(frame=frame, says=sentence))
  kept = {} if before is None else before.model_dump(include={"like", "state", "isStartOpen"})
  return timelineModel.Planned(**{**kept, **row.said}, points=points or (before.points if before else []))


def card(timeline, plan):
  """A take that shows a slot's name and what it is to show, on black."""
  title = timelineEdits.titleWith(timeline, f"{plan.name}\n{plan.shows}"[:2000], timelineModel.TitleFont(family="Segoe UI"), {"size": Fraction(timeline.height, 15),
    "width": Fraction(timeline.width * 8, 10), "colour": "#FFFFFF", "outline": Fraction(0), "shadowOpacity": Fraction(0)})
  return timelineModel.Take(name="card", title=title, sourceIn=Fraction(0), stage="standIn", note="card")


def drawnFiles(folder, names):
  """{name in the plan: [the file, the files a, b, ... in order, or the folder of layers that is its picture]} of what a folder
  holds, and the entries of it that are no slot's, or of several ("C1 and C2 ..."). The name is the first word of a file's or a folder's; where a film and a
  still have one name, the film is taken."""
  found, strays = {}, []
  for entry in sorted(os.scandir(folder), key=lambda entry: entry.name):
    stem, ending = os.path.splitext(entry.name)
    isLayered = entry.is_dir() and isFile(os.path.join(entry.path, layersFile))
    if not isLayered and not (entry.is_file() and ending.lower() in filmEndings):
      continue
    word = (entry.name if isLayered else stem).split(" ")[0]
    name, part = (word, "") if word in names else (word[:-1], word[-1:].lower())
    following = (entry.name if isLayered else stem).split(" ")[1:3]
    isOfSeveral = len(following) == 2 and following[0] == "and" and following[1] in names
    if name not in names or isOfSeveral or (part and not ("a" <= part <= "z")):
      strays.append(entry.name)
      continue
    held = found.setdefault(name, {})
    isFilm = not isLayered and ending.lower() not in stillEndings
    if part in held and held[part][1] == isFilm:
      raise ProjectError(f"{folder} holds {word} twice: {os.path.basename(held[part][0])} and {entry.name}")
    if part not in held or isFilm:
      held[part] = (entry.path, isFilm)
  for name, held in found.items():
    if "" in held and len(held) > 1:
      raise ProjectError(f"{folder} holds {name} whole and in parts {sorted(part for part in held if part)}: one of the two")
  return {name: [held[part][0] for part in sorted(held)] for name, held in found.items()}, strays


def turns(folder, timeline, entry, count):
  """The frames of a slot on which each of so many drawings starts, and the slot's length: at the last of the points the plan
  names inside it, where it names enough, else on the song's beats nearest to equal shares."""
  points = sorted({point.frame for point in entry.plan.points if point.frame > 0})[1 - count:] if count > 1 else []
  if len(points) != count - 1:
    song = songMap.loadSong(folder)
    beats = [] if song is None or song.beatMap is None else [timeline.frameAt(time + timeline.songStart / timeline.frameRate) - entry.start for time in song.beatMap.beats]
    points = []
    for place in range(1, count):
      even, least = entry.length * place // count, (points[-1] if points else 0) + 1
      points.append(min((beat for beat in beats if least <= beat <= entry.length - count + place), key=lambda beat: abs(beat - even), default=max(even, least)))
  return [0, *points, entry.length]


def digestOf(tools, paths, bounds):
  """What says whether pictures are the ones brought in before: the contents of their files, by their names, and when they
  take turns."""
  told = hashlib.sha256(repr(bounds).encode("ascii") if len(paths) > 1 else b"")
  for path in paths:
    files = [path] if not os.path.isdir(path) else [os.path.join(path, layersFile), *(os.path.join(path, layer["file"]) for layer in layersOf(path)[0])]
    for file in files:
      if not isFile(file):
        raise ProjectError(f"{file} is not there")
      told.update(tools.cache.contentOf(file)[0].encode("ascii"))
  return told.hexdigest()[:12]


def layersOf(path):
  """The layers, the camera and the operations a folder's layers.json states, checked."""
  try:
    with open(os.path.join(path, layersFile), encoding="utf-8") as held:
      stated = json.load(held)
    layers, camera, operations = stated["layers"], stated.get("camera", {}), stated.get("operations", [])
    strays = sorted({*stated} - {"layers", "camera", "operations"} | {key for layer in layers for key in {*layer} - {"file", "away", "blend", "name", "lightFrom", "opacity", "isLight"}})
    names = [layer.get("name") or os.path.splitext(layer["file"])[0] for layer in layers]
  except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
    raise ProjectError(f"{os.path.join(path, layersFile)} does not state layers as shotPlan.py has them: {error!r:.200}") from error
  if strays or not layers or len(set(names)) != len(names) or not isinstance(operations, list):
    raise ProjectError(f"{os.path.join(path, layersFile)}: it has layers, each with file, away, blend, name, lightFrom, opacity and isLight, all of different names, a "
      f"camera, and a list of operations; got {strays or names}")
  stated = []
  for layer, name in zip(layers, names):
    if layer.get("isLight"):
      if f"{name}Glow" in names:
        raise ProjectError(f"{os.path.join(path, layersFile)}: {name} gives light, so the name {name}Glow is that of its glow")
      stated.append({**layer, "name": f"{name}Glow", "of": name})
    stated.append({**layer, "name": name})
  return stated, camera, operations


def logged(edit, name, file):
  """Logs a drawn picture from a copy of it in the project: the folder it came from is drawn into again, and a take has to stay
  what it was."""
  copied = os.path.join(edit.folder, drawnFolder, name + os.path.splitext(file)[1].lower())
  os.makedirs(os.path.dirname(copied), exist_ok=True)
  shutil.copyfile(file, copied)
  sourceLibrary.logSource(edit.tools, edit.roots, edit.folder, copied, name, True)
  return edit.project.source(name)


def fresh(edit, own, cut):
  """An empty timeline of a name, one left by a round that came to nothing among them."""
  if own in timelineModel.timelineNames(edit.folder):
    timelineModel.changeTimeline(edit.folder, own, emptied)
  else:
    timelineModel.createTimeline(edit.folder, own, cut.frameRate, cut.width, cut.height, 0)


def inTurn(edit, own, paths, cut, bounds):
  """The timeline own of drawings shown one after another."""
  fresh(edit, own, cut)
  names = [f"{own}-{place}" for place in range(1, len(paths) + 1)]
  for name, path in zip(names, paths):
    logged(edit, name, path)

  def built(made):
    timelineEdits.addTrack(made, "drawings")
    for name, start, end in zip(names, bounds, bounds[1:]):
      timelineEdits.placeShot(made, "drawings", start, end - start, timelineEdits.newTake("a", name, Fraction(0), False), Fraction(1), "place", "track")
    return made
  timelineModel.changeTimeline(edit.folder, own, built)


def requirePainted(project, timeline, name):
  """Stops a set of layers whose camera shows a place where nothing is painted, with the place named."""
  for first, last, edges, shot in Layers(project, timeline).space.unpainted(0, timeline.length):
    layer = timeline.located(shot)[0].name
    raise Unpainted(f"on frames {first} to {last} the camera of {name} looks past the {' and '.join(edges)} edge of the layer {layer}, where nothing is "
      "painted: paint that layer larger, or move the camera less")


def layered(edit, own, path, cut, length):
  """The timeline own of the layers of a folder, back to front, at their distances before its camera: {layer: its shot and track}."""
  layers, camera, _ = layersOf(path)
  for layer in layers:
    if "of" not in layer:
      logged(edit, f"{own}-{layer['name']}", os.path.join(path, layer["file"]))
  fresh(edit, own, cut)

  shots = {}

  def built(cut):
    for layer in layers:
      track = plainTrack(layer["name"])
      timelineEdits.addTrack(cut, track)
      shots[layer["name"]] = cut.nextShot
      timelineEdits.placeShot(cut, track, 0, length, timelineEdits.newTake("a", f"{own}-{layer.get('of', layer['name'])}", Fraction(0), False), Fraction(1), "place",
        "track")
      if "away" in layer:
        layerOperations.setDepth(cut, shots[layer["name"]], away=layer["away"])
      if "of" in layer:
        layerOperations.stylize(cut, "celGlow", shots[layer["name"]])
      elif "blend" in layer:
        timelineEdits.setBlend(cut, shots[layer["name"]], None, layer["blend"])
      if "opacity" in layer:
        timelineEdits.clearKeyframes(cut, shots[layer["name"]], None, "opacity", layerOperations.number(layer["opacity"]))
    for layer in layers:
      if "lightFrom" in layer:
        if layer["lightFrom"] not in shots:
          raise ProjectError(f"the layer {layer['name']} of {path} takes its light from {layer['lightFrom']!r}, which is no layer of it")
        layerOperations.setEffect(cut, "lightFrom", shot=shots[layer["name"]], options={"shot": shots[layer["lightFrom"]]})
    if camera:
      layerOperations.setCamera(cut, **{axis: held for axis, held in camera.items() if not isinstance(held, list)})
      for axis, held in camera.items():
        for frame, level in held if isinstance(held, list) else ():
          value = f"camera.{axis}"
          cut.setValue(value, timelineEdits.keyframes.withKeyframe(cut.value(value), Keyframe(frame=frame, value=layerOperations.number(level),
            interpolation="easeInOut", bezier=None)))
    return cut
  timelineModel.changeTimeline(edit.folder, own, built)
  return {name: {"shot": shot, "track": plainTrack(name)} for name, shot in shots.items()}


def plainTrack(name):
  return re.sub(r"[^A-Za-z0-9]", "", name) or "layer"


def emptied(cut):
  cut.tracks, cut.camera = [], None
  return cut
