"""What is measured of sounds for an operation to go by, and their picture: spectrum and waveform, before and after what is done
to them."""
import math
import os

import cv2
import numpy

from editSurface.registry import view
from videoEdit import cutSound, soundFilters, songMap
from videoEdit.cutRender import CutRenderer
from videoEdit.heldSound import peaksIn, pieceSize
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder
from videoEdit.sourceLibrary import requireAsLogged
from videoEdit.timelineModel import loadTimeline

# A level that a rule goes by is measured this often, in seconds.
levelStep = 0.05
quietest = -80.0
inks = {"before": (150, 150, 150), "after": (255, 200, 80), "line": (60, 60, 60), "text": (210, 210, 210)}


def mixOf(project, cut):
  return cutSound.Mix(project, cut)


def songPathOf(project, mix):
  if mix.song is None:
    return None
  path = project.roots.resolve(project.folder, mix.song.file)
  requireAsLogged(project.tools, path, mix.song.measured.identity, "the song", songMap.putBack)
  return path


def ownSound(project, cut, shot, worked=True):
  """(a shot's sound over its own frames before its gain, a held sound, with or without what is done to it; what its filters did),
  and its rate."""
  track, entry = next((track, entry) for track in cut.allTracks for entry in track.entries if entry.shot == shot)
  if entry.sound is None:
    raise ProjectError(f"shot {shot} has no sound on")
  mix, (_, audio, _, _) = mixOf(project, cut), mixOf(project, cut).sourceOf(entry)
  if audio is None:
    raise ProjectError(f"the source of shot {shot} has no sound")
  held = entry if worked else entry.model_copy(update={"sound": entry.sound.model_copy(update={"filters": []})})
  first, end = mix.sample(entry.start), mix.sample(entry.end)
  return mix.workedVoice(track, held, audio, None, of=(first, end)), mix.rate


def loudnessOfShots(project, cut, shots):
  """{shot: the loudness in LUFS of its sound as it plays, before its gain}, None where it is too quiet or too short."""
  mix = mixOf(project, cut)
  return {shot: mix.loudnessOf(ownSound(project, cut, shot)[0][0])[0] for shot in shots}


def loudnessOfTrack(project, cut, track):
  """The loudness in LUFS of a track's shots together, through its filters, before its gain."""
  mix, held = mixOf(project, cut), cut.track(track)
  sound = mix.trackSound(held)
  return mix.loudnessOf(cutSound.filtered(sound, mix.rate, held.filters, mix.overTheCut)[0])[0]


def levelsIn(sound, rate, window):
  """The level of a held sound every levelStep seconds, as its mean power over a window, in decibels."""
  step, reach = int(levelStep * rate), max(1, int(window * rate / 2))
  middles, together, found = numpy.arange(0, len(sound) + step, step), pieceSize // step, []
  for middle in (middles[place:place + together] for place in range(0, len(middles), together)):
    begin = max(0, middle[0] - reach)
    power = numpy.concatenate([[0], numpy.cumsum((sound.read(begin, min(len(sound), middle[-1] + reach)).astype(numpy.float64) ** 2).mean(axis=1))])
    low, high = numpy.clip(middle - reach - begin, 0, len(power) - 1), numpy.clip(middle + reach - begin, 0, len(power) - 1)
    found.append(10 * numpy.log10(numpy.maximum((power[high] - power[low]) / numpy.maximum(high - low, 1), 1e-12)))
  return numpy.maximum(numpy.concatenate(found), quietest)


def levelOver(project, cut, shot, track, song, origin, length, window):
  """The level of a sound every levelStep seconds from the frame origin on over length frames, before its own gain."""
  mix = mixOf(project, cut)
  if shot is not None:
    return levelsIn(ownSound(project, cut, shot)[0][0], mix.rate, window)
  if song:
    if mix.song is None:
      raise ProjectError("the project has no song")
    whole = mix.songSound(songPathOf(project, mix))
  else:
    whole = mix.trackSound(cut.track(track))
  start = mix.sample(0)
  return levelsIn(whole.part(mix.sample(origin) - start, mix.sample(origin + length) - start), mix.rate, window)


def simplified(points, tolerance):
  """The fewest of the points (place, level) that keep a straight line between them within a tolerance of all."""
  kept, waiting = {0, len(points) - 1}, [(0, len(points) - 1)]
  places, levels = (numpy.array([point[side] for point in points], dtype=numpy.float64) for side in (0, 1))
  while waiting:
    first, last = waiting.pop()
    if last - first < 2:
      continue
    between = slice(first + 1, last)
    apart = numpy.abs(levels[between] - numpy.interp(places[between], [places[first], places[last]], [levels[first], levels[last]]))
    worst = int(apart.argmax())
    if apart[worst] > tolerance:
      middle = first + 1 + worst
      kept.add(middle)
      waiting += [(first, middle), (middle, last)]
  return [points[place] for place in sorted(kept)]


