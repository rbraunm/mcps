# voicewright findings

Proofs of concept for voicing EverQuest NPC dialogue with self-hosted TTS. Audio lives under `runs\`, notes on
sources under `sources\`, scripts under `scripts\`, logs under `logs\`.

## Setup

Everything below was uninstalled when the project was filed away (venvs, weights, the uv-managed Python 3.12,
caches); it records how to stand it back up.

| Item | Value |
|---|---|
| Machine | Desktop, RTX 2080 Ti 11 GB (Turing, sm_75), driver 610.62, ~2.6 GB VRAM already used by the desktop |
| Engine venv | `%LOCALAPPDATA%\voicewright\engines\voxcpm2\.venv`, Python 3.12.13 (uv-managed; VoxCPM needs <3.13) |
| PyTorch | 2.11.0+cu128; `get_device_capability()` = (7, 5); a CUDA matmul runs |
| VoxCPM | `voxcpm` from GitHub at `f0c787f0937dc1c9a8f4f64d9a332d9c5da2e629` (reports 2.0.3.post34) |
| Weights | `openbmb/VoxCPM2` snapshot `32279effe8c19989596f05d353d1447f51d9e915`, 4.7 GB, in `HF_HOME=%LOCALAPPDATA%\voicewright\huggingface` |
| float16 copy | `%LOCALAPPDATA%\voicewright\models\voxcpm2Float16`: hard links to the snapshot, `config.json` dtype set to `float16` |
| triton | `triton-windows==3.7.1.post27`, for `torch.compile` |

Install gotchas:
- `uv pip install --torch-backend=cu128 voxcpm` silently resolves to **voxcpm 1.5.0** (VoxCPM 1.5, not 2): `voxcpm>=2`
  depends on `torchcodec`, which has no Windows wheel on the PyTorch index. Installing with PyPI as the main index and
  `--extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match` gets torchcodec's
  Windows (CPU) wheel. VoxCPM2 loads reference audio through librosa, so torchcodec's FFmpeg dependency does not matter.
- PyPI's 2.0.3 (May 2026) has no `seed` argument; the README's `seed=` needs the GitHub build.
- The checkpoint's dtype is bfloat16. Turing has no native bf16: it runs emulated, and Inductor refuses to compile it
  ("does not support bfloat16 compilation natively, skipping"), so `optimize=True` does nothing in bf16.

## Test set research

`CANDIDATES.md` holds every NPC researched, its voice profile and design prompt, every real line with its source
and checker verdict, the script concepts, and pronunciations; `sources\<npcID>.md` holds the raw notes. Findings that
shape the proofs of concept:
- Real dialogue is thin for the most iconic NPCs. Firiona Vie never speaks in classic or Kunark; her lines come
  from the 2005 Tower of Frozen Shadow event, Seeds of Destruction's Bloody Kithicor and The Darkened Sea. Classic
  undead Trakanon only has the engine's summon line; his characterful lines are the living Trakanon of Seeds of
  Destruction's Field of Scale (a past timeline), so the undead voice rests on script concepts.
- Famous silent NPCs (Lady Vox, Lord Nagafen, Innoruuk, Mayong Mistmoore, Antonius Bayle, Emperor Crush) were
  passed over for lack of spoken lines.
- Dain Frostreaver IV's lines are long quest speeches (36-92 words) written in a Scots-leaning dialect ("Greetin's",
  "yerself", "me own father"): a long-form and accent test.

## Run 20261004_voxcpm2 (stopped)

Plan `test-set\20261004_voxcpm2.json`: nine NPCs, two lines each, three designed voices per NPC, each line cloned
from each voice in two takes, plus a description-only render. fp16 + compile, RTF 0.99 overall; some long-line takes
ran 3-7x slower than their audio (badcase retries or recompiles). Stopped after Firiona Vie, Trakanon, Dain, Fippy
and Saryrn (`runs\20261004_voxcpm2\`, auditions in `voices\<npcID>\candidates\`).

The owner's listening verdict: fine for ordinary human voices, but it falters at anything that deviates from one.
Trakanon "kind of just sounds like a dude". Voice design alone cannot produce creature or non-human voices;
they need another layer (post-processing, conversion or layering).

## Designed voices (owner direction)

A preset per creature type is the wrong model: the owner wants an artist who designs each NPC's voice for the
character and for each situation. Trakanon does not get the "undead dragon, big" pack. So:
- `scripts\voiceToolkit.py` holds generic building blocks only (formant/pitch shift, voicing tracks, sibilant
  detection, layering by voiced level, convolution space, loudness and true-peak finishing).
- Each NPC gets `voices\<npcID>\design.md` (who is speaking, what the voice is made of, how it changes by
  situation, what success sounds like) and `voice.py`, written for that NPC, with a voice core shared by all its
  lines and a performance table per line (TTS direction, intensities, breath, room).
- Base performances are rendered per situation (`performances.json`), several takes each; the processed takes are
  word-checked and the pick per line is recorded with its reason (`picks.json`).
- Renders stay reproducible (seeded randomness, seeded Praat), but that is bookkeeping, not the design.

Trakanon is the first: `voices\trakanon\review.html`. The owner's verdict: better than the raw TTS, but kind of
basic. The project was filed away at this point, with an open-ended future and its engines uninstalled.
Lessons from building it, checked on spectrograms:
- Hiss after every unvoiced consonant fills the line with broadband haze; venom has to follow sibilants only
  (high-band energy ratio on unvoiced frames, about 9% of a line against 35% unvoiced).
- Layers with sharp pulses (the rattle) must join after the drive stage, or the drive splatters them across the band.
- Base voice matters: of three designed voices, the steadiest and lowest (narrow pitch range) carried the
  processing best; theatrical pitch swings are part of what reads as "a dude".

## Creature voice effects (research, `research\creatureEffects.json`)

One deterministic chain per NPC type, applied to the raw TTS line on CPU (pedalboard, praat-parselmouth, scipy,
pyloudnorm; pedalboard and parselmouth are GPL, which covers the tools, not the audio). The core of a creature
voice is lowering formants separately from pitch (a longer vocal tract reads as bigger); pitch alone gives "a
slowed-down dude". Mass comes from parallel layers kept under the words: a sub-octave body, a growl/rattle layer
made by period doubling at f0/2 plus saturation, a hiss layer on sibilants, animal sweeteners in gaps, then a
convolution reverb of the creature's space with pre-delay and ducking.
- Praat's Change gender is random unless its RNG is seeded; seeded, output is bit-identical across runs.
- Formant drop plus dark EQ softens final stops ("rot" heard as "rod"), so processed lines need their own WER check.
- Impulse responses: OpenAIR (University of York) site is down, but the IR zips still download from
  `webfiles.york.ac.uk/OPENAIR/IRs/`; four are in `effects\irs` (attribution required, see the JSON for terms).
- Prototype: `effects\trakanonPrototype\trakChain.py`, with raw, spine-only, light, medium and heavy renders of
  three Trakanon lines in `out\`.

## Creature sound engines (survey, `research\creatureSoundEngines.json`)

For non-verbal creature sounds (Equestrielle). No source tests horse or creature vocalizations for any model, so
listening is the only evidence.
- Primary: Stable Audio 3 Small-SFX (2026-05). Stability AI Community License (free under US$1M total revenue,
  registration for commercial use), fp16 in ~2 GB, seeded, audio-to-audio. Install needs torch 2.7.1+cu128 by hand
  and `uv run --no-sync` (the lockfile otherwise restores CPU torch).
- Comparison: MOSS-SoundEffect v2.0, Apache-2.0, lists creatures as a trained category, but bf16-only (emulated on
  Turing), ~7 GB, slow (denoises a 30 s latent by default).
- Non-commercial reference: Sony Woosh-Flow (CC-BY-NC weights).
- Speech models' non-verbal tags are all human (laugh, sigh, gasp, scream at most); none growls or snorts like an
  animal. Voice conversion (Seed-VC, RVC) is unproven on non-speech.
- Audio-to-audio in a sound-effect model (a voice or performance as init audio, re-rendered toward a creature prompt)
  is the most direct route from a performance to a monster, and may also serve the creature NPCs' voices.

## E1: smoke test (`scripts\smokeTest.py`)

One design render (warm-up, then timed), one controllable clone from the design output; `cfg_value=2.0`,
`inference_timesteps=10`, seed 42. Steady-state numbers are the second design render and the clone.

| Variant | Load s | Design RTF | Clone RTF | Peak VRAM (allocated / reserved) | Audio |
|---|---|---|---|---|---|
| bf16, eager | 16 | 2.11 | 2.84 | 5.51 / 5.75 GB | `runs\e1SmokeTest\eager\` |
| fp16, eager | 23 | 2.06 | 2.43 | 5.51 / 5.75 GB | `runs\e1SmokeTest\float16\` |
| bf16, compile | 105 | 2.08 | 2.46 | 5.51 / 5.77 GB | `runs\e1SmokeTest\compiled\` (compile skipped) |
| fp16, compile | 197 | **0.88** | **1.27** | 5.43 / 6.10 GB | `runs\e1SmokeTest\float16Compiled\` |

- VRAM is not a constraint: about 5.5 GB peak, leaving ~3 GB beside the desktop's share.
- Only fp16 + `torch.compile` is a real speed-up (about 2.4x), and it costs a ~3 minute compile per process start.
  It only pays off in a warm worker that renders many lines; a per-line CLI call would pay the load every time.
- Run-to-run: the same seed gives different audio in bf16 and fp16 (5.76 s vs 5.44 s for the same sentence), so
  precision is part of a voice's record. Whether fp16 costs quality is a listening question:
  compare `eager\design.wav` with `float16Compiled\design.wav`.
