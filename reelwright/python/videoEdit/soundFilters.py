"""What is done to a sound: filters, dynamics, repairs, echo, and playing it at another speed or pitch. Every function takes
samples [sample, channel] in double precision with every setting as one number a sample, so a setting may change at any
sample, and gives as many samples back. What has a memory (a filter, a compressor) starts it at the first sample it is given:
the caller always hands over a whole sound, never a stretch of one, and cuts the stretch out of what comes back, which is why
a stretch rendered alone holds the very samples of the whole.

The equalizer is the state variable filter of trapezoidal integration (A. Simper, 2013), which stays stable however fast its
frequency moves. Levels are decibels of full scale, times seconds."""
import math

import numba
import numpy
import scipy.linalg
import scipy.ndimage
import scipy.signal

compiled = numba.njit(cache=True, fastmath=False)
# The resonances whose filters in a row are one Butterworth filter of a slope in decibels an octave.
slopes = {12: (0.70710678,), 24: (0.54119610, 1.30656296), 48: (0.50979558, 0.60134489, 0.89997622, 2.56291545)}
modes = {"highPass": 0, "lowPass": 1, "bell": 2, "lowShelf": 3, "highShelf": 4, "notch": 5, "bandPass": 6}
silence = 1e-10
# A limiter looks this far ahead, and its gain moves no faster.
lookAhead = 0.004
blockSize, blockStep = 2048, 512
grainSeconds, searchSeconds = 0.05, 0.012


def decibelsToLevel(decibels):
  return 10 ** (decibels / 20)


@compiled
def stateVariable(samples, mode, frequency, gain, resonance, rate):
  out = numpy.empty_like(samples)
  for channel in range(samples.shape[1]):
    first = second = 0.0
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
  return out


def equalized(samples, rate, kind, frequency, gain=None, resonance=None, slope=12):
  """One band of an equalizer; a high pass and a low pass of a slope as several in a row."""
  flat = numpy.zeros(len(samples)) if gain is None else gain
  if kind in ("highPass", "lowPass"):
    for each in slopes[slope]:
      samples = stateVariable(samples, modes[kind], frequency, flat, numpy.full(len(samples), each), rate)
    return samples
  return stateVariable(samples, modes[kind], frequency, flat, resonance, rate)


@compiled
def envelope(level, rate, seconds):
  """The level of a sound as its mean power over about this long, in decibels."""
  share, held, out = math.exp(-1 / (seconds * rate)), 0.0, numpy.empty(len(level))
  for place in range(len(level)):
    held = share * held + (1 - share) * level[place] * level[place]
    out[place] = 10 * math.log10(max(held, 1e-20))
  return out


@compiled
def smoothed(target, attack, release, rate):
  """A gain in decibels that falls to its target over the attack and rises over the release."""
  held, out = 0.0, numpy.empty(len(target))
  for place in range(len(target)):
    seconds = attack[place] if target[place] < held else release[place]
    share = math.exp(-1 / max(seconds * rate, 1.0))
    held = share * held + (1 - share) * target[place]
    out[place] = held
  return out


@compiled
def gated(level, threshold, floor, attack, hold, release, rate):
  """The gain of a gate in decibels: 0 while the level is over the threshold and for hold after it, else floor."""
  held, left, out = floor[0], 0.0, numpy.empty(len(level))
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
  return out


def loudestOf(samples):
  return numpy.abs(samples).max(axis=1)


def compressed(samples, rate, threshold, ratio, attack, release, knee, makeup):
  """What lies over the threshold is brought down so that ratio decibels more in are one more out, over a knee."""
  over = envelope(loudestOf(samples), rate, 0.005) + 3 - threshold
  bent = numpy.where(over <= -knee / 2, 0, numpy.where(over >= knee / 2, over, (over + knee / 2) ** 2 / (2 * numpy.maximum(knee, 1e-9))))
  gain = smoothed(bent * (1 / ratio - 1), attack, release, rate)
  return samples * decibelsToLevel(gain + makeup)[:, None], gain


