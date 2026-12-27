"""What is done to a sound: filters, dynamics, repairs, echo, and playing it at another speed or pitch.

A sound is worked on in pieces (heldSound.py), from its first sample to its last. What has a memory (a filter, a compressor)
carries it from piece to piece, and what looks about itself (a limiter, a noise reduction) reads the sound on both sides of its
piece, so no piece is heard in what comes out. The caller always hands over a whole sound, never a stretch of one, and cuts the
stretch out of what comes back, which is why a stretch rendered alone holds the very samples of the whole.

filtersMade maps each kind of filter to a function (sound, rate, level, setting) that gives a step: step(first, end) returns the
piece's samples and, of what moves a level, its gain in decibels on each. level(name, first, end) is a number of the filter on each
sample of a stretch, setting(name) one of its settings.

The equalizer is the state variable filter of trapezoidal integration (A. Simper, 2013), which stays stable however fast its
frequency moves. Levels are decibels of full scale, times seconds."""
import math

import numba
import numpy
import scipy.fft
import scipy.linalg
import scipy.ndimage

from videoEdit.heldSound import HeldSound, channels, ofPieces, pieceSize

compiled = numba.njit(cache=True, fastmath=False)
# The resonances whose filters in a row are one Butterworth filter of a slope in decibels an octave.
slopes = {12: (0.70710678,), 24: (0.54119610, 1.30656296), 48: (0.50979558, 0.60134489, 0.89997622, 2.56291545)}
modes = {"highPass": 0, "lowPass": 1, "bell": 2, "lowShelf": 3, "highShelf": 4, "notch": 5, "bandPass": 6}
silence = 1e-10
# A limiter looks this far ahead, and its gain moves no faster.
lookAhead = 0.004
blockSize, blockStep = 2048, 512
grainSeconds, searchSeconds = 0.05, 0.012
# Under this speed a retimed sound goes out: it stands still at 0.
standingSpeed = 0.05


def decibelsToLevel(decibels):
  return 10 ** (decibels / 20)


@compiled
def stateVariable(samples, mode, frequency, gain, resonance, rate, memory):
  out = numpy.empty_like(samples)
  for channel in range(samples.shape[1]):
    first, second = memory[channel]
    for place in range(samples.shape[0]):
      amplitude = 10 ** (gain[place] / 40)
      turn = math.tan(math.pi * min(frequency[place], 0.49 * rate) / rate)
      damping = 1 / resonance[place]
      if mode == 2:
        damping /= amplitude
      elif mode == 3:
        turn /= math.sqrt(amplitude)
      elif mode == 4:
        turn *= math.sqrt(amplitude)
      share = 1 / (1 + turn * (turn + damping))
      value = samples[place, channel]
      rest = value - second
      band = share * first + turn * share * rest
      low = second + turn * share * first + turn * turn * share * rest
      first, second = 2 * band - first, 2 * low - second
      if mode == 0:
        out[place, channel] = value - damping * band - low
      elif mode == 1:
        out[place, channel] = low
      elif mode == 2:
        out[place, channel] = value + damping * (amplitude * amplitude - 1) * band
      elif mode == 3:
        out[place, channel] = value + damping * (amplitude - 1) * band + (amplitude * amplitude - 1) * low
      elif mode == 4:
        out[place, channel] = amplitude * amplitude * value + damping * (1 - amplitude) * amplitude * band + (1 - amplitude * amplitude) * low
      elif mode == 5:
        out[place, channel] = value - damping * band
      else:
        out[place, channel] = damping * band
    memory[channel] = first, second
  return out


def band(rate, kind):
  """One band of an equalizer that goes on from piece to piece: on(samples, frequency, gain, resonance)."""
  memory = numpy.zeros((channels, 2))
  return lambda samples, frequency, gain, resonance: stateVariable(samples, modes[kind], frequency, gain, resonance, rate, memory)


@compiled
def envelope(level, rate, seconds, memory):
  """The level of a sound as its mean power over about this long, in decibels."""
  share, held, out = math.exp(-1 / (seconds * rate)), memory[0], numpy.empty(len(level))
  for place in range(len(level)):
    held = share * held + (1 - share) * level[place] * level[place]
    out[place] = 10 * math.log10(max(held, 1e-20))
  memory[0] = held
  return out


