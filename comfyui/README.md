# comfyui

Runs the workstation's ComfyUI portable on its GPU, bound to 127.0.0.1, and keeps the install matched to the version
and models pinned in `toolingManifest.json`. The server adopts the install the owner already uses by hand, named by
the `comfyuiRoot` environment variable, and changes nothing in it beyond its own input and output folders and the
pinned models. Images are made through purpose-built tools; a raw graph goes through `runWorkflow`, the fallback, which
is logged and counted.

| Package | Role |
|---|---|
| `python/comfyuiClient` | The root layout (`toolingLayout.py`), the manifest (`toolingManifest.py`), status (`toolingStatus.py`), sync (`toolingSync.py`), the ComfyUI child (`comfyProcess.py`, `windowsProcesses.py`), its HTTP API (`comfyAPI.py`), graph builders (`workflowGraphs.py`), runs and job folders (`generationRuns.py`, `jobFolders.py`), image reading, alpha-weighted Lanczos, cover crops, and cutouts (max-channel or mask alpha, trimming, the contain fit, the push-pull bleed) (`imageOperations.py`), coin rim detection and the disc cut (`discDetection.py`), destination checks and atomic writes (`outputFiles.py`), contact sheets, icon reviews, and previews (`previewSheets.py`), texture measures, wrap-aware resizing, finishing to targets, the palette transfer, normal maps, and transition strips (`textureOperations.py`), each texture surface's framing and EQ targets (`textureSurfaces.py`), the machine profile (`machineProfile.py`), and logging (`toolingLog.py`); no MCP imports |
| `python/comfyuiMcp` | The `comfyui` MCP server |
| `customNodes/comfyuiMcpNodes` | The only custom nodes the server's ComfyUI loads: `SeamlessTilingModel` and `SeamlessTilingVAE` |

## Tools

| Tool | Does | Returns |
|---|---|---|
| `getToolingStatus` | Compares the install at `comfyuiRoot` with the pins and reports the machine profile, the ComfyUI child, job folders, and fallback use; never starts ComfyUI | `comfyuiRoot`, `stateRoot`, `comfyui` (`pinnedVersion`, `state`), `models` (`pinned` with each model's folder, file, license, and state; `unpinned`; `interruptedDownloads`; `extraModelPathsYAML`), `machineProfile` (`state`, `reasons`, and `launchFlags` when current), `process` (`state`: `notStarted`; `running` with `pid`, `url`, `startedUTC`, `idleSeconds`, `launchFlags`, `customNodesCurrent`; `exited` with `pid` and `exitCode`, an exit the next ComfyUI call reports; `crashed` with `lastCrash`), `jobs` (`count`, `bytes`), `runWorkflow` (`calls`, `logFiles`) |
| `syncTooling` | Installs the pinned portable when the root is missing, checks every present pinned model by its full SHA-256, and downloads missing ones | `actions` (`removedInterruptedInstall`, `installed`, `removedInterruptedDownload`, `verified`, `downloaded`) and the new status |
| `profileMachine` | Benchmarks the launch flag candidates on fresh ComfyUI starts and writes the machine profile that every start takes its flags from | The profile: `profileFormat`, `comfyuiVersion`, `benchmarkModels`, `hardware`, `launchFlags`, `benchmarks` (`flags`, `usable`, `startSeconds`, `familySeconds`, `reason`) |
| `stopComfyUI` | Stops the ComfyUI child now | `state` `stopped` with `pid`, `exitCode`, `uptimeSeconds`, or `notStarted` |
| `describeNodes` | `/object_info` of 1-20 node classes, for writing a `runWorkflow` graph; starts ComfyUI | Each class's entry; an unknown class is refused by name |
| `generateImages` | Makes images from 1-16 labelled prompts with `zImage` (Z-Image Turbo, text only) or `klein` (FLUX.2 klein 4B with 0-3 reference images, and per prompt an optional `startImage` refined image to image, keeping `likeness` 0-0.9 of it), 1-8 variants each (16 images at most), every subject sharing each variant's seed | A contact sheet in prompt order (a row per prompt and a column per variant; with one variant, a grid of up to four columns), then `job`, `folder`, `model`, `seconds`, `images` (`label`, `seed`, `path`, `width`, `height`, `seconds`), `references` (`path`, `originalSize`, `preparedSize`, `scale`, `staged`) |
| `generateTextures` | Makes seamless textures with SDXL and seamless tiling from 1-16 labelled prompts, 1-8 variants each, for a `surface` (`ground`, `wall`, `roof`, `trim`) that sets the framing, the negative prompt, and the tiling: 1024x1024 tiling both ways, or for trim 1024x256 (or 1024x512) tiling across only; a prompt's `startImage` with `likeness` makes it image to image | A contact sheet of the textures at the finished size (a quarter) tiled, then `job`, `folder`, `surface`, `tiling`, `size`, `finishedSize`, `seconds`, `images` (`label`, `seed`, `path`, `width`, `height`, `seconds`, `startImage`, `likeness`, `seamRatios`, and `finished`: `brightness`, `contrast`, `saturation`, `largeScaleStd`, `octaveShares`, `medianFrequency`, plus `texelsPerUnit` and `featureSizeUnits` with `worldUnitsPerRepeat`), `reference` (EQ's medians) |
| `cutMedallion` | Cuts a round coin out of an image into a square RGBA PNG icon (16-256 px), transparent outside the disc, written to 1-4 destinations | A review (the source with the cut circle drawn on it beside the icon at 20, 28, 32, 46, and 48 px on black and white, plus 32 px magnified), then `circle`, `residual`, `rimCoverage`, `size`, `bytes`, `destinations` |
| `cutOut` | Cuts a subject out of an opaque image into an RGBA `.png` or `.webp`: alpha from the brightest channel over black (`maxChannel`) or from BiRefNet's mask (`backgroundRemoval`, in ComfyUI), trimmed to the subject, optionally contain-fitted into a box, centred or (`anchor=bottom`) standing on its bottom margin, optionally made binary, with the colour under transparency bled from the edge | A preview over dark, light, and a checkerboard, then `path`, `width`, `height`, `bytes`, `transparentShare`, `opaqueShare` (alpha at least 0.5), `partialShare` (alpha between 0 and 1), `reference` (EQ's foliage cards), `subjectBox`, `scale`, `blackPoint` (`maxChannel`), `job` and `mask` (`backgroundRemoval`) |
| `exportImage` | Crops an image to an exact size around a focus point and scales it down into `.png`, `.jpg`, or `.webp` with no metadata; refuses to upscale | A preview, then `path`, `width`, `height`, `bytes`, `scale` |
| `finishTexture` | Finishes a generated texture into an 8-bit RGB PNG at a power-of-two size: wrap-aware Lanczos, then contrast with the large-scale shading held under a ceiling, brightness, and saturation, each target from an argument, from a `guide` of 1-16 of a zone's own textures (whose palette it also takes on), or from the surface's EQ medians | A tiled preview, then `path`, `width`, `height`, `bytes`, `seamRatios`, `brightness`, `contrast`, `saturation`, `largeScaleStd`, `octaveShares`, `medianFrequency`, `clippedShare`, `targets` (each `value` and `source`: `argument`, `guide`, or `eqgDefault`), `guide`, `palette`, `texelsPerUnit`, `featureSizeUnits`, `reference` |
| `deriveNormalMap` | Derives a DirectX normal map from a finished diffuse the way EQ's own are made, from wrapped central differences of its luma, with the strength solved for an RMS tilt | A preview (the map tiled, and the diffuse lit through it from the top-left), then `path`, `width`, `height`, `bytes`, `strength`, `rmsXY`, `meanBlue`, `seamRatios`, `reference` |
| `stitchTransition` | Stitches a one-way transition strip for zonewright's `paintTransition` from two finished textures of one size, pixel for pixel through a soft (EQG) or hard (classic) mask: the neighbour at the bottom, the own texture at the top; ground to ground, or ground to wall for a wall-foot strip | A preview (own, strip, neighbour, mask, each 3 across), then `path`, `width`, `height`, `bytes`, `seamRatios` (along, across), `pureShare`, `rampShare`, `borderLengthRatio`, `reference`, `paintTransition` (`worldUnitsPerRepeat`, `width`, `widthPerRepeat`) |
| `reviewIcons` | Shows 1-10 icons at true pixel size: each of 1-8 sizes on each of 1-4 backgrounds, plus 32 px magnified | The PNG sheet, then `rows` (the paths) and `columns` |
| `runWorkflow` | Runs an API-format graph (1-200 nodes) with 0-8 staged images; the fallback for what no tool covers. Output nodes other than `SaveImage`, `SaveImageAdvanced`, and `PreviewImage` are refused | A contact sheet, then `job`, `folder`, `promptID`, `outputs` (`nodeID`, `path`, `width`, `height`), `seconds`, `images` (`path`, `originalSize`, `preparedSize`, `scale`, `staged`); more than 40 saved files end in an error naming the job folder |

