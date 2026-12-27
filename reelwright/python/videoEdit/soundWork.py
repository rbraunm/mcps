"""Work on sound that leaves something in the project: a sound parted, a voice lifted out, words written down, lyrics laid on
the song, a voice line or an effect or music made, and a shot moved by what sounds.

Who does the work is chosen by the call: local, the models on this machine, or elevenLabs, which is sent the sound or
the text and is paid. A project may state which it takes when nothing is said (soundServices.json); without that it is
local. One is never put in the place of the other: what the chosen one cannot do is refused, naming the other. A
result is kept on this machine by the content it was made from, who made it, with which model and settings, so the
same work is not done, or paid, twice."""
import dataclasses
import os
import re
import tempfile
from fractions import Fraction

import numpy

from videoEdit import earParts, earWords, songMap, sourceLibrary
from videoEdit.earAccount import hearing
from videoEdit.earMeasures import heardBy, stepsASecond
from videoEdit.elevenLabs import ElevenLabs, modelNames, usualVoice
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import Keyframe
from videoEdit.mediaTools import MediaError
from videoEdit.modelRunner import modelOf, models, requireModels, runner
from videoEdit.perceivedMedia import Kept, digest, soundRate, subjectOf
from videoEdit.projectFiles import ProjectError, changeModel, derivedFolder, makingDerived, readModel, requirePlainName, unfinished
from videoEdit.strictModel import StrictModel

soundsFolderName, choiceFileName = "sounds", "soundServices.json"
providers = ("local", "elevenLabs")
jobs = ("separate", "isolate", "transcribe", "alignLyrics")
makes = ("speech", "effect", "music")
workRule = 1
longestText = 3000
followed = ("drums", "bass", "voice", "other", "mix", "kick", "snare", "cymbal", "beats")


class SoundChoice(StrictModel):
  """Who does sound work in a project when a call does not say."""
  provider: str


def choicePath(folder):
  return os.path.join(folder, choiceFileName)


def providerOf(folder, asked):
  """Who does a piece of work: as asked, or as the project states, or local."""
  chosen = asked
  if chosen is None:
    chosen = readModel(choicePath(folder), SoundChoice).provider if os.path.exists(choicePath(folder)) else "local"
  if chosen not in providers:
    raise ProjectError(f"provider is one of {list(providers)}, got {chosen!r:.40}")
  return chosen


def setProvider(folder, provider):
  if provider not in providers:
    raise ProjectError(f"provider is one of {list(providers)}, got {provider!r:.40}")
  changeModel(folder, choicePath(folder), SoundChoice, lambda _: SoundChoice(provider=provider))


@dataclasses.dataclass
class Work:
  """What a job left behind: files by name, words, and what an answer says of who made it."""
  files: dict
  words: list
  madeBy: dict


class Worker:
  """One tool call's work on sound for a project."""

  def __init__(self, context, tool, provider):
    self.context, self.tools, self.provider = context, context.tools, provider
    self.kept = Kept(context.tools)
    self.service = ElevenLabs(context.tools, os.path.basename(context.folder), tool) if provider == "elevenLabs" else None

  def key(self, **described):
    return {"rule": workRule, "provider": self.provider, **described}

  def once(self, described, make):
    """(what a service gave, the ledger's word on it) of a paid piece of work, bought once: files as arrays of bytes, the
    rest as plain values."""
    paid = {}

    def bought():
      files, told, entry = make(digest(described))
      paid.update(entry)
      return {name: numpy.frombuffer(content, numpy.uint8) for name, content in files.items()}, told
    files, told = self.kept.get("bought", described, bought)
    return {name: content.tobytes() for name, content in files.items()}, told, paid or {"fromThisMachine": "it was made before and is not paid again", "chargedCredits": 0}

  def said(self, model, paid=None):
    return {"provider": self.provider, "model": model, **({"leftThisMachine": "the sound or text was sent to ElevenLabs", **paid} if self.service else
      {"leftThisMachine": "nothing"})}


def soundFor(subject):
  if not subject.hasSound:
    raise ProjectError(f"{subject.name} has no sound to work on")
  return subject.sound()


