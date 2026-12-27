"""What a sound is, a hundred times a second and as a whole: how loud (as broadcasters measure it, ITU-R BS.1770), how it
is spread over low and high, how bright, how much starts in it, how wide it stands between the two sides; and the
faults a measurement can be sure or nearly sure of: samples beyond full scale, tops cut flat, clicks, holes, ends cut
short, hum, noise under it, sides that cancel each other, and a level that ducks with the drum.

Everything is worked out from samples [sample, 2] at soundRate, of which the first sounds at time 0. A step is hop
samples: value k of a series is about the time k * hop / soundRate."""
import dataclasses

import numpy
from scipy import ndimage, signal

from videoEdit.perceivedMedia import soundRate

hearRule = 1
hop = 480
stepsASecond = soundRate // hop
window = 2048
# (name, from, to) in hertz: the ranges a mixer speaks of.
bands = (("sub", 20, 60), ("bass", 60, 250), ("low mids", 250, 500), ("mids", 500, 2000), ("presence", 2000, 5000), ("treble", 5000, 10000),
  ("air", 10000, 20000))
speechRange = (200, 6300)
# The K weighting of BS.1770 at 48000 samples a second: a shelf for the head, and a high pass.
shelf = ((1.53512485958697, -2.69169618940638, 1.19839281085285), (1.0, -1.69065929318241, 0.73248077421585))
highPass = ((1.0, -2.0, 1.0), (1.0, -1.99004745483398, 0.99007225036621))
silent = -70.0


def decibels(power, least=1e-10):
  return 10 * numpy.log10(numpy.maximum(power, least))


def weighted(samples):
  """Samples through the K weighting, in double precision."""
  return signal.lfilter(*highPass, signal.lfilter(*shelf, samples.astype(numpy.float64), axis=0), axis=0)


def meanOver(values, reach):
  """The mean of the last `reach` steps at every step, the first ones over what there is."""
  total = numpy.concatenate([[0.0], numpy.cumsum(values)])
  ends = numpy.arange(1, len(values) + 1)
  starts = numpy.maximum(0, ends - reach)
  return (total[ends] - total[starts]) / (ends - starts)


