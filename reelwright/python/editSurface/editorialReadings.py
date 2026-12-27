"""Help with the work itself: what changed, what no picture has shown, which parts of the footage suit a need, what has gone
stale, and what a session that takes the project up has to know; and the pictures of what changed and of what one decision
does."""
import os
import tempfile
from fractions import Fraction

import cv2
import numpy

from editSurface import briefs, editing, links, past, seen
from editSurface.registry import Exact, reading, view
from videoEdit import sourceLibrary, timelineEdits as edits
from videoEdit.cutRender import CutRenderer
from videoEdit.cutReview import cutTiles
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder
from videoEdit.projectHistories import historyOf
from videoEdit.sourceFrames import inRows, writePicture
from videoEdit.timelineModel import identityTransform, loadTimeline, neutralColour, neutralLook, timelineNames, tried

usualEntries = 8
# So many of the changed shots at most are drawn to find those that differ most.
mostCompared = 48
pairsARow = 6


@reading("review", "difference since edit compare what did I do")
def changes(project, fromEdit: int | str, toEdit: int | str | None = None):
  """What became of the project since an edit or a named point: every timeline's net change shot by shot, the other files changed, and
  the edits between with their reasons."""
  entries = historyOf(project.folder).entries()
  first = fromEdit if isinstance(fromEdit, int) else next((entry.edit for entry in entries if fromEdit in entry.points), 0)
  return {**past.netSince(project.folder, fromEdit, toEdit), "edits": [[entry.edit, entry.reason] for entry in entries if entry.edit > first][:30]}


@reading("review", "not looked at yet coverage inspected reviewed remaining")
def unlooked(project, timeline: str, limit: int = 30):
  """What of a cut no picture has shown as it is now: shots never shown, shots changed since they were, cuts of which the two sides
  were not shown together, and the request that shows them."""
  return seen.unlooked(project, timeline, limit)


@reading("review", "outdated derived regenerate followed keyframes")
def stale(project, timeline: str | None = None):
  """What was worked out from something that has changed since: keyframes that follow a track, patches, matched colours, lyric lines."""
  return {"stale": links.stale(project.folder, None if timeline is None else [timeline])}


@reading("review", "handover new session continue where were we status")
def resume(project):
  """What a session that takes the project up has to know: its brief, the state of every timeline, the last edits with their reasons,
  what has gone stale, what was not looked at, and what is open."""
  brief, entries = briefs.loadBrief(project.folder), historyOf(project.folder).entries()
  told = {"brief": {name: value for name, value in brief.model_dump().items() if value} or "none was written (edit: setBrief)",
    "edit": entries[0].edit, "lastEdits": [[entry.edit, entry.time[:16], entry.reason] for entry in entries[:usualEntries]],
    "points": {name: entry.edit for entry in entries for name in entry.points}, "timelines": []}
  for name in timelineNames(project.folder):
    cut, looked = project.timeline(name), seen.unlooked(project, name, 12)
    told["timelines"].append({"timeline": name, "frames": cut.length, "seconds": cut.timeOf(cut.length), "shots": len(cut.entries),
      "outputs": [output.name for output in cut.outputs], "shotsWithAlternates": [entry.shot for entry in cut.allEntries if len(entry.takes) > 1][:20],
      "notLookedAt": {key: looked[key] for key in ("neverShown", "changedSinceShown", "cutsNotShown") if key in looked}})
  gone, names = links.stale(project.folder), sourceLibrary.loggedNames(project.folder)
  return {**told, **({"stale": gone} if gone else {}), "sources": len(names),
    "sourcesWithoutDescription": [name for name in names if not project.source(name).description][:20],
    "next": "checkTimeline tells what is wrong with a cut; pictures: changes shows what the last edits did"}


def freeParts(start, end, barriers, least):
  """The stretches of at least a length between start and end that no barrier (first, end) lies in."""
  free, found = start, []
  for low, high in [*sorted(barriers), (end, end)]:
    if min(low, end) - free >= least:
      found.append((free, min(low, end)))
    free = max(free, high)
  return found


