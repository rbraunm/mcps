"""The editing operations. Each takes an opened timeline and returns it changed; none touches a file. A shot is changed
only once located() or mine() gave it out, and one that only moves along is replaced by itself elsewhere (movedTo). Frames
count timeline frames; a positive count moves later. Where an entry's first frame moves while its picture stays put (a trim or roll
of its head, the later half of a split), every unsynced take's sourceIn moves with it, by the source time the entry's
speed covers over those frames, and the entry's keyframes, which count from its first frame, move the other way, so
each alternate keeps showing the same picture, at the same speed, placed and blended the same, on the same timeline
frame. A track's keyframes count frames of the timeline and stay on them whatever moves.

A transition belongs to the cut between its two shots and goes where that cut goes: a roll or a slide moves it, a
ripple carries it, and a split of the outgoing shot hands it to the later half. Removing either of its shots takes
it off. An edit that would part its two shots, put another shot between them or leave it without room in them is
refused by the timeline's own check."""
import bisect
import hashlib
import math
from fractions import Fraction

from videoEdit import cutOutputs, keyframes, shotLooks, shotTime
from videoEdit.blendModes import normal
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import Keyframe
from videoEdit.projectFiles import ProjectError
from videoEdit.textStyles import styleFields
from videoEdit.timelineModel import (Change, Channels, Clean, ColourRange, Curves, Ducking, Entry, Glow, Grain, Key, Loudness, Mask, MaskPoint, Reframe, Sound,
  Take, Title, TitleFont, TitleLayout, Track, Transition, Vignette, changeRanges, cleanRanges, colourRanges, colourValues, curveNames, entriesOf, framingValues,
  largestOffset, lookParts, maskShapes,
  neutralColour, neutralLook, neutralWheels, plainSound, shotValues, trackKinds, straightCurve, titleColours, titleValues,
  transitionReach, wheelChannels, wheelRanges, wipeKinds)

rippleScopes = ("track", "all")
layoutValues = ("x", "y", "width", "scale")


def requireScope(ripple, moving=True):
  """A ripple's scope is known, and is the usual one where the edit moves no other shot along."""
  if ripple not in rippleScopes:
    raise ProjectError(f"ripple is one of {list(rippleScopes)}, got {ripple!r}")
  if not moving and ripple != rippleScopes[0]:
    raise ProjectError(f"ripple says which tracks' later shots move along with an edit that moves them (an insert, a "
      f"closed gap, a ripple trim); this edit moves no other shot, so it takes no ripple, got {ripple!r}")


def moveHead(timeline, entry, frames):
  """Moves an entry's first frame by frames and keeps every later frame's picture where it is."""
  if frames >= entry.length:
    raise ProjectError(f"shot {entry.shot} is {entry.length} frames long; its start cannot move {frames} frames later")
  entry.start += frames
  entry.length -= frames
  covered = shotTime.offsets(entry.speed, frames, frames + 1, timeline.frameRate)[0]
  for take in entry.takes:
    if not take.synced and take.showsMedia:
      take.sourceIn += covered
  for name in entry.valueNames:
    entry.setValue(name, keyframes.shifted(entry.value(name), -frames))


def moveTail(entry, frames):
  if entry.length + frames < 1:
    raise ProjectError(f"shot {entry.shot} is {entry.length} frames long; its end cannot move {-frames} frames earlier")
  entry.length += frames


def newShot(timeline):
  timeline.nextShot += 1
  return timeline.nextShot - 1


def putOn(track, entry):
  bisect.insort(track.entries, entry, key=lambda other: other.start)


def rippled(timeline, track, scope):
  return timeline.allTracks if scope == "all" else [track]


def shiftFrom(tracks, frame, frames):
  for track in tracks:
    for place, entry in enumerate(track.entries):
      if entry.start >= frame:
        if getattr(entry, "held", False):
          track.entries[place] = entry.movedTo(entry.start + frames)
        else:
          entry.start += frames


def followedBy(track, shot):
  """The shot that comes in by a transition from a shot, or None."""
  return next((entry for entry in track.entries if entry.transition is not None and entry.transition.fromShot == shot), None)


def takeOff(track, entry):
  track.entries = [other for other in track.entries if other is not entry]


def splitEntry(timeline, track, entry, frame):
  """Cuts an entry in two at a frame inside it; the later half is a new shot. Returns the later half."""
  if not entry.start < frame < entry.end:
    raise ProjectError(f"shot {entry.shot} runs from frame {entry.start} to {entry.end - 1}; it can be split at a "
      f"frame after its first, got {frame}")
  entry = timeline.mine(track, entry)
  later = entry.model_copy(deep=True)
  later.shot, later.transition, later.plan = newShot(timeline), None, None
  moveHead(timeline, later, frame - entry.start)
  entry.length = frame - entry.start
  if entry.sound is not None:
    if entry.sound.fadeIn > entry.length or later.sound.fadeOut > later.length:
      raise ProjectError(f"shot {entry.shot}'s sound fades in over its first {entry.sound.fadeIn} frames and out over "
        f"its last {later.sound.fadeOut}; a split at frame {frame} would cut through a fade, which neither half "
        "could hold whole: split outside the fades, or set them again first (setSound)")
    # The sound goes on across the cut: it fades in at the earlier half's start and out at the later half's end.
    entry.sound.fadeOut, later.sound.fadeIn = 0, 0
  following = followedBy(track, entry.shot)
  if following is not None:
    timeline.mine(track, following).transition.fromShot = later.shot
  putOn(track, later)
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
      moveTail(timeline.mine(track, entry), first - entry.end)
    elif entry.end <= end:
      takeOff(track, entry)
    else:
      moveHead(timeline, timeline.mine(track, entry), end - entry.start)


def newTrack(name):
  return Track(name=name)


def addTrack(timeline, name, kind="picture"):
  """Adds an empty track: a picture track above the other picture tracks, or a sound track after the other sound
  tracks."""
  if kind not in trackKinds:
    raise ProjectError(f"a track's kind is one of {list(trackKinds)}, got {kind!r}")
  (timeline.soundTracks if kind == "sound" else timeline.tracks).append(newTrack(name))
  return timeline


def tracksWith(timeline, track):
  """The list a track is in: the picture tracks, or the sound tracks."""
  return timeline.soundTracks if timeline.isSoundTrack(track) else timeline.tracks


def moveTrack(timeline, name, position):
  """Puts a track at another place among the tracks of its kind: for a picture track among the layers, 0 being the
  bottom; for a sound track among the sound tracks, whose order is that of the rows of the mix's picture."""
  track = timeline.track(name)
  among = tracksWith(timeline, track)
  if not 0 <= position < len(among):
    raise ProjectError(f"a sound track's place is 0 to {len(among) - 1} among the sound tracks, got {position}"
      if among is timeline.soundTracks else
      f"a track's place is 0, the bottom, to {len(among) - 1}, the top, got {position}")
  among.remove(track)
  among.insert(position, track)
  return timeline


def removeTrack(timeline, name):
  track = timeline.track(name)
  if track.entries:
    raise ProjectError(f"track {name} still holds shots {[entry.shot for entry in track.entries]}")
  tracksWith(timeline, track).remove(track)
  return timeline


def usualRetime(speed):
  """How a sound that is not at speed 1 sounds where nothing was said of it."""
  return "withPitch" if speed < 0 else "keepPitch"


def placeShot(timeline, trackName, start, length, take, speed, mode, ripple):
  """Puts a new shot on a track. place: the frames must be free. overwrite: what is there gives way. insert:
  everything from start on moves later by length, an entry across start being split there. The new shot takes the
  timeline's next number, before any shot the edit splits off."""
  requireScope(ripple, mode == "insert")
  track = timeline.track(trackName)
  shot = newShot(timeline)
  if mode == "overwrite":
    clearRange(timeline, track, start, start + length)
  elif mode == "insert":
    makeRoom(timeline, track, start, length, ripple)
  elif mode != "place":
    raise ProjectError(f"mode is one of ['place', 'overwrite', 'insert'], got {mode!r}")
  sound = plainSound() if timeline.isSoundTrack(track) else None
  if sound is not None and speed != 1:
    sound.retime = usualRetime(speed)
  putOn(track, Entry(shot=shot, start=start, length=length, speed=speed, takes=[take], active=take.name, sound=sound))
  return timeline