def logged(context, name, content, extension, description, tags, replace):
  """Puts a made sound into the project's sounds folder and logs it as a source."""
  path = os.path.join(derivedFolder(context.folder, soundsFolderName), f"{name}.{extension}")
  with makingDerived(context.folder), unfinished(path) as partial, open(partial, "wb") as written:
    written.write(content)
  sourceLibrary.logSource(context.tools, context.roots, context.folder, path, name, replace)
  sourceLibrary.annotateSource(context.folder, name, description, tags, [])
  return {"source": name, "file": path}


def requireFree(context, names, replace):
  """Names for new sources, checked before anything is made or paid."""
  for name in names:
    requirePlainName(name, "a source's name")
    if name in sourceLibrary.loggedNames(context.folder) and not replace:
      raise ProjectError(f"a source named {name} is already logged; give another name, or replace to make it again")


def asFlac(tools, samples):
  """A sound [sample, 2] at soundRate as a FLAC file of 24 bits, which holds it without loss."""
  with tempfile.TemporaryDirectory() as folder:
    raw, made = os.path.join(folder, "sound.f32"), os.path.join(folder, "sound.flac")
    samples.astype(numpy.float32).tofile(raw)
    tools.runFFmpeg(["-f", "f32le", "-ar", str(soundRate), "-ac", "2", "-i", raw, "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24", "-y", made])
    with open(made, "rb") as found:
      return found.read()


def workOnSound(context, job, source, song, name, provider, language, lyrics, start, end, replace):
  """The answer of the tool workOnSound."""
  if job not in jobs:
    raise ProjectError(f"job is one of {list(jobs)}, got {job!r:.40}")
  if job == "alignLyrics" and source is not None:
    raise ProjectError("alignLyrics lays the song's lyrics on the song; it takes no source")
  if lyrics is not None and job != "alignLyrics":
    raise ProjectError("lyrics go with the job alignLyrics")
  if (start is not None or end is not None) and job != "alignLyrics":
    raise ProjectError("start and end go with the job alignLyrics: the stretch of the song the lyrics are of")
  worker = Worker(context, "workOnSound", providerOf(context.folder, provider))
  subject = subjectOf(context, source=source, song=song or job == "alignLyrics")
  base = name if name is not None else re.sub(r"[^A-Za-z0-9._-]", "-", source or "song")
  if job == "alignLyrics":
    return lyricsLaid(worker, subject, lyrics, subject.span(start, end), replace)
  return {"separate": separated, "isolate": isolated, "transcribe": transcribed}[job](worker, subject, base, language, replace)


def separated(worker, subject, base, language, replace):
  context, samples = worker.context, soundFor(subject)
  if worker.service is None:
    requireModels(worker.tools, "parting a sound")
    requireFree(context, [f"{base}-{part}" for part in earParts.partNames], replace)
    parts = earParts.partsOf(subject, worker.kept)
    files, model, paid = {part: (asFlac(worker.tools, parts.samples[part]), "flac") for part in earParts.partNames}, modelOf("separate"), None
  else:
    found, _, paid = worker.once(worker.key(job="separate", model=modelNames["separate"], sound=subject.soundKey), lambda key: paidFiles(worker.service.separate(samples, soundRate, key)))
    named = {"vocals": "voice"}
    files, model = {named.get(part, part): (content, "mp3") for part, content in found.items()}, modelNames["separate"]
    requireFree(context, [f"{base}-{part}" for part in files], replace)
  said = worker.said(model, paid)
  made = [logged(context, f"{base}-{part}", content, extension, f"the {part} of {subject.name}, separated by {model} ({worker.provider})", ["separated", part], replace)
    for part, (content, extension) in files.items()]
  return {"job": "separate", "made": made, **said, "limits": "a separated part holds traces of the others, and what was covered is made up: listen to a part alone before it is used alone"}


def paidFiles(result):
  files, paid = result
  return files if isinstance(files, dict) else {"sound": files}, {}, paid