@reading("sources", "usable parts find a shot long enough select footage pick range free")
def candidates(project, timeline: str, length: int, search: str = "", tag: str | None = None, sources: list[str] | None = None, handles: int = 0,
    speed: Exact = Fraction(1), avoidUsed: bool = True, limit: int = 8):
  """The parts of the logged clips that would fill length frames of the timeline: inside what was called usable, without black,
  frozen or flickering frames or a cut inside, as far as a clip was analysed, with handles frames free on both sides, and, unless
  avoidUsed is false, not shown on the timeline yet. The middle of each free part is proposed as sourceIn. What was not analysed
  is said; nothing here judges what is in the picture."""
  cut, pace = project.timeline(timeline), abs(speed)
  needed, margin = length * pace / cut.frameRate, handles * pace / cut.frameRate
  found, unknown = [], []
  for name in sources if sources is not None else sourceLibrary.loggedNames(project.folder):
    entry = project.source(name)
    if entry.kind != "video" or not any(search.lower() in text.lower() for text in (name, entry.description, *entry.tags)) or tag not in (None, *entry.tags):
      continue
    rate, barriers = entry.measured.video.frameRate, []
    if entry.analysis is None:
      unknown.append(name)
    else:
      barriers += [(run.first / rate, (run.last + 1) / rate) for run in (*entry.analysis.blackRuns, *entry.analysis.frozenRuns)]
      barriers += [(spike.frame / rate, (spike.frame + 1) / rate) for spike in entry.analysis.spikes]
      barriers += [(change.frame / rate, change.frame / rate) for change in entry.analysis.shotChanges]
    used = []
    for shot in cut.allEntries:
      if shot.activeTake.source == name:
        times = project.sourceTimes(cut, shot, shot.activeTake, shot.start, shot.end)
        used.append((min(times), max(times) + 1 / cut.frameRate, shot.shot))
    barriers += [(first, end) for first, end, _ in used] if avoidUsed else []
    for start, end, note in [(usable.start, usable.end, usable.note) for usable in entry.usableRanges] or [(Fraction(0), entry.duration, "")]:
      for free, stop in freeParts(start, end, barriers, needed + 2 * margin):
        middle = free + margin + (stop - free - needed - 2 * margin) / 2
        onFrame = Fraction((middle * rate).__floor__()) / rate
        found.append({"source": name, "sourceIn": onFrame if onFrame >= free + margin else middle, "free": [free, stop], "room": stop - free - needed,
          "description": entry.description[:120], **({"note": note} if note else {}), "calledUsable": bool(entry.usableRanges), "analysed": entry.analysis is not None,
          **({"alsoUsedIn": [shot for _, _, shot in used]} if used else {})})
  found.sort(key=lambda part: (not part["calledUsable"], not part["analysed"], -part["room"]))
  told = [{name: value for name, value in part.items() if name != "room"} for part in found[:limit]]
  return {"seconds": needed, "found": len(found), "candidates": told, **({"notAnalysed": unknown[:20]} if unknown else {}),
    **({"look": [{"view": "sourceStrip", "source": part["source"], "time": part["sourceIn"] + needed / 2, "before": 1, "after": 1} for part in told[:3]]} if told else {})}


