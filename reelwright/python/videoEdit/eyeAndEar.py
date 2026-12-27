"""Whether what is seen and what is heard belong together: the moments of the picture against the moments of the sound, the
cuts against beats, bars, words and what starts, how much moves against how loud it is, mouths against the voice; and the
score, a picture of a whole cut on one axis of time.

A meeting is counted against chance: in dense music something starts near every frame, and a cut set blindly would meet
it as well. What is told is always how often it would have come about by itself."""
import dataclasses
import math

import cv2
import numpy

from videoEdit import earMeasures, eyeCuts, eyeThings
from videoEdit.drawing import Pen, faint, headed, ink, kept, quiet, series, stacked, turned
from videoEdit.earMeasures import stepsASecond
from videoEdit.earPictures import Axis, soundLanes
from videoEdit.evidence import Finding, act, clock, fact, taste, toLookAt
from videoEdit.eyeFindings import smooth
from videoEdit.perceivedMedia import draftWidth, grey

# A picture and a sound within this many seconds are taken as one: broadcasters allow a sound 60 ms after its picture
# and 40 before, and a frame at 24 a second is 42 ms.
togetherWithin = 0.06
ways = {"together": f"moments of the picture held against onsets of the sound within {togetherWithin} s, and against what chance would give",
  "mouths": "change inside the mouths a detector found against the level of the separated voice; tried on a drawn mouth"}


@dataclasses.dataclass
class Meeting:
  """How often moments of one kind fall on moments of another: how many, the share that does, and the share that would
  by chance; away holds each one's distance to the nearest, in seconds, positive where it comes after."""
  name: str
  count: int
  share: float
  chance: float
  away: numpy.ndarray


def nearest(times, marks):
  """Each time's distance from the nearest mark, positive where the time comes after it."""
  marks = numpy.sort(numpy.asarray(marks, float))
  places = numpy.clip(numpy.searchsorted(marks, times), 1, max(1, len(marks) - 1))
  if len(marks) == 1:
    return numpy.asarray(times) - marks[0]
  before, after = marks[places - 1], marks[places]
  return numpy.where(numpy.abs(times - before) <= numpy.abs(after - times), times - before, times - after)


def meeting(name, times, marks, start, stop, frame):
  """The Meeting of times with marks over a stretch; frame is a frame's length, half of which a time is unsure by."""
  marks = [mark for mark in marks if start - 1 <= mark <= stop + 1]
  if not len(times) or not marks:
    return None
  within = togetherWithin + frame / 2
  away = nearest(numpy.asarray(times, float), marks)
  # Of all the places a time could have been set, the share that lies near a mark.
  everywhere = numpy.arange(start, stop, 0.01)
  return Meeting(name, len(times), float((numpy.abs(away) <= within).mean()), float((numpy.abs(nearest(everywhere, marks)) <= within).mean()), away)


def isBeyondChance(meets):
  """Whether as many meet as would by chance at most once in twenty times (a binomial tail)."""
  hits = round(meets.share * meets.count)
  chance = min(0.999, max(1e-6, meets.chance))
  tail = sum(math.comb(meets.count, many) * chance ** many * (1 - chance) ** (meets.count - many) for many in range(hits, meets.count + 1))
  return tail < 0.05


def soundMoments(ear):
  """{name: seconds} of the moments of a sound a picture may meet: strong onsets, beats and bars, line and word starts,
  the voice coming in, and where it breaks open."""
  music, heard = ear.music(), ear.heard
  strength = heard.onset.sum(1)
  places = earMeasures.onsetsIn(strength, 0.3, 0.08)
  found = {"strong onsets": places / stepsASecond}
  end = len(heard) / stepsASecond
  if music.counts:
    period = 60 / music.counts[0]["beatsPerMinute"]
    found[f"beats at {music.counts[0]['beatsPerMinute']:g}"] = numpy.arange(music.counts[0]["phase"] % period, end, period)
    if music.bars:
      found["bar starts"] = numpy.arange(music.bars[0]["first"] % (period * music.bars[0]["beatsPerBar"]), end, period * music.bars[0]["beatsPerBar"])
  lines = ear.lines()
  if lines:
    found["starts of sung or spoken lines"] = numpy.array([line[0] for line in lines])
  return {name: times for name, times in found.items() if len(times)}


