"""What happens to the ear over a stretch, told from coarse to fine: the answer of the tool listen, and what of the sound
is worth pointing at as Findings, which the review and the comparison use as well."""
import dataclasses
import functools
import math

import numpy

from videoEdit import earMeasures, earMusic, earParts, earPictures, earWords
from videoEdit.earMeasures import bands, decibels, stepsASecond
from videoEdit.evidence import Finding, Line, act, answered, certain, clock, fact, likely, taste, toLookAt
from videoEdit.modelRunner import modelOf, models, requireModels, runner, whatIsMissing
from videoEdit.perceivedMedia import Kept, soundRate
from videoEdit.projectFiles import ProjectError

details = ("whole", "close", "moment")
longestMoment = 5
nameRule = 1
# What a sound is asked to be; the voice, the drums, the bass and the rest are told by their parts.
soundNames = ("a man singing", "a woman singing", "a choir singing", "a person speaking", "a crowd of people", "laughter", "applause", "electric guitar",
  "acoustic guitar", "piano", "organ", "violins and strings", "brass instruments", "a flute", "a synthesizer", "wind blowing", "rain", "thunder", "flowing water",
  "a crackling fire", "birds singing", "footsteps", "a door closing", "an engine running", "a gunshot", "an explosion", "a whoosh", "breaking glass", "metal clanging",
  "a bell ringing", "an electronic beep", "static noise", "a dog barking")
ways = {
  "levels": "loudness by ITU-R BS.1770, spectra a hundred times a second; tried on tones, noise and drums made to measure",
  "faults": "the samples themselves; tried on faults planted in made music",
  "music": "onsets, pulses, keys and chords by rules (earMusic.py); tried on made drums at known tempos and made chords",
  "parts": f"{modelOf('separate')}; the parts add up to the sound within some 2% and hold traces of one another",
  "words": f"{modelOf('transcribe')} for the words, {modelOf('align')} for their times and sureness (English)",
  "names": f"{modelOf('hear')}: what sounds, asked by name; a guess"}
partWords = {"voice": "the voice", "drums": "the drums", "bass": "the bass", "other": "the other instruments"}


@dataclasses.dataclass
class Hearing:
  """What was heard of a whole sound, once a call. The parts, words and names are looked for when they are first asked
  for, and are None where the models are not there or the sound is as good as silent."""
  subject: object
  kept: object
  heard: object
  faults: list
  asksModels: bool
  language: str | None
  asked: tuple

  @functools.cached_property
  def parts(self):
    return earParts.partsOf(self.subject, self.kept) if self.asksModels else None

  @functools.cached_property
  def written(self):
    """The lines a recognizer wrote down from the voice part."""
    if self.parts is None:
      return None
    if not earParts.whenThere(self.part("voice"), self.heard):
      return []
    return earWords.writtenDown(self.subject, self.kept, "voice", lambda: self.parts.samples["voice"], self.language)

  @functools.cached_property
  def words(self):
    """Those lines' words with their times; none where they are in a language the aligner does not know."""
    if self.written is None:
      return None
    return earWords.laid(self.subject, self.kept, "voice", lambda: self.parts.samples["voice"], [line["text"] for line in self.written]) if self.language in ("en", None) else []

  @functools.cached_property
  def names(self):
    return namesOf(self.subject, self.kept, (*soundNames, *self.asked)) if self.asksModels else None

  def part(self, name):
    return self.parts.heard(name)

  def presence(self):
    """{part: [(start, stop)]} of when each part is there."""
    if not hasattr(self, "there"):
      self.there = {} if self.parts is None else {name: earParts.whenThere(self.part(name), self.heard) for name in earParts.partNames}
    return self.there

  def music(self):
    """The Music of the sound: what the music rules say, worked out once."""
    if not hasattr(self, "found"):
      self.found = musicOf(self)
    return self.found

  def lines(self):
    return [] if self.words is None else earWords.linesFrom(self.words, self.written)

  def audibility(self):
    """[tenth of a second] of how much of the voice stands clear of the rest, None without parts."""
    if self.parts is None:
      return None
    if not hasattr(self, "clear"):
      rest = sum(self.parts.samples[name] for name in ("drums", "bass", "other"))
      self.clear = earWords.audibility(earWords.thirdOctaves(self.parts.samples["voice"]), earWords.thirdOctaves(rest))
    return self.clear


