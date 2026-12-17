# reelwright

A video editor made for Claude instead of for a person. An editing program is an interface, a timeline and a render
engine; Claude needs no interface, so this server is the other two as tools. The edit is data in the video
project's own folder, never a pile of trimmed clips:

- **Source clips are only read.** Nothing here cuts, trims or re-encodes a clip as an editing step.
- **The project is a folder**, usually a git repository. Its files are plain JSON, so git is the undo history and
  any session can pick the edit up. The server keeps no state; every tool takes the folder as `projectFolder`.
- **Claude sees stills, not motion.** The source library records what was measured about each clip and what Claude
  saw in it, and review tools turn any moment into a picture.
- **Nothing is trusted to stay the same.** A clip is identified by the SHA-256 of its file; a clip whose file has
  changed since it was logged is refused, and every frame ffmpeg returns is checked to be the frame asked for.

| Package | Role |
|---|---|
| `python/videoEdit` | Exact times (`exactTime.py`), ffmpeg and ffprobe (`mediaTools.py`), what is measured about a media file and its frame times (`sourceProbe.py`), the project's files (`projectFiles.py`), the source library (`sourceLibrary.py`), frame grabs and contact sheets (`sourceFrames.py`), beat tracking (`beatAnalysis.py`), the song map (`songMap.py`), and the server's daily log (`dailyLog.py`) |
| `python/reelwrightMcp` | The `reelwright` MCP server |

## Tools

| Tool | Does |
|---|---|
| `logSource` | Measures a media file into the source library: SHA-256 and size, container, and per stream the codec, frame size, pixel shape, rotation, frame rate and whether it is constant, frame count, start and duration |
| `annotateSource` | Records what Claude judged about a logged clip: a description, tags, and the usable ranges |
| `listSources` | The library, optionally only the clips whose name, description or tags contain a text |
| `grabSourceFrame` | One frame of a logged clip, by time or frame number, as a PNG in the review folder |
| `sourceContactSheet` | Frames spread evenly over a clip or a range of it, tiled into one labelled PNG |
| `mapSong` | Measures the project's song into the song map: its beats, the tempo they were tracked at, and where bars start, with the evidence for both |
| `setSongBars` | Records the beats in a bar and which beat starts one, as a listener judged it |
| `setSongSections` | Records the song's named sections |
| `setSongLyrics` | Records the song's lyric lines with their times |

## The project folder

| Path | Holds |
|---|---|
| `sources/<name>.json` | One logged clip: `file` (relative to the project when the clip is inside it, else its full path), `measured` (what ffprobe and ffmpeg measured), and `description`, `tags` and `usableRanges` (what Claude judged) |
| `song.json` | The song map: `file` and `measured` as for a clip, `tempo`, `beatsPerBar`, `firstDownbeat` (the number of the first beat that starts a bar; every `beatsPerBar`-th beat after it starts one too), `beats`, `sections` and `lyrics` |
| `review/` | Pictures made for review. They are derived, so the folder holds a `.gitignore` that keeps it out of git |

Every file is checked whole each time it is read: a field of the wrong type, an unknown field, a range outside its
clip or beats out of order stop the tool with the file and field named.

## Times

A time is text holding exact seconds: a decimal (`"12.5"`) or a fraction (`"1001/30000"`). Binary floats are never
used for times, and a number given where a time belongs is refused. A source's time 0 is its first frame, whatever
the container's own start time. A frame is on screen from its own time until the next frame's time, so the frame
"at" a time is the last one that starts at or before it. For a constant-rate clip frame n starts at n divided by
the frame rate; for a variable-rate clip each frame starts at its own timestamp.

## Frames

`grabSourceFrame` and `sourceContactSheet` read the timestamp of every frame from the file, seek to a point between
the wanted frame and the one before it, and have ffmpeg report the timestamp of each frame it returns; a frame other
than the one asked for stops the tool. Pictures are shown at display shape: non-square pixels are scaled out and a
rotated clip is turned. A contact sheet's tiles read left to right, then down; each is labelled with its frame number
and its time in seconds cut to the millisecond (`f120 5.000s`).

## The song map

`mapSong` decodes the song with ffmpeg and tracks beats with librosa on a 10 ms grid. A beat tracker follows one
pulse of the music; it cannot hear which pulse a listener would tap or which beat starts the bar, and it can lock
onto double, half or a cross-rhythm of the true beat. So `mapSong` returns its evidence beside the beats:
`tempoCandidates`, the strongest repeat periods of the song's onsets, and `barPhaseAccents`, the mean low-frequency
accent on the beats that would be downbeats for each possible bar start. It writes the strongest as `firstDownbeat`.
A listener settles both: `mapSong` again with `tempo` tracks at that tempo, and `setSongBars` records the bar.
Sections and lyric lines are entered, not detected.

## ffmpeg

The server runs `ffmpeg.exe` and `ffprobe.exe` from the folder the `ffmpegFolder` environment variable names, and
stops at startup, naming the variable, when it is missing or the programs are not there. Installed for the whole
machine with winget (the gyan.dev full build, from an elevated prompt):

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
```

Tests run real ffmpeg on sources they generate themselves: every frame of a generated clip carries its clip number
and frame number as colour bands, so a test reads back exactly which frame a picture shows.

```powershell
cd python
$env:ffmpegFolder = 'C:\Program Files\WinGet\Links'
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user reelwright --env "ffmpegFolder=C:\Program Files\WinGet\Links" -- <this folder>\.venv\Scripts\python.exe -m reelwrightMcp
```
