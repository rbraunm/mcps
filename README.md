# mcps

[MCP](https://modelcontextprotocol.io) servers that give Claude Code hands in one home lab: run commands on its hosts,
manage its firewall, work its monitoring and logs, drive a local ComfyUI, speak through ElevenLabs, and administer a
small game-community website.

They are written for one owner's machines and lab, not as a general-purpose product, and are published as working
examples. Nothing about the lab itself is in this repository: host names, addresses and service endpoints live in a
lab folder outside it (see [Lab settings](#lab-settings)), and every credential lives in OpenBao.

## Servers

Each folder is one server and its own Python project, with its own `.venv`, tests, setup and `claude mcp add` line in
its README.

| Folder | Server | What it does |
|---|---|---|
| [`facet`](facet/README.md) | `facet` | The lab server. Runs commands as jobs on any host in the inventory, choosing the transport (SSH for Linux, WinRM for Windows, SSH with a Comware command line for HPE 1920 switches) and Claude's own login itself, so no connection detail or secret reaches the conversation. Moves files, checks host health, and enrolls new hosts. Modules with prefixed tools manage a SonicWall's configuration over the SonicOS API (`sonicwall*`), work Zabbix's open problems, disabled alerts and item history (`zabbix*`), query logs in Loki through Grafana and deploy dashboards as files (`grafana*`), run the media server's qBittorrent, Radarr, Sonarr, Prowlarr and Plex through their APIs (`qbittorrent*`, `radarr*`, `sonarr*`, `prowlarr*`, `arr*`, `plex*`), and read web pages through a real browser with the markup reduced to what carries meaning (`fetchPage`). Its `facetClient` package is shared by the other servers. |
| [`ammolite`](ammolite/README.md) | `ammolite` | A game-community site's admin API: packages and their versions, the servers that offer them, and their connection instructions, as an admin whose API token OpenBao holds. |
| [`comfyui`](comfyui/README.md) | `comfyui` | Runs a local ComfyUI portable on the GPU, bound to 127.0.0.1, and keeps the install matched to a pinned version and models. Makes images from text and references and finishes them into game-ready icons, fitted cutouts and exact-size exports through purpose-built tools, with a logged `runWorkflow` fallback. |
| [`elevenlabs`](elevenlabs/README.md) | `elevenlabs` | ElevenLabs' own MCP server (speech, transcription, sound effects, voices, music), started by a small launcher so that its API key comes from OpenBao and nothing but the protocol reaches stdout. |
| [`ad`](ad/README.md) | `ad` | The lab's certificate authority over WinRM as Claude's account: every issued certificate as expired, expiring or ok, with the authority's own certificates, its CRLs and requests waiting for approval. Active Directory comes next. |
| [`reelwright`](reelwright/README.md) | `reelwright` | A video editor for Claude. The edit is data in the video project's own folder: a source library of clips measured with ffmpeg and never modified, each analysed for black, frozen and glitching frames and for shot changes, and a map of the song's beats and bars. Review tools turn any moment into a picture (a frame grab, a contact sheet, a strip of consecutive frames, several takes side by side, the song's waveform with its beats), each frame checked to be the one asked for. The cut is a timeline of shots on tracks, each with its takes and its exact place on the song's time; editing tools (place, insert, overwrite, trim, ripple, roll, slip, slide, split) return what changed by shot number, and checks measure gaps, flagged frames and each cut's distance from the beat. Tracks are layers with opacity, blend modes and alpha; stills fill shots; a shot has a transform (position, scale, rotation, anchor, crop); and whatever changes over time is a keyframed value with exact interpolation. A compiler turns the timeline into ffmpeg: renders are cached per piece, every frame of every layer is checked to be the source frame the timeline names, and contact sheets, cut point strips, a frame's layers one by one, a strip that follows a shot's motion and a preview with shot numbers burned in show the cut. Media is named by root and path, so a project holds no folder of one machine. |

Three more servers live in the repositories whose code they drive:

| Server | Repository | Why there |
|---|---|---|
| `fordite` | `rbraunm/clearcoat` | Shares its loader and pipe protocols with that repository's native tools |
| `zonewright` | `rbraunm/zonewright` | The whole repository is the server: a Blender bridge, its pinned tooling, catalog and docs |
| `galena` | `rbraunm/galena` | Shares a named-pipe protocol with that repository's native desktop character |

## How they fit together

- **Secrets.** Every login, token and key is read from [OpenBao](https://openbao.org) through
  `facetClient.secretStore`, which logs in with the machine's AppRole. Windows Credential Manager holds only that AppRole
  credential. Nothing is taken from tool arguments, environment variables or files in the repository; the path scheme
  is in [facet's README](facet/README.md#secrets-openbao).
- **Lab settings.** `%LOCALAPPDATA%\facet\settings.json` names a lab folder holding `inventory.yaml` (the hosts) and
  `services.yaml` (the OpenBao, Zabbix, Grafana, SonicWall, site and media app addresses). [`facet/labExample`](facet/labExample)
  is a complete lab folder with invented hosts. A missing or malformed piece stops the server at startup with the
  reason.
- **Claude's own account.** facet logs in to hosts as a dedicated `claude` account it creates itself (`enrollHost`),
  never as the owner, and the owner's login is used only for that enrollment.
- **Fail loudly.** Settings are validated where they enter; nothing falls back to a default or a second strategy.
  Expected failures reach Claude as a tool error with the reason.
- **Reload without restarting.** facet runs its tools in a worker process; `reloadFacet` restarts the worker on the
  code now on disk and tells Claude Code what changed.

## Lab settings

`settings.json`:

```json
{"labFolder": "C:\\path\\to\\lab"}
```

The lab folder's `services.yaml` (from [`facet/labExample`](facet/labExample/services.yaml)):

```yaml
openBao: https://vault.lab.example.test
zabbix:
  url: https://monitor.lab.example.test/api_jsonrpc.php
  login: services/zabbix/monitor
grafana:
  url: https://grafana.lab.example.test
  host: grafana
  dashboardFolder: /var/lib/grafana/dashboards/lab
sonicwall: 192.0.2.1
ammolite: https://site.example.test:1996
```

`inventory.yaml` maps each host name to its address, operating system, shell, domain, purpose and the services
facet's health check looks at; the fields are in [facet's README](facet/README.md#inventory).

## Requirements

- Windows 11 and Windows PowerShell 5.1 on the machine running the servers
- Python 3.14
- [Claude Code](https://claude.com/claude-code)
- An OpenBao server, with an AppRole credential for the machine stored in Windows Credential Manager as
  `openbao/approle/workstation` (role ID as the user name, secret ID as the password)
- For facet's Linux job tests, Git for Windows (its bash runs the job scripts)

## Setup

For each server, from its folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
claude mcp add --scope user <server> -- <this folder>\.venv\Scripts\python.exe -m <serverModule>
```

The servers that read secrets also install `facetClient` from `..\facet`; the exact steps and registration line,
including any `--env` setting a server needs, are in that server's README.

## Tests

Every server has a unit suite that needs no lab, no network and no secrets; tests stand in for the services at the
network boundary:

```powershell
cd <server>\python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

`comfyui` also has a `liveTests` suite that runs against a real ComfyUI install.

## Conventions

The coding standards every server follows (naming, failure handling, testing, logging) are in [CLAUDE.md](CLAUDE.md),
which is also what Claude Code reads when it works in this repository.

## License

[MIT](LICENSE).
