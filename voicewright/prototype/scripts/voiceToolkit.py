import hashlib
import io
import zipfile
from pathlib import Path

import numpy as np
import parselmouth
import pyloudnorm
import scipy.signal as signal
import soundfile
from parselmouth.praat import call, run
from scipy.ndimage import minimum_filter1d

sampleRate = 48000
irFolder = Path("S:/Research/voicewright/effects/irs")
meter = pyloudnorm.Meter(sampleRate)


def decibels(gain):
  return 10 ** (gain / 20)


def filtered(audio, kind, frequency, order=4):
  return signal.sosfiltfilt(signal.butter(order, frequency, btype=kind, fs=sampleRate, output="sos"), audio)


def generatorFor(key):
  return np.random.default_rng(int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "little"))


def readMono(path):
  audio, rate = soundfile.read(path)
  if rate != sampleRate or audio.ndim != 1:
    raise ValueError(f"{path}: expected {sampleRate} Hz mono, got {rate} Hz with shape {audio.shape}")
  return audio


def loadImpulse(zipName, member):
  with zipfile.ZipFile(irFolder / zipName) as archive:
    data, rate = soundfile.read(io.BytesIO(archive.read(member)))
  omni = data[:, 0] if data.ndim > 1 else data
  if rate != sampleRate:
    omni = signal.resample_poly(omni, sampleRate // 1000, rate // 1000)
  start = int(np.argmax(np.abs(omni) > 0.1 * np.max(np.abs(omni))))
  omni = omni[max(0, start - 48):]
  return omni / np.sqrt(np.sum(omni ** 2))


def withDecay(impulse, seconds):
  times = np.arange(len(impulse)) / sampleRate
  shaped = impulse * np.exp(-6.91 * times / seconds)
  return shaped / np.sqrt(np.sum(shaped ** 2))


def trim(audio, thresholdDecibels=-50, pad=0.03):
  rms = np.sqrt(np.convolve(audio ** 2, np.ones(480) / 480, mode="same"))
  active = np.nonzero(rms > decibels(thresholdDecibels) * np.max(np.abs(audio)))[0]
  padding = int(pad * sampleRate)
  return audio[max(0, active[0] - padding):active[-1] + padding]


def toLoudness(audio, target):
  return pyloudnorm.normalize.loudness(audio, meter.integrated_loudness(audio), target)


def shiftVoice(audio, formantRatio, pitchSemitones, rangeFactor, durationFactor, floor, ceiling):
  sound = parselmouth.Sound(audio, sampling_frequency=sampleRate)
  pitch = call(sound, "To Pitch", 0.0, floor, ceiling)
  median = call(pitch, "Get quantile", 0, 0, 0.5, "Hertz")
  # Change gender draws from Praat's global RNG; unseeded, the same input renders differently each time.
  run("random_initializeWithSeedUnsafelyButPredictably(1)")
  shifted = call(sound, "Change gender", floor, ceiling, formantRatio, median * 2 ** (pitchSemitones / 12),
                 rangeFactor, durationFactor)
  run("random_initializeSafelyAndUnpredictably()")
  if shifted.sampling_frequency != sampleRate:
    raise ValueError(f"Change gender returned {shifted.sampling_frequency} Hz")
  return shifted.values[0]


def voicing(audio, floor, ceiling):
  sound = parselmouth.Sound(audio, sampling_frequency=sampleRate)
  pitch = call(sound, "To Pitch", 0.005, floor, ceiling)
  sampleTimes = np.arange(len(audio)) / sampleRate
  frequencies = pitch.selected_array["frequency"]
  isVoiced = np.interp(sampleTimes, pitch.xs(), (frequencies > 0).astype(float), left=0.0, right=0.0) > 0.5
  f0 = np.where(isVoiced, np.interp(sampleTimes, pitch.xs(), frequencies, left=0.0, right=0.0), 0.0)
  ramp = np.hanning(int(0.02 * sampleRate))
  voicedGate = np.clip(np.convolve(isVoiced.astype(float), ramp / ramp.sum(), mode="same"), 0, 1)
  rms = np.sqrt(np.convolve(audio ** 2, np.ones(480) / 480, mode="same"))
  isSpeech = rms > np.max(rms) * decibels(-35)
  unvoicedGate = np.clip(np.convolve((isSpeech & ~isVoiced).astype(float), ramp / ramp.sum(), mode="same"), 0, 1)
  return {"f0": f0, "halfPhase": np.pi * np.cumsum(f0) / sampleRate, "voicedGate": voicedGate,
          "unvoicedGate": unvoicedGate, "isSpeech": isSpeech}


def sibilantGate(audio, unvoicedGate, ratioThreshold=0.55):
  frequencies, times, spectrum = signal.stft(audio, sampleRate, nperseg=1024, noverlap=768)
  power = np.abs(spectrum) ** 2
  highRatio = power[frequencies >= 4000].sum(axis=0) / (power.sum(axis=0) + 1e-12)
  isSibilantFrame = np.interp(np.arange(len(audio)) / sampleRate, times, (highRatio > ratioThreshold).astype(float)) > 0.5
  ramp = np.hanning(int(0.02 * sampleRate))
  return np.clip(np.convolve(isSibilantFrame.astype(float), ramp / ramp.sum(), mode="same"), 0, 1) * unvoicedGate


def phrases(isSpeech, minimumGap=0.25):
  edges = np.diff(np.concatenate([[0], isSpeech.astype(int), [0]]))
  starts, ends = np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]
  merged = []
  for start, end in zip(starts, ends):
    if merged and start - merged[-1][1] < minimumGap * sampleRate:
      merged[-1][1] = end
    else:
      merged.append([start, end])
  return merged


