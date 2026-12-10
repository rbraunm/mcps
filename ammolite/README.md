# ammolite

Tools for the ammolite site (`https://ammolite.unseencolor.com:1996`, repository `rbraunm/ammolite`) through its
admin API (`/api/admin`), with an admin's API token from OpenBao. Every change is audited on the
site as the token's admin.

| Package | Role |
|---|---|
| `python/ammoliteClient` | The admin API session (`api.py`): the token from OpenBao through `facetClient`, JSON calls, and uploads streamed from disk with their SHA-256 |
| `python/ammoliteMcp` | The `ammolite` MCP server |

## Tools

| Tool | Endpoint | Does |
|---|---|---|
| `listPackages` | `GET /packages` | every package with its role, editions and versions (file, size, SHA-256, files inside, source commit, download URL) |
| `createPackage` | `POST /packages` | creates an empty package with its label, role (client, requiredPlugin, optionalPlugin), category and description |
| `deletePackage` | `DELETE /packages/<name>` | deletes a package with its versions and files; refused while an edition offers it |
| `uploadPackageVersion` | `POST /packages/<name>/versions` | uploads a zip on this workstation as the package's newest version |
| `deletePackageVersion` | `DELETE /packages/<name>/versions/<version>` | removes a version and its file |
| `listServers` | `GET /servers` | every server with its game, variant and the packages its edition offers |
| `listEditions` | `GET /editions` | every edition (game and variant) with its servers and attached packages |
| `renameServer` | `PUT /servers/<name>/name` | renames a server |
| `getServerInstructions` | `GET /servers/<name>/instructions` | a server's connection instructions (Markdown) |
| `setServerInstructions` | `PUT /servers/<name>/instructions` | replaces them |
| `attachPackage` | `PUT /packages/<package>/editions/<game>/<variant>` | offers a package on every server of an edition |
| `detachPackage` | `DELETE /packages/<package>/editions/<game>/<variant>` | stops offering it |
| `listCharacterMoves` | `GET /servers/<server>/players/<username>/characterMoves` | a player's character moves on a world |
| `mergeCharacters` | `POST /servers/<server>/players/<username>/characterMoves` | moves the characters of a player's claimed accounts into their own |
| `returnCharacters` | `DELETE /servers/<server>/players/<username>/characterMoves` | sends the moved characters back |
| `listPluginPublishers` | `GET /pluginPublishers` | the workflows the site trusts to keep every edition's plugin packages |
| `addPluginPublisher` | `POST /pluginPublishers` | trusts a repository's workflow on a branch for the whole site |
| `removePluginPublisher` | `DELETE /pluginPublishers/<id>` | takes the trust back |

A plugin release published by GitHub Actions reaches the site through the release workflow's own endpoint;
`uploadPackageVersion` is for files built by hand, such as a game client.

## Token

The token is the OpenBao secret `services/ammoliteAPI/<site host>` (`services/ammoliteAPI/ammolite.unseencolor.com`),
with the admin's username in `username` and the token in `password`. Tokens are made on the site's admin API tokens page,
or on the site's host with `python -m ammolite.manage createAPIToken`, and revoked on that page.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ..\facet
.venv\Scripts\python.exe -m pip install -e .
```

Tests (the network and OpenBao stood in for):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user ammolite -- <this folder>\.venv\Scripts\python.exe -m ammoliteMcp
```
