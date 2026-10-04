# comfyui

The workstation's ComfyUI portable install, pinned with its models in `toolingManifest.json`. The server adopts the
install the owner already uses by hand, named by the `comfyuiRoot` environment variable, and keeps it matched to the
pins without touching anything else in it.

| Package | Role |
|---|---|
| `python/comfyuiClient` | The root layout (`toolingLayout.py`), the manifest (`toolingManifest.py`), status (`toolingStatus.py`), sync (`toolingSync.py`), and logging (`toolingLog.py`); no MCP imports |
| `python/comfyuiMcp` | The `comfyui` MCP server |

## Tools

| Tool | Does | Returns |
|---|---|---|
| `getToolingStatus` | Compares the install at `comfyuiRoot` with the pins; never starts ComfyUI | `comfyuiRoot`, `stateRoot`, `comfyui` (`pinnedVersion`, `state`), `models` (`pinned` with each model's folder, file, license, and state; `unpinned`; `interruptedDownloads`; `extraModelPathsYAML`) |
| `syncTooling` | Installs the pinned portable when the root is missing, checks every present pinned model by its full SHA-256, and downloads missing ones | `actions` (`removedInterruptedInstall`, `installed`, `removedInterruptedDownload`, `verified`, `downloaded`) and the new status |

Every tool refuses arguments it does not take, and refuses to run once the server's code changes on disk ("reconnect
with /mcp to load it").

## Tooling

### Folders

| Folder | Holds |
|---|---|
| `<comfyuiRoot>\python_embeded` | The portable's embedded Python |
| `<comfyuiRoot>\ComfyUI` | ComfyUI's code and its default data folders: `models`, `input`, `output`, `user`, `custom_nodes`, `temp` |
| `%LOCALAPPDATA%\comfyui\logs` | This server's log |

### States

`comfyui.state` is one of:

| State | Meaning |
|---|---|
| `missing` | `comfyuiRoot` does not exist |
| `broken` | `python_embeded\python.exe`, `ComfyUI\main.py`, or `ComfyUI\models` is missing, or the version probe failed; `reason` says which |
| `versionMismatch` | The install reports another version (`reportedVersion`) |
| `installed` | The install reports the pinned version |

The version is what the install's own interpreter imports: `python_embeded\python.exe -B -s -X utf8` imports
`ComfyUI\comfyui_version.py` (`-B`, so the probe writes no bytecode into the root).

A pinned model is judged by size; `syncTooling` checks hashes.

| State | Meaning |
|---|---|
| `missing` | The pinned file is not in its folder |
| `sizeMismatch` | The file has another size (`size`) |
| `shadowed` | The file is right, but ComfyUI would load a file of the same name from a folder it searches first (`shadowedBy`); for `diffusion_models` that is `models\unet` |
| `installed` | The file has the pinned size and nothing shadows it |

`unpinned` lists every other file under `ComfyUI\models`, apart from ComfyUI's `put_*_here` placeholders and its
`configs` folder. Unpinned files are reported, never removed. `interruptedDownloads` lists the partial downloads
(`<file>.download`) a stopped server left; the next sync removes them. `extraModelPathsYAML` says whether
`ComfyUI\extra_model_paths.yaml` exists: ComfyUI loads it at every start, and an entry with `is_default` puts its
folders ahead of `ComfyUI\models`, so a pinned model may not be the file ComfyUI loads.

### Sync

- **A missing root** gets the pinned 7z, downloaded into a staging folder beside the root (`<root name>.staging`,
  on the root's volume), hash-checked, extracted with `%SystemRoot%\System32\tar.exe`, and renamed into place as the
  root. The staging folder is removed whether or not it succeeds, and a staging folder an interrupted install left is
  removed first (`removedInterruptedInstall`).
- **An existing root** must be `installed`. A `broken` or `versionMismatch` root is refused: syncTooling never changes
  an adopted root's ComfyUI, so a repair or a version change is done by hand (below).
- **Models.** A present pinned model of the wrong size or hash is refused before anything is downloaded; it is the
  owner's to replace. Partial downloads a stopped server left are removed (`removedInterruptedDownload`). Missing
  models are downloaded beside their destination (`<file>.download`), checked against the pinned size and SHA-256,
  and renamed into place, so a model folder never holds a partial model under its real name.
- **Downloads** stream 1 MiB chunks into a SHA-256, check the announced `Content-Length` against the pin, time out
  after 60 s without data, and retry a reset, stall, cut-off body, or 5xx three times in all; a 404, a malformed
  response, or another `Content-Length` fails at once.
- **Free space** is checked first. A fresh install needs room beside the root for the 7z, its extracted tree (taken
  as 2.3 times the 7z, as measured on 0.38.0), and the models. Missing models need room on each volume they land on,
  following junctions.
- **Progress** counts the bytes downloaded and hashed, of all the call plans to, and only rises. Each download and
  hash reports every 1/50 of its bytes, but not at its end, which the next report stands for; an install also reports
  `extracting ComfyUI <version>`.
- **Cancelling** a sync stops it within one chunk (or a second of extraction), removes its partial download or staging
  folder, and only then frees the call for the next one.

### Manifest

`toolingManifest.json` is ASCII JSON with two-space indent and sorted keys. Its keys are exactly `comfyui`
(`version`, `url`, `sha256`, `size`) and `models`, each keyed `[a-z][A-Za-z0-9]{0,47}` with exactly `folder`, `url`,
`sha256`, `size`, `license`. It is read again on every call.

| Field | Rule |
|---|---|
| `version` | `MAJOR.MINOR.PATCH` |
| `sha256` | 64 lowercase hex digits |
| `size` | a positive integer |
| `comfyui.url` | `https://github.com/Comfy-Org/ComfyUI/releases/download/v<version>/<name>.7z`, the tag equal to `version`, or a `file:///` URL of a `.7z` |
| model `url` | a commit-pinned `https://huggingface.co/<owner>/<repo>/resolve/<40-hex commit>/<path>` (`resolve/main` is refused) or a `file:///` URL |
| file name | the URL's last segment, a `.safetensors` or `.pth` name, unique within its folder |
| `folder` | `background_removal`, `checkpoints`, `diffusion_models`, `text_encoders`, or `vae` |
| `license` | `Apache-2.0`, `BSD-3-Clause`, `CC0-1.0`, `CreativeML-OpenRAIL++-M`, `CreativeML-OpenRAIL-M`, or `MIT` |

`qwen_3_4b.safetensors` is byte-identical in both Comfy-Org repos, so one file serves Z-Image and FLUX.2 klein.

**Adding a model** is a manifest edit and a `syncTooling`. A Hugging Face file's commit, size, and SHA-256 come
from `https://huggingface.co/api/models/<owner>/<repo>/paths-info/<commit>` (`size`, `lfs.oid`), or from the
`X-Repo-Commit`, `X-Linked-Size`, and `X-Linked-ETag` headers of a `HEAD` on its `resolve` URL.

**Changing the ComfyUI version** is done by hand, since the owner uses the install too:

1. Close every ComfyUI running from the root.
2. Download the release's `ComfyUI_windows_portable_nvidia.7z` and check it with `Get-FileHash` against the asset's
   `digest` in `https://api.github.com/repos/Comfy-Org/ComfyUI/releases/tags/v<version>`.
3. Extract it into a new empty folder beside the root (`mkdir <root>-<version>`, then
   `tar -xf <archive> -C <root>-<version>`), which gives `<root>-<version>\ComfyUI_windows_portable`. Never extract
   into the root's parent itself: a root named `ComfyUI_windows_portable` would be overwritten.
4. Move the model files from `<root>\ComfyUI\models` into the new tree's `ComfyUI\models` (on one volume each move
   is a rename), with anything else worth keeping from `input`, `output`, and `user`.
5. Rename the old root aside, move `<root>-<version>\ComfyUI_windows_portable` to the root's name, and remove the
   emptied `<root>-<version>`.
6. Set `comfyui` in `toolingManifest.json` to the new `version`, `url`, `size`, and `sha256`.
7. Run `syncTooling`: it reports ComfyUI installed and checks every pinned model's hash.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

Tests (real files, a real 7z built with System32's `tar.exe`, and a fake portable whose interpreter is Python's own
venv launcher; only the network is replaced, by a local HTTP server on 127.0.0.1 for the retry cases):

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user comfyui --env comfyuiRoot=<ComfyUI portable folder> -- <this folder>\.venv\Scripts\python.exe -m comfyuiMcp
```

A missing `comfyuiRoot` or `LOCALAPPDATA` stops the server at start, naming the variable.

The log is `%LOCALAPPDATA%\comfyui\logs\comfyui.log`, rotated daily and kept 90 days. It records sync actions,
download URLs, retries, and cancels.