def togetherOf(seen, ear):
  """Everything that is measured of picture and sound together over the stretch that was seen."""
  subject, rate = seen.subject, seen.rate
  first, end = seen.measures.first, seen.measures.end
  start, stop = float(subject.timeOf(first)), float(subject.endOf(end - 1))
  at = lambda frame: float(subject.timeOf(frame))
  events = eyeCuts.eventsOf(seen.measures, seen.shots, rate, seen.texts or (), [change for change in seen.sudden if change["strength"] >= 6])
  cuts = [at(frame) for frame, what, _ in events if what == "cut"]
  moments = soundMoments(ear)
  cutsMeet = [found for name, marks in moments.items() if (found := meeting(name, cuts, marks, start, stop, 1 / rate))]
  others = [(at(frame), what, strength) for frame, what, strength in events if what not in ("cut", "text comes in") and strength >= 0.3]
  moves = meeting("strong onsets", [time for time, _, _ in others], moments["strong onsets"], start, stop, 1 / rate) if len(others) >= 4 and "strong onsets" in moments else None
  activity = eyeCuts.activityOf(seen.measures, seen.shots) * rate
  steps = numpy.arange(start + 0.5, stop - 0.5, 0.25)
  level = numpy.interp(steps, start + numpy.arange(len(activity)) / rate, smooth(activity, rate / 3))
  loud = numpy.interp(steps, numpy.arange(len(ear.heard)) / stepsASecond, numpy.maximum(ear.heard.momentary, -50))
  likeness = float(numpy.corrcoef(level, loud)[0, 1]) if len(steps) >= 12 and level.std() > 1e-3 and loud.std() > 1e-3 else None
  return {"events": events, "cuts": cuts, "cutsMeet": cutsMeet, "moves": moves, "movesAt": others, "energy": likeness, "mouths": mouthsOf(seen, ear), "start": start, "stop": stop}


def mouthsOf(seen, ear):
  """Per shot that shows a face large enough with its mouth, how the mouth moves with the voice: {"shot", "likeness" of
  the two at the best of a few delays, "delay" in seconds, positive where the mouth is late, "voice" and "mouth": the
  share of the shot with a voice and with a moving mouth}."""
  if seen.things is None or ear.parts is None:
    return []
  voice, found, subject = ear.part("voice"), [], seen.subject
  size = subject.scaled(draftWidth)
  for number, shot in enumerate(seen.shots, 1):
    boxes = {}
    for frame, things in seen.things.items():
      if shot.clearFirst <= frame < shot.clearEnd:
        faces = [one for one in things if one.name == "human face" and one.height > 18]
        for mouth in (one for one in things if one.name == "mouth"):
          if any(face.box[0] <= mouth.middle[0] <= face.box[2] and face.box[1] <= mouth.middle[1] <= face.box[3] for face in faces):
            boxes[frame] = mouth.box
    if len(boxes) < 2 or shot.clearEnd - shot.clearFirst < seen.rate:
      continue
    frames, held = sorted(boxes), []
    corners = numpy.array([boxes[frame] for frame in frames])
    for frame, pixels in subject.pixels(shot.clearFirst, shot.clearEnd, size):
      box = [float(numpy.interp(frame, frames, corners[:, side])) for side in range(4)]
      left, right = int(box[0] * size[0] / 100), max(int(box[0] * size[0] / 100) + 8, int(box[2] * size[0] / 100))
      top, bottom = int(box[1] * size[1] / 100), max(int(box[1] * size[1] / 100) + 8, int(box[3] * size[1] / 100))
      held.append(cv2.resize(grey(pixels[top:bottom, left:right]), (24, 16), interpolation=cv2.INTER_AREA).astype(numpy.float32))
    held = numpy.array(held)
    # How the mouth looks against how it usually looks: open against shut, whatever way it is drawn.
    away = numpy.abs(held - numpy.median(held, 0)).mean((1, 2))
    dark = held.mean((1, 2))
    start = float(subject.timeOf(shot.clearFirst))
    times = start + numpy.arange(len(held)) / seen.rate
    sung = lambda delay: numpy.interp(times - delay, numpy.arange(len(voice)) / stepsASecond, numpy.maximum(smooth(voice.level, 3), -50))
    if sung(0).std() < 1.5 or away.std() < 0.4:
      likeness, delay = None, None
    else:
      # A best delay at the end of those tried is no best: the two have nothing to do with each other.
      tried = [(max(abs(float(numpy.corrcoef(series_, sung(late))[0, 1])) for series_ in (dark, away)), late) for late in numpy.arange(-0.4, 0.41, 0.04)]
      likeness, delay = max(tried)
      if abs(delay) > 0.37:
        likeness, delay = min(likeness, 0.3), 0.0
    sounds = numpy.interp(times, numpy.arange(len(voice)) / stepsASecond, voice.momentary) > -42
    found.append({"shot": number, "first": shot.clearFirst, "end": shot.clearEnd, "likeness": likeness, "delay": None if delay is None else round(float(delay), 2),
      "voice": float(sounds.mean()), "mouth": float((numpy.abs(numpy.diff(dark)) > 1.5).mean())})
  return found


