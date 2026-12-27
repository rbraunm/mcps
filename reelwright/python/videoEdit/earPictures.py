"""Pictures of a sound for an eye that has no ear beside it: everything that sounds on one axis of time (its wave and
loudness, its spectrum with the ranges named, its parts, hits, words, chords and sections), and which part holds which
range. The lanes are shared with the score of a whole cut (scorePicture.py)."""
import cv2
import numpy

from videoEdit.drawing import Pen, blank, faint, headed, ink, kept, line, quiet, ramp, series, serious, stacked, surface, warning
from videoEdit.earMeasures import bands, decibels, frequencies, spectrumOf, stepsASecond
from videoEdit.earParts import bandLevels, partNames
from videoEdit.earWords import sureFrom
from videoEdit.perceivedMedia import soundRate

labelWidth = 150
plotWidth = 1500
partColours = {"voice": series[1], "drums": series[0], "bass": series[2], "other": series[3]}
partLabels = {"voice": "voice", "drums": "drums", "bass": "bass", "other": "the rest"}


class Axis:
  """One axis of time under every lane of a picture: seconds start to stop over plotWidth pixels."""

  def __init__(self, pen, start, stop, width=plotWidth):
    self.pen, self.start, self.stop, self.width = pen, start, stop, width

  def x(self, time):
    return int(round((time - self.start) / (self.stop - self.start) * (self.width - 1)))

  @property
  def step(self):
    """The smallest even step of time whose labels do not run together."""
    return next(step for step in (0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1800, 3600, 1e9) if step * self.width / (self.stop - self.start) >= 70)

  def ticks(self):
    first = int(numpy.ceil(self.start / self.step - 1e-9))
    return [place * self.step for place in range(first, int((self.stop + 1e-9) / self.step) + 1)] if self.step < 1e9 else []

  def lane(self, height):
    """An empty lane with faint lines at the axis' ticks."""
    picture = blank(self.width, height)
    for tick in self.ticks():
      cv2.line(picture, (self.x(tick), 0), (self.x(tick), height), line, 1)
    return picture

  def labelled(self, picture, *texts, colours=None):
    """A lane with its name, and under it what its scale is, on the left."""
    band = blank(labelWidth, picture.shape[0])
    for place, text in enumerate(texts):
      if (place + 1) * 17 <= picture.shape[0] + 4:
        self.pen.write(band, self.pen.fitted(text, labelWidth - 8, 14 if place == 0 else 12), 6, 2 + place * 17, (colours or [ink] + [quiet] * 9)[place], 14 if place == 0 else 12)
    return numpy.hstack([band, picture])

  def times(self):
    picture = blank(self.width, 20)
    for tick in self.ticks():
      minutes, left = divmod(tick, 60)
      text = f"{int(minutes)}:{left:02.0f}" if self.step >= 1 else f"{int(minutes)}:{left:05.2f}"
      self.pen.write(picture, text, min(self.width - 44, max(0, self.x(tick) - 12)), 2, quiet, 13)
    return self.labelled(picture, "time")

  def filled(self, values, rate, low, high, colour, height, over=None):
    """A lane with a series filled from its floor: the most of each column; over is a second series as a line."""
    picture = self.lane(height)
    tops = self.columns(values, rate)
    for x, value in enumerate(tops):
      share = (value - low) / (high - low)
      if share > 0:
        top = height - 1 - int(min(1.0, share) * (height - 3))
        cv2.line(picture, (x, top), (x, height - 1), colour, 1)
    if over is not None:
      points = [(x, height - 1 - int(numpy.clip((value - low) / (high - low), 0, 1) * (height - 3))) for x, value in enumerate(self.columns(over, rate))]
      cv2.polylines(picture, [numpy.array(points, numpy.int32)], False, ink, 1, cv2.LINE_AA)
    return picture

  def columns(self, values, rate):
    """The greatest value of a series under each column."""
    edges = numpy.linspace(self.start * rate, self.stop * rate, self.width + 1)
    first = numpy.clip(edges[:-1].astype(int), 0, max(0, len(values) - 1))
    last = numpy.clip(numpy.maximum(edges[1:].astype(int), first + 1), 1, max(1, len(values)))
    if not len(values):
      return numpy.zeros(self.width)
    return numpy.array([values[one:other].max() if other > one else values[one] for one, other in zip(first, last)])

  def spans(self, spans, height=22, size=13):
    """A lane of named stretches: (start, stop, text, colour); a text that does not fit its box is cut short, one with no
    room at all is left out, and texts keep clear of one another."""
    picture = self.lane(height)
    taken = -1
    for start, stop, text, colour in spans:
      if stop <= self.start or start >= self.stop:
        continue
      left, right = max(0, self.x(start)), min(self.width - 1, self.x(stop))
      cv2.rectangle(picture, (left, 2), (max(left + 1, right - 2), height - 3), tuple(int(level * 0.45) for level in colour), -1)
      cv2.line(picture, (left, 1), (left, height - 2), colour, 2)
      room = right - left - 6
      if room > 14 and left > taken:
        self.pen.write(picture, self.pen.fitted(text, room, size), left + 4, 3, ink, size)
        taken = right - 6
    return picture

  def staggered(self, spans, rows=3, height=19, size=12):
    """Named moments whose names are longer than they last: each name starts at its moment, on the first of a few rows
    where there is room for it, and is cut short where the next in its row begins."""
    picture, taken = self.lane(rows * height), [-1] * rows
    placed = []
    for start, stop, text, colour in spans:
      if stop <= self.start or start >= self.stop:
        continue
      left = max(0, self.x(start))
      row = next((row for row in range(rows) if taken[row] <= left), int(numpy.argmin(taken)))
      taken[row] = left + self.pen.width(text, size) + 8
      placed.append((left, max(left + 2, min(self.width - 1, self.x(stop))), row, text, colour))
    for place, (left, right, row, text, colour) in enumerate(placed):
      following = min((other[0] for other in placed[place + 1:] if other[2] == row), default=self.width)
      top = row * height
      cv2.rectangle(picture, (left, top + height - 4), (right, top + height - 3), colour, -1)
      if following - left > 20:
        self.pen.write(picture, self.pen.fitted(text, following - left - 4, size), left + 2, top + 1, ink if colour != faint else quiet, size)
    return picture

  def marks(self, times, colour, height=16):
    picture = self.lane(height)
    for time in times:
      if self.start <= time < self.stop:
        cv2.line(picture, (self.x(time), 2), (self.x(time), height - 3), colour, 2)
    return picture


