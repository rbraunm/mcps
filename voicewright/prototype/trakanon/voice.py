import json
import sys
from pathlib import Path

import numpy as np
import scipy.signal as signal
import soundfile
from pedalboard import Compressor, Distortion, HighShelfFilter, LowShelfFilter, Pedalboard, PeakFilter

sys.path.insert(0, "S:/Research/voicewright/scripts")
from voiceToolkit import (decibels, filtered, finish, generatorFor, levelUnder, loadImpulse, phrases, readMono,
                          sampleRate, shiftVoice, sibilantGate, space, toLoudness, trim, voicing, withDecay)

npcFolder = Path(__file__).parent
throat = {"formantRatio": 0.80, "pitchSemitones": -3.0, "rangeFactor": 0.85, "durationFactor": 1.08}
situations = {
  "lairAwakening": {"rot": 0.6, "rattleRate": 22, "growl": -16, "growlDrive": 10, "sub": -15, "venom": 0.9,
                    "drive": 3, "intake": "deep", "exhale": None, "whisper": None, "room": "lairFar", "loudness": -19},
  "hailDismissal": {"rot": 0.4, "rattleRate": 22, "growl": -18, "growlDrive": 9, "sub": -16, "venom": 0.7,
                    "drive": 2, "intake": None, "exhale": None, "whisper": None, "room": "lairMid", "loudness": -19},
  "willNotEvade": {"rot": 0.75, "rattleRate": 26, "growl": -11, "growlDrive": 15, "sub": -13, "venom": 0.7,
                   "drive": 6, "intake": None, "exhale": None, "whisper": None, "room": "face", "loudness": -17.5},
  "poisonBark": {"rot": 0.8, "rattleRate": 26, "growl": -11, "growlDrive": 15, "sub": -13, "venom": 1.0,
                 "drive": 6, "intake": None, "exhale": "venom", "whisper": None, "room": "face", "loudness": -17.5},
  "furyRoar": {"rot": 1.0, "rattleRate": 28, "growl": -9, "growlDrive": 17, "sub": -11, "venom": 0.8,
               "drive": 8, "rangeFactor": 1.0, "intake": None, "exhale": None, "whisper": None, "room": "lairFilled",
               "loudness": -17},
  "rotLament": {"rot": 0.5, "rattleRate": 13, "growl": -22, "growlDrive": 8, "sub": -17, "venom": 0.5,
                "drive": 2, "durationFactor": 1.12, "intake": "deep", "exhale": None, "whisper": -5,
                "room": "lairIntimate", "loudness": -21},
  "deathRattle": {"rot": 1.0, "rattleRate": 15, "growl": -16, "growlDrive": 12, "sub": -16, "venom": 0.5,
                  "drive": 3, "rangeFactor": 0.75, "durationFactor": 1.12, "intake": "failing", "exhale": "dying",
                  "whisper": -9, "room": "face", "loudness": -20},
}
rooms = {
  "lairFar": {"preDelay": 0.07, "wet": -8, "tail": 3.8, "lowpass": 4000, "duck": 4},
  "lairMid": {"preDelay": 0.05, "wet": -11, "tail": 3.2, "lowpass": 4500, "duck": 4},
  "lairFilled": {"preDelay": 0.04, "wet": -8, "tail": 4.2, "lowpass": 5000, "duck": 3},
  "lairIntimate": {"preDelay": 0.03, "wet": -12, "tail": 3.5, "lowpass": 3500, "duck": 5},
  "face": {"preDelay": 0.02, "wet": -16, "tail": 2.2, "lowpass": 5000, "duck": 6},
}


def lairImpulse(tailSeconds):
  early = loadImpulse("creswell-crags.zip", "creswell-crags/b-format/1_s_mainlevel_r_mainlevel.wav")[:int(0.12 * sampleRate)]
  early *= np.hanning(2 * len(early))[len(early):]
  tail = withDecay(loadImpulse("york-minster.zip", "york-minster/b-format/minster1_bformat_48k.wav"), tailSeconds)
  tail[:int(0.06 * sampleRate)] *= np.linspace(0, 1, int(0.06 * sampleRate)) ** 2
  impulse = tail.copy()
  impulse[:len(early)] += early * np.sqrt(np.sum(tail ** 2) / np.sum(early ** 2))
  return impulse / np.sqrt(np.sum(impulse ** 2))


def chestImpulse(key):
  generator = generatorFor(key)
  times = np.arange(int(0.35 * sampleRate)) / sampleRate
  modes = [(40, 0.28), (57, 0.22), (81, 0.17), (112, 0.13), (150, 0.10)]
  impulse = sum(np.exp(-times / decay) * np.sin(2 * np.pi * frequency * times + generator.uniform(0, 2 * np.pi))
                for frequency, decay in modes)
  return impulse / np.sqrt(np.sum(impulse ** 2))


