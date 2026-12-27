"""The sound of a cut: the mix of the song, the shots of the sound tracks, and the own sound of picture shots that
have it on.

The clock. The mix runs at the song's sample rate (48000 where a project has no song) in two channels, and its
samples are counted from the song's first: a frame f of the timeline starts on sample floor((f - songStart) *
rate / frameRate), a whole sample, rounded down. A stretch of the cut from frame a up to frame b is the samples
from a's to b's, so a stretch rendered alone carries the samples the whole cut carries there.

Where a sound starts. Sample n of the song plays on sample n of the mix. A shot's sound plays its source from the
source time on the shot's first frame, as its picture does: with q the sample of the source's sound at that time,
rounded down, the mix's sample s(start) + k plays the source's sample q + k, for every k from the shot's first
frame's sample up to its end's. So a sound starts on the very sample its shot's first frame starts on. Sound of
another rate than the mix's is first brought to it whole by ffmpeg's resampler, and q counts its samples then;
sound of one channel is laid on both sides at its level, sound of two is taken as it is, and sound of more is
refused. Of a clip whose sound stream starts later or ends earlier than its picture there is silence where the
stream, by what was logged of it, has nothing, and the frames that hold none of it are told with the shot; a stream
that decodes to fewer samples than it was logged with is refused, whatever track its shot lies on.

At another speed, or at another pitch. A shot that does not play at speed 1 sounds as its sound's retime says: with its pitch
going along, read at the place in the source its picture shows, evenly between two frames' places; or at its own pitch, in
grains laid over one another (soundFilters.py). Where it slows to a stand its sound goes out.

What is done to it. A shot's filters work on its sound before its level, a track's on the sum of its shots before the track's
gain, the song's before the song's gain, the mix's on the sum of all. A filter has a memory, so it is given a whole sound,
the shot's, the track's or the cut's, from its first sample on, and the stretch asked for is cut out of what comes back.

Its level. Every sound is multiplied, sample by sample, by
  10 ^ (gain / 20) of the shot and of its track, the gains in decibels, each a value keyframed at any time: a frame's value holds
    on the sample that frame starts on, and between two keyframes it goes as they say;
  its pan: a sound of one channel goes from left to right at the same power, one of two has the side it leaves taken down;
  its fade in, which rises evenly from 0 on the shot's first sample to 1 on the first sample of the frame fadeIn
    frames later, and its fade out, which falls evenly to 0 at the shot's end from 1 fadeOut frames before it;
  and, where the shot comes in or goes out by a transition, the transition's share: with x going evenly from 0 on
    the transition's first sample to 1 at its end, and p the transition's easing of x, the incoming sound is
    multiplied by sqrt(p) and the outgoing one by sqrt(1 - p), so that the two powers add up to one (an equal-power
    crossfade, which holds the loudness of two unlike sounds). Each sound goes on beyond its own frames over the
    transition where its handle is its source going on, and is not there where its picture's edge frame is held.

Ducking. What is ducked, the song or tracks, goes down by the ducking's amount, in decibels, under every shot with sound on the
tracks it ducks under, or, by level, wherever those tracks together are heard over the threshold, pauses shorter than the
fall and the rise left out. It falls there evenly, in decibels, over the fall frames before, and rises evenly over the rise
frames after; where several such places are near, the deepest counts.

The sounds are added up in double precision; nothing limits the sum but a limiter among the mix's filters. Where the timeline
has a loudness target, the whole cut's mix is measured by ffmpeg's ebur128 (integrated loudness, and true peak) and brought to
the target by one gain; where that lifts a true peak above the limit, a limiter takes down those peaks alone, and the gain is
raised until the measured loudness is the target. The samples are decoded and resampled by ffmpeg, worked on and added here,
and encoded by ffmpeg."""
import dataclasses
import hashlib
import json
import math
import os
import re
import tempfile
import threading

import numpy

from videoEdit import keyframes, shotTime, soundFilters
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, ownRender
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import logAgain, requireAsLogged
from videoEdit.timelineModel import soundNumbers

# What goes into the key of every encoded sound: the rule by which a mix is put together.
mixRule = 2
rateWithoutASong = 48000
channels = 2


def soundEncoding(kilobits):
  """The arguments that encode a mix: AAC, ffmpeg's own encoder, at a bitrate in kilobits a second."""
  return ("-c:a", "aac", "-b:a", f"{kilobits}k")