def spectrogram(axis, samples, height=230):
  """The spectrum over time, low at the bottom, each octave as high as the next, with the ranges a mixer names and the
  range of speech written on it."""
  begin, end = max(0, int(axis.start * soundRate)), min(len(samples), int(axis.stop * soundRate))
  power = spectrumOf(samples[begin:end])
  edges = numpy.geomspace(40, 16000, height + 1)
  places = numpy.searchsorted(frequencies, edges)
  rows = numpy.stack([power[:, low:max(low + 1, high)].mean(1) for low, high in zip(places, places[1:])], 1)
  # Lifted by 4 decibels an octave, as music falls off, so that the high sound is seen beside the low.
  level = decibels(rows, 1e-14) + 4 * numpy.log2(edges[:-1] / 1000)
  top = float(numpy.quantile(level, 0.999)) if level.size else 0.0
  columns = numpy.linspace(0, len(level), axis.width + 1).astype(int)
  picture = numpy.stack([level[low:max(low + 1, high)].max(0) for low, high in zip(columns, columns[1:])], 1)[::-1]
  shown = ramp((picture - top + 62) / 62)
  row = lambda hertz: int(height - numpy.log(hertz / 40) / numpy.log(400) * height)
  for name, low, high in bands[1:6]:
    y = row(low)
    cv2.line(shown, (0, y), (axis.width, y), faint, 1)
    axis.pen.onPlate(shown, f"{name} from {low} Hz", 4, y - 19, quiet, 12)
  for hertz in (300, 3400):
    y = row(hertz)
    for x in range(0, axis.width, 12):
      cv2.line(shown, (x, y), (x + 5, y), series[1], 1)
  axis.pen.onPlate(shown, "speech from here", axis.width - 128, row(300) - 19, series[1], 12)
  axis.pen.onPlate(shown, "to here", axis.width - 66, row(3400) + 3, series[1], 12)
  return shown


