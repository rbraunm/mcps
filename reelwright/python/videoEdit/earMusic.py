"""What the music in a sound is: its drum hits by kind, the pulses it can be counted in with what speaks for each, where
its bars may start, its key and chords, the line the voice sings, what sections it has and which of them repeat, and
where it builds up and lets go.

A pulse is never settled here. A song of three hits a second can be counted at 60, at 120 or at 180, and each is right
for someone; what is told is the hits, how they fall on each count, and which count a listener is likeliest to tap and
why. The strongest reason is the drummer's own: where a low and a snapping drum take turns, a beat is from the one to
the other."""
import math

import librosa
import numpy
from scipy import ndimage

from videoEdit.earMeasures import decibels, onsetsIn, stepsASecond
from videoEdit.perceivedMedia import soundRate

musicRule = 3
countRange = (40, 220)
noteNames = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
# How well each note of the scale fits a key of C, major and minor (Krumhansl and Kessler's listeners).
majorFit = numpy.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
minorFit = numpy.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
chordShapes = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "sus4": (0, 5, 7), "5": (0, 7)}
harmonyHop = 4800
harmonyASecond = soundRate // harmonyHop


def hitsOf(drums):
  """{"kick", "snare", "cymbal": (seconds, strengths)} of the drum part's hits, each by the range it speaks in: a kick by
  what starts under 150 hertz, a snare by what starts from 150 to 2500 without as much below, a cymbal above 5000
  with neither."""
  low, middle, high = drums.onset.T
  strength = lambda series: series / max(1e-9, float(numpy.quantile(series, 0.995)))
  low, middle, high = strength(low), strength(middle), strength(high)
  near = lambda series, place: float(series[max(0, place - 3):place + 4].max())
  kicks = [place for place in onsetsIn(low, 0.3) if low[place] > 0.6 * near(middle, place)]
  snares = [place for place in onsetsIn(middle, 0.35) if near(middle, place) > 1.1 * near(low, place)]
  cymbals = [place for place in onsetsIn(high, 0.25) if near(high, place) > 1.2 * max(near(low, place), near(middle, place))]
  return {name: (numpy.array(places) / stepsASecond, numpy.array([series[place] for place in places]))
    for name, places, series in (("kick", kicks, low), ("snare", snares, middle), ("cymbal", cymbals, high))}


def onGrid(times, weights, period, phase, reach=0.035):
  """The share of the hits' weight that lies on a grid."""
  if not len(times):
    return 0.0
  away = numpy.abs((times - phase + period / 2) % period - period / 2)
  return float(weights[away < reach].sum() / weights.sum())


def turnsOf(kicks, snares, period, phase):
  """How much low and snapping drum take turns on a count: 1 where all snares fall on every second beat and the kicks on
  the beats between are as many, 0 where they do not. The better of the two ways to pair the beats."""
  if len(kicks[0]) < 4 or len(snares[0]) < 4:
    return 0.0
  best = 0.0
  for shift in (0.0, period):
    snare = onGrid(*snares, 2 * period, phase + shift)
    kickThere, kickBetween = onGrid(*kicks, 2 * period, phase + shift), onGrid(*kicks, 2 * period, phase + shift + period)
    # The beat that the snare leaves to the kick has to be hit nearly each time round.
    span = max(kicks[0].max(), snares[0].max()) - min(kicks[0].min(), snares[0].min())
    beats = numpy.arange(math.ceil(0), max(1, int(span / (2 * period)))) * 2 * period + phase + shift + period
    hit = numpy.mean([numpy.abs(kicks[0] - beat).min() < 0.05 for beat in beats + round((snares[0][0] - phase) / (2 * period)) * 2 * period
      if snares[0][0] <= beat <= snares[0][-1]] or [0.0])
    best = max(best, snare * float(hit) * (1 if kickBetween > kickThere else 0.5))
  return best


