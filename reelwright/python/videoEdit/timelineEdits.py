"""The editing operations. Each takes a timeline and returns it changed; none touches a file. Frames count timeline
frames; a positive count moves later. Where an entry's first frame moves while its picture stays put (a trim or roll
of its head, the later half of a split), every unsynced take's sourceIn moves with it, and the entry's keyframes,
which count from its first frame, move the other way, so each alternate keeps showing the same picture, placed and
blended the same, on the same timeline frame. A track's keyframes count frames of the timeline and stay on them
whatever moves."""
from fractions import Fraction

from videoEdit import keyframes
from videoEdit.blendModes import normal
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import Keyframe
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import Entry, Take, Track, identityTransform, shotValues

rippleScopes = ("track", "all")


def requireScope(ripple):
  if ripple not in rippleScopes:
    raise ProjectError(f"ripple is one of {list(rippleScopes)}, got {ripple!r}")


def moveHead(timeline, entry, frames):
  """Moves an entry's first frame by frames and keeps every later frame's picture where it is."""
  if frames >= entry.length:
    raise ProjectError(f"shot {entry.shot} is {entry.length} frames long; its start cannot move {frames} frames later")
  entry.start += frames
  entry.length -= frames
  for take in entry.takes:
    if not take.synced:
      take.sourceIn += frames * entry.speed / timeline.frameRate
  for name in shotValues:
    entry.setValue(name, keyframes.shifted(entry.value(name), -frames))


def moveTail(entry, frames):
  if entry.length + frames < 1:
    raise ProjectError(f"shot {entry.shot} is {entry.length} frames long; its end cannot move {-frames} frames earlier")
  entry.length += frames


def newShot(timeline):
  timeline.nextShot += 1
  return timeline.nextShot - 1


def sortTrack(track):
  track.entries.sort(key=lambda entry: entry.start)


def rippled(timeline, track, scope):
  return timeline.tracks if scope == "all" else [track]


def shiftFrom(tracks, frame, frames):
  for track in tracks:
    for entry in track.entries:
      if entry.start >= frame:
        entry.start += frames


def splitEntry(timeline, track, entry, frame):
  """Cuts an entry in two at a frame inside it; the later half is a new shot. Returns the later half."""
  if not entry.start < frame < entry.end:
    raise ProjectError(f"shot {entry.shot} runs from frame {entry.start} to {entry.end - 1}; it can be split at a "
      f"frame after its first, got {frame}")
  later = entry.model_copy(deep=True)
  later.shot = newShot(timeline)
  moveHead(timeline, later, frame - entry.start)
  entry.length = frame - entry.start
  track.entries.append(later)
  sortTrack(track)
  return later


def clearRange(timeline, track, first, end):
  """Frees frames first to end - 1 of a track: entries inside go, entries across an edge are trimmed, and an entry
  across both is split around the range."""
  for entry in list(track.entries):
    if entry.start < first and entry.end > end:
      splitEntry(timeline, track, entry, first)
  for entry in list(track.entries):
    if entry.end <= first or entry.start >= end:
      continue
    if entry.start < first:
      moveTail(entry, first - entry.end)
    elif entry.end <= end:
      track.entries.remove(entry)
    else:
      moveHead(timeline, entry, end - entry.start)


def addTrack(timeline, name):
  timeline.tracks.append(Track(name=name, opacity=Fraction(1), blend=normal, entries=[]))
  return timeline


def moveTrack(timeline, name, position):
  """Puts a track at another place among the layers: 0 is the bottom."""
  track = timeline.track(name)
  if not 0 <= position < len(timeline.tracks):
    raise ProjectError(f"a track's place is 0, the bottom, to {len(timeline.tracks) - 1}, the top, got {position}")
  timeline.tracks.remove(track)
  timeline.tracks.insert(position, track)
  return timeline


def removeTrack(timeline, name):
  track = timeline.track(name)
  if track.entries:
    raise ProjectError(f"track {name} still holds shots {[entry.shot for entry in track.entries]}")
  timeline.tracks.remove(track)
  return timeline


