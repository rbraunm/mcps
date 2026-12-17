"""Beats of a song measured with librosa on the song as ffmpeg decodes it. A beat tracker follows one pulse of the
music; which pulse is the beat, and which beat starts the bar, is for a listener to settle, so the measurements
that bear on both come back beside the beats."""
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


def decodeMono(tools, path, startFrame, endFrame):
  """The song's sound from one analysis frame up to another (to its end when None), as mono samples."""
  cut = f"atrim=start_sample={startFrame * analysisHop}" + (
    "" if endFrame is None else f":end_sample={endFrame * analysisHop}")
  pcm, _ = tools.runFFmpeg(["-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(analysisRate), "-af",
    cut, "-f", "f32le", "-"])
  return numpy.frombuffer(pcm, dtype=numpy.float32)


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


def analyse(tools, path, beatsPerBar, tempo, start, end):
  """Beat times of the song from start to end (its end when None), in seconds on the 10 ms grid, with the tempo
  they were tracked at and the evidence for tempo and bar start."""
  startFrame = gridFrame(start, "the start of a tracked stretch")
  endFrame = None if end is None else gridFrame(end, "the end of a tracked stretch")
  samples = decodeMono(tools, path, startFrame, endFrame)
  envelope = librosa.onset.onset_strength(y=samples, sr=analysisRate, hop_length=analysisHop)
  trackedTempo, tracked = librosa.beat.beat_track(onset_envelope=envelope, sr=analysisRate, hop_length=analysisHop,
    bpm=None if tempo is None else float(tempo))
  beatFrames = tracked - onsetLagFrames
  beatFrames = beatFrames[(beatFrames >= 0) & (beatFrames * analysisHop < len(samples))]
  if len(beatFrames) < beatsPerBar:
    raise MediaError(f"{len(beatFrames)} beats were found in {path} from {formatTime(start)}, fewer than one bar of "
      f"{beatsPerBar}")
  usedTempo = Fraction(str(round(float(numpy.atleast_1d(trackedTempo)[0]), 2))) if tempo is None else tempo
  return {"beats": [Fraction(startFrame + int(frame), framesPerSecond) for frame in beatFrames], "tempo": usedTempo,
    "tempoCandidates": tempoCandidates(envelope), "barPhaseAccents": barPhaseAccents(samples, beatFrames, beatsPerBar)}