def dips(spans, base, by, fall, rise):
  """Points (second, level) of a level that lies at base and goes down by a number of decibels over each of the spans."""
  points = []
  for start, end in sorted(spans):
    # Two points a rounding apart would be two keyframes of one place.
    if points and start - fall <= points[-1][0] + 0.05:
      points[-2:] = [(max(end, points[-2][0]), base - by), (max(end, points[-2][0]) + rise, base)]
      continue
    points += [(start - fall, base), (start, base - by), (end, base - by), (end + rise, base)]
  return points


def spansHeard(level, threshold, least=1.0):
  """[(start, end)] in seconds over which a level lies over a threshold, pauses shorter than least left out."""
  edges = numpy.flatnonzero(numpy.diff(numpy.concatenate([[0], (level > threshold).astype(numpy.int8), [0]]))) * levelStep
  spans = []
  for start, end in zip(edges[::2], edges[1::2]):
    if spans and start - spans[-1][1] < least:
      spans[-1] = (spans[-1][0], float(end))
    else:
      spans.append((float(start), float(end)))
  return [(start, end) for start, end in spans if end - start >= 0.1]


def voiceFacts(project, cut, shot):
  """What a recording of a voice needs: how loud it speaks, how far its noise lies under that, a hum, how much it hisses, clicks and
  peaks that were cut off."""
  (own, _), rate = ownSound(project, cut, shot, worked=False)
  level = levelsIn(own, rate, 0.1)
  if level.max() <= quietest + 1:
    raise ProjectError(f"shot {shot} is silent: there is no voice to clean")
  voice = float(numpy.quantile(level[level > quietest + 1], 0.9))
  # A steady noise is as loud in one pause as in the next; what lies under a voice without one falls away in every pause.
  low, high = (float(numpy.quantile(level, share)) for share in (0.02, 0.12))
  noise = high if high - low < 5 and low > -75 else None
  bands, levels = soundFilters.spectrumOf(own, rate)
  power = lambda low, high: 10 * math.log10(max(1e-14, float((10 ** (levels[(bands >= low) & (bands < high)] / 10)).sum())))
  hum = soundFilters.humIn(own, rate)
  return {"voice": round(voice, 1), "noiseUnderTheVoice": None if noise is None else round(voice - noise, 1), "hum": None if hum is None else hum[0],
    "hiss": round(power(5000, 10000) - power(300, 3000), 1), "clicks": soundFilters.clicksOf(own, 0.5),
    "cutOffPeaks": soundFilters.cutOffPeaksOf(own)}


def overEachOther(project, cut, voice, music):
  """How loud a voice is where it speaks, how loud the music is there as it plays now, and the stretches it speaks on, in seconds."""
  bare = cutSound.Mix(project, cut.model_copy(update={"ducking": None}))
  busOver = lambda name: bare.heldOver(0, cut.length, lambda low, high: bare.busOf(cut.track(name), bare.sample(low), bare.sample(high), None, (), [])[0])
  spoken = busOver(voice)
  if music == "song":
    if bare.song is None:
      raise ProjectError("the project has no song; music names a track")
    path = songPathOf(project, bare)

    def songOver(low, high):
      level, samples = bare.songLevel(bare.sample(low), bare.sample(high), []), bare.songOf(path, bare.sample(low), bare.sample(high))
      return samples * (level[:, None] if isinstance(level, numpy.ndarray) else level)
    under = bare.heldOver(0, cut.length, songOver)
  else:
    under = busOver(music)
  speech, played = levelsIn(spoken, bare.rate, 0.2), levelsIn(under, bare.rate, 0.4)
  loud = float(numpy.quantile(speech[speech > quietest + 1], 0.8)) if (speech > quietest + 1).any() else quietest
  if loud <= quietest + 1:
    raise ProjectError(f"nothing is heard on the track {voice}")
  speaking = speech > loud - 20
  return {"voice": loud, "music": 10 * math.log10(float((10 ** (played[speaking] / 10)).mean())), "spans": spansHeard(speech, loud - 20)}