def makeRoom(timeline, track, start, length, ripple):
  """Moves everything from a frame on later by a length, on the track or on all, an entry across that frame being
  split there."""
  for affected in rippled(timeline, track, ripple):
    for entry in list(affected.entries):
      if entry.start < start < entry.end:
        splitEntry(timeline, affected, entry, start)
  shiftFrom(rippled(timeline, track, ripple), start, length)


def freezeFrame(timeline, shot, frame, frames, ripple):
  """Holds the picture a shot shows on a frame of the timeline for a number of frames before the shot goes on from
  it: the shot is split at that frame, everything from there on moves later, and a new shot of speed 0 fills the
  frames between, showing what that frame showed, placed and faded as on that frame. The new shot takes the
  timeline's next number, before the later half of the split."""
  requireScope(ripple)
  track, entry = timeline.located(shot)
  if not entry.start <= frame < entry.end or frames < 1:
    raise ProjectError(f"shot {shot} runs from frame {entry.start} to {entry.end - 1}; a freeze holds one of those "
      f"frames for 1 frame or more, got frame {frame} for {frames}")
  if any(take.synced for take in entry.takes):
    raise ProjectError(f"shot {shot} has a synced take, which follows the song at speed 1 and cannot be held")
  if entry.inBetweens != "none":
    raise ProjectError(f"shot {shot} shows generated pictures between its source frames (inBetweens "
      f"{entry.inBetweens}), and a held frame is a source frame; set its inBetweens to none first")
  place = frame - entry.start
  held = entry.model_copy(deep=True)
  held.plan = None
  # A held picture has no sound: the shot's sound stops for the frames of the freeze and goes on after them.
  held.shot, held.transition, held.sound = newShot(timeline), None, None
  covered = shotTime.offsets(entry.speed, place, place + 1, timeline.frameRate)[0]
  for take in held.takes:
    take.sourceIn += covered
  for name in held.valueNames:
    held.setValue(name, keyframes.valueAt(entry.value(name), place))
  held.speed, held.start, held.length = Fraction(0), frame, frames
  makeRoom(timeline, track, frame, frames, ripple)
  putOn(track, held)
  return timeline


def removeShot(timeline, shot, closeGap, ripple):
  requireScope(ripple, closeGap)
  track, entry = timeline.located(shot)
  takeOff(track, entry)
  following = followedBy(track, shot)
  if following is not None:
    timeline.mine(track, following).transition = None
  if closeGap:
    shiftFrom(rippled(timeline, track, ripple), entry.end, -entry.length)
  return timeline


def neighbour(timeline, track, entry, side):
  """The entry that touches an entry's start (side -1) or end (side 1), the caller's to change, or None."""
  for other in track.entries:
    if (side == -1 and other.end == entry.start) or (side == 1 and other.start == entry.end):
      return timeline.mine(track, other)
  return None


def trimShot(timeline, shot, edge, frames, mode, ripple):
  """Moves one edge of a shot by frames. trim: nothing else moves. ripple: the shot's length changes and everything
  after it moves to match. roll: the touching neighbour's edge moves with it, so the cut moves and nothing else."""
  requireScope(ripple, mode == "ripple")
  track, entry = timeline.located(shot)
  if edge not in ("start", "end") or mode not in ("trim", "ripple", "roll"):
    raise ProjectError(f"edge is 'start' or 'end' and mode is 'trim', 'ripple' or 'roll', got {edge!r} and {mode!r}")
  if mode == "roll":
    other = neighbour(timeline, track, entry, -1 if edge == "start" else 1)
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
  take.sourceIn += by
  return timeline


def slideShot(timeline, shot, frames):
  """Moves a shot between its neighbours without changing what it shows: a neighbour that touches it gives or takes
  the frames, and where there is a gap instead the gap does."""
  track, entry = timeline.located(shot)
  before, after = neighbour(timeline, track, entry, -1), neighbour(timeline, track, entry, 1)
  if before is not None:
    moveTail(before, frames)
  if after is not None:
    moveHead(timeline, after, frames)
  entry.start += frames
  return timeline


def moveShot(timeline, shot, start, trackName):
  track, entry = timeline.located(shot)
  target = track if trackName is None else timeline.track(trackName)
  takeOff(track, entry)
  entry.start = start
  putOn(target, entry)
  return timeline


def splitShot(timeline, shot, frame):
  track, entry = timeline.located(shot)
  splitEntry(timeline, track, entry, frame)
  return timeline


def shiftAfter(timeline, frame, frames, trackName):
  """Moves every shot that starts at or after a frame, on one track or on all of them."""
  shiftFrom(timeline.allTracks if trackName is None else [timeline.track(trackName)], frame, frames)
  return timeline


def fittedSpeed(timeline, length, sourceIn, sourceOut):
  """The speed at which a slot of length frames shows a source from sourceIn up to, not including, sourceOut; below
  0, and so backwards, for a sourceOut before sourceIn."""
  if length < 1:
    raise ProjectError(f"a shot lasts at least one frame, got {length}")
  if sourceOut == sourceIn:
    raise ProjectError(f"sourceOut is another time than sourceIn, got {formatTime(sourceIn)} for both; a shot that "
      "holds one picture has the speed 0")
  return (sourceOut - sourceIn) * timeline.frameRate / length


def setShotSpeed(timeline, shot, speed, sourceOut):
  """Plays a shot's source faster or slower in the same slot, at one speed on every frame (0 holds the first
  frame's picture, below 0 plays backwards from it) or at the speed that fits the active take from its sourceIn up
  to sourceOut; what each take shows on the shot's first frame stays. Whatever keyframes the speed had go."""
  _, entry = timeline.located(shot)
  if (speed is None) == (sourceOut is None):
    raise ProjectError("give exactly one of speed and sourceOut")
  if sourceOut is not None:
    if entry.activeTake.synced:
      raise ProjectError(f"the active take of shot {shot} is synced, which plays at speed 1; it has no sourceIn to "
        "fit from")
    speed = fittedSpeed(timeline, entry.length, entry.activeTake.sourceIn, sourceOut)
  entry.speed = speed
  if entry.sound is not None and speed != 1 and entry.sound.retime is None:
    entry.sound.retime = usualRetime(speed)
  return timeline


def reverseShot(timeline, shot):
  """Plays a shot's frames in the opposite order: its speed changes sign, and every take starts where it ended."""
  _, entry = timeline.located(shot)
  if keyframes.isKeyed(entry.speed):
    raise ProjectError(f"shot {shot}'s speed is keyframed; a speed that changes is turned round by its keyframes, "
      "each speed with the other sign")
  if any(take.synced for take in entry.takes):
    raise ProjectError(f"shot {shot} has a synced take, which follows the song at speed 1 and cannot play backwards")
  last = shotTime.offsets(entry.speed, entry.length - 1, entry.length, timeline.frameRate)[0]
  for take in entry.takes:
    take.sourceIn += last
  entry.speed = -entry.speed
  return timeline


def setInBetweens(timeline, shot, kind):
  """Sets what a shot shows where a frame's source time falls between two source frames: none (the source frame
  on screen then), blend or motion (a picture generated from the two frames around it)."""
  _, entry = timeline.located(shot)
  entry.inBetweens = kind
  return timeline


def setTransition(timeline, shot, kind, frames, place, easing, softness, pattern, outgoingHandle, incomingHandle):
  """Makes a shot come in by a transition from the shot that ends where it starts on its track, in place of any
  it had. A handle left out is the source going on, where the transition shows that shot beyond its own frames,
  and a wipe's softness left out is 0."""
  track, entry = timeline.located(shot)
  before = neighbour(timeline, track, entry, -1)
  if before is None:
    raise ProjectError(f"no shot of track {track.name} ends where shot {shot} starts, at frame {entry.start}; a "
      "transition lies between two shots that touch")
  framesBefore, framesAfter = transitionReach(place, frames)
  entry.transition = Transition(fromShot=before.shot, kind=kind, frames=frames, place=place, easing=easing,
    softness=Fraction(0) if softness is None and kind in wipeKinds else softness, pattern=pattern,
    outgoingHandle=outgoingHandle or ("source" if framesAfter else None),
    incomingHandle=incomingHandle or ("source" if framesBefore else None))
  return timeline


def removeTransition(timeline, shot):
  _, entry = timeline.located(shot)
  if entry.transition is None:
    raise ProjectError(f"shot {shot} comes in by a cut; it has no transition to take off")
  entry.transition = None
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