def isolated(worker, subject, base, language, replace):
  context, samples = worker.context, soundFor(subject)
  name = f"{base}-voice" if base == (subject.name if subject.kind == "source" else "song") else base
  requireFree(context, [name], replace)
  if worker.service is None:
    requireModels(worker.tools, "lifting a voice out of a sound")
    content, extension, model, paid = asFlac(worker.tools, earParts.partsOf(subject, worker.kept).samples["voice"]), "flac", modelOf("separate"), None
  else:
    found, _, paid = worker.once(worker.key(job="isolate", model=modelNames["isolate"], sound=subject.soundKey), lambda key: paidFiles(worker.service.isolate(samples, soundRate, key)))
    content, extension, model = found["sound"], "mp3", modelNames["isolate"]
  made = logged(context, name, content, extension, f"the voice of {subject.name}, lifted out by {model} ({worker.provider})", ["separated", "voice"], replace)
  return {"job": "isolate", "made": [made], **worker.said(model, paid),
    "limits": "the local model was made for songs and takes any voice from anything else; how clean it came out is for an ear" if worker.service is None else "how clean it came out is for an ear"}


def transcribed(worker, subject, base, language, replace):
  samples = soundFor(subject)
  if worker.service is None:
    requireModels(worker.tools, "writing down words")
    ear = hearing(subject, True, language or "en")
    lines = [{"start": f"{start:.2f}", "end": f"{stop:.2f}", "text": text, "sure": round(sure, 2)} for start, stop, text, sure in ear.lines()] or \
      [{"start": f"{line['start']:.2f}", "end": f"{line['end']:.2f}", "text": line["text"]} for line in ear.written or ()]
    words = [[word.text, word.start, word.stop, round(word.sureness, 2)] for word in ear.words or () if word.start is not None]
    model, paid, events = f"{modelOf('transcribe')} and {modelOf('align')}", None, []
  else:
    _, told, paid = worker.once(worker.key(job="transcribe", model=modelNames["transcribe"], sound=subject.soundKey, language=language),
      lambda key: unpackedWords(worker.service.transcribe(samples, soundRate, language, key)))
    lines, words, model, events = inLines(told["words"]), [[word["text"], word["start"], word["end"], word["speaker"]] for word in told["words"]], modelNames["transcribe"], told["events"]
  answer = {"job": "transcribe", "of": subject.name, "lines": lines, "words": words, **({"events": events} if events else {}), **worker.said(model, paid),
    "limits": "sure is how plainly each word's own letters sound where it was laid; under 0.4 another word was likely said" if worker.service is None else
      "the service gives no sureness a word; invented names and sung words are what it hears them as"}
  most = 9000
  if len(str(answer)) > most:
    answer["words"] = words[:max(0, int(len(words) * (most - len(str({**answer, "words": []}))) / max(1, len(str(words)))))]
    answer["leftOut"] = f"{len(words) - len(answer['words'])} of {len(words)} words with their times: listen with start and end, detail moment, tells them a few seconds at a time"
  return answer


def unpackedWords(result):
  told, paid = result
  return {}, told, paid


def inLines(words):
  """Words as lines, parted at pauses of half a second, at another speaker and after a sentence."""
  lines, line = [], []
  for word in words:
    if line and (word["start"] - line[-1]["end"] > 0.5 or word["speaker"] != line[-1]["speaker"] or line[-1]["text"][-1:] in ".!?"):
      lines.append(line)
      line = []
    line.append(word)
  lines += [line] if line else []
  return [{"start": f"{line[0]['start']:.2f}", "end": f"{line[-1]['end']:.2f}", "text": " ".join(word["text"] for word in line), "speaker": line[0]["speaker"]} for line in lines]


def wordTimes(words, start, stop):
  """[start, end] of each word of a laid line; one that could not be placed lies evenly between those either side of it."""
  known = [(place, max(start, min(stop, word.start)), max(start, min(stop, word.stop))) for place, word in enumerate(words) if word.start is not None]
  starts = numpy.interp(range(len(words) + 1), [place for place, _, _ in known] + [len(words)], [time for _, time, _ in known] + [stop])
  starts, ends = numpy.maximum.accumulate(starts), {place: end for place, _, end in known}
  return [[f"{starts[place]:.2f}", f"{max(starts[place], min(starts[place + 1], ends.get(place, stop))):.2f}"] for place in range(len(words))]


