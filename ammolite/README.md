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
| `listPackages` | `GET /packages` | every package with its versions (file, size, SHA-256, source commit, download URL) and servers |
| `createPackage` | `POST /packages` | creates an empty package with its label in an existing category |
| `deletePackage` | `DELETE /packages/<name>` | deletes a package with its versions and files; refused while a server offers it |
| `uploadPackageVersion` | `POST /packages/<name>/versions` | uploads a file on this workstation as the package's newest version |
| `deletePackageVersion` | `DELETE /packages/<name>/versions/<version>` | removes a version and its file |
| `listServers` | `GET /servers` | every server with the packages attached to it |
| `renameServer` | `PUT /servers/<name>/name` | renames a server |
| `getServerInstructions` | `GET /servers/<name>/instructions` | a server's connection instructions (Markdown) |
| `setServerInstructions` | `PUT /servers/<name>/instructions` | replaces them |
| `attachPackage` | `PUT /servers/<name>/packages/<package>` | offers a package on a server's page |
| `detachPackage` | `DELETE /servers/<name>/packages/<package>` | stops offering it |

A tool release published by GitHub Actions reaches the site through the release workflow's own endpoint;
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
claude mcp add --scope user ammolite --env ammoliteURL=https://ammolite.unseencolor.com:1996 --env facetOpenBaoAddress=https://corundum.lab.example.test --env facetWorkstation=workstation -- <this folder>\.venv\Scripts\python.exe -m ammoliteMcp
```
