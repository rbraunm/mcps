"""A sound parted into voice, drums, bass and the rest by a model, and when each of them is there.

The parts of one sound add up to it but for a few percent of its level; they are kept on this machine by the content of the sound,
so a song is parted once. A part holds traces of the others, and a model makes up what was hidden: a thing found in a
part is held against the whole sound before it is told."""
import dataclasses

import numpy
from scipy import signal

from videoEdit import earMeasures
from videoEdit.earMeasures import decibels, heardBy, stepsASecond, stretchesOf
from videoEdit.modelRunner import models, runner
from videoEdit.perceivedMedia import soundRate

partRule = 1
partRate = 44100
partNames = ("drums", "bass", "other", "voice")
# A part is there while it is within thereWithin decibels of its own loud level and less than hiddenUnder below the whole.
thereWithin, hiddenUnder = 24.0, 26.0


@dataclasses.dataclass
class Parts:
  """The parts of a subject's sound: samples by name, [sample, 2] at soundRate, and each one's Heard."""
  subject: object
  kept: object
  samples: dict

  def heard(self, name):
    if not hasattr(self, "found"):
      self.found = {}
    if name not in self.found:
      self.found[name] = heardBy(self.subject, self.kept, f"part {name} {models['separate']['revision']} {partRule}", lambda: self.samples[name])
    return self.found[name]


def partsOf(subject, kept):
  """The Parts of a subject's sound."""
  def make():
    whole = signal.resample_poly(subject.sound(), partRate // 300, soundRate // 300, axis=0).astype(numpy.float32)
    found = runner.run(subject.tools, "separate", samples=whole)
    top = max(1.0, float(numpy.abs(found).max()))
    arrays = {}
    for name, part in zip(partNames, found):
      back = signal.resample_poly(part, soundRate // 300, partRate // 300, axis=0)[:len(subject.sound())]
      arrays[name] = numpy.round(back / top * 32767).astype(numpy.int16)
    return arrays, {"top": top}
  arrays, told = kept.get("parts", {"rule": partRule, "model": models["separate"]["revision"], "sound": subject.soundKey}, make)
  length = len(subject.sound())
  return Parts(subject, kept, {name: numpy.pad(arrays[name].astype(numpy.float32) / 32767 * told["top"], ((0, length - len(arrays[name])), (0, 0)))
    for name in partNames})


def presence(part, whole):
  """Whether a part is there, a flag a step: near its own loud level, and not so far under the whole sound that it is
  but a trace the parting left in it."""
  loud = part.momentary[part.momentary > earMeasures.silent]
  if len(loud) < stepsASecond // 2:
    return numpy.zeros(len(part), bool)
  usual = float(numpy.quantile(loud, 0.9))
  return (part.level > max(usual - thereWithin, -55)) & (part.momentary > whole.momentary - hiddenUnder)


def whenThere(part, whole, shortest=0.12, bridge=0.3):
  """[(start, stop)] in seconds of the stretches a part is there."""
  return stretchesOf(presence(part, whole), shortest=shortest, bridge=bridge)


def bandLevels(heard, first=0, end=None):
  """The mean level of each band of a stretch of steps, in decibels."""
  return decibels((10 ** (heard.spectrum[first:end] / 10)).mean(0))
