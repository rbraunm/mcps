"""The plan of a film on its timeline: every planned shot is a shot of a track, a slot with its name in the plan, what it is to
show, the words over it and whether that is approved, and holds its place with a stand-in until the real picture is there. The
stand-in is a timeline of its own (standIn-<name>), so that a clip framed, slowed or drawn on for want of better leaves nothing
of that on the slot; when the real picture comes it goes in beside it as the active take, at its own size and speed.

Real pictures come from a folder, under their names in the plan: a film or a picture whose file's name begins with it ("5.3 the
thrust.mov"), or a folder so named with layers and layers.json, from the back to the front:

  {"layers": [{"file": "sky.mov", "away": 4000}, {"file": "figure.mov", "away": 0, "lightFrom": "ribbon"},
    {"file": "ribbon.mov", "away": 0, "blend": "screen", "name": "ribbon"}],
   "camera": {"x": [[0, -40], [60, 40]], "focus": 0}}

away is how many pixels behind the frame's plane a layer stands (sceneSpace.py), lightFrom the layer whose light falls on it,
and the camera's numbers are one each or keyframes [frame, value]. Such a folder becomes the timeline drawn-<name>."""
import json
import os
import re
from fractions import Fraction

from videoEdit import layerOperations, sourceLibrary, timelineEdits, timelineModel
from videoEdit.cutLayers import Layers
from videoEdit.keyframes import Keyframe
from videoEdit.projectFiles import ProjectError, isFile

filmEndings = (".mov", ".mp4", ".mkv", ".webm", ".png", ".tif", ".tiff", ".jpg")
stillEndings = (".png", ".tif", ".tiff", ".jpg")
layersFile = "layers.json"
standInName, drawnName = "standIn", "drawn"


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
  """What stands in a slot: drawn, or what kind of stand-in."""
  take = entry.activeTake
  if not take.standIn:
    return "drawn" if take.name.startswith(drawnName) else "final"
  return "card" if take.title is not None else take.note or take.kind if not take.showsMedia else take.note or "stand-in"


def cardText(plan):
  words = f"\n\n{plan.words}" if plan.words else ""
  return f"{plan.name}\n{plan.shows}{words}"


def card(timeline, plan):
  """A take that shows a slot's name, what it is to show and its words, on black."""
  title = timelineEdits.titleWith(timeline, cardText(plan)[:2000], timelineModel.TitleFont(family="Segoe UI"), {"size": Fraction(timeline.height, 24),
    "width": Fraction(timeline.width * 7, 10), "colour": "#C8C8C8", "outline": Fraction(0), "shadowOpacity": Fraction(0)})
  return timelineModel.Take(name="card", title=title, sourceIn=Fraction(0), standIn=True, note="card")


def drawnFiles(folder):
  """{name in the plan: the file or the folder of layers that is its real picture} of what a folder holds. A name is the first
  word of a file's or a folder's; where a film and a still have one name, the film is taken."""
  found, isStill = {}, {}
  for entry in sorted(os.scandir(folder), key=lambda entry: entry.name):
    stem, ending = os.path.splitext(entry.name)
    if entry.is_dir() and isFile(os.path.join(entry.path, layersFile)):
      name, still = entry.name.split(" ")[0], False
    elif entry.is_file() and ending.lower() in filmEndings:
      name, still = stem.split(" ")[0], ending.lower() in stillEndings
    else:
      continue
    if name in found and isStill[name] != still:
      if still:
        continue
    elif name in found:
      raise ProjectError(f"{folder} holds {name} twice: {os.path.basename(found[name])} and {entry.name}")
    found[name], isStill[name] = entry.path, still
  return found


def layersOf(path):
  """The layers and the camera a folder's layers.json states, checked."""
  try:
    with open(os.path.join(path, layersFile), encoding="utf-8") as held:
      stated = json.load(held)
    layers, camera = stated["layers"], stated.get("camera", {})
    strays = sorted({*stated} - {"layers", "camera"} | {key for layer in layers for key in {*layer} - {"file", "away", "blend", "name", "lightFrom", "opacity"}})
    names = [layer.get("name") or os.path.splitext(layer["file"])[0] for layer in layers]
  except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
    raise ProjectError(f"{os.path.join(path, layersFile)} does not state layers as shotPlan.py has them: {error!r:.200}") from error
  if strays or not layers or len(set(names)) != len(names):
    raise ProjectError(f"{os.path.join(path, layersFile)}: it has layers, each with file, away, blend, name, lightFrom and opacity, all of different names, and a "
      f"camera; got {strays or names}")
  return [{**layer, "name": name} for layer, name in zip(layers, names)], camera