def hearing(subject, withModels, language="en", names=()):
  """The Hearing of a subject's whole sound."""
  kept, samples = Kept(subject.tools), subject.sound()
  heard = earMeasures.heardBy(subject, kept)
  return Hearing(subject, kept, heard, earMeasures.faultsOf(samples, heard), withModels and heard.loudness is not None, language, tuple(names))


def namesOf(subject, kept, asked):
  """[(name, start, stop, likelihood)] of the sounds a model takes to be there, the likeliest and longest first."""
  def make():
    return {"likely": runner.run(subject.tools, "hear", samples=earWords.forModels(subject.sound(), 48000), descriptions=list(asked)).astype(numpy.float16)}, {}
  likely = kept.get("names", {"rule": nameRule, "model": models["hear"]["revision"], "asked": list(asked), "sound": subject.soundKey}, make)[0]["likely"].astype(numpy.float32)
  found = []
  kernel = numpy.ones(13) / 13
  for name, one in zip(asked, likely):
    smooth = numpy.convolve(one, kernel, "same")
    edges = numpy.flatnonzero(numpy.diff(numpy.concatenate([[False], smooth > 0.65, [False]]).astype(int)))
    runs = []
    for start, stop in zip(edges[::2] / 25, edges[1::2] / 25):
      if runs and start - runs[-1][1] < 1.0:
        runs[-1][1] = stop
      else:
        runs.append([start, stop])
    found += [(name, float(start), float(stop), float(one[int(start * 25):int(stop * 25)].mean())) for start, stop in runs if stop - start >= 0.4]
  return sorted(found, key=lambda one: -one[3] * min(8, one[2] - one[1]))


@dataclasses.dataclass
class Music:
  hits: dict
  counts: list
  bars: list
  key: tuple | None
  chords: list
  notes: list
  sections: list
  swells: list


def musicOf(ear):
  """What the music rules say of a sound: of its parts where they are there, else of the whole."""
  subject, heard, parts = ear.subject, ear.heard, ear.parts
  described = {"rule": earMusic.musicRule, "hear": earMeasures.hearRule, "sound": subject.soundKey, "parts": None if parts is None else models["separate"]["revision"]}

  def make():
    drums = heard if parts is None else ear.part("drums")
    hits = earMusic.hitsOf(drums)
    counts = earMusic.countsOf(hits, drums.onset.sum(1))
    harmony = earMusic.harmonyOf(subject.sound() if parts is None else parts.samples["bass"] + parts.samples["other"])
    low = None if parts is None else earMusic.harmonyOf(parts.samples["bass"])
    chords = earMusic.chordsOf(harmony, low)
    features, step = earMusic.energyOf(heard, [] if parts is None else [ear.part(name) for name in earParts.partNames])
    isTonal = float(heard.flat[heard.momentary > -50].mean() if (heard.momentary > -50).any() else 1.0) < 0.2
    return {}, {"hits": {name: [times.tolist(), numpy.round(weights, 3).tolist()] for name, (times, weights) in hits.items()}, "counts": counts,
      "bars": earMusic.barsOf(counts, hits, chords, harmony), "key": earMusic.keyOf(harmony) if isTonal else None, "chords": chords if isTonal else [],
      "notes": [] if parts is None else earMusic.melodyOf(parts.samples["voice"], ear.part("voice")), "sections": earMusic.sectionsOf(features, step),
      "swells": earMusic.swellsOf(heard)}
  told = ear.kept.get("music", described, make)[1]
  told["hits"] = {name: (numpy.array(times), numpy.array(weights)) for name, (times, weights) in told["hits"].items()}
  return Music(**told)


