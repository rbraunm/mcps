# mcps

MCP servers for Claude Code. Each folder is one server and its own Python project, with its own `.venv`,
setup, and registration in its README.

| Folder | Server | What it does |
|---|---|---|
| `ad` | `ad` | The certificate authority on `agate` over WinRM as Claude's account: certificate status (every issued certificate as expired, expiring, or ok, with the authority's own certificates, CRLs, and requests waiting for approval); Active Directory on `olivine` comes next |
| `ammolite` | `ammolite` | The ammolite site's admin API: lists packages and servers, uploads and deletes package versions, sets a server's connection instructions, and attaches packages to servers, as the admin whose API token Credential Manager holds |
| `comfyui` | `comfyui` | Runs the workstation's ComfyUI portable on its GPU, on 127.0.0.1 with launch flags from a benchmarked machine profile and only its own custom nodes; makes images from text and reference images and finishes them into game-ready icons, cutouts fitted to a box, and exact-size exports through purpose-built tools, with a logged `runWorkflow` fallback; keeps the install matched to its pinned version and models without touching anything else in an install the owner also uses by hand |
| `facet` | `facet` | The base layer for the home lab's hosts: runs commands as jobs on any host in the inventory, choosing the transport and Claude's login itself; its `facetClient` package (credentials, inventory, connections) is shared with the other servers |
| `sonicwall` | `sonicwall` | The SonicWall NSA 2600's configuration over the SonicOS API: lists every object type and port forward, checks WAN ports, and creates, modifies, and deletes objects in committed transactions |

## Elsewhere

These stay in the repos whose code they drive:

| Server | Repo | Why there |
|---|---|---|
| `fordite` | `rbraunm/clearcoat` (`python/forditeMcp`) | Built on `forditeClient`, which shares the loader and clientDriver pipe protocols with that repo's native tools and tests |
| `zonewright` | `rbraunm/zonewright` | The whole repo is the server: the Blender bridge, its pinned tooling, catalog, and docs |
