# reelwright

A video editor made for Claude instead of for a person. An editing program is an interface, a timeline and a render
engine; Claude needs no interface, so this server is the other two as tools. The edit is data in the video
project's own folder, never a pile of trimmed clips:

- **Source clips are only read.** Nothing here cuts, trims or re-encodes a clip as an editing step.
- **The project is a folder**, usually a git repository. Its files are plain JSON, so git is the undo history and
  any session can pick the edit up. The server keeps no state; every tool takes the folder as `projectFolder`.
- **A project holds nothing of any one machine.** It names each media file by a root and a path under it, and knows
  a file by its content; each machine maps root names to its own folders and remembers which of its files it has
  already read, outside git.
- **Claude sees stills, not motion.** The source library records what was measured about each clip and what Claude
  saw in it, and review tools turn any moment into a picture.
- **Nothing is trusted to stay the same.** A clip is logged with the SHA-256 of its file; a file that holds other
  content than its log entry is refused, every frame ffmpeg returns is checked to be the frame asked for, and
  anything ffmpeg reports as an error stops the tool.

| Package | Role |
|---|---|
| `python/videoEdit` | Exact times (`exactTime.py`), ffmpeg and ffprobe (`mediaTools.py`), this machine's media cache (`mediaCache.py`), media roots (`mediaRoots.py`), what is measured about a media file and its frame times (`sourceProbe.py`), the rule for what a stream's colour means (`sourceColour.py`), the project's files, their locks and its marker (`projectFiles.py`, `strictModel.py`), the source library (`sourceLibrary.py`), frame grabs, contact sheets, strips and comparisons (`sourceFrames.py`), per-frame fault analysis (`sourceAnalysis.py`), beat tracking (`beatAnalysis.py`), the song map (`songMap.py`), the song strip (`songPictures.py`), and the server's daily log (`dailyLog.py`) |
| `python/reelwrightMcp` | The `reelwright` MCP server |

## Tools

| Tool | Does |
|---|---|
| `createProject` | Makes a folder a project by writing its marker file |
| `listMediaRoots` | This machine's media roots: each name and its folder |
| `setMediaRoot` | Maps a root name to a folder on this machine |
| `logSource` | Measures a media file into the source library: SHA-256 and size, container, and per stream its number in the file, the codec, frame size, bit depth, colour tags, pixel shape, rotation, field order, frame rate and whether it is constant, frame count, start and duration |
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
| `reelwright.json` | The marker that makes the folder a project: `{"format": 1}` |
| `sources/<name>.json` | One logged clip: `file` (root and path), `measured` (what ffprobe and ffmpeg measured), `analysis` (the findings of `analyseSource` with the limits used, or null), `sync`, and `description`, `tags` and `usableRanges` (what Claude judged) |
| `song.json` | The song map: `file` and `measured` as for a clip, `tempos`, `beats`, `bars`, `sections` and `lyrics` |
| `review/` | Pictures made for review |
| `locks/` | The lock file of each project file that has been changed |

`review/` and `locks/` are derived, so each holds a `.gitignore` that keeps it out of git.

A folder is a project only once `createProject` has written its marker; every other tool refuses a folder without
it, so a mistyped path stops the tool instead of starting an empty second project. `createProject` takes an existing
folder, or makes the folder when the one that holds it exists.

Every file is checked whole each time it is read: a field of the wrong type, an unknown field, a range outside its
clip or beats out of order stop the tool with the file and field named. A file in an older shape is refused the
same way.

Names (of sources, media roots, timelines, tracks and takes) are letters, digits, dots, hyphens and underscores,
starting with a letter or digit. A name may not end with a dot or be a device name of Windows such as `NUL`: Windows
would fold `take1.` into `take1` and open a device for `NUL.json`.

### Changing a project's files

Claude Code runs the tool calls of one message side by side, and two sessions may work in one project, so every
change to a project file is one read, change and write under that file's lock. The lock is a byte of
`locks/<the file's path>.lock` locked through Windows, which holds across server processes and ends with the process
that holds it; inside one server a lock per file keeps its threads in line without polling. A call waits up to 60
seconds for a lock and then fails, saying so. The roots file is changed the same way, under a lock file beside it.

A write is a new file of a name no other write has, moved over the old one, so a reader sees the old content or the
new and never part of either. Windows refuses the move while another program holds the file open, and refuses to
open a file at the moment it is replaced; both are tried again for up to 10 seconds. No partial file is left
behind. Pictures and renders are made the same way, under a name of their own that becomes the real one only when
the result is proven.

Measuring is done outside the lock: `logSource`, `analyseSource`, `mapSong` and `trackSongRange` measure first and
then read, decide and write under the lock. What a measurement was made from is checked there: findings of a clip
that was logged again from other content in the meantime are not written, and a stretch of beats is put into the
song map as it stands at that moment, so sections recorded while it was tracked stay.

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

