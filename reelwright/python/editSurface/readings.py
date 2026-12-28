"""The readings of inspect: what the project, its library, its song and its timelines hold, in short, with more on asking."""
import math
from fractions import Fraction
from typing import Literal

import pydantic
from pydantic import ConfigDict

from editSurface import links
from editSurface.registry import Exact, Point, reading
from videoEdit import clipCondition, colourGrades, cutOutputs, cutReview, keyframes, projectHistories, shotPlan, shotTime as shotTimes, shotTitles, sourceLibrary, sourceMotion, textStyles, timelineChecks, timelineEdits as edits
from videoEdit.cutLayers import fittedBox
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, projectLight
from videoEdit.timelineModel import loadTimeline, timelineNames

usualShots = 40


class Cursor:
  """Where a list goes on: the edit it was read at, and the place of the last thing told."""

  @staticmethod
  def text(folder, place):
    return ".".join(str(part) for part in (projectHistories.editOf(folder), *place))

  @staticmethod
  def place(folder, text):
    """(the place after which to go on, a note where the project changed since)."""
    try:
      edit, *place = (int(part) for part in text.split("."))
    except ValueError as error:
      raise ProjectError(f"a cursor is what an earlier answer gave, got {text!r:.40}") from error
    now = projectHistories.editOf(folder)
    return tuple(place), {} if now == edit else {"note": f"the project was at edit {edit} when this list began and is at {now}: what lies "
      "before this place may have changed"}


def isOver(entry, first, last, relation):
  if relation == "starts":
    return (first is None or entry.start >= first) and (last is None or entry.start <= last)
  return (first is None or entry.end > first) and (last is None or entry.start <= last)


def settingsOf(track, entry):
  """What of a shot is other than a plain shot has it, by its name."""
  told = edits.described(track, entry)
  plain = {"blend": None, "transition": None, "inBetweens": "none", "speed": "1", "opacity": "1", "scale": "1", **{name: "0" for name in (
    "positionX", "positionY", "rotation", "anchorX", "anchorY", "cropLeft", "cropTop", "cropRight", "cropBottom")}}
  taken = ("track", "start", "length", "active", "source", "takes", "title", "timeline", "colour" if entry.activeTake.isFill else "")
  return {name: value for name, value in told.items() if name not in taken and value != plain.get(name, ...)}


def shownBy(project, cut, entry):
  """What a shot's active take shows of its source, or why it cannot."""
  take = entry.activeTake
  try:
    if cut.isOnSound(entry):
      return {"sourceIn": formatTime(project.requireFits(cut, entry, take))}
    if not take.showsMedia:
      project.requireFits(cut, entry, take)
      return {}
    sourceIn, first, last = timelineChecks.shownBy(project, cut, entry, take)
    return {"sourceIn": formatTime(sourceIn), "sourceFrames": [first, last]}
  except (ProjectError, MediaError) as error:
    return {"problem": str(error)}


@reading("project", "status overview what is there")
def project(project):
  """The project in short: its timelines, those that are takes of a film's slots only counted by their step (the reading timelines has every one), how many sources,
  its song, grades and text styles, the edit it stands at."""
  song = project.song()
  names = sourceLibrary.loggedNames(project.folder)
  kinds = [project.source(name).kind for name in names]
  steps = [name.partition("-")[0] for name in timelineNames(project.folder)]
  ofSlots = {step: steps.count(step) for step in (shotPlan.standInName, *shotPlan.drawnStages) if step in steps}
  return {"edit": projectHistories.editOf(project.folder), "light": projectLight(project.folder),
    "timelines": [told for told in timelines(project) if told["timeline"].partition("-")[0] not in ofSlots], **({"takesOfSlots": ofSlots} if ofSlots else {}),
    "sources": {kind: kinds.count(kind) for kind in dict.fromkeys(kinds)}, "notDescribed": sum(not project.source(name).description for name in names),
    "song": None if song is None else {"file": song.file.model_dump(), "seconds": song.duration, "beatMap": None if song.beatMap is None else
      {"tempos": [stretch.beatsPerMinute for stretch in song.beatMap.tempos], "confirmed": song.beatMap.confirmed}, "sections": len(song.sections),
      "lyricLines": len(song.lyrics)}, "grades": sorted(colourGrades.loadGrades(project.folder)), "textStyles": sorted(textStyles.loadStyles(project.folder))}