def togetherLines(told):
  """[(text, importance)] of how picture and sound meet."""
  lines = []
  for meets in told["cutsMeet"]:
    if meets.count >= 2:
      late = float(numpy.median(meets.away[numpy.abs(meets.away) <= 0.25])) if (numpy.abs(meets.away) <= 0.25).any() else 0.0
      lines.append((f"{round(meets.share * meets.count)} of {meets.count} cuts fall on {meets.name} (within {togetherWithin * 1000:.0f} ms); set blindly, {meets.chance * meets.count:.1f} would"
        + ("" if isBeyondChance(meets) else ": no more than chance") + (f"; those near one come {abs(late) * 1000:.0f} ms {'after' if late > 0 else 'before'} it" if abs(late) > 0.025 else ""),
        6.0 if isBeyondChance(meets) else 4.5))
  if told["moves"] is not None:
    meets = told["moves"]
    lines.append((f"{round(meets.share * meets.count)} of {meets.count} moments at which movement comes to a head, stops or something changes fall on a strong onset; by chance "
      f"{meets.chance * meets.count:.1f} would" + ("" if isBeyondChance(meets) else ": no more than chance"), 5.0))
  if told["energy"] is not None:
    size = told["energy"]
    lines.append((f"how much moves goes {'up and down with' if size > 0.5 else 'somewhat with' if size > 0.25 else 'against' if size < -0.4 else 'its own way beside'} how loud it is "
      f"(correlation {size:+.2f})", 4.5))
  for one in told["mouths"]:
    if one["likeness"] is None:
      text = f"in shot {one['shot']} a mouth is seen; " + ("the voice is heard and the mouth hardly moves" if one["voice"] > 0.4 and one["mouth"] < 0.1 else "too little changes to hold it against the voice")
    else:
      text = f"in shot {one['shot']} a mouth is seen while the voice is there {100 * one['voice']:.0f}% of the time: " + (f"it moves with the voice (likeness {one['likeness']:.2f}, "
        f"{abs(one['delay']) * 1000:.0f} ms {'late' if one['delay'] > 0 else 'early'})" if one["likeness"] > 0.55 else f"it does not move with it (likeness {one['likeness']:.2f}); a singer it is not")
    lines.append((text, 3.6))
  return lines


def togetherFindings(seen, ear, told):
  """What of picture and sound together is worth pointing at."""
  found, subject = [], seen.subject
  onsets = soundMoments(ear).get("strong onsets", numpy.zeros(0))
  frameOf = lambda time: subject.frameAt(min(max(time, 0), float(subject.duration)))
  silentHits = [(time, what, strength) for time, what, strength in told["movesAt"] if strength >= 0.55 and (not len(onsets) or abs(nearest(numpy.array([time]), onsets)[0]) > 0.2)]
  for time, what, strength in sorted(silentHits, key=lambda one: -one[2])[:4]:
    frame = frameOf(time)
    found.append(Finding(found="silentEvent", text=f"at {clock(time)} {what} and nothing starts in the sound within 0.2 s", weight=14 + 14 * strength, method="together", sureness="measured; "
      "whether it wants a sound is taste", isA=act, kind=taste, first=frame, end=frame + 1, shownBy=(frame,)))
  music = ear.music()
  marks = numpy.array(sorted([*told["cuts"], *(time for time, _, _ in told["movesAt"])]))
  for kind, begin, stop, size in music.swells:
    if kind == "breaks open" and size >= 8 and told["start"] <= begin < told["stop"] and (not len(marks) or abs(nearest(numpy.array([begin + 0.25]), marks)[0]) > 0.5):
      frame = frameOf(begin)
      found.append(Finding(found="unseenHit", text=f"the sound breaks open by {size:.0f} dB at {clock(begin)}, and nothing happens in the picture within half a second", weight=30, method="together",
        sureness="measured; whether it wants a picture is taste", isA=act, kind=taste, first=frame, end=frame + 1, shownBy=(frame,)))
  for one in told["mouths"]:
    if one["likeness"] is not None and one["likeness"] > 0.6 and abs(one["delay"]) > 0.12:
      found.append(Finding(found="lipsApart", text=f"the mouth in shot {one['shot']} moves with the voice, {abs(one['delay']) * 1000:.0f} ms {'after' if one['delay'] > 0 else 'before'} it", weight=60,
        method="mouths", sureness=f"likeness {one['likeness']:.2f}", isA=act, kind=toLookAt, first=one["first"], end=one["end"]))
  return found