def placeShot(timeline, trackName, start, length, take, speed, mode, ripple):
  """Puts a new shot on a track. place: the frames must be free. overwrite: what is there gives way. insert:
  everything from start on moves later by length, an entry across start being split there. The new shot takes the
  timeline's next number, before any shot the edit splits off."""
  requireScope(ripple)
  track = timeline.track(trackName)
  shot = newShot(timeline)
  if mode == "overwrite":
    clearRange(timeline, track, start, start + length)
  elif mode == "insert":
    for affected in rippled(timeline, track, ripple):
      for entry in list(affected.entries):
        if entry.start < start < entry.end:
          splitEntry(timeline, affected, entry, start)
    shiftFrom(rippled(timeline, track, ripple), start, length)
  elif mode != "place":
    raise ProjectError(f"mode is one of ['place', 'overwrite', 'insert'], got {mode!r}")
  track.entries.append(Entry(shot=shot, start=start, length=length, speed=speed, takes=[take], active=take.name,
    opacity=Fraction(1), blend=None, transform=identityTransform()))
  sortTrack(track)
  return timeline


def removeShot(timeline, shot, closeGap, ripple):
  requireScope(ripple)
  track, entry = timeline.located(shot)
  track.entries.remove(entry)
  if closeGap:
    shiftFrom(rippled(timeline, track, ripple), entry.end, -entry.length)
  return timeline


def neighbour(track, entry, side):
  """The entry that touches an entry's start (side -1) or end (side 1), or None."""
  for other in track.entries:
    if (side == -1 and other.end == entry.start) or (side == 1 and other.start == entry.end):
      return other
  return None


def trimShot(timeline, shot, edge, frames, mode, ripple):
  """Moves one edge of a shot by frames. trim: nothing else moves. ripple: the shot's length changes and everything
  after it moves to match. roll: the touching neighbour's edge moves with it, so the cut moves and nothing else."""
  requireScope(ripple)
  track, entry = timeline.located(shot)
  if edge not in ("start", "end") or mode not in ("trim", "ripple", "roll"):
    raise ProjectError(f"edge is 'start' or 'end' and mode is 'trim', 'ripple' or 'roll', got {edge!r} and {mode!r}")
  if mode == "roll":
    other = neighbour(track, entry, -1 if edge == "start" else 1)
    if other is None:
      raise ProjectError(f"shot {shot} has no shot touching its {edge} to roll against")
    if edge == "start":
      moveTail(other, frames)
      moveHead(timeline, entry, frames)
    else:
      moveTail(entry, frames)
      moveHead(timeline, other, frames)
  elif edge == "end":
    after = entry.end
    moveTail(entry, frames)
    if mode == "ripple":
      shiftFrom(rippled(timeline, track, ripple), after, frames)
  else:
    moveHead(timeline, entry, frames)
    if mode == "ripple":
      entry.start -= frames
      shiftFrom(rippled(timeline, track, ripple), entry.start + 1, -frames)
  return timeline


def slipShot(timeline, shot, takeName, by):
  """Shows a different stretch of the source in the same slot: the take's sourceIn moves by a source time."""
  _, entry = timeline.located(shot)
  take = entry.take(entry.active if takeName is None else takeName)
  if take.synced:
    raise ProjectError(f"take {take.name} of shot {shot} is synced: its place follows the song and cannot slip")
  if take.sourceIn + by < 0:
    raise ProjectError(f"take {take.name} of shot {shot} starts at {formatTime(take.sourceIn)} of its source; it "
      f"cannot slip {formatTime(-by)} earlier")
  take.sourceIn += by
  return timeline


def slideShot(timeline, shot, frames):
  """Moves a shot between its neighbours without changing what it shows: a neighbour that touches it gives or takes
  the frames, and where there is a gap instead the gap does."""
  track, entry = timeline.located(shot)
  before, after = neighbour(track, entry, -1), neighbour(track, entry, 1)
  if before is not None:
    moveTail(before, frames)
  if after is not None:
    moveHead(timeline, after, frames)
  entry.start += frames
  return timeline


def moveShot(timeline, shot, start, trackName):
  track, entry = timeline.located(shot)
  target = track if trackName is None else timeline.track(trackName)
  track.entries.remove(entry)
  entry.start = start
  target.entries.append(entry)
  sortTrack(target)
  return timeline


def splitShot(timeline, shot, frame):
  track, entry = timeline.located(shot)
  splitEntry(timeline, track, entry, frame)
  return timeline