def owner(timeline, shot, trackName, name=None):
  """(the shot or the track that a tool names, what to call it): exactly one of the two is named; or the timeline
  itself, for the one value it has of its own, the song's gain, which goes with neither."""
  if shot is None and trackName is None and (name == "songGain" or (isinstance(name, str) and name.startswith(("output.", "camera.")))):
    return timeline, "the song" if name == "songGain" else "the timeline"
  if (shot is None) == (trackName is None):
    raise ProjectError("give exactly one of shot and track")
  return (timeline.located(shot)[1], f"shot {shot}") if trackName is None else (timeline.track(trackName),
    f"track {trackName}")


def setKeyframe(timeline, shot, trackName, name, frame, value, interpolation, bezier):
  """Sets a keyframe of one of a shot's or a track's values: in place of the one on its frame, as one more, or as
  the first of a value that was a number, which it then no longer is."""
  owned, _ = owner(timeline, shot, trackName, name)
  owned.setValue(name, keyframes.withKeyframe(owned.value(name),
    Keyframe(frame=frame, value=value, interpolation=interpolation, bezier=bezier)))
  return timeline


def removeKeyframe(timeline, shot, trackName, name, frame):
  owned, what = owner(timeline, shot, trackName, name)
  owned.setValue(name, keyframes.withoutKeyframe(owned.value(name), frame, f"the {name} of {what}"))
  return timeline


def clearKeyframes(timeline, shot, trackName, name, value):
  """Makes a value a number that never changes; whatever keyframes it had go."""
  owned, _ = owner(timeline, shot, trackName, name)
  owned.setValue(name, value)
  return timeline


def setBlend(timeline, shot, trackName, blend):
  """Sets the blend mode of a track, or of a shot; a shot with none (None) takes its track's."""
  owned, what = owner(timeline, shot, trackName)
  if blend is None and shot is None:
    raise ProjectError(f"{what} has a blend mode of its own; only a shot can leave it to its track")
  owned.blend = blend
  return timeline


def setLight(timeline, shot, trackName, light):
  """Sets in which space blur, glow and resampling work on a track's shots or on one shot; None takes it from what
  stands over it, the track or the project."""
  owned, _ = owner(timeline, shot, trackName)
  owned.light = light
  return timeline


def framing(timeline, entry, rectangle):
  """(scale, positionX, positionY) that make a rectangle of the frame, as the shot lies in it untransformed, fill
  the frame: (left, top, width), its height following from the frame's shape."""
  if len(rectangle) != 3:
    raise ProjectError("a framing is the three numbers left, top and width of a rectangle of the frame, got "
      f"{len(rectangle)} numbers")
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


def newMask(shape, combine, inverted, space, feather, centre, size, rotation, points, curved, matteShot, matteChannel):
  """A mask from what a tool was given: for a rectangle or an ellipse its centre (x, y), size (width, height) and
  rotation; for an outline its points, each (x, y), and whether it is curved; for a matte the shot and the
  channel. What a shape does not have must not be given."""
  if shape not in maskShapes:
    raise ProjectError(f"a mask's shape is one of {list(maskShapes)}, got {shape!r}")
  isBox, isOutline, isMatte = shape in ("rectangle", "ellipse"), shape == "outline", shape == "matte"
  for name, given, wanted in (("centre", centre, isBox), ("size", size, isBox), ("points", points, isOutline),
      ("matteShot", matteShot, isMatte)):
    if (given is not None) != wanted:
      raise ProjectError(f"a mask of the shape {shape} {'needs' if wanted else 'takes no'} {name}")
  for name, given, wanted in (("rotation", rotation, isBox), ("curved", curved, isOutline),
      ("matteChannel", matteChannel, isMatte), ("space", space, not isMatte), ("feather", feather, not isMatte)):
    if given is not None and not wanted:
      raise ProjectError(f"a mask of the shape {shape} takes no {name}")
  for name, pair in (("centre", centre), ("size", size), *((f"point {place}", point) for place, point in
      enumerate(points or (), 1))):
    if pair is not None and len(pair) != 2:
      raise ProjectError(f"a mask's {name} is two numbers, got {len(pair)}")
  drawn = {} if isMatte else {"space": "picture" if space is None else space,
    "feather": Fraction(0) if feather is None else feather}
  box = {"centreX": centre[0], "centreY": centre[1], "width": size[0], "height": size[1],
    "rotation": Fraction(0) if rotation is None else rotation} if isBox else {}
  outline = {"points": [MaskPoint(x=x, y=y) for x, y in points], "curved": bool(curved)} if isOutline else {}
  matte = {"matteShot": matteShot, "matteChannel": "brightness" if matteChannel is None else matteChannel} if isMatte else {}
  return Mask(**{"space": None, "feather": None, "centreX": None, "centreY": None, "width": None, "height": None,
    "rotation": None, "points": None, "curved": None, "matteShot": None, "matteChannel": None, "shape": shape,
    "combine": combine, "inverted": inverted, **drawn, **box, **outline, **matte})


def setMask(timeline, shot, number, mask):
  """Sets one of a shot's masks, counted from 1: in place of the one of that number, or with no number after the
  others; with no mask, the one of that number is taken off and the later ones move up."""
  _, entry = timeline.located(shot)
  if number is not None and not 1 <= number <= len(entry.masks):
    raise ProjectError(f"shot {shot} has {len(entry.masks)} masks, numbered from 1, got {number}")
  if mask is None:
    if number is None:
      raise ProjectError("name the mask to take off by its number")
    del entry.masks[number - 1]
  elif number is None:
    entry.masks.append(mask)
  else:
    entry.masks[number - 1] = mask
  return timeline


def matteFromSource(timeline, shot, number, source, channel, inverted, combine):
  """Makes a logged clip a shot's matte: the clip is laid as a shot of its own on a track above, over the shot's
  frames, with the shot's speed, place in its source and transform and with the opacity 0, so that it is drawn for
  the shot and not seen, and is set as the shot's mask of a number (after its others when None). The clip is one
  that has the shot's own clip's frames one for one, so that it lies on the shot's picture on every frame. Returns
  the timeline; the matte's shot takes the next shot number."""
  track, entry = timeline.located(shot)
  take = entry.activeTake
  if timeline.isSoundTrack(track) or take.source is None or take.synced or entry.stabilize is not None:
    raise ProjectError(f"shot {shot} takes a clip as its matte when it shows a logged clip itself, not synced to the "
      "song and not stabilized: the matte is laid on it frame for frame")
  matte = entry.model_copy(deep=True)
  matte.plan = None
  matte.shot = newShot(timeline)
  matte.takes = [take.model_copy(update={"source": source})]
  matte.opacity, matte.blend, matte.transition, matte.sound, matte.masks = Fraction(0), None, None, None, []
  matte.colour, matte.look, matte.reframes = neutralColour(), neutralLook(), []
  putOn(trackAbove(timeline, track, entry.start, entry.end - 1, None), matte)
  return setMask(timeline, shot, number, newMask("matte", combine, inverted, None, None, None, None, None, None, None,
    matte.shot, channel))


def trackAbove(timeline, track, first, last, trackName):
  """The track a patch of a shot of a track goes on for the timeline's frames first to last: the one named, which
  lies above; else the track just above where that has the frames free; else a new track put there."""
  place = timeline.tracks.index(track)
  if trackName is not None:
    target = timeline.track(trackName)
    if timeline.tracks.index(target) <= place:
      raise ProjectError(f"a patch lies above the shot it patches; track {trackName} is not above track {track.name}")
    return target
  above = timeline.tracks[place + 1] if place + 1 < len(timeline.tracks) else None
  if above is not None and all(other.end <= first or other.start > last for other in above.entries):
    return above
  taken = {other.name.lower() for other in timeline.tracks}
  name = next(name for name in (f"patch{number}" for number in range(1, len(taken) + 2)) if name.lower() not in taken)
  timeline.tracks.insert(place + 1, newTrack(name))
  return timeline.tracks[place + 1]