def countsOf(hits, onset):
  """The pulses a sound can be counted in, the likeliest first: [{"beatsPerMinute", "phase" in seconds, "score",
  "why": what speaks for it}]. Candidates are the periods at which the onsets repeat and their simple multiples;
  each is scored by how much of the hits lies on it, by whether low and snapping drum take turns on it, by how often a
  drum meets its beats, and by how near it lies to where people tap (their middle is 120, twice or half as fast is
  rarer)."""
  strength = onset / max(1e-9, float(numpy.quantile(onset, 0.995)))
  centred = strength - strength.mean()
  repeats = librosa.autocorrelate(centred)
  repeats = repeats / max(1e-9, repeats[0])
  shortest, longest = 60 * stepsASecond / countRange[1], 60 * stepsASecond / countRange[0]
  lags = range(int(shortest / 2), min(len(repeats) - 2, int(longest * 2)))
  peaks = sorted((lag for lag in lags if repeats[lag - 1] < repeats[lag] >= repeats[lag + 1]), key=lambda lag: -repeats[lag])[:8]
  periods = set()
  for lag in peaks:
    for times in (1 / 3, 1 / 2, 2 / 3, 1, 3 / 2, 2, 3):
      period = lag * times / stepsASecond
      if 60 / countRange[1] <= period <= 60 / countRange[0]:
        periods.add(round(period, 3))
  if not periods:
    return []
  every = numpy.concatenate([hits[name][0] for name in hits]), numpy.concatenate([hits[name][1] * weight for name, weight in
    (("kick", 1.0), ("snare", 1.0), ("cymbal", 0.4))])
  if len(every[0]) < 8:
    places = onsetsIn(onset, 0.25)
    every = places / stepsASecond, strength[places]
    if len(places) < 8:
      return []
  found = []
  for period in sorted(periods):
    period, phase, there = tuned(every, period)
    taps = math.exp(-0.5 * (math.log2(60 / period / 120) / 0.7) ** 2)
    turns = turnsOf(hits["kick"], hits["snare"], period, phase)
    beats = numpy.arange(every[0].min() + (phase - every[0].min()) % period, every[0].max(), period)
    met = float(numpy.mean([numpy.abs(every[0] - beat).min() < 0.045 for beat in beats])) if len(beats) else 0.0
    if any(abs(math.log2(other["period"] / period)) < 0.02 for other in found):
      continue
    found.append({"period": period, "phase": phase, "onBeats": there, "met": met, "turns": turns,
      "split": splitOf(every, period, phase), "score": 0.30 * there + 0.25 * met + 0.60 * turns + 0.45 * taps})
  found = sorted(found, key=lambda one: -one["score"])[:5]
  return [{"beatsPerMinute": round(60 / one["period"], 2), "phase": one["phase"], "score": round(one["score"], 3), "onBeats": one["onBeats"], "met": one["met"],
    "turns": one["turns"], "split": one["split"], "why": whyCount(one)} for one in found]


def tuned(every, period):
  """(the period near one, the phase, the share on it) at which most of the hits' weight lies on the grid."""
  times, weights = every
  best = (-1.0, period, 0.0)
  width = 0.03
  for near in period * (1 + numpy.linspace(-0.012, 0.012, 49)):
    turned = numpy.exp(2j * numpy.pi * times / near)
    angle = numpy.angle((weights * turned).sum()) / (2 * numpy.pi) * near
    # The mean angle is pulled between two subdivisions, so the strongest single phases are tried as well.
    phases = {round(angle % near, 3), *(round(time % near, 3) for time in times[numpy.argsort(-weights)[:12]])}
    for phase in phases:
      away = (times - phase + near / 2) % near - near / 2
      share = float((weights * numpy.exp(-0.5 * (away / width) ** 2)).sum() / weights.sum())
      if share > best[0]:
        best = (share, near, phase + float(numpy.average(away, weights=weights * (numpy.abs(away) < 0.04) + 1e-9)))
  share, near, phase = best
  return float(near), float(phase % near), onGrid(times, weights, near, phase)


def splitOf(every, period, phase):
  """Whether what lies between the beats halves them or parts them in three: (2 or 3, the share of the hits between
  beats that this explains), or None where hardly anything lies between."""
  times, weights = every
  away = ((times - phase) % period) / period
  between = (away > 0.12) & (away < 0.88)
  if weights[between].sum() < 0.08 * weights.sum():
    return None
  fits = {}
  for parts, places in ((2, (0.25, 0.5, 0.75)), (3, (1 / 3, 2 / 3))):
    near = numpy.min([numpy.abs(away[between] - place) for place in places], 0) * period < 0.035
    fits[parts] = float((weights[between] * near).sum() / weights[between].sum())
  # A sixth of a beat off is a quarter's place too: the three halves cover more, so they must explain more.
  parts = 3 if fits[3] > 0.75 * fits[2] else 2
  return parts, fits[parts]