# A sound brought to another rate may come out this many samples short of its length, the resampler's own rounding;
# what is missing is silence.
resampledShortfall = 64
measuredLoudness = re.compile(r"\bI:\s+(-?[0-9.]+|-?inf|nan) LUFS")
measuredPeak = re.compile(r"\bPeak:\s+(-?[0-9.]+|-?inf|nan) dBFS")
# ebur128 gives a sound too quiet or too short to measure this loudness.
unmeasurable = -70.0
# How near the measured loudness has to come to the target, and how often the gain is raised for it.
loudnessTolerance, mostRaises = 0.1, 8
# Under this speed a retimed sound goes out: it stands still at 0.
standingSpeed = 0.05


class WorkedSounds:
  """What filters made of whole sounds, kept in memory by what decided them, the longest unused going first."""

  def __init__(self, mostBytes):
    self.mostBytes, self.held, self.guard = mostBytes, {}, threading.Lock()

  def of(self, described, make):
    key = hashlib.sha256(json.dumps([mixRule, described], sort_keys=True).encode("utf-8")).digest()
    with self.guard:
      found = self.held.pop(key, None)
      if found is not None:
        self.held[key] = found
        return found
    found = make()
    with self.guard:
      self.held[key] = found
      while sum(held[0].nbytes for held in self.held.values()) > self.mostBytes and len(self.held) > 1:
        self.held.pop(next(iter(self.held)))
    return found


worked = WorkedSounds(1 << 30)


def stated(model):
  return model.model_dump(mode="json", exclude_defaults=True)


def filtered(samples, rate, filters, levelsOf, noiseIn=None):
  """(a whole sound with filters done to it in order, what each did). levelsOf(value) gives a keyframed value on every sample;
  noiseIn(filter) the samples a noise is learnt from, the sound itself where it is None."""
  told = []
  for held in filters:
    level = {name: numpy.broadcast_to(numpy.asarray(levelsOf(held.value(name)), dtype=numpy.float64), (len(samples),)).copy()
      for name in soundNumbers[held.kind]}
    did, kind, gain = {}, held.kind, None
    if kind in ("highPass", "lowPass"):
      samples = soundFilters.equalized(samples, rate, kind, level["frequency"], slope=int(held.setting("slope")))
    elif kind in ("bell", "lowShelf", "highShelf"):
      samples = soundFilters.equalized(samples, rate, kind, level["frequency"], level["gain"], level["resonance"])
    elif kind == "notch":
      for harmonic in range(1, int(held.setting("harmonics")) + 1):
        samples = soundFilters.equalized(samples, rate, kind, level["frequency"] * harmonic, None, level["resonance"] * harmonic)
    elif kind == "gate":
      samples, gain = soundFilters.gateOver(samples, rate, *(level[name] for name in ("threshold", "floor", "attack", "hold", "release")))
    elif kind == "expander":
      samples, gain = soundFilters.expanded(samples, rate, *(level[name] for name in ("threshold", "ratio", "floor", "attack", "release")))
    elif kind == "compressor":
      samples, gain = soundFilters.compressed(samples, rate, *(level[name] for name in ("threshold", "ratio", "attack", "release", "knee", "makeup")))
    elif kind == "limiter":
      samples, gain = soundFilters.limited(samples, rate, level["ceiling"], level["release"])
    elif kind == "deEsser":
      samples, gain = soundFilters.deEssed(samples, rate, level["frequency"], level["threshold"], level["most"])
    elif kind == "denoise":
      samples = soundFilters.denoised(samples, soundFilters.noiseOf(samples if noiseIn is None else noiseIn(held)), level["amount"])
    elif kind == "declick":
      samples, did["clicks"] = soundFilters.withoutClicks(samples, float(held.setting("sensitivity")))
    elif kind == "declip":
      cutOffAt = held.setting("level")
      samples, did["peaksDrawnAnew"] = soundFilters.withoutClipping(samples, None if cutOffAt is None else 10 ** (float(cutOffAt) / 20))
    elif kind == "drive":
      samples = soundFilters.driven(samples, level["amount"])
    elif kind == "width":
      middle, side = samples.mean(axis=1), (samples[:, 0] - samples[:, 1]) / 2 * level["amount"]
      samples = numpy.stack([middle + side, middle - side], axis=1)
    else:
      samples = soundFilters.echoed(samples, rate, level["delay"], level["feedback"], 10 ** (level["wet"] / 20), level["frequency"])
    if gain is not None and len(gain):
      did.update(mostTakenDown=round(float(-gain.min()), 1), shareOfTheTime=round(float((gain < -0.5).mean()), 3))
    told.append({"filter": kind, **did})
  return samples, told


def decibels(level):
  """A level of amplitude in decibels, None for none at all."""
  return None if level <= 0 else round(20 * math.log10(level), 2)


def requireMixable(audio, name):
  if audio.channels not in (1, 2):
    raise ProjectError(f"the sound of {name} has {audio.channels} channels ({audio.channelLayout}); the mix takes "
      "sound of one channel, which it lays on both sides, or of two")


