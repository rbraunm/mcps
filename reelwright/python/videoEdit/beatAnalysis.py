"""Beats of a song measured with librosa on the song as ffmpeg decodes it. A beat tracker follows one pulse of the
music; which pulse is the beat, and which beat starts the bar, is for a listener to settle, so the measurements
that bear on both come back beside the beats. Time in a song counts from its first decoded sample."""
from fractions import Fraction

import librosa
import numpy

from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError

analysisRate = 48000
analysisHop = 480
framesPerSecond = analysisRate // analysisHop
# librosa places an onset one analysis frame after the click that causes it, measured on clicks set on frame centres.
onsetLagFrames = 1
# A stretch is tracked inside a window this much wider at each end: the song's own sound there, and silence where
# the song has none. Tracked alone, a stretch loses or misplaces the beat next to its ends, because the tracker has
# no run-in there and trims weak beats off the ends of what it is given. Measured on click tracks, with the same
# tempo either side, with another, and at the song's own start and end, three seconds make both ends exact.
windowPadFrames = 3 * framesPerSecond
lowBandHertz = 150
accentReachFrames = 3
tempoRange = (40, 240)
candidateCount = 5


def gridFrame(time, what):
  """A time as a whole number of 10 ms analysis frames, which is where a tracked stretch may start or end."""
  frame = time * framesPerSecond
  if frame.denominator != 1:
    raise ProjectError(f"{what} must fall on the 10 ms grid the beats are measured on, got {formatTime(time)}")
  return int(frame)


def decodeMono(tools, path, stream, duration, startFrame, endFrame):
  """The song's sound from one analysis frame up to another (to its end when None), as mono samples at the analysis
  rate. The sound is brought to that rate and numbered from its first sample before it is cut, so a frame is the same
  10 ms of the song whatever rate and start time the file has."""
  cut = f"atrim=start_sample={startFrame * analysisHop}" + (
    "" if endFrame is None else f":end_sample={endFrame * analysisHop}")
  pcm, _ = tools.runFFmpeg(["-i", path, "-map", f"0:{stream}", "-af", f"aresample={analysisRate},"
    f"aformat=sample_fmts=flt:channel_layouts=mono,asetpts=N/SR/TB,{cut}", "-f", "f32le", "-"])
  samples = numpy.frombuffer(pcm, dtype=numpy.float32)
  wanted = (duration * analysisRate if endFrame is None else endFrame * analysisHop) - startFrame * analysisHop
  # Resampling a whole song can end a fraction of a sample from its length at the analysis rate.
  if abs(len(samples) - wanted) >= 1:
    raise MediaError(f"{path} decoded to {len(samples)} samples from {formatTime(Fraction(startFrame, framesPerSecond))} "
      f"where {formatTime(Fraction(wanted))} were expected")
  return samples


def tempoCandidates(envelope):
  """The strongest repeat periods of the onsets as beats per minute, strongest first, each with its strength (the
  autocorrelation at that period, 1 being a perfect repeat)."""
  centred = envelope - envelope.mean()
  correlation = librosa.autocorrelate(centred)
  correlation = correlation / correlation[0]
  shortest, longest = (round(60 * framesPerSecond / tempo) for tempo in reversed(tempoRange))
  peaks = [lag for lag in range(shortest, min(longest, len(correlation) - 2) + 1)
    if correlation[lag - 1] < correlation[lag] >= correlation[lag + 1]]
  strongest = sorted(peaks, key=lambda lag: -correlation[lag])[:candidateCount]
  return [{"beatsPerMinute": round(60 * framesPerSecond / lag, 2), "strength": round(float(correlation[lag]), 3)}
    for lag in strongest]


def barPhaseAccents(samples, beatFrames, beatsPerBar):
  """For each place a bar could start among the first beatsPerBar beats, the mean rise in low-frequency energy at
  the beats that would then be downbeats."""
  spectrum = numpy.abs(librosa.stft(samples, n_fft=2048, hop_length=analysisHop))
  lowBand = spectrum[librosa.fft_frequencies(sr=analysisRate, n_fft=2048) < lowBandHertz].sum(axis=0)
  rise = numpy.maximum(0, numpy.diff(lowBand, prepend=lowBand[0]))
  accents = []
  for phase in range(beatsPerBar):
    downbeats = beatFrames[phase::beatsPerBar]
    accents.append(round(float(numpy.mean([rise[max(0, frame - accentReachFrames):frame + accentReachFrames + 1].max()
      for frame in downbeats])), 3))
  return accents