def whyCount(count):
  parts = []
  if count["turns"] > 0.6:
    parts.append("kick and snare take turns on it")
  parts.append(f"a drum meets {100 * count['met']:.0f}% of its beats, {100 * count['onBeats']:.0f}% of the hits lie on them")
  if count["split"]:
    parts.append(f"beats split in {'three' if count['split'][0] == 3 else 'two or four'}")
  return "; ".join(parts)


def sureOfCount(counts):
  """How the likeliest count stands to the next, in words."""
  if not counts:
    return "no pulse was found"
  if len(counts) == 1 or counts[0]["score"] - counts[1]["score"] > 0.25:
    return "clear"
  return f"doubtful: {counts[1]['beatsPerMinute']:g} is nearly as likely"


def harmonyOf(samples):
  """[tenth of a second, 12] of how strongly each note of the scale sounds, tuned to the sound's own pitch."""
  middle = librosa.resample(samples.mean(1), orig_sr=soundRate, target_sr=24000)
  tuning = float(librosa.estimate_tuning(y=middle, sr=24000))
  found = librosa.feature.chroma_cqt(y=middle, sr=24000, hop_length=harmonyHop // 2, tuning=tuning, bins_per_octave=36, norm=None, threshold=0.0,
    fmin=librosa.note_to_hz("C2"), n_octaves=5)
  return found.T.astype(numpy.float32)


def keyOf(harmony):
  """(the key, how much better it fits than the best of another scale, the next best key): the correlation of what
  notes sound with what listeners expect of each key. Relative keys share their notes, so the next best is often
  one."""
  total = harmony.sum(0)
  if total.max() <= 0:
    return None
  fits = {}
  for name, fit in (("major", majorFit), ("minor", minorFit)):
    for root in range(12):
      fits[f"{noteNames[root]} {name}"] = float(numpy.corrcoef(total, numpy.roll(fit, root))[0, 1])
  ranked = sorted(fits, key=lambda name: -fits[name])
  return ranked[0], fits[ranked[0]] - fits[ranked[1]], ranked[1], fits[ranked[0]]


def chordsOf(harmony, bassHarmony=None, change=0.35):
  """[(start, stop, chord, how much of the sound its notes hold)] in seconds: at every tenth of a second the chord whose
  notes hold most of what sounds, a change from one to another costing `change`, so a passing note makes none."""
  names, shapes = [], []
  for suffix, notes in chordShapes.items():
    for root in range(12):
      shape = numpy.zeros(12)
      shape[[(root + note) % 12 for note in notes]] = 1
      names.append(noteNames[root] + suffix)
      shapes.append(shape / numpy.linalg.norm(shape))
  shapes = numpy.array(shapes)
  smoothed = ndimage.gaussian_filter1d(harmony, 2.0, axis=0)
  size = numpy.linalg.norm(smoothed, axis=1, keepdims=True)
  loud = size[:, 0] > 0.05 * max(1e-9, float(numpy.quantile(size, 0.95)))
  fit = (smoothed / numpy.maximum(size, 1e-9)) @ shapes.T
  # Fewer notes fit too easily, more too hardly; a chord of two is told only where it fits clearly better.
  fit -= numpy.array([{"5": 0.10, "7": 0.03, "sus4": 0.04}.get(suffix, 0.0) for suffix in chordShapes for _ in range(12)])
  if bassHarmony is not None:
    low = ndimage.gaussian_filter1d(bassHarmony[:len(fit)], 2.0, axis=0)
    low = low / numpy.maximum(numpy.linalg.norm(low, axis=1, keepdims=True), 1e-9)
    fit[:len(low)] += 0.15 * numpy.tile(low, (1, len(chordShapes)))
  best, before = fit[0].copy(), numpy.zeros(fit.shape, int)
  for step in range(1, len(fit)):
    top = int(best.argmax())
    stay = best >= best[top] - change
    before[step] = numpy.where(stay, numpy.arange(len(best)), top)
    best = numpy.maximum(best, best[top] - change) + fit[step]
  path = [int(best.argmax())]
  for step in range(len(fit) - 1, 0, -1):
    path.append(int(before[step][path[-1]]))
  path = [place if there else -1 for place, there in zip(path[::-1], loud)]
  found, start = [], 0
  for step in range(1, len(path) + 1):
    if step == len(path) or path[step] != path[start]:
      if path[start] >= 0 and step - start >= 3:
        notes = shapes[path[start]] > 0
        held = float(harmony[start:step][:, notes].sum() / max(1e-9, harmony[start:step].sum()))
        found.append((start / harmonyASecond, step / harmonyASecond, names[path[start]], held))
      start = step
  return found


