"""A timeline written as an OpenTimelineIO file (.otio), for editors that read one, such as DaVinci Resolve. The
file is plain JSON in the schema OpenTimelineIO 0.18 documents, written here without that library: Timeline.1 with
a Stack.1 of Track.1, each a row of Clip.2, Gap.1 and Transition.1.

What the file carries. The picture tracks from the bottom, then the sound tracks, then the song as a track of its
own; every time in frames of the timeline's rate. A shot that shows a logged source is a clip: its frames on the
timeline, the source time on its first frame as the start of its source range, and its takes as its media
references, each under the take's name, the active one named as active. A shot that shows another timeline is a
clip whose reference is that timeline's file. Frames no shot covers, and shots that show no media (a title, an
adjustment, a colour), are gaps. A constant speed other than 1 is a LinearTimeWarp with the speed as its
time_scalar, a held picture a FreezeFrame. A crossfade is a Transition of the type SMPTE_Dissolve between its two
clips, in_offset the frames it lies before the cut and out_offset those after; any other transition is one of the
type Custom, named by its kind. The song's clip carries the song map as markers, in the song's own time: beats,
bars, sections and lyric lines.

Media is named by this machine's paths, as file URLs: the roots a project names its media by are resolved here,
since a file for another program can name no root.

What the file cannot carry is told in every result (notCarried): OpenTimelineIO has no place for it."""
import json
import os
import pathlib
from fractions import Fraction

from videoEdit import shotTime
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import levelsOf
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import derivedFolder, makingDerived, rendersFolderName, unfinished
from videoEdit.timelineModel import loadTimeline, timelinePath

dissolve, custom = "SMPTE_Dissolve", "Custom"
markerColours = {"beat": "WHITE", "bar": "RED", "section": "GREEN", "lyric": "YELLOW"}
# What an .otio file has no place for, whatever the timeline holds.
neverCarried = ("masks and mattes", "colour settings and colour matches", "looks (blur, sharpen, glow, grain, vignette, "
  "keys)", "titles and text styles", "adjustments and shots of one colour", "keyframes of any value (opacity, transforms, "
  "gains, framings)", "blend modes, opacity and transforms", "the mix (gains, fades, crossfades of sound, ducking, "
  "loudness, a picture shot's own sound)", "outputs and reframes", "stabilizing", "speed ramps and generated pictures between frames",
  "what a timeline shown as a clip holds, beyond a reference to its file", "how a transition other than a crossfade looks")


def rationalTime(frames, rate):
  return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(rate), "value": float(frames)}


def timeRange(start, frames, rate):
  return {"OTIO_SCHEMA": "TimeRange.1", "duration": rationalTime(frames, rate), "start_time": rationalTime(start, rate)}


def item(schema, name, frames, rate, start=0, metadata=None, **more):
  """A Gap.1 or a Clip.2, or with no frames a Track.1 or the Stack.1: what OpenTimelineIO composes timelines of."""
  return {"OTIO_SCHEMA": schema, "metadata": {} if metadata is None else {"reelwright": metadata}, "name": name,
    "source_range": None if frames is None else timeRange(start, frames, rate), "effects": [], "markers": [],
    "enabled": True, "color": None, **more}


def reference(url, available, rate, metadata):
  return {"OTIO_SCHEMA": "ExternalReference.1", "metadata": {"reelwright": metadata}, "name": "",
    "available_range": None if available is None else timeRange(0, available * rate, rate),
    "available_image_bounds": None, "target_url": url}


def marker(kind, start, frames, rate, comment=""):
  return {"OTIO_SCHEMA": "Marker.2", "metadata": {}, "name": kind, "color": markerColours[kind],
    "marked_range": timeRange(start, frames, rate), "comment": comment}


def speedOf(timeline, entry):
  """(the speed a shot is written with, whether it is a ramp): its one speed, or for a speed that changes the mean
  over its frames, which takes the shot through the same stretch of its source."""
  levels = set(levelsOf(entry.speed))
  if len(levels) == 1:
    return levels.pop(), False
  covered = shotTime.offsets(entry.speed, 0, entry.length + 1, timeline.frameRate)[entry.length]
  return covered * timeline.frameRate / entry.length, True