def beatsOnOnsets(envelope, beats, stretchStart, stretchEnd):
  """The tracked beats from the first to the last that stands on an onset: one whose onset is over half as strong
  as the median of the beats inside the stretch. The tracker lays beats on through silence, and those before the
  first and after the last onset are no beats. librosa's own rule for dropping them measures every beat against
  the root mean square of all, which a single onset far above the rest raises until no other beat passes: sound
  that starts out of silence on the song's first sample is such an onset, and a song of faint clicks over noise
  lost all its beats to it. The median does not move for one beat."""
  strengths = numpy.array([envelope[max(0, beat - accentReachFrames):beat + accentReachFrames + 1].max()
    for beat in beats])
  inside = strengths[(beats >= stretchStart) & (beats < stretchEnd)]
  if not len(inside):
    return beats[:0]
  standing = numpy.flatnonzero(strengths > numpy.median(inside) / 2)
  return beats[standing[0]:standing[-1] + 1] if len(standing) else beats[:0]


def analyse(tools, path, stream, duration, beatsPerBar, tempo, start, end):
  """Beat times of the song from start up to end (its end when None), in seconds on the 10 ms grid, with the tempo
  they were tracked at and the evidence for tempo and bar start. The tempo, when not given, and the evidence are
  those of the stretch alone; the beats are tracked in a window wider than the stretch and those inside it kept."""
  startFrame = gridFrame(start, "the start of a tracked stretch")
  endFrame = None if end is None else gridFrame(end, "the end of a tracked stretch")
  decodedFrom = max(0, startFrame - windowPadFrames)
  decodedTo = None if endFrame is None or (endFrame + windowPadFrames) * analysisHop >= duration * analysisRate \
    else endFrame + windowPadFrames
  decoded = decodeMono(tools, path, stream, duration, decodedFrom, decodedTo)
  stretchSamples = len(decoded) - (startFrame - decodedFrom) * analysisHop if endFrame is None \
    else (endFrame - startFrame) * analysisHop
  lead = (windowPadFrames - (startFrame - decodedFrom)) * analysisHop
  tail = windowPadFrames * analysisHop - (len(decoded) - (startFrame - decodedFrom) * analysisHop - stretchSamples)
  samples = numpy.concatenate([numpy.zeros(lead, numpy.float32), decoded, numpy.zeros(tail, numpy.float32)])
  envelope = librosa.onset.onset_strength(y=samples, sr=analysisRate, hop_length=analysisHop)
  # The stretch in the window: analysis frames windowPadFrames up to stretchEnd.
  stretchEnd = windowPadFrames + -(-stretchSamples // analysisHop)
  inside = envelope[windowPadFrames:stretchEnd]
  estimated = None if tempo is not None else librosa.feature.tempo(onset_envelope=inside, sr=analysisRate,
    hop_length=analysisHop)
  _, tracked = librosa.beat.beat_track(onset_envelope=envelope, sr=analysisRate, hop_length=analysisHop,
    bpm=estimated if tempo is None else float(tempo), trim=False)
  windowBeats = beatsOnOnsets(envelope, tracked, windowPadFrames, stretchEnd) - onsetLagFrames
  windowBeats = windowBeats[(windowBeats >= windowPadFrames) & (windowBeats < stretchEnd)
    & ((windowBeats - windowPadFrames) * analysisHop < stretchSamples)]
  if len(windowBeats) < beatsPerBar:
    raise MediaError(f"{len(windowBeats)} beats were found in {path} from {formatTime(start)}, fewer than one bar of "
      f"{beatsPerBar}")
  usedTempo = Fraction(str(round(float(numpy.atleast_1d(estimated)[0]), 2))) if tempo is None else tempo
  return {"beats": [Fraction(startFrame - windowPadFrames + int(frame), framesPerSecond) for frame in windowBeats],
    "tempo": usedTempo, "tempoCandidates": tempoCandidates(inside),
    "barPhaseAccents": barPhaseAccents(samples, windowBeats, beatsPerBar)}