def lyricsLaid(worker, subject, lyrics, span, replace):
  """Lays lyrics on a stretch of the song and records their times in the song map: those given, a line each, or those
  it holds. Lines outside the stretch are not kept: the map then holds the lines that were laid."""
  context, song = worker.context, songMap.loadSong(worker.context.folder)
  texts = [line.strip() for line in lyrics if line.strip()] if lyrics is not None else [line.text for line in song.lyrics]
  if not texts:
    raise ProjectError("there are no lyrics to lay on the song: give lyrics, a list of its lines in order, or record them first with setSongLyrics")
  if lyrics is not None and song.lyrics and not replace and [line.text for line in song.lyrics] != texts:
    raise ProjectError("the song map holds other lyric lines; replace puts the given ones in their place")
  samples, (begin, stretchEnd) = soundFor(subject), (float(time) for time in span)
  if worker.service is None:
    requireModels(worker.tools, "laying lyrics on a song")
    parts = earParts.partsOf(subject, worker.kept)
    words = earWords.laid(subject, worker.kept, "voice", lambda: parts.samples["voice"], texts, begin, stretchEnd)
    model, paid = f"{modelOf('align')} on the voice part by {modelOf('separate')}", None
    sureOf = lambda placed: round(float(numpy.mean([word.sureness for word in placed])), 2)
  else:
    _, told, paid = worker.once(worker.key(job="align", model=modelNames["align"], sound=subject.soundKey, texts=texts, span=[begin, stretchEnd]), lambda key: unpackedWords(
      worker.service.align(samples[int(begin * soundRate):int(stretchEnd * soundRate)], soundRate, "\n".join(texts), key)))
    owners = [number for number, text in enumerate(texts) for _ in text.split()]
    if len(owners) != len(told):
      raise MediaError(f"ElevenLabs laid {len(told)} words where the lyrics have {len(owners)}, so the lines cannot be told apart; nothing was recorded")
    words = [earWords.Word(word["text"], word["start"] + begin, word["end"] + begin, word["loss"], line) for word, line in zip(told, owners)]
    model, sureOf = modelNames["align"], lambda placed: None
  lines, told, last = [], [], 0.0
  length = float(song.duration)
  for number, text in enumerate(texts):
    placed = [word for word in words if word.line == number and word.start is not None]
    if not placed:
      raise ProjectError(f"no word of the line {text!r:.60} could be placed; the aligner knows the letters of English: spell numbers out")
    start, stop = max(last, round(placed[0].start, 2)), round(placed[-1].stop, 2)
    stop = min(max(stop, start + 0.05), length)
    lines.append({"start": f"{start:.2f}", "end": f"{stop:.2f}", "text": text, "words": wordTimes([word for word in words if word.line == number], start, stop)})
    told.append({"line": number + 1, "start": f"{start:.2f}", "end": f"{stop:.2f}", "text": text[:60], **({"sure": sureOf(placed)} if sureOf(placed) is not None else
      {"loss": round(float(numpy.mean([word.sureness for word in placed])), 2)})})
    last = stop
  songMap.changeSong(context.folder, lyrics=lines)
  # A line that takes far longer than its words do was torn apart: a word of it was found elsewhere.
  torn = [line["line"] for line in told if float(line["end"]) - float(line["start"]) > 2 + 1.2 * len(texts[line["line"] - 1].split())]
  doubtful = sorted({*torn, *(line["line"] for line in told if line.get("sure", 1) < 0.5)})
  return {"job": "alignLyrics", "lyrics": told, **({"doubtfulLines": doubtful} if doubtful else {}), **worker.said(model, paid),
    "limits": "the lines were laid in their order wherever they fit best; a doubtful line is one the singer sings otherwise, or elsewhere: check it with listen, and give start "
      "and end where the lyrics are of a part of the song",
    "recorded": "the song map's lyric lines now have these times, and each of their words the time it is sung (animateLyrics colours them by it)"}