A project file says what a clip's content is: its SHA-256 and its size, which are the same on every machine. Where
the file lies and when it was last written are facts of one machine and stay out of git, in that machine's media
cache (`%LOCALAPPDATA%\reelwright\mediaCache.sqlite3`): for each file path, the size and modified time it had when
this machine last read it whole, and the hash it then had; and for each content, its frame times.

Every look at a clip (a grab, a sheet, a strip, a comparison, an analysis, a song strip, a render) first asks the
cache. A file with the size and modified time the cache holds is not read again, so a look costs one `stat`. Any
other file is hashed: a copy, a move, a restore from backup or a touch of the same content passes and is
remembered, and a file with other content stops the tool with both hashes; logging the clip again with `replace` is
the fix for a clip, and putting the mapped file back for the song. Nothing Claude or a listener judged is ever lost
to a changed modified time. Frame times are likewise measured once per machine and then read from the cache; they
must be the frames the entry was logged with, or the tool stops.

A file changed without changing its size or modified time is not noticed by these looks. The final render reads
every source it uses whole and hashes it, once per source per render, whatever the cache says.

The cache can be deleted at any time; every row is measured again when it is next needed. Several servers share it.

## What a clip may be

The frames of a clip are the frames a decode puts out, with the timestamps it gives them, not the packets of the
file. `logSource` decodes the whole clip once for this, so logging takes as long as decoding, unless this machine
has measured the same content before. This is what makes these right:

- An MP4 trimmed without re-encoding carries packets before its first shown frame and an edit list that cuts them
  away; its frames are the ones shown, and its time 0 is the first of them.
- AVI packets carry no presentation time; the decode gives each frame one.

Keyframes are read from the packets and used only to seek.

A file with more than one video or audio stream is refused with its streams listed until `videoStream` or
`audioStream` names the one the source uses, by its number in the file; a stream is never picked for the caller. The
numbers are recorded, and every later read of the clip names its stream.

Refused at logging, each with what was found: interlaced video (the field order), video of more than 8 bits (the bit
depth and pixel format), high dynamic range video (the transfer curve), a rotation that is not a quarter turn, a
colour matrix nothing here converts, frames whose timestamps do not rise, and a file that changes while it is being
measured.

**Anything ffmpeg or ffprobe reports at error level is a failure of the tool, with their words as the reason**, even
when the program exits 0, as ffmpeg does after decoding a damaged file. So a damaged clip is not logged, and neither
is a transport stream that starts between two keyframes: its first packets cannot be decoded, and ffmpeg says so.
Cutting such a stream at its first keyframe makes it loggable. A seek ffmpeg could not make, which it reports only as
a warning before reading on from somewhere else, is a failure too.

A run of ffmpeg or ffprobe is stopped when it stands still: when for 120 seconds it has read nothing, written
nothing and used no processor time, as when the share a file is on stops answering. Work of any length goes on.

## Times

A time is text holding exact seconds: a decimal (`"12.5"`) or a fraction (`"1001/30000"`). Binary floats are never
used for times, and a number given where a time belongs is refused. A source's time 0 is its first frame, whatever
the container's own start time. A frame is on screen from its own time until the next frame's time, so the frame
"at" a time is the last one that starts at or before it. For a constant-rate clip frame n starts at n divided by
the frame rate; for a variable-rate clip each frame starts at its own timestamp. A song's time 0 is the first
sample of its sound, whatever the sound's start time in its file.

Every range has an exclusive end: it runs from its start up to, not including, its end. That holds for usable
ranges, sections, lyric lines, and the runs `analyseSource` returns, whose `end` is the time the run's last frame
leaves the screen. A usable range that starts at a black run's `end` starts on the first frame after the run.

## Review pictures

Every picture tool takes the timestamp of each frame from the clip's frame times, opens each clip once, decodes it
from the earliest wanted frame to the latest, and hands each wanted frame, found by its timestamp, to its own tile.
ffmpeg reports the timestamp of every frame it puts in a tile; a frame other than the one asked for stops the tool.
Pictures are shown at display shape: non-square pixels are scaled out and a rotated clip is turned. Tiles read left
to right, then down; each is labelled with its frame number and its time in seconds cut to the millisecond
(`f120 5.000s`), and in a comparison with its clip's name above that.

To reach a frame, ffmpeg seeks to a keyframe known from the clip's frame times: the keyframe before the one the
frame is decoded from, because a demuxer lands near the time asked for and landing late would lose the frame. A
frame within a second of the clip's start, or within its first two keyframes, is decoded from the start. This holds
for every container: MP4, MOV, Matroska, WebM, FLV, MPEG transport streams and AVI.

A contact sheet decodes the whole stretch between its first and last tile, so a sheet over a long clip takes as
long as decoding that stretch.

## Colour