def clipOf(context, timeline, entry, notCarried):
  """The Clip.2 of a shot that shows media: its takes as media references, the active one's place as its source
  range, and its speed as an effect."""
  rate = timeline.frameRate
  references = {}
  for take in entry.takes:
    if take.timeline is not None:
      references[take.name] = reference(pathlib.Path(timelinePath(context.folder, take.timeline)).as_uri(), None, rate,
        {"timeline": take.timeline, "sourceIn": formatTime(take.sourceIn), "rejected": take.rejected, "note": take.note})
    else:
      source = context.source(take.source)
      references[take.name] = reference(pathlib.Path(context.sourcePath(take.source)).as_uri(),
        None if source.kind == "still" else source.duration, rate, {"source": take.source,
        "sourceIn": formatTime(context.takeIn(timeline, entry, take)), "synced": take.synced, "rejected": take.rejected,
        "note": take.note})
  active = entry.activeTake
  if active.timeline is not None:
    notCarried["nestedTimelines"].append(entry.shot)
  if entry.inBetweens != "none":
    notCarried["generatedInBetweens"].append(entry.shot)
  speed, isRamp = speedOf(timeline, entry)
  if isRamp:
    notCarried["speedRamps"].append(entry.shot)
  if speed < 0:
    notCarried["backwards"].append(entry.shot)
  effects = [] if speed == 1 else [{"OTIO_SCHEMA": "FreezeFrame.1" if speed == 0 else "LinearTimeWarp.1", "metadata": {},
    "name": "", "effect_name": "FreezeFrame" if speed == 0 else "LinearTimeWarp", "enabled": True,
    "time_scalar": float(speed)}]
  clip = item("Clip.2", f"shot {entry.shot}", entry.length, rate, context.takeIn(timeline, entry, active) * rate,
    {"shot": entry.shot, "speed": formatTime(speed)}, media_references=references, active_media_reference_key=active.name)
  return {**clip, "effects": effects}


def rowOf(context, timeline, track, kind, notCarried):
  """A Track.1 of a track's shots in order: a clip for each shot that shows media, a gap for every other and for
  the frames between shots, and a transition before the clip of a shot that comes in by one from a clip."""
  rate, children, reached, carried = timeline.frameRate, [], 0, set()
  for entry in track.entries:
    if entry.start > reached:
      children.append(item("Gap.1", "", entry.start - reached, rate))
    take = entry.activeTake
    if take.showsMedia:
      into = entry.transition
      if into is not None and into.fromShot in carried:
        if into.kind != "crossfade":
          notCarried["otherTransitions"].append(entry.shot)
        children.append({"OTIO_SCHEMA": "Transition.1", "metadata": {"reelwright": {"shot": entry.shot, "kind": into.kind}},
          "name": "" if into.kind == "crossfade" else into.kind, "in_offset": rationalTime(into.before, rate),
          "out_offset": rationalTime(into.after, rate),
          "transition_type": dissolve if into.kind == "crossfade" else custom})
      children.append(clipOf(context, timeline, entry, notCarried))
      carried.add(entry.shot)
    else:
      what = "title" if take.isTitle else "colour" if take.isFill else "adjustment"
      notCarried[{"title": "titles", "colour": "colourShots", "adjustment": "adjustments"}[what]].append(entry.shot)
      children.append(item("Gap.1", f"shot {entry.shot} ({what})", entry.length, rate, metadata={"shot": entry.shot,
        "kind": what, **({"text": take.title.text} if take.isTitle else {})}))
    reached = entry.end
  return item("Track.1", track.name, None, rate, children=children, kind=kind)


def songRow(context, timeline):
  """The song as a Track.1: one clip of it over the cut's frames, from the timeline's songStart, with the song map
  as its markers, each at its time of the song; None for a project without a song, or where no frame of the cut
  has any of the song."""
  song, rate = context.song(), timeline.frameRate
  if song is None:
    return None
  first = max(0, timeline.songStart)
  start = timeline.songTimeOf(first)
  frames = min(Fraction(timeline.length - first), (song.duration - start) * rate)
  if frames <= 0:
    return None
  inside = lambda time: start <= time < start + frames / rate
  beatMap = song.beatMap
  markers = [*(marker("beat", time * rate, 0, rate) for time in (beatMap.beats if beatMap else ()) if inside(time)),
    *(marker("bar", time * rate, 0, rate) for time in (beatMap.downbeats if beatMap else ()) if inside(time)),
    *(marker("section", section.start * rate, (section.end - section.start) * rate, rate, section.name)
      for section in song.sections if inside(section.start)),
    *(marker("lyric", line.start * rate, (line.end - line.start) * rate, rate, line.text)
      for line in song.lyrics if inside(line.start))]
  url = pathlib.Path(context.roots.resolve(context.folder, song.file)).as_uri()
  clip = {**item("Clip.2", "song", frames, rate, start * rate, {"song": True},
    media_references={"song": reference(url, song.duration, rate, {"song": True})}, active_media_reference_key="song"),
    "markers": markers}
  gap = [item("Gap.1", "", first, rate)] if first else []
  return item("Track.1", "song", None, rate, children=[*gap, clip], kind="Audio")


