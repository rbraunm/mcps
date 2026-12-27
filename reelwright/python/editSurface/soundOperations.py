"""Operations on sound: what is heard of a shot, a track, the song and the whole mix."""
import dataclasses
import math
from fractions import Fraction
from typing import Literal

import numpy

from editSurface import soundMeasures
from editSurface.registry import Exact, operation
from videoEdit import keyframes, soundFilters, timelineEdits as edits
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import SoundKeyframe
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import Ducking, SoundFilter, soundNumbers, soundSettings

unheard = "how it sounds cannot be told from measurements: someone has to listen"
Kind = Literal["highPass", "lowPass", "lowShelf", "highShelf", "bell", "notch", "gate", "expander", "compressor", "limiter", "deEsser", "denoise", "declick",
  "declip", "drive", "gain", "width", "echo"]
# What makes a sound seem to come from something: what it lets through; how much evener it is, as a compressor's ratio; how loud it
# overloads, in LUFS into the curve of drive; and how much quieter than before it comes out.
characters = {
  "phone": ([("highPass", {"frequency": 320}, {"slope": 24}), ("lowPass", {"frequency": 3300}, {"slope": 48}), ("bell", {"frequency": 1800, "gain": 5, "resonance": 1}, {}),
    ("width", {"amount": 0}, {})], 4, -12, 0),
  "radio": ([("highPass", {"frequency": 220}, {"slope": 24}), ("lowPass", {"frequency": 5000}, {"slope": 24}), ("bell", {"frequency": 1200, "gain": 6, "resonance": Fraction(7, 10)}, {}),
    ("width", {"amount": 0}, {})], 4, -9, 0),
  "behindADoor": ([("lowPass", {"frequency": 520}, {"slope": 24}), ("lowShelf", {"frequency": 160, "gain": 3}, {}), ("bell", {"frequency": 350, "gain": 4, "resonance": 2}, {})],
    None, None, 8),
  "megaphone": ([("highPass", {"frequency": 500}, {"slope": 24}), ("lowPass", {"frequency": 4000}, {"slope": 24}), ("bell", {"frequency": 2200, "gain": 9, "resonance": 2}, {}),
    ("width", {"amount": 0}, {})], 6, -4, 0)}


def made(kind, numbers=None, settings=None):
  return SoundFilter(kind=kind, numbers={name: Fraction(value) for name, value in (numbers or {}).items()},
    settings={name: Fraction(value) for name, value in (settings or {}).items()})


def filtersOf(edit, shot, track, on):
  """(what holds the filters, the field, what it is called)."""
  if sum(given is not None for given in (shot, track, on)) != 1:
    raise ProjectError("a filter lies on a shot, a track, or on: \"song\" or \"mix\": name one")
  if on is not None:
    return edit.cut, f"{on}Filters", f"the {on}"
  owned, what = edits.owner(edit.cut, shot, track)
  if shot is not None:
    if owned.sound is None:
      raise ProjectError(f"{what} has no sound on; setSound with on: true turns it on")
    return owned.sound, "filters", what
  return owned, "filters", what