def shiftAfter(timeline, frame, frames, trackName):
  """Moves every shot that starts at or after a frame, on one track or on all of them."""
  shiftFrom(timeline.tracks if trackName is None else [timeline.track(trackName)], frame, frames)
  return timeline


def fittedSpeed(timeline, length, sourceIn, sourceOut):
  """The speed at which a slot of length frames shows a source from sourceIn up to, not including, sourceOut."""
  if sourceOut <= sourceIn:
    raise ProjectError(f"sourceOut is after sourceIn, got {formatTime(sourceIn)} to {formatTime(sourceOut)}")
  return (sourceOut - sourceIn) * timeline.frameRate / length


def setShotSpeed(timeline, shot, speed, sourceOut):
  """Plays a shot's source faster or slower in the same slot, at a speed or at the speed that fits the active take
  from its sourceIn up to sourceOut; what each take shows on the shot's first frame stays."""
  _, entry = timeline.located(shot)
  if (speed is None) == (sourceOut is None):
    raise ProjectError("give exactly one of speed and sourceOut")
  if sourceOut is not None:
    if entry.activeTake.synced:
      raise ProjectError(f"the active take of shot {shot} is synced, which plays at speed 1; it has no sourceIn to "
        "fit from")
    speed = fittedSpeed(timeline, entry.length, entry.activeTake.sourceIn, sourceOut)
  entry.speed = speed
  return timeline


def addTake(timeline, shot, take):
  _, entry = timeline.located(shot)
  entry.takes.append(take)
  return timeline


def removeTake(timeline, shot, takeName):
  _, entry = timeline.located(shot)
  take = entry.take(takeName)
  if take.name == entry.active:
    raise ProjectError(f"take {take.name} is the active take of shot {shot}; make another take active before removing "
      "it")
  entry.takes.remove(take)
  return timeline


def setActiveTake(timeline, shot, takeName):
  _, entry = timeline.located(shot)
  entry.active = entry.take(takeName).name
  return timeline


def markTake(timeline, shot, takeName, rejected, note):
  _, entry = timeline.located(shot)
  take = entry.take(takeName)
  take.rejected, take.note = rejected, note
  return timeline


def setSongStart(timeline, frame):
  timeline.songStart = frame
  return timeline


def owner(timeline, shot, trackName):
  """(the shot or the track that a tool names, what to call it): exactly one of the two is named."""
  if (shot is None) == (trackName is None):
    raise ProjectError("give exactly one of shot and track")
  return (timeline.located(shot)[1], f"shot {shot}") if trackName is None else (timeline.track(trackName),
    f"track {trackName}")


def setKeyframe(timeline, shot, trackName, name, frame, value, interpolation, bezier):
  """Sets a keyframe of one of a shot's or a track's values: in place of the one on its frame, as one more, or as
  the first of a value that was a number, which it then no longer is."""
  owned, _ = owner(timeline, shot, trackName)
  owned.setValue(name, keyframes.withKeyframe(owned.value(name),
    Keyframe(frame=frame, value=value, interpolation=interpolation, bezier=bezier)))
  return timeline


def removeKeyframe(timeline, shot, trackName, name, frame):
  owned, what = owner(timeline, shot, trackName)
  owned.setValue(name, keyframes.withoutKeyframe(owned.value(name), frame, f"the {name} of {what}"))
  return timeline


def clearKeyframes(timeline, shot, trackName, name, value):
  """Makes a value a number that never changes; whatever keyframes it had go."""
  owned, _ = owner(timeline, shot, trackName)
  owned.setValue(name, value)
  return timeline


def setBlend(timeline, shot, trackName, blend):
  """Sets the blend mode of a track, or of a shot; a shot with none (None) takes its track's."""
  owned, what = owner(timeline, shot, trackName)
  if blend is None and shot is None:
    raise ProjectError(f"{what} has a blend mode of its own; only a shot can leave it to its track")
  owned.blend = blend
  return timeline