def barsOf(counts, hits, chords, harmony):
  """Where bars may start on the likeliest count: [{"beatsPerBar", "first" beat's time, "score", "why"}], the likeliest
  first, by where chords change, where the kick lands hard, and by whether the harmony repeats after that many
  beats."""
  if not counts:
    return []
  period, phase = 60 / counts[0]["beatsPerMinute"], counts[0]["phase"]
  end = len(harmony) / harmonyASecond
  beats = numpy.arange(phase % period, end, period)
  if len(beats) < 16:
    return []
  times, weights = hits["kick"]
  changes = numpy.array([start for start, _, _, _ in chords[1:]]) if len(chords) > 1 else numpy.zeros(0)
  kick = numpy.array([weights[numpy.abs(times - beat) < 0.06].sum() if len(times) else 0.0 for beat in beats])
  change = numpy.array([float((numpy.abs(changes - beat) < min(0.2, period / 2.2)).sum()) for beat in beats])
  unit = lambda values: values / values.mean() if values.mean() > 0 else values
  accent = 0.7 * unit(change) + 0.3 * unit(kick)
  shape = numpy.array([harmony[int(beat * harmonyASecond):max(int(beat * harmonyASecond) + 1, int((beat + period) * harmonyASecond))].mean(0) for beat in beats])
  shape = shape / numpy.maximum(numpy.linalg.norm(shape, axis=1, keepdims=True), 1e-9)
  found = []
  for length in (3, 4, 6):
    again = float((shape[length:] * shape[:-length]).sum(1).mean() - (shape[1:] * shape[:-1]).sum(1).mean())
    for place in range(length):
      here = float(accent[place::length].mean())
      others = float(numpy.mean([accent[other::length].mean() for other in range(length) if other != place]))
      found.append({"beatsPerBar": length, "first": float(beats[place]), "score": here - others + 2 * again + (0.35 if length == 4 else 0.0),
        "why": f"accents {here:.1f} there against {others:.1f} on the other beats"})
  return sorted(found, key=lambda one: -one["score"])[:4]


def melodyOf(voice, heard):
  """[(start, stop, note, midi number)] of the notes the voice sings, and its range: the pitch of the voice part fifty
  times a second, notes being where it holds still for a tenth of a second."""
  middle = librosa.resample(voice.mean(1), orig_sr=soundRate, target_sr=16000)
  pitch, voiced, _ = librosa.pyin(middle, fmin=65.0, fmax=1050.0, sr=16000, hop_length=320, frame_length=2048, fill_na=numpy.nan)
  loud = heard.momentary[::2][:len(pitch)]
  pitch = pitch[:len(loud)]
  pitch[~voiced[:len(loud)] | (loud < numpy.quantile(loud, 0.9) - 25)] = numpy.nan
  notes = 69 + 12 * numpy.log2(pitch / 440)
  found, start = [], None
  for step in range(len(notes) + 1):
    here = notes[step] if step < len(notes) else numpy.nan
    if start is not None and (numpy.isnan(here) or abs(here - numpy.median(notes[start:step])) > 0.7):
      if step - start >= 5:
        middleNote = float(numpy.median(notes[start:step]))
        found.append((start / 50, step / 50, noteName(round(middleNote)), middleNote))
      start = None
    if start is None and not numpy.isnan(here):
      start = step
  return found


def noteName(number):
  return f"{noteNames[number % 12]}{number // 12 - 1}"