@operation("sound", "volume gain fade in out mute unmute original sound level pan balance left right pitch semitones retime stretch slow motion sound")
def setSound(edit, shot: int | list[int] | None = None, track: str | None = None, on: bool | None = None, gain: Exact | None = None, pan: Exact | None = None,
    fadeIn: int | None = None, fadeOut: int | None = None, pitch: Exact | None = None, retime: Literal["keepPitch", "withPitch"] | None = None, replace: bool = False):
  """Sets the sound of a shot, of several shots, or the gain and pan of a track. A shot of a picture track is silent until on: true, or
  any other setting, turns its own clip's sound on; on: false turns it off. gain: decibels, -96 to 24; a shot's and its track's add
  up. pan: -1 left to 1 right. fadeIn, fadeOut: frames from and to silence. pitch: semitones up or down at the same length. retime:
  how a shot that is not at speed 1 sounds: keepPitch (stretched, taken when left out) or withPitch (as a tape). gain, pan and pitch
  can be keyframed at any time, whole frames or not. replace: keyframes they have may go."""
  for one in shot if isinstance(shot, list) else [shot]:
    owned, what = edits.owner(edit.cut, one, track)
    holder = owned if one is None else owned.sound
    given = {name: value for name, value in (("gain", gain), ("pan", pan), ("pitch", pitch)) if value is not None}
    keyed = [name for name in given if holder is not None and keyframes.isKeyed(getattr(holder, name, 0))]
    if on is False and holder is not None and (holder.isWorked or keyframes.isKeyed(holder.gain)):
      edit.losing(replace, f"the filters and keyframes of the sound of {what}")
    if keyed:
      edit.losing(replace, f"the keyframes of the {' and '.join(keyed)} of {what}")
    if one is None:
      if on is not None or pitch is not None or retime is not None or fadeIn is not None or fadeOut is not None or not given:
        raise ProjectError(f"{what} has a gain and a pan; fades, pitch and retime are its shots'")
      for name, value in given.items():
        setattr(owned, name, value)
      continue
    if on is None and gain is None and fadeIn is None and fadeOut is None and (pan is not None or pitch is not None or retime is not None):
      edits.setSound(edit.cut, one, None, True, None, None, None) if owned.sound is None else None
    else:
      edits.setSound(edit.cut, one, None, on, gain, fadeIn, fadeOut)
    if on is False:
      continue
    for name, value in (("pan", pan), ("pitch", pitch)):
      if value is not None:
        setattr(owned.sound, name, value)
    if retime is not None or (not owned.playsAsItIs and owned.sound.retime is None):
      owned.sound.retime = retime or "keepPitch"


@operation("sound", "eq equalizer high pass low cut bass treble hum buzz hiss noise reduction gate compressor limiter de-ess click pop crackle clipped distortion echo delay saturation stereo width")
def filterSound(edit, kind: Kind, shot: int | None = None, track: str | None = None, on: Literal["song", "mix"] | None = None, numbers: dict[str, Exact] | None = None,
    settings: dict[str, Exact] | None = None, filter: int | None = None, before: int | None = None, off: bool = False):
  """Puts a filter on the sound of a shot, a track, the song or the whole mix (on), after those it has, or before one of them; with
  filter, a number from 1, changes that one, and off takes it off. numbers, each with what it is when left out, in hertz, decibels
  and seconds, and each a value setKeyframes can move at any time (filter1.frequency; of the song songFilter1, of the mix mixFilter1):
  highPass frequency 80; lowPass frequency 8000; lowShelf, highShelf frequency, gain, resonance; bell frequency 1000, gain, resonance 1
  (higher is narrower); notch frequency 50, resonance 30; gate threshold -45, floor -60, attack, hold, release; expander threshold -40,
  ratio 2, floor -24, attack, release; compressor threshold -20, ratio 3, attack 0.01, release 0.15, knee 6, makeup 0; limiter ceiling
  -1, release 0.08; deEsser frequency 6000, threshold -35, most 10; denoise amount 12; drive amount 6; gain amount 0; width amount 1 (0 is mono); echo
  delay 0.3, feedback 0.3, wet -10, frequency 6000. settings, which stay: ring of echo (1: a shot's repeats go on past its end; 0: they
  stop with it); slope
  of highPass and lowPass (12, 24, 48); harmonics of notch (4 takes a mains hum out with its overtones); noiseStart and noiseEnd of
  denoise, a stretch of the source that is nothing but noise (else its quietest parts are taken for it); sensitivity of declick, 0 to
  1; level of declip, where the recording was cut off (else found). pictures: sound shows it before and after."""
  holder, field, what = filtersOf(edit, shot, track, on)
  held = list(getattr(holder, field))
  if filter is not None and not 1 <= filter <= len(held):
    raise ProjectError(f"{what} has {len(held)} filters, numbered from 1: {[one.kind for one in held]}")
  if off:
    if filter is None or numbers or settings:
      raise ProjectError("off takes the filter numbered filter off, and goes with its number alone")
    del held[filter - 1]
    setattr(holder, field, held)
    return {"filters": [one.kind for one in held]}
  if filter is not None:
    if held[filter - 1].kind != kind:
      raise ProjectError(f"filter {filter} of {what} is a {held[filter - 1].kind}; take it off and put the {kind} in its place (before)")
    changed = held[filter - 1].model_copy(deep=True)
    changed.numbers, changed.settings = {**changed.numbers, **(numbers or {})}, {**changed.settings, **(settings or {})}
    held[filter - 1], place = changed, filter
  else:
    place = len(held) + 1 if before is None else before
    held.insert(place - 1, made(kind, numbers, settings))
  setattr(holder, field, held)
  return {"filter": place, "filters": [one.kind for one in held], "note": unheard}