@compiled
def smoothed(target, attack, release, rate, memory):
  """A gain in decibels that falls to its target over the attack and rises over the release."""
  held, out = memory[0], numpy.empty(len(target))
  for place in range(len(target)):
    seconds = attack[place] if target[place] < held else release[place]
    share = math.exp(-1 / max(seconds * rate, 1.0))
    held = share * held + (1 - share) * target[place]
    out[place] = held
  memory[0] = held
  return out


@compiled
def gated(level, threshold, floor, attack, hold, release, rate, memory):
  """The gain of a gate in decibels: 0 while the level is over the threshold and for hold after it, else floor."""
  held, left, out = memory[0], memory[1], numpy.empty(len(level))
  for place in range(len(level)):
    if level[place] >= threshold[place]:
      left = hold[place] * rate
    isOpen = level[place] >= threshold[place] or left > 0
    left = max(0.0, left - 1)
    target = 0.0 if isOpen else floor[place]
    seconds = attack[place] if isOpen else release[place]
    share = math.exp(-1 / max(seconds * rate, 1.0))
    held = share * held + (1 - share) * target
    out[place] = held
  memory[0], memory[1] = held, left
  return out


def loudestOf(samples):
  return numpy.abs(samples).max(axis=1)


def equalizing(kind):
  def made(sound, rate, level, setting):
    own = band(rate, kind)
    return lambda first, end: (own(whole(sound, first, end), *(level(name, first, end) for name in ("frequency", "gain", "resonance"))), None)
  return made


def passing(kind):
  """A high pass or a low pass of a slope, as several bands in a row."""
  def made(sound, rate, level, setting):
    row = [(band(rate, kind), each) for each in slopes[int(setting("slope"))]]

    def step(first, end):
      samples, frequency = whole(sound, first, end), level("frequency", first, end)
      for own, resonance in row:
        samples = own(samples, frequency, numpy.zeros(end - first), numpy.full(end - first, resonance))
      return samples, None
    return step
  return made


def notched(sound, rate, level, setting):
  row = [band(rate, "notch") for _ in range(int(setting("harmonics")))]

  def step(first, end):
    samples, frequency, resonance = whole(sound, first, end), level("frequency", first, end), level("resonance", first, end)
    for harmonic, own in enumerate(row, 1):
      samples = own(samples, frequency * harmonic, numpy.zeros(end - first), resonance * harmonic)
    return samples, None
  return step


def whole(sound, first, end):
  return sound.read(first, end).astype(numpy.float64)


def turnedBy(samples, gain):
  return samples * decibelsToLevel(gain)[:, None]


def compressed(sound, rate, level, setting):
  """What lies over the threshold is brought down so that ratio decibels more in are one more out, over a knee."""
  heard, moved = numpy.zeros(1), numpy.zeros(1)

  def step(first, end):
    samples, knee = whole(sound, first, end), level("knee", first, end)
    over = envelope(loudestOf(samples), rate, 0.005, heard) + 3 - level("threshold", first, end)
    bent = numpy.where(over <= -knee / 2, 0, numpy.where(over >= knee / 2, over, (over + knee / 2) ** 2 / (2 * numpy.maximum(knee, 1e-9))))
    gain = smoothed(bent * (1 / level("ratio", first, end) - 1), level("attack", first, end), level("release", first, end), rate, moved)
    return turnedBy(samples, gain + level("makeup", first, end)), gain
  return step


def expanded(sound, rate, level, setting):
  """What lies under the threshold is brought further down: one decibel less in is ratio less out, at most floor."""
  heard, moved = numpy.zeros(1), numpy.zeros(1)

  def step(first, end):
    samples = whole(sound, first, end)
    under = numpy.minimum(envelope(loudestOf(samples), rate, 0.01, heard) + 3 - level("threshold", first, end), 0)
    gain = smoothed(numpy.maximum(under * (level("ratio", first, end) - 1), level("floor", first, end)), level("release", first, end),
      level("attack", first, end), rate, moved)
    return turnedBy(samples, gain), gain
  return step


def gateOver(sound, rate, level, setting):
  heard, moved = numpy.zeros(1), numpy.array([level("floor", 0, 1)[0], 0.0])

  def step(first, end):
    samples = whole(sound, first, end)
    gain = gated(envelope(loudestOf(samples), rate, 0.005, heard) + 3, *(level(name, first, end) for name in ("threshold", "floor", "attack", "hold",
      "release")), rate, moved)
    return turnedBy(samples, gain), gain
  return step