@reading("project", "sequences cuts list")
def timelines(project):
  """The timelines: rate, frame, length, tracks, outputs."""
  return [{"timeline": name, "frameRate": cut.frameRate, "frame": [cut.width, cut.height], "frames": cut.length, "seconds": cut.timeOf(cut.length),
    "songStart": cut.songStart, "tracks": {track.name: len(track.entries) for track in cut.tracks},
    **({"soundTracks": {track.name: len(track.entries) for track in cut.soundTracks}} if cut.soundTracks else {}),
    **({"outputs": {output.name: [output.width, output.height] for output in cut.outputs}} if cut.outputs else {})}
    for name, cut in ((name, project.timeline(name)) for name in timelineNames(project.folder))]


@reading("sources", "library clips footage search tags")
def sources(project, search: str = "", tag: str | None = None, kind: Literal["video", "audio", "still"] | None = None, limit: int = 40, cursor: str | None = None):
  """The logged sources, those whose name, description or tags hold search: kind, length, size, rate, description, tags, usable
  ranges, whether analysed, and in how many shots each is used."""
  place, note = ((), {}) if cursor is None else Cursor.place(project.folder, cursor)
  used = {}
  for name in timelineNames(project.folder):
    for entry in project.timeline(name).allEntries:
      used[entry.activeTake.source] = used.get(entry.activeTake.source, 0) + 1
  found = [(name, project.source(name)) for name in sourceLibrary.loggedNames(project.folder)]
  found = [(name, entry) for name, entry in found if any(search.lower() in text.lower() for text in (name, entry.description, *entry.tags))
    and tag in (None, *entry.tags) and kind in (None, entry.kind)]
  first = place[0] if place else 0
  told = []
  for name, entry in found[first:first + limit]:
    video = entry.measured.video
    told.append({"source": name, "kind": entry.kind, "seconds": entry.duration, **({} if video is None else {"frame": [video.width, video.height],
      "frameRate": video.frameRate, "frames": video.frameCount}), "sound": entry.measured.audio is not None, "description": entry.description,
      **({"tags": entry.tags} if entry.tags else {}), **({"usable": [[usable.start, usable.end, usable.note] for usable in entry.usableRanges]}
      if entry.usableRanges else {}), **({"analysed": entry.analysis is not None} if entry.kind == "video" else {}), "shots": used.get(name, 0)})
  more = len(found) - first - len(told)
  return {"found": len(found), "sources": told, **note, **({"following": more, "cursor": Cursor.text(project.folder, (first + len(told),))} if more > 0 else {})}


@reading("sources", "clip details codec colour tags analysis findings glitch black frozen")
def source(project, source: str, frames: bool = False):
  """One logged source whole: its file, what was measured of it, its notes, its place against the song, its motion tracks, and what
  its analysis found; with frames: true every frame the analysis names."""
  entry = project.source(source)
  told = entry.model_dump(mode="json")
  analysis = told.pop("analysis")
  if analysis is not None:
    counts = {name: len(found) for name, found in analysis.items() if isinstance(found, list)}
    analysis = {**(analysis if frames else {"found": counts}), "condition": analysis["condition"], "wouldHelp": clipCondition.wouldHelp(entry.analysis.condition)}
  return {"source": source, "kind": entry.kind, **told, "analysis": analysis, "motionTracks": [sourceMotion.described(name, track) for name, track in
    sorted(sourceMotion.tracksOf(project, source).items())]}


