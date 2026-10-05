# voicewright

Voicing EverQuest NPC dialogue as static audio with self-hosted text-to-speech, with Claude as the artist who
designs each NPC's voice for the character and the situation.

**Filed away.** This is not a usable MCP server: there is no server code, nothing is registered with
`claude mcp add`, and nothing starts automatically. What exists is a proof of concept and its findings; where it
goes next is open.

## Where it stands

- VoxCPM2 (voice design plus controllable cloning) renders ordinary human voices well on the RTX 2080 Ti, at
  about real time in fp16 with `torch.compile`. It falters at anything that is not a human voice.
- Non-human NPCs need an artist-designed layer on top: each NPC gets a written voice design and processing written
  for it, with a voice core shared by all of its lines and a performance and room per situation. Trakanon was
  designed this way. The owner's verdict: better than raw TTS, but basic.
- Research on creature-voice processing and on sound-effect models (for non-verbal creatures) is in `FINDINGS.md`.

## Contents

| Path | What it is |
|---|---|
| `FINDINGS.md` | The research log: setup gotchas, timings, NPC research, the design approach, effects and sound-engine surveys |
| `prototype/scripts/` | The proof-of-concept scripts: render worker, performance renderer, QA (Whisper word check, speaker similarity), voice toolkit, review pages |
| `prototype/trakanon/` | Trakanon's voice design (`design.md`), its processing (`voice.py`), per-situation performances and take picks |

The scripts were run from `S:\Research\voicewright`, which holds the audio, the NPC research (`CANDIDATES.md`,
`sources\`), the impulse responses and the review pages; their paths point there. The engines and venvs they used
(VoxCPM2, faster-whisper, SpeechBrain, pedalboard, praat-parselmouth) have been uninstalled; `FINDINGS.md`
records how they were set up.