def deEssed(sound, rate, level, setting):
  """Hissing consonants brought down: what lies over the frequency is taken down by as much as it stands over the
  threshold, at most by most decibels, and all below it is left."""
  listening, turning, heard, moved = band(rate, "highPass"), band(rate, "highShelf"), numpy.zeros(1), numpy.zeros(1)

  def step(first, end):
    samples, frequency, flat = whole(sound, first, end), level("frequency", first, end), numpy.full(end - first, 0.70710678)
    high = listening(samples, frequency, numpy.zeros(end - first), flat)
    over = envelope(loudestOf(high), rate, 0.002, heard) + 3 - level("threshold", first, end)
    gain = smoothed(-numpy.clip(over, 0, level("most", first, end)), numpy.full(end - first, 0.001), numpy.full(end - first, 0.05), rate, moved)
    return turning(samples, frequency, gain, flat), gain
  return step


# What lies between samples is read through a windowed sine: this many samples to each side, and this many steps between two.
kernelReach, kernelSteps = 12, 512
kernelPlaces = numpy.arange(kernelReach * kernelSteps + 2) / kernelSteps
kernel = numpy.sinc(kernelPlaces) * numpy.where(kernelPlaces < kernelReach, numpy.i0(8 * numpy.sqrt(numpy.maximum(0, 1 - (kernelPlaces / kernelReach) ** 2))) / numpy.i0(8.0), 0)
quarters = numpy.array([[kernel[int(abs(step - part / 4) * kernelSteps + 0.5)] for step in range(1 - kernelReach, kernelReach + 1)] for part in (1, 2, 3)])


@compiled
def truePeaks(samples, first, end, least):
  """The peak of the curve through each of the samples first to end - 1, by three more between each two; no nearer than the samples
  themselves where nothing about them comes to a third of least."""
  out, reach, count, channels = numpy.empty(end - first), quarters.shape[1] // 2, samples.shape[0], samples.shape[1]
  loud = -10 * reach
  for place in range(max(0, first - reach), min(count, first + reach)):
    for channel in range(channels):
      if abs(samples[place, channel]) * 3 > least:
        loud = place
  for place in range(first, end):
    peak = 0.0
    for channel in range(channels):
      peak = max(peak, abs(samples[place, channel]))
      if place + reach < count and abs(samples[place + reach, channel]) * 3 > least:
        loud = place + reach
    if place - loud <= 2 * reach and place - reach >= 0 and place + reach < count:
      for channel in range(channels):
        for part in range(3):
          total = 0.0
          for step in range(2 * reach):
            total += quarters[part, step] * samples[place + 1 - reach + step, channel]
          peak = max(peak, abs(total))
    out[place - first] = peak
  # A peak between two samples needs the gain on both of them.
  for place in range(len(out) - 1, 0, -1):
    out[place] = max(out[place], out[place - 1])
  return out


@compiled
def smoothedOver(held, window):
  """A gain averaged under a window, 1 wherever all under it is 1."""
  out, reach, low = numpy.ones(len(held) - len(window) + 1), len(window), -1
  for place in range(reach - 1):
    if held[place] < 1:
      low = place
  for place in range(len(out)):
    if held[place + reach - 1] < 1:
      low = place + reach - 1
    if low >= place:
      total = 0.0
      for step in range(reach):
        total += held[place + step] * window[step]
      out[place] = total
  return out


@compiled
def released(gain, share, memory):
  held = memory[0]
  for place in range(len(gain)):
    held = min(gain[place], 1 - (1 - held) * share[place])
    gain[place] = held
  memory[0] = held
  return gain


def limited(sound, rate, level, setting):
  """No true peak over the ceiling: the gain each peak needs is reached before it comes and let go of over the release."""
  reach, count, context = max(1, int(lookAhead * rate)), len(sound), 64
  window = numpy.hanning(2 * reach + 3)[1:-1]
  window, memory, kept = window / window.sum(), numpy.ones(1), numpy.zeros(0)

  def needed(first, end):
    ceiling = decibelsToLevel(level("ceiling", first, end))
    peaks = truePeaks(whole(sound, first - context, end + context), context, end - first + context, ceiling.min())
    return numpy.minimum(1, ceiling / numpy.maximum(peaks, silence))

  def step(first, end):
    nonlocal kept
    begin, stop = first + reach if first else 0, min(end + reach, count)
    if begin < stop:
      low, high = max(0, begin - reach), min(count, stop + reach)
      least = scipy.ndimage.minimum_filter1d(needed(low, high), 2 * reach + 1, mode="nearest")[begin - low:stop - low]
      kept = numpy.concatenate([kept, released(least, numpy.exp(-1 / numpy.maximum(level("release", begin, stop) * rate, 1)), memory)])
    # kept holds the gains from reach samples before the piece, or from the sound's first, to reach after it, or to its last.
    held = numpy.pad(kept, (reach - min(first, reach), reach - (stop - end)), mode="edge")
    kept = kept[-(stop - end + reach):]
    samples = whole(sound, first, end)
    if held.min() >= 1:
      return samples, numpy.zeros(end - first)
    gain = smoothedOver(held, window)
    return samples * gain[:, None], 20 * numpy.log10(gain)
  return step


