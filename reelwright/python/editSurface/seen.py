"""What has been looked at. Every picture of the cut is noted: which frames of which shots it showed, and how each shot was
then. A shot that is changed since counts as not looked at; that a picture was shown says nothing of what was thought of it."""
import hashlib
import json
import os

from videoEdit.projectFiles import derivedFolder, lockedFile, readText, reviewFolderName, writeText
from videoEdit.timelineModel import loadTimeline

seenFileName = "seen.json"
mostNoted = 400


def stateOf(project, track, entry):
  """What decides a shot's own picture, wherever it lies: all of it but its place, its track's settings, its grade and style."""
  line = json.loads(entry.line)
  line.pop("start")
  told = [line, track.opacity, track.blend, track.light, track.colour, track.look]
  told += [project.grade(colour.grade) for colour in (entry.colour, track.colour) if colour.grade is not None]
  told += [project.styles[take.title.style] if project.styles else None for take in entry.takes if take.title is not None]
  return hashlib.sha256(repr(told).encode("utf-8")).hexdigest()[:12]


def pathOf(folder):
  return os.path.join(derivedFolder(folder, reviewFolderName), seenFileName)


def load(folder):
  path = pathOf(folder)
  return json.loads(readText(path)) if os.path.isfile(path) else {}


def framesIn(told):
  """The frames of the cut a view says its picture shows."""
  tiles = told.get("tiles") or []
  found = [tile["frame"] for tile in tiles if isinstance(tile, dict) and isinstance(tile.get("frame"), int)]
  found += [pair["frames"][1] for pair in told.get("pairs", []) if pair["frames"][1] is not None]
  return found or ([told["frame"]] if isinstance(told.get("frame"), int) else [])


def note(project, timeline, view, told):
  frames = framesIn(told)
  if not frames:
    return
  cut = loadTimeline(project.folder, timeline)
  with lockedFile(f"{pathOf(project.folder)}.lock", "the note of what was looked at"):
    noted = load(project.folder)
    held = noted.setdefault(timeline, {"shots": {}, "cuts": {}})
    for track in cut.tracks:
      for earlier, entry in zip([None, *track.entries], track.entries):
        inside = [frame - entry.start for frame in frames if entry.start <= frame < entry.end]
        if not inside:
          continue
        state = stateOf(project, track, entry)
        known = held["shots"].get(str(entry.shot))
        offsets = set(known["frames"]) if known and known["state"] == state else set()
        held["shots"][str(entry.shot)] = {"state": state, "frames": sorted(offsets | set(inside))[:mostNoted]}
        if earlier is not None and earlier.end == entry.start and 0 in inside and entry.start - 1 in frames:
          held["cuts"][f"{earlier.shot}>{entry.shot}"] = [stateOf(project, track, earlier), state]
    writeText(pathOf(project.folder), json.dumps(noted))


def unlooked(project, timeline, limit):
  """What of a cut no picture has shown as it is now."""
  cut, noted = loadTimeline(project.folder, timeline), load(project.folder).get(timeline, {"shots": {}, "cuts": {}})
  never, changed, once, cuts, seenCuts = [], [], [], [], 0
  for track in cut.tracks:
    for earlier, entry in zip([None, *track.entries], track.entries):
      state, known = stateOf(project, track, entry), noted["shots"].get(str(entry.shot))
      if known is None:
        never.append(entry.shot)
      elif known["state"] != state:
        changed.append(entry.shot)
      elif len(known["frames"]) < 3 and entry.length > 12 and entry.activeTake.showsMedia:
        once.append(entry.shot)
      if earlier is not None and earlier.end == entry.start:
        isSeen = noted["cuts"].get(f"{earlier.shot}>{entry.shot}") == [stateOf(project, track, earlier), state]
        seenCuts += isSeen
        if not isSeen:
          cuts.append(entry.start)
  count = sum(len(track.entries) for track in cut.tracks)
  most = lambda found: {"count": len(found), "first": found[:limit]} if found else None
  next_ = never[:1] or changed[:1]
  return {name: value for name, value in {"timeline": timeline, "shots": count, "shownAsTheyAre": count - len(never) - len(changed), "neverShown": most(never),
    "changedSinceShown": most(changed), "shownOnOneOrTwoFramesOnly": most(once), "cutsNotShown": most(sorted(cuts)), "cutsShown": seenCuts,
    "ask": [{"view": "strip", "frames": [entry.start + entry.length // 2 for track in cut.tracks for entry in track.entries if entry.shot in {*never, *changed}][:24]}]
      if next_ else None, "note": "that a picture was shown is all this knows; a still says little of motion, and nothing here says what the cut sounds like"}.items()
    if value is not None}
