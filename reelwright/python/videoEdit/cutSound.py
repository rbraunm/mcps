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

Its level. Every sound is multiplied, sample by sample, by
  10 ^ ((the shot's gain + its track's gain) / 20), the gains in decibels, each a keyframed value: the value on a
    frame holds on the sample that frame starts on, and between two frames' samples the decibels go evenly;
  its fade in, which rises evenly from 0 on the shot's first sample to 1 on the first sample of the frame fadeIn
    frames later, and its fade out, which falls evenly to 0 at the shot's end from 1 fadeOut frames before it;
  and, where the shot comes in or goes out by a transition, the transition's share: with x going evenly from 0 on
    the transition's first sample to 1 at its end, and p the transition's easing of x, the incoming sound is
    multiplied by sqrt(p) and the outgoing one by sqrt(1 - p), so that the two powers add up to one (an equal-power
    crossfade, which holds the loudness of two unlike sounds). Each sound goes on beyond its own frames over the
    transition where its handle is its source going on, and is not there where its picture's edge frame is held.
The song is multiplied by 10 ^ ((songGain - duck) / 20), duck being how far it ducks on that sample: under every
shot with sound on the tracks the ducking names it is down by the ducking's amount, in decibels; it falls there
evenly, in decibels, over the fall frames before such a shot's first sample, and rises evenly over the rise frames
after its last; where several such shots are near, the deepest of them counts. What triggers it is the timeline,
not the sound's level: a shot's frames, whatever is heard in them, so the same edit always gives the same mix and a
stretch rendered alone ducks as the whole does.