def patchShot(timeline, shot, mask, takenFrom, heldFrame, trackName, firstFrame=None, lastFrame=None, centreAtEnd=None,
    mirrored=False, replaces=()):
  """Lays a patch over a part of a shot, to paint something out of it: a new shot over the same frames, or over
  those from firstFrame to lastFrame of the timeline, a copy of the shot with its takes, speed, transform and
  opacity, that shows only inside the mask given, which stays in the frame. What the patch shows there is the
  shot's own picture from another place (takenFrom, the point of the frame whose surroundings are laid on the
  mask's centre), from another moment (heldFrame, the frame of the timeline whose picture the patch holds), or
  both. With centreAtEnd the mask's centre goes evenly from where it is on the patch's first frame to there on
  its last, for a mark that drifts. Mirrored, a second patch taken from the point opposite takenFrom across the
  centre is laid over the first at half its opacity, so that what fills the place is the mean of the two sides. A
  patch goes on the track named, or on the track just above the one below it where that has the frames free, or
  on a new track put there. replaces: patches of this shot that this one is laid in place of, removed first: a
  patch tried again with another shape. Returns the timeline; the patch takes the next shot number and a
  mirrored one the number after it."""
  track, entry = timeline.located(shot)
  if timeline.isSoundTrack(track):
    raise ProjectError(f"shot {shot} lies on the sound track {track.name}: it shows nothing to patch")
  for replaced in replaces:
    onTrack, former = timeline.located(replaced)
    if replaced == shot or not former.masks or timeline.tracks.index(onTrack) <= timeline.tracks.index(track) or not (
        entry.start <= former.start and former.end <= entry.end) or [take.source for take in former.takes] != [
        take.source for take in entry.takes]:
      raise ProjectError(f"replaces names patches of shot {shot}: masked shots of its source on its frames, on tracks "
        f"above its own; shot {replaced} is not one")
    removeShot(timeline, replaced, False, "track")
  first, last = entry.start if firstFrame is None else firstFrame, entry.end - 1 if lastFrame is None else lastFrame
  if not entry.start <= first <= last < entry.end:
    raise ProjectError(f"a patch lies on frames of its shot, which are {entry.start} to {entry.end - 1}, got {first} "
      f"to {last}")
  if takenFrom is None and heldFrame is None:
    raise ProjectError("a patch shows the shot's picture from another place (takenFrom), another moment (heldFrame) "
      "or both: give at least one")
  if mask.shape not in ("rectangle", "ellipse") or mask.space != "frame" or keyframes.isKeyed(mask.centreX) or (
      keyframes.isKeyed(mask.centreY)):
    raise ProjectError("a patch shows inside a rectangle or an ellipse that stays in the frame, its centre given as "
      "one point")
  if mirrored and takenFrom is None:
    raise ProjectError("a mirrored patch is taken from two sides of its centre: give takenFrom")
  for name, pair in (("takenFrom", takenFrom), ("centreAtEnd", centreAtEnd)):
    if pair is not None and len(pair) != 2:
      raise ProjectError(f"{name} is the two numbers x and y of a point of the frame, got {len(pair)}")
  if centreAtEnd is not None and last == first:
    raise ProjectError("centreAtEnd is where the centre is on the last frame of a patch of two frames or more")
  if heldFrame is not None:
    if abs(heldFrame - entry.start) > keyframes.mostFrames:
      raise ProjectError(f"heldFrame is a frame of the timeline, within {keyframes.mostFrames} frames of the shot's "
        f"first, got {heldFrame}")
    if any(take.synced for take in entry.takes) or entry.inBetweens != "none":
      raise ProjectError(f"shot {shot} has a synced take or generated pictures between its frames; a patch holds a "
        "frame of a shot that has neither")
  centre = (mask.centreX, mask.centreY)
  below = track
  for side in (1, -1) if mirrored else (1,):
    patch = entry.model_copy(deep=True)
    patch.plan = None
    # A patch is a piece of the picture: the shot's sound stays the shot's alone.
    patch.shot, patch.transition, patch.sound = newShot(timeline), None, None
    if first > entry.start:
      moveHead(timeline, patch, first - entry.start)
    if heldFrame is not None:
      covered = shotTime.offsets(entry.speed, heldFrame - entry.start, heldFrame - entry.start + 1, timeline.frameRate)[0]
      for take, original in zip(patch.takes, entry.takes):
        take.sourceIn = original.sourceIn + covered
      patch.speed = Fraction(0)
    patch.start, patch.length, patch.masks = first, last + 1 - first, [mask.model_copy(deep=True)]
    scaled = lambda value, change: ([keyframe.model_copy(update={"value": change(keyframe.value)}) for keyframe in value]
      if keyframes.isKeyed(value) else change(value))
    if takenFrom is not None:
      for name, to, source in zip(("positionX", "positionY"), centre, takenFrom):
        patch.setValue(name, scaled(patch.value(name), lambda level: level + side * (to - source)))
    if side == -1:
      patch.opacity = scaled(patch.opacity, lambda level: level / 2)
    if centreAtEnd is not None:
      for name, end in zip(("centreX", "centreY"), centreAtEnd):
        patch.masks[0].setValue(name, [Keyframe(frame=frame, value=value, interpolation="linear", bezier=None)
          for frame, value in ((0, mask.value(name)), (patch.length - 1, end))])
    below = trackAbove(timeline, below, first, last, trackName if side == 1 else None)
    putOn(below, patch)
  return timeline


def setColour(timeline, shot, trackName, numbers, curves, table, reset, wheels=None, smooth=None, grade=None):
  """Sets colour settings of a shot or of a track: numbers is {name: number} for those of colourValues that are to be
  that number on every frame; wheels {lift, gamma or gain: its red, green and blue}; curves is {name: points} for those of the
  master, red, green and blue curves that are to be replaced (a curve of None becomes the straight line again);
  smooth whether the curves go smoothly through their points; table is the .cube file's ColourTable, or False to take
  the table off, or None to leave it; grade the name of a grade of the project, or False for none. With reset,
  everything not given goes back to what changes nothing."""
  owned, _ = owner(timeline, shot, trackName)
  colour = neutralColour() if reset else owned.colour
  for name, number in numbers.items():
    setattr(colour, name, number)
  if wheels:
    held = neutralWheels() if colour.wheels is None else colour.wheels.model_copy(deep=True)
    for wheel, levels in wheels.items():
      if wheel not in wheelRanges or len(levels) != len(wheelChannels):
        raise ProjectError(f"the wheels are {list(wheelRanges)}, each a number or one for red, green and blue, got {wheel!r:.40} "
          f"with {len(levels)} numbers")
      setattr(held, wheel, Channels(**dict(zip(wheelChannels, levels))))
    colour.wheels = None if held == neutralWheels() else held
  if grade is not None:
    colour.grade = grade or None
  if curves or smooth is not None:
    if colour.curves is None and not curves:
      raise ProjectError("smooth says how curves go through their points, and there are no curves yet")
    held = {name: straightCurve if colour.curves is None else getattr(colour.curves, name) for name in curveNames}
    for name, points in curves.items():
      if name not in curveNames:
        raise ProjectError(f"the curves are {list(curveNames)}, got {name!r}")
      held[name] = straightCurve if points is None else [list(point) for point in points]
    colour.curves = None if all(points == straightCurve for points in held.values()) else Curves(**held,
      smooth=smooth if smooth is not None else colour.curves is not None and colour.curves.smooth)
  if table is not None:
    colour.lut = table or None
  owned.colour = colour
  return timeline


def setColourRange(timeline, shot, trackName, number, bounds, change, off):
  """Sets, changes or takes off one range of colour of a shot's or a track's colour settings: number counts them from 1,
  None for a new one; bounds is {hue, hueWidth, saturations, brightnesses, softness: value} of what is stated, change
  {exposure, warmth, tint, hue, saturation: number}. A new range takes what is not stated from usualRange."""
  owned, what = owner(timeline, shot, trackName)
  ranges = [own.model_copy(deep=True) for own in owned.colour.ranges]
  if number is not None and not 1 <= number <= len(ranges):
    raise ProjectError(f"{what} has {len(ranges)} ranges of colour, numbered from 1, got {number}")
  if off:
    if number is None or bounds or change:
      raise ProjectError("off takes the range numbered off, and goes with nothing else")
    del ranges[number - 1]
  else:
    held = ranges[number - 1] if number is not None else None
    fields = {**(usualRange if held is None else {name: getattr(held, name) for name in usualRange}), **bounds}
    numbers = {name: Fraction(neutral) if held is None else getattr(held.change, name)
      for name, (neutral, _, _) in changeRanges.items()}
    made = ColourRange(**fields, change=Change(**{**numbers, **change}))
    ranges = [*ranges, made] if held is None else [*ranges[:number - 1], made, *ranges[number:]]
  owned.colour = owned.colour.model_copy(update={"ranges": ranges})
  return timeline