def scorePicture(seen, ear, told, name):
  """A whole cut on one axis of time: its shots with a picture each, movement, light, people and text above; what sounds
  below."""
  subject = seen.subject
  pen = Pen(subject.tools)
  start, stop = float(subject.timeOf(seen.measures.first)), float(subject.endOf(seen.measures.end - 1))
  axis = Axis(pen, start, stop)
  at = lambda frame: float(subject.timeOf(frame)) if frame < subject.count else float(subject.duration)
  tall = 84
  strip = axis.lane(tall)
  frames = {(shot.first + shot.end) // 2: shot for shot in seen.shots}
  wide = max(16, 2 * round(tall * subject.size[0] / subject.size[1] / 2))
  pictures = subject.pictures(sorted(frames), (wide, tall))
  for frame, shot in frames.items():
    left, right = max(0, axis.x(at(shot.first))), min(axis.width, axis.x(at(shot.end)))
    room = min(right - left - 2, wide)
    if room > 4:
      cut = (wide - room) // 2
      strip[:, left + 1:left + 1 + room] = turned(pictures[frame])[:, cut:cut + room]
  lanes = [axis.times(), axis.labelled(strip, "shots", "middle frame", "of each")]
  lanes.append(axis.labelled(axis.spans([(at(shot.first), at(shot.end), str(number), series[(number - 1) % 2]) for number, shot in enumerate(seen.shots, 1)]), "shot"))
  rate = seen.rate
  activity = smooth(eyeCuts.activityOf(seen.measures, seen.shots) * rate, 2)
  shifted = lambda values: numpy.concatenate([numpy.full(int(round(start * rate)), values[0]), values])
  lanes.append(axis.labelled(axis.filled(shifted(activity), rate, 0, max(6.0, float(numpy.quantile(activity, 0.99))), series[1], 46), "movement", f"0 to {max(6.0, float(numpy.quantile(activity, 0.99))):.0f}%/s"))
  lanes.append(axis.labelled(axis.filled(shifted(seen.measures["lightness"]), rate, 0, 100, series[3], 36), "light", "0 to 100"))
  if seen.things is not None:
    people = {name: axis.lane(16) for name in ("person", "human face")}
    looked = sorted(seen.things)
    for place, frame in enumerate(looked):
      left = axis.x(at(frame if place == 0 else (looked[place - 1] + frame) // 2))
      right = axis.x(at(frame if place == len(looked) - 1 else (looked[place + 1] + frame) // 2))
      for name_, picture in people.items():
        many = sum(one.name == name_ for one in seen.things[frame])
        if many:
          cv2.rectangle(picture, (left, 15 - min(4, many) * 3 - 2), (max(left + 1, right), 14), series[0] if name_ == "person" else series[1], -1)
    lanes += [axis.labelled(people["person"], "people"), axis.labelled(people["human face"], "faces")]
  if seen.texts:
    lanes.append(axis.labelled(axis.staggered([(at(run.first), at(run.end), run.text, series[2]) for run in seen.texts]), "text"))
  picture = axis.lane(18)
  for frame, what, strength in told["events"]:
    colour = {"cut": ink, "flash": series[3], "sudden change": series[4]}.get(what, series[1])
    cv2.line(picture, (axis.x(at(frame)), 16 - int(4 + 11 * strength)), (axis.x(at(frame)), 16), colour, 2)
  lanes.append(axis.labelled(picture, "events"))
  sheet = stacked([*lanes, *soundLanes(axis, ear, withSpectrum=False), axis.times()], 3)
  notes = ["above the picture, below the sound; events: white cuts, orange movement at its head or stopping, pink sudden changes, yellow flashes"]
  return {"file": kept(subject.context, subject, name, headed(pen, sheet, f"the score of {subject.name}", notes)), "shows": "the whole on one axis of time, picture above and sound below"}