def steps(values, reduce=numpy.mean):
  """A value a step of a value a sample, the last step over what there is."""
  count = -(-len(values) // hop)
  padded = numpy.pad(values, (0, count * hop - len(values)))
  return reduce(padded.reshape(count, hop), axis=1)


def powerOf(samples):
  """The K weighted power of the two sides together, a value a step."""
  return steps((weighted(samples) ** 2).sum(1))


def integrated(power):
  """The loudness of a whole sound in LUFS by BS.1770's two gates, None for one too quiet to measure."""
  block, stride = 4 * stepsASecond // 10, stepsASecond // 10
  if len(power) < block:
    return None
  blocks = numpy.array([power[place:place + block].mean() for place in range(0, len(power) - block + 1, stride)])
  loud = -0.691 + decibels(blocks)
  blocks = blocks[loud > silent]
  if not len(blocks):
    return None
  gate = -0.691 + decibels(blocks.mean()) - 10
  return float(-0.691 + decibels(blocks[-0.691 + decibels(blocks) > gate].mean()))


def truePeak(samples):
  """The greatest level between and on the samples in decibels of full scale: four times as many samples, near the
  greatest ones."""
  level = numpy.abs(samples)
  top = float(level.max(initial=0))
  if top == 0:
    return None
  # Only near a sample within 3 decibels of the greatest can the wave between two samples rise above all of them.
  near = numpy.flatnonzero(level.max(1) > 0.7 * top)
  best = top
  for place in numpy.unique(near // 4096)[:400]:
    piece = samples[max(0, place * 4096 - 64):(place + 1) * 4096 + 64]
    best = max(best, float(numpy.abs(signal.resample_poly(piece, 4, 1, axis=0)).max()))
  return 20 * numpy.log10(best)


@dataclasses.dataclass
class Heard:
  """The series of a sound, a value a step each: momentary (400 ms) and shortTerm (3 s) loudness in LUFS, level (LUFS
  of the step alone), spectrum [step, band] in decibels, bright (the frequency half the power lies below, in hertz),
  flat (0 for a tone to 1 for noise), onset [step, low, middle, high] of how much louder each range gets, alike (the
  correlation of the two sides), tilt (left less right in decibels); and of the whole integrated loudness, range and
  true peak."""
  momentary: numpy.ndarray
  shortTerm: numpy.ndarray
  level: numpy.ndarray
  spectrum: numpy.ndarray
  bright: numpy.ndarray
  flat: numpy.ndarray
  onset: numpy.ndarray
  alike: numpy.ndarray
  tilt: numpy.ndarray
  loudness: float | None
  loudnessRange: float
  peak: float | None

  def __len__(self):
    return len(self.level)


def spectrumOf(samples):
  """[step, frequency] of the power of the two sides' mean, a window centred on each step."""
  middle = samples.mean(1)
  count = -(-len(middle) // hop)
  padded = numpy.pad(middle, (window // 2, window // 2 + hop))
  shape = numpy.hanning(window).astype(numpy.float32)
  found = numpy.empty((count, window // 2 + 1), numpy.float32)
  views = numpy.lib.stride_tricks.sliding_window_view(padded, window)[::hop][:count]
  for place in range(0, count, 2048):
    found[place:place + 2048] = numpy.abs(numpy.fft.rfft(views[place:place + 2048] * shape, axis=1)) ** 2
  return found / (shape ** 2).sum() / window * 2


frequencies = numpy.fft.rfftfreq(window, 1 / soundRate)


def within(low, high):
  return (frequencies >= low) & (frequencies < high)


def heardOf(samples):
  """What is measured of a sound, step by step."""
  power = powerOf(samples)
  spectrum = spectrumOf(samples)
  banded = numpy.stack([spectrum[:, within(low, high)].sum(1) for _, low, high in bands], 1)
  audible = within(40, 16000)
  loudest = spectrum[:, audible]
  running = numpy.cumsum(loudest, 1)
  bright = frequencies[audible][numpy.minimum((running < 0.5 * running[:, -1:]).sum(1), audible.sum() - 1)]
  flat = numpy.exp(numpy.log(loudest + 1e-14).mean(1)) / (loudest.mean(1) + 1e-14)
  compressed = numpy.log1p(1e4 * spectrum)
  rise = numpy.maximum(0, compressed - ndimage.maximum_filter1d(numpy.pad(compressed, ((2, 0), (0, 0)))[:-2], 3, axis=1))
  onset = numpy.stack([rise[:, within(low, high)].mean(1) for low, high in ((30, 150), (150, 2500), (5000, 16000))], 1)
  left, right = samples[:, 0].astype(numpy.float64), samples[:, 1].astype(numpy.float64)
  reach = 10
  sides = [meanOver(steps(product), reach) for product in (left * left, right * right, left * right)]
  loud = sides[0] + sides[1] > 1e-9
  alike = numpy.where(loud, sides[2] / numpy.sqrt(numpy.maximum(sides[0] * sides[1], 1e-18)), 1.0)
  # A side that is silent is no likeness of the other: the sound stands on one side.
  tilt = numpy.where(loud, decibels(sides[0]) - decibels(sides[1]), 0.0)
  shortTerm = -0.691 + decibels(meanOver(power, 3 * stepsASecond))
  audibleTerm = shortTerm[3 * stepsASecond:]
  audibleTerm = audibleTerm[audibleTerm > silent]
  spread = 0.0
  if len(audibleTerm):
    gated = audibleTerm[audibleTerm > -0.691 + decibels((10 ** ((audibleTerm + 0.691) / 10)).mean()) - 20]
    spread = float(numpy.quantile(gated, 0.95) - numpy.quantile(gated, 0.10)) if len(gated) else 0.0
  return Heard(-0.691 + decibels(meanOver(power, 4 * stepsASecond // 10)), shortTerm, -0.691 + decibels(power), decibels(banded), bright,
    flat, onset, numpy.clip(alike, -1, 1), tilt, integrated(power), spread, truePeak(samples))


def heardBy(subject, kept, name="mix", samples=None):
  """The Heard of a subject's sound, or of a part of it (name says which), from this machine's folder or measured."""
  names = [field.name for field in dataclasses.fields(Heard)]

  def make():
    found = heardOf(subject.sound() if samples is None else samples())
    arrays = {field: getattr(found, field).astype(numpy.float32) for field in names[:9]}
    return arrays, {field: getattr(found, field) if getattr(found, field) is None else float(getattr(found, field)) for field in names[9:]}
  arrays, told = kept.get("ear", {"rule": hearRule, "part": name, "sound": subject.soundKey}, make)
  return Heard(**arrays, **told)


# --- faults ---

@dataclasses.dataclass
class Fault:
  """Something wrong in a sound from start to stop, in seconds; size is in the unit its text names."""
  name: str
  start: float
  stop: float
  size: float
  count: int = 1


def grouped(places, reach):
  """[(first, last, how many)] of places, those within reach of one another together."""
  groups = []
  for place in places:
    if groups and place - groups[-1][1] <= reach:
      groups[-1][1] = place
      groups[-1][2] += 1
    else:
      groups.append([place, place, 1])
  return groups


def oversOf(samples):
  """Samples beyond full scale, and tops cut flat: runs of at least 3 samples that lie within a thousandth of each other
  at a level the wave reaches again and again and never passes."""
  level = numpy.abs(samples)
  found = [Fault("over", first / soundRate, (last + 1) / soundRate, 20 * float(numpy.log10(level[first:last + 1].max())), count)
    for first, last, count in grouped(numpy.flatnonzero(level.max(1) > 1.0), soundRate // 2)]
  top = float(level.max(initial=0))
  if top > 0.05:
    for side in range(2):
      one = level[:, side]
      flat = (one > 0.98 * top) & (numpy.abs(numpy.diff(one, prepend=0)) < 0.001 * top) & (numpy.abs(numpy.diff(one, append=0)) < 0.001 * top)
      if flat.sum() >= 20:
        found += [Fault("flatTop", first / soundRate, (last + 1) / soundRate, 20 * float(numpy.log10(top)), count)
          for first, last, count in grouped(numpy.flatnonzero(flat), soundRate // 2) if count >= 6]
        break
  return found


def clicksOf(samples):
  """Clicks: moments of a few samples whose very high sound stands far above what is just before and just after. A drum
  or a consonant rings on after it starts, a click does not."""
  middle = samples.mean(1).astype(numpy.float64)
  sharp = numpy.abs(signal.sosfilt(signal.butter(4, 8000, "highpass", fs=soundRate, output="sos"), middle))
  reach = soundRate // 1000
  crest = ndimage.maximum_filter1d(sharp, reach)
  around, usual = (numpy.sqrt(numpy.maximum(0, ndimage.uniform_filter1d(sharp ** 2, span))) for span in (12 * reach, soundRate // 5))
  tops = numpy.flatnonzero((sharp == crest) & (sharp > 0.012) & (sharp > 2.6 * around) & (sharp > 7 * usual))
  found = []
  for top in tops:
    before, after = sharp[max(0, top - 10 * reach):max(0, top - 2 * reach)], sharp[top + 2 * reach:top + 10 * reach]
    if len(before) < 4 * reach or len(after) < 4 * reach:
      continue
    rest = max(float(numpy.sqrt((before ** 2).mean())), float(numpy.sqrt((after ** 2).mean())))
    if sharp[top] > 14 * rest:
      found.append(int(top))
  return [Fault("click", first / soundRate, (last + 1) / soundRate, 20 * float(numpy.log10(sharp[first:last + 1].max())), count)
    for first, last, count in grouped(found, soundRate // 20)]


def holesOf(samples):
  """Holes: stretches of nothing at all from 3 ms to half a second inside a sound; and ends cut short: a sound that is
  gone within 4 ms where nothing dies down so fast."""
  still = numpy.abs(samples).max(1) < 2e-5
  edges = numpy.flatnonzero(numpy.diff(numpy.concatenate([[False], still, [False]]).astype(int)))
  found = []
  loudness = lambda first, last: decibels(float((samples[max(0, first):max(0, last)].astype(numpy.float64) ** 2).mean())) if min(last, len(samples)) > max(0, first) else -100.0
  part = soundRate // 100
  for first, last in zip(edges[::2], edges[1::2]):
    before, after = loudness(first - 2 * part, first), loudness(last, last + 2 * part)
    if 0.003 * soundRate <= last - first <= soundRate // 2 and before > -45 and after > -45:
      found.append(Fault("hole", first / soundRate, last / soundRate, (last - first) * 1000 / soundRate))
  fine = soundRate // 1000 * 4
  count = len(samples) // fine
  short = decibels((samples[:count * fine].astype(numpy.float64) ** 2).mean(1).reshape(count, fine).mean(1))
  for place in numpy.flatnonzero((short[1:-13] > -38) & (short[2:-12] < short[1:-13] - 26)):
    before, after = short[max(0, place - 8):place + 2], short[place + 2:place + 14]
    if before.min() > -42 and after.max() < before.mean() - 24 and not any(abs(fault.start - (place + 2) * fine / soundRate) < 0.02 for fault in found):
      found.append(Fault("cutShort", (place + 1) * fine / soundRate, (place + 2) * fine / soundRate, float(before.mean() - after.mean())))
  return found


def faultsOf(samples, heard):
  """Every fault of a sound, in order of time; a click where a sound is cut off belongs to the cut."""
  holes = holesOf(samples)
  clicks = [click for click in clicksOf(samples) if all(abs(click.start - edge) > 0.02 for hole in holes for edge in (hole.start, hole.stop))]
  return sorted([*oversOf(samples), *clicks, *holes, *humOf(samples, heard), *phaseOf(samples, heard)], key=lambda fault: fault.start)


def quietParts(heard, share=0.25):
  """The steps on which a sound is quietest without being nothing."""
  there = heard.momentary > silent
  if there.sum() < stepsASecond:
    return numpy.zeros(len(heard), bool)
  return there & (heard.momentary <= numpy.quantile(heard.momentary[there], share))


def humOf(samples, heard):
  """Mains hum: lines at 50 or 60 hertz and at least two of their next four multiples that stand above what is beside
  them in the quietest quarter of the sound, where music does not hide them; its size in decibels of full scale."""
  middle, quiet = samples.mean(1), quietParts(heard)
  length = soundRate * 2
  blocks = [middle[start:start + length] for start in range(0, len(middle) - length + 1, length // 2)
    if quiet[start // hop:(start + length) // hop].mean() > 0.6]
  if not blocks:
    return []
  power = numpy.mean([numpy.abs(numpy.fft.rfft(block * numpy.hanning(length))) ** 2 for block in blocks[:60]], 0) / (length * 0.375) / length * 2
  for mains in (50, 60):
    stands = []
    for multiple in range(1, 6):
      centre = int(mains * multiple * length / soundRate)
      line = power[centre - 2:centre + 3].sum()
      beside = numpy.median(numpy.concatenate([power[centre - 24:centre - 6], power[centre + 7:centre + 25]])) * 5
      stands.append((decibels(line) - decibels(beside), line))
    strong = [line for above, line in stands if above > 14]
    size = float(decibels(sum(strong))) if strong else -100.0
    if stands[0][0] > 14 and len(strong) >= 3 and size > -75:
      return [Fault("hum", 0.0, len(middle) / soundRate, size, mains)]
  return []


def noiseOf(heard):
  """The noise a sound lies on: its loudness in the quietest parts where they are as good as noise, None where the sound
  is never quiet or its quiet is no noise."""
  quiet = quietParts(heard, 0.1)
  if quiet.sum() < stepsASecond // 2:
    return None
  level, flat = float(numpy.median(heard.level[quiet])), float(numpy.median(heard.flat[quiet]))
  return level if flat > 0.15 and level > silent and (heard.loudness or 0) - level > 6 else None


def phaseOf(samples, heard):
  """Stretches of at least half a second whose sides cancel: how many decibels are lost when both are played from one
  speaker; 0 to 3 is usual."""
  side = steps(((samples[:, 0].astype(numpy.float64) + samples[:, 1]) / 2) ** 2)
  both = steps((samples.astype(numpy.float64) ** 2).mean(1))
  reach = stepsASecond // 2
  lost = decibels(meanOver(both, reach)) - decibels(meanOver(side, reach))
  flags = (lost > 6) & (heard.momentary > -50)
  edges = numpy.flatnonzero(numpy.diff(numpy.concatenate([[False], flags, [False]]).astype(int)))
  return [Fault("cancels", max(0, first - reach // 2) / stepsASecond, last / stepsASecond, float(lost[first:last].max()))
    for first, last in zip(edges[::2], edges[1::2]) if last - first >= stepsASecond // 4]


def pumpingOf(heard, hits):
  """A level that ducks with the drum: how far the high sound falls after a low hit against where it stood before, as the
  middle of all hits, and on what share of them; None without enough hits. hits are seconds."""
  high = decibels((10 ** (heard.spectrum[:, 4:6] / 10)).sum(1))
  before, after = int(0.05 * stepsASecond), int(0.2 * stepsASecond)
  falls = []
  for hit in hits:
    place = int(hit * stepsASecond)
    if place - 2 * before < 0 or place + 2 * after > len(high):
      continue
    # The hit's own high sound is over within 40 ms; what is ducked comes back within a third of a second.
    falls.append(min(high[place - 2 * before:place - 1].mean(), high[place + after:place + 2 * after].mean()) - high[place + 4:place + 4 + before * 2].mean())
  if len(falls) < 12:
    return None
  return {"fall": float(numpy.median(falls)), "share": float((numpy.array(falls) > 1.5).mean()), "hits": len(falls)}


def reverberationOf(samples, heard):
  """How long a sound rings on after it stops, as the seconds its level takes to fall by 60 decibels, from the clean
  falls of 15 decibels in it; None with fewer than 4 of them."""
  middle = signal.sosfilt(signal.butter(2, (300, 6000), "bandpass", fs=soundRate, output="sos"), samples.mean(1).astype(numpy.float64))
  fine = soundRate // 200
  count = len(middle) // fine
  level = ndimage.uniform_filter1d(decibels((middle[:count * fine] ** 2).reshape(count, fine).mean(1), 1e-12), 5)
  slopes, place = [], 0
  while place < count - 30:
    run = place
    while run + 1 < count and level[run + 1] < level[run] + 0.4 and run - place < 400:
      run += 1
    fall = level[place] - level[run]
    if fall > 20 and level[place] > -45:
      start, end = place + int(numpy.argmax(level[place:run + 1] < level[place] - 3)), place + int(numpy.argmax(level[place:run + 1] < level[place] - 18))
      if end - start >= 4:
        slope, straight = numpy.polyfit(numpy.arange(start, end) / 200, level[start:end], 1)
        off = float(numpy.abs(level[start:end] - (slope * numpy.arange(start, end) / 200 + straight)).max())
        if slope < -5 and off < 2.5:
          slopes.append(-60 / slope)
    place = max(place + 1, run)
  return {"seconds": float(numpy.median(slopes)), "falls": len(slopes)} if len(slopes) >= 4 else None


def stretchesOf(flags, first=0.0, shortest=0.0, bridge=0.0):
  """[(start, stop)] in seconds of the runs of true flags a step each, gaps up to bridge seconds closed, runs under
  shortest seconds left out."""
  edges = numpy.flatnonzero(numpy.diff(numpy.concatenate([[False], flags, [False]]).astype(int)))
  runs = []
  for start, stop in zip(edges[::2], edges[1::2]):
    if runs and start - runs[-1][1] <= bridge * stepsASecond:
      runs[-1][1] = stop
    else:
      runs.append([start, stop])
  return [(first + start / stepsASecond, first + stop / stepsASecond) for start, stop in runs if stop - start >= shortest * stepsASecond]


def onsetsIn(strength, least=0.35, apart=0.05):
  """The steps at which something starts by a series of how much louder it gets: its peaks that stand above what is usual
  round them and above a share of its strong ones."""
  if len(strength) < 5 or strength.max() <= 0:
    return numpy.zeros(0, int)
  strong = float(numpy.quantile(strength, 0.995))
  near = ndimage.percentile_filter(strength, 60, size=stepsASecond // 2)
  peaks, _ = signal.find_peaks(strength, distance=max(1, int(apart * stepsASecond)), height=max(least * strong, 1e-3))
  return peaks[strength[peaks] > 1.8 * near[peaks] + 0.05 * strong]
