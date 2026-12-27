"""The words in a sound: what is said or sung with a time for every word and how sure it is, the laying of known words on
the sound, and how well they can be understood.

A recognizer writes down lines (it hears words well and their times badly); an aligner that knows the letters of
English then finds where each word's letters sound. Its sureness for a word is the mean probability it gives that
word's own letters where it laid them: near 1 where the word is plainly there, near 0 where another was sung or
nothing was. Words are looked for in the voice part, since what is hidden by drums is hidden from the recognizer too;
whether a listener can understand them is asked of the whole mix, by having it written down as well."""
import dataclasses
import difflib
import re

import numpy
from scipy import signal

from videoEdit.earMeasures import decibels
from videoEdit.modelRunner import models, runner
from videoEdit.perceivedMedia import soundRate

wordRule = 2
wordRate = 16000
sureFrom, doubtfulUnder = 0.8, 0.4
# The middles of the third octaves speech lies in, and how much each adds to understanding it (ANSI S3.5, table 3).
speechBands = (160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000)
speechWeights = numpy.array((0.0083, 0.0095, 0.0150, 0.0289, 0.0440, 0.0578, 0.0653, 0.0711, 0.0818, 0.0844, 0.0882, 0.0898, 0.0868, 0.0844,
  0.0771, 0.0527, 0.0364, 0.0185))


@dataclasses.dataclass
class Word:
  """A word with its place in seconds, None where nothing of it can be placed (a number in digits), and its line."""
  text: str
  start: float | None
  stop: float | None
  sureness: float
  line: int


def forModels(samples, rate):
  """A sound [sample, 2] as the models take it: one channel at a rate."""
  return signal.resample_poly(samples.mean(1), rate // 1000, soundRate // 1000).astype(numpy.float32)


def writtenDown(subject, kept, name, samples, language):
  """[{"start", "end", "text"}] of the lines a recognizer hears in a part of a subject's sound."""
  def make():
    return {}, runner.run(subject.tools, "transcribe", samples=forModels(samples(), wordRate), language=language)
  return [line for line in kept.get("words", {"rule": wordRule, "model": models["transcribe"]["revision"], "part": name, "language": language,
    "sound": subject.soundKey}, make)[1] if re.search(r"\w", line["text"])]


def laid(subject, kept, name, samples, texts, start=0.0, stop=None):
  """[Word] of lines of known words laid on a part of a subject's sound between two times."""
  words = [(word, line) for line, text in enumerate(texts) for word in text.split()]
  if not words:
    return []

  def make():
    whole = samples()
    end = len(whole) if stop is None else int(stop * soundRate)
    found = runner.run(subject.tools, "align", samples=forModels(whole[int(start * soundRate):end], wordRate),
      words=[re.sub(r"[^A-Za-z']", "", word) for word, _ in words])
    return {}, [None if one is None else [round(one[0] + start, 3), round(one[1] + start, 3), round(one[2], 3)] for one in found]
  placed = kept.get("words", {"rule": wordRule, "model": models["align"]["revision"], "part": name, "words": texts, "from": start, "to": stop,
    "sound": subject.soundKey}, make)[1]
  return [Word(word, None, None, 0.0, line) if place is None else Word(word, *place, line) for (word, line), place in zip(words, placed)]


def plain(text):
  return re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("’", "'")).split()


def heardOf(known, written):
  """(the share of known words that were heard, the words that were not or were heard as others): the two texts held
  against each other in their order."""
  known, written = plain(known), plain(written)
  if not known:
    return None, []
  matcher = difflib.SequenceMatcher(None, known, written, autojunk=False)
  same = sum(block.size for block in matcher.get_matching_blocks())
  missed = [(" ".join(known[a:b]), " ".join(written[c:d])) for kind, a, b, c, d in matcher.get_opcodes() if kind in ("replace", "delete")]
  return same / len(known), missed


def thirdOctaves(samples):
  """[tenth of a second, band] of the power of a sound [sample, 2] in the third octaves of speech."""
  middle = samples.mean(1).astype(numpy.float64)
  part = soundRate // 10
  count = max(1, len(middle) // part)
  found = []
  for centre in speechBands:
    band = signal.butter(3, (centre / 2 ** (1 / 6), centre * 2 ** (1 / 6)), "bandpass", fs=soundRate, output="sos")
    one = signal.sosfilt(band, middle)
    found.append((numpy.resize(one, count * part).reshape(count, part) ** 2).mean(1))
  return numpy.stack(found, 1)


def audibility(voice, rest):
  """[tenth of a second] of how much of a voice stands clear of what sounds with it, 0 to 1, as the speech intelligibility
  index counts it: per third octave from 15 decibels under the rest (nothing) to 15 over it (all), weighed by what
  the band adds to understanding. Under 0.45 many words are lost, over 0.75 nearly none."""
  above = decibels(voice) - decibels(rest)
  return (numpy.clip((above + 15) / 30, 0, 1) * speechWeights).sum(1) / speechWeights.sum()


def linesFrom(words, written):
  """[(start, stop, text, mean sureness)] of lines of words, by where the words were laid, or where the recognizer had
  the line when none of its words could be laid."""
  found = []
  for number, line in enumerate(written):
    placed = [word for word in words if word.line == number and word.start is not None]
    start, stop = (placed[0].start, placed[-1].stop) if placed else (line["start"], line["end"])
    found.append((start, stop, line["text"], float(numpy.mean([word.sureness for word in placed])) if placed else 0.0))
  return found