# A range of colour as it is before anything is stated: every hue, any but grey, any brightness, soft.
usualRange = {"hue": Fraction(0), "hueWidth": Fraction(360), "saturations": [Fraction(0), Fraction(1)],
  "brightnesses": [Fraction(0), Fraction(1)], "softness": Fraction(1, 10)}


lookFields = {"blur": ("amount",), "sharpen": ("amount",), "glow": ("amount", "threshold", "radius", "blend"),
  "grain": ("amount", "size", "seed"), "vignette": ("amount", "radius", "softness"),
  "chromaKey": ("colour", "tolerance", "softness", "despill"), "lumaKey": ("colour", "tolerance", "softness"),
  **{name: ("amount",) for name in cleanRanges}}
# What setLook calls a part's number, where it is not the part's own name for it.
lookAmounts = {"glow": "strength", "grain": "amount", "vignette": "amount"}
lookModels = {"glow": Glow, "grain": Grain, "vignette": Vignette}


def setLook(timeline, shot, trackName, kind, given, off):
  """Sets one look of a shot or of a track. kind is blur, sharpen, glow, grain, vignette, chromaKey, lumaKey or one
  of what cleans a clip (deblock, denoise, deband, lines, deflicker; a new denoise needs its amount, which follows
  from a measure of the clip);
  given holds, by the names lookFields lists for it, what is stated, and everything else stays as the look has it
  or, for a look that was not there, is what makes it look like itself on this timeline (shotLooks.usual). off
  takes the look off; the kind none takes every look off."""
  owned, what = owner(timeline, shot, trackName)
  look = owned.look
  if kind == "none":
    if given or off:
      raise ProjectError("the look none takes every look off and goes with nothing else")
    owned.look = neutralLook()
    return timeline
  if kind not in lookFields:
    raise ProjectError(f"a look is one of {[*lookFields, 'none']}, got {kind!r}")
  unknown = [name for name in given if name not in lookFields[kind]]
  if unknown:
    raise ProjectError(f"the look {kind} takes {list(lookFields[kind])}, got {unknown}")
  if off and given:
    raise ProjectError(f"off takes the look {kind} off and goes with no numbers, got {sorted(given)}")
  if kind == "denoise" and not off and "amount" not in given and (look.clean is None or not look.clean.denoise):
    raise ProjectError("a new denoise needs its amount, the noise's standard deviation in levels; for a shot that shows a "
      "clip setLook measures it from the clip when it is left out, and analyseSource gives it")
  usual = shotLooks.usual(kind, timeline, given.get("colour"))

  def part(model, held, fields):
    if held is None:
      return model(**{**usual, **fields})
    changed = held.model_copy(deep=True)
    for name, value in fields.items():
      setattr(changed, name, value)
    return changed
  def requireHeld(held):
    if off and not held:
      raise ProjectError(f"{'shot ' + str(shot) if shot is not None else 'track ' + trackName} has no {kind} to take off")
  if kind in ("blur", "sharpen"):
    held = getattr(look, kind)
    requireHeld(any(keyframes.levelsOf(held)))
    setattr(look, kind, Fraction(0) if off else given["amount"] if "amount" in given
      else held if any(keyframes.levelsOf(held)) else usual["amount"])
  elif kind in cleanRanges:
    held = {name: Fraction(0) if look.clean is None else getattr(look.clean, name) for name in cleanRanges}
    requireHeld(held[kind])
    held[kind] = Fraction(0) if off else given["amount"] if "amount" in given else held[kind] or usual["amount"]
    look.clean = Clean(**held) if any(held.values()) else None
  elif kind in lookModels:
    fields = {(lookAmounts[kind] if name == "amount" else name): value for name, value in given.items()}
    requireHeld(getattr(look, kind) is not None)
    setattr(look, kind, None if off else part(lookModels[kind], getattr(look, kind), fields))
  else:
    held = look.key if look.key is not None and look.key.kind == usual["kind"] else None
    requireHeld(held is not None)
    look.key = None if off else part(Key, held, given)
  return timeline


def unitShake(seed, axis, knot):
  """How far a shake is out at one of its knots, from -1 to 1 in thousandths: decided by the seed, the axis (x, y
  or turn) and the knot's number alone, through SHA-256."""
  digest = hashlib.sha256(f"reelwright shake {seed} {axis} {knot}".encode("ascii")).digest()
  return Fraction(int.from_bytes(digest[:4], "big") % 2001 - 1000, 1000)


def shakeCover(timeline, amount, rotation):
  """The factor, in thousandths rounded up, by which a picture that fills the frame is scaled so that it still
  fills it when it is moved by up to amount pixels each way and turned by up to rotation degrees."""
  cosine, sine = math.cos(math.radians(float(rotation))), math.sin(math.radians(float(rotation)))
  across, down = timeline.width / 2 + float(amount), timeline.height / 2 + float(amount)
  factor = max((across * cosine + down * sine) * 2 / timeline.width, (down * cosine + across * sine) * 2 / timeline.height)
  return Fraction(math.ceil(factor * 1000), 1000)


def shakeShot(timeline, shot, amount, rotation, period, seed, firstFrame, lastFrame, cover):
  """Writes a camera shake into a shot's transform as ordinary keyframes of positionX, positionY and rotation, on
  top of what those values held. The shake has a knot every period frames from firstFrame of the shot on, and one
  on lastFrame; at a knot each of the three is out by its reach (amount pixels, rotation degrees) times unitShake
  of the seed, and between two knots it goes from one to the other by easeInOut. Where the shake starts or ends
  inside the shot it starts or ends at rest. A value that was a number gets a keyframe a knot; one that was
  keyframed gets a keyframe on every frame, each what it held there plus the shake. With cover the shot's scale
  is multiplied by shakeCover, so a picture that filled the frame still does."""
  track, entry = timeline.located(shot)
  if timeline.isSoundTrack(track) or entry.isAdjustment:
    raise ProjectError(f"shot {shot} has no picture of its own to shake: a shake is keyframes of a shot's transform")
  first, last = 0 if firstFrame is None else firstFrame, entry.length - 1 if lastFrame is None else lastFrame
  if not 0 <= first < last < entry.length:
    raise ProjectError(f"a shake runs from one frame of the shot to a later one, counted from its first; shot {shot} "
      f"has frames 0 to {entry.length - 1}, got {first} to {last}")
  if not 1 <= period <= keyframes.mostFrames or not 0 <= seed <= 2 ** 31 - 1:
    raise ProjectError(f"a shake's period is 1 frame or more and its seed a whole number from 0 to {2 ** 31 - 1}, got "
      f"{period} and {seed}")
  if not 0 <= amount <= largestOffset or not 0 <= rotation <= 45 or (amount == 0 and rotation == 0):
    raise ProjectError(f"a shake moves by amount pixels, 0 to {largestOffset}, and turns by rotation degrees, 0 to 45, "
      f"and at least one of the two is above 0; got {formatTime(amount)[:40]} and {formatTime(rotation)[:40]}")
  knots = [*range(first, last, period), last]
  rests = {frame for frame in (first, last) if 0 < frame < entry.length - 1}
  for axis, name, reach in (("x", "positionX", amount), ("y", "positionY", amount), ("turn", "rotation", rotation)):
    if reach == 0:
      continue
    unit = [Keyframe(frame=frame, value=Fraction(0) if frame in rests else unitShake(seed, axis, knot),
      interpolation="easeInOut", bezier=None) for knot, frame in enumerate(knots)]
    held = entry.value(name)
    if not keyframes.isKeyed(held):
      entry.setValue(name, [key.model_copy(update={"value": held + reach * key.value}) for key in unit])
      continue
    low, high = min(first, held[0].frame), max(last, held[-1].frame)
    entry.setValue(name, [Keyframe(frame=frame, value=keyframes.valueAt(held, frame) + (reach * keyframes.valueAt(unit, frame)
      if first <= frame <= last else 0), interpolation="linear", bezier=None) for frame in range(low, high + 1)])
  if cover:
    factor, scale = shakeCover(timeline, amount, rotation), entry.value("scale")
    entry.setValue("scale", [key.model_copy(update={"value": key.value * factor}) for key in scale]
      if keyframes.isKeyed(scale) else scale * factor)
  return timeline