def sectionsOf(features, seconds, shortest=6.0):
  """[(start, stop, letter)] of the parts of a piece: where what sounds before differs most from what sounds after over
  half of `shortest` seconds and more, stretches that sound alike getting one letter. features is [step, number], one
  step `seconds` long; each column counts alike."""
  spread = features.std(0)
  shaped = (features[:, spread > 1e-6] - features[:, spread > 1e-6].mean(0)) / spread[spread > 1e-6]
  count, reach = len(shaped), max(2, int(round(shortest / seconds)))
  if count < 2 * reach or not shaped.shape[1]:
    return [(0.0, count * seconds, "A")]
  novelty = numpy.zeros(count)
  for place in range(1, count):
    before, after = shaped[max(0, place - reach):place], shaped[place:place + reach]
    share = min(1.0, min(len(before), len(after)) / (reach / 2))
    novelty[place] = share * float(numpy.linalg.norm(before.mean(0) - after.mean(0))) / math.sqrt(shaped.shape[1])
  edges, order = [], numpy.argsort(-novelty)
  floor = max(0.55, float(novelty.mean() + 0.5 * novelty.std()))
  for place in order:
    if novelty[place] < floor:
      break
    if place >= reach // 2 and count - place >= reach // 2 and all(abs(place - other) >= reach * 0.8 for other in edges):
      edges.append(int(place))
  edges = [0, *sorted(edges), count]
  parts = [(start, stop, shaped[start:stop].mean(0)) for start, stop in zip(edges, edges[1:])]
  letters, kinds, found = [], [], []
  for start, stop, middle in parts:
    apart = [float(numpy.linalg.norm(middle - kind)) / math.sqrt(len(middle)) for kind in kinds]
    if apart and min(apart) < 0.55:
      letter = letters[int(numpy.argmin(apart))]
    else:
      letter = chr(ord("A") + len(kinds)) if len(kinds) < 26 else "?"
      kinds.append(middle)
      letters.append(letter)
    found.append((start * seconds, stop * seconds, letter))
  return found


def energyOf(heard, sources):
  """[half second, number] of what sections are told apart by: loudness, the spectrum's shape, how much starts in it, and
  how loud each part is; and its first column alone is the loudness in LUFS."""
  reach = stepsASecond // 2
  count = len(heard) // reach
  mean = lambda values: values[:count * reach].reshape(count, reach, *values.shape[1:]).mean(1)
  loudness = decibels(mean(10 ** (heard.level / 10)))
  shape = mean(numpy.maximum(heard.spectrum, -90))
  columns = [numpy.maximum(loudness, -60)[:, None], shape - shape.mean(1, keepdims=True), numpy.log1p(20 * mean(heard.onset))]
  columns += [numpy.maximum(decibels(mean(10 ** (part.level / 10))), -60)[:, None] for part in sources]
  return numpy.concatenate(columns, 1), 0.5


def swellsOf(heard):
  """[(kind, start, stop, decibels)]: where the sound builds up (it gets at least 5 decibels louder, or its onsets twice as
  dense, over 3 seconds and more without falling back) and where it breaks open or falls away within half a
  second."""
  loud = numpy.maximum(-0.691 + decibels(ndimage.uniform_filter1d(10 ** (heard.level / 10), stepsASecond)), -60)[::10]
  found = []
  span = 10
  for place in range(span, len(loud) - span):
    before, after = float(loud[max(0, place - 2 * span):place - 5].mean()) if place > 5 else -60.0, float(loud[place + 5:place + 2 * span].mean())
    if abs(after - before) >= 7 and abs(after - before) >= max(abs(float(loud[min(len(loud) - 1, near + 5):near + 2 * span].mean()) - float(loud[max(0, near - 2 * span):max(1, near - 5)].mean()))
        for near in range(max(6, place - 8), min(len(loud) - span, place + 9))) - 1e-6:
      found.append(("breaks open" if after > before else "falls away", place / 10, place / 10 + 0.5, after - before))
  start = 0
  while start < len(loud) - 30:
    stop = start
    top = loud[start]
    while stop + 1 < len(loud) and loud[stop + 1] > top - 1.5:
      stop += 1
      top = max(top, loud[stop])
    steady = numpy.polyfit(numpy.arange(stop - start + 1), loud[start:stop + 1], 1)[0] if stop - start >= 30 else 0
    rise = float(loud[max(start, stop - 5):stop + 1].mean() - loud[start:start + 6].mean())
    jump = float(numpy.diff(loud[start:stop + 1:5]).max(initial=0))
    if stop - start >= 30 and rise >= 5 and steady > 0 and jump < 0.6 * rise:
      found.append(("builds up", start / 10, stop / 10, rise))
      start = stop
    else:
      start += 5
  return sorted(found, key=lambda one: one[1])