def driven(sound, rate, level, setting):
  """A soft overload: louder into a curve that bends towards full scale, and as loud as before for a quiet sound."""
  def step(first, end):
    push = decibelsToLevel(level("amount", first, end))[:, None]
    return numpy.tanh(whole(sound, first, end) * push) / push, None
  return step


def raised(sound, rate, level, setting):
  return lambda first, end: (turnedBy(whole(sound, first, end), level("amount", first, end)), None)


def widened(sound, rate, level, setting):
  def step(first, end):
    samples = whole(sound, first, end)
    middle, side = samples.mean(axis=1), (samples[:, 0] - samples[:, 1]) / 2 * level("amount", first, end)
    return numpy.stack([middle + side, middle - side], axis=1), None
  return step


@compiled
def repeated(samples, rate, delay, feedback, wet, frequency, held, dull, origin):
  """Repeats after delay seconds, each feedback times the one before and duller above the frequency."""
  count, channels = samples.shape
  longest, out = len(held), numpy.empty_like(samples)
  for place in range(count):
    back = min(max(delay[place] * rate, 1.0), longest - 3.0)
    whole = int(back)
    part = back - whole
    share = 1 - math.exp(-2 * math.pi * min(frequency[place], 0.49 * rate) / rate)
    for channel in range(channels):
      earlier = held[(origin + place - whole) % longest, channel] * (1 - part) + held[(origin + place - whole - 1) % longest, channel] * part
      dull[channel] += share * (earlier - dull[channel])
      out[place, channel] = samples[place, channel] + wet[place] * dull[channel]
      held[(origin + place) % longest, channel] = samples[place, channel] + feedback[place] * dull[channel]
  return out