def setOutput(timeline, name, shape, size, width, height, given, loudness, truePeak):
  """Makes an output of a timeline or changes one. A new output needs its frame: a shape (cutOutputs.sizeOf) with
  its shorter side, size, which is cutOutputs.usualSide where it is None; or a width and a height; or a name that
  is itself a shape. It is then as cutOutputs.usual makes it. given is {field: value} of what is stated, each in
  place of what the output held, a framing value among them becoming that number on every frame; a quality takes
  a bitrate off and a bitrate a quality. loudness is a target in LUFS, False for the timeline's own target, or
  None to leave it, and truePeak its limit, -1 where a new target states none."""
  held = next((output for output in timeline.outputs if output.name == name), None)
  frame = None
  if width is not None or height is not None:
    if width is None or height is None or shape is not None or size is not None:
      raise ProjectError("an output's frame is given by shape, with size, or by width and height together")
    frame = (width, height)
  elif shape is not None or size is not None or (held is None and name in cutOutputs.shapes):
    if shape is None and (held is not None or name not in cutOutputs.shapes):
      raise ProjectError("size is the shorter side of a shape: give shape with it")
    frame = cutOutputs.sizeOf(name if shape is None else shape, cutOutputs.usualSide if size is None else size)
  if held is None:
    if frame is None:
      raise ProjectError(f"the timeline has no output named {name!r:.120}; a new one needs its frame: shape (one of "
        f"{list(cutOutputs.shapes)} or across:down), or width and height; it has {[output.name for output in timeline.outputs]}")
    held = cutOutputs.usual(timeline, name, *frame)
    timeline.outputs.append(held)
  elif frame is not None:
    held.width, held.height = frame
  if "quality" in given and "bitrate" in given:
    raise ProjectError("an output's picture is encoded at a quality or at a bitrate, one of the two")
  for field, value in given.items():
    setattr(held, field, value)
  if "quality" in given:
    held.bitrate = None
  if "bitrate" in given:
    held.quality = None
  if loudness is False:
    if truePeak is not None:
      raise ProjectError("without a loudness target of its own an output has no true peak limit of its own")
    held.loudness = None
  elif loudness is not None or truePeak is not None:
    if loudness is None and held.loudness is None:
      raise ProjectError(f"the output {name} has no loudness target of its own yet; loudness gives one")
    held.loudness = Loudness(target=held.loudness.target if loudness is None else loudness,
      truePeak=(held.loudness.truePeak if held.loudness else Fraction(-1)) if truePeak is None else truePeak)
  return timeline


def removeOutput(timeline, name):
  """Takes an output off a timeline, and with it every shot's reframe and every title's layout for it."""
  timeline.outputs.remove(timeline.output(name))
  for track, entry in [(track, entry) for track in timeline.allTracks for entry in track.entries]:
    if not any(reframe.output == name for reframe in entry.reframes) and not any(layout.output == name for take in entry.takes
        if take.title is not None for layout in take.title.layouts):
      continue
    entry = timeline.mine(track, entry)
    entry.reframes = [reframe for reframe in entry.reframes if reframe.output != name]
    for take in entry.takes:
      if take.title is not None:
        take.title.layouts = [layout for layout in take.title.layouts if layout.output != name]
  return timeline


def setReframe(timeline, shot, name, centre, zoom, centreAtEnd=None):
  """Gives a shot a reframe for an output, or changes the one it has: centre (x, y) and zoom each become that
  number on every frame where they are given; a new reframe starts from the middle of the timeline's frame and
  the zoom 1. With centreAtEnd the centre goes evenly from centre on the shot's first frame to there on its last,
  to follow what moves through the shot. With none of them, the shot's reframe is taken off."""
  track, entry = timeline.located(shot)
  timeline.output(name)
  if timeline.isSoundTrack(track):
    raise ProjectError(f"shot {shot} lies on the sound track {track.name}: it shows nothing to reframe")
  held = entry.reframe(name)
  if centreAtEnd is not None and (centre is None or entry.length < 2):
    raise ProjectError("centreAtEnd is where the centre is on the last frame of a shot of two frames or more, and "
      "goes with centre, where it is on the first")
  if centre is None and zoom is None:
    if held is None:
      raise ProjectError(f"shot {shot} has no reframe for the output {name} to take off")
    entry.reframes.remove(held)
    return timeline
  for pair in (centre, centreAtEnd):
    if pair is not None and len(pair) != 2:
      raise ProjectError(f"a framing's centre is the two numbers x and y of a point of the timeline's frame, got "
        f"{len(pair)}")
  if held is None:
    held = Reframe(output=name, centreX=Fraction(timeline.width, 2), centreY=Fraction(timeline.height, 2), zoom=Fraction(1))
    entry.reframes.append(held)
  if centre is not None:
    held.centreX, held.centreY = centre if centreAtEnd is None else (first if first == last else [Keyframe(frame=frame,
      value=value, interpolation="linear", bezier=None) for frame, value in ((0, first), (entry.length - 1, last))]
      for first, last in zip(centre, centreAtEnd))
  if zoom is not None:
    held.zoom = zoom
  return timeline


def describedReframe(reframe):
  return {"output": reframe.output, **{name: keyframes.described(getattr(reframe, name)) for name in framingValues}}


def describedLook(look):
  """A look for a result: the parts it has, each number as itself or as its keyframes."""
  parts = {part: {**{name: keyframes.described(getattr(getattr(look, part), name)) for name in ranges},
    **{name: value for name, value in getattr(look, part).model_dump(mode="json").items() if name not in ranges}}
    for part, ranges in lookParts.items() if getattr(look, part) is not None}
  return {**{name: keyframes.described(getattr(look, name)) for name in ("blur", "sharpen") if getattr(look, name) != 0},
    **parts, **({} if look.clean is None else {"clean": {name: formatTime(getattr(look.clean, name)) for name in cleanRanges
      if getattr(look.clean, name)}})}


def fadeKeyframes(length, fadeIn, fadeOut):
  """The opacity of a shot of a length that comes in over its first fadeIn frames and goes out over its last
  fadeOut: on frame j of a fade of n frames, counted from the shot's edge, the level is (j + 1) / (n + 1), so the
  shot's first and last frame already show it; the number 1 for a shot that does neither."""
  if fadeIn < 0 or fadeOut < 0 or fadeIn + fadeOut >= length:
    raise ProjectError(f"a shot of {length} frames comes in and goes out over at most {length - 1} frames between "
      f"them, each over 0 or more, got {fadeIn} and {fadeOut}")
  levels = {}
  if fadeIn:
    levels.update({0: Fraction(1, fadeIn + 1), fadeIn: Fraction(1)})
  if fadeOut:
    levels.update({length - 1: Fraction(1, fadeOut + 1), length - 1 - fadeOut: Fraction(1)})
  if not levels:
    return Fraction(1)
  return [Keyframe(frame=frame, value=level, interpolation="linear", bezier=None) for frame, level in sorted(levels.items())]


def titleWith(timeline, text, font, given, held=None, lyricLine=None, follow=()):
  """A title from what a tool was given: its text, its font, and given, {field: value} for the fields stated,
  the name of its text style (style) among them. What is not stated stays as the title held has it, and what
  follow names goes back to the style. Without a title held, a title takes the project's own text style and leaves
  its font, its colours, its outline, its shadow and its box to it; it stands in the middle of the frame, a twelfth
  of the frame's height in size, and breaks its lines at nine tenths of the frame's width. A width of 0 is no
  width: the lines stay as they are written."""
  given = {name: None if name == "width" and value == 0 else value for name, value in given.items()}
  unknown = [name for name in follow if name not in styleFields]
  if unknown or any(name in given or (name == "font" and font is not None) for name in follow):
    raise ProjectError(f"follow names what a title leaves to its text style again, of {list(styleFields)}, and none "
      f"that the same call states; got {list(follow)[:20]}")
  if held is not None:
    changed = held.model_copy(deep=True)
    for name, value in {**given, **({} if text is None else {"text": text}), **({} if font is None else {"font": font}),
        **{name: None for name in follow}}.items():
      setattr(changed, name, value)
    return changed
  if text is None:
    raise ProjectError("a new title needs its text")
  stated = {"style": "project", "size": Fraction(timeline.height, 12), **{name: None for name in styleFields[1:]},
    "x": Fraction(timeline.width, 2), "y": Fraction(timeline.height, 2), "width": Fraction(timeline.width * 9, 10),
    "align": "centre", "verticalAlign": "middle", **given}
  return Title(text=text, font=font, lyricLine=lyricLine, layouts=[], **stated)