def expanded(samples, rate, threshold, ratio, floor, attack, release):
  """What lies under the threshold is brought further down: one decibel less in is ratio less out, at most floor."""
  under = numpy.minimum(envelope(loudestOf(samples), rate, 0.01) + 3 - threshold, 0)
  gain = smoothed(numpy.maximum(under * (ratio - 1), floor), release, attack, rate)
  return samples * decibelsToLevel(gain)[:, None], gain


def gateOver(samples, rate, threshold, floor, attack, hold, release):
  gain = gated(envelope(loudestOf(samples), rate, 0.005) + 3, threshold, floor, attack, hold, release, rate)
  return samples * decibelsToLevel(gain)[:, None], gain


def deEssed(samples, rate, frequency, threshold, most):
  """Hissing consonants brought down: what lies over the frequency is taken down by as much as it stands over the
  threshold, at most by most decibels, and all below it is left."""
  flat = numpy.full(len(samples), 0.70710678)
  high = stateVariable(samples, modes["highPass"], frequency, numpy.zeros(len(samples)), flat, rate)
  over = envelope(loudestOf(high), rate, 0.002) + 3 - threshold
  gain = smoothed(-numpy.clip(over, 0, most), numpy.full(len(samples), 0.001), numpy.full(len(samples), 0.05), rate)
  return stateVariable(samples, modes["highShelf"], frequency, gain, flat, rate), gain


def truePeaks(samples, rate):
  """The peak of the curve through the samples about each of them, by four times as many."""
  finer = numpy.abs(scipy.signal.resample_poly(samples, 4, 1, axis=0)).max(axis=1)
  return numpy.maximum(finer[:4 * len(samples)].reshape(len(samples), 4).max(axis=1), loudestOf(samples))


@compiled
def released(gain, share):
  held = 1.0
  for place in range(len(gain)):
    held = min(gain[place], 1 - (1 - held) * share[place])
    gain[place] = held
  return gain


def limited(samples, rate, ceiling, release):
  """No true peak over the ceiling: the gain each peak needs is reached before it comes and let go of over the release."""
  needed = numpy.minimum(1, decibelsToLevel(ceiling) / numpy.maximum(truePeaks(samples, rate), silence))
  if needed.min(initial=1) >= 1:
    return samples, numpy.zeros(len(samples))
  reach = max(1, int(lookAhead * rate))
  held = released(scipy.ndimage.minimum_filter1d(needed, 2 * reach + 1, mode="nearest"), numpy.exp(-1 / numpy.maximum(release * rate, 1)))
  window = numpy.hanning(2 * reach + 3)[1:-1]
  gain = numpy.convolve(numpy.pad(held, reach, mode="edge"), window / window.sum(), mode="valid")
  return samples * gain[:, None], 20 * numpy.log10(gain)


def driven(samples, amount):
  """A soft overload: louder into a curve that bends towards full scale, and as loud as before for a quiet sound."""
  push = decibelsToLevel(amount)[:, None]
  return numpy.tanh(samples * push) / push


@compiled
def echoed(samples, rate, delay, feedback, wet, frequency):
  """Repeats after delay seconds, each feedback times the one before and duller above the frequency."""
  count, channels = samples.shape
  longest = int(4 * rate) + 4
  held, out, dull = numpy.zeros((longest, channels)), numpy.empty_like(samples), numpy.zeros(channels)
  for place in range(count):
    back = min(max(delay[place] * rate, 1.0), longest - 3.0)
    whole = int(back)
    part = back - whole
    share = 1 - math.exp(-2 * math.pi * min(frequency[place], 0.49 * rate) / rate)
    for channel in range(channels):
      earlier = held[(place - whole) % longest, channel] * (1 - part) + held[(place - whole - 1) % longest, channel] * part
      dull[channel] += share * (earlier - dull[channel])
      out[place, channel] = samples[place, channel] + wet[place] * dull[channel]
      held[place % longest, channel] = samples[place, channel] + feedback[place] * dull[channel]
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
  return numpy.fft.rfft(parts * window, axis=2).transpose(0, 2, 1)