Every tool refuses arguments it does not take, and refuses to run once the server's code changes on disk ("reconnect
with /mcp to load it"). Tools that use ComfyUI or its install hold one lock; a call that finds it held reports
`waiting for another comfyui call` and waits. The finishing tools (`cutMedallion`, `exportImage`, `reviewIcons`,
`finishTexture`, `deriveNormalMap`, `stitchTransition`, and `cutOut` with `maxChannel`) run on the CPU, never start
ComfyUI, and do not hold the lock; `cutOut` with `backgroundRemoval` holds it while BiRefNet makes the mask.

## Asset recipes

| Asset | Recipe |
|---|---|
| Heritage medallion (whole coin) | `generateImages(klein, references=[todSheet.png])`, prompting one coin in the reference's style with the heritage's emblem, then `cutMedallion` into both gender folders of the icon pack (`race/male/<heritage>.png`, `race/female/<heritage>.png`) at 128 px, then `reviewIcons` beside the existing Throne of Destiny medallions cut the same way |
| Refining a chosen image | `generateImages(klein)` with the image as each prompt's `startImage` and also as a reference, `likeness=0.7` and `steps=8`, prompting "Keep this exact ... surface, rim, lighting, colors, and background. Only redraw its emblem, ..., with bolder, cleaner ... lines". Without the reference the surface drifts (worn gold came back polished at 0.6 and 0.4); with it, 0.7 and 0.5 both kept the coin and cleaned the lines. A result can be the next call's `startImage` |
| Hero art | `generateImages(zImage, width=1920, height=832)`, then `exportImage` to `.webp` at the size the site settles on |
| Hall crystal | `generateImages(zImage, width=832, height=960)`, prompting "... isolated on pure black", then `cutOut(box=[440, 480], anchor=bottom, margin=10)`: `backgroundRemoval` for a painted crystal, whose dark heart must stay opaque, and `maxChannel` only for a subject that is all glow, since it makes everything dark translucent |
| Foliage or cutout card | `generateImages(zImage)`, prompting "... on a plain flat gray background", then `cutOut(backgroundRemoval)` into a power-of-two `box`, as EQ's cards are: 256x256 (two thirds of them) or 512x512, 256x512 and 128x256 for tall plants. A ground-rooted plant takes `anchor=bottom, margin=0`, so it runs off the bottom edge; a branch or canopy card `anchor=center` with `margin` 2-6. Soft alpha is kept unless zonewright's alpha test needs `alphaThreshold=0.5`; `opaqueShare` should land in EQ's 0.13-0.61 (median 0.34) and `partialShare` near its 0.12. Other cutouts keep their own boxes (crystals 440x480) |
| Ground pair with a transition | `generateTextures(surface=ground)` for each ground, 2-4 variants; `finishTexture(surface=ground, brightness=<material table>, worldUnitsPerRepeat=16)` at 256, or with a zone's textures as `guide`; `deriveNormalMap` on each; `stitchTransition(own, neighbor)` (soft, the EQG default) and `deriveNormalMap(tiling=horizontal)` on the strip. In zonewright: `createMaterial` for the three, `projectUVs` at the bases' repeat, and `paintTransition` with `worldUnitsPerRepeat` = the bases' repeat and `width` = repeat x strip height / strip width, which is the repeat itself for a square strip (16 and 16 for EQG ground) |
| Building texture set | `generateTextures` per surface (`wall`, `roof`, `trim`), with the zone's own building textures (below) as `startImage` where a texture should keep their layout (likeness 0.35 kept Qeynos's shingle rows and rubble stones), and a flat tiling layout sketch as `startImage` (likeness 0.45) for regular structure that text alone turns into abstract patterns, such as half-timbering; trims at `aspect=2:1`, since 1024x256 comes out as blurred stripes. Then `finishTexture` with the same textures as `guide` at the zone's own sizes (256x256 walls and roofs, 256x64 or 256x128 trims), `deriveNormalMap` on each (`tiling=horizontal` for trims), and `stitchTransition(own=<wall or foundation>, neighbor=<street ground>)` for a wall-foot strip, ground at the bottom, as EQG's are |
| Unique building pieces (doors, windows, shop fronts, signs) | Not tiling textures: `generateImages(klein, references=[up to three of the zone's textures])` for the zone's style, or `zImage`, prompting one straight-on piece filling the frame; `exportImage` to power-of-two sizes (a door 128x256, a window 128x128 or 256x256); a hanging sign generated "... on a plain flat gray background" and `cutOut(backgroundRemoval, box=[256, 128])` for its alpha |
| A zone's guide textures | zonewright's `findAssets` (kind texture, zone, and a need such as "plaster wall") lists a zone's textures with their uses; `getAsset` gives each one's `file`, the extracted DDS or BMP under `%LOCALAPPDATA%\zonewright\catalog\textures\<sha256[:12]>\`, which Pillow reads. Pass those paths as `guide` (opaque, any size; palette BMPs are read too) and, for tiling ones with the right aspect, as `startImage` |
| Concept or reference art | `generateImages(zImage)`, or `generateImages(klein)` with the owner's references |

## Tooling

### Folders

| Folder | Holds |
|---|---|
| `<comfyuiRoot>\python_embeded` | The portable's embedded Python |
| `<comfyuiRoot>\ComfyUI` | ComfyUI's code and its default data folders: `models`, `input`, `output`, `user`, `custom_nodes`, `temp` |
| `<comfyuiRoot>\ComfyUI\input\mcp` | Images staged for `LoadImage`, named `<sha256[:16]>.png` by their content |
| `<comfyuiRoot>\ComfyUI\output\mcp\<job>` | One job folder per generating call: its images and `job.json` |
| `%LOCALAPPDATA%\comfyui\machineProfile.json` | The machine profile |
| `%LOCALAPPDATA%\comfyui\logs` | This server's logs |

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
8. Run `profileMachine`; every call that would start ComfyUI refuses until the profile names the new version.
9. Run `liveTests\recordFixtures.py` and both test tiers. `seamlessTiling` v2 rests on ComfyUI internals (every
   `Conv2d` forward ending in `_conv_forward`, the model's `model_function_wrapper`, the VAE's `decode`, `encode`, and
   tiled method names), and the live seam test is what notices a change there.

## ComfyUI process

ComfyUI starts on the first call that needs it, as a child of this server:

```
<root>\python_embeded\python.exe -X utf8 -s <root>\ComfyUI\main.py --listen 127.0.0.1 --port <port>
  --extra-model-paths-config <this folder>\comfyPaths.yaml --disable-all-custom-nodes
  --whitelist-custom-nodes comfyuiMcpNodes --disable-api-nodes <launchFlags from the machine profile>