def framing(timeline, entry, rectangle):
  """(scale, positionX, positionY) that make a rectangle of the frame, as the shot lies in it untransformed, fill
  the frame: (left, top, width), its height following from the frame's shape."""
  left, top, width = rectangle
  if width <= 0:
    raise ProjectError(f"a framing is a rectangle of the frame with a width above 0, got {formatTime(width)}")
  scale = timeline.width / width
  centre = (left + width / 2, top + width * timeline.height / timeline.width / 2)
  frameCentre = (Fraction(timeline.width, 2), Fraction(timeline.height, 2))
  anchor = [entry.value(name) for name in ("anchorX", "anchorY")]
  return (scale, *(-anchor[axis] - scale * (centre[axis] - frameCentre[axis] - anchor[axis]) for axis in (0, 1)))


def animateFraming(timeline, shot, fromRectangle, toRectangle, firstFrame, lastFrame, interpolation, bezier):
  """Writes the keyframes of a push-in, a pull-out or a pan: scale and position go from showing one rectangle of
  the untransformed frame to showing another, between two frames of the shot. Whatever keyframes scale and
  position had are replaced by these two each. The shot must not turn, and its anchor must stay put."""
  _, entry = timeline.located(shot)
  first, last = 0 if firstFrame is None else firstFrame, entry.length - 1 if lastFrame is None else lastFrame
  if not first < last:
    raise ProjectError(f"a framing moves from one frame of the shot to a later one, got {first} to {last}")
  if any(level != 0 for level in keyframes.levelsOf(entry.value("rotation"))) or any(
      keyframes.isKeyed(entry.value(name)) for name in ("anchorX", "anchorY")):
    raise ProjectError(f"shot {shot} turns or has a keyframed anchor; a framing is written for a shot with rotation "
      "0 and an anchor that stays put")
  ends = [framing(timeline, entry, rectangle) for rectangle in (fromRectangle, toRectangle)]
  for place, name in enumerate(("scale", "positionX", "positionY")):
    entry.setValue(name, [Keyframe(frame=frame, value=values[place], interpolation=interpolation, bezier=bezier)
      for frame, values in zip((first, last), ends)])
  return timeline


def describedTrack(track):
  return {"name": track.name, "opacity": keyframes.described(track.opacity), "blend": track.blend}


def described(track, entry):
  take = entry.activeTake
  return {"track": track.name, "start": entry.start, "length": entry.length, "speed": formatTime(entry.speed),
    "active": entry.active, "source": take.source, "takes": [{"name": other.name, "source": other.source,
    "synced": other.synced, "sourceIn": None if other.sourceIn is None else formatTime(other.sourceIn),
    "rejected": other.rejected, "note": other.note} for other in entry.takes], "blend": entry.blend,
    **{name: keyframes.described(entry.value(name)) for name in shotValues}}


def touchedShots(before, after):
  """The shots of after whose pictures an edit may have changed: those it added or changed, and when the song moved
  against the timeline, every shot with a synced take."""
  difference = changesBetween(before, after)
  touched = {found["shot"] for found in difference["added"] + difference["changed"]}
  if before.songStart != after.songStart:
    touched |= {entry.shot for entry in after.entries if any(take.synced for take in entry.takes)}
  return sorted(touched)


def changesBetween(before, after):
  """What an edit did, by shot number: shots added, removed, and changed with only the fields that differ; and the
  tracks and the song's start when the edit changed them."""
  earlier = {entry.shot: described(track, entry) for track in before.tracks for entry in track.entries}
  later = {entry.shot: described(track, entry) for track in after.tracks for entry in track.entries}
  changed = []
  for shot in sorted(set(earlier) & set(later)):
    fields = {field: {"before": earlier[shot][field], "after": later[shot][field]} for field in earlier[shot]
      if earlier[shot][field] != later[shot][field]}
    if fields:
      changed.append({"shot": shot, **fields})
  settings = {name: {"before": was, "after": now} for name, was, now in (
    ("tracks", [describedTrack(track) for track in before.tracks], [describedTrack(track) for track in after.tracks]),
    ("songStart", before.songStart, after.songStart)) if was != now}
  return {"added": [{"shot": shot, **later[shot]} for shot in sorted(set(later) - set(earlier))],
    "removed": [{"shot": shot, **earlier[shot]} for shot in sorted(set(earlier) - set(later))], "changed": changed,
    **settings}


def newTake(name, source, sourceIn, synced):
  return Take(name=name, source=source, synced=synced, sourceIn=sourceIn, rejected=False, note="")
