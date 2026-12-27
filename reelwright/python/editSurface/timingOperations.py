"""Operations on when what is shown: placing, trimming, moving, speed, transitions and takes."""
from fractions import Fraction
from typing import Literal

import pydantic
from pydantic import ConfigDict

from editSurface.registry import Exact, Ripple, operation
from videoEdit import cutJoins, keyframes, timelineEdits as edits
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import tried
from videoEdit.timelineModel import entriesOf


def frameNear(cut, songTime):
  """The frame that starts nearest a time of the song, the later of two equally near."""
  place = songTime * cut.frameRate + Fraction(1, 2)
  return cut.songStart + place.numerator // place.denominator


def startFrame(cut, start, atSongTime):
  if (start is None) == (atSongTime is None):
    raise ProjectError("give exactly one of start and atSongTime")
  return start if atSongTime is None else frameNear(cut, atSongTime)


def takeFrom(name, source, sourceIn, synced, nestedTimeline, adjustment=False, colour=None):
  if adjustment or colour is not None:
    if source is not None or nestedTimeline is not None or sourceIn is not None or synced or (adjustment and colour):
      raise ProjectError("an adjustment has no picture of its own and a colour none but itself: each goes without "
        "source, nestedTimeline, sourceIn and synced, and without the other")
    return edits.newTake(name, None, Fraction(0), False, None, colour)
  if source is None and nestedTimeline is None:
    raise ProjectError("a shot shows a logged source (source), another timeline (nestedTimeline) or a colour (colour), or "
      "is an adjustment: give one")
  return edits.newTake(name, source, None if synced else Fraction(0) if sourceIn is None else sourceIn, synced, nestedTimeline)


