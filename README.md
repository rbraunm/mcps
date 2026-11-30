# mcps

MCP servers for Claude Code. Each folder is one server and its own Python project, with its own `.venv`,
setup, and registration in its README.

| Folder | Server | What it does |
|---|---|---|
| `ammolite` | `ammolite` | The ammolite site's admin API: lists packages and servers, uploads and deletes package versions, sets a server's connection instructions, and attaches packages to servers, as the admin whose API token OpenBao holds |
| `comfyui` | `comfyui` | Runs the workstation's ComfyUI portable on its GPU, on 127.0.0.1 with launch flags from a benchmarked machine profile and only its own custom nodes; makes images from text and reference images and finishes them into game-ready icons, cutouts fitted to a box, and exact-size exports through purpose-built tools, with a logged `runWorkflow` fallback; keeps the install matched to its pinned version and models without touching anything else in an install the owner also uses by hand |
| `elevenlabs` | `elevenlabs` | ElevenLabs' own MCP server (speech, transcription, sound effects, voices, music) started with its API key from OpenBao and its files in the machine's folder |
| `facet` | `facet` | The home lab's server: runs commands as jobs on any host in the inventory, choosing the transport and Claude's login itself, and, as modules with prefixed tools, manages the SonicWall NSA 2600's configuration over the SonicOS API works Zabbix's open problems, disabled alerts and item data, and queries the lab's logs in Loki through Grafana; its `facetClient` package (the OpenBao secret store, inventory, connections) is shared with the other servers |

Claude's secrets (host logins, service logins and tokens) live in OpenBao, read through `facetClient.secretStore`;
Windows Credential Manager holds only the workstation's AppRole credential. The path scheme is in `facet/README.md`.

## Elsewhere

These stay in the repos whose code they drive:

| Server | Repo | Why there |
|---|---|---|
| `fordite` | `rbraunm/clearcoat` (`python/forditeMcp`) | Built on `forditeClient`, which shares the loader and clientDriver pipe protocols with that repo's native tools and tests |
| `zonewright` | `rbraunm/zonewright` | The whole repo is the server: the Blender bridge, its pinned tooling, catalog, and docs |
| `galena` | `rbraunm/galena` (`python/galenaMcp`) | Built on `galenaClient`, which shares the named-pipe protocol with that repo's native desktop body |