def document(context, timeline, name):
  """(a timeline as an OpenTimelineIO document, what of this timeline it does not carry by shot number)."""
  notCarried = {key: [] for key in ("titles", "adjustments", "colourShots", "nestedTimelines", "speedRamps",
    "generatedInBetweens", "backwards", "otherTransitions")}
  rows = [*(rowOf(context, timeline, track, "Video", notCarried) for track in timeline.tracks),
    *(rowOf(context, timeline, track, "Audio", notCarried) for track in timeline.soundTracks)]
  song = songRow(context, timeline)
  rate = timeline.frameRate
  return {"OTIO_SCHEMA": "Timeline.1", "metadata": {"reelwright": {"timeline": name, "frameRate": formatTime(rate),
    "width": timeline.width, "height": timeline.height, "songStart": timeline.songStart}}, "name": name,
    "global_start_time": rationalTime(0, rate),
    "tracks": item("Stack.1", "tracks", None, rate, children=[*rows, *([song] if song else [])])}, notCarried


def frames(time, what):
  """The value of a RationalTime.1 as it was read."""
  if time.get("OTIO_SCHEMA") != "RationalTime.1" or not isinstance(time.get("value"), float) or not isinstance(
      time.get("rate"), float):
    raise MediaError(f"{what} is no RationalTime.1 with a rate and a value: {json.dumps(time)[:120]}")
  return time["value"]


def read(path):
  """What an .otio file written here says, read back from its JSON alone: per track its name, its kind and its
  clips, each with the frame it starts on (the frames of everything before it in its track), its frames, the
  start of its source range, its speed, its active reference and every reference's URL; the transitions, each with
  the clip it comes before; and the markers of every clip by name."""
  with open(path, encoding="utf-8") as held:
    timeline = json.load(held)
  stack = timeline.get("tracks", {})
  if timeline.get("OTIO_SCHEMA") != "Timeline.1" or stack.get("OTIO_SCHEMA") != "Stack.1":
    raise MediaError(f"{path} is no Timeline.1 with a Stack.1 of tracks")
  tracks = []
  for track in stack["children"]:
    if track.get("OTIO_SCHEMA") != "Track.1" or track.get("kind") not in ("Video", "Audio"):
      raise MediaError(f"{path} holds a track that is no Track.1 of video or audio: {str(track.get('name'))[:60]}")
    reached, clips, transitions, pending = 0.0, [], [], None
    for child in track["children"]:
      schema = child.get("OTIO_SCHEMA")
      if schema == "Transition.1":
        pending = {"before": frames(child["in_offset"], "a transition's in_offset"),
          "after": frames(child["out_offset"], "a transition's out_offset"), "type": child["transition_type"],
          "name": child["name"]}
        continue
      if schema not in ("Clip.2", "Gap.1"):
        raise MediaError(f"{path} holds a {schema} in the track {track['name']}, which is not written here")
      length = frames(child["source_range"]["duration"], "a duration")
      if schema == "Clip.2":
        effects = [effect["time_scalar"] for effect in child["effects"]
          if effect["OTIO_SCHEMA"] in ("LinearTimeWarp.1", "FreezeFrame.1")]
        references = child["media_references"]
        if child["active_media_reference_key"] not in references or any(
            found.get("OTIO_SCHEMA") != "ExternalReference.1" for found in references.values()):
          raise MediaError(f"{child['name']} of {path} names an active reference it does not hold, or one that is no "
            "ExternalReference.1")
        clips.append({"name": child["name"], "start": reached, "frames": length,
          "sourceStart": frames(child["source_range"]["start_time"], "a start time"),
          "speed": effects[0] if effects else 1.0, "active": child["active_media_reference_key"],
          "references": {key: found["target_url"] for key, found in references.items()},
          "markers": [(found["name"], frames(found["marked_range"]["start_time"], "a marker's start"),
            frames(found["marked_range"]["duration"], "a marker's duration"), found["comment"])
            for found in child["markers"]]})
        if pending is not None:
          transitions.append({**pending, "into": child["name"], "cut": reached})
      pending = None
      reached += length
    tracks.append({"name": track["name"], "kind": track["kind"], "frames": reached, "clips": clips,
      "transitions": transitions})
  frames(timeline["global_start_time"], "the timeline's start time")
  return {"name": timeline["name"], "rate": timeline["global_start_time"]["rate"], "tracks": tracks}