def wholeLength(edit, track, source, sourceIn, speed):
  """The frames of a shot given no length: as many as its source has from sourceIn to its end."""
  cut, entry = edit.cut, edit.project.source(source)
  if cut.isSoundTrack(cut.track(track)):
    if entry.measured.audio is None:
      raise ProjectError(f"{source} has no sound to fill a shot of a sound track with")
    frames = int((edit.project.soundStart(source) + entry.measured.audio.duration - sourceIn) * cut.frameRate // 1)
  else:
    if entry.kind != "video" or speed <= 0:
      raise ProjectError(f"{source} is a {entry.kind} played at the speed {formatTime(speed)}: only a clip that plays "
        "forwards has an end to run to, so this shot needs its length in frames")
    frames = -int(-(entry.duration - sourceIn) * cut.frameRate / speed // 1)
  if frames < 1:
    raise ProjectError(f"nothing of {source} lies from {formatTime(sourceIn)} on; it runs for {formatTime(entry.duration)}")
  return frames


@operation("timing", "add insert overwrite put clip cut in assemble nest solid colour adjustment layer still image")
def placeShot(edit, track: str, source: str | None = None, start: int | None = None, length: int | None = None, sourceIn: Exact | None = None,
    sourceOut: Exact | None = None, speed: Exact | None = None, atSongTime: Exact | None = None, untilSongTime: Exact | None = None,
    mode: Literal["place", "overwrite", "insert"] = "place", ripple: Ripple = "track", synced: bool = False, nestedTimeline: str | None = None,
    adjustment: bool = False, colour: str | None = None, take: str = "a"):
  """Puts a new shot on a track; returns its number as shot. It starts on the frame start, or on the frame nearest
  atSongTime. length: frames; or untilSongTime, the time of the song it ends at; left out for a clip or a sound, the shot
  runs to its source's end. It shows source, a logged clip or still (on a sound track a logged clip's or file's sound), from
  sourceIn seconds on, 0 when left out; or in place of source: nestedTimeline, another timeline shown as a clip, without its
  sound; colour, #RRGGBB, the whole frame of it; or adjustment: true, no picture of its own: its colour, looks, masks and
  opacity work on the frame the layers below it made. synced: true: the source follows the song by its measured offset, in
  place of sourceIn. speed: source seconds per timeline second (0 holds, below 0 runs backwards), or sourceOut, the source
  time it stops short of, which sets the speed that fits.
  mode place needs free frames; overwrite has what is there give way (shots across an edge are trimmed); insert moves
  everything from start on later, on this track or with ripple all on every one."""
  cut = edit.cut
  first, own = startFrame(cut, start, atSongTime), adjustment or colour is not None
  if untilSongTime is not None:
    if length is not None:
      raise ProjectError("a shot's end is given by length or by untilSongTime, not both")
    length = frameNear(cut, untilSongTime) - first
    if length < 1:
      raise ProjectError(f"the frame that starts nearest {formatTime(untilSongTime)} of the song is frame {first + length}, and "
        f"the shot starts on frame {first}")
  elif length is None:
    if sourceOut is not None or synced or source is None:
      raise ProjectError("length may be left out for a logged clip or sound alone, which then runs to its source's end")
    length = wholeLength(edit, track, source, sourceIn or Fraction(0), speed or Fraction(1))
  if sourceOut is not None:
    if speed is not None or synced or own:
      raise ProjectError("sourceOut stands in for speed; a synced take plays at speed 1")
    speed = edits.fittedSpeed(cut, length, sourceIn or Fraction(0), sourceOut)
  shot = cut.nextShot
  edits.placeShot(edit.cut, track, first, length, takeFrom(take, source, sourceIn, synced, nestedTimeline, adjustment, colour),
    Fraction(1) if speed is None else speed, mode, ripple)
  return {"shot": shot}


class Clip(pydantic.BaseModel):
  """One of placeShots' shots: what it shows, and how long, in frames, beats or bars of the song, or up to a time of the song."""
  model_config = ConfigDict(extra="forbid", strict=True)
  source: str
  sourceIn: Exact = Fraction(0)
  length: int | None = None
  beats: int | None = None
  bars: int | None = None
  untilSongTime: Exact | None = None
  speed: Exact = Fraction(1)


def framesOnTheBeat(edit, cut, first, clip):
  """The frame a number of beats or bars after a shot's first frame, counted from the beat or bar nearest that."""
  song = edit.project.song()
  if song is None or song.beatMap is None:
    raise ProjectError("beats and bars are the song's: it has no beat map yet (song with beatsPerBar tracks one)")
  marks = [frameNear(cut, time) for time in (song.beatMap.beats if clip.beats is not None else song.beatMap.downbeats)]
  nearest = min(range(len(marks)), key=lambda place: abs(marks[place] - first))
  count = clip.beats if clip.beats is not None else clip.bars
  if count < 1 or nearest + count >= len(marks):
    raise ProjectError(f"the song has {len(marks) - 1 - nearest} more {'beats' if clip.beats is not None else 'bars'} after frame {first}, and {count} are asked for")
  return marks[nearest + count]


@operation("timing", "assemble sequence rough cut string out montage several clips in a row on the beat")
def placeShots(edit, track: str, shots: list[Clip], start: int | None = None, atSongTime: Exact | None = None):
  """Lays several clips in a row on a track, each starting where the one before ends: from the frame start, from the frame nearest
  atSongTime, or, with neither, after the last shot of the track. Each is {source, sourceIn, speed} and how long: length in
  frames; beats or bars, so many of the song's from where it starts, so that every cut falls on one; or untilSongTime. A clip given
  none runs to its end. The frames must be free. Returns the shots' numbers as shots, and the frame after the last as end."""
  held = edit.cut.track(track)
  place = startFrame(edit.cut, start, atSongTime) if start is not None or atSongTime is not None else held.entries[-1].end if held.entries else 0
  made = []
  for clip in shots:
    given = [name for name in ("length", "beats", "bars", "untilSongTime") if getattr(clip, name) is not None]
    if len(given) > 1:
      raise ProjectError(f"how long the shot of {clip.source} is, is said once, got {given}")
    if clip.beats is not None or clip.bars is not None:
      length = framesOnTheBeat(edit, edit.held, place, clip) - place
    elif clip.untilSongTime is not None:
      length = frameNear(edit.held, clip.untilSongTime) - place
    else:
      length = clip.length if clip.length is not None else wholeLength(edit, track, clip.source, clip.sourceIn, clip.speed)
    made.append(edit.cut.nextShot)
    edits.placeShot(edit.cut, track, place, length, edits.newTake("a", clip.source, clip.sourceIn, False), clip.speed, "place", "track")
    place += length
  return {"shots": made, "end": place}


@operation("timing", "sync cuts to music beat snap downbeat rhythm")
def cutOnBeats(edit, track: str, to: Literal["beat", "bar"] = "beat", within: int = 6, firstFrame: int | None = None, lastFrame: int | None = None, keep: list[int] | None = None):
  """Moves the cuts of a track onto the song's beats, or bars: every cut between two shots that touch, up to within frames away from
  one, is rolled there, so that nothing else moves. keep: shots whose first frame stays. A cut that cannot move (a clip has no more
  frames there, a transition has no room) is left and told. The beats are as sure as the song's beat map."""
  song = edit.project.song()
  if song is None or song.beatMap is None:
    raise ProjectError("the song has no beat map yet (song with beatsPerBar tracks one)")
  cut = edit.held
  marks = [frameNear(cut, time) for time in (song.beatMap.beats if to == "beat" else song.beatMap.downbeats)]
  moved, left = [], []
  for earlier, later in zip(cut.track(track).entries, cut.track(track).entries[1:]):
    if earlier.end != later.start or later.shot in (keep or []) or (firstFrame is not None and later.start < firstFrame) or (lastFrame is not None and later.start > lastFrame):
      continue
    by = min(marks, key=lambda mark: abs(mark - later.start)) - later.start
    if by == 0 or abs(by) > within:
      left += [] if by == 0 else [{"shot": later.shot, "frame": later.start, "why": f"the nearest {to} is {by:+d} frames away"}]
      continue
    try:
      edit.settle()
      change = tried(edit.held, lambda opened: edits.trimShot(opened, later.shot, "start", by, "roll", "track"))
      broken = edit.project.brokenTakes(change.after, [change.latter[shot][1] for shot in change.changed])
      if broken:
        raise ProjectError(next(iter(broken.values())))
      edits.trimShot(edit.cut, later.shot, "start", by, "roll", "track")
      moved.append([later.shot, by])
    except ProjectError as error:
      left.append({"shot": later.shot, "frame": later.start, "why": str(error)})
  return {"moved": moved, **({"left": left} if left else {}), "beatMapConfirmed": song.beatMap.confirmed}


@operation("timing", "cut shorten lengthen extend roll ripple edge")
def trimShot(edit, shot: int, edge: Literal["start", "end"], frames: int, mode: Literal["trim", "ripple", "roll"] = "trim", ripple: Ripple = "track"):
  """Moves one edge of a shot by frames, later when positive. mode trim: nothing else moves, so lengthening needs free frames;
  ripple: everything after the shot moves with it, and its first frame stays; roll: the shot touching that edge gives or takes
  the frames, so only the cut moves. Every frame the shot keeps shows what it showed."""
  edits.trimShot(edit.cut, shot, edge, frames, mode, ripple)


@operation("timing", "other part of the clip offset source in point")
def slipShot(edit, shot: int, by: Exact, take: str | None = None):
  """Shows another stretch of the source on the same frames: moves a take's sourceIn by seconds of the source, earlier when
  below 0. take: the active one when left out. A synced take follows the song and cannot slip."""
  edits.slipShot(edit.cut, shot, take, by)


@operation("timing", "move between neighbours")
def slideShot(edit, shot: int, frames: int):
  """Moves a shot between its neighbours without changing what it shows: a shot that touches it gives or takes the frames, and
  where there is a gap the gap does."""
  edits.slideShot(edit.cut, shot, frames)


@operation("timing", "drag to another track")
def moveShot(edit, shot: int, start: int | None = None, atSongTime: Exact | None = None, track: str | None = None):
  """Moves a shot to another first frame (start, or the frame nearest atSongTime) and, where given, to another track. The
  frames it lands on must be free."""
  edits.moveShot(edit.cut, shot, startFrame(edit.cut, start, atSongTime), track)


@operation("timing", "razor blade cut in two divide")
def splitShot(edit, shot: int, frame: int):
  """Cuts a shot in two at a frame of the timeline. The earlier half keeps the number; the later one, which starts on that
  frame, is returned as newShot. Every frame shows what it showed."""
  cut = edit.cut
  edits.splitShot(cut, shot, frame)
  return {"newShot": cut.nextShot - 1}


@operation("timing", "delete lift extract close gap")
def removeShot(edit, shot: int | list[int], closeGap: bool = False, ripple: Ripple = "track"):
  """Removes a shot, or several. closeGap: what follows moves up by its length, on its track or with ripple all on every one;
  otherwise its frames stay empty. A transition at either end goes with it."""
  for one in [shot] if isinstance(shot, int) else shot:
    edits.removeShot(edit.cut, one, closeGap, ripple)


@operation("timing", "ripple push later earlier all following")
def shiftShotsAfter(edit, frame: int, frames: int, track: str | None = None):
  """Moves every shot that starts at or after a frame by frames, later when positive, on one track or on all. A move that would
  run into an earlier shot is refused."""
  edits.shiftAfter(edit.cut, frame, frames, track)


@operation("timing", "fit make space constraint shorten several fixed point")
def makeRoom(edit, track: str, at: int, frames: int, until: int, keep: list[int] | None = None, leastLength: int = 12, mostPerShot: int | None = None):
  """Opens frames free frames at a cut (at, a frame a shot starts on) without moving anything from the frame until on: the
  shots between are shortened at their ends, each in the measure of what it has to spare, and move up. keep: shots that keep
  their length; leastLength: no shot gets shorter than that; mostPerShot: no shot gives more. Returns how much each gave as
  gave. Where the room is not there it is refused with how much there is and what would give more."""
  cut = edit.cut
  held = cut.track(track)
  between = [entry for entry in held.entries if at <= entry.start < until]
  if not between or between[0].start != at or between[-1].end > until:
    raise ProjectError(f"a shot starts on frame {at} of {track} and none lies across frame {until}: the shots there are "
      f"{[[entry.shot, entry.start, entry.end - 1] for entry in between]}")
  spare = until - between[-1].end + sum(later.start - earlier.end for earlier, later in zip(between, between[1:]))
  reach = lambda entry: max(0, min(entry.length - leastLength, entry.length if mostPerShot is None else mostPerShot))
  givers = {entry.shot: reach(entry) for entry in between if entry.shot not in (keep or [])}
  wanted = max(0, frames - spare)
  if sum(givers.values()) < wanted:
    kept = {entry.shot: reach(entry) for entry in between if entry.shot not in givers and reach(entry)}
    raise ProjectError(f"{frames} frames are wanted and {spare + sum(givers.values())} can be had: {spare} free and "
      f"{givers} from the shots" + (f"; the shots kept could give {kept}" if kept else "") + f"; a leastLength under {leastLength} or a later "
      "until gives more")
  given, left, room = {}, wanted, sum(givers.values())
  for shot, able in givers.items():
    given[shot] = min(able, -(-able * left // room)) if room else 0
    left, room = left - given[shot], room - able
  place = at + frames
  for shot in [entry.shot for entry in between]:
    entry = edit.cut.located(shot)[1]
    entry.length -= given.get(shot, 0)
    entry.start, place = place, place + entry.length
  return {"gave": {shot: gave for shot, gave in given.items() if gave}}


@operation("timing", "slow motion fast retime time remap pace")
def setShotSpeed(edit, shot: int, speed: Exact | None = None, sourceOut: Exact | None = None, replace: bool = False):
  """Plays a shot's source at one speed on the same frames, from what it shows on its first. speed: source seconds per timeline
  second, 0 to hold the picture, below 0 for backwards; or sourceOut, the source time it stops short of. A speed that
  changes is keyframes of the value speed (setKeyframes). replace: keyframes the speed has may go."""
  if keyframes.isKeyed(edit.cut.located(shot)[1].speed):
    edit.losing(replace, f"the speed ramp of shot {shot}")
  edits.setShotSpeed(edit.cut, shot, speed, sourceOut)


@operation("timing", "backwards rewind")
def reverseShot(edit, shot: int):
  """Plays a shot's frames in the opposite order on the same frames of the timeline. For a shot at one speed, without a synced
  take."""
  edits.reverseShot(edit.cut, shot)


@operation("timing", "hold still pause")
def freezeFrame(edit, shot: int, frame: int, frames: int, ripple: Ripple = "track"):
  """Holds what a shot shows on a frame of the timeline for frames frames before it goes on: the shot is split there, all that
  follows moves later, and a new silent shot, returned as freezeShot, holds the picture; laterHalf is the rest."""
  cut = edit.cut
  number, isSplit = cut.nextShot, frame > cut.located(shot)[1].start
  edits.freezeFrame(cut, shot, frame, frames, ripple)
  return {"freezeShot": number, "laterHalf": number + 1 if isSplit else shot}


@operation("timing", "interpolate optical flow smooth slow motion frame blending")
def setInBetweens(edit, shot: int, kind: Literal["none", "blend", "motion"]):
  """What a shot shows where a frame's time falls between two source frames: none (the source frame on screen then, so frames
  repeat), blend (the two mixed) or motion (a picture made by following what moves). Pictures made between are no source
  frames, and motion can tear where things cross: look at them (pictures: shotTime). motion costs 0.65 to 1.4 s a frame at
  1920 by 1080. Needs a speed that does not turn round."""
  edits.setInBetweens(edit.cut, shot, kind)


@operation("timing", "dissolve crossfade fade wipe dip to black white")
def setTransition(edit, shot: int, kind: Literal["cut", "crossfade", "dipToBlack", "dipToWhite", "wipeRight", "wipeLeft", "wipeDown", "wipeUp", "lumaWipe"],
    frames: int | None = None, place: Literal["centred", "endsAtCut", "startsAtCut"] | None = None,
    easing: Literal["linear", "easeIn", "easeOut", "easeInOut"] | None = None, softness: Exact | None = None, pattern: str | None = None,
    outgoingHandle: Literal["source", "hold"] | None = None, incomingHandle: Literal["source", "hold"] | None = None):
  """Sets how a shot comes in from the shot that ends where it starts, in place of what it had; cut takes the transition off
  and goes with nothing else. frames: how long, about the cut (place centred) or on one side of it. Each shot is shown beyond
  its own frames by its source going on (source, which the clip must hold) or by its edge frame held (hold). softness, for
  wipes, 0 to 1; pattern, for lumaWipe, a logged grey still, dark first. Between two shots of a sound track a crossfade is
  of equal power. The transition goes where its cut goes; an edit that parts its shots is refused."""
  if kind == "cut":
    if any(given is not None for given in (frames, place, easing, softness, pattern, outgoingHandle, incomingHandle)):
      raise ProjectError("cut takes a shot's transition off and goes with nothing else")
    edits.removeTransition(edit.cut, shot)
    return
  if frames is None:
    raise ProjectError(f"a {kind} lasts a number of frames: give frames")
  edits.setTransition(edit.cut, shot, kind, frames, place or "centred", easing or "linear", softness, pattern, outgoingHandle, incomingHandle)


@operation("timing", "doubled frame hitch pinned generated clips join smooth")
def mendJoin(edit, shot: int, drop: int | None = None, length: Literal["hold", "ripple"] = "hold", ease: int = 0,
    inBetweens: Literal["motion", "blend", "none"] = "motion"):
  """Mends the cut at a shot's start where one clip was made to begin on the picture the other ends on, so that it plays twice
  and the motion hitches (checkTimeline: doubledJoins). The doubled frames are found by comparing pictures and dropped, or
  drop of them. length hold keeps the cut's length, ripple makes it shorter. ease: over how many frames either side the speed
  is eased (12 is a good first try), as keyframes of both shots' speed; the frames that then fall between two of a clip's
  are made by inBetweens. pictures: join shows it; keep: false with that picture tries it."""
  _, earlier, later = cutJoins.cutBetween(edit.cut, shot)
  numbers = (earlier.shot, later.shot)
  counts = []

  def mended(cut):
    after, count = cutJoins.joined(edit.project, cut, shot, drop, length, ease, inBetweens)
    counts[:] = [count]
    return after
  edit.project.editTimeline(edit.timeline, mended)
  return {"droppedFrames": counts[0], "shots": list(numbers)}


@operation("timing", "alternate version audition")
def addTake(edit, shot: int, take: str, source: str | None = None, sourceIn: Exact | None = None, synced: bool = False, nestedTimeline: str | None = None):
  """Adds an alternate to a shot without showing it: another source, or timeline, for the same frames at the shot's speed. One
  that cannot fill the frames is refused."""
  edits.addTake(edit.cut, shot, takeFrom(take, source, sourceIn, synced, nestedTimeline))


@operation("timing", "switch alternate choose")
def setActiveTake(edit, shot: int, take: str):
  """Makes another of a shot's takes the one that shows; nothing else moves."""
  edits.setActiveTake(edit.cut, shot, take)


@operation("timing", "reject verdict note")
def markTake(edit, shot: int, take: str, rejected: bool, note: str):
  """Records a verdict on a take, with the reason. A rejected take stays on the shot and cannot be the active one."""
  edits.markTake(edit.cut, shot, take, rejected, note)


@operation("timing", "delete alternate")
def removeTake(edit, shot: int, take: str):
  """Takes an alternate off a shot; the active one cannot go."""
  edits.removeTake(edit.cut, shot, take)


@operation("timing", "offset music start")
def setSongStart(edit, frame: int):
  """Sets the frame of the timeline on which the song's time 0 plays, below 0 for a cut that starts inside the song. Shots stay on
  their frames; synced takes then show another stretch of their sources."""
  cut = edit.cut
  synced = [entry.shot for entry in cut.allEntries if any(take.synced for take in entry.takes)]
  if synced and frame != cut.songStart:
    edit.warn(f"synced shots now show other frames of their sources: {synced[:20]}")
  edits.setSongStart(cut, frame)
