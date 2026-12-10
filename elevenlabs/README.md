# elevenlabs

ElevenLabs' own MCP server (the PyPI package `elevenlabs-mcp`, pinned in `pyproject.toml`), started by a small
launcher so that its API key comes from OpenBao and its files land in this machine's folder. The launcher
(`python/elevenLabsMcp`) reads the key, hands it and the folder to the upstream in the environment names it imposes,
and runs the upstream's server itself, since the upstream's own `main` prints to stdout, the MCP channel.

| Setting | Where |
|---|---|
| API key | OpenBao `services/elevenlabs/api`, field `apiKey` (the owner's Pro subscription) |
| Folder for what it makes, and the base for relative input paths | `elevenLabsOutputFolder`, on the registration line; it must exist |
| Output mode | always `files` |

The launcher refuses to start when `ELEVENLABS_API_KEY`, `ELEVENLABS_MCP_BASE_PATH` or
`ELEVENLABS_MCP_OUTPUT_MODE` is already set, so the key is never in configuration.

## Tools

All are the upstream's. Most spend credits; `check_subscription` shows what is left.

| Tool | Does |
|---|---|
| `text_to_speech` | speaks text in a voice (by name or ID) to an MP3 in the folder; model, stability, similarity, style, speed |
| `speech_to_text` | transcribes an audio file, optionally with speakers told apart |
| `text_to_sound_effects` | makes a sound effect from a description |
| `speech_to_speech` | says a recording again in another voice |
| `isolate_audio` | takes the voice out of a recording's background |
| `search_voices`, `get_voice`, `list_models` | the account's voices and the models |
| `search_voice_library` | the shared voice library |
| `text_to_voice`, `create_voice_from_preview` | designs a voice from a description, then keeps one of its previews |
| `voice_clone` | makes a voice from recordings |
| `compose_music`, `create_composition_plan`, `video_to_music`, `upload_music_for_inpainting` | music |
| `create_agent`, `add_knowledge_base_to_agent`, `list_agents`, `get_agent`, `simulate_conversation`, `list_conversations`, `get_conversation` | conversational agents |
| `list_phone_numbers`, `make_outbound_call` | phone calls through an agent (the account has no numbers) |
| `play_audio` | plays a file on this machine's speakers |
| `check_subscription` | the plan and the credits used |

The upstream offers no pronunciation dictionaries: its `text_to_speech` passes none.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m pip install --no-deps -e ..\facet
```

facet goes in without its dependencies: the launcher uses only `facetClient`'s secret store, which needs nothing
beyond the standard library but PyYAML (pinned here, to read the lab folder's `services.yaml` for the OpenBao
address), while facet's own server pins an `mcp` the upstream cannot run with.

Tests (OpenBao stood in for):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registration:

```powershell
claude mcp add --scope user elevenlabs --env elevenLabsOutputFolder=<folder> -- <this folder>\.venv\Scripts\python.exe -m elevenLabsMcp
```