def expected(context, timeline, name):
  """What `read` has to find in the file of a timeline, worked out from the timeline itself and not from the
  document that was written."""
  rate, tracks = timeline.frameRate, []
  for track, kind in [*((track, "Video") for track in timeline.tracks), *((track, "Audio") for track in timeline.soundTracks)]:
    shown = [entry for entry in track.entries if entry.activeTake.showsMedia]
    numbers = {entry.shot for entry in shown}
    url = lambda take: pathlib.Path(timelinePath(context.folder, take.timeline) if take.timeline is not None
      else context.sourcePath(take.source)).as_uri()
    tracks.append({"name": track.name, "kind": kind, "frames": float(max((entry.end for entry in track.entries), default=0)),
      "clips": [{"name": f"shot {entry.shot}", "start": float(entry.start), "frames": float(entry.length),
        "sourceStart": float(context.takeIn(timeline, entry, entry.activeTake) * rate),
        "speed": float(speedOf(timeline, entry)[0]), "active": entry.active,
        "references": {take.name: url(take) for take in entry.takes}, "markers": []} for entry in shown],
      "transitions": [{"before": float(entry.transition.before), "after": float(entry.transition.after),
        "type": dissolve if entry.transition.kind == "crossfade" else custom,
        "name": "" if entry.transition.kind == "crossfade" else entry.transition.kind, "into": f"shot {entry.shot}",
        "cut": float(entry.start)} for entry in shown if entry.transition is not None and entry.transition.fromShot in numbers]})
  song = context.song()
  first = max(0, timeline.songStart)
  if song is not None and timeline.length > first and song.duration > timeline.songTimeOf(first):
    start = timeline.songTimeOf(first)
    length = min(Fraction(timeline.length - first), (song.duration - start) * rate)
    inside = lambda time: start <= time < start + length / rate
    beatMap = song.beatMap
    markers = [*(("beat", float(time * rate), 0.0, "") for time in (beatMap.beats if beatMap else ()) if inside(time)),
      *(("bar", float(time * rate), 0.0, "") for time in (beatMap.downbeats if beatMap else ()) if inside(time)),
      *(("section", float(section.start * rate), float((section.end - section.start) * rate), section.name)
        for section in song.sections if inside(section.start)),
      *(("lyric", float(line.start * rate), float((line.end - line.start) * rate), line.text)
        for line in song.lyrics if inside(line.start))]
    tracks.append({"name": "song", "kind": "Audio", "frames": float(first + length), "clips": [{"name": "song",
      "start": float(first), "frames": float(length), "sourceStart": float(start * rate), "speed": 1.0, "active": "song",
      "references": {"song": pathlib.Path(context.roots.resolve(context.folder, song.file)).as_uri()},
      "markers": markers}], "transitions": []})
  return {"name": name, "rate": float(rate), "tracks": tracks}


def exportOTIO(context, name):
  """Writes a timeline as renders/<timeline>/<timeline>.otio, reads the file back and stops unless it says what
  the timeline says; returns where it lies, what it holds and what it does not carry."""
  timeline = loadTimeline(context.folder, name)
  written, notCarried = document(context, timeline, name)
  target = os.path.join(derivedFolder(context.folder, rendersFolderName, name), f"{name}.otio")
  with makingDerived(context.folder):
    with unfinished(target) as partial:
      with open(partial, "w", encoding="utf-8", newline="\n") as held:
        json.dump(written, held, indent=1)
    found, wanted = read(target), expected(context, timeline, name)
    if found != wanted:
      differing = [track["name"] for track, other in zip(found["tracks"], wanted["tracks"]) if track != other]
      os.remove(target)
      raise MediaError(f"the file written for {name} does not read back as the timeline: its tracks "
        f"{differing or 'differ in number'} say something else, so it was removed")
  clips = [clip for track in found["tracks"] for clip in track["clips"]]
  transitions = [transition for track in found["tracks"] for transition in track["transitions"]]
  markers = [kind for clip in clips for kind, _, _, _ in clip["markers"]]
  return {"file": target, "timeline": name, "schema": "OpenTimelineIO 0.18 (Timeline.1), written as plain JSON",
    "frames": timeline.length, "tracks": [{"name": track["name"], "kind": track["kind"], "clips": len(track["clips"]),
      "transitions": len(track["transitions"])} for track in found["tracks"]],
    "clips": len(clips), "takesAsReferences": sum(len(clip["references"]) for clip in clips),
    "dissolves": sum(transition["type"] == dissolve for transition in transitions),
    "otherTransitions": sum(transition["type"] == custom for transition in transitions),
    "markers": {kind: markers.count(kind) for kind in markerColours},
    "media": "named by this machine's paths, as file URLs: a file for another program can name no media root",
    "readBack": "the file was read back from its JSON and says what the timeline says: every clip's frames, source "
      "start, speed and references, every transition and every marker",
    "notCarried": {"byShot": {key: shots for key, shots in notCarried.items() if shots}, "never": list(neverCarried)},
    "opened": "this file has not been opened in DaVinci Resolve or any other editor by this server"}