def rattleModulator(length, rate, key):
  generator = generatorFor(key)
  pulses = np.zeros(length)
  position = 0.0
  while position < length:
    pulses[int(position)] = generator.uniform(0.3, 1.0)
    position += sampleRate / rate * (1 + 0.45 * generator.uniform(-1, 1))
  attack = int(0.002 * sampleRate)
  kernel = np.concatenate([np.hanning(2 * attack)[:attack], np.exp(-np.arange(int(0.02 * sampleRate)) / (0.006 * sampleRate))])
  modulator = np.convolve(pulses, kernel)[:length]
  return modulator / np.max(modulator)


def phraseEndWeight(isSpeech):
  weight = np.zeros(len(isSpeech))
  for start, end in phrases(isSpeech):
    weight[start:end] = 0.35 + 0.65 * np.linspace(0, 1, end - start) ** 1.5
  return weight


def trailingRelease(gate, seconds):
  coefficient = np.exp(-1 / (seconds * sampleRate))
  held = np.empty_like(gate)
  state = 0.0
  for index, value in enumerate(gate):
    state = max(value, coefficient * state)
    held[index] = state
  return held


def whispered(audio, key):
  frequencies, times, spectrum = signal.stft(audio, sampleRate, nperseg=512)
  phases = generatorFor(key).uniform(0, 2 * np.pi, spectrum.shape)
  return signal.istft(np.abs(spectrum) * np.exp(1j * phases), sampleRate, nperseg=512)[1][:len(audio)]


def breath(kind, voiceRMS, rot, key):
  generator = generatorFor(key)
  seconds = {"deep": 0.9, "failing": 1.1}[kind]
  length = int(seconds * sampleRate)
  noise = filtered(generator.standard_normal(length), "bandpass", [350, 4200])
  noise = filtered(noise, "bandpass", [500, 2500], 2) * 0.6 + noise * 0.4
  shape = np.linspace(0, 1, length) ** 2
  if kind == "failing":
    shape *= 0.55 + 0.45 * np.sin(2 * np.pi * 4.5 * np.arange(length) / sampleRate + 1.0) ** 2
    shape[int(0.45 * length):int(0.55 * length)] *= 0.2
  shape[-int(0.06 * sampleRate):] *= np.linspace(1, 0, int(0.06 * sampleRate))
  wet = 0.6 + 0.8 * rot * rattleModulator(length, 14, key + ".bubbles")
  intake = noise * shape * wet
  return intake * decibels(-15) * voiceRMS / np.sqrt(np.mean(intake[shape > 0.3] ** 2))


def exhale(kind, voiceRMS, key):
  generator = generatorFor(key)
  if kind == "venom":
    length = int(1.4 * sampleRate)
    broadband = generator.standard_normal(length)
    noise = (filtered(broadband, "bandpass", [1500, 7500]) + 0.8 * filtered(broadband, "bandpass", [2400, 3200], 2)
             + 0.6 * filtered(broadband, "bandpass", [4200, 5600], 2))
    shape = np.minimum(np.arange(length) / (0.06 * sampleRate), 1) * np.exp(-np.arange(length) / (0.35 * sampleRate))
    flutter = filtered(generator.standard_normal(length), "lowpass", 12, 2)
    texture = np.clip(1 + 2.5 * flutter / np.max(np.abs(flutter)), 0.2, 2) * (0.8 + 0.3 * rattleModulator(length, 24, key + ".spray"))
    level = -14
  else:
    length = int(1.9 * sampleRate)
    noise = filtered(generator.standard_normal(length), "bandpass", [250, 3000])
    shape = np.minimum(np.arange(length) / (0.15 * sampleRate), 1) * np.exp(-np.arange(length) / (0.7 * sampleRate))
    texture = 0.2 + 1.2 * rattleModulator(length, 15, key + ".death")
    level = -12
  sound = noise * shape * texture
  fade = int(0.3 * sampleRate)
  sound[-fade:] *= 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fade))
  return sound * decibels(level) * voiceRMS / np.sqrt(np.mean(sound[shape > 0.3] ** 2))