def logged(edit, name, file):
  """Logs a file under a name, again where the file holds something new; says whether it was new."""
  if name in sourceLibrary.loggedNames(edit.folder):
    held = sourceLibrary.loadSource(edit.folder, name)
    if edit.tools.cache.contentOf(file)[0] == held.measured.identity.sha256:
      return False
  sourceLibrary.logSource(edit.tools, edit.roots, edit.folder, file, name, True)
  return True


def requirePainted(project, timeline, name):
  """Stops a set of layers whose camera shows a place where nothing is painted, with the place named."""
  for first, last, edges, shot in Layers(project, timeline).space.unpainted(0, timeline.length):
    layer = timeline.located(shot)[0].name
    raise ProjectError(f"on frames {first} to {last} the camera of {name} looks past the {' and '.join(edges)} edge of the layer {layer}, where nothing is "
      "painted: paint that layer larger, or move the camera less")


def layered(edit, name, path, slotTimeline, length):
  """Builds the timeline of a slot's layers anew; says whether anything in it was new."""
  layers, camera = layersOf(path)
  news = [logged(edit, f"{drawnName}-{name}-{layer['name']}", os.path.join(path, layer["file"])) for layer in layers]
  made = f"{drawnName}-{name}"
  if made in timelineModel.timelineNames(edit.folder):
    held = timelineModel.loadTimeline(edit.folder, made)
    timelineModel.changeTimeline(edit.folder, made, lambda cut: emptied(cut))
  else:
    held = None
    timelineModel.createTimeline(edit.folder, made, slotTimeline.frameRate, slotTimeline.width, slotTimeline.height, 0)

  def built(cut):
    shots = {}
    for layer in layers:
      track = plainTrack(layer["name"])
      timelineEdits.addTrack(cut, track)
      shots[layer["name"]] = cut.nextShot
      timelineEdits.placeShot(cut, track, 0, length, timelineEdits.newTake("a", f"{drawnName}-{name}-{layer['name']}", Fraction(0), False), Fraction(1), "place",
        "track")
      if "away" in layer:
        layerOperations.setDepth(cut, shots[layer["name"]], away=layer["away"])
      if "blend" in layer:
        timelineEdits.setBlend(cut, shots[layer["name"]], None, layer["blend"])
      if "opacity" in layer:
        timelineEdits.clearKeyframes(cut, shots[layer["name"]], None, "opacity", layerOperations.number(layer["opacity"]))
    for layer in layers:
      if "lightFrom" in layer:
        if layer["lightFrom"] not in shots:
          raise ProjectError(f"the layer {layer['name']} of {name} takes its light from {layer['lightFrom']!r}, which is no layer of it")
        layerOperations.setEffect(cut, "lightFrom", shot=shots[layer["name"]], options={"shot": shots[layer["lightFrom"]]})
    if camera:
      layerOperations.setCamera(cut, **{axis: held for axis, held in camera.items() if not isinstance(held, list)})
      for axis, held in camera.items():
        for frame, level in held if isinstance(held, list) else ():
          value = f"camera.{axis}"
          cut.setValue(value, timelineEdits.keyframes.withKeyframe(cut.value(value), Keyframe(frame=frame, value=layerOperations.number(level),
            interpolation="easeInOut", bezier=None)))
    return cut
  timelineModel.changeTimeline(edit.folder, made, built)
  edit.context = None
  after = timelineModel.loadTimeline(edit.folder, made)
  requirePainted(edit.project, after, name)
  return any(news) or held is None or asStated(after) != asStated(held)


def asStated(cut):
  """What a timeline of layers holds, whatever numbers its shots have."""
  tracks = {entry.shot: track.name for track in cut.tracks for entry in track.entries}
  return [json.loads(entry.model_dump_json(exclude={"shot", "effects"})) | {"light": [tracks.get(shot) for shot in entry.effectShots]} for entry in cut.entries], (
    None if cut.camera is None else cut.camera.model_dump_json())


def plainTrack(name):
  return re.sub(r"[^A-Za-z0-9]", "", name) or "layer"


def emptied(cut):
  cut.tracks, cut.camera = [], None
  return cut
