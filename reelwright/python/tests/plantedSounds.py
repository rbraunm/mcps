"""Sounds whose every hit and note is known, at 48000 samples a second."""
import numpy
from scipy import signal

rate = 48000


def both(samples):
  """A sound on both sides."""
  return numpy.stack([samples, samples], 1).astype(numpy.float32)


def noise(count, low, high, seed=1):
  band = signal.butter(4, (low, high), "bandpass", fs=rate, output="sos")
  return signal.sosfilt(band, numpy.random.default_rng(seed).normal(0, 1, count))


def drumKit(seconds, beatsPerMinute, first=0.4):
  """Kick and snare in turns, a beat apart, and a cymbal on every half beat."""
  time = numpy.arange(rate // 3) / rate
  kick = 0.7 * numpy.sin(2 * numpy.pi * (50 * time + 3 * (1 - numpy.exp(-40 * time)))) * numpy.exp(-16 * time)
  snare = 0.5 * noise(len(time), 200, 7000) * numpy.exp(-25 * time) + 0.3 * numpy.sin(2 * numpy.pi * 190 * time) * numpy.exp(-25 * time)
  cymbal = 0.25 * noise(len(time), 7000, 15000, 2) * numpy.exp(-60 * time)
  sound, beat = numpy.zeros(rate * seconds), 60 / beatsPerMinute
  for half in range(int((seconds - first) / beat * 2)):
    place = int((first + half * beat / 2) * rate)
    for hit in (cymbal, *([] if half % 2 else [kick if half % 4 == 0 else snare])):
      end = min(len(sound), place + len(hit))
      sound[place:end] += hit[:end - place]
  return sound


def tones(seconds, pitches):
  """Tones with their overtones, held all the way and swelling slowly."""
  time = numpy.arange(rate * seconds) / rate
  sound = sum(numpy.sin(2 * numpy.pi * pitch * overtone * time + place) / overtone ** 1.3 for place, pitch in enumerate(pitches) for overtone in range(1, 9))
  return 0.06 * sound * (1 + 0.3 * numpy.sin(numpy.pi * time))