The sounds are added up in double precision; nothing limits the sum. Where the timeline has a loudness target, the
whole cut's mix is measured by ffmpeg's ebur128 (integrated loudness, and true peak) and every sample of it is
multiplied by one gain: target less the integrated loudness, or less where that would lift the true peak above the
limit. The samples are decoded and resampled by ffmpeg, multiplied and added here, and encoded by ffmpeg."""
import dataclasses
import math
import os
import re
import tempfile

import numpy

from videoEdit import keyframes
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, ownRender
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import logAgain, requireAsLogged

# What goes into the key of every encoded sound: the rule by which a mix is put together.
mixRule = 1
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


@dataclasses.dataclass(frozen=True)
class Mixed:
  """A stretch of the mix: frames first to end - 1 of the timeline, the sample its first frame starts on, the sum
  as [sample, channel] in double precision before any loudness gain, the song's samples and its level on each (None
  without a song), the sum of each row's shots, and each shot's Voice."""
  first: int
  end: int
  start: int
  rate: int
  total: object
  song: object
  songLevel: object
  rows: dict
  voices: list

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

  def curve(self, values, firstFrame, first, end):
    """A keyframed value on the mix's samples first to end - 1: values[k] is its value on frame firstFrame + k, which
    holds on the sample that frame starts on, and between two frames' samples it goes evenly. One number where it
    stays the same."""
    if len(set(values)) == 1:
      return float(values[0])
    places = [self.sample(firstFrame + place) for place in range(len(values))]
    return numpy.interp(numpy.arange(first, end, dtype=numpy.float64), places, [float(value) for value in values])

  def ramp(self, first, end, low, high):
    """Per sample first to end - 1, how far it lies from sample low to sample high, held from 0 to 1; a step where
    the two are one sample."""
    samples = numpy.arange(first, end, dtype=numpy.float64)
    if high == low:
      return (samples >= low).astype(numpy.float64)
    return numpy.clip((samples - low) / (high - low), 0, 1)

  def levelOf(self, track, entry, first, end):
    """A shot's level on each of the mix's samples first to end - 1, which lie in its span: a number where it is
    the same on all of them."""
    sound, timeline = entry.sound, self.timeline
    low = entry.start - timeline.reach(entry)[0] - 1
    high = entry.end + timeline.reach(entry)[1] + 2
    gains = [own + ofTrack for own, ofTrack in zip(keyframes.valuesOver(sound.gain, low - entry.start, high - entry.start),
      keyframes.valuesOver(track.gain, low, high))]
    gain = self.curve(gains, low, first, end)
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

  def songLevel(self, first, end):
    """The song's level on each of the mix's samples first to end - 1: its gain, less how far it ducks."""
    timeline, ducking = self.timeline, self.timeline.ducking
    low = timeline.songStart + int(first * timeline.frameRate // self.rate) - 1
    high = timeline.songStart + int(end * timeline.frameRate // self.rate) + 2
    gain = self.curve(keyframes.valuesOver(timeline.songGain, low, high), low, first, end)
    duck = 0.0
    for entry in self.duckedUnder(first, end):
      fall = self.ramp(first, end, self.sample(entry.start - ducking.fall), self.sample(entry.start))
      rise = 1 - self.ramp(first, end, self.sample(entry.end), self.sample(entry.end + ducking.rise))
      duck = numpy.maximum(duck, float(ducking.amount) * numpy.minimum(fall, rise))
    return 10 ** ((gain - duck) / 20)

  def duckedUnder(self, first, end):
    """The shots the song ducks under on the mix's samples first to end - 1, or near enough to them to be falling
    or rising there."""
    ducking = self.timeline.ducking
    if ducking is None:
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

  def mixed(self, first, end, songPath, requireWhole=None, without=()):
    """A stretch of the mix, from frame first up to, not including, frame end. songPath is the song's checked file,
    None without a song. The shots numbered in `without` are left out, as a check leaves out those that cannot
    play."""
    start, stop = self.sample(first), self.sample(end)
    total = numpy.zeros((stop - start, channels), dtype=numpy.float64)
    song = songLevel = None
    if self.song is not None:
      audio = self.song.measured.audio
      requireMixable(audio, "the song")
      taken = (max(start, 0), min(stop, int(self.song.duration * self.rate)))
      song = numpy.zeros((stop - start, channels), dtype=numpy.float32)
      songLevel = self.songLevel(start, stop)
      if taken[0] < taken[1]:
        samples = self.decoded(songPath, audio, *taken)
        if len(samples) != taken[1] - taken[0]:
          raise MediaError(f"the song gave {len(samples)} samples from its sample {taken[0]} on where "
            f"{taken[1] - taken[0]} were asked for")
        song[taken[0] - start:taken[1] - start] = samples
        song *= songLevel[:, None] if isinstance(songLevel, numpy.ndarray) else numpy.float32(songLevel)
        total += song
    rows, voices = {}, []
    for track, entry in self.sounding:
      spanned = [self.sample(frame) for frame in self.span(entry)]
      low, high = max(spanned[0], start), min(spanned[1], stop)
      if entry.shot in without or low >= high:
        continue
      source, audio, _, _ = self.sourceOf(entry)
      row = rows.setdefault(self.rowOf(track), numpy.zeros((stop - start, channels), dtype=numpy.float32))
      level = self.levelOf(track, entry, low, high)
      if audio is None:
        voices.append(Voice(track, entry, self.rowOf(track), low, high, level, 0.0, "its source has no sound stream",
          self.framesWithout(low, high, 0, 0)))
        continue
      place = self.sourceSample(entry) - self.sample(entry.start)
      held = audio.duration * self.rate
      wanted = (max(low + place, 0), min(high + place, held.numerator // held.denominator))
      samples = numpy.zeros((high - low, channels), dtype=numpy.float32)
      if wanted[0] < wanted[1]:
        found = self.decoded(self.checkedPath(entry.activeTake.source, requireWhole), audio, *wanted)
        missing = wanted[1] - wanted[0] - len(found)
        allowed = resampledShortfall if audio.sampleRate != self.rate else 0
        if missing > allowed:
          raise MediaError(f"the sound of {entry.activeTake.source} gave {len(found)} samples from its sample "
            f"{wanted[0]} on where shot {entry.shot} needs {wanted[1] - wanted[0]} of those it was logged with")
        samples[wanted[0] - place - low:wanted[0] - place - low + len(found)] = found
      silent = None if samples.any() else "every sample of it is zero"
      samples *= level[:, None] if isinstance(level, numpy.ndarray) else numpy.float32(level)
      row[low - start:high - start] += samples
      total[low - start:high - start] += samples
      voices.append(Voice(track, entry, self.rowOf(track), low, high, level, float(numpy.abs(samples).max(initial=0)),
        silent, self.framesWithout(low, high, wanted[0] - place, wanted[1] - place)))
    return Mixed(first, end, start, self.rate, total, song, songLevel, rows, voices)

  def described(self, first, end):
    """What decides the samples of a stretch of the mix, from the project's files alone: no sound is read."""
    timeline = self.timeline
    start, stop = self.sample(first), self.sample(end)
    runs = lambda values: [[formatTime(value), count] for value, count in runsOf(values)]
    found = {"rate": self.rate, "frameRate": formatTime(timeline.frameRate), "songStart": timeline.songStart,
      "stretch": [first, end], "song": None, "shots": []}
    if self.song is not None:
      ducking = timeline.ducking
      found["song"] = {"content": self.song.measured.identity.sha256, "stream": self.song.measured.audio.stream,
        "gain": runs(keyframes.valuesOver(timeline.songGain, first - 1, end + 2)),
        "ducking": None if ducking is None else [formatTime(ducking.amount), ducking.fall, ducking.rise,
          [[entry.start, entry.end] for entry in self.duckedUnder(start, stop)]]}
    for track, entry in self.sounding:
      span = self.span(entry)
      if span[0] >= end or span[1] <= first:
        continue
      source, audio, sourceIn, soundStart = self.sourceOf(entry)
      into, out = self.neighbours(track, entry)
      found["shots"].append({"content": source.measured.identity.sha256, "stream": None if audio is None else audio.stream,
        "soundStart": None if audio is None else formatTime(soundStart), "sourceIn": formatTime(sourceIn),
        "frames": [entry.start, entry.end], "span": list(span),
        "gain": runs(keyframes.valuesOver(entry.sound.gain, span[0] - 1 - entry.start, span[1] + 2 - entry.start)),
        "trackGain": runs(keyframes.valuesOver(track.gain, span[0] - 1, span[1] + 2)),
        "fades": [entry.sound.fadeIn, entry.sound.fadeOut],
        "transitions": [None if transition is None else [transition.frames, transition.place, transition.easing]
          for transition in (into, out.transition if out else None)]})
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

  def normalising(self, integrated, truePeak, loudness):
    """What brings a mix of a measured loudness and true peak to a loudness target: the decibels every sample is
    changed by, whether the true peak limit held them back, and the loudness and true peak that follow."""
    if integrated is None:
      return {"gain": 0.0, "heldBackByTruePeak": False, "integratedLoudness": None, "truePeak": truePeak,
        "note": "the mix is too quiet or too short for a loudness to be measured, so it is left as it is"}
    wanted, room = float(loudness.target) - integrated, float(loudness.truePeak) - truePeak
    gain = round(min(wanted, room), 2)
    return {"gain": gain, "heldBackByTruePeak": room < wanted, "integratedLoudness": round(integrated + gain, 2),
      "truePeak": round(truePeak + gain, 2)}


def runsOf(values):
  """[(value, how many times in a row)] of a list."""
  runs = []
  for value in values:
    if runs and runs[-1][0] == value:
      runs[-1][1] += 1
    else:
      runs.append([value, 1])
  return runs