def loudnessWords(ear):
  heard = ear.heard
  if heard.loudness is None:
    return "too quiet to measure: as good as silent"
  peak = "" if heard.peak is None else f", its highest peak {heard.peak:+.1f} dBFS"
  return f"{heard.loudness:.1f} LUFS in all, its loud and quiet parts {heard.loudnessRange:.0f} LU apart{peak}"


def levelIn(series, start, stop):
  """The loudness of a stretch of a series of step levels, in LUFS."""
  part = series[int(start * stepsASecond):max(int(start * stepsASecond) + 1, int(stop * stepsASecond))]
  return float(-0.691 + decibels((10 ** ((part + 0.691) / 10)).mean())) if len(part) else -100.0


def characterWords(heard, start, stop):
  """How a stretch sounds, in words that follow from its spectrum: dark or bright, thin or full, dense or sparse."""
  low, high = int(start * stepsASecond), max(int(start * stepsASecond) + 1, int(stop * stepsASecond))
  loud = heard.momentary[low:high] > -60
  if not loud.any():
    return "silent"
  bright = float(numpy.median(heard.bright[low:high][loud]))
  starts = len(earMeasures.onsetsIn(heard.onset[low:high].sum(1))) / max(0.1, stop - start)
  return ", ".join(["dark" if bright < 220 else "bright" if bright > 1100 else "neither dark nor bright", f"{starts:.0f} onsets a second" if starts >= 1.5 else "hardly anything struck in it",
    *(["wide"] if float(numpy.median(heard.alike[low:high][loud])) < 0.5 else [])])


def countWords(music):
  if not music.counts:
    return "no even pulse was found"
  first = music.counts[0]
  others = ", ".join(f"{count['beatsPerMinute']:g} ({count['why'].split(';')[0]})" for count in music.counts[1:3])
  bar = f"; bars of {music.bars[0]['beatsPerBar']} likely start at {music.bars[0]['first']:.2f} s and every {music.bars[0]['beatsPerBar'] * 60 / first['beatsPerMinute']:.2f} s on" if music.bars else ""
  return f"likeliest counted at {first['beatsPerMinute']:g} beats a minute ({first['why']}), {earMusic.sureOfCount(music.counts)}; it can also be counted at {others}{bar}"


def keyWords(music):
  if music.key is None:
    return "no key: there is no tone to speak of"
  name, ahead, second, fit = music.key
  return f"the key is {'likely' if ahead > 0.05 and fit > 0.6 else 'at a guess'} {name}" + (f", or {second}" if ahead < 0.12 else "")


def entrancesOf(ear, start, stop):
  """[(seconds, what, importance)] of what comes in and goes out: the parts, the drums' kinds, named sounds, lines of
  words, faults and swells."""
  events = []
  for name, stretches in ear.presence().items():
    loud = ear.part(name).loudness
    for begin, end in stretches:
      level = levelIn(ear.part(name).level, begin, end)
      if level < (loud or 0) - 20:
        continue
      long = min(1.0, (end - begin) / 4)
      events += [(begin, f"{partWords[name]} come{'s' if name != 'drums' and name != 'other' else ''} in at {level:.0f} LUFS", 1.5 + long),
        (end, f"{partWords[name]} {'stop' if name in ('drums', 'other') else 'stops'}", 1.2 + long)]
  for begin, end, text, sure in ear.lines():
    doubt = "" if sure >= earWords.sureFrom else f" (sure {sure:.2f})"
    events.append((begin, f"\"{text}\"{doubt}, to {clock(end)}", 3.0))
  if ear.names:
    events += [(begin, f"sounds like {name}, to {clock(end)} ({likely:.2f})", 1.0 + likely) for name, begin, end, likely in ear.names[:7]]
  events += [(fault.start, faultWords(fault), 4.0) for fault in ear.faults]
  events += [(begin, f"it {kind} by {abs(size):.0f} dB" + (f" to {clock(end)}" if kind == "builds up" else ""), 2.8) for kind, begin, end, size in ear.music().swells]
  return sorted(event for event in events if start <= event[0] < stop)


