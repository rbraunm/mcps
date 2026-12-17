# reelwright

A video editor made for Claude instead of for a person. An editing program is an interface, a timeline and a render
engine; Claude needs no interface, so this server is the other two as tools. The edit is data in the video
project's own folder, never a pile of trimmed clips:

- **Source clips are only read.** Nothing here cuts, trims or re-encodes a clip as an editing step.
- **The project is a folder**, usually a git repository. Its files are plain JSON, so git is the undo history and
  any session can pick the edit up. The server keeps no state; every tool takes the folder as `projectFolder`.
- **A project holds no folder of any one machine.** It names each media file by a root and a path under it; each
  machine maps root names to its own folders, outside git.
- **Claude sees stills, not motion.** The source library records what was measured about each clip and what Claude
  saw in it, and review tools turn any moment into a picture.
- **Nothing is trusted to stay the same.** A clip is logged with the SHA-256 of its file; a clip whose file no longer
  matches its log entry is refused, and every frame ffmpeg returns is checked to be the frame asked for.

| Package | Role |
|---|---|
| `python/videoEdit` | Exact times (`exactTime.py`), ffmpeg and ffprobe (`mediaTools.py`), media roots (`mediaRoots.py`), what is measured about a media file and its frame times (`sourceProbe.py`), the project's files (`projectFiles.py`, `strictModel.py`), the source library (`sourceLibrary.py`), frame grabs, contact sheets, strips and comparisons (`sourceFrames.py`), per-frame fault analysis (`sourceAnalysis.py`), beat tracking (`beatAnalysis.py`), the song map (`songMap.py`), the song strip (`songPictures.py`), and the server's daily log (`dailyLog.py`) |
| `python/reelwrightMcp` | The `reelwright` MCP server |

## Tools

| Tool | Does |
|---|---|
| `listMediaRoots` | This machine's media roots: each name and its folder |
| `setMediaRoot` | Maps a root name to a folder on this machine |
| `logSource` | Measures a media file into the source library: SHA-256, size and modified time, container, and per stream the codec, frame size, bit depth, colour tags, pixel shape, rotation, field order, frame rate and whether it is constant, frame count, start and duration |
| `annotateSource` | Records what Claude judged about a logged clip: a description, tags, and the usable ranges |
| `listSources` | The library, optionally only the clips whose name, description or tags contain a text |
| `analyseSource` | Measures every frame of a clip and records its black runs, frozen runs, frame-difference spikes and shot changes |
| `grabSourceFrame` | One frame of a logged clip, by time or frame number, as a PNG in the review folder |
| `sourceContactSheet` | Frames spread evenly over a clip or a range of it, tiled into one labelled PNG |
| `sourceFrameStrip` | A frame with the frames before and after it, in one labelled row |
| `compareSourceFrames` | The same moment of several clips side by side, each labelled with its name, for comparing takes |
| `mapSong` | Measures the project's song into the song map: its beats, the tempo they were tracked at, and where bars run, with the evidence for both |
| `trackSongRange` | Tracks one stretch of the song again at its own tempo and bar length |
| `setSongBars` | Records where bars of which length run, as a listener judged it |
| `setSongSections` | Records the song's named sections |
| `setSongLyrics` | Records the song's lyric lines with their times |
| `songStrip` | The song's waveform over a stretch of time, with beats, bars, sections and time labels |

## The project folder

| Path | Holds |
|---|---|
| `sources/<name>.json` | One logged clip: `file` (root and path), `measured` (what ffprobe and ffmpeg measured), `analysis` (the findings of `analyseSource` with the limits used, or null), and `description`, `tags` and `usableRanges` (what Claude judged) |
| `song.json` | The song map: `file` and `measured` as for a clip, `tempos`, `beats`, `bars`, `sections` and `lyrics` |
| `review/` | Pictures made for review. They are derived, so the folder holds a `.gitignore` that keeps it out of git |