@reading("song", "beats bars downbeat sections lyrics tempo")
def song(project, start: Exact | None = None, end: Exact | None = None):
  """The song: its sections, its lyric lines, whose beat map it has; and between start and end the times of its beats and which of
  them start a bar."""
  held = project.song()
  if held is None:
    raise ProjectError("the project has no song (song sets one)")
  inside = lambda time: (start is None or time >= start) and (end is None or time < end)
  over = lambda span: (start is None or span.end > start) and (end is None or span.start < end)
  beatMap = held.beatMap
  told = {"file": held.file.model_dump(), "seconds": held.duration, "sections": [[section.name, section.start, section.end] for section in held.sections if over(section)],
    "lyrics": [[number, line.start, line.end, line.text] for number, line in enumerate(held.lyrics, 1) if over(line)],
    "beatMap": None if beatMap is None else beatMap.standing}
  if beatMap is not None and (start is not None or end is not None):
    told.update(beats=[beat for beat in beatMap.beats if inside(beat)], barStarts=[beat for beat in beatMap.downbeats if inside(beat)])
  return told


@reading("shots", "list timeline what is on screen edit decision list")
def shots(project, timeline: str, firstFrame: int | None = None, lastFrame: int | None = None, relation: Literal["overlaps", "starts"] = "overlaps",
    track: str | None = None, source: str | None = None, problemsOnly: bool = False, limit: int = usualShots, cursor: str | None = None):
  """The shots that lie on the frames firstFrame to lastFrame, those that began earlier among them (relation starts: only those
  that start there), in order: number, track, first frame, length, what it shows, and only what is not plain of its settings.
  problemsOnly: those that cannot show what they should."""
  cut = project.timeline(timeline)
  place, note = ((), {}) if cursor is None else Cursor.place(project.folder, cursor)
  levels = {held.name: level for level, held in enumerate(cut.allTracks)}
  found = sorted((entry.start, levels[held.name], entry.shot, held, entry) for held in cut.allTracks if track in (None, held.name) for entry in held.entries
    if isOver(entry, firstFrame, lastFrame, relation) and source in (None, *(take.source for take in entry.takes)))
  left = [member for member in found if member[:3] > place] if place else found
  if track is not None:
    cut.track(track)
  told, last, looked = [], None, 0
  for start, level, number, held, entry in left:
    if len(told) == limit:
      break
    looked, last = looked + 1, (start, level, number)
    shown, take = shownBy(project, cut, entry), entry.activeTake
    if problemsOnly and "problem" not in shown:
      continue
    told.append({"shot": number, "track": held.name, "start": start, "length": entry.length, **({"source": take.source} if take.source else {}),
      **({"title": take.title.text} if take.title else {}), **edits.nested(take), **shown, **shortSettings(settingsOf(held, entry)),
      **({"takes": [other.name + ("*" if other.name == entry.active else "") + (" rejected" if other.rejected else "") for other in entry.takes]} if len(entry.takes) > 1 else {})})
  more = len(left) - looked
  return {"timeline": timeline, "frames": cut.length, "found": len(found), "shots": told, **note,
    **({"following": more, "cursor": Cursor.text(project.folder, last)} if more else {})}


def shortSettings(settings):
  """Settings for a list of shots: keyframes as their range, a colour or a look by the names of what it holds."""
  told = {}
  for name, value in settings.items():
    if isinstance(value, list) and value and all(isinstance(member, dict) and "frame" in member for member in value):
      told[name] = f"{len(value)} keyframes, {value[0]['value']} to {value[-1]['value']}"
    elif name == "transition":
      told[name] = f"{value['kind']} {value['frames']} from {value['fromShot']}"
    elif name == "masks":
      told[name] = [mask["shape"] for mask in value]
    elif name in ("colour", "look") and isinstance(value, dict):
      told[name] = sorted(part for part, held in value.items() if held not in ("0", "1") or part == "grade")
    else:
      told[name] = value
  return told


@reading("shots", "details settings all takes")
def shot(project, timeline: str, shot: int, only: list[str] | None = None):
  """One shot whole: every setting that is not plain, every take with its place and verdict, what it shows, and what in it was worked
  out from something else. only: the names of the settings wanted."""
  cut = project.timeline(timeline)
  track, entry = cut.located(shot)
  told = {"shot": shot, "track": track.name, "start": entry.start, "length": entry.length, "end": entry.end, "seconds": cut.timeOf(entry.start),
    "songTime": cut.songTimeOf(entry.start), "takes": edits.described(track, entry)["takes"], "active": entry.active, **shownBy(project, cut, entry),
    **({"title": edits.describedTitle(entry.title)} if entry.title else {}), **settingsOf(track, entry)}
  made = [{"values": link.fields, "madeBy": link.kind, "from": link.inputs} for link in links.loadLinks(project.folder) if (link.timeline, link.shot) == (timeline, shot)]
  if only is not None:
    strays = [name for name in only if name not in told and name not in entry.valueNames]
    if strays:
      raise ProjectError(f"shot {shot} has nothing named {strays} that is not plain; it has {list(told)}")
    return {name: told[name] if name in told else keyframes.described(entry.value(name)) for name in only}
  return {**told, **({"madeFrom": made} if made else {})}