What a stream's pixels mean is decided in one place (`sourceColour.py`) and told to ffmpeg wherever pixels are
converted: review pictures, the renderer and the analysis. ffmpeg is never left to assume.

- A stream's own matrix and range tags are believed.
- Untagged RGB pixels (a PNG, a still) are RGB at full range.
- Untagged YUV pixels are limited range, with a matrix decided by frame size as players decide it: **BT.709 for a
  frame at least 1280 wide or more than 576 high, BT.601 for a smaller one.**

The assumption can be wrong for a file that carries no tag: a small clip made with BT.709 and not tagged shows green
as (45, 216, 68) where the source had (32, 192, 64). The tags a clip carries are in its library entry, `unknown`
where it carries none.

A render is limited range in the matrix of its own frame size by the same rule, every source is converted to that,
and the file is tagged with it. Primaries and transfer curves are recorded as the file carries them and are not
converted.

## Clip analysis

`analyseSource` decodes a clip once and lets ffmpeg's own detectors measure every frame. Brightness is measured at
limited range in the clip's own matrix, whatever the clip is stored in, so video black is 16 for every clip.

| Measurement | ffmpeg filter | Means |
|---|---|---|
| black share | `blackframe` | the share of pixels, in percent, whose brightness is below `blackLevel` (video black is 16) |
| difference | `scdet` | the mean absolute difference in brightness from the frame before, in percent of full scale |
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

A run is stored by its first and last frame. A source of one frame is refused: there is nothing to compare.

## The song map

`mapSong` decodes the song with ffmpeg and tracks beats with librosa on a 10 ms grid. Of a file with a picture only
the sound is measured, and of a file with several sounds the one `audioStream` names. The sound is brought to 48 kHz
and its samples numbered from the first before anything is cut from it, so a time means the same place in the song
whatever the file's sample rate and whatever the sound's start time in the file.

A beat tracker follows one pulse of the music; it cannot hear which pulse a listener would tap or which beat starts
the bar, and it can lock onto double, half or a cross-rhythm of the true beat. So `mapSong` returns its evidence
beside the beats: `tempoCandidates`, the strongest repeat periods of the song's onsets, and `barPhaseAccents`, the
mean low-frequency accent on the beats that would be downbeats for each possible bar start. A listener settles
both.

Tempo and bar length may change along a song, so both are lists of stretches:

- `tempos`: each `{"start", "beatsPerMinute"}` is the tempo the beats from that time on were tracked at.
  `trackSongRange` tracks one stretch again at its own tempo and leaves the beats outside it untouched.
- `bars`: each `{"start", "beatsPerBar"}` says that from the beat at that time bars have that many beats, until the
  next entry. Beats before the first entry belong to no bar. `setSongBars` replaces the list; a bar of another
  length is one more entry at its first beat and another where the usual length resumes.

A song with one tempo and one bar length has one entry in each. Sections and lyric lines are entered, not detected.

A tracker given a stretch alone loses or misplaces the beat next to its ends: it has no run-in there, and it trims
weak beats off the ends of what it is given. So a stretch is tracked inside a window three seconds wider at each
end, holding the song's own sound there and silence beyond the song's start and end, and the beats inside the
stretch are kept. Measured on click tracks, that places the first and last beat of a stretch exactly: with the same
tempo either side, with another tempo starting or ending at the stretch's edge, and at the song's own first and
last beats. A tempo left out is estimated from the stretch alone.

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

which puts both programs in `C:\Program Files\WinGet\Links`. The server refuses another ffmpeg version until its
tests have passed on it. Labels on review pictures are drawn with Consolas (`%WINDIR%\Fonts\consola.ttf`), which
Windows ships.

The server's own folder on a machine is `%LOCALAPPDATA%\reelwright`: the log, one file per day in `logs`, kept 90
days, and the media cache, `mediaCache.sqlite3`.

## Setup

With Python 3.14, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\reelwright" | Out-Null
if (-not (Test-Path "$env:LOCALAPPDATA\reelwright\mediaRoots.json")) { Set-Content -Encoding ascii "$env:LOCALAPPDATA\reelwright\mediaRoots.json" '{}' }
```

Tests run real ffmpeg on sources they generate themselves: every frame of a generated clip carries its clip number
and frame number as colour bands, so a test reads back exactly which frame a picture shows; the clip for the
analysis has its faults planted on known frames; and the colour clips are one known colour turned into YUV with a
known matrix. They write only into temporary folders, with a media cache of their own.

```powershell
cd python
$env:ffmpegFolder = 'C:\Program Files\WinGet\Links'
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user reelwright --env "ffmpegFolder=C:\Program Files\WinGet\Links" --env "mediaRootsFile=$env:LOCALAPPDATA\reelwright\mediaRoots.json" -- <this folder>\.venv\Scripts\python.exe -m reelwrightMcp
```