faultTexts = {
  "over": lambda fault: f"{fault.count} samples beyond full scale, up to {fault.size:+.1f} dB: cut off wherever this is played or stored in whole numbers",
  "flatTop": lambda fault: f"tops cut flat at {fault.size:+.1f} dB ({fault.count} samples): clipped",
  "click": lambda fault: "a click" if fault.count == 1 else f"{fault.count} clicks",
  "hole": lambda fault: f"a hole of {fault.size:.0f} ms in the sound",
  "cutShort": lambda fault: f"the sound is cut off within 4 ms ({fault.size:.0f} dB down)",
  "hum": lambda fault: f"mains hum at {fault.count} Hz and its multiples, {fault.size:.0f} dBFS, heard where it is quiet",
  "cancels": lambda fault: f"the sides cancel each other: played from one speaker {fault.size:.0f} dB are lost"}


def faultWords(fault):
  return faultTexts[fault.name](fault)


def repeatedHits(times, start, stop):
  """A drum's hits in words: told as one where they come evenly."""
  inside = times[(times >= start) & (times < stop)]
  if len(inside) < 3:
    return None
  gaps = numpy.diff(inside)
  usual = float(numpy.median(gaps))
  even = float((numpy.abs(gaps - usual) < 0.04).mean())
  return f"{len(inside)} times, " + (f"every {usual:.2f} s" if even > 0.75 else f"mostly {usual:.2f} s apart" if even > 0.45 else "unevenly")


def coveredWords(ear, start, stop):
  """What covers the voice in a stretch, and where: the bands in which the rest is louder than the voice."""
  voice = earParts.bandLevels(ear.part("voice"), int(start * stepsASecond), int(stop * stepsASecond))
  others = {name: earParts.bandLevels(ear.part(name), int(start * stepsASecond), int(stop * stepsASecond)) for name in ("drums", "bass", "other")}
  covered = []
  for place, (name, low, high) in enumerate(bands[2:6], 2):
    rest = decibels(sum(10 ** (level[place] / 10) for level in others.values()))
    if rest > voice[place] + 1:
      loudest = max(others, key=lambda part: others[part][place])
      covered.append(f"{partWords[loudest]} cover its {name} ({low} to {high} Hz) by {rest - voice[place]:.0f} dB")
  return "; ".join(covered)


def earFindingsOf(ear, start, stop):
  """What of a stretch of a sound is worth pointing at, as Findings."""
  found, heard = [], ear.heard
  kinds = {"over": (certain, 80), "flatTop": (likely, 70), "click": (likely, 60), "hole": (likely, 72), "cutShort": (toLookAt, 42), "hum": (likely, 50), "cancels": (likely, 58)}
  for fault in ear.faults:
    if fault.stop > start and fault.start < stop:
      kind, weight = kinds[fault.name]
      found.append(Finding(found=fault.name, text=faultWords(fault), weight=weight, method="faults", sureness="measured" if kind == certain else "likely", isA=act, kind=kind,
        start=fault.start, stop=fault.stop))
  music = ear.music()
  if ear.parts is not None:
    pumping = earMeasures.pumpingOf(ear.part("other"), music.hits["kick"][0])
    if pumping and pumping["fall"] > 2 and pumping["share"] > 0.7:
      found.append(Finding(found="pumping", text=f"the other instruments fall by {pumping['fall']:.0f} dB after {100 * pumping['share']:.0f}% of the kicks and come back: a mix that "
        "pumps, or is meant to", weight=30, method="parts", sureness="measured on the separated parts", isA=act, kind=taste, start=start, stop=stop))
    clear = ear.audibility()
    for begin, end, text, sure in ear.lines():
      if begin < stop and end > start:
        share = float(clear[int(begin * 10):int(end * 10) + 1].mean()) if len(clear) > int(begin * 10) else 1.0
        if share < 0.4:
          found.append(Finding(found="buriedWords", text=f"\"{text}\" is hard to make out: only {100 * share:.0f}% of the voice stands clear of the rest; " + coveredWords(ear, begin, end),
            weight=48 + 40 * (0.45 - share), method="parts", sureness="measured on the separated parts", isA=act, kind=likely, start=begin, stop=end))
  noise = earMeasures.noiseOf(heard)
  if noise is not None and noise > -55:
    found.append(Finding(found="noise", text=f"the quietest parts lie on a noise of {noise:.0f} LUFS", weight=25 + (noise + 60), method="faults", sureness="measured", isA=act, kind=toLookAt,
      start=start, stop=stop))
  return found + list(soundingShots(ear, start, stop))


