# mcps

MCP servers for Claude Code. Each folder is one server and its own Python project, with its own `.venv`,
setup, and registration in its README.

| Folder | Server | What it does |
|---|---|---|
| `sonicwall` | `sonicwall` | The SonicWall NSA 2600's configuration over the SonicOS API: lists every object type and port forward, checks WAN ports, and creates, modifies, and deletes objects in committed transactions |

## Elsewhere

These stay in the repos whose code they drive:

| Server | Repo | Why there |
|---|---|---|
| `fordite` | `rbraunm/forditetools` (`python/forditeMcp`) | Built on `forditeClient`, which shares the loader and clientDriver pipe protocols with that repo's native tools and tests |
| `zonewright` | `rbraunm/zonewright` | The whole repo is the server: the Blender bridge, its pinned tooling, catalog, and docs |