def titleLayouts(timeline, layouts):
  """The layouts of a title from {output: {name: number}}, each for an output the timeline has."""
  for output in layouts:
    timeline.output(output)
  return [TitleLayout(output=output, **{name: stated.get(name) for name in layoutValues})
    for output, stated in layouts.items()]


def setTitleLayout(timeline, shot, output, given):
  """Gives the title a shot shows a layout of its own for an output, or changes the one it has: given is {name:
  number} of x, y, width and scale, each in place of what the layout held. With nothing given the title's layout
  for that output is taken off, and the title follows the rule there again."""
  _, entry = timeline.located(shot)
  timeline.output(output)
  if entry.title is None:
    raise ProjectError(f"shot {shot} shows no title to lay out in the output {output}")
  title = entry.activeTake.title
  held = title.layout(output)
  if not given and held is None:
    raise ProjectError(f"shot {shot}'s title has no layout of its own for the output {output} to take off")
  title.layouts = [layout for layout in title.layouts if layout.output != output]
  if given:
    title.layouts.append(TitleLayout(output=output, **{name: given.get(name, None if held is None else getattr(held, name))
      for name in layoutValues}))
  return timeline


def placeTitle(timeline, trackName, start, length, title, fadeIn, fadeOut):
  """Puts a new shot that shows a title on free frames of a track; it comes in and goes out by its opacity."""
  placeShot(timeline, trackName, start, length, Take(name="a", title=title, sourceIn=Fraction(0)), Fraction(1), "place", "track")
  timeline.located(timeline.nextShot - 1)[1].opacity = fadeKeyframes(length, fadeIn, fadeOut)
  return timeline


def changeTitle(timeline, shot, text, font, given, fadeIn, fadeOut, follow=()):
  """Changes the title a shot shows: what is given replaces what it had, a keyframed number among it becoming the
  one number given, and what follow names is left to the title's text style again. With fadeIn or fadeOut the
  shot's opacity is written anew for both."""
  _, entry = timeline.located(shot)
  if entry.title is None:
    raise ProjectError(f"shot {shot} shows no title; setTitle with a track, a first frame and a length places one")
  entry.activeTake.title = titleWith(timeline, text, font, given, entry.title, follow=follow)
  if fadeIn is not None or fadeOut is not None:
    entry.opacity = fadeKeyframes(entry.length, fadeIn or 0, fadeOut or 0)
  return timeline