def makeSound(context, kind, text, name, seconds, voice, provider, replace):
  """The answer of the tool makeSound."""
  if kind not in makes:
    raise ProjectError(f"kind is one of {list(makes)}, got {kind!r:.40}")
  if not text.strip() or len(text) > longestText:
    raise ProjectError(f"text is 1 to {longestText} characters, got {len(text)}")
  if kind == "speech" and seconds is not None:
    raise ProjectError("a voice line is as long as its words take; seconds goes with effect and music")
  if kind != "speech" and voice is not None:
    raise ProjectError("voice goes with speech")
  longest, least = {"effect": (30.0, 0.5), "music": (300.0, 3.0), "speech": (0, 0)}[kind]
  length = {"effect": 3.0, "music": 30.0, "speech": 0.0}[kind] if seconds is None else float(seconds)
  if kind != "speech" and not least <= length <= longest:
    raise ProjectError(f"{'an effect' if kind == 'effect' else 'music'} is {least:g} to {longest:g} seconds long, got {length:g}")
  requireFree(context, [name], replace)
  worker = Worker(context, "makeSound", providerOf(context.folder, provider))
  if worker.service is None:
    if kind != "speech":
      raise ProjectError(f"no local model that passes this server's rules makes {'sound effects' if kind == 'effect' else 'music'}; provider elevenLabs does, and is paid")
    if voice is not None:
      raise ProjectError("the local model speaks with one voice; voice names a voice of elevenLabs")
    requireModels(worker.tools, "speaking a line")
    held, _ = worker.kept.get("spoken", worker.key(kind=kind, text=text, model=models["speak"]["revision"]), lambda: ({"sound": runner.run(worker.tools, "speak", text=text)}, {}))
    samples = numpy.repeat(held["sound"][:, None], 2, 1)
    content, extension, model, paid = asFlac(worker.tools, samples), "flac", modelOf("speak"), None
  else:
    make = {"speech": lambda key: worker.service.speech(text, voice, key), "effect": lambda key: worker.service.effect(text, length, key), "music": lambda key: worker.service.music(text, length, key)}[kind]
    found, _, paid = worker.once(worker.key(kind=kind, text=text, model=modelNames[kind], seconds=length, voice=(voice or usualVoice) if kind == "speech" else None), lambda key: paidFiles(make(key)))
    content, extension, model = found["sound"], "mp3", modelNames[kind]
  made = logged(context, name, content, extension, f"{kind} by {model} ({worker.provider}): {text[:300]}", ["made", kind], replace)
  subject = subjectOf(type(context)(context.tools, context.roots, context.folder), source=name)
  heard = heardBy(subject, worker.kept)
  return {"made": [made], "kind": kind, "seconds": formatTime(subject.duration), "loudness": None if heard.loudness is None else round(heard.loudness, 1), **worker.said(model, paid),
    "limits": "whether it sounds as meant is for an ear; listen tells its loudness, words and what it sounds like"}


def soundSpending(context, project, settle, limitPerCall, limitPerProject, limitPerMonth, provider, account):
  """The answer of the tool soundSpending."""
  service = ElevenLabs(context.tools, os.path.basename(context.folder), "soundSpending")
  if provider is not None:
    setProvider(context.folder, provider)
  for scope, credits in (("call", limitPerCall), ("project", limitPerProject), ("month", limitPerMonth)):
    if credits is not None:
      service.ledger.setLimit(scope, credits)
  settled = service.settle() if settle else None
  totals = service.ledger.totals()
  recent = service.ledger.entries(os.path.basename(context.folder) if project else None, 12)
  answer = {"provider": providerOf(context.folder, None), **totals, "recent": [{name: entry[name] for name in ("id", "project", "tool", "operation", "units", "unit", "estimate", "charged", "state", "note")
    if entry[name] not in (None, "")} for entry in recent], "ledger": service.ledger.path, **({} if settled is None else {"settling": settled})}
  if account:
    told = service.account()
    charged = sum(total["charged"] for total in totals["byMonth"].values())
    answer["account"] = {**told, "note": f"the account counts everything every program did in its period; this ledger holds {charged} credits of it in all, so what else the account shows was "
      "spent elsewhere or is not counted yet (its counter lags)"}
  return answer