@dataclasses.dataclass(frozen=True)
class Voice:
  """One shot's sound within a stretch of the mix: its track and entry, what its row in the mix's picture is
  called, the samples of the mix it lies on, its level on each of those (a number where it does not change), its
  peak there, why it is silent, if it is, and the frames, as [first, last] of each run, for which its source holds
  no sound: a clip's sound stream may start after its picture or end before it."""
  track: object
  entry: object
  row: str
  first: int
  end: int
  level: object
  peak: float
  silent: str | None
  framesWithoutSound: list
  did: list


@dataclasses.dataclass(frozen=True)
class Mixed:
  """A stretch of the mix: frames first to end - 1 of the timeline, the sample its first frame starts on, the sum
  as [sample, channel] in double precision before any loudness gain, the song's samples and its level on each (None
  without a song), the sound of each row as it enters the mix, the level of each
  row beyond its shots' own, each shot's Voice, and what the filters of each row, the song and
  the mix did."""
  first: int
  end: int
  start: int
  rate: int
  total: object
  song: object
  songLevel: object
  rows: dict
  levels: dict
  voices: list
  did: dict

  def frameOf(self, mix, samples):
    """Per frame of the stretch, whether any of the flagged samples lies in it."""
    bounds = [mix.sample(frame) - self.start for frame in range(self.first, self.end)]
    return numpy.add.reduceat(samples.astype(numpy.int64), bounds) > 0 if len(samples) else numpy.zeros(0, dtype=bool)