def placeLyrics(timeline, trackName, lines, titled, lead, hold, fadeIn, fadeOut, skipped):
  """Puts a title on a track for each lyric line, (number, first frame, frame after the last, text) in order, in
  place of every title an earlier call put there for a lyric line. A line shows lead frames early and hold frames
  longer, up to where the next one comes in; one that then has no frame at or after frame 0 is left out and its
  number added to skipped. A line shorter than its fades comes in and goes out over what frames it has."""
  track = timeline.track(trackName)
  if any(not 0 <= frames <= keyframes.mostFrames for frames in (lead, hold, fadeIn, fadeOut)):
    raise ProjectError(f"lead, hold, fadeIn and fadeOut are frames, 0 to {keyframes.mostFrames}, got {lead}, {hold}, "
      f"{fadeIn} and {fadeOut}"[:300])
  earlier = {entry.shot for entry in track.entries if entry.title is not None and entry.title.lyricLine is not None}
  if not lines and not earlier:
    raise ProjectError(f"track {trackName} holds no titles that placeLyrics placed for lyric lines, so there are none "
      "to take away")
  track.entries = [entry for entry in track.entries if entry.shot not in earlier]
  for entry in list(track.entries):
    if entry.transition is not None and entry.transition.fromShot in earlier:
      timeline.mine(track, entry).transition = None
  spans = [(number, max(0, first - lead), end + hold, text) for number, first, end, text in lines]
  for place, (number, first, end, text) in enumerate(spans):
    end = min(end, spans[place + 1][1]) if place + 1 < len(spans) else end
    if end <= first:
      skipped.append(number)
      continue
    length = end - first
    placeTitle(timeline, trackName, first, length, titled(text, number), min(fadeIn, (length - 1) // 2),
      min(fadeOut, (length - 1) // 2))
  return timeline


def describedTitle(title):
  """A title for a result: its text, its text style, what it states of its look itself (its font, its colours,
  each of its keyframed values as its number or its keyframes; what it leaves to the style is left out), and
  where it stands."""
  font = title.font
  return {"text": title.text, "style": title.style, **({} if font is None else {"font": {"family": font.family,
    "bold": font.bold, "italic": font.italic} if font.file is None else {"file": font.file.model_dump(mode="json")}}),
    **{name: keyframes.described(getattr(title, name)) for name in title.ownValues},
    **{name: getattr(title, name) for name in titleColours if getattr(title, name) is not None},
    "x": formatTime(title.x), "y": formatTime(title.y),
    "width": None if title.width is None else formatTime(title.width),
    "align": title.align, "verticalAlign": title.verticalAlign,
    **({"layouts": [{"output": layout.output, **{name: formatTime(getattr(layout, name)) for name in layoutValues
      if getattr(layout, name) is not None}} for layout in title.layouts]} if title.layouts else {}),
    **({} if title.lyricLine is None else {"lyricLine": title.lyricLine})}


def setSound(timeline, shot, trackName, on, gain, fadeIn, fadeOut):
  """Sets the sound of a shot, or the gain of a track. For a shot of a picture track, on turns its own source's
  sound on or off, and a gain or a fade turns it on; a shot of a sound track always has its sound. gain is the
  number of decibels it then has on every frame; what is not given stays."""
  owned, what = owner(timeline, shot, trackName)
  if shot is None:
    if on is not None or fadeIn is not None or fadeOut is not None or gain is None:
      raise ProjectError(f"{what} has a gain; its shots have the fades, and a picture shot's own sound is turned on "
        "and off shot by shot")
    owned.gain = gain
    return timeline
  if on is False:
    if timeline.isSoundTrack(timeline.located(shot)[0]):
      raise ProjectError(f"{what} lies on a sound track and is nothing but its sound; removeShot takes it away")
    if gain is not None or fadeIn is not None or fadeOut is not None:
      raise ProjectError("a sound that is turned off takes no gain and no fades")
    owned.sound = None
    return timeline
  if on is None and gain is None and fadeIn is None and fadeOut is None:
    raise ProjectError("give on, a gain or a fade")
  held = plainSound() if owned.sound is None else owned.sound
  if not owned.playsAsItIs and held.retime is None:
    held.retime = "keepPitch"
  for name, value in (("gain", gain), ("fadeIn", fadeIn), ("fadeOut", fadeOut)):
    if value is not None:
      setattr(held, name, value)
  owned.sound = held
  return timeline


def setMix(timeline, songGain, duckUnder, duckBy, duckFall, duckRise, loudness, truePeak):
  """Sets what the mix does with the song and with its own level; what is None stays. songGain: the song's gain
  on every frame. duckUnder: the tracks under whose shots the song ducks, an empty list for none; duckBy the
  decibels, duckFall and duckRise the frames, which without ducking so far are 12 decibels, a quarter of a second
  and half a second. loudness: the target in LUFS, or False for none; truePeak the limit, -1 without one so far."""
  if songGain is not None:
    timeline.songGain = songGain
  if duckUnder is not None and not duckUnder:
    if duckBy is not None or duckFall is not None or duckRise is not None:
      raise ProjectError("without tracks to duck under there is no ducking to give numbers to")
    timeline.ducking = None
  elif duckUnder is not None or duckBy is not None or duckFall is not None or duckRise is not None:
    held = timeline.ducking
    if held is None and duckUnder is None:
      raise ProjectError("the song ducks under no track yet; duckUnder names the tracks")
    quarter = int((timeline.frameRate / 4 + Fraction(1, 2)) // 1)
    timeline.ducking = Ducking(tracks=held.tracks if duckUnder is None else duckUnder,
      amount=(held.amount if held else Fraction(12)) if duckBy is None else duckBy,
      fall=(held.fall if held else quarter) if duckFall is None else duckFall,
      rise=(held.rise if held else 2 * quarter) if duckRise is None else duckRise)
  if loudness is False:
    if truePeak is not None:
      raise ProjectError("without a loudness target there is no gain for a true peak limit to hold back")
    timeline.loudness = None
  elif loudness is not None or truePeak is not None:
    held = timeline.loudness
    if held is None and loudness is None:
      raise ProjectError("the mix has no loudness target yet; loudness gives one")
    timeline.loudness = Loudness(target=held.target if loudness is None else loudness,
      truePeak=(held.truePeak if held else Fraction(-1)) if truePeak is None else truePeak)
  return timeline


def describedFilters(filters):
  return [{"kind": held.kind, **{name: keyframes.described(value) for name, value in held.numbers.items()},
    **{name: formatTime(value) for name, value in held.settings.items()}} for held in filters]


def describedSound(sound):
  return {"gain": keyframes.described(sound.gain), **{name: getattr(sound, name) for name in ("fadeIn", "fadeOut") if getattr(sound, name)},
    **{name: keyframes.described(getattr(sound, name)) for name in ("pan", "pitch") if getattr(sound, name) != 0},
    **({} if sound.retime is None else {"retime": sound.retime}), **({"filters": describedFilters(sound.filters)} if sound.filters else {})}


def describedMix(timeline):
  """What a timeline's mix does beyond adding its sounds up, for a result."""
  return {"songGain": keyframes.described(timeline.songGain),
    **{name: describedFilters(getattr(timeline, name)) for name in ("songFilters", "mixFilters") if getattr(timeline, name)},
    "ducking": None if timeline.ducking is None else timeline.ducking.model_dump(mode="json"),
    "loudness": None if timeline.loudness is None else timeline.loudness.model_dump(mode="json")}


def describedColour(colour):
  """Colour settings for a result: each number that changes something or its keyframes, the curves that are not straight, and the table's
  file."""
  curves = {} if colour.curves is None else {**{name: [[formatTime(level) for level in point] for point in
    getattr(colour.curves, name)] for name in curveNames if getattr(colour.curves, name) != straightCurve},
    "smooth": colour.curves.smooth}
  return {**({} if colour.grade is None else {"grade": colour.grade}),
    **{name: keyframes.described(colour.value(name)) for name in colourValues if colour.value(name) != colourRanges[name][0]},
    **({} if colour.wheels is None else {wheel: [keyframes.described(getattr(getattr(colour.wheels, wheel), name))
      for name in wheelChannels] for wheel in wheelRanges}),
    **({"ranges": [describedRange(own) for own in colour.ranges]} if colour.ranges else {}),
    **({"curves": curves} if curves else {}), **({} if colour.lut is None else {"lut": colour.lut.model_dump(mode="json")})}


def describedRange(own):
  return {**{name: formatTime(getattr(own, name)) for name in ("hue", "hueWidth", "softness")},
    **{name: [formatTime(level) for level in getattr(own, name)] for name in ("saturations", "brightnesses")},
    "change": {name: keyframes.described(getattr(own.change, name)) for name, (neutral, _, _) in changeRanges.items()
      if getattr(own.change, name) != neutral}}


def isNeutral(colour):
  return colour == neutralColour()


def describedTrack(track, isSound=False):
  return {"name": track.name, **({} if isSound else {"opacity": keyframes.described(track.opacity), "blend": track.blend}),
    **({} if track.light is None else {"light": track.light}),
    **({} if isNeutral(track.colour) else {"colour": describedColour(track.colour)}),
    **({} if track.look == neutralLook() else {"look": describedLook(track.look)}),
    **{name: keyframes.described(getattr(track, name)) for name in ("gain", "pan") if getattr(track, name) != 0},
    **({"filters": describedFilters(track.filters)} if track.filters else {})}


def nested(take):
  """What a description of a take says more when it shows a timeline or a colour, or is an adjustment."""
  if take.isFill:
    return {"colour": take.fill}
  return {"adjustment": True} if take.isAdjustment else {} if take.timeline is None else {"timeline": take.timeline}


def described(track, entry):
  take = entry.activeTake
  return {"track": track.name, "start": entry.start, "length": entry.length, "inBetweens": entry.inBetweens,
    "active": entry.active, "source": take.source, **nested(take), "takes": [{"name": other.name, "source": other.source,
    **nested(other), "synced": other.synced, "sourceIn": None if other.sourceIn is None else formatTime(other.sourceIn),
    "rejected": other.rejected, "note": other.note} for other in entry.takes], "blend": entry.blend,
    **({} if entry.light is None else {"light": entry.light}),
    "transition": None if entry.transition is None else entry.transition.model_dump(mode="json"),
    **{name: keyframes.described(entry.value(name)) for name in shotValues},
    **({"masks": [describedMask(mask) for mask in entry.masks]} if entry.masks else {}),
    **({} if isNeutral(entry.colour) else {"colour": describedColour(entry.colour)}),
    **({} if entry.look == neutralLook() else {"look": describedLook(entry.look)}),
    **({"title": describedTitle(take.title)} if take.isTitle else {}),
    **({} if entry.sound is None else {"sound": describedSound(entry.sound)}),
    **({"reframes": [describedReframe(reframe) for reframe in entry.reframes]} if entry.reframes else {}),
    **({} if entry.stabilize is None else {"stabilize": entry.stabilize.model_dump(mode="json")})}


def describedMask(mask):
  """A mask for a result: what it is, and each of its keyframed values as its number or its keyframes."""
  return {"shape": mask.shape, "combine": mask.combine, "inverted": mask.inverted,
    **({"matteShot": mask.matteShot, "matteChannel": mask.matteChannel} if mask.shape == "matte" else {"space": mask.space}),
    **({"curved": mask.curved} if mask.shape == "outline" else {}),
    **{name: keyframes.described(mask.value(name)) for name in mask.valueNames}}


def touchedShots(change):
  """The shots, as they are after an edit, whose pictures or sound it may have changed: those it added or changed, those a
  transition shows beside them, and, where a synced take moved against the song, every shot with one."""
  touched = {shot: change.latter[shot][1] for shot in (*change.added, *change.changed)}
  beside = {entry.transition.fromShot for entry in touched.values() if entry.transition is not None} - touched.keys()
  touched.update({entry.shot: entry for entry in entriesOf(change.after, beside)})
  isSynced = lambda entry: any([take.synced for take in entry.takes])
  if change.before.songStart != change.after.songStart:
    touched.update({entry.shot: entry for entry in change.after.allEntries if isSynced(entry)})
  else:
    touched.update({shot: change.latter[shot][1] for shot in change.moved if isSynced(change.latter[shot][1])})
  return list(touched.values())


def settingsBetween(before, after):
  """What differs between two states of a timeline beside its shots, {name: {before, after}}."""
  return {name: {"before": was, "after": now} for name, was, now in (
    ("tracks", [describedTrack(track) for track in before.tracks], [describedTrack(track) for track in after.tracks]),
    ("soundTracks", [describedTrack(track, True) for track in before.soundTracks],
      [describedTrack(track, True) for track in after.soundTracks]),
    ("songStart", before.songStart, after.songStart), ("mix", describedMix(before), describedMix(after)),
    ("outputs", [cutOutputs.described(output) for output in before.outputs],
      [cutOutputs.described(output) for output in after.outputs])) if was != now}


def changesOf(change):
  """What an edit did, by shot number: shots added, removed, moved along, and changed with only the fields that differ; and
  the tracks, the mix, the outputs and the song's start when the edit changed them."""
  earlier = {shot: described(*change.former[shot]) for shot in (*change.changed, *change.removed)}
  later = {shot: described(*change.latter[shot]) for shot in (*change.changed, *change.added)}
  changed = []
  for shot in change.changed:
    was, now = earlier[shot], later[shot]
    changed.append({"shot": shot, **{field: {"before": was.get(field), "after": now.get(field)}
      for field in dict.fromkeys([*was, *now]) if was.get(field) != now.get(field)}})
  return {"added": [{"shot": shot, **later[shot]} for shot in change.added],
    "removed": [{"shot": shot, **earlier[shot]} for shot in change.removed], "changed": changed, "moved": movedOf(change),
    **settingsBetween(change.before, change.after)}


def movedOf(change):
  """The shots an edit only moved along: by how many frames, and which, in runs of the timeline's order."""
  found = {}
  for shot in change.moved:
    track, entry = change.latter[shot]
    found.setdefault((track.name, entry.start - change.former[shot][1].start), []).append(shot)
  return [{"track": track, "by": by, "count": len(shots), "firstShot": shots[0], "lastShot": shots[-1]}
    for (track, by), shots in found.items()]


def newTake(name, source, sourceIn, synced, timeline=None, fill=None, drawing=None):
  return Take(name=name, source=source, timeline=timeline, fill=fill, drawing=drawing, synced=synced, sourceIn=sourceIn)