def pixelsOf(tools, tile):
  """A tile's frame as levels, small."""
  output, _ = tools.runFFmpeg(["-i", tile.clip.path, "-vf", f"select=eq(n\\,{tile.index}),scale=160:90", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
  return numpy.frombuffer(output, dtype=numpy.uint8).reshape(90, 160, 3)


def pairsPicture(project, name, before, after, notes, labels, fileName, tileWidth, most):
  """Pairs of frames under one another, before and after each (timeline, [a frame or None of each pair]), those that differ most
  where there are more than most; notes says of each pair what it is of."""
  picture = os.path.join(reviewFolder(project.folder, "cut", name), fileName)
  with makingDerived(project.folder), tempfile.TemporaryDirectory() as folder:
    made = []
    for what, (timeline, wanted) in zip(labels, (before, after)):
      holder = os.path.join(folder, str(len(made)))
      os.makedirs(holder)
      places = [place for place, frame in enumerate(wanted) if frame is not None]
      tiles = cutTiles(CutRenderer(project, timeline), [wanted[place] for place in places], tileWidth, holder, [what] * len(places))[0] if places else []
      made.append(dict(zip(places, tiles)))
    apart = {place: float(numpy.abs(pixelsOf(project.tools, made[0][place]).astype(int) - pixelsOf(project.tools, made[1][place])).mean())
      if place in made[0] and place in made[1] else 255.0 for place in range(len(notes))}
    shown = sorted(sorted(apart, key=lambda place: -apart[place])[:most])
    laid = [(side[place], (column % pairsARow, 2 * (column // pairsARow) + row)) for column, place in enumerate(shown) for row, side in enumerate(made) if place in side]
    writePicture(project.tools, [tile for tile, _ in laid], [cell for _, cell in laid], picture)
  return {"file": picture, "pairs": [{**notes[place], "frames": [before[1][place], after[1][place]], "meanDifference": round(apart[place], 2)} for place in shown],
    **({"notShown": len(apart) - len(shown)} if len(apart) > len(shown) else {})}


def emptyPicture(project, name):
  """A small grey picture, for a view that has nothing to show."""
  path = os.path.join(reviewFolder(project.folder, "cut", name), "nothing.png")
  with open(path, "wb") as held:
    held.write(cv2.imencode(".png", numpy.full((16, 64, 3), 90, dtype=numpy.uint8))[1].tobytes())
  return {"file": path}


@view("review", "before after since edit what changed diff compare versions")
def changes(project, timeline: str, fromEdit: int | str | None = None, most: int = 12, tileWidth: int = 240):
  """Only what changed since an edit, the last one of this timeline when left out: for every shot changed, added or removed a frame of its
  middle as it was, and under it the frame that shows it now, matched by the shot and the place in it, not by the frame's number;
  those that differ most when there are more than most."""
  if fromEdit is None:
    entries = historyOf(project.folder).entries(1, f"timelines/{timeline}.json")
    fromEdit = max(entries[0].edit - 1, 1)
  if past.timelineAt(project.folder, fromEdit, timeline) is None:
    return {**emptyPicture(project, timeline), "note": f"the timeline {timeline} was not there at {fromEdit}: all of it is new"}
  change = past.changeSince(project.folder, fromEdit, timeline)
  onSound = change.before.soundShots | change.after.soundShots
  shots = [shot for shot in (*change.changed, *change.added, *change.removed) if shot not in onSound]
  settings = edits.settingsBetween(change.before, change.after)
  if not shots and not settings:
    return {**emptyPicture(project, timeline), "note": f"no picture changed since {fromEdit}", "movedAlong": len(change.moved)}
  frames, others, notes = [], [], []
  for shot in shots[:mostCompared]:
    was, now = change.former.get(shot, (None, None))[1], change.latter.get(shot, (None, None))[1]
    place = min(entry.length for entry in (was, now) if entry is not None) // 2
    frames.append(None if was is None else was.start + place)
    others.append(None if now is None else now.start + place)
    notes.append({"shot": shot, "is": "added" if was is None else "removed" if now is None else "changed"})
  if not shots:
    length = min(change.before.length, change.after.length)
    frames = others = [length * place // 7 for place in range(1, 7)]
    notes = [{"is": "the whole cut"}] * 6
  told = pairsPicture(project, timeline, (change.before, frames), (change.after, others), notes, ("before", "after"), f"changes{fromEdit}w{tileWidth}.png", tileWidth, most)
  return {**told, "since": fromEdit, "movedAlong": len(change.moved), **({"ofTheWholeCut": list(settings)} if settings else {}),
    **({"notCompared": len(shots) - mostCompared} if len(shots) > mostCompared else {})}


def leftOut(opened, shot, omit):
  """An opened timeline with one decision of a shot taken out of it."""
  track, own = opened.located(shot)
  if omit == "colour":
    own.colour = neutralColour()
  elif omit == "grade":
    own.colour.grade = None
  elif omit == "looks":
    own.look = neutralLook()
  elif omit in type(own.look).model_fields:
    setattr(own.look, omit, getattr(neutralLook(), omit))
  elif omit.startswith("mask") and omit[4:].isdigit() and 1 <= int(omit[4:]) <= len(own.masks):
    del own.masks[int(omit[4:]) - 1]
  elif omit == "transform":
    own.transform = identityTransform()
  elif omit in ("transition", "stabilize", "blend"):
    setattr(own, omit, None)
  elif omit == "opacity":
    own.opacity = Fraction(1)
  elif omit == "trackColour":
    track.colour = neutralColour()
  elif omit == "trackLooks":
    track.look = neutralLook()
  elif omit == "shot":
    edits.removeShot(opened, shot, False, "track")
  else:
    raise ProjectError(f"shot {shot} has no {omit!r:.60} to leave out")
  return opened


@view("review", "ablation bypass disable effect does it matter with and without")
def without(project, timeline: str, shot: int, omit: str, frames: list[int] | None = None, tileWidth: int = 320):
  """A shot as it is and without one decision, everything else alike, with how much of the picture changes: omit is colour, grade,
  looks, one look by name (blur, glow, grain, vignette, key, clean), mask1, transform, transition, stabilize, blend, opacity,
  trackColour, trackLooks, or shot itself. frames: which of the timeline's; the shot's first quarter, middle and last quarter
  when left out. A difference of nothing means that the decision does nothing there."""
  cut = loadTimeline(project.folder, timeline)
  _, entry = cut.located(shot)
  frames = [entry.start + entry.length * part // 4 for part in (1, 2, 3)] if frames is None else frames
  bare = tried(cut, lambda opened: leftOut(opened, shot, omit))
  if bare.isNothing:
    raise ProjectError(f"shot {shot} has no {omit} that does anything, so nothing would differ")
  return pairsPicture(project, timeline, (bare.after, frames), (cut, frames), [{"frame": frame} for frame in frames], (f"without {omit}", "as it is"),
    f"without{shot}{omit}w{tileWidth}.png", tileWidth, len(frames))


def rowOf(project, name, frames, tileWidth, label):
  """Frames of a timeline as it stands, in a row, as levels."""
  timeline = loadTimeline(project.folder, name)
  shown = [min(frame, timeline.length - 1) for frame in frames]
  with makingDerived(project.folder), tempfile.TemporaryDirectory() as folder:
    tiles, _ = cutTiles(CutRenderer(project, timeline), shown, tileWidth, folder, [label] * len(shown))
    path = os.path.join(folder, "row.png")
    writePicture(project.tools, tiles, inRows(len(tiles), len(tiles)), path)
    return cv2.imdecode(numpy.fromfile(path, dtype=numpy.uint8), cv2.IMREAD_COLOR)


@view("review", "alternatives versions options side by side choose try compare")
def variants(project, timeline: str, variants: dict[str, list[dict]], frames: list[int], tileWidth: int = 320):
  """The same frames of the cut as it is and as each variant would make it, a row each: variants is {name: operations}, each a list
  as edit takes it, all from the cut as it stands. Nothing is kept. Returns every variant's net change, and names those that look the same to the pixel; edit with the one chosen."""
  if not 1 <= len(variants) <= 8 or not frames:
    raise ProjectError("one to eight variants, and the frames to compare them on")
  rows, told = [rowOf(project, timeline, frames, tileWidth, "as it is")], {}
  for name, operations in variants.items():
    result = editing.run(project, timeline, operations, isKept=False, look=lambda changed: rows.append(rowOf(changed, timeline, frames, tileWidth, name)))
    told[name] = {part: result[part] for part in ("timelines", "warnings", "stale") if part in result}
  height, width = rows[0].shape[:2]
  picture = os.path.join(reviewFolder(project.folder, "cut", timeline), "variants.png")
  with open(picture, "wb") as held:
    held.write(cv2.imencode(".png", numpy.concatenate([row if row.shape == rows[0].shape else cv2.resize(row, (width, height)) for row in rows]))[1].tobytes())
  # The pictures alone, without the lines under them, which differ by the variant's name.
  cut = loadTimeline(project.folder, timeline)
  names, high = ["as it is", *variants], rows[0].shape[1] // len(frames) * cut.height // cut.width
  same = {name: names[other] for place, name in enumerate(names) for other in range(place) if rows[place].shape == rows[other].shape and
    (rows[place][:high] == rows[other][:high]).all()}
  return {"file": picture, "rows": names, "columns": frames, "variants": told, **({"sameToThePixel": same, "why": "these change nothing that is seen on "
    "these frames: what they change may lie under something, or on other frames"} if same else {})}