def render(rawPath, lineID, take):
  situation = situations[lineID]
  key = f"trakanon.{lineID}.t{take}"
  conditioned = toLoudness(trim(filtered(readMono(rawPath), "highpass", 70)), -23)
  shape = {name: situation.get(name, value) for name, value in throat.items()}
  spine = shiftVoice(conditioned, shape["formantRatio"], shape["pitchSemitones"], shape["rangeFactor"],
                     shape["durationFactor"], 60, 300)
  tracks = voicing(spine, 40, 250)
  voiced, unvoiced = tracks["voicedGate"], tracks["unvoicedGate"]

  chest = signal.fftconvolve(spine, chestImpulse("trakanon.chest"))[:len(spine)]
  sub = filtered(filtered(spine, "lowpass", 300) * np.cos(tracks["halfPhase"]), "lowpass", 200) * voiced
  growlSource = filtered(spine, "bandpass", [120, 1800]) * (1 + 0.4 * np.cos(tracks["halfPhase"]))
  growl = Pedalboard([Distortion(drive_db=situation["growlDrive"])])(growlSource.astype(np.float32), sampleRate)
  growl = filtered(growl.astype(np.float64), "bandpass", [120, 2200]) * voiced
  rattleSource = filtered(spine, "bandpass", [150, 1500]) * (0.25 + rattleModulator(len(spine), situation["rattleRate"], key))
  rattle = Pedalboard([Distortion(drive_db=situation["growlDrive"] + 4)])(rattleSource.astype(np.float32), sampleRate)
  rattle = filtered(rattle.astype(np.float64), "bandpass", [140, 2400]) * voiced * phraseEndWeight(tracks["isSpeech"])
  sibilance = filtered(spine, "highpass", 3500) * sibilantGate(spine, unvoiced)
  sibilant = sibilantGate(spine, unvoiced)
  trail = np.clip(trailingRelease(sibilant, 0.14) - sibilant, 0, 1)
  hiss = filtered(generatorFor(key + ".venom").standard_normal(len(spine)), "bandpass", [2500, 8000]) * trail

  voice = (spine + levelUnder(chest, spine, voiced, -9) + levelUnder(sub, spine, voiced, situation["sub"])
           + levelUnder(growl, spine, voiced, situation["growl"]) + (decibels(4 * situation["venom"]) - 1) * sibilance)
  tone = Pedalboard([
    Distortion(drive_db=situation["drive"]),
    Compressor(threshold_db=-24, ratio=3, attack_ms=15, release_ms=150),
    LowShelfFilter(cutoff_frequency_hz=110, gain_db=3),
    PeakFilter(cutoff_frequency_hz=300, gain_db=-2.5, q=1.0),
    PeakFilter(cutoff_frequency_hz=2500, gain_db=2.5, q=1.2),
    HighShelfFilter(cutoff_frequency_hz=7000, gain_db=-6),
  ])
  voice = tone(toLoudness(voice, -23).astype(np.float32), sampleRate).astype(np.float64)
  # Rattle and hiss join after the drive stage: driven together with the voice, their pulses splatter across the band.
  voice += levelUnder(rattle, voice, voiced, -24 + 15 * situation["rot"])
  sibilanceRMS = np.sqrt(np.sum((voice * sibilant) ** 2) / max(np.sum(sibilant ** 2), 1))
  hissRMS = np.sqrt(np.sum(hiss ** 2) / max(np.sum(trail ** 2), 1))
  voice += hiss * situation["venom"] * decibels(-8) * sibilanceRMS / hissRMS
  if situation["whisper"] is not None:
    voice += levelUnder(whispered(spine, key + ".whisper"), voice, voiced, situation["whisper"])
  voiceRMS = np.sqrt(np.mean(voice[np.abs(voice) > 0.01 * np.max(np.abs(voice))] ** 2))
  if situation["intake"]:
    voice = np.concatenate([breath(situation["intake"], voiceRMS, situation["rot"], key + ".intake"),
                            np.zeros(int(0.12 * sampleRate)), voice])
  if situation["exhale"]:
    tail = exhale(situation["exhale"], voiceRMS, key + ".exhale")
    overlap = int(0.04 * sampleRate)
    voice = np.concatenate([voice, np.zeros(len(tail) - overlap)])
    voice[-len(tail):] += tail
  room = rooms[situation["room"]]
  wet = space(voice, lairImpulse(room["tail"]), room["preDelay"], room["wet"], room["duck"], 180, room["lowpass"])
  return finish(wet, situation["loudness"])


if __name__ == "__main__":
  outputFolder = npcFolder / "lines"
  outputFolder.mkdir(exist_ok=True)
  rendered = []
  for rawPath in sorted((npcFolder / "performances").glob("*_t*.wav")):
    lineID, take = rawPath.stem.rsplit("_t", 1)
    audio = render(rawPath, lineID, int(take))
    target = outputFolder / rawPath.name
    soundfile.write(target, audio, sampleRate, subtype="PCM_24")
    rendered.append(str(target))
    print(target.name, round(len(audio) / sampleRate, 2), "s", flush=True)
  (outputFolder / "rendered.json").write_text(json.dumps(rendered, indent=1))