def wave(axis, samples, height=70):
  picture = axis.lane(height)
  level = numpy.abs(samples).max(1)
  for x, value in enumerate(axis.columns(level, soundRate)):
    size = int(min(1.0, value) * (height // 2 - 2))
    cv2.line(picture, (x, height // 2 - size), (x, height // 2 + size), serious if value > 1.0 else series[0], 1)
  return picture


def soundLanes(axis, ear, withSpectrum=True):
  """The lanes of what sounds, from the top: wave, loudness, spectrum, parts, hits, words, chords, sections, faults."""
  heard, music = ear.heard, ear.music()
  samples = ear.subject.sound()
  lanes = [axis.labelled(wave(axis, samples), "wave", "red: beyond", "full scale"),
    axis.labelled(axis.filled(heard.momentary, stepsASecond, -50, 0, series[0], 60, heard.shortTerm), "loudness", "-50 to 0 LUFS", "line: over 3 s")]
  if withSpectrum:
    lanes.append(axis.labelled(spectrogram(axis, samples), "spectrum", "40 Hz to", "16 kHz"))
  if ear.parts is not None:
    for name in ("voice", "other", "bass", "drums"):
      lanes.append(axis.labelled(axis.filled(ear.part(name).momentary, stepsASecond, -50, -5, partColours[name], 40), partLabels[name], "-50 to -5 LUFS"))
  for name, colour in (("kick", series[0]), ("snare", series[4]), ("cymbal", series[3])):
    if len(music.hits[name][0]):
      lanes.append(axis.labelled(axis.marks(music.hits[name][0], colour), name))
  if music.counts:
    period = 60 / music.counts[0]["beatsPerMinute"]
    beats = numpy.arange(music.counts[0]["phase"] % period, ear.heard.level.size / stepsASecond, period)
    picture = axis.marks(beats if period * axis.width / (axis.stop - axis.start) >= 6 else (), faint)
    if music.bars:
      bars = numpy.arange(music.bars[0]["first"], ear.heard.level.size / stepsASecond, period * music.bars[0]["beatsPerBar"])
      for bar in bars[(bars >= axis.start) & (bars < axis.stop)]:
        cv2.line(picture, (axis.x(bar), 0), (axis.x(bar), 15), ink, 2)
    lanes.append(axis.labelled(picture, f"beats at {music.counts[0]['beatsPerMinute']:g}"))
  if ear.words:
    dense = (axis.stop - axis.start) > 24
    spans = [(start, stop, text, series[1] if sure >= sureFrom else faint) for start, stop, text, sure in ear.lines()] if dense else \
      [(word.start, word.stop, word.text, series[1] if word.sureness >= sureFrom else faint) for word in ear.words if word.start is not None]
    lanes.append(axis.labelled(axis.staggered(spans) if dense else axis.spans(spans), "words", "grey: doubtful"))
  if music.chords:
    lanes.append(axis.labelled(axis.spans([(start, stop, name, series[2] if share > 0.45 else faint) for start, stop, name, share in music.chords]), "chords", "a guess"))
  if len(music.sections) > 1:
    lanes.append(axis.labelled(axis.spans([(start, stop, letter, series[(ord(letter) - 65) % 6]) for start, stop, letter in music.sections]), "sections"))
  if ear.faults:
    lanes.append(axis.labelled(axis.marks([fault.start for fault in ear.faults], warning), "faults"))
  return lanes


def soundSheet(context, ear, start, stop, name):
  """Everything that sounds in a stretch, a lane each, over one axis of time."""
  pen = Pen(context.tools)
  axis = Axis(pen, start, stop)
  sheet = stacked([axis.times(), *soundLanes(axis, ear), axis.times()], 3)
  notes = ["in the spectrum lighter is louder; each lane says on its left what it is and its scale"]
  return {"file": kept(context, ear.subject, name, headed(pen, sheet, f"what sounds in {ear.subject.name}", notes)), "shows": "all that sounds, on one axis of time"}


def balancePicture(context, ear, start, stop, name):
  """How loud each part is in each range over a stretch, beside the whole."""
  pen = Pen(context.tools)
  first, last = int(start * stepsASecond), max(int(start * stepsASecond) + 1, int(stop * stepsASecond))
  rows = [("everything", ear.heard, quiet)] + ([] if ear.parts is None else [(partLabels[part], ear.part(part), partColours[part]) for part in ("voice", "other", "bass", "drums")])
  levels = {label: bandLevels(heard, first, last) for label, heard, _ in rows}
  top = float(levels["everything"].max())
  cell, left = 170, 110
  picture = blank(left + cell * len(bands), 30 + 34 * len(rows))
  for place, (band, low, high) in enumerate(bands):
    pen.write(picture, band, left + place * cell + 4, 2, ink, 13)
    pen.write(picture, f"{low} to {high} Hz", left + place * cell + 4, 15, faint, 11)
  for row, (label, _, colour) in enumerate(rows):
    y = 34 + row * 34
    pen.write(picture, label, 6, y + 4, ink, 14)
    for place, level in enumerate(levels[label]):
      size = int(numpy.clip((level - top + 45) / 45, 0, 1) * (cell - 50))
      x = left + place * cell + 4
      cv2.rectangle(picture, (x, y), (x + max(1, size), y + 22), colour, -1)
      pen.write(picture, f"{level - top:.0f}", x + size + 5, y + 4, quiet, 13)
  return {"file": kept(context, ear.subject, name, headed(pen, picture, f"balance from {start:.2f} to {stop:.2f} s", ["decibels against the loudest range of the whole; the longest bar of a column covers "
    "the others there"])), "shows": "which part is loudest in which range"}