@reading("timing", "keyframes values numbers automation graph")
def curve(project, timeline: str, value: str, shot: int | None = None, track: str | None = None, firstFrame: int | None = None, lastFrame: int | None = None,
    atFrames: list[int] | None = None, samples: bool = False):
  """A keyframed value of a shot, a track or the timeline (songGain, output.vertical.zoom): its keyframes, its least and greatest,
  where it changes fastest; atFrames gives its value on those frames, samples: true on every frame of the stretch."""
  cut = project.timeline(timeline)
  owned, what = edits.owner(cut, shot, track, value)
  held = owned.value(value)
  if not keyframes.isKeyed(held):
    return {"value": value, "of": what, "constant": held}
  first = 0 if firstFrame is None else firstFrame
  last = (owned.length if shot is not None else cut.length) - 1 if lastFrame is None else lastFrame
  told = {"value": value, "of": what, "keyframes": keyframes.described(held) if len(held) <= 24 or samples else {"count": len(held), "first": keyframes.described(held[:3]),
    "last": keyframes.described(held[-3:])}, "countsFrom": "the shot's first frame" if shot is not None else "the timeline's first frame"}
  if atFrames is not None:
    return {**told, "at": {frame: keyframes.valueAt(held, frame) for frame in atFrames}}
  if samples:
    return cutReview.valueCurve(project, timeline, shot, track, value, first, last + 1)
  levels = keyframes.valuesOver(held, first, last + 1)
  steps = [(abs(later - earlier), first + place) for place, (earlier, later) in enumerate(zip(levels, levels[1:]))]
  return {**told, "frames": [first, last], "least": [min(levels), first + levels.index(min(levels))], "greatest": [max(levels), first + levels.index(max(levels))],
    **({"fastest": {"by": max(steps)[0], "fromFrame": max(steps)[1]}} if steps else {})}


@reading("timing", "source frames speed retime repeats skipped")
def shotTime(project, timeline: str, shot: int, firstFrame: int | None = None, lastFrame: int | None = None, samples: bool = False):
  """How a shot goes through its source: the source time and frame at its ends, its least and greatest speed, how many of its
  frames repeat a source frame, skip some or lie between two, and where it turns; samples: true gives every frame."""
  if samples:
    return cutReview.shotTimes(project, timeline, shot, firstFrame, None if lastFrame is None else lastFrame + 1)
  cut = project.timeline(timeline)
  _, entry = cut.located(shot)
  take = entry.activeTake
  project.requireFits(cut, entry, take)
  times = project.sourceTimes(cut, entry, take, entry.start, entry.end)
  frames = [project.frameOf(take, time) for time in times]
  speeds = keyframes.levelsOf(entry.speed)
  steps = [later - earlier for earlier, later in zip(frames, frames[1:])]
  return {"shot": shot, "frames": entry.length, "sourceTimes": [times[0], times[-1]], "sourceFrames": [frames[0], frames[-1]], "speeds": [min(speeds), max(speeds)],
    "inBetweens": entry.inBetweens, "repeated": steps.count(0), "skipped": sum(abs(step) - 1 for step in steps if abs(step) > 1),
    "turnsAt": [entry.start + place for place in shotTimes.turns(times)],
    **({} if entry.inBetweens == "none" or take.source is None else {"madeBetween": sum(not project.startsFrame(take.source, time) for time in times)})}