```

| Choice | Why |
|---|---|
| No `--base-directory`, `--models-directory`, or `--output-directory` | ComfyUI uses its own folders inside `<root>\ComfyUI`, the ones the owner uses by hand |
| `-X utf8` | The portable's `._pth` isolates its interpreter, and piped output would otherwise be cp1252 |
| `comfyPaths.yaml` | Adds this folder's `customNodes` to ComfyUI's custom node folders (the path is relative to the yaml) |
| `--disable-all-custom-nodes --whitelist-custom-nodes comfyuiMcpNodes` | Only this server's nodes load; whatever is in `<root>\ComfyUI\custom_nodes` (the old `seamlessTiling` copy, `websocket_image_save.py`, nodes the owner installs) is skipped by folder name |
| `--disable-api-nodes` | Drops ComfyUI's paid cloud nodes and their import time |
| `--port` | The server binds `127.0.0.1:0`, reads the port, and passes it, since ComfyUI never announces a port given as 0. A child that exits 1 with `is already in use` lost a race for the port and starts again on another, three tries in all |

- **Job Object.** The child runs in a Job Object that kills it when its last handle closes, so a server that is killed
  or reconnected never leaves ComfyUI holding GPU memory, pinned RAM, and the port.
- **Readiness.** `GET /system_stats` is polled every 0.5 s for up to 240 s (a cold first start took about 55 s, a warm
  one 10-12 s). Then ComfyUI must report the pinned version, a CUDA device, and every node class the graph builders
  use, none of them from a custom node other than `comfyuiMcpNodes` (ComfyUI only logs a custom node that fails to
  import). A failed check, or an error answer while it starts, stops the child and reports the reason with its exit
  code, if it exited, and its last 40 output lines.
- **Coexistence.** ComfyUI is not started while any process runs a `python_embeded\python.exe` (the owner's own
  ComfyUI, another session's, or an orphan): two on 11 GB would fight over memory. The server's own version probe runs
  that interpreter too, so the check waits for a probe in flight rather than taking it for a ComfyUI. A folder named
  `comfyuiMcpNodes` in `<root>\ComfyUI\custom_nodes` is refused too, since the whitelist would load it as well.
- **Restart.** A call that finds the custom node code changed (size or modification time of `customNodes\**\*.py`) or
  other launch settings (pinned version, profile flags) restarts ComfyUI first and says so:
  `restarting ComfyUI: custom node code changed`, `restarting ComfyUI: launch settings changed`.
- **Crash.** A child that exits is reported to the call that finds it as
  `ComfyUI exited with code N during <tool>; the next call starts a fresh one`, with its last output, and kept as
  `lastCrash` in the status. A dropped connection waits up to 10 s for the child to exit and is then that crash; a
  child still running after a dropped connection is left running, and the call fails with the dropped request and
  `ComfyUI (pid N) still runs and was left running`. Out of memory and node exceptions are failed jobs, not crashes.
- **Stop.** `stopComfyUI` kills the child at once; ComfyUI has no shutdown route and its database recovers at the next
  start. ComfyUI also stops 600 s after the last call that used it, and when the server exits. A child that has not
  exited 30 s after being killed is an error naming its pid; the idle stop logs it and tries again after another idle
  period.

### Custom nodes

`customNodes\comfyuiMcpNodes` holds `seamlessTiling` v2. `SeamlessTilingModel(model, tiling)` returns a clone whose
sampling runs inside circular padding: every padded `Conv2d` of the diffusion model gets an instance `_conv_forward`
that pads circularly, for the duration of that sampling call only. `SeamlessTilingVAE(vae, tiling)` returns a copy whose
`decode` and `encode` do the same on the VAE; the encoder's `Downsample` layers, which pad right and bottom with zeros
by hand before an unpadded stride-2 `Conv2d`, get an instance `forward` that pads circularly instead. `tiling` is
`both` (the default) or `horizontal`, which pads circularly across x and with zeros down y, for trims that repeat
along their length only. Its tiled coding methods raise
`tiled VAE coding breaks seamless tiling; lower the size` (ComfyUI falls back to tiled coding when it runs out of
memory, and tiles that each wrap on themselves leave seams). A model given `SeamlessTilingModel` twice is refused when
it samples: `seamless tiling is already active on this model`. Nothing shared changes outside a call, so ComfyUI's
cache stays correct: a graph without the nodes does not tile, even right after one with them. Models without `Conv2d`
layers (FLUX.2, Z-Image) are refused.

## Machine profile

`profileMachine` stops ComfyUI and starts it fresh for each candidate, no flags and `--force-fp16`. Each runs zImage (8
steps), klein with one synthetic reference (4 steps), and the tiled SDXL texture (10 steps) at 512 px, each twice
(seeds 1 and 2, since an identical graph would be answered from ComfyUI's cache); the second, warm run is timed. A
candidate is usable only if every image finishes with mean luminance 0.02-0.98 and deviation at least 0.02, which
black or NaN fp16 output fails. A candidate that fails to start, crashes, or fails a prompt is unusable with that
error as its `reason`; a refusal no flag causes (another ComfyUI running, a shadowing `comfyuiMcpNodes` folder, failed
readiness) or an API error stops `profileMachine` instead. The usable candidate with the fewest warm seconds wins,
fewer flags on a tie.

The profile records `profileFormat`, `comfyuiVersion`, the benchmarked models' hashes, and a hardware fingerprint read
from the registry (logical processors, the processor name, and each display adapter's driver description, driver
version, and memory). A change to any of them makes it stale, and so do keys other than the six it is written with
and `launchFlags` that are not one of the candidates (they are appended to ComfyUI's command line, where a later
`--listen` would win); every call that would start ComfyUI then refuses with the reasons and "run profileMachine".
On this workstation (RTX 2080 Ti, ComfyUI 0.38.0) both candidates loaded fp16 weights and an fp32 VAE, and
`--force-fp16` won narrowly: 16.4 s of warm runs against 17.0 s.

## Images

### Generation

- **Labels** name the files: `[a-z][A-Za-z0-9]{0,47}`, unique within a call. Prompts are stripped and 1-2000
  characters.
- **Seeds.** Variant k of every prompt uses `seed + k`, so a column of the sheet shares its noise across the set.
  `seed` runs 0 to 2^48 minus the variant count; an omitted seed is drawn at random and reported. A seed reproduces its
  image exactly: zImage at 512 px gave identical pixels after `stopComfyUI` and a fresh start.
- **Sizes** are multiples of 16, 256-2048 a side, at most 2,097,152 pixels; steps default to 8 for zImage (4-30) and 4
  for klein (2-12). Each image has 600 s.
- **References** (klein only) are staged as `runWorkflow` images are (below) and chained into both conditionings
  through `ReferenceLatent`. `scale` shows how far a small source was enlarged: a 95x94 original is scaled 10.779x.
- **Files.** Each image is `<root>\ComfyUI\output\mcp\<job>\<label>-<seed>_00001_.png`, its PNG `prompt` chunk the full
  graph; `job.json` records the arguments (seed and steps resolved) and each prompt's seed, prompt ID, file, and
  seconds, and the contact sheet is kept as `sheet.jpg`.
- **Timings** on this workstation (RTX 2080 Ti, `--force-fp16`): zImage at 512 px 5.2 s warm and 10.1 s for the first
  image after a start (ComfyUI starts in 10-12 s); klein at 1024 px with one reference 10-14 s an image, six images and
  a start in 85 s.

### Finishing

- **Destinations** are absolute paths in existing folders, with the suffixes each tool names; folders are never
  created, and an existing file is replaced only with `overwrite` (logged as a warning). Every destination's file is
  written beside it before any is renamed into place, so a failed write changes none of them, and a failed write or
  rename removes the temporary files; a rename refused part-way (a destination another program holds open) leaves the
  destinations before it replaced, as the log shows. Files carry no metadata: no generation graph, ICC profile, or
  EXIF.
- **Sources** are RGB, RGBA, or L images, turned upright by their EXIF orientation; palette and bilevel images are
  refused. Scaling is Lanczos with colour weighted by alpha, so a transparent pixel's colour never bleeds into the edge
  and a flat colour stays exact up to a hard alpha edge.
- **cutMedallion** finds the coin's rim as the edge where the coin, brighter or more coloured than whatever lies outside
  it, ends. The background is the median of the frame's outer 2%; a shadow only darkens it, so its edges do not count,
  and a coin seen slightly from below is cut at its face. The centre is searched on a grid around the foreground's
  centroid for the circles with the strongest such edges, the radius is the median of each of 720 rays' outermost
  strong edge, and three least-squares (Kasa) passes fit the circle to each ray's outermost strong edge within 3% of
  it. `rimCoverage` is the share of rays that found the rim there, and a fit under 85% is refused (an ellipse of 0.93 or
  narrower falls under); `residual` is the RMS distance of those edges from the circle. The disc is cut with 4x4
  supersampled edge coverage and scaled so it spans `size - 2 * margin` pixels. On the Throne of Destiny medallions and
  klein's coins, coverage was 0.91-0.997 and the residual 2.7-7.3 px at 1024 px. `circle` replaces the detection.
- **exportImage** crops the largest box of the target aspect around the focus, clamped to the image, and refuses an
  upscale ("would upscale 1.14x; generate larger") and transparency into JPEG.
- **cutOut** takes an opaque source (one with transparent pixels is refused: cutOut makes the alpha) and builds alpha
  one of two ways:
  - `maxChannel` treats the subject as light on black. The black point is the brightest channel value in the frame's
    outer 2% ring: generated "pure black" grounds carry noise of a few levels, which the ring's brightest pixel bounds
    (a lower percentile left specks that stretched the trim to the frame's edges). Levels map the black point to 0, alpha
    is the brightest channel left, and colour is divided by it, so the cutout laid over black is the levelled source
    exactly, and over pure black the source itself. A black point over 16/255 is refused as a background that is not
    black. Everything dark becomes translucent, so this suits glow, not a painted subject with dark parts.
  - `backgroundRemoval` runs BiRefNet (`LoadBackgroundRemovalModel`, `RemoveBackground`, then `SolidMask` and
    `MaskComposite` adding half a level, `MaskToImage`, `SaveImage`) on the source staged at its own size, since
    `RemoveBackground` squeezes its input to 1024x1024 and returns the mask at the input's size; the mask's red channel
    is the alpha, and the source keeps its colour. `SaveImage` truncates to 8 bits, so without the half level a mask
    just under 1 saved as 254: the red disc's inside came out 93% at 254, and rounded it is 99% at 255. The mask stays
    in the call's job folder. BiRefNet can still stay just under 1 inside a subject: rounded, crystal 9101's mask is 98%
    at 255, but crystal 9100's lower part stayed at 253-254 (21% of its subject, 66% at 255), so pass
    `alphaThreshold` where the subject must be fully opaque.

  Alpha that would quantize to 0 is 0. The cutout is trimmed to the bounds of its visible pixels (with
  `alphaThreshold`, of the pixels at or above it). With `box`, the subject is contain-fitted into the box less `margin`
  on every side with alpha-weighted Lanczos, centred, or with `anchor=bottom` centred across and standing `margin` px
  above the bottom; an enlargement is refused ("would upscale 1.40x; generate larger or pass a smaller box"). Without
  `box` it keeps its pixels with `margin` px of transparency around it, and `anchor` is refused. `alphaThreshold` then
  makes alpha binary; an opaque `maxChannel` pixel takes the colour it had over black, since its divided colour would
  be at full brightness (on crystal 9100 the opaque pixels' brightest channel spans 121-255 instead of all 255).
  Last, a push-pull bleed fills the colour under every transparent pixel from the nearest visible ones, alpha-weighted
  through a 2x2 pyramid, since linear filtering (zonewright's textures, a browser scaling the image) blends a
  transparent texel's colour into the edge; WebP is written with `exact` so the encoder keeps it. On the 832x960 ruby
  crystal cut into 440x480 standing 10 px up, `maxChannel` found a black point of 9/255 and a subject of 275x820 px in
  0.4 s; `backgroundRemoval` took 16.9 s with a ComfyUI start (1.8 s in ComfyUI, 1.5 s warm).
- **reviewIcons** lays each icon out at true pixel size; a sheet over 1568 px on a side, which Claude would see scaled,
  is refused. A row is at least 152 px high for the 4x panel, so a call shows at most ten icons, and fewer at sizes over
  128 px.

### Inline images

| Image | Format | Measured |
|---|---|---|
| Contact sheet | JPEG q88, at most 1568 px, cells at most 512 px with a `label seed` strip | six 1024 px images: 434 KB of base64 |
| `cutMedallion` review | PNG, true pixel size | 380-583 KB of base64 |
| `reviewIcons` sheet | PNG, true pixel size | four icons: 149 KB of base64 |
| `exportImage` preview | JPEG q90, at most 1024 px | |
| `cutOut` preview | JPEG q90, at most 1024 px: the cutout over dark, light, and a checkerboard | 440x480 crystals: 55-73 KB of base64 |

## Textures

### Generation

`generateTextures` runs the tiled SDXL graph (`dpmpp_2m`, Karras, 30 steps, cfg 6.5 by default) at 1024 px wide, since
a 4x wrap-aware downsample to 256 puts SDXL's 20-60 px features at EQ's 5-15 px. Each surface puts its framing before
the prompt and has its own default negative prompt (all of them: seams, border, frame, text, watermark, perspective,
vanishing point, horizon, uneven lighting, gradient, vignette, cast shadows, specular highlights):

| Surface | Framing | Negative adds | Tiling | Size, finished size |
|---|---|---|---|---|
| `ground` | orthographic top-down view, flat even diffuse lighting, uniform fine detail | large objects, single focal object | both | 1024x1024, 256x256 |
| `wall` | straight-on front elevation of a flat wall surface | windows, doors, people, plants, sky, ground, roof | both | 1024x1024, 256x256 |
| `roof` | straight-on view of a roof covering laid in even horizontal rows | sky, chimney, gutter, walls, windows | both | 1024x1024, 256x256 |
| `trim` | a horizontal architectural band running left to right, straight-on | sky, walls, windows, people | horizontal | 1024x256, 256x64 (`aspect=2:1`: 1024x512, 256x128) |

`tiling` overrides the surface's. A `startImage` must tile where the texture tiles and have the generation's aspect; it
is wrap-resized (Lanczos) to the generation size, staged like a reference, encoded through `SeamlessTilingVAE`, and
sampled from at denoise 1 - `likeness` (0.5 by default), so the result keeps its layout and still tiles. A texture
whose seam ratio (zonewright's measure, on the generated image) is over 1.5 on an axis it tiles fails the call, naming
each one; its files stay in the job folder. The returned measures are taken on the wrap-downsample to the finished
size, next to EQ's medians for the surface.

On this workstation (RTX 2080 Ti, `--force-fp16`, 30 steps) a 1024x1024 texture takes 21-30 s, 1024x512 12-15 s, and
1024x256 8-11 s; six walls with a ComfyUI start took 177 s. SDXL is not coherent at 1024x256 (262,144 pixels, a
quarter of its training size): trims there came out as blurred stripes, while 1024x512 held carved moldings. Text
alone does not lay out regular structure either: "half-timbered wall" gave abstract crack and lattice patterns, and a
tiling layout sketch (flat plaster with a timber grid) as `startImage` gave a clean timber frame.

### Finishing

`finishTexture` takes a source whose sides are powers of two and that tiles where its surface (or `tiling`) says, and:

1. wrap-resizes it (Lanczos, the tiling axes padded by wrapping) to `width` and the height that keeps its aspect;
2. with a `guide`, maps its colours onto the guides': the Monge-Kantorovich linear transfer (Pitié and Kokaram 2007),
   the affine map in CIELAB (D65) that gives the texture the guides' pooled mean and covariance while moving its
   colours least;
3. sets the contrast (luma deviation) and holds the large-scale deviation (luma blurred with wrap at sigma = short
   side / 16) at or under `largeScaleStd`, alternating the two until both hold, since EQ's textures carry almost no
   large-scale shading;
4. shifts luma to the brightness, then scales chroma (luma kept) to the mean HSV saturation.

Every step changes luma by the same amount in each channel or scales chroma around luma, so contrast, brightness, and
saturation hold exactly before the 8-bit write. Targets come from the argument if given, else the guides (the median of
each over the guides, each guide measured the same way after a wrap-downsample to the finished long side if larger),
else the surface's defaults (`eqgDefault`); brightness has no default, since it belongs to the material. A result
that pushes more than 1% of channel values out of range, or that does not tile, is refused; a guide set of very
saturated textures (Qeynos's orange woods measure 0.56-0.79) can do that, and a saturation or contrast argument eases
it. Classic guides also bring classic large-scale shading: Qeynos's walls measure 0.04-0.11 against EQG's 0.019.
`finishTexture` takes about 1 s, `deriveNormalMap` and `stitchTransition` 0.1 s.

### Texture targets

EQ's medians, measured by `textureOperations.measureTexture` on the extracted textures behind zonewright's committed
catalog (`catalog\measured\zone_*.json`; a texture at most 256 px on its long side, larger ones wrap-downsampled):
ground is solid, mostly flat zone geometry (at least 60% flat, 1% of the zone's area, under 20% on objects), walls are
square textures that tile and lie at least 80% on vertical faces, roofs are square tiling textures named roof, shingle,
or thatch on at least 50% sloped faces, and trims are textures at least twice as wide as tall that tile across only and
lie at least 60% on vertical faces; each used on at least 0.05% of a zone's textured area and opaque.

| Surface | Textures | Brightness | Contrast | Saturation | largeScaleStd | Median frequency | Defaults (contrast, saturation, largeScaleStd) |
|---|---|---|---|---|---|---|---|
| ground (EQG) | 150 | 0.32 stored, 0.25 effective | 0.058 | 0.297 | 0.010 | 29.6 | 0.07, 0.297, 0.014 (the texture survey's EQG ground) |
| wall (EQG) | 394 | 0.334 | 0.079 | 0.272 | 0.0187 | 21.2 | the medians |
| roof (EQG) | 17 | 0.276 | 0.092 | 0.302 | 0.0138 | 17.0 | the medians |
| trim (both eras; EQG has only 8) | 44 | 0.281 | 0.113 | 0.136 | 0.0395 | 11.8 | the medians |

Classic for comparison: ground 316 (contrast 0.072, largeScaleStd 0.016), walls 870 (0.102, 0.029), roofs 35 (0.101,
0.026, median frequency 7: big shingles). zonewright exports `Opaque_MaxCB1`, which multiplies the diffuse by no
coverage map, so a diffuse carries its final brightness: the effective one, about 0.78 of the stored EQG value under
MPL coverage.

Brightness by material without a guide (classic ground, and EQ's effective median 0.25):

| Material | Brightness |
|---|---|
| Grass | 0.20-0.28 |
| Dirt, mud | 0.13-0.34 |
| Rock, cobbles | 0.16-0.35 |
| Sand | 0.52-0.54 |
| Snow | 0.76 |
| Walls, roofs, trims | the medians above, or a guide |

### Normal maps

`deriveNormalMap` builds n = normalize(-k dL/dx, -k dL/dy, 1) from the sRGB luma L (0.299, 0.587, 0.114), optionally
blurred with wrap, with central differences that wrap on the tiling axes (one-sided at the top and bottom rows for
`tiling=horizontal`), and stores it as n * 0.5 + 0.5 in 8-bit RGB with blue: the DirectX convention (green points down
the image) that 4120 of 4322 EQ normal maps pass. k is bisected so the RMS of the unit normals' x and y is `rmsTilt`
(0.13, EQG ground's 0.12/0.14); EQ's own k has median 7 (p10-p90 2.3-16.7). A diffuse that needs k outside 1-40 is
refused as too flat or too busy.

### Transition strips

`stitchTransition` stitches the two textures pixel for pixel, unshifted, as EQ's strips are: mask 1 is the own texture
(the top rows, away from the border), 0 the neighbour (the bottom rows, on the border, which zonewright's export puts at
the strip's last file row). The border runs at `boundary` of the height from the bottom along a curve of integer
frequencies 1 to width / 4 with seeded phases, so it repeats exactly across the width, scaled to wander up to `wander`.
`soft` (EQG) ramps across `ramp` of the height with per-pixel grain (half smooth wrapping noise, half white noise)
inside the ramp, which leaves about 10% of the ramp's pixels pure, as EQG's 3-31%; `hard` (classic) cuts a ragged
border (amplitude f^-0.5) with a 2 px smoothstep fringe. The last 1/16 of the rows at each edge are pure, so the band
(boundary +- wander +- half the ramp or fringe) must stay inside them. Ground to ground is a ground transition;
ground as neighbour and a wall or foundation as own is a wall-foot strip, ground at the bottom and wall at the top, as
every EQG wall-foot strip measured is.

## Runs and job folders

- A call queues all its prompts up front under its own prompt IDs (UUIDs), then follows them in order with
  `GET /api/jobs/{id}` every 0.5 s.
- Progress counts finished prompts: `<prompt> queued (k of n)`, `<prompt> running (k of n)`,
  `<prompt> done in S s (k of n)`, after `starting ComfyUI <version>` or a restart message.
- A refused graph is reported node by node from ComfyUI's `node_errors`
  (`<node> <class>: <type> <message> (input <name>, received <value>)`); a 200 that still carries `node_errors` is
  cancelled and refused the same way. A failed prompt names its node, exception type, and message, adds a hint for out
  of memory, lists files already saved, and cancels the call's other prompts. A prompt past its deadline is cancelled
  and reported with ComfyUI's last output.
- Cancelling a call posts its prompt IDs to `/api/jobs/cancel` (the running one is interrupted, pending ones dropped),
  marks `job.json` cancelled with the finished prompts kept, and only then frees the lock.
- Each call that runs a graph (`generateImages`, `runWorkflow`, `cutOut` with `backgroundRemoval`) writes
  `<root>\ComfyUI\output\mcp\<UTC yyyymmdd-HHMMSS-ffffff>-<tool>\`: ComfyUI's PNGs, whose `prompt` chunk holds the full
  graph, and `job.json` with `tool`, `arguments`, `comfyuiVersion`, `launchFlags`,
  `models` (key: SHA-256), `state` (`running`, `complete`, `failed`, `cancelled`), and `prompts` (each one's identity,
  `promptID`, `outputs`, `seconds`). Nothing prunes job folders; the status reports their count and bytes.
- Staged images must be RGB, RGBA, or L without transparency (an alpha channel or a tRNS colour key with any
  transparent pixel is refused, never flattened). They are turned upright by their EXIF orientation, scaled with
  Lanczos to a 1024 px long side, and centre-cropped to multiples of 16; `scale` shows how far a small source was
  enlarged. A `cutOut` source is staged at its own size instead, since its mask must match it pixel for pixel.

## Staleness

| What changed | Noticed by | Effect |
|---|---|---|
| The server's own code | Size and modification time of every module it loaded, checked on every call | Every tool refuses: "reconnect with /mcp to load it" |
| Custom node code | Size and modification time of `customNodes\**\*.py`, against ComfyUI's start | The next ComfyUI call restarts it; `customNodesCurrent` in the status |
| Launch settings | The pinned version and the profile's `launchFlags`, against ComfyUI's start | The next ComfyUI call restarts it |
| Tooling | The manifest, read on every call, and the install and model states | ComfyUI calls refuse with the state and point to `syncTooling` |
| Machine profile | Its format, ComfyUI version, benchmarked models' hashes, and hardware fingerprint | ComfyUI calls refuse with the reasons and "run profileMachine" |

## Fallback

`runWorkflow` takes any API-format graph for a job no tool covers. A string input exactly `$imageN` names staged image
N, counted from 0. The graph needs a `SaveImage` or `SaveImageAdvanced` node, whose `filename_prefix` becomes
`mcp/<job>/<nodeID>`. Once ComfyUI runs, every class in the graph is looked up in `/object_info/<class>`: an unknown
class is refused by name, and so is any output node but `SaveImage`, `SaveImageAdvanced`, and `PreviewImage` (which
writes to ComfyUI's temp folder), since the others save into ComfyUI's output root or folders of their own, in the
install the owner uses by hand. Every file a run reports, under any media key, must lie in the job folder. Before
anything runs, the call is written as one JSON line (`workflow`, `images`) to `runWorkflow.log`, and
`getToolingStatus` counts those lines. When the fallback covers the same kind of job twice, that is the cue to propose
a tool.

## ComfyUI 0.38 behaviour

| Behaviour | Handling |
|---|---|
| No authentication | Bound to 127.0.0.1 only; requests ignore proxy settings |
| A port given as 0 is never announced | The server picks a free port |
| A custom node that fails to import is only logged | The readiness check requires every class the builders use |
| `--whitelist-custom-nodes` matches folder names | A same-named folder in the root's `custom_nodes` is refused |
| `node_errors` can come back on a 200; `error.details` is often empty | Refusals are read from `node_errors` |
| A cancelled pending job disappears (404) | Expected only after this call's own cancel; otherwise reported as vanished |
| A cached prompt replays its old outputs | Each call saves under its own job prefix, so `SaveImage` always runs |
| `subfolder` in job outputs uses backslashes | Paths are joined as Windows paths |
| Console lines carry ANSI colors and no times | Colors are stripped; `comfyuiProcess.log` adds times |
| The old `seamlessTiling` changed the cached model in place | v2 is scoped to each call |
| Out-of-memory VAE decoding falls back to tiles | v2 refuses tiled coding |
| The VAE encoder's `Downsample` zero-pads right and bottom by hand | v2 pads it circularly while encoding |
| A body cut short raises `ChunkedEncodingError`, not `ConnectionError` | Both are a lost connection |
| Seamless tiling works on convolutional models only | SDXL only |
| SDXL at 512 px is not coherent | The benchmark uses it for timing only; the seam test runs at 1024 px |
| Masks are inverted against alpha (`LoadImage` gives 1 - alpha) | The cutout graph saves BiRefNet's mask as an image and the server builds alpha from it |
| `RemoveBackground` squeezes its input to 1024x1024 and returns the mask at the input's size | A `cutOut` source is staged at its own size |
| `SaveImage` truncates to 8 bits instead of rounding | The cutout graph adds half a level to the mask first, so it rounds |
| BiRefNet's mask can stay just under 1 inside a subject (253-254 over a fifth of a crystal) | `alphaThreshold` for a fully opaque cutout |

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

Tier-1 tests need no GPU: real files, a real 7z built with System32's `tar.exe`, real child processes in a Job Object
(a fake portable whose interpreter is Python's own venv launcher and whose `main.py` is a stub serving recorded
ComfyUI 0.38 payloads, which completes queued prompts (at once, or after 3 s in progress for the lock and cancel
tests) by writing solid PNGs, for a seamless tiling graph striped textures that wrap where the graph tiles, or for a
background removal a mask of the loaded image's middle), synthetic textures (noise and waves that wrap exactly) for
the texture maths and tools, synthetic coins of known geometry for the rim detection and the finishing tools, synthetic
emissive and masked subjects for the cutouts (the max-channel round trip, the trim and fit, the bleed), and the real
registry. Network peers are replaced by local HTTP servers on 127.0.0.1, for
download retries and for ComfyUI's job API; the run and profiler tests also replace the ComfyUI child with a stand-in
(`tests\comfyDoubles.py`). The tests that start the stub ComfyUI fail at once while any ComfyUI runs, since the server
refuses to start one then, so close your own ComfyUI and run one tier-1 suite at a time.

```powershell
cd python
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Tier-2 tests run the real server on the real install and GPU: startup and stop, crash and recovery, the custom node
restart, cancelling, `runWorkflow` counting and image staging, `generateImages` (zImage variants, the same seed giving
identical pixels after `stopComfyUI`, and klein with a 95x94 reference staged by content), the seam trio (the tiled SDXL graph tiles, the same graph
without the nodes does not, and tiling again still does), the seamless encode (a VAE round trip of a wrapping texture
misses its edges no more than its interior, while the plain encoder misses them more), horizontal tiling at 1024x256
(seam across at most 1.5), `generateTextures` from text and from a start image (seams at most 1.5), the
tiled-decoding refusal, and `cutOut` with `backgroundRemoval` (BiRefNet's mask of a red disc on white within IoU 0.98 of the disc; measured
0.9996, and the cutout follows the mask pixel for pixel). They need `comfyuiRoot`, every pin installed, a machine profile, and no other ComfyUI running; their outputs
land in `<root>\ComfyUI\output\mcp`.

```powershell
cd python
$env:comfyuiRoot = "<ComfyUI portable folder>"
..\.venv\Scripts\python.exe -m unittest discover -s liveTests -p "test*.py"
```

`liveTests\recordFixtures.py` records the payloads tier 1 replays (`tests\payloads`,
`tests\fixtures\objectInformation038.json`) from the real ComfyUI; run it again after a ComfyUI pin changes.

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user comfyui --env comfyuiRoot=<ComfyUI portable folder> -- <this folder>\.venv\Scripts\python.exe -m comfyuiMcp
```

A missing `comfyuiRoot` or `LOCALAPPDATA` stops the server at start, naming the variable.

The logs are in `%LOCALAPPDATA%\comfyui\logs`, rotated daily and kept 90 days: `comfyui.log` records sync actions,
download URLs, retries, ComfyUI starts, stops, restarts and crashes, jobs with their labels, seeds, and prompt IDs,
per-prompt seconds, cancels, each cutout's subject box, scale, and black point, and every file written, never prompt
text; `comfyuiProcess.log` is ComfyUI's own output; `runWorkflow.log` holds one line per `runWorkflow` call, its graph
and images.