class Mix:
  """The mix of one timeline as one tool call sees it."""

  def __init__(self, context, timeline):
    self.context, self.timeline, self.tools = context, timeline, context.tools
    self.song = context.song()
    self.rate = rateWithoutASong if self.song is None else self.song.measured.audio.sampleRate

  def sample(self, frame):
    return self.timeline.mixSample(frame, self.rate)

  def frameAt(self, sample):
    """The frame of the timeline a sample of the mix lies in."""
    frame = self.timeline.songStart + int(sample * self.timeline.frameRate // self.rate)
    return frame + 1 if self.sample(frame + 1) <= sample else frame

  @property
  def sounding(self):
    """(track, shot) of every shot with sound: those of the sound tracks, and those of the picture tracks whose own
    sound is on."""
    return [(track, entry) for track in self.timeline.allTracks for entry in track.entries if entry.sound is not None]

  @property
  def hasSound(self):
    return self.song is not None or bool(self.sounding)

  def rowOf(self, track):
    return track.name if self.timeline.isSoundTrack(track) else f"{track.name} (own sound)"

  def span(self, entry):
    """(first frame, frame after the last) on which a shot's sound plays: its own, and those a transition plays of
    it beyond them where its handle is its source going on."""
    before, after, heldBefore, heldAfter = self.timeline.reach(entry)
    return entry.start - (0 if heldBefore else before), entry.end + (0 if heldAfter else after)

  def neighbours(self, track, entry):
    """(the transition a shot comes in by, the transition it goes out by with the shot it goes out to), None where
    it comes in or goes out by a cut."""
    place = next(place for place, other in enumerate(track.entries) if other is entry)
    following = track.entries[place + 1] if place + 1 < len(track.entries) else None
    out = following if following is not None and following.transition is not None else None
    return entry.transition, out

  def sourceOf(self, entry):
    """(library entry, its measured sound or None, the source time on the shot's first frame, how long after the
    source's time 0 its sound starts) of the sound a shot plays."""
    take = entry.activeTake
    source = self.context.source(take.source)
    audio = source.measured.audio
    if audio is not None:
      requireMixable(audio, take.source)
    start = self.context.requireFits(self.timeline, entry, take)
    return source, audio, start, None if audio is None else self.context.soundStart(take.source)

  def sourceSample(self, entry):
    """The sample of a shot's source's sound, at the mix's rate, that plays on the sample its first frame starts
    on."""
    _, _, start, soundStart = self.sourceOf(entry)
    place = (start - soundStart) * self.rate
    return place.numerator // place.denominator

  def curve(self, value, origin, first, end):
    """A keyframed value on the mix's samples first to end - 1, its keyframes counted from the frame origin; one number where it
    stays the same."""
    if not keyframes.isDriven(value) and len(set(keyframes.levelsOf(value))) == 1:
      return float(keyframes.levelsOf(value)[0])
    return keyframes.levelsAt(value, numpy.arange(first, end, dtype=numpy.float64) * float(self.timeline.frameRate / self.rate)
      + self.timeline.songStart - origin)

  def ramp(self, first, end, low, high):
    """Per sample first to end - 1, how far it lies from sample low to sample high, held from 0 to 1; a step where
    the two are one sample."""
    samples = numpy.arange(first, end, dtype=numpy.float64)
    if high == low:
      return (samples >= low).astype(numpy.float64)
    return numpy.clip((samples - low) / (high - low), 0, 1)

  def levelOf(self, track, entry, first, end):
    """A shot's level on each of the mix's samples first to end - 1, which lie in its span, with its track's where the track has
    no filters to come between: a number where it is the same on all of them."""
    sound, timeline = entry.sound, self.timeline
    gain = self.curve(sound.gain, entry.start, first, end)
    if not track.filters:
      gain = gain + self.curve(track.gain, 0, first, end)
    level = 10 ** (gain / 20)
    if sound.fadeIn:
      level = level * self.ramp(first, end, self.sample(entry.start), self.sample(entry.start + sound.fadeIn))
    if sound.fadeOut:
      level = level * (1 - self.ramp(first, end, self.sample(entry.end - sound.fadeOut), self.sample(entry.end)))
    into, out = self.neighbours(track, entry)
    for transition, cut, incoming in ((into, entry.start, True), (out.transition if out else None, entry.end, False)):
      if transition is None:
        continue
      low, high = self.sample(cut - transition.before), self.sample(cut + transition.after)
      share = keyframes.easings[transition.easing](self.ramp(first, end, low, high))
      inside = (numpy.arange(first, end) >= low) & (numpy.arange(first, end) < high)
      # Outside the transition the incoming shot is all there after it, and the outgoing one before it.
      level = level * numpy.where(inside, numpy.sqrt(share if incoming else 1 - share), 1.0)
    return level

  def songLevel(self, first, end, spans):
    """The song's level on each of the mix's samples first to end - 1: its gain, less how far it ducks."""
    return 10 ** ((self.curve(self.timeline.songGain, 0, first, end) - self.ducked("song", first, end, spans)) / 20)

  def ducked(self, name, first, end, spans):
    """By how many decibels the song or a track is ducked on samples first to end - 1, spans being what ducks it."""
    ducking, duck = self.timeline.ducking, 0.0
    if ducking is None or name not in ducking.ducked:
      return duck
    before, after = (int(frames * self.rate / self.timeline.frameRate) for frames in (ducking.fall, ducking.rise))
    for low, high in spans:
      if low - before < end and high + after > first:
        fall, rise = self.ramp(first, end, low - before, low), 1 - self.ramp(first, end, high, high + after)
        duck = numpy.maximum(duck, float(ducking.amount) * numpy.minimum(fall, rise))
    return duck

  def duckSpans(self, requireWhole, without):
    """The stretches of samples what is ducked goes down under: the shots of the tracks named, or, by level, where those
    tracks together are heard."""
    ducking = self.timeline.ducking
    if ducking is None:
      return []
    if ducking.by == "shots":
      return [(self.sample(entry.start), self.sample(entry.end)) for track, entry in self.sounding if track.name in ducking.tracks]
    start, stop = self.sample(0), self.sample(self.timeline.length)
    heard = numpy.zeros((stop - start, channels))
    for track in self.timeline.allTracks:
      if track.name in ducking.tracks:
        heard += self.busOf(track, start, stop, requireWhole, without, [])[0]
    level = soundFilters.envelope(soundFilters.loudestOf(heard), self.rate, 0.02) + 3
    edges = numpy.flatnonzero(numpy.diff(numpy.concatenate([[0], (level > float(ducking.threshold)).astype(numpy.int8), [0]])))
    spans, least = [], int((ducking.fall + ducking.rise) * self.rate / self.timeline.frameRate)
    for low, high in zip(edges[::2] + start, edges[1::2] + start):
      if spans and low - spans[-1][1] < least:
        spans[-1] = (spans[-1][0], int(high))
      else:
        spans.append((int(low), int(high)))
    return spans

  def duckedUnder(self, first, end):
    """The shots whose frames the song ducks under on the mix's samples first to end - 1, or near enough to them to be
    falling or rising there; none where it ducks by level."""
    ducking = self.timeline.ducking
    if ducking is None or ducking.by == "level":
      return []
    return [entry for track, entry in self.sounding if track.name in ducking.tracks
      and self.sample(entry.start - ducking.fall) < end and self.sample(entry.end + ducking.rise) > first]

  def decoded(self, path, audio, first, end):
    """The samples first to end - 1 of a sound stream brought to the mix's rate, [sample, 2] in single precision:
    as many as the stream has of them."""
    filters = ["asetpts=N/SR/TB", *([f"aresample={self.rate}"] if audio.sampleRate != self.rate else []),
      f"atrim=start_sample={first}:end_sample={end}",
      "pan=stereo|c0=c0|c1=c0" if audio.channels == 1 else "aformat=channel_layouts=stereo"]
    output, _ = self.tools.runFFmpeg(["-i", path, "-map", f"0:{audio.stream}", "-af", ",".join(filters), "-f", "f32le",
      "-c:a", "pcm_f32le", "-"])
    return numpy.frombuffer(output, dtype=numpy.float32).reshape(-1, channels)

  def framesWithout(self, low, high, first, end):
    """The frames of the timeline, as [first, last] of each run, that lie among the mix's samples low to high - 1
    and hold none of the samples first to end - 1."""
    frame, runs = self.frameAt(low), []
    while self.sample(frame) < high:
      if max(self.sample(frame), low, first) >= min(self.sample(frame + 1), high, end):
        if runs and runs[-1][1] == frame - 1:
          runs[-1][1] = frame
        else:
          runs.append([frame, frame])
      frame += 1
    return runs

  def checkedPath(self, name, requireWhole):
    """The path of a source's file, checked to hold what was logged; read whole where a render asks for it."""
    entry, path = self.context.source(name), self.context.sourcePath(name)
    requireAsLogged(self.tools, path, entry.measured.identity, name, logAgain)
    if requireWhole is not None:
      requireWhole(path, entry.measured.identity, name, logAgain)
    return path

  def checkedSources(self, requireWhole=None):
    """Checks the file of every source whose sound the mix plays."""
    for name in dict.fromkeys(entry.activeTake.source for _, entry in self.sounding):
      if self.context.source(name).measured.audio is not None:
        self.checkedPath(name, requireWhole)

  def panned(self, value, origin, first, end, isMono):
    """What each side is multiplied by, [2] or [sample, 2], and None in the middle."""
    pan = self.curve(value, origin, first, end)
    if isinstance(pan, float) and pan == 0:
      return None
    if isMono:
      turn = (pan + 1) * math.pi / 4
      return numpy.stack([numpy.cos(turn), numpy.sin(turn)], axis=-1) * math.sqrt(2)
    return numpy.stack([numpy.minimum(1.0, 1 - pan), numpy.minimum(1.0, 1 + pan)], axis=-1)

  def decodedPart(self, entry, audio, first, end, requireWhole):
    """(samples first to end - 1 of a shot's source at the mix's rate, silent where the source has none; the first and the
    sample after the last it has of them)."""
    held = audio.duration * self.rate
    wanted = (max(first, 0), min(end, held.numerator // held.denominator))
    samples = numpy.zeros((end - first, channels), dtype=numpy.float32)
    if wanted[0] < wanted[1]:
      found = self.decoded(self.checkedPath(entry.activeTake.source, requireWhole), audio, *wanted)
      missing = wanted[1] - wanted[0] - len(found)
      if missing > (resampledShortfall if audio.sampleRate != self.rate else 0):
        raise MediaError(f"the sound of {entry.activeTake.source} gave {len(found)} samples from its sample "
          f"{wanted[0]} on where shot {entry.shot} needs {wanted[1] - wanted[0]} of those it was logged with")
      samples[wanted[0] - first:wanted[0] - first + len(found)] = found
    return samples, wanted

  def placesOf(self, entry, low, high):
    """The place in a retimed shot's source, in samples of the mix's rate, on each sample low to high - 1 of the mix."""
    span, (_, _, start, soundStart) = self.span(entry), self.sourceOf(entry)
    frames = range(span[0] - 1, span[1] + 2)
    offsets = shotTime.offsets(entry.speed, frames[0] - entry.start, frames[-1] + 1 - entry.start, self.timeline.frameRate)
    return numpy.interp(numpy.arange(low, high, dtype=numpy.float64), [self.sample(frame) for frame in frames],
      [float((start - soundStart + offset) * self.rate) for offset in offsets])

  def workedVoice(self, entry, audio, low, high, requireWhole):
    """(the whole of a shot's sound, its samples low to high - 1 of the mix, retimed and filtered; what its filters did)."""
    sound, rate = entry.sound, self.rate
    levels = lambda value: self.curve(value, entry.start, low, high)
    if sound.retime is not None or sound.pitch != 0:
      places = self.placesOf(entry, low, high)
      margin = 2 * int(rate * (soundFilters.grainSeconds + 2 * soundFilters.searchSeconds))
      first, last = int(places.min()) - margin, int(places.max()) + margin
      samples = self.decodedPart(entry, audio, first, last, requireWhole)[0].astype(numpy.float64)
      pitch = numpy.broadcast_to(numpy.asarray(levels(sound.pitch), dtype=numpy.float64), (high - low,)).copy()
      samples = soundFilters.retimed(samples, places - first, pitch, rate, sound.retime != "withPitch")
      samples = samples * numpy.minimum(1, numpy.abs(numpy.gradient(places)) / standingSpeed)[:, None]
    else:
      place = self.sourceSample(entry) - self.sample(entry.start)
      samples = self.decodedPart(entry, audio, low + place, high + place, requireWhole)[0].astype(numpy.float64)

    def noiseIn(held):
      if held.setting("noiseStart") is None:
        whole = min(audio.duration, 600) * rate
        return self.decodedPart(entry, audio, 0, whole.numerator // whole.denominator, requireWhole)[0].astype(numpy.float64)
      start, stop = (int((held.setting(name) - self.context.soundStart(entry.activeTake.source)) * rate) for name in ("noiseStart", "noiseEnd"))
      if not 0 <= start < stop - soundFilters.blockSize:
        raise ProjectError(f"the noise of shot {entry.shot} is learnt from a stretch of its source of a twentieth of a second or more")
      return self.decodedPart(entry, audio, start, stop, requireWhole)[0].astype(numpy.float64)
    return filtered(samples, rate, sound.filters, levels, noiseIn)

  def voiceOf(self, track, entry, start, stop, requireWhole):
    """(the Voice of a shot on the mix's samples start to stop - 1, its samples there at its level, None where it has none)."""
    spanned = [self.sample(frame) for frame in self.span(entry)]
    low, high = max(spanned[0], start), min(spanned[1], stop)
    _, audio, _, _ = self.sourceOf(entry)
    level, row, did = self.levelOf(track, entry, low, high), self.rowOf(track), []
    if audio is None:
      return Voice(track, entry, row, low, high, level, 0.0, "its source has no sound stream", self.framesWithout(low, high, 0, 0), did), None
    if entry.sound.isWorked:
      whole, did = worked.of({"voice": self.describedVoice(track, entry), "clock": self.clock, "samples": spanned},
        lambda: self.workedVoice(entry, audio, *spanned, requireWhole))
      samples, framesWithout = whole[low - spanned[0]:high - spanned[0]], []
    else:
      place = self.sourceSample(entry) - self.sample(entry.start)
      samples, wanted = self.decodedPart(entry, audio, low + place, high + place, requireWhole)
      framesWithout = self.framesWithout(low, high, wanted[0] - place, wanted[1] - place)
    silent = None if samples.any() else "every sample of it is zero"
    samples = samples * (level[:, None] if isinstance(level, numpy.ndarray) else numpy.float32(level))
    for value, origin in ((entry.sound.pan, entry.start), *(((track.pan, 0),) if not track.filters else ())):
      sides = self.panned(value, origin, low, high, audio.channels == 1)
      samples = samples if sides is None else samples * sides
    return Voice(track, entry, row, low, high, level, float(numpy.abs(samples).max(initial=0)), silent, framesWithout, did), samples

  def summed(self, track, low, high, requireWhole, without):
    """(the sum of a track's shots on the mix's samples low to high - 1, their Voices)."""
    total, voices = numpy.zeros((high - low, channels), dtype=numpy.float64), []
    for entry in track.entries:
      if entry.sound is not None and entry.shot not in without:
        first, last = (self.sample(frame) for frame in self.span(entry))
        if max(first, low) < min(last, high):
          voice, samples = self.voiceOf(track, entry, low, high, requireWhole)
          voices.append(voice)
          if samples is not None:
            total[voice.first - low:voice.end - low] += samples
    return total, voices

  def busOf(self, track, start, stop, requireWhole, without, spans):
    """(the sound of a track on the mix's samples start to stop - 1 as it enters the mix, its Voices there, what its filters
    did, its level beyond what its Voices tell). A track with filters is worked on whole, from the cut's first sample to its last."""
    total, voices = self.summed(track, start, stop, requireWhole, without)
    did, level = [], 1.0
    if track.filters:
      whole = (self.sample(0), self.sample(self.timeline.length))
      described = {"track": [self.describedVoice(track, entry) for entry in track.entries if entry.sound is not None and entry.shot not in without],
        "filters": [stated(held) for held in track.filters], "clock": self.clock, "samples": whole}
      made, did = worked.of(described, lambda: filtered(self.summed(track, *whole, requireWhole, without)[0], self.rate, track.filters,
        lambda value: self.curve(value, 0, *whole)))
      level = 10 ** (self.curve(track.gain, 0, start, stop) / 20)
      total = made[start - whole[0]:stop - whole[0]] * (level[:, None] if isinstance(level, numpy.ndarray) else level)
      sides = self.panned(track.pan, 0, start, stop, False)
      total = total if sides is None else total * sides
    duck = self.ducked(track.name, start, stop, spans)
    if isinstance(duck, numpy.ndarray):
      total, level = total * 10 ** (-duck / 20)[:, None], level * 10 ** (-duck / 20)
    return total, voices, did, level

  def songOf(self, songPath, start, stop):
    """The song's samples on those of the mix, as it was logged, silent before and after it."""
    audio = self.song.measured.audio
    requireMixable(audio, "the song")
    taken = (max(start, 0), min(stop, int(self.song.duration * self.rate)))
    song = numpy.zeros((stop - start, channels), dtype=numpy.float32)
    if taken[0] < taken[1]:
      samples = self.decoded(songPath, audio, *taken)
      if len(samples) != taken[1] - taken[0]:
        raise MediaError(f"the song gave {len(samples)} samples from its sample {taken[0]} on where "
          f"{taken[1] - taken[0]} were asked for")
      song[taken[0] - start:taken[1] - start] = samples
    return song

  def mixed(self, first, end, songPath, requireWhole=None, without=()):
    """A stretch of the mix, from frame first up to, not including, frame end, before its loudness. songPath is the song's
    checked file, None without a song. The shots numbered in `without` are left out, as a check leaves out those that cannot
    play."""
    start, stop = self.sample(first), self.sample(end)
    total, timeline = numpy.zeros((stop - start, channels), dtype=numpy.float64), self.timeline
    spans, whole = self.duckSpans(requireWhole, without), (self.sample(0), self.sample(timeline.length))
    song, songLevel, rows, levels, voices, did = None, None, {}, {}, [], {}
    if self.song is not None:
      if timeline.songFilters:
        made, did["song"] = worked.of({"song": [self.song.measured.identity.sha256, self.song.measured.audio.stream], "filters": [stated(held)
          for held in timeline.songFilters], "clock": self.clock, "samples": whole}, lambda: filtered(self.songOf(songPath, *whole).astype(numpy.float64),
          self.rate, timeline.songFilters, lambda value: self.curve(value, 0, *whole)))
        song = made[start - whole[0]:stop - whole[0]].astype(numpy.float32)
      else:
        song = self.songOf(songPath, start, stop)
      songLevel = self.songLevel(start, stop, spans)
      song = song * (songLevel[:, None] if isinstance(songLevel, numpy.ndarray) else numpy.float32(songLevel))
      total += song
    for track in timeline.allTracks:
      if any(entry.sound is not None for entry in track.entries):
        samples, own, told, level = self.busOf(track, start, stop, requireWhole, without, spans)
        if own or track.filters:
          rows[self.rowOf(track)], levels[self.rowOf(track)] = samples.astype(numpy.float32), level
          total += samples
          voices += own
          did.update({self.rowOf(track): told} if told else {})
    if timeline.mixFilters:
      made, did["mix"] = self.workedMix(songPath, requireWhole, without)
      total = made[start - whole[0]:stop - whole[0]]
    return Mixed(first, end, start, self.rate, total, song, songLevel, rows, levels, voices, did)

  def workedMix(self, songPath, requireWhole, without):
    """The whole cut's mix through the mix's filters, and what they did."""
    timeline = self.timeline
    bare, whole = Mix(self.context, timeline.model_copy(update={"mixFilters": []})), (self.sample(0), self.sample(timeline.length))
    return worked.of({"mix": self.described(0, timeline.length), "without": sorted(without), "samples": whole},
      lambda: filtered(bare.mixed(0, timeline.length, songPath, requireWhole, without).total, self.rate, timeline.mixFilters,
        lambda value: self.curve(value, 0, *whole)))

  @property
  def clock(self):
    return [self.rate, formatTime(self.timeline.frameRate), self.timeline.songStart]

  def told(self, value, first, end):
    """A keyframed value as it decides samples: what is stated, or, of an expression, what it gives on every frame."""
    return [formatTime(level) for level in keyframes.valuesOver(value, first, end)] if keyframes.isDriven(value) else keyframes.described(value)

  def describedVoice(self, track, entry):
    """What decides the samples of a shot's sound, wherever the stretch of it that is asked for lies."""
    source, audio, sourceIn, soundStart = self.sourceOf(entry)
    into, out = self.neighbours(track, entry)
    span = [edge - entry.start for edge in self.span(entry)]
    return {"content": source.measured.identity.sha256, "stream": None if audio is None else audio.stream,
      "soundStart": None if audio is None else formatTime(soundStart), "sourceIn": formatTime(sourceIn), "frames": [entry.start, entry.end],
      "span": span, "sound": stated(entry.sound), "values": [self.told(value, *span) for value in (entry.sound.gain, entry.sound.pan, entry.sound.pitch)],
      "speed": None if entry.playsAsItIs else self.told(entry.speed, *span),
      "transitions": [None if transition is None else [transition.frames, transition.place, transition.easing]
        for transition in (into, out.transition if out else None)]}

  def described(self, first, end):
    """What decides the samples of a stretch of the mix, from the project's files alone: no sound is read. Where a filter's
    memory or a ducking by level reaches over the whole cut, that is all of the cut."""
    timeline, ducking, length = self.timeline, self.timeline.ducking, self.timeline.length
    isWhole = bool(timeline.mixFilters) or (ducking is not None and ducking.by == "level")
    found = {"clock": self.clock, "stretch": [first, end], "song": None, "ducking": None if ducking is None else [stated(ducking),
      [[entry.start, entry.end] for track, entry in self.sounding if track.name in ducking.tracks]], "tracks": [],
      "mixFilters": [stated(held) for held in timeline.mixFilters]}
    if self.song is not None:
      found["song"] = {"content": self.song.measured.identity.sha256, "stream": self.song.measured.audio.stream,
        "gain": self.told(timeline.songGain, 0, length), "filters": [stated(held) for held in timeline.songFilters]}
    for track in timeline.allTracks:
      shots = [self.describedVoice(track, entry) for entry in track.entries if entry.sound is not None
        and (isWhole or track.filters or (self.span(entry)[0] < end and self.span(entry)[1] > first))]
      if shots:
        found["tracks"].append({"shots": shots, "gain": self.told(track.gain, 0, length), "pan": self.told(track.pan, 0, length),
          "filters": [stated(held) for held in track.filters], "isDucked": ducking is not None and track.name in ducking.ducked})
    if isWhole or timeline.songFilters or any(track.filters for track in timeline.allTracks):
      found["length"] = length
    return found

  def loudnessOf(self, samples):
    """(integrated loudness in LUFS, true peak in decibels of full scale) of samples [sample, 2] as ffmpeg's ebur128
    measures them; None for a loudness too quiet or too short to measure, and for the peak of silence."""
    with tempfile.TemporaryDirectory() as folder:
      raw = os.path.join(folder, "mix.f32")
      samples.astype(numpy.float32).tofile(raw)
      _, report = self.tools.runFFmpeg(["-f", "f32le", "-ar", str(self.rate), "-ac", str(channels), "-i", raw, "-af",
        "ebur128=peak=true:framelog=verbose", "-f", "null", "-"], reads=ownRender)
    loudness, peak = measuredLoudness.findall(report), measuredPeak.findall(report)
    if not loudness or not peak:
      raise MediaError("ffmpeg's ebur128 gave no summary of the mix's loudness")
    number = lambda text: None if "inf" in text or "nan" in text else float(text)
    integrated = number(loudness[-1])
    return None if integrated is None or integrated <= unmeasurable else integrated, number(peak[-1])

  def brought(self, samples, loudness):
    """(the whole cut's mix at its loudness target, what was measured of it and what brought it there): one gain, and where that
    would lift a true peak over the limit a limiter on those peaks, the gain raised until the measured loudness is the target."""
    integrated, truePeak = self.loudnessOf(samples)
    measured = {"integratedLoudness": integrated, "truePeak": truePeak}
    if integrated is None:
      return samples, {**measured, "normalising": {"gain": 0.0, "limited": 0.0, "integratedLoudness": None, "truePeak": truePeak,
        "note": "the mix is too quiet or too short for a loudness to be measured, so it is left as it is"}}
    target, limit = float(loudness.target), float(loudness.truePeak)
    gain = target - integrated
    if truePeak + gain <= limit:
      return samples * 10 ** (gain / 20), {**measured, "normalising": {"gain": round(gain, 2), "limited": 0.0, "integratedLoudness": round(target, 2),
        "truePeak": round(truePeak + gain, 2)}}
    ceiling, release = numpy.full(len(samples), limit - 0.1), numpy.full(len(samples), 0.08)
    for _ in range(mostRaises):
      made, down = soundFilters.limited(samples * 10 ** (gain / 20), self.rate, ceiling, release)
      reached, peak = self.loudnessOf(made)
      isThere = abs(target - reached) <= loudnessTolerance
      if isThere:
        break
      gain += target - reached
    return made, {**measured, "normalising": {"gain": round(gain, 2), "limited": round(float(-down.min()), 2),
      "limitedShareOfTheTime": round(float((down < -0.5).mean()), 4), "integratedLoudness": reached, "truePeak": peak,
      **({} if isThere else {"note": f"the target of {target} LUFS asks for more than a limiter can give this mix"})}}


def runsOf(values):
  """[(value, how many times in a row)] of a list."""
  runs = []
  for value in values:
    if runs and runs[-1][0] == value:
      runs[-1][1] += 1
    else:
      runs.append([value, 1])
  return runs