def soundingShots(ear, start, stop):
  """Of a cut: each sounding shot whose sound starts later, ends earlier or lies far under the rest, and steps where one
  meets another; the mix before the whole cut's gain."""
  shots = getattr(ear.subject, "soundingShots", None)
  if shots is None:
    return
  for one in shots():
    if one["stop"] <= start or one["start"] >= stop:
      continue
    where = {"start": one["start"], "stop": one["stop"], "method": "levels"}
    name = f"shot {one['shot']} on {one['track']}"
    if one["firstHeard"] is None:
      yield Finding(found="silentShot", text=f"{name} is never heard: nothing in it is louder than -60 dBFS", weight=66, sureness="measured", isA=act, kind=likely, **where)
      continue
    late, early = one["firstHeard"] - one["start"], one["stop"] - one["lastHeard"]
    if late > 0.25 or early > 0.25:
      yield Finding(found="lateSound", text=f"{name} stands from {clock(one['start'])} to {clock(one['stop'])} and is heard from {clock(one['firstHeard'])} to {clock(one['lastHeard'])}"
        + ("; the song stays ducked under its silence" if one["ducksSong"] else ""), weight=36 if one["ducksSong"] else 12, sureness="measured", isA=act if one["ducksSong"] else fact,
        kind=likely if one["ducksSong"] else None, **where)
    if one["under"] is not None and one["under"] < -18:
      yield Finding(found="coveredShot", text=f"{name} lies {-one['under']:.0f} dB under everything else that sounds with it: hardly heard", weight=40, sureness="measured, before the "
        "whole cut's gain", isA=act, kind=toLookAt, **where)
    if one["jump"] is not None and one["jump"] > 0.05:
      yield Finding(found="joinJump", text=f"where {name} {one['jumpAt']} the wave jumps by {one['jump']:.2f} of full scale: a click at the join, which a short fade takes away", weight=55,
        sureness="measured", isA=act, kind=likely, **{**where, "start": one["jumpTime"], "stop": one["jumpTime"] + 0.01})


def intelligibility(ear):
  """How much of the words the recognizer got from the whole mix of those it got from the voice alone, in words."""
  if not ear.written:
    return None
  mixed = earWords.writtenDown(ear.subject, ear.kept, "mix", ear.subject.sound, "en")
  share, missed = earWords.heardOf(" ".join(line["text"] for line in ear.written), " ".join(line["text"] for line in mixed))
  if share is None:
    return None
  examples = "; ".join(f"\"{one}\" as \"{other or 'nothing'}\"" for one, other in missed[:4])
  return f"written down from the mix, {100 * share:.0f}% of the words agree with those from the voice alone" + (f"; it heard {examples}" if examples else "")


def requireAsked(subject, begin, stop, detail, names, language):
  if detail not in details:
    raise ProjectError(f"detail is one of {list(details)}, got {detail!r:.40}")
  if detail == "moment" and stop - begin > longestMoment:
    raise ProjectError(f"the detail moment tells at most {longestMoment} seconds; give start and end nearer to each other, or ask for close")
  if len(names) > 12 or any(not isinstance(name, str) or not name.strip() or len(name) > 60 for name in names):
    raise ProjectError("listenFor holds up to 12 sounds, each in a few words such as \"a creaking door\"")
  if language is not None and (not isinstance(language, str) or not language.isalpha() or not 2 <= len(language) <= 3):
    raise ProjectError(f"language is a code of two letters, such as en or de, got {language!r:.40}")
  if names:
    requireModels(subject.tools, "listening for sounds named in words")
  return tuple(name.strip() for name in names)