class Place(pydantic.BaseModel):
  """A place in time by one clock: frame of the timeline, seconds of the timeline, songTime, shotFrame (with shot), sourceTime or
  sourceFrame (with source, or with shot for the source it shows)."""
  model_config = ConfigDict(extra="forbid", strict=True)
  frame: int | None = None
  seconds: Exact | None = None
  songTime: Exact | None = None
  shotFrame: int | None = None
  sourceTime: Exact | None = None
  sourceFrame: int | None = None


@reading("shots", "convert clock coordinates song time to frame source frame timecode where is mouse point conversion")
def map(project, timeline: str, at: Place, shot: int | None = None, source: str | None = None, point: Point | None = None,
    space: Literal["frame", "picture", "source"] = "frame", output: str | None = None):
  """Turns a place in time from one clock into all others: the timeline's frame, seconds, the song's time with its bar and beat, and for
  each shot there (or shot) its own frame and the source time and frame it shows. A sourceTime or sourceFrame of a source is
  found on every frame of the timeline that shows it. point, with a shot: turned between the timeline's frame, the shot's picture
  before its transform (picture: what a mask of the space picture is drawn on) and the source's own pixels, and into output's
  frame; with whether crop and frame leave it to be seen."""
  cut = project.timeline(timeline)
  given = {name: held for name in type(at).model_fields if (held := getattr(at, name)) is not None}
  if len(given) != 1:
    raise ProjectError("at names one place by one clock: frame, seconds, songTime, shotFrame, sourceTime or sourceFrame")
  (clock, value), = given.items()
  if clock in ("sourceTime", "sourceFrame"):
    return whereShown(project, cut, clock, value, shot, source)
  if clock == "shotFrame":
    if shot is None:
      raise ProjectError("shotFrame counts from a shot's first frame: name the shot")
    frame = cut.located(shot)[1].start + value
  else:
    frame = value if clock == "frame" else cut.frameAt(value) if clock == "seconds" else cut.songStart + (value * cut.frameRate).__floor__()
  time, held = cut.songTimeOf(frame), project.song()
  told = {"frame": frame, "seconds": cut.timeOf(frame), "songTime": time, "isInTheCut": 0 <= frame < cut.length}
  if held is not None and held.beatMap is not None:
    beats, bars = held.beatMap.beats, held.beatMap.downbeats
    past = [beat for beat in bars if beat <= time + Fraction(1, 2) / cut.frameRate]
    if past:
      told["bar"], told["beatOfTheBar"] = len(past), sum(past[-1] <= beat <= time + Fraction(1, 2) / cut.frameRate for beat in beats)
  told["shots"] = [placeIn(project, cut, track, entry, frame) for track in cut.allTracks for entry in track.entries
    if (entry.shot == shot if shot is not None else entry.start <= frame < entry.end)]
  if point is not None:
    if shot is None:
      raise ProjectError("a point is turned through a shot: name it")
    told["point"] = pointThrough(project, cut, cut.located(shot)[1], frame, point, space, output)
  return told


def placeIn(project, cut, track, entry, frame):
  told = {"shot": entry.shot, "track": track.name, "shotFrame": frame - entry.start}
  take = entry.activeTake
  if take.showsMedia:
    try:
      project.requireFits(cut, entry, take)
      time = project.sourceTimes(cut, entry, take, frame, frame + 1)[0]
      told.update({"source": take.source} if take.source else {"timeline": take.timeline}, sourceTime=time)
      if not cut.isOnSound(entry):
        told["sourceFrame"] = project.frameOf(take, time)
    except (ProjectError, MediaError) as error:
      told["problem"] = str(error)
  return told


def whereShown(project, cut, clock, value, shot, source):
  """Every frame of the timeline that shows a source's frame or time."""
  if shot is None and source is None:
    raise ProjectError(f"{clock} is of a source: name it, or the shot that shows it")
  name = source if source is not None else cut.located(shot)[1].activeTake.source
  frame = value if clock == "sourceFrame" else project.frameAt(name, value)
  found = []
  for track in cut.tracks:
    for entry in track.entries:
      if entry.activeTake.source == name and shot in (None, entry.shot):
        first = project.takeIn(cut, entry, entry.activeTake)
        shown = project.framesShown(cut, entry, entry.activeTake, first, entry.start, entry.end)
        on = [entry.start + place for place, seen in enumerate(shown) if seen == frame]
        if on:
          found.append({"shot": entry.shot, "track": track.name, "frames": [on[0], on[-1]] if on[-1] - on[0] == len(on) - 1 else on})
  return {"source": name, "sourceFrame": frame, "shownOn": found}