@operation("sound", "music volume ducking sidechain under speech loudness lufs normalize true peak master")
def setMix(edit, songGain: Exact | None = None, duckUnder: list[str] | None = None, duck: list[str] | None = None, duckBy: Exact | None = None,
    duckFall: int | None = None, duckRise: int | None = None, duckWhen: Literal["shots", "level"] | None = None, threshold: Exact | None = None,
    loudness: Exact | Literal["none"] | None = None, truePeak: Exact | None = None, replace: bool = False):
  """Sets what the mix does with the song and with its own level; what is left out stays. songGain: decibels on every frame.
  duckUnder: the tracks under which the song goes down by duckBy decibels (12), falling over duckFall frames before and rising over
  duckRise after; [] takes it off. duck: what goes down, "song" or tracks, in place of the song alone. duckWhen: shots (under every
  shot with sound there) or level (only while they are heard over threshold, -40). loudness: what the whole mix is brought to in
  LUFS (-14 is what music streaming plays at, -23 European broadcast) with true peaks under truePeak (-1): by one gain, and a limiter
  on the peaks that would pass it, so that the target is reached; none takes it off. replace: keyframes of the song's gain may go."""
  cut = edit.cut
  ofDucking = {"tracks": duckUnder, "ducked": duck, "amount": duckBy, "fall": duckFall, "rise": duckRise, "by": duckWhen, "threshold": threshold}
  given = {name: value for name, value in ofDucking.items() if value is not None}
  if songGain is None and not given and loudness is None and truePeak is None:
    raise ProjectError("give what to set: songGain, the ducking or the loudness")
  if songGain is not None and keyframes.isKeyed(cut.songGain):
    edit.losing(replace, f"the {len(cut.songGain)} keyframes of the song's gain")
  edits.setMix(cut, songGain, None, None, None, None, False if loudness == "none" else loudness, truePeak)
  if duckUnder == []:
    if len(given) > 1:
      raise ProjectError("without tracks to duck under there is no ducking to give numbers to")
    cut.ducking = None
  elif given:
    if cut.ducking is None and duckUnder is None:
      raise ProjectError("nothing ducks yet; duckUnder names the tracks it ducks under")
    quarter = int(cut.frameRate / 4 + Fraction(1, 2))
    held = {"amount": Fraction(12), "fall": quarter, "rise": 2 * quarter} if cut.ducking is None else {name: getattr(cut.ducking, name) for name in ofDucking}
    cut.ducking = Ducking(**{**held, **given})


