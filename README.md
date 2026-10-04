# mcps

MCP servers for Claude Code. Each folder is one server and its own Python project, with its own `.venv`,
setup, and registration in its README.

| Folder | Server | What it does |
|---|---|---|
| `comfyui` | `comfyui` | The workstation's ComfyUI portable install and its pinned models: reports how the install compares with the pins and syncs it, downloading and hash-checking models without touching anything else in an install the owner also uses by hand |
| `facet` | `facet` | The base layer for the home lab's hosts: runs commands as jobs on any host in the inventory, choosing the transport and Claude's login itself; its `facetClient` package (credentials, inventory, connections) is shared with the other servers |
| `sonicwall` | `sonicwall` | The SonicWall NSA 2600's configuration over the SonicOS API: lists every object type and port forward, checks WAN ports, and creates, modifies, and deletes objects in committed transactions |

## Elsewhere

These stay in the repos whose code they drive:

| Server | Repo | Why there |
|---|---|---|
| `fordite` | `rbraunm/clearcoat` (`python/forditeMcp`) | Built on `forditeClient`, which shares the loader and clientDriver pipe protocols with that repo's native tools and tests |
| `zonewright` | `rbraunm/zonewright` | The whole repo is the server: the Blender bridge, its pinned tooling, catalog, and docs |