def pointThrough(project, cut, entry, frame, point, space, output):
  """A point as the frame, the shot's untransformed picture and its source have it."""
  if not entry.activeTake.showsMedia and space == "source":
    raise ProjectError(f"shot {entry.shot} shows no source to have pixels of")
  numbers = {name: float(keyframes.valueAt(entry.value(name), frame - entry.start)) for name in ("positionX", "positionY", "scale", "rotation",
    "anchorX", "anchorY")}
  turn = math.cos(math.radians(numbers["rotation"])), math.sin(math.radians(numbers["rotation"]))
  pivot, position, scale = (numbers["anchorX"], numbers["anchorY"]), (numbers["positionX"], numbers["positionY"]), numbers["scale"]
  middle = (cut.width / 2, cut.height / 2)
  x, y = (float(number) for number in point)
  box = fittedBox(project.shownSize(entry.activeTake), (cut.width, cut.height)) if entry.activeTake.showsMedia else None
  size = project.shownSize(entry.activeTake) if box else None
  if space == "source":
    x, y = box[2] + x * box[0] / size[0], box[3] + y * box[1] / size[1]
  centre = (middle[0] + pivot[0], middle[1] + pivot[1])
  if space == "frame":
    across, down = x - centre[0] - position[0], y - centre[1] - position[1]
    picture = (centre[0] + (turn[0] * across + turn[1] * down) / scale, centre[1] + (-turn[1] * across + turn[0] * down) / scale)
    shown = (x, y)
  else:
    picture = (x, y)
    across, down = (x - centre[0]) * scale, (y - centre[1]) * scale
    shown = (centre[0] + position[0] + turn[0] * across - turn[1] * down, centre[1] + position[1] + turn[1] * across + turn[0] * down)
  exact = lambda pair: [round(number, 3) for number in pair]
  told = {"frame": exact(shown), "picture": exact(picture)}
  isSeen = 0 <= shown[0] < cut.width and 0 <= shown[1] < cut.height
  if box:
    own = ((picture[0] - box[2]) * size[0] / box[0], (picture[1] - box[3]) * size[1] / box[1])
    told["source"] = exact(own)
    crop = [float(keyframes.valueAt(entry.value(name), frame - entry.start)) for name in ("cropLeft", "cropTop", "cropRight", "cropBottom")]
    isSeen = isSeen and box[2] + crop[0] <= picture[0] < box[2] + box[0] - crop[2] and box[3] + crop[1] <= picture[1] < box[3] + box[1] - crop[3]
  if output is not None:
    stated = cut.output(output)
    window = cutOutputs.shown(cut, stated, cutOutputs.framingOver(cut, stated, frame, frame + 1)[0])["window"]
    left, top, width, height = (float(side) for side in window)
    told["output"] = exact(((shown[0] - left) * stated.width / width, (shown[1] - top) * stated.height / height))
    told["isInTheOutput"] = left <= shown[0] < left + width and top <= shown[1] < top + height
  return {**told, "isSeen": isSeen}


@reading("project", "used by dependencies where is it used")
def uses(project, name: str, kind: Literal["source", "timeline", "grade", "textStyle"] = "source"):
  """Where a source, a timeline, a grade or a text style of the project is used: every timeline with its shots."""
  found = {}
  for timeline in timelineNames(project.folder):
    cut = project.timeline(timeline)
    for track in cut.allTracks:
      for entry in track.entries:
        named = {"source": [take.source for take in entry.takes] + [entry.transition.pattern if entry.transition else None], "timeline": [take.timeline for take in entry.takes],
          "grade": [entry.colour.grade], "textStyle": [take.title.style for take in entry.takes if take.title]}[kind]
        if name in named:
          found.setdefault(timeline, []).append(entry.shot)
      if kind == "grade" and track.colour.grade == name:
        found.setdefault(timeline, []).append(f"track {track.name}")
  return {kind: name, "usedBy": found}