def listen(subject, start, end, detail, names=(), language="en", cursor=None):
  """The answer of the tool listen."""
  if not subject.hasSound:
    raise ProjectError(f"{subject.name} has no sound to listen to")
  begin, stop = (float(time) for time in subject.span(cursor if cursor is not None else start, end))
  names = requireAsked(subject, begin, stop, detail, names, language)
  installed = whatIsMissing(subject.tools) is None
  ear = hearing(subject, installed, language, names)
  music, heard = ear.music(), ear.heard
  lines = [Line(f"{clock(begin)} to {clock(stop)} of {subject.name}: {loudnessWords(ear)}", 9.0)]
  following = None
  if heard.loudness is not None:
    if detail == "whole":
      lines += wholeLines(ear, music, begin, stop)
    else:
      lines += [Line(f"in this stretch {levelIn(heard.level, begin, stop):.1f} LUFS, {characterWords(heard, begin, stop)}", 8.0)]
      if detail == "moment":
        lines += momentLines(ear, begin, stop)
      events = entrancesOf(ear, begin, stop)
      if len(events) > mostEvents:
        following = f"{events[mostEvents][0]:.2f}"
        events = events[:mostEvents]
      lines += [Line(f"{clock(time)} {what}", importance) for time, what, importance in events]
  tag = f"{int(begin * 1000):07d}-{int(stop * 1000):07d}"
  pictures = [{**earPictures.soundSheet(subject.context, ear, begin, stop, f"listen-{tag}"), "why": "everything that sounds, on one axis of time"}]
  if detail != "whole":
    pictures.append({**earPictures.balancePicture(subject.context, ear, begin, stop, f"balance-{tag}"), "why": "which part is loudest in which range, against the whole sound's own balance"})
  used = ["levels", "faults", "music", *(["parts", "words", "names"] if installed else [])]
  limits = ("every sample measured" + ("" if installed else f"; no model asked, so no words, parts or names of sounds ({whatIsMissing(subject.tools)})") + (
    "" if language in ("en", None) else "; words are timed by the line only: the aligner knows English") + "; not judged: whether it is pleasant, how a voice feels, what a listener will take from it")
  return answered(subject, detail, lines, earFindingsOf(ear, begin, stop), pictures, limits, {name: ways[name] for name in used}, limit=earLimits[detail], cursor=following,
    stretch={"start": f"{begin:.3f}", "endExclusive": f"{stop:.3f}"})


earLimits = {"whole": 9000, "close": 14000, "moment": 9000}
mostEvents = 60


def wholeLines(ear, music, begin, stop):
  """The whole of a sound in a few lines: its music, its sections, who is there when, its words."""
  heard, lines = ear.heard, []
  if music.counts:
    lines.append(Line(countWords(music), 7.0))
  if music.key is not None:
    lines.append(Line(keyWords(music) + (f"; the chords mostly {', '.join(mainChords(music))}" if mainChords(music) else ""), 5.0))
  if len(music.sections) > 1:
    for place, (first, last, letter) in enumerate(music.sections):
      if last > begin and first < stop:
        there = [partWords[name].removeprefix("the ") for name, stretches in ear.presence().items()
          if sum(max(0, min(end, last) - max(start, first)) for start, end in stretches) > 0.4 * (last - first)]
        again = sum(other[2] == letter for other in music.sections[:place])
        lines.append(Line(f"section {letter}{' again' if again else ''}, {clock(first)} to {clock(last)}: {levelIn(heard.level, first, last):.0f} LUFS, "
          f"{characterWords(heard, first, last)}" + (f"; {', '.join(there)}" if there else ""), 6.0))
  for kind, first, last, size in music.swells:
    if begin <= first < stop:
      lines.append(Line(f"it {kind} by {abs(size):.0f} dB " + (f"from {clock(first)} to {clock(last)}" if kind == "builds up" else f"at {clock(first)}"), 4.5))
  hits = {name: repeatedHits(times, begin, stop) for name, (times, _) in music.hits.items()}
  if any(hits.values()):
    lines.append(Line("struck: " + "; ".join(f"{name} {told}" for name, told in hits.items() if told), 4.0))
  if ear.names:
    lines.append(Line(f"by name, at a guess: {'; '.join(namesTold(ear, begin, stop))}", 3.5))
  sung = [line for line in ear.lines() if line[1] > begin and line[0] < stop]
  if sung:
    if told := intelligibility(ear):
      lines.append(Line(told, 4.8))
    lines += [Line(f"  {clock(first)} \"{text}\"" + ("" if sure >= earWords.sureFrom else f" (sure {sure:.2f})"), 2.0 + sure) for first, _, text, sure in sung]
  if music.notes:
    inside = [note for note in music.notes if begin <= note[0] < stop]
    if len(inside) >= 4:
      low, high = min(inside, key=lambda note: note[3]), max(inside, key=lambda note: note[3])
      lines.append(Line(f"the voice sings from {low[2]} (at {clock(low[0])}) to {high[2]} (at {clock(high[0])})", 3.8))
  return lines