def blocks(count):
  """How a sound is parted for its spectrum: whole blocks, with half a one of silence before and after."""
  return max(1, -(-(count + blockSize) // blockStep))


def spectra(samples):
  """[block, bin, channel] of a sound, each block under a sine window."""
  count, window = len(samples), numpy.sin(math.pi * (numpy.arange(blockSize) + 0.5) / blockSize)
  padded = numpy.zeros((blocks(count) * blockStep + blockSize, samples.shape[1]))
  padded[blockSize // 2:blockSize // 2 + count] = samples
  parts = numpy.lib.stride_tricks.sliding_window_view(padded, blockSize, axis=0)[::blockStep][:blocks(count)]
  return scipy.fft.rfft(parts * window, axis=2, workers=4).transpose(0, 2, 1)


def fromSpectra(found, count):
  window = numpy.sin(math.pi * (numpy.arange(blockSize) + 0.5) / blockSize)
  parts = scipy.fft.irfft(found.transpose(0, 2, 1), blockSize, axis=2, workers=4) * window
  out = numpy.zeros((found.shape[0] * blockStep + blockSize, found.shape[2]))
  weight = numpy.zeros(len(out))
  for place in range(found.shape[0]):
    out[place * blockStep:place * blockStep + blockSize] += parts[place].T
    weight[place * blockStep:place * blockStep + blockSize] += window * window
  middle = slice(blockSize // 2, blockSize // 2 + count)
  return out[middle] / weight[middle, None]


def powersOf(sound):
  """[block, bin] of the power of a sound's spectra, a piece at a time."""
  for first in range(0, blocks(len(sound)) * blockStep, pieceSize):
    count = min(pieceSize // blockStep, blocks(len(sound)) - first // blockStep)
    # Half a block more on both sides, so that the blocks lie where those of the whole do.
    begin = max(0, first - blockSize)
    found = spectra(whole(sound, begin, min(len(sound), first + pieceSize + blockSize)))[(first - begin) // blockStep:][:count]
    yield (numpy.abs(found) ** 2).mean(axis=2)


def noiseOf(sound):
  """The power of a steady noise in every bin: that of the quietest tenth of a sound's blocks, or of all of a stretch that is
  nothing but noise."""
  loud = numpy.concatenate([power.sum(axis=1) for power in powersOf(sound)])
  told = slice(1, -1) if len(loud) > 4 else slice(None)
  chosen = numpy.zeros(len(loud), dtype=bool)
  chosen[told] = (loud[told] <= numpy.quantile(loud[told], 0.1)) | (loud[told] <= 1.5 * loud[told].min())
  summed, at = numpy.zeros(blockSize // 2 + 1), 0
  for power in powersOf(sound):
    summed += power[chosen[at:at + len(power)]].sum(axis=0)
    at += len(power)
  return summed / chosen.sum()


def denoised(sound, rate, level, setting):
  """A steady noise taken down by amount decibels at most: each bin of each block by how far it stands above the noise, the gain
  held together over neighbouring blocks and bins so that no single one twitters. The setting noise is what noiseOf learnt."""
  noise, margin = setting("noise"), 8 * blockSize

  def step(first, end):
    begin, stop = max(0, first - margin), min(len(sound), end + margin)
    found = spectra(whole(sound, begin, stop))
    power, amount = (numpy.abs(found) ** 2).mean(axis=2), level("amount", begin, stop)
    least = decibelsToLevel(-amount[numpy.clip(numpy.arange(len(found)) * blockStep, 0, stop - begin - 1)])[:, None]
    over = scipy.ndimage.uniform_filter(power, (5, 3), mode="nearest") / numpy.maximum(noise, 1e-20)
    gain = numpy.clip(1 - 2.5 / numpy.maximum(over, 1e-9), 0, 1)
    gain = scipy.ndimage.uniform_filter(scipy.ndimage.maximum_filter1d(gain, 3, axis=0, mode="nearest"), (3, 3), mode="nearest")
    return fromSpectra(found * numpy.maximum(gain, least)[..., None], stop - begin)[first - begin:end - begin], None
  return step


def bridged(channel, flags, order=32):
  """A channel with the flagged samples put in anew from those around them: the values that a predictor learnt from the
  neighbourhood errs least on (S. Godsill and P. Rayner's least squares interpolation)."""
  out, edges = channel.copy(), numpy.flatnonzero(numpy.diff(numpy.concatenate([[0], flags.astype(numpy.int8), [0]])))
  for first, end in zip(edges[::2], edges[1::2]):
    low, high = max(0, first - 8 * order), min(len(channel), end + 8 * order)
    near, missing = out[low:high].copy(), numpy.arange(first - low, end - low)
    near[missing] = numpy.interp(missing, [first - low - 1, end - low], [near[max(0, first - low - 1)], near[min(len(near) - 1, end - low)]])
    if len(near) < 4 * order or end - first > 6 * order:
      out[first:end] = near[missing]
      continue
    for _ in range(3):
      power = numpy.correlate(near, near, mode="full")[len(near) - 1:len(near) + order]
      if power[0] < 1e-14:
        break
      power[0] *= 1 + 1e-6
      row = numpy.concatenate([[1.0], -scipy.linalg.solve_toeplitz(power[:-1], power[1:])])
      spread = numpy.zeros((len(near) - order, len(near)))
      for place in range(order + 1):
        spread[numpy.arange(len(near) - order), numpy.arange(len(near) - order) + order - place] = row[place]
      known = numpy.ones(len(near), dtype=bool)
      known[missing] = False
      solved = numpy.linalg.lstsq(spread[:, missing], -spread[:, known] @ near[known], rcond=None)[0]
      near[missing] = solved
    out[first:end] = near[missing]
  return out


def clicksIn(samples, sensitivity):
  """The samples that stand out of what surrounds them as no sound does: of a sound differentiated twice, sensitivity from 0 to 1
  lowering how far they have to."""
  bent = numpy.abs(numpy.diff(samples, 2, axis=0, prepend=samples[:1], append=samples[-1:]))
  usual = numpy.stack([scipy.ndimage.median_filter(channel, 601, mode="nearest") for channel in bent.T], axis=1)
  limit = 12 + (1 - sensitivity) * 60
  return scipy.ndimage.binary_dilation((bent > limit * usual + 1e-3), structure=numpy.ones((5, 1)))


def risesIn(flags, first, end):
  """How many runs of flagged samples begin on samples first to end - 1."""
  return int(numpy.count_nonzero(flags[first:end] & ~numpy.concatenate([[False], flags])[first:end]))


# A repair reads this many samples more on both sides of its piece.
repairMargin = 4096


def aboutPieces(sound):
  """(a piece with the margin a repair reads about it, where the piece begins in it, where it ends)."""
  for first, end in sound.bounds():
    begin = max(0, first - repairMargin)
    yield whole(sound, begin, min(len(sound), end + repairMargin)), first - begin, end - begin


def clicksOf(sound, sensitivity):
  """How many clicks there are."""
  return sum(risesIn(clicksIn(samples, sensitivity).any(axis=1), first, end) for samples, first, end in aboutPieces(sound))


def declicked(sound, rate, level, setting):
  sensitivity = float(setting("sensitivity"))

  def step(first, end):
    begin = max(0, first - repairMargin)
    samples = whole(sound, begin, min(len(sound), end + repairMargin))
    flags = clicksIn(samples, sensitivity)
    step.found["clicks"] += risesIn(flags.any(axis=1), first - begin, end - begin)
    return numpy.stack([bridged(samples[:, channel], flags[:, channel]) if flags[:, channel].any() else samples[:, channel]
      for channel in range(samples.shape[1])], axis=1)[first - begin:end - begin], None
  step.found = {"clicks": 0}
  return step


def cutOffLevel(sound):
  """The level a recording was cut off at: just under the sound's own top where that is reached again and again, or None."""
  top = max((float(numpy.abs(piece).max(initial=0)) for piece in sound.pieces()), default=0.0)
  if top < 0.1 or sum(int(numpy.count_nonzero(numpy.abs(piece) >= 0.999 * top)) for piece in sound.pieces()) < 6:
    return None
  return 0.997 * top


def clippedIn(samples, level):
  """The runs of three samples or more that lie flat at or over a level."""
  return scipy.ndimage.binary_opening(numpy.abs(samples) >= level, structure=numpy.ones((3, 1)))


def cutOffPeaksOf(sound):
  """How many peaks were cut off."""
  level = cutOffLevel(sound)
  return 0 if level is None else sum(risesIn(clippedIn(samples, level).any(axis=1), first, end) for samples, first, end in aboutPieces(sound))


def arched(channel, flat):
  """A channel with every flat run drawn as the arc that goes on from the sound on both its sides at its slope there."""
  out, edges = channel.copy(), numpy.flatnonzero(numpy.diff(numpy.concatenate([[0], flat.astype(numpy.int8), [0]])))
  for first, end in zip(edges[::2], edges[1::2]):
    if first < 3 or end > len(channel) - 3:
      continue
    span = end - first + 1
    went, goes = 1.5 * channel[first - 1] - 2 * channel[first - 2] + 0.5 * channel[first - 3], -1.5 * channel[end] + 2 * channel[end + 1] - 0.5 * channel[end + 2]
    share = numpy.arange(1, span) / span
    out[first:end] = ((1 + 2 * share) * (1 - share) ** 2 * channel[first - 1] + share * (1 - share) ** 2 * span * went
      + share ** 2 * (3 - 2 * share) * channel[end] + share ** 2 * (share - 1) * span * goes)
  return out


def declipped(sound, rate, level, setting):
  """Peaks that a recording cut off, drawn anew over the flat; they stand higher than the flat did."""
  stated = setting("level")
  top = cutOffLevel(sound) if stated is None else 10 ** (float(stated) / 20)

  def step(first, end):
    if top is None:
      return whole(sound, first, end), None
    begin = max(0, first - repairMargin)
    samples, drawn = whole(sound, begin, min(len(sound), end + repairMargin)), []
    flags = clippedIn(samples, top)
    for channel in range(samples.shape[1]):
      own, flat = samples[:, channel], flags[:, channel]
      # What was cut off lay beyond the flat, never under it.
      drawn.append(numpy.where(flat, numpy.sign(own) * numpy.maximum(numpy.abs(arched(own, flat)), numpy.abs(own)), own))
    step.found["peaksDrawnAnew"] += risesIn(flags.any(axis=1), first - begin, end - begin)
    return numpy.stack(drawn, axis=1)[first - begin:end - begin], None
  step.found = {"peaksDrawnAnew": 0}
  return step


def echoed(sound, rate, level, setting):
  held, dull = numpy.zeros((int(4 * rate) + 4, channels)), numpy.zeros(channels)
  return lambda first, end: (repeated(whole(sound, first, end), rate, level("delay", first, end), level("feedback", first, end),
    decibelsToLevel(level("wet", first, end)), level("frequency", first, end), held, dull, first), None)


@compiled
def between(samples, place, channel, pace):
  """The sound at a place between samples, silence beyond its ends; what a pace over 1 would fold back into hearing left out."""
  whole = math.floor(place)
  if pace <= 1 and place == whole:
    return samples[whole, channel] if 0 <= whole < samples.shape[0] else 0.0
  share, total, weight = 1 / min(max(pace, 1.0), 8.0), 0.0, 0.0
  reach = int(kernelReach / share)
  for at in range(whole - reach + 1, whole + reach + 1):
    step = abs(at - place) * share * kernelSteps
    under = int(step)
    if under < len(kernel) - 1:
      own = kernel[under] + (step - under) * (kernel[under + 1] - kernel[under])
      weight += own
      if 0 <= at < samples.shape[0]:
        total += own * samples[at, channel]
  return total / weight


@compiled
def readAt(samples, places, pace):
  """A sound read at places of it, one a sample, which carries its pitch along."""
  out = numpy.empty((len(places), samples.shape[1]))
  for place in range(len(places)):
    for channel in range(samples.shape[1]):
      out[place, channel] = between(samples, places[place], channel, pace[place])
  return out


@compiled
def alikeness(samples, start, own, wanted, stride):
  """How well a sound read from start on goes on like the one wanted, by every stride-th sample."""
  alike = power = 0.0
  for step in range(0, len(wanted), stride):
    at = math.floor(start + step * own + 0.5)
    if 0 <= at < samples.shape[0]:
      for channel in range(samples.shape[1]):
        here = samples[at, channel]
        alike += here * wanted[step, channel]
        power += here * here
  return alike / math.sqrt(power + 1e-9)


@compiled
def grainsLaid(samples, origin, places, pace, placed, first, stop, count, half, search, begun, former, out):
  """Lays the grains first to stop - 1 of a sound into out, whose first sample is the first of the grain first. samples begin at the
  place origin, places and pace at the sample placed; begun and former are where and how the grain before was read. Each grain is read
  at its own pace and laid over half of the one before, beginning where it goes on from that best, within search of its place."""
  channels, grain = samples.shape[1], 2 * half
  window, before = numpy.empty(grain), numpy.zeros((half, channels))
  for place in range(grain):
    window[place] = 0.5 - 0.5 * math.cos(2 * math.pi * place / grain)
  for number in range(first, stop):
    begin = number * half
    middle = min(max(begin + half, 0), count - 1)
    own = pace[middle - placed]
    wanted = places[middle - placed] - half * own - origin
    start = wanted
    if number >= 0:
      went = begun - origin + half * former
      for step in range(half):
        at = math.floor(went + step * former + 0.5)
        for channel in range(channels):
          before[step, channel] = samples[at, channel] if 0 <= at < samples.shape[0] else 0.0
      best = -1e300
      for coarse in range(-search, search + 1, 4):
        told = alikeness(samples, wanted + coarse, own, before, 8)
        if told > best:
          best, start = told, wanted + coarse
      rough, best = start, -1e300
      for fine in range(-3, 4):
        told = alikeness(samples, rough + fine, own, before, 1)
        if told > best:
          best, start = told, rough + fine
    if own == 1.0:
      start = math.floor(start + 0.5)
    for step in range(grain):
      for channel in range(channels):
        out[(number - first) * half + step, channel] += window[step] * between(samples, start + step * own, channel, own)
    begun, former = start + origin, own
  return begun, former


def retimed(sound, count, placesAt, pitchAt, rate, keepsPitch):
  """count samples of a sound played along a path through it: placesAt(first, end) gives the place, in samples, that is heard on each.
  keepsPitch: at its own pitch whatever the path's speed, moved by pitchAt semitones; otherwise the pitch follows the speed, and
  pitchAt comes on top. Where the path slows to a stand the sound goes out."""
  half, search = int(grainSeconds * rate / 2), int(searchSeconds * rate)
  size = pieceSize // half * half

  def pathOver(first, end):
    """(the places on samples first to end - 1, the path's speed there)."""
    places = placesAt(first - 1, end + 1)
    return places[1:-1], numpy.abs(places[2:] - places[:-2]) / 2

  def windowOf(places, margin):
    begin = int(places.min()) - margin
    return whole(sound, begin, int(places.max()) + margin), begin

  def pieces():
    if not keepsPitch and not any(pitchAt(first, min(count, first + size)).any() for first in range(0, count, size)):
      for first in range(0, count, size):
        places, speed = pathOver(first, min(count, first + size))
        samples, begin = windowOf(places, 8 * kernelReach + 2)
        yield readAt(samples, places - begin, speed) * numpy.minimum(1, speed / standingSpeed)[:, None]
      return
    begun, former, tail = 0.0, 1.0, numpy.zeros((half, channels))
    for first in range(0, count, size):
      # One grain begins half a grain before the sound's first sample; each reaches half a grain past its piece's last.
      begin, stop = first // half - (first == 0), min(count + half, first + size) // half + (first + size >= count)
      low, high = max(0, first - half), min(count, first + size + half)
      places, speed = pathOver(low, high)
      pace = 2 ** (pitchAt(low, high) / 12) * (1 if keepsPitch else speed)
      samples, origin = windowOf(places, int(2 * half * (1 + max(1.0, pace.max()))) + 4 * search + 8 * kernelReach)
      out = numpy.zeros(((stop - begin + 1) * half, channels))
      begun, former = grainsLaid(samples, origin, places, pace, low, begin, stop, count, half, search, begun, former, out)
      if first == 0:
        out = out[half:]
      else:
        out[:half] += tail
      end = min(count, first + size)
      tail = out[size:size + half]
      yield out[:end - first] * numpy.minimum(1, speed[first - low:end - low] / standingSpeed)[:, None]
  return ofPieces(count, pieces())


def spectrumOf(sound, rate, bands=96):
  """(the middles of bands evenly spread by ear from 20 Hz to 20 kHz, a sound's level in each in decibels)."""
  power = sum(part.sum(axis=0) for part in powersOf(sound)) / blocks(len(sound)) / (blockSize ** 2 / 8)
  edges = numpy.geomspace(20, min(20000, rate / 2), bands + 1)
  places = numpy.fft.rfftfreq(blockSize, 1 / rate)
  summed = numpy.interp(edges, places, numpy.concatenate([[0], numpy.cumsum(power)])[1:])
  return numpy.sqrt(edges[1:] * edges[:-1]), 10 * numpy.log10(numpy.maximum(numpy.diff(summed), 1e-14))


filtersMade = {"highPass": passing("highPass"), "lowPass": passing("lowPass"), "bell": equalizing("bell"), "lowShelf": equalizing("lowShelf"),
  "highShelf": equalizing("highShelf"), "notch": notched, "gate": gateOver, "expander": expanded, "compressor": compressed, "limiter": limited,
  "deEsser": deEssed, "denoise": denoised, "declick": declicked, "declip": declipped, "drive": driven, "gain": raised, "width": widened, "echo": echoed}


def filteredBy(kind, sound, rate, level, setting):
  """(the sound one filter makes of a whole sound, what it did)."""
  step, made = filtersMade[kind](sound, rate, level, setting), HeldSound(len(sound))
  least, down, isDynamic = 0.0, 0, False
  for first, end in sound.bounds():
    samples, gain = step(first, end)
    made.write(first, samples)
    if gain is not None:
      isDynamic, least, down = True, min(least, float(gain.min())), down + int(numpy.count_nonzero(gain < -0.5))
  did = {"mostTakenDown": round(-least, 1) + 0.0, "shareOfTheTime": round(down / len(sound), 4)} if isDynamic else {}
  return made, {**did, **getattr(step, "found", {})}


def humIn(sound, rate):
  """(the frequency of a mains hum, 50 or 60, how many decibels its tones stand over what is beside them), or None."""
  if len(sound) < 2 * rate:
    return None
  length = int(2 * rate)
  mono = whole(sound, 0, min(len(sound), 20 * length)).mean(axis=1)
  parts = numpy.stack([mono[start:start + length] for start in range(0, len(mono) - length + 1, length)][:20])
  power = (numpy.abs(numpy.fft.rfft(parts * numpy.hanning(length), axis=1)) ** 2).min(axis=0)
  told = []
  for mains in (50, 60):
    stands = []
    for harmonic in (1, 2, 3, 4):
      at = 2 * mains * harmonic
      beside = numpy.median(numpy.concatenate([power[at - 12:at - 4], power[at + 5:at + 13]]))
      stands.append(10 * math.log10(max(power[at - 1:at + 2].max(), 1e-20) / max(beside, 1e-20)))
    told.append((sorted(stands)[-2], mains))
  stands, mains = max(told)
  return (mains, round(stands, 1)) if stands > 12 else None
