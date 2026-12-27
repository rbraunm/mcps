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

An echo rings on. The repeats of a shot's sound go on past its end, over whatever comes there, until they are 60 decibels down, the
cut is over, or 30 seconds have passed; the setting ring at 0 has them stop with the shot. What goes into such an echo is the
sound with its fades and transitions, so that a sound that fades out leaves its echo behind.

Ducking. What is ducked, the song or tracks, goes down by the ducking's amount, in decibels, under every shot with sound on the
tracks it ducks under, or, by level, wherever those tracks together are heard over the threshold, pauses in which it could not
be up again for a second left out. It falls there evenly, in decibels, over the fall frames before, and rises evenly over the rise
frames after; where several such places are near, the deepest counts.

In pieces. A cut may be hours long, so nothing here holds all of a sound in memory: what is decoded and what filters make of it are
held sounds (heldSound.py), on the disk where they are long, and the whole mix is walked through a few seconds at a time. A
filter's pieces are counted from the first sample of the whole sound, whatever stretch is asked for.

The sounds are added up in double precision; nothing limits the sum but a limiter among the mix's filters. Where the timeline
has a loudness target, the whole cut's mix is measured by ffmpeg's ebur128 (integrated loudness, and true peak) and brought to
the target by one gain; where that lifts a true peak above the limit, a limiter takes down those peaks alone, and the gain is
raised until the measured loudness is the target. The samples are decoded and resampled by ffmpeg, worked on and added here,
and encoded by ffmpeg."""
import dataclasses
import functools
import math
import os
import re
import tempfile

import numpy

from videoEdit import heldSound, keyframes, shotTime, soundFilters
from videoEdit.exactTime import formatTime
from videoEdit.heldSound import HeldSound, channels, decibels, worked
from videoEdit.mediaTools import MediaError, ownRender
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import logAgain, requireAsLogged
from videoEdit.timelineModel import soundNumbers

# What goes into the key of every encoded sound: the rule by which a mix is put together.
mixRule = 3
rateWithoutASong = 48000
# The mix is walked through in stretches of about this many seconds.
walkedSeconds = 10
# An echo is over once it is this many decibels down, or after this many seconds.
echoIsOver, longestRing = 60, 30
# What is ducked by level comes up in a pause only where it can stay up this long, in seconds; shorter it would pump.
leastUp = 1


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


def stated(model):
  return model.model_dump(mode="json", exclude_defaults=True)


def filtered(sound, rate, filters, levelsOf, noiseIn=None):
  """(a whole sound with filters done to it in order, what each did). levelsOf(value, first, end) gives a keyframed value on
  samples of it; noiseIn(filter) the sound a noise is learnt from, the sound itself where it is None."""
  told = []
  for held in filters:
    def level(name, first, end):
      return numpy.broadcast_to(numpy.asarray(levelsOf(held.value(name), first, end), dtype=numpy.float64), (end - first,)).copy()
    noise = soundFilters.noiseOf(sound if noiseIn is None else noiseIn(held)) if held.kind == "denoise" else None
    sound, did = soundFilters.filteredBy(held.kind, sound, rate, level, lambda name: noise if name == "noise" else held.setting(name))
    told.append({"filter": held.kind, **did})
  return sound, told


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


def keptByShot(work):
  """A method of a Mix that is worked out once for each shot; its last argument is the shot."""
  @functools.wraps(work)
  def kept(self, *arguments):
    key = (work.__name__, arguments[-1].shot)
    if key not in self.kept:
      self.kept[key] = work(self, *arguments)
    return self.kept[key]
  return kept


class Mix:
  """The mix of one timeline as one tool call sees it, which holds it as it is."""

  def __init__(self, context, timeline):
    self.context, self.timeline, self.tools = context, timeline, context.tools
    self.song, self.kept = context.song(), {}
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

  @keptByShot
  def ring(self, entry):
    """How many frames the echo among a shot's own filters rings on for past the sound's end; 0 without one."""
    longest = 0
    for held in entry.sound.filters:
      if held.kind == "echo" and held.setting("ring") != 0:
        most = {name: float(max(keyframes.levelsOf(held.value(name)))) for name in ("delay", "feedback", "wet")}
        times = 1 if most["feedback"] <= 0 else 1 + max(0.0, (echoIsOver + most["wet"]) / -(20 * math.log10(most["feedback"])))
        longest = max(longest, min(longestRing, most["delay"] * math.ceil(times)))
    return math.ceil(longest * self.timeline.frameRate)

  @keptByShot
  def heard(self, entry):
    """(first sample, sample after the last) of the mix a shot is heard on, with the ringing of its echo."""
    first, end = self.span(entry)
    return self.sample(first), self.sample(end + self.ring(entry))

  @keptByShot
  def neighbours(self, track, entry):
    """(the transition a shot comes in by, the transition it goes out by with the shot it goes out to), None where
    it comes in or goes out by a cut."""
    place = next(place for place, other in enumerate(track.entries) if other is entry)
    following = track.entries[place + 1] if place + 1 < len(track.entries) else None
    out = following if following is not None and following.transition is not None else None
    return entry.transition, out

  @keptByShot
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

  @keptByShot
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

  def gainOf(self, track, entry, first, end):
    """A shot's gain on each of the mix's samples first to end - 1, as a factor, with its track's where the track has no filters
    to come between: a number where it is the same on all of them."""
    gain = self.curve(entry.sound.gain, entry.start, first, end)
    if not track.filters:
      gain = gain + self.curve(track.gain, 0, first, end)
    return 10 ** (gain / 20)

  def shapeOf(self, track, entry, first, end):
    """What a shot's fades and transitions multiply its sound by on each of the mix's samples first to end - 1; 1 without any."""
    sound, timeline, shape = entry.sound, self.timeline, 1.0
    if sound.fadeIn:
      shape = shape * self.ramp(first, end, self.sample(entry.start), self.sample(entry.start + sound.fadeIn))
    if sound.fadeOut:
      shape = shape * (1 - self.ramp(first, end, self.sample(entry.end - sound.fadeOut), self.sample(entry.end)))
    into, out = self.neighbours(track, entry)
    for transition, cut, incoming in ((into, entry.start, True), (out.transition if out else None, entry.end, False)):
      if transition is None:
        continue
      low, high = self.sample(cut - transition.before), self.sample(cut + transition.after)
      share = keyframes.easings[transition.easing](self.ramp(first, end, low, high))
      inside = (numpy.arange(first, end) >= low) & (numpy.arange(first, end) < high)
      # Outside the transition the incoming shot is all there after it, and the outgoing one before it.
      shape = shape * numpy.where(inside, numpy.sqrt(share if incoming else 1 - share), 1.0)
    return shape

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
    key = ("spans", requireWhole is not None, tuple(sorted(without)))
    if key not in self.kept:
      self.kept[key] = self.spansHeard(requireWhole, without)
    return self.kept[key]

  def spansHeard(self, requireWhole, without):
    ducking, memory, over, edges = self.timeline.ducking, numpy.zeros(1), False, []
    for low, high in self.walk(0, self.timeline.length):
      start, stop = self.sample(low), self.sample(high)
      heard = numpy.zeros((stop - start, channels))
      for track in self.timeline.allTracks:
        if track.name in ducking.tracks:
          heard += self.busOf(track, start, stop, requireWhole, without, [])[0]
      loud = soundFilters.envelope(soundFilters.loudestOf(heard), self.rate, 0.02, memory) + 3 > float(ducking.threshold)
      edges += (numpy.flatnonzero(numpy.diff(numpy.concatenate([[over], loud]).astype(numpy.int8))) + start).tolist()
      over = bool(loud[-1])
    if over:
      edges.append(self.sample(self.timeline.length))
    spans, least = [], int((ducking.fall + ducking.rise) * self.rate / self.timeline.frameRate + leastUp * self.rate)
    for low, high in zip(edges[::2], edges[1::2]):
      if spans and low - spans[-1][1] < least:
        spans[-1] = (spans[-1][0], high)
      else:
        spans.append((low, high))
    return spans

  def walk(self, first, end):
    """Frames first to end - 1 as [(first, end)] of stretches the mix is worked through in, which lie alike for every stretch of the
    cut that is asked for."""
    step = max(1, int(walkedSeconds * self.timeline.frameRate))
    edges = [first, *range((first // step + 1) * step, end, step), end]
    return list(zip(edges, edges[1:])) if first < end else []

  def duckedUnder(self, first, end):
    """The shots whose frames the song ducks under on the mix's samples first to end - 1, or near enough to them to be
    falling or rising there; none where it ducks by level."""
    ducking = self.timeline.ducking
    if ducking is None or ducking.by == "level":
      return []
    return [entry for track, entry in self.sounding if track.name in ducking.tracks
      and self.sample(entry.start - ducking.fall) < end and self.sample(entry.end + ducking.rise) > first]

  def decoded(self, path, identity, audio, first, end):
    """The samples first to end - 1 of a sound stream brought to the mix's rate, a held sound: as many as the stream has of them."""
    def make():
      filters = ["asetpts=N/SR/TB", *([f"aresample={self.rate}"] if audio.sampleRate != self.rate else []),
        f"atrim=start_sample={first}:end_sample={end}",
        "pan=stereo|c0=c0|c1=c0" if audio.channels == 1 else "aformat=channel_layouts=stereo"]
      with tempfile.TemporaryDirectory() as folder:
        raw = os.path.join(folder, "decoded.f32")
        self.tools.runFFmpeg(["-i", path, "-map", f"0:{audio.stream}", "-af", ",".join(filters), "-f", "f32le", "-c:a", "pcm_f32le", raw])
        count = os.path.getsize(raw) // heldSound.sampleBytes
        with open(raw, "rb") as file:
          return heldSound.ofPieces(count, heldSound.rawPieces(file)),
    return worked.of({"decoded": [identity.sha256, audio.stream, self.rate, first, end]}, make)[0]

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
    key = ("path", name, requireWhole is not None)
    if key not in self.kept:
      entry, path = self.context.source(name), self.context.sourcePath(name)
      requireAsLogged(self.tools, path, entry.measured.identity, name, logAgain)
      if requireWhole is not None:
        requireWhole(path, entry.measured.identity, name, logAgain)
      self.kept[key] = path
    return self.kept[key]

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
    """(samples first to end - 1 of a shot's source at the mix's rate, a held sound, silent where the source has none; the first and
    the sample after the last it has of them)."""
    held, name = audio.duration * self.rate, entry.activeTake.source
    wanted = (max(first, 0), min(end, held.numerator // held.denominator))
    if wanted[0] >= wanted[1]:
      return HeldSound(end - first), wanted
    found = self.decoded(self.checkedPath(name, requireWhole), self.context.source(name).measured.identity, audio, *wanted)
    missing = wanted[1] - wanted[0] - len(found)
    if missing > (resampledShortfall if audio.sampleRate != self.rate else 0):
      raise MediaError(f"the sound of {name} gave {len(found)} samples from its sample "
        f"{wanted[0]} on where shot {entry.shot} needs {wanted[1] - wanted[0]} of those it was logged with")
    if wanted == (first, end) and not missing:
      return found, wanted
    offset = first - wanted[0]
    return heldSound.ofPieces(end - first, (found.read(low + offset, high + offset) for low, high in heldSound.boundsOf(end - first))), wanted

  def placesOf(self, entry, low, high):
    """The place in a retimed shot's source, in samples of the mix's rate, on each sample low to high - 1 of the mix."""
    return numpy.interp(numpy.arange(low, high, dtype=numpy.float64), *self.path(entry))

  @keptByShot
  def path(self, entry):
    """(the sample of the mix on which each frame a retimed shot is heard on begins, the place in its source then)."""
    span, (_, _, start, soundStart) = self.span(entry), self.sourceOf(entry)
    frames = range(span[0] - 1, span[1] + 2)
    offsets = shotTime.offsets(entry.speed, frames[0] - entry.start, frames[-1] + 1 - entry.start, self.timeline.frameRate)
    return numpy.array([self.sample(frame) for frame in frames]), numpy.array([float((start - soundStart + offset) * self.rate) for offset in offsets])

  def workedVoice(self, track, entry, audio, requireWhole, of=None):
    """(the whole of a shot's sound as far as it is heard, retimed and filtered; what its filters did). of: the first sample and the
    one after the last, in place of all it is heard on."""
    sound, rate = entry.sound, self.rate
    low, high = self.heard(entry) if of is None else of
    levels = lambda value, first, end: self.curve(value, entry.start, low + first, low + end)
    # Past the sound's own end there is only what its echo still rings with.
    own = high if of is not None else self.sample(self.span(entry)[1])
    if sound.retime is not None or sound.pitch != 0:
      ends = [self.placesOf(entry, *part) for part in heldSound.boundsOf(own - low, origin=low)]
      margin = 2 * int(rate * (soundFilters.grainSeconds + 2 * soundFilters.searchSeconds))
      first, last = int(min(places.min() for places in ends)) - margin, int(max(places.max() for places in ends)) + margin
      samples = soundFilters.retimed(self.decodedPart(entry, audio, first, last, requireWhole)[0], own - low,
        lambda begin, stop: self.placesOf(entry, low + begin, low + stop) - first,
        lambda begin, stop: numpy.broadcast_to(numpy.asarray(levels(sound.pitch, begin, stop), dtype=numpy.float64), (stop - begin,)),
        rate, sound.retime != "withPitch")
    else:
      place = self.sourceSample(entry) - self.sample(entry.start)
      samples = self.decodedPart(entry, audio, low + place, own + place, requireWhole)[0]
    if high > own:
      samples = heldSound.ofPieces(high - low, (samples.read(first, end) * numpy.reshape(numpy.asarray(self.shapeOf(track, entry, low + first, low + end),
        dtype=numpy.float32), (-1, 1)) for first, end in heldSound.boundsOf(high - low)))

    def noiseIn(held):
      if held.setting("noiseStart") is None:
        whole = min(audio.duration, 600) * rate
        return self.decodedPart(entry, audio, 0, whole.numerator // whole.denominator, requireWhole)[0]
      start, stop = (int((held.setting(name) - self.context.soundStart(entry.activeTake.source)) * rate) for name in ("noiseStart", "noiseEnd"))
      if not 0 <= start < stop - soundFilters.blockSize:
        raise ProjectError(f"the noise of shot {entry.shot} is learnt from a stretch of its source of a twentieth of a second or more")
      return self.decodedPart(entry, audio, start, stop, requireWhole)[0]
    return filtered(samples, rate, sound.filters, levels, noiseIn)

  def voiceOf(self, track, entry, start, stop, requireWhole):
    """(the Voice of a shot on the mix's samples start to stop - 1, its samples there at its level, None where it has none)."""
    heard = self.heard(entry)
    low, high = max(heard[0], start), min(heard[1], stop)
    _, audio, _, _ = self.sourceOf(entry)
    level, row, did = self.gainOf(track, entry, low, high), self.rowOf(track), []
    if not self.ring(entry):
      level = level * self.shapeOf(track, entry, low, high)
    if audio is None:
      return Voice(track, entry, row, low, high, level, 0.0, "its source has no sound stream", self.framesWithout(low, high, 0, 0), did), None
    self.checkedPath(entry.activeTake.source, requireWhole)
    if entry.sound.isWorked:
      whole, did = worked.of({"voice": self.describedVoice(track, entry), "clock": self.clock, "samples": heard, "rule": mixRule},
        lambda: self.workedVoice(track, entry, audio, requireWhole))
      samples, framesWithout = whole.read(low - heard[0], high - heard[0]), []
    else:
      place = self.sourceSample(entry) - self.sample(entry.start)
      whole, wanted = self.decodedPart(entry, audio, heard[0] + place, heard[1] + place, requireWhole)
      samples, framesWithout = whole.read(low - heard[0], high - heard[0]), self.framesWithout(low, high, wanted[0] - place, wanted[1] - place)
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
        first, last = self.heard(entry)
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
        "filters": [stated(held) for held in track.filters], "clock": self.clock, "samples": whole, "rule": mixRule}
      made, did = worked.of(described, lambda: filtered(self.trackSound(track, requireWhole, without), self.rate, track.filters, self.overTheCut))
      level = 10 ** (self.curve(track.gain, 0, start, stop) / 20)
      total = made.read(start - whole[0], stop - whole[0]) * (level[:, None] if isinstance(level, numpy.ndarray) else level)
      sides = self.panned(track.pan, 0, start, stop, False)
      total = total if sides is None else total * sides
    duck = self.ducked(track.name, start, stop, spans)
    if isinstance(duck, numpy.ndarray):
      total, level = total * 10 ** (-duck / 20)[:, None], level * 10 ** (-duck / 20)
    return total, voices, did, level

  def overTheCut(self, value, first, end):
    """A keyframed value on samples first to end - 1 of a sound that begins with the cut."""
    start = self.sample(0)
    return self.curve(value, 0, start + first, start + end)

  def trackSound(self, track, requireWhole=None, without=()):
    """The sum of a track's shots over the whole cut, before the track's own filters."""
    return self.heldOver(0, self.timeline.length, lambda low, high: self.summed(track, self.sample(low), self.sample(high), requireWhole, without)[0])

  def heldOver(self, first, end, make):
    """A held sound of frames first to end - 1, make(first, end) giving the samples of the frames of a stretch of it."""
    return heldSound.ofPieces(self.sample(end) - self.sample(first), (make(low, high) for low, high in self.walk(first, end)))

  def songOf(self, songPath, start, stop):
    """The song's samples on those of the mix, as it was logged, silent before and after it."""
    audio, cut = self.song.measured.audio, (self.sample(0), max(stop, self.sample(self.timeline.length)))
    requireMixable(audio, "the song")
    taken = (max(cut[0], 0), min(cut[1], int(self.song.duration * self.rate)))
    if taken[0] >= taken[1]:
      return numpy.zeros((stop - start, channels), dtype=numpy.float32)
    song = self.decoded(songPath, self.song.measured.identity, audio, *taken)
    if len(song) != taken[1] - taken[0]:
      raise MediaError(f"the song gave {len(song)} samples from its sample {taken[0]} on where {taken[1] - taken[0]} were asked for")
    return song.read(start - taken[0], stop - taken[0])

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
          for held in timeline.songFilters], "clock": self.clock, "samples": whole, "rule": mixRule}, lambda: filtered(self.songSound(songPath),
          self.rate, timeline.songFilters, self.overTheCut))
        song = made.read(start - whole[0], stop - whole[0])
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
      total = made.read(start - whole[0], stop - whole[0]).astype(numpy.float64)
    return Mixed(first, end, start, self.rate, total, song, songLevel, rows, levels, voices, did)

  def walked(self, first, end, songPath, requireWhole=None, without=()):
    """A stretch of the mix as Mixed after Mixed, each of a few seconds."""
    return (self.mixed(low, high, songPath, requireWhole, without) for low, high in self.walk(first, end))

  def total(self, first, end, songPath, requireWhole=None, without=()):
    """The sum of a stretch of the mix as a held sound."""
    return self.heldOver(first, end, lambda low, high: self.mixed(low, high, songPath, requireWhole, without).total)

  def songSound(self, songPath):
    """The song over the whole cut, before its filters."""
    return self.heldOver(0, self.timeline.length, lambda low, high: self.songOf(songPath, self.sample(low), self.sample(high)))

  def workedMix(self, songPath, requireWhole, without):
    """The whole cut's mix through the mix's filters, and what they did."""
    timeline = self.timeline
    return worked.of({"mix": self.described(0, timeline.length), "without": sorted(without), "samples": [self.sample(0), self.sample(timeline.length)],
      "rule": mixRule}, lambda: filtered(Mix(self.context, timeline.model_copy(update={"mixFilters": []})).total(0, timeline.length, songPath,
        requireWhole, without), self.rate, timeline.mixFilters, self.overTheCut))

  @property
  def clock(self):
    return [self.rate, formatTime(self.timeline.frameRate), self.timeline.songStart]

  def told(self, value, first, end):
    """A keyframed value as it decides samples: what is stated, or, of an expression, what it gives on every frame."""
    return [formatTime(level) for level in keyframes.valuesOver(value, first, end)] if keyframes.isDriven(value) else keyframes.described(value)

  @keptByShot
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
    key = ("described", first, end)
    if key not in self.kept:
      self.kept[key] = self.describedAnew(first, end)
    return self.kept[key]

  def describedAnew(self, first, end):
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
        and (isWhole or track.filters or (self.heard(entry)[0] < self.sample(end) and self.heard(entry)[1] > self.sample(first)))]
      if shots:
        found["tracks"].append({"shots": shots, "gain": self.told(track.gain, 0, length), "pan": self.told(track.pan, 0, length),
          "filters": [stated(held) for held in track.filters], "isDucked": ducking is not None and track.name in ducking.ducked})
    if isWhole or timeline.songFilters or any(track.filters for track in timeline.allTracks):
      found["length"] = length
    return found

  def loudnessOf(self, sound):
    """(integrated loudness in LUFS, true peak in decibels of full scale) of a held sound as ffmpeg's ebur128
    measures them; None for a loudness too quiet or too short to measure, and for the peak of silence."""
    with tempfile.TemporaryDirectory() as folder:
      raw = os.path.join(folder, "mix.f32")
      sound.writeTo(raw)
      _, report = self.tools.runFFmpeg(["-f", "f32le", "-ar", str(self.rate), "-ac", str(channels), "-i", raw, "-af",
        "ebur128=peak=true:framelog=verbose", "-f", "null", "-"], reads=ownRender)
    loudness, peak = measuredLoudness.findall(report), measuredPeak.findall(report)
    if not loudness or not peak:
      raise MediaError("ffmpeg's ebur128 gave no summary of the mix's loudness")
    number = lambda text: None if "inf" in text or "nan" in text else float(text)
    integrated = number(loudness[-1])
    return None if integrated is None or integrated <= unmeasurable else integrated, number(peak[-1])

  def brought(self, sound, loudness):
    """(the whole cut's mix at its loudness target, what was measured of it and what brought it there): one gain, and where that
    would lift a true peak over the limit a limiter on those peaks, the gain raised until the measured loudness is the target."""
    integrated, truePeak = self.loudnessOf(sound)
    measured = {"integratedLoudness": integrated, "truePeak": truePeak}
    if integrated is None:
      return sound, {**measured, "normalising": {"gain": 0.0, "limited": 0.0, "integratedLoudness": None, "truePeak": truePeak,
        "note": "the mix is too quiet or too short for a loudness to be measured, so it is left as it is"}}
    target, limit = float(loudness.target), float(loudness.truePeak)
    gain, raised = target - integrated, lambda: heldSound.ofPieces(len(sound), (piece * 10 ** (gain / 20) for piece in sound.pieces()))
    if truePeak + gain <= limit:
      return raised(), {**measured, "normalising": {"gain": round(gain, 2), "limited": 0.0, "integratedLoudness": round(target, 2),
        "truePeak": round(truePeak + gain, 2)}}
    levels = {"ceiling": limit - 0.1, "release": 0.08}
    tried = [(0.0, integrated)]
    for _ in range(mostRaises):
      made, did = soundFilters.filteredBy("limiter", raised(), self.rate, lambda name, first, end: numpy.full(end - first, levels[name]), None)
      reached, peak = self.loudnessOf(made)
      isThere = abs(target - reached) <= loudnessTolerance
      if isThere:
        break
      # What a limiter takes back of each raise grows as slowly as this, so the next goes by what the last two brought.
      (_, before), tried = tried[-1], [*tried, (gain, reached)]
      brought = (reached - before) / (gain - tried[-2][0])
      gain += (target - reached) / min(1.0, max(0.1, brought))
    return made, {**measured, "normalising": {"gain": round(gain, 2), "limited": did["mostTakenDown"], "limitedShareOfTheTime": did["shareOfTheTime"],
      "integratedLoudness": reached, "truePeak": peak,
      **({} if isThere else {"note": f"the target of {target} LUFS asks for more than a limiter can give this mix"})}}


def joinedRuns(runs):
  """Runs of frames [first, last] in order, those that go on from one another made one."""
  joined = []
  for first, last in runs:
    if joined and first <= joined[-1][1] + 1:
      joined[-1][1] = max(joined[-1][1], last)
    else:
      joined.append([first, last])
  return joined


def runsOf(values):
  """[(value, how many times in a row)] of a list."""
  runs = []
  for value in values:
    if runs and runs[-1][0] == value:
      runs[-1][1] += 1
    else:
      runs.append([value, 1])
  return runs