def graph(bands, curves, width, height):
  """Levels over frequency, evenly by ear, with a grid of 10 decibels."""
  top = 10 * math.ceil(max(levels.max() for _, levels in curves) / 10)
  bottom = top - 70
  picture = numpy.full((height, width, 3), 18, dtype=numpy.uint8)
  column = lambda hertz: int((math.log(hertz) - math.log(20)) / (math.log(20000) - math.log(20)) * (width - 1))
  row = lambda level: int(numpy.clip((top - level) / (top - bottom), 0, 1) * (height - 1))
  for level in range(bottom, top, 10):
    cv2.line(picture, (0, row(level)), (width - 1, row(level)), inks["line"], 1)
    cv2.putText(picture, f"{level} dB", (4, row(level) - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.38, inks["text"], 1, cv2.LINE_AA)
  for hertz in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
    cv2.line(picture, (column(hertz), 0), (column(hertz), height - 1), inks["line"], 1)
    cv2.putText(picture, f"{hertz}" if hertz < 1000 else f"{hertz // 1000}k", (column(hertz) + 3, height - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.38, inks["text"], 1, cv2.LINE_AA)
  for name, levels in curves:
    line = numpy.array([[column(max(20, hertz)), row(level)] for hertz, level in zip(bands, levels)], dtype=numpy.int32)
    cv2.polylines(picture, [line], False, inks[name], 2, cv2.LINE_AA)
  return picture


def wave(sound, width, height, ink, label):
  """A held sound as the greatest of its samples under every column, full scale at the edges."""
  picture, middle = numpy.full((height, width, 3), 18, dtype=numpy.uint8), height // 2
  for column, peak in enumerate(peaksIn(sound, width)):
    reach = int(min(1, peak) * (middle - 1))
    picture[middle - reach:middle + reach + 1, column] = ink if peak <= 1 else (60, 60, 255)
  cv2.putText(picture, label, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
  return picture


@view("sound", "spectrum frequency analyzer before after filters eq compressor loudness check hum noise")
def sound(project, timeline: str, shot: int | None = None, track: str | None = None, of: str | None = None, width: int = 1200):
  """A sound before and after what is done to it, as two waveforms and one spectrum, grey before and blue after, with its loudness,
  its level in low, middle and high, and what each filter did: of a shot (before its gain), a track, or of: "song" or "mix" (the
  whole cut, before its filters and its loudness, and as it is rendered). How it sounds no measurement says."""
  cut = loadTimeline(project.folder, timeline)
  if (shot is not None) + (track is not None) + (of is not None) != 1 or of not in (None, "song", "mix"):
    raise ProjectError("name one sound: a shot, a track, or of: \"song\" or \"mix\"")
  mix, renderer = mixOf(project, cut), CutRenderer(project, cut)
  normalised = None
  if shot is not None:
    (before, _), rate = ownSound(project, cut, shot, worked=False)
    (after, did), _ = ownSound(project, cut, shot)
  elif track is not None:
    held = cut.track(track)
    before, did, spans = mix.trackSound(held), [], mix.duckSpans(None, ())

    def heard(low, high):
      samples, _, told, _ = mix.busOf(held, mix.sample(low), mix.sample(high), None, (), spans)
      did[:] = told
      return samples
    after = mix.heldOver(0, cut.length, heard)
  else:
    path = songPathOf(project, mix)
    did = mix.mixed(0, 1, path).did.get(of, [])
    if of == "song":
      if mix.song is None:
        raise ProjectError("the project has no song")
      before, after = mix.songSound(path), mix.heldOver(0, cut.length, lambda low, high: mix.mixed(low, high, path).song)
    else:
      before = cutSound.Mix(project, cut.model_copy(update={"mixFilters": []})).total(0, cut.length, path)
      after = renderer.finalSound(0, cut.length, path, False)
      normalised = None if cut.loudness is None else renderer.measuredMix(path, False, cut.loudness)["normalising"]
  told, curves, bands = {}, [], None
  for name, held in (("before", before), ("after", after)):
    loudness, peak = mix.loudnessOf(held)
    bands, levels = soundFilters.spectrumOf(held, mix.rate)
    curves.append((name, levels))
    share = lambda low, high: round(10 * math.log10(max(1e-14, float((10 ** (levels[(bands >= low) & (bands < high)] / 10)).sum()))), 1)
    told[name] = {"loudness": loudness, "truePeak": peak, "low": share(20, 250), "middle": share(250, 4000), "high": share(4000, 20001)}
  labels = [f"{name}: {told[name]['loudness']} LUFS, true peak {told[name]['truePeak']} dB" for name in ("before", "after")]
  picture = numpy.concatenate([wave(before, width, 110, inks["before"], labels[0]), wave(after, width, 110, inks["after"], labels[1]), graph(bands, curves, width, 360)])
  file = os.path.join(reviewFolder(project.folder, "cut", timeline), f"sound-{shot if shot is not None else track or of}w{width}.png")
  with makingDerived(project.folder), open(file, "wb") as written:
    written.write(cv2.imencode(".png", picture)[1].tobytes())
  return {"file": file, **told, "filters": did, **({"normalising": normalised} if normalised else {}), "note": "how it sounds cannot be told from measurements: someone has to listen"}