def followSound(context, timeline, shot, value, what, low, high, source, frames, hold):
  """Keyframes for one of a shot's values that go with a sound: with a part's level, or a stroke at each hit that dies
  down over hold frames. Returns (the numbers a frame of the shot, what was heard). low and high are the value where the
  sound is silent and where it is at its loudest."""
  if what not in followed:
    raise ProjectError(f"what is one of {list(followed)}, got {what!r:.40}")
  _, entry = timeline.located(shot)
  first, last = entry.start if frames[0] is None else frames[0], entry.end - 1 if frames[1] is None else frames[1]
  if not entry.start <= first <= last < entry.end:
    raise ProjectError(f"firstFrame to lastFrame lie on the shot's own frames, {entry.start} to {entry.end - 1}, got {first} to {last}")
  if not 1 <= hold <= 240:
    raise ProjectError(f"hold is 1 to 240 frames, got {hold}")
  requireModels(context.tools, "following a part of a sound")
  subject = subjectOf(context, source=source, song=source is None)
  ear = hearing(subject, True)
  rate = float(timeline.frameRate)
  at = lambda frame: float(timeline.songTimeOf(frame)) if source is None else (frame - entry.start) / rate
  times = numpy.array([at(frame) for frame in range(first, last + 1)])
  if what in ("kick", "snare", "cymbal", "beats"):
    music = ear.music()
    if what == "beats":
      if not music.counts:
        raise ProjectError(f"no even pulse was found in {subject.name}, so there are no beats to follow")
      period = 60 / music.counts[0]["beatsPerMinute"]
      hits = numpy.arange(music.counts[0]["phase"] % period, float(subject.duration), period)
      strengths = numpy.ones(len(hits))
    else:
      hits, strengths = music.hits[what]
    level = numpy.zeros(len(times))
    for hit, strength in zip(hits, numpy.minimum(1, strengths)):
      since = (times - hit) * rate
      level = numpy.maximum(level, numpy.where((since > -0.5) & (since < hold), strength * (1 - numpy.clip(since, 0, hold) / hold) ** 2, 0))
    heard = f"{int(((hits >= times[0]) & (hits <= times[-1])).sum())} hits"
  else:
    series = ear.heard if what == "mix" else ear.part(what)
    loud = numpy.interp(times, numpy.arange(len(series)) / stepsASecond, numpy.maximum(series.level, -70))
    smooth = numpy.convolve(numpy.pad(loud, 2, mode="edge"), numpy.ones(5) / 5, "valid")
    top = float(numpy.quantile(numpy.maximum(series.momentary, -70), 0.98))
    level = numpy.clip((smooth - (top - 24)) / 24, 0, 1)
    heard = f"level from {smooth.min():.0f} to {smooth.max():.0f} LUFS"
  if level.max() <= 0:
    raise ProjectError(f"{what} is silent in {subject.name} on those frames, so there is nothing to follow")
  numbers = low + (high - low) * level
  places = [first - entry.start + place for place in range(len(numbers))]
  # A keyframe only where the value turns: between two of them it goes evenly to within a hundredth of its reach.
  kept, reach = [0], abs(high - low) * 0.01
  while kept[-1] < len(numbers) - 1:
    start, stop = kept[-1], kept[-1] + 1
    while stop + 1 < len(numbers) and numpy.abs(numbers[start:stop + 2] - numpy.linspace(numbers[start], numbers[stop + 1], stop + 2 - start)).max() <= reach:
      stop += 1
    kept.append(stop)
  if len(numbers) == 1:
    kept = [0]
  return [Keyframe(frame=places[place], value=Fraction(str(round(float(numbers[place]), 4))), interpolation="linear", bezier=None) for place in kept], heard