@operation("sound", "even out loudness match clips to each other normalize dialogue level")
def levelClips(edit, shots: list[int] | None = None, track: str | None = None, to: Exact | None = None, replace: bool = False):
  """Brings the sounds of shots to one loudness by their gains, so that none stands out: shots, or all of a track; to: that loudness in
  LUFS, or, left out, the middle one of theirs. Each is measured as it plays, after its filters. Returns what each was and the
  gain it got. replace: keyframes of a gain may go."""
  cut = edit.held
  numbers = shots if shots is not None else [entry.shot for entry in cut.track(track).entries if entry.sound is not None] if track is not None else []
  if not numbers:
    raise ProjectError("name shots with sound, or a track that holds some")
  measured = soundMeasures.loudnessOfShots(edit.project, cut, numbers)
  heard = sorted(level for level in measured.values() if level is not None)
  if not heard:
    raise ProjectError("none of these sounds is loud or long enough for a loudness to be measured")
  target, told = float(to) if to is not None else heard[len(heard) // 2], []
  for shot in numbers:
    sound = edit.cut.located(shot)[1].sound
    if keyframes.isKeyed(sound.gain):
      edit.losing(replace, f"the keyframes of the gain of shot {shot}")
    if measured[shot] is None:
      edit.warn(f"shot {shot} is too quiet or too short to be measured and was left as it was")
      continue
    gain = min(24.0, target - measured[shot])
    sound.gain = Fraction(round(gain * 100), 100)
    told.append({"shot": shot, "was": round(measured[shot], 1), "gain": sound.gain})
  return {"to": round(target, 1), "shots": told, "note": unheard}


@operation("sound", "automate volume ride follow voice hold level dip on words swell automation curve")
def drawLevel(edit, rule: Literal["follow", "hold", "dip"], shot: int | None = None, track: str | None = None, song: bool = False, of: str | None = None,
    low: Exact | None = None, high: Exact | None = None, to: Exact | None = None, most: Exact = Fraction(9), at: list[list[Exact]] | None = None, by: Exact = Fraction(9),
    fall: Exact = Fraction(1, 5), rise: Exact = Fraction(2, 5), window: Exact = Fraction(2, 5), replace: bool = False):
  """Draws the gain of a shot, a track or the song as keyframes by a rule, in one call. follow: it goes with the level of another
  sound, of (a track's name, or song), from low decibels where that is silent to high where it is loudest. hold: it rides the
  sound's own level so that it stays at to LUFS (its middle one when left out), by most decibels at most either way. dip: it goes
  down by decibels at the stretches at, each [start, end] in seconds of the timeline (the words to be heard), falling over fall
  seconds before and rising over rise after. window: over how many seconds a level is measured. The keyframes are as few as keep
  within a third of a decibel of the rule, on top of nothing: replace: keyframes the gain has may go."""
  if (shot is not None) + (track is not None) + song != 1:
    raise ProjectError("name whose gain is drawn: a shot, a track, or song: true")
  cut, value = edit.held, "songGain" if song else "gain"
  owned, what = edits.owner(cut, shot, track, value)
  held = owned.value(value)
  if keyframes.isKeyed(held):
    edit.losing(replace, f"the {len(held)} keyframes of the gain of {what}")
  origin, length = (owned.start, owned.length) if shot is not None else (0, cut.length)
  rate = float(cut.frameRate)
  if rule == "dip":
    if not at:
      raise ProjectError("a dip is at stretches of the timeline: at [[start, end], ...] in seconds")
    base = float(keyframes.levelsOf(held)[0])
    points = soundMeasures.dips([(float(start), float(end)) for start, end in at], base, float(by), float(fall), float(rise))
    drawn = [(second * rate - origin, level) for second, level in points]
  else:
    level = soundMeasures.levelOver(edit.project, cut, shot if rule == "hold" else None, (track if rule == "hold" else of), song and rule == "hold" or of == "song",
      origin, length, float(window))
    if rule == "follow":
      if of is None or low is None or high is None:
        raise ProjectError("follow needs of, the sound it goes with (a track or song), and low and high, the gains where that is silent and where it is loudest")
      loud, quiet = numpy.quantile(level, 0.95), numpy.quantile(level, 0.95) - 30
      gains = float(low) + (float(high) - float(low)) * numpy.clip((level - quiet) / 30, 0, 1)
    else:
      speaking = level > numpy.quantile(level, 0.95) - 12
      target = float(to) if to is not None else float(numpy.median(level[speaking]))
      gains = numpy.clip(target - level, -float(most), float(most))
      gains = numpy.interp(numpy.arange(len(gains)), numpy.flatnonzero(speaking), gains[speaking])
    drawn = [(place * soundMeasures.levelStep * rate, gain) for place, gain in enumerate(gains)]
  kept = soundMeasures.simplified(drawn, 0.33)
  keys = [SoundKeyframe(frame=Fraction(round(frame * 100), 100), value=Fraction(round(min(24, max(-96, gain)) * 100), 100), interpolation="linear", bezier=None)
    for frame, gain in kept]
  edits.owner(edit.cut, shot, track, value)[0].setValue(value, sorted({key.frame: key for key in keys}.values(), key=lambda key: key.frame))
  if shot is not None and rule == "hold":
    edit.link("drawLevel", shot, ["gain"], {"shot": shot, "fields": ["takes", "active", "speed", "length", "sound.filters"]})
  return {"keyframes": len(keys), "least": min(key.value for key in keys), "greatest": max(key.value for key in keys), "note": unheard}


@operation("sound", "dialogue cleanup noise hum sibilance podcast interview speech enhance")
def cleanVoice(edit, shot: int | list[int], to: Exact = Fraction(-18), replace: bool = False):
  """Cleans up a recorded voice in one call, by measuring it: what was cut off is drawn anew, clicks go, a low cut at 80 Hz, a mains hum
  with its overtones, a steady noise by as much as it needs, hissing consonants, a gentle compressor, and its gain so that it is at
  to LUFS. Only what the measuring finds is put on; each is an ordinary filter (filterSound changes it). Returns what was found and
  what was put on. replace: filters the sound has may go."""
  told = []
  for one in shot if isinstance(shot, list) else [shot]:
    entry = edit.cut.located(one)[1]
    if entry.sound is None:
      edits.setSound(edit.cut, one, None, True, None, None, None)
    if entry.sound.filters or keyframes.isKeyed(entry.sound.gain):
      edit.losing(replace, f"the filters and the gain of the sound of shot {one}")
    found = soundMeasures.voiceFacts(edit.project, edit.held, one)
    chain = []
    if found["cutOffPeaks"] > 2:
      chain.append(made("declip"))
    if found["clicks"] > 2:
      chain.append(made("declick"))
    chain.append(made("highPass", {"frequency": 80}))
    if found["hum"]:
      chain.append(made("notch", {"frequency": found["hum"]}, {"harmonics": 6}))
    if found["noiseUnderTheVoice"] is not None and found["noiseUnderTheVoice"] < 50:
      chain.append(made("denoise", {"amount": min(20, max(6, 56 - round(found["noiseUnderTheVoice"])))}))
    if found["hiss"] > -14:
      chain.append(made("deEsser", {"threshold": round(found["voice"] - 18)}))
    chain.append(made("compressor", {"threshold": round(found["voice"] - 2), "ratio": Fraction(5, 2), "attack": Fraction(1, 100), "release": Fraction(1, 5)}))
    sound = edit.cut.located(one)[1].sound
    sound.filters, sound.gain = chain, Fraction(0)
    level = soundMeasures.loudnessOfShots(edit.project, edit.held, [one])[one]
    if level is not None:
      edit.cut.located(one)[1].sound.gain = Fraction(round(min(24, float(to) - level) * 100), 100)
    told.append({"shot": one, "found": found, "putOn": [held.kind for held in chain], "gain": edit.held.located(one)[1].sound.gain})
  return {"voices": told, "note": unheard}


@operation("sound", "voiceover narration music bed background speech intelligible duck")
def voiceOverMusic(edit, voice: str, music: str = "song", over: Exact = Fraction(12), carve: bool = True, replace: bool = False):
  """Puts a voice over music in one call: voice, a track; music, the song or a track. The music goes down wherever the voice is heard, and
  no further than leaves the voice over decibels above it, by measurement; carve: it is also opened a little about 2500 Hz, where
  words are understood, while the voice speaks. Everything is ordinary: the ducking (setMix), a filter of the music with
  keyframes. replace: a ducking the timeline has may go."""
  cut = edit.held
  if cut.ducking is not None:
    edit.losing(replace, "the ducking the timeline has")
  facts = soundMeasures.overEachOther(edit.project, cut, voice, music)
  need = float(over) - (facts["voice"] - facts["music"])
  cut = edit.cut
  if need > 0:
    quarter = int(cut.frameRate / 4 + Fraction(1, 2))
    cut.ducking = Ducking(tracks=[voice], ducked=[music], amount=Fraction(round(min(need, 40) * 10), 10), fall=quarter, rise=2 * quarter, by="level", threshold=Fraction(round(facts["voice"] - 20)))
  else:
    cut.ducking = None
  if carve and facts["spans"]:
    points = soundMeasures.dips(facts["spans"], 0.0, 4.0, 0.2, 0.4)
    bell = made("bell", {"frequency": 2500, "resonance": Fraction(7, 10)})
    bell.numbers = {**bell.numbers, "gain": [SoundKeyframe(frame=Fraction(round(second * float(cut.frameRate) * 100), 100), value=Fraction(round(level * 100), 100), interpolation="linear", bezier=None)
      for second, level in points]}
    holder, field, _ = filtersOf(edit, None, None if music == "song" else music, "song" if music == "song" else None)
    setattr(holder, field, [*getattr(holder, field), bell])
  return {"voice": round(facts["voice"], 1), "musicUnderIt": round(facts["music"], 1), "duckedBy": cut.ducking.amount if cut.ducking else 0,
    "speaks": [[round(start, 2), round(end, 2)] for start, end in facts["spans"]][:20], "note": unheard}


@operation("sound", "telephone walkie talkie transistor muffled wall next room megaphone effect preset")
def soundAs(edit, character: Literal["phone", "radio", "behindADoor", "megaphone"], shot: int | list[int] | None = None, track: str | None = None, replace: bool = False):
  """Makes a sound as if it came from a phone, a radio, a megaphone or from behind a door: a row of ordinary filters on a shot, several
  shots or a track, which filterSound changes and setKeyframes moves (the door opening is lowPass's frequency rising). How far it is
  evened out and overloaded goes by how loud the sound was measured, and it comes out as loud as it went in, behind a door 8 decibels
  quieter. There are no simulated rooms. replace: filters it has may go."""
  passes, ratio, overload, quieter = characters[character]
  told = []
  for one in shot if isinstance(shot, list) else [shot]:
    if one is not None and edit.cut.located(one)[1].sound is None:
      edits.setSound(edit.cut, one, None, True, None, None, None)
    holder, field, what = filtersOf(edit, one, track, None)
    if getattr(holder, field):
      edit.losing(replace, f"the filters of {what}")

    def loudness(chain):
      setattr(filtersOf(edit, one, track, None)[0], field, chain)
      return soundMeasures.loudnessOfShots(edit.project, edit.held, [one])[one] if one is not None else soundMeasures.loudnessOfTrack(edit.project, edit.held, track)
    was, chain = loudness([]), [made(*held) for held in passes]
    if was is None:
      raise ProjectError(f"{what} is too quiet or too short for a loudness to be measured, by which its filters are set")
    if ratio is not None:
      level = loudness(chain)
      chain.append(made("compressor", {"threshold": round(max(-96, level - 6)), "ratio": ratio}))
      chain.append(made("drive", {"amount": round(min(48, max(0, overload - loudness(chain))))}))
    # The overload bends, so what it takes to come out as loud as before is measured after it.
    chain.append(made("gain"))
    chain[-1].numbers["amount"] = Fraction(round(min(48, max(-96, was - quieter - loudness(chain))) * 10), 10)
    loudness(chain)
    told.append({"sound": what, "loudness": round(was, 1), "filters": [held.kind for held in chain]})
  return {"sounds": told, "note": unheard}