def fromSpectra(found, count):
  window = numpy.sin(math.pi * (numpy.arange(blockSize) + 0.5) / blockSize)
  parts = numpy.fft.irfft(found.transpose(0, 2, 1), blockSize, axis=2) * window
  out = numpy.zeros((found.shape[0] * blockStep + blockSize, found.shape[2]))
  weight = numpy.zeros(len(out))
  for place in range(found.shape[0]):
    out[place * blockStep:place * blockStep + blockSize] += parts[place].T
    weight[place * blockStep:place * blockStep + blockSize] += window * window
  middle = slice(blockSize // 2, blockSize // 2 + count)
  return out[middle] / weight[middle, None]


def noiseOf(samples):
  """The power of a steady noise in every bin: that of the quietest tenth of a sound's blocks, or of all of a stretch that is
  nothing but noise."""
  power = (numpy.abs(spectra(samples)) ** 2).mean(axis=2)
  told = power[1:-1] if len(power) > 4 else power
  loud = told.sum(axis=1)
  quiet = told[(loud <= numpy.quantile(loud, 0.1)) | (loud <= 1.5 * loud.min())]
  return quiet.mean(axis=0)


def denoised(samples, noise, amount):
  """A steady noise taken down by amount decibels at most: each bin of each block by how far it stands above the noise, the gain
  held together over neighbouring blocks and bins so that no single one twitters."""
  found = spectra(samples)
  power = (numpy.abs(found) ** 2).mean(axis=2)
  least = decibelsToLevel(-amount[numpy.clip(numpy.arange(len(found)) * blockStep, 0, len(samples) - 1)])[:, None]
  over = scipy.ndimage.uniform_filter(power, (5, 3), mode="nearest") / numpy.maximum(noise, 1e-20)
  gain = numpy.clip(1 - 2.5 / numpy.maximum(over, 1e-9), 0, 1)
  gain = scipy.ndimage.uniform_filter(scipy.ndimage.maximum_filter1d(gain, 3, axis=0, mode="nearest"), (3, 3), mode="nearest")
  return fromSpectra(found * numpy.maximum(gain, least)[..., None], len(samples))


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
  usual = scipy.ndimage.median_filter(bent, (601, 1), mode="nearest")
  limit = 12 + (1 - sensitivity) * 60
  return scipy.ndimage.binary_dilation((bent > limit * usual + 1e-3), structure=numpy.ones((5, 1)))


def withoutClicks(samples, sensitivity):
  flags = clicksIn(samples, sensitivity)
  return numpy.stack([bridged(samples[:, channel], flags[:, channel]) if flags[:, channel].any() else samples[:, channel]
    for channel in range(samples.shape[1])], axis=1), int(numpy.count_nonzero(numpy.diff(flags.any(axis=1).astype(int)) == 1))


def clippedIn(samples, level):
  """The runs of three samples or more that lie flat at or over a level, or where none is given at the sound's own top."""
  loudest = numpy.abs(samples)
  if level is None:
    top = loudest.max(initial=0)
    if top < 0.1 or numpy.count_nonzero(loudest >= 0.999 * top) < 6:
      return numpy.zeros(samples.shape, dtype=bool)
    level = 0.997 * top
  at = loudest >= level
  return scipy.ndimage.binary_opening(at, structure=numpy.ones((3, 1)))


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


def withoutClipping(samples, level):
  """Peaks that a recording cut off, drawn anew over the flat; they stand higher than the flat did."""
  flags = clippedIn(samples, level)
  drawn = []
  for channel in range(samples.shape[1]):
    own, flat = samples[:, channel], flags[:, channel]
    # What was cut off lay beyond the flat, never under it.
    drawn.append(numpy.where(flat, numpy.sign(own) * numpy.maximum(numpy.abs(arched(own, flat)), numpy.abs(own)), own))
  return numpy.stack(drawn, axis=1), int(numpy.count_nonzero(numpy.diff(flags.any(axis=1).astype(int)) == 1))


@compiled
def between(samples, place, channel):
  """The sound at a place between samples, by the cubic through the four around it; silence beyond its ends."""
  whole = math.floor(place)
  part = place - whole
  if whole < 1 or whole + 2 >= samples.shape[0]:
    return samples[whole, channel] if 0 <= whole < samples.shape[0] and part == 0 else 0.0
  if part == 0:
    return samples[whole, channel]
  before, here, after, further = samples[whole - 1, channel], samples[whole, channel], samples[whole + 1, channel], samples[whole + 2, channel]
  return here + 0.5 * part * (after - before + part * (2 * before - 5 * here + 4 * after - further + part * (3 * (here - after) + further - before)))


@compiled
def readAt(samples, places):
  """A sound read at places of it, one a sample, which carries its pitch along."""
  out = numpy.empty((len(places), samples.shape[1]))
  for place in range(len(places)):
    for channel in range(samples.shape[1]):
      out[place, channel] = between(samples, places[place], channel)
  return out


@compiled
def readInGrains(samples, places, pace, grain, search):
  """A sound read at places of it, one a sample, at a pitch of its own: grains of it, each read at pace samples a sample and laid
  over half of the one before, begin where they go on from it best, within search of their place."""
  count, channels, half = len(places), samples.shape[1], grain // 2
  out, window = numpy.zeros((count + grain, channels)), numpy.empty(grain)
  for place in range(grain):
    window[place] = 0.5 - 0.5 * math.cos(2 * math.pi * place / grain)
  begun, former = 0.0, 1.0
  for number in range(-1, count // half + 1):
    first = number * half
    middle = min(max(first + half, 0), count - 1)
    own = pace[middle]
    wanted = places[middle] - half * own
    best, start = -1e300, wanted
    if number >= 0:
      went = begun + half * former
      for coarse in range(-search, search + 1, 4):
        alike = power = 0.0
        for step in range(0, half, 8):
          here, there = 0.0, 0.0
          for channel in range(channels):
            here += between(samples, wanted + coarse + step * own, channel)
            there += between(samples, went + step * former, channel)
          alike += here * there
          power += here * here
        told = alike / math.sqrt(power + 1e-9)
        if told > best:
          best, start = told, wanted + coarse
      rough = start
      for fine in range(-3, 4):
        alike = power = 0.0
        for step in range(0, half, 3):
          here, there = 0.0, 0.0
          for channel in range(channels):
            here += between(samples, rough + fine + step * own, channel)
            there += between(samples, went + step * former, channel)
          alike += here * there
          power += here * here
        told = alike / math.sqrt(power + 1e-9)
        if told > best or fine == -3:
          best, start = told, rough + fine
    if own == 1.0:
      start = math.floor(start + 0.5)
    for step in range(grain):
      target = first + step
      if 0 <= target < count:
        for channel in range(channels):
          out[target, channel] += window[step] * between(samples, start + step * own, channel)
    begun, former = start, own
  return out[:count]


def retimed(samples, places, pitch, rate, keepsPitch):
  """A sound played along a path through it, places in samples, one for every sample wanted. keepsPitch: at its own pitch whatever
  the path's speed, moved by pitch semitones; otherwise the pitch follows the speed, and pitch comes on top."""
  if not keepsPitch and not pitch.any():
    return readAt(samples, places)
  speed = numpy.abs(numpy.gradient(places)) if len(places) > 1 else numpy.ones(len(places))
  pace = 2 ** (pitch / 12) * (1 if keepsPitch else speed)
  return readInGrains(samples, places, pace, 2 * int(grainSeconds * rate / 2), int(searchSeconds * rate))


def spectrumOf(samples, rate, bands=96):
  """(the middles of bands evenly spread by ear from 20 Hz to 20 kHz, a sound's level in each in decibels)."""
  power = (numpy.abs(spectra(samples)) ** 2).mean(axis=(0, 2)) / (blockSize ** 2 / 8)
  edges = numpy.geomspace(20, min(20000, rate / 2), bands + 1)
  places = numpy.fft.rfftfreq(blockSize, 1 / rate)
  summed = numpy.interp(edges, places, numpy.concatenate([[0], numpy.cumsum(power)])[1:])
  return numpy.sqrt(edges[1:] * edges[:-1]), 10 * numpy.log10(numpy.maximum(numpy.diff(summed), 1e-14))


def humIn(samples, rate):
  """(the frequency of a mains hum, 50 or 60, how many decibels its tones stand over what is beside them), or None."""
  if len(samples) < 2 * rate:
    return None
  length = int(2 * rate)
  mono = samples.mean(axis=1)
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