Every file is checked whole each time it is read: a field of the wrong type, an unknown field, a range outside its
clip or beats out of order stop the tool with the file and field named.

## Media roots

A media file is named as `{"root": "footage", "path": "day1/take3.mp4"}`. The root `project` is the project folder
itself. Every other root is a name that this machine maps to a folder in its roots file, a JSON object such as
`{"footage": "D:\\shoot"}` kept outside any repository; the `mediaRootsFile` environment variable names that file.
`logSource` and `mapSong` take a full path and store the reference: the project root when the file is inside the
project, else the deepest mapped root that holds it; a file under no root is refused. A reference to a root this
machine does not map stops the tool, naming the root and the roots file. The file is read at every use, so a root
added with `setMediaRoot` works at once. Another machine opens the same project by mapping the same names to its
own folders.

## A clip's identity

`logSource` hashes the file and records its SHA-256, size and modified time. Every later look at the clip (a grab,
a sheet, a strip, a comparison, an analysis, a song strip) checks the size and modified time against the entry and
stops with both when they differ; logging the clip again with `replace` is the fix. The content is not read again
for these, so a file changed without changing its size or modified time is not noticed by them. The full hash is
for a final render, once per source per render.

Interlaced video, video of more than 8 bits, high dynamic range video and files with more than one video or audio
stream are refused at logging, each with what was found (the field order, the bit depth and pixel format, the
transfer curve, the streams). Colour tags (matrix, range, primaries, transfer) are recorded as the file carries
them, `unknown` where it carries none.

## Times

A time is text holding exact seconds: a decimal (`"12.5"`) or a fraction (`"1001/30000"`). Binary floats are never
used for times, and a number given where a time belongs is refused. A source's time 0 is its first frame, whatever
the container's own start time. A frame is on screen from its own time until the next frame's time, so the frame
"at" a time is the last one that starts at or before it. For a constant-rate clip frame n starts at n divided by
the frame rate; for a variable-rate clip each frame starts at its own timestamp.

## Review pictures

Every picture tool reads the timestamp of each frame from the file, opens each clip once, decodes it from the
earliest wanted frame to the latest, and hands each wanted frame, found by its timestamp, to its own tile. ffmpeg
reports the timestamp of every frame it puts in a tile; a frame other than the one asked for stops the tool.
Pictures are shown at display shape: non-square pixels are scaled out and a rotated clip is turned. Tiles read left
to right, then down; each is labelled with its frame number and its time in seconds cut to the millisecond
(`f120 5.000s`), and in a comparison with its clip's name above that.

A contact sheet decodes the whole stretch between its first and last tile, so a sheet over a long clip takes as
long as decoding that stretch.

## Clip analysis

`analyseSource` decodes a clip once and lets ffmpeg's own detectors measure every frame:

| Measurement | ffmpeg filter | Means |
|---|---|---|
| black share | `blackframe` | the share of pixels, in percent, whose brightness is below `blackLevel` (video black is 16) |
| difference | `scdet` | the mean absolute difference in brightness from the frame before, in percent of full scale (of every channel for RGB pictures) |
| scene score | `scdet` | the smaller of that difference and its change since the frame before |
| difference across | `scdet` on every second frame | the difference between the frames either side of a frame |

The findings follow from those numbers and the limits given, which are recorded with them:

- **blackRuns**: runs of frames whose black share is at least `blackShare` (98).
- **frozenRuns**: runs of at least `minimumFrozenFrames` (3) frames showing one picture, each differing from the one
  before by `frozenDifference` (0.1, ffmpeg's own freeze tolerance) or less. A black run is also a frozen run.
- **shotChanges**: frames whose scene score is at least `shotChangeScore` (10, ffmpeg's default) and after which
  the picture stays changed. The first and last frame of a black run are shot changes too.
- **spikes**: other frames whose difference is at least `spikeFloor` (2) and `spikeRatio` (4) times `surrounding`,
  the difference that nine in ten of the twelve frames either side stay at or under. (Not their median: animation
  that moves on every second or third frame has most frames near zero, and a median would call every move a spike.) `returns` is true when the frames either side are closer to each
  other than the spike is to the frame before it: one odd frame, reported once. Flicker and the jumps of generated
  clips show here; so does any sudden real movement, so a spike is a place to look with `sourceFrameStrip`, not a
  verdict.

## The song map

`mapSong` decodes the song with ffmpeg and tracks beats with librosa on a 10 ms grid. A beat tracker follows one
pulse of the music; it cannot hear which pulse a listener would tap or which beat starts the bar, and it can lock
onto double, half or a cross-rhythm of the true beat. So `mapSong` returns its evidence beside the beats:
`tempoCandidates`, the strongest repeat periods of the song's onsets, and `barPhaseAccents`, the mean low-frequency
accent on the beats that would be downbeats for each possible bar start. A listener settles both.

Tempo and bar length may change along a song, so both are lists of stretches:

- `tempos`: each `{"start", "beatsPerMinute"}` is the tempo the beats from that time on were tracked at.
  `trackSongRange` tracks one stretch again at its own tempo and leaves the beats outside it untouched.
- `bars`: each `{"start", "beatsPerBar"}` says that from the beat at that time bars have that many beats, until the
  next entry. Beats before the first entry belong to no bar. `setSongBars` replaces the list; a bar of another
  length is one more entry at its first beat and another where the usual length resumes.

A song with one tempo and one bar length has one entry in each. The tracker can drop or misplace the beat next to
either end of a stretch it tracks; `songStrip` shows the result against the waveform. Sections and lyric lines are
entered, not detected.

`songStrip` draws the waveform of a stretch in one or more rows of equal time: section names over time labels in
seconds, the waveform, and under it a grey tick at every beat and a taller white tick at every beat that starts a
bar, with a yellow line through the row where a section starts. The samples drawn in each row are checked to be the
stretch asked for.

## Settings

Both are required environment variables on the registration line; the server stops at startup, naming the
variable, when one is missing or wrong.

| Variable | Names |
|---|---|
| `ffmpegFolder` | the folder holding `ffmpeg.exe` and `ffprobe.exe` |
| `mediaRootsFile` | this machine's roots file, by its full path; it must exist and hold a JSON object (`{}` for no roots yet) |

The roots are several values, and more are added while the server runs, so the variable names the file that holds
them instead of holding them itself.

ffmpeg is installed for the whole machine with winget (the gyan.dev full build, from an elevated prompt):

```powershell
winget install --id Gyan.FFmpeg --exact --version 9.1 --source winget --scope machine
```

which puts both programs in `C:\Program Files\WinGet\Links`. Labels on review pictures are drawn with Consolas
(`%WINDIR%\Fonts\consola.ttf`), which Windows ships. The log is one file per day in `%LOCALAPPDATA%\reelwright\logs`,
kept 90 days.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\reelwright" | Out-Null
if (-not (Test-Path "$env:LOCALAPPDATA\reelwright\mediaRoots.json")) { Set-Content -Encoding ascii "$env:LOCALAPPDATA\reelwright\mediaRoots.json" '{}' }
```

Tests run real ffmpeg on sources they generate themselves: every frame of a generated clip carries its clip number
and frame number as colour bands, so a test reads back exactly which frame a picture shows, and the clip for the
analysis has its faults planted on known frames. They write only into temporary folders.

```powershell
cd python
$env:ffmpegFolder = 'C:\Program Files\WinGet\Links'
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user reelwright --env "ffmpegFolder=C:\Program Files\WinGet\Links" --env "mediaRootsFile=$env:LOCALAPPDATA\reelwright\mediaRoots.json" -- <this folder>\.venv\Scripts\python.exe -m reelwrightMcp
```