def namesTold(ear, begin, stop):
  """The likeliest named sounds of a stretch, each once with all its times."""
  times = {}
  for name, first, last, _ in ear.names[:16]:
    if last > begin and first < stop:
      times.setdefault(name, []).append((first, last))
  return [f"{name} " + ", ".join(f"{clock(first)}-{clock(last)}" for first, last in sorted(spans)[:4]) for name, spans in list(times.items())[:7]]


def mainChords(music):
  held = {}
  for start, stop, name, share in music.chords:
    if share > 0.45:
      held[name] = held.get(name, 0.0) + stop - start
  return sorted(held, key=lambda name: -held[name])[:5]


def momentLines(ear, begin, stop):
  """A few seconds taken apart: each part's level, what covers the voice, words one by one, chords, notes, hits."""
  heard, music, lines = ear.heard, ear.music(), []
  if ear.parts is not None:
    levels = {name: levelIn(ear.part(name).level, begin, stop) for name in earParts.partNames}
    lines.append(Line("levels: " + ", ".join(f"{partWords[name]} {level:.0f} LUFS" for name, level in sorted(levels.items(), key=lambda one: -one[1])), 7.0))
    clear = ear.audibility()[int(begin * 10):int(math.ceil(stop * 10))]
    if levels["voice"] > -45 and len(clear):
      covered = coveredWords(ear, begin, stop)
      lines.append(Line(f"{100 * float(clear.mean()):.0f}% of the voice stands clear of the rest" + (f"; {covered}" if covered else ""), 6.5))
  spoken = [word for word in ear.words or () if word.start is not None and word.stop > begin and word.start < stop]
  if spoken:
    lines.append(Line("words: " + " ".join(f"{word.text}[{word.start:.2f}" + (f" ?{word.sureness:.2f}" if word.sureness < earWords.sureFrom else "") + "]" for word in spoken), 6.0))
  chords = [f"{name} from {clock(start)}" for start, end, name, share in music.chords if end > begin and start < stop and share > 0.4]
  if chords:
    lines.append(Line("chords, at a guess: " + ", ".join(chords[:10]), 3.0))
  notes = [f"{name} {start:.2f}" for start, end, name, _ in music.notes if end > begin and start < stop]
  if notes:
    lines.append(Line("sung notes: " + ", ".join(notes[:24]), 3.2))
  for name, (times, _) in music.hits.items():
    inside = times[(times >= begin) & (times < stop)]
    if len(inside):
      lines.append(Line(f"{name} at " + ", ".join(f"{time:.2f}" for time in inside[:24]), 3.4))
  shares = heard.spectrum[int(begin * stepsASecond):int(stop * stepsASecond)]
  balance = decibels((10 ** (shares / 10)).mean(0))
  lines.append(Line("balance: " + ", ".join(f"{name} {level:.0f}" for (name, _, _), level in zip(bands, balance)) + " dB", 3.6))
  return lines