def levelUnder(layer, reference, gate, relativeDecibels):
  layerRMS = np.sqrt(np.sum((layer * gate) ** 2) / np.sum(gate ** 2))
  referenceRMS = np.sqrt(np.sum((reference * gate) ** 2) / np.sum(gate ** 2))
  return layer * decibels(relativeDecibels) * referenceRMS / layerRMS


def envelopeDecibels(audio, attack, release):
  level = np.abs(audio)
  attackCoefficient, releaseCoefficient = np.exp(-1 / (attack * sampleRate)), np.exp(-1 / (release * sampleRate))
  envelope = np.empty_like(level)
  state = 0.0
  for index, value in enumerate(level):
    coefficient = attackCoefficient if value > state else releaseCoefficient
    state = coefficient * state + (1 - coefficient) * value
    envelope[index] = state
  return 20 * np.log10(envelope + 1e-9)


def space(dry, impulse, preDelay, wetDecibels, duckDecibels, highpass, lowpass):
  wet = signal.fftconvolve(np.concatenate([np.zeros(int(preDelay * sampleRate)), dry]), impulse)
  wet = filtered(filtered(wet, "highpass", highpass, 2), "lowpass", lowpass, 4)
  dry = np.concatenate([dry, np.zeros(len(wet) - len(dry))])
  dryLevel = envelopeDecibels(dry, 0.005, 0.25)
  amount = np.clip((dryLevel - (np.max(dryLevel) - 30)) / 30, 0, 1)
  return dry + wet * decibels(-duckDecibels * amount) * decibels(wetDecibels)


def truePeak(audio):
  return 20 * np.log10(np.max(np.abs(signal.resample_poly(audio, 4, 1))))


def limitTruePeak(audio, ceiling):
  peaks = np.abs(signal.resample_poly(audio, 4, 1))[:len(audio) * 4].reshape(-1, 4).max(axis=1)
  needed = np.minimum(1.0, decibels(ceiling) / np.maximum(peaks, 1e-9))
  lookahead = int(0.005 * sampleRate)
  held = minimum_filter1d(needed, 2 * lookahead + 1, origin=-lookahead)
  return audio * minimum_filter1d(np.convolve(held, np.ones(lookahead) / lookahead, mode="same"), lookahead)


def finish(audio, loudness, truePeakCeiling=-1.3):
  envelope = np.sqrt(np.convolve(audio ** 2, np.ones(2400) / 2400, mode="same"))
  audio = audio[:np.nonzero(envelope > np.max(envelope) * decibels(-60))[0][-1]].copy()
  fadeIn, fadeOut = int(0.005 * sampleRate), int(0.08 * sampleRate)
  audio[:fadeIn] *= 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, fadeIn))
  audio[-fadeOut:] *= 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fadeOut))
  return limitTruePeak(toLoudness(audio, loudness), truePeakCeiling)
