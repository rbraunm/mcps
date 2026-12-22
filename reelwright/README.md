# reelwright

A video editor made for Claude instead of for a person. An editing program is an interface, a timeline and a render
engine; Claude needs no interface, so this server is the other two as tools. The edit is data in the video
project's own folder, never a pile of trimmed clips:

- **Source clips are only read.** Nothing here cuts, trims or re-encodes a clip as an editing step.
- **The cut is a timeline.** Shots on tracks, each naming a source and the exact place in it, on the song's time.
  A compiler turns the timeline into ffmpeg commands; every render and every picture of the cut is made from the
  original clips again, and only what an edit touched is made anew.
- **The project is a folder**, usually a git repository. Its files are plain JSON, so git is the undo history and
  any session can pick the edit up. The server keeps no state; every tool takes the folder as `projectFolder`.
- **A project holds nothing of any one machine.** It names each media file by a root and a path under it, and knows
  a file by its content; each machine maps root names to its own folders and remembers which of its files it has
  already read, outside git.
- **Claude sees stills, not motion.** The source library records what was measured about each clip and what Claude
  saw in it, and review tools turn any moment into a picture.
- **Nothing is trusted to stay the same.** A clip is logged with the SHA-256 of its file; a file that holds other
  content than its log entry is refused, every frame ffmpeg returns is checked to be the frame asked for, and
  anything ffmpeg reports as an error stops the tool. Every frame of every render is checked to be the source
  frame the timeline names.

| Package | Role |
|---|---|
| `python/videoEdit` | Exact times (`exactTime.py`), ffmpeg and ffprobe (`mediaTools.py`), this machine's media cache (`mediaCache.py`), media roots (`mediaRoots.py`), what is measured about a media file and its frame times (`sourceProbe.py`), the rule for what a stream's colour means (`sourceColour.py`), the project's files, their locks and its marker (`projectFiles.py`, `strictModel.py`), the source library (`sourceLibrary.py`), frame grabs, contact sheets, strips and comparisons (`sourceFrames.py`), per-frame fault analysis (`sourceAnalysis.py`), beat tracking (`beatAnalysis.py`), the song map (`songMap.py`), the song strip (`songPictures.py`), where a clip sits against the song (`sourceSync.py`), the timeline (`timelineModel.py`), the editing operations (`timelineEdits.py`), one tool call's view of a project and the edit of a timeline file (`projectContext.py`), the measured checks (`timelineChecks.py`), the compiler and renderer (`cutRender.py`), renders and pictures of the cut (`cutReview.py`), and the server's daily log (`dailyLog.py`) |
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
| `measureSourceSync` | Measures from a clip's own sound where it sits against the song, to the sample, and records the offset |
| `createTimeline` | Creates an empty timeline with its frame rate, frame size and the frame the song starts on |
| `copyTimeline` | Writes a timeline again under another name, for trying another cut beside it |
| `listTimelines` | The project's timelines with their settings, tracks, shot counts and lengths |
| `addTrack`, `removeTrack` | Adds an empty track above the others; removes an empty one |
| `setSongStart` | Sets the timeline frame on which the song's first sample plays |
| `placeShot` | Puts a new shot on a track: on free frames, over what is there, or inserted with everything after it moved |
| `trimShot` | Moves one edge of a shot: alone, rippling what follows, or rolling the cut against its neighbour |
| `slipShot` | Shows another stretch of the source in the same frames |
| `slideShot` | Moves a shot between its neighbours, which give and take the frames |
| `moveShot` | Moves a shot to another first frame or another track |
| `splitShot` | Cuts a shot in two at a frame; the later half is a new shot |
| `removeShot` | Removes a shot, leaving its frames empty or closing the gap |
| `shiftShotsAfter` | Moves every shot from a frame on, on one track or on all |
| `setShotSpeed` | Plays a shot's source faster or slower in the same frames, by a speed or by the source time to end on |
| `addTake`, `setActiveTake`, `markTake`, `removeTake` | A shot's alternates: add one, choose which shows, record a verdict, take one off |
| `listShots` | The timeline as it stands, or the shots starting in a stretch of it, with what each shot's active take shows |
| `checkTimeline` | Measures the cut or a stretch of it: gaps, hidden shots, source and media problems, flagged frames, cuts against beats and bars, reuse, shot lengths, conform |
| `grabCutFrame` | One frame of the cut, by time or frame number, as a PNG |
| `cutFrameStrip` | A frame of the cut with the frames before and after it, in one labelled row |
| `cutPointStrip` | The cut at one shot's first frame: the frames either side of it in a row |
| `cutPointSheet` | Every cut of a stretch as a row of frames, the cuts running down the middle |
| `cutContactSheet` | One tile per shot of a stretch, labelled with its shot number |
| `previewCut` | A small draft of the cut with the song, the shot number and timecode burned into every frame |
| `renderCut` | The cut at the timeline's size and final quality, with the song |

## The project folder

| Path | Holds |
|---|---|
| `reelwright.json` | The marker that makes the folder a project: `{"format": 1}` |
| `sources/<name>.json` | One logged clip: `file` (root and path), `measured` (what ffprobe and ffmpeg measured), `analysis` (the findings of `analyseSource` with the limits used, or null), `sync`, and `description`, `tags` and `usableRanges` (what Claude judged) |
| `song.json` | The song map: `file` and `measured` as for a clip, `tempos`, `beats`, `bars`, `sections` and `lyrics` |
| `timelines/<name>.json` | One cut: its frame rate, frame size, `songStart`, `nextShot` and its tracks of shots |
| `review/` | Pictures made for review |
| `renders/` | Rendered cuts: `<timeline>.mp4`, `<timeline>.preview.mp4`, and `.<first>-<last>` before `.mp4` for a stretch |
| `cache/` | What renders and pictures are joined from: the rendered pieces in `pieces/`, the encoded sound in `sound/` |
| `locks/` | The lock file of each project file that has been changed |

`review/`, `renders/`, `cache/` and `locks/` are derived, so each holds a `.gitignore` that keeps it out of git; all
but `locks/` can be deleted at any time.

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
(`f120 5.000s`), and in a comparison with its clip's name above that. A picture holds up to 100 tiles.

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

## The timeline

A cut is `timelines/<name>.json`, `main` unless a tool names another:

```json
{
  "frameRate": "24", "width": 1920, "height": 1080, "songStart": -744, "nextShot": 8,
  "tracks": [{"name": "V1", "entries": [
    {"shot": 3, "start": 122, "length": 60, "speed": "1.6",
      "takes": [{"name": "a", "source": "sc", "synced": false, "sourceIn": "7/240", "rejected": false, "note": ""}],
      "active": "a"}
  ]}]
}
```

- **Frames.** Every count of frames is in frames of the timeline's own rate. Frame 0 is the first, and frame f is on
  screen from f / frameRate seconds. The rate is exact, such as `30000/1001`, from 1 to 240; width and height are
  even, from 64 to 8192, and the frame is no larger than H.264 has a level for (8192 by 4320 fits, either way up).
- **Shots.** A shot is a slot of whole frames on a track (`start`, `length`) filled from its active take. Shots are
  numbered once, from `nextShot`, and keep their number for life, through every move, trim and swap of takes; the
  later half of a split is a new shot. A track's shots are in order and do not overlap.
- **Tracks.** Tracks are listed from the bottom. Where shots of several tracks cover a frame, the shot on the later
  track shows, whole. Frames no shot covers are black in a render, and `checkTimeline` lists them as gaps.
- **The song.** `songStart` is the timeline frame on which the song's first sample plays, negative when the cut
  starts inside the song. The cut's sound is the song from there.
- **The frame rule.** Frame k of a shot shows the source frame on screen at `sourceIn + k * speed / frameRate`.
  `speed` is source seconds per timeline second, constant and above 0. The rule is the same for a source of any
  frame rate and of a varying one, so it is also how a clip of another rate is conformed: a 24 a second clip on a
  30 a second timeline shows every fourth frame twice. `sourceIn` is an exact time, not a frame number: at a speed
  other than 1 it decides which source frames the shot's frames land on.
- **Size.** A source of another size or shape is scaled to fit inside the frame, keeping its shape, centred on
  black. A rotated clip and a clip of non-square pixels are shown at display shape.

### Takes

A shot holds one or more takes: alternates for the same slot. Each take names a logged video source and its own
place in it; the slot and the speed belong to the shot. So every take fills the same frames, and making another
take active moves nothing on the timeline. A take's out-point is not stored: it follows from its in-point, the
slot's length and the speed. An edit that moves a shot's first frame while its picture stays put (a trim or roll of
its head, a split) moves every take's `sourceIn` by the same source time, so each alternate goes on showing the same
picture on the same frame. `markTake` records a verdict on a take, rejected or not, with a note; a rejected take
stays on the shot and cannot be the active one.

A take has its place in one of two ways:

- `sourceIn`: the source time shown on the shot's first frame.
- `synced`: the take follows the song. Frame f shows the source at `(f - songStart) / frameRate - songOffset`, where
  `songOffset` is what `measureSourceSync` recorded in the source's library entry: the song time at which the clip's
  first frame plays. Moving the shot, or `songStart`, moves the take's place with it. A shot with a synced take
  plays at speed 1, and a synced take cannot slip.

### Where a clip sits against the song

`measureSourceSync` slides the clip's own sound along the song's and takes the place where the two are most alike.
How alike they are at a place is the product of the clip's sound and the stretch of song under it, each brought to
the same loudness: 1 for the same sound at any level, 0 for unrelated sound. Every place is tried at 8 kHz, and the
best is settled to the sample at 48 kHz. A place counts only where the two lie on each other for at least half of
the shorter and both have sound there. The clip may start before the song or run past its end.

The entry gets `sync`: the song's SHA-256, `songOffset` (the place of the sound's first sample, less the time by
which the clip's sound starts after its first frame), `strength` (how alike at that place) and `runnerUp` (how alike
at the best other place, at least 50 ms away). Two results are refused, with both places and numbers, and nothing is
recorded: a strength under `minimumStrength` (0.2), which is not the song, and a strength that leads the runner-up by
less than `minimumLead` (0.05), which is a stretch the song repeats. A synced take whose offset was measured against
another song than the project now has is refused at every use.

## Editing

Each editing tool is one read, change and write of the timeline file under its lock. The changed timeline is
checked whole before it is written, and **every take of every shot the edit touched, active or not, must have a
source frame for each of the shot's frames**: the source must be logged, be video, and hold the range the frame rule
asks of it. An edit that fails any of this is refused with the reason, and the file stays byte for byte as it was.
Stills and sound-only sources are not placed on a timeline.

An edit returns what it changed by shot number: `added` and `removed` shots as they are or were, and `changed` shots
with the value before and after of only the fields that differ, plus `tracks` and `songStart` when the edit changed
them. `placeShot` also returns the new shot's number as `shot`, and `splitShot` the later half's as `newShot`.

| Tool | Operation |
|---|---|
| `placeShot` | `place`: the frames must be free. `overwrite`: what is there gives way: covered shots go, shots across an edge are trimmed, a shot across the whole range is split around it. `insert`: everything from the start frame on moves later by the shot's length, a shot across that frame being split there. The first frame is given as `start` or as `atSongTime`, the frame that starts nearest a time of the song. The speed is given as `speed`, or as `sourceOut`, the source time the shot stops short of, which sets the speed that fits `sourceIn` to `sourceOut` into the shot's frames |
| `trimShot` | Moves the `start` or `end` of a shot by frames. `trim`: nothing else moves, so lengthening needs free frames. `ripple`: the shot changes length and everything after it moves to match; its own first frame stays. `roll`: the shot touching that edge gives or takes the frames, so only the cut moves. Every frame the shot keeps shows what it showed |
| `slipShot` | Moves a take's `sourceIn` by a source time: another stretch of the source in the same frames |
| `slideShot` | Moves a shot by frames without changing what it shows; a shot touching it gives or takes the frames at that edge, and a gap gives them where there is one |
| `moveShot` | Puts a shot on another first frame and, when given, another track; the frames must be free |
| `splitShot` | Cuts a shot at a frame inside it; both halves show what they showed |
| `removeShot` | Removes a shot; with `closeGap` later shots move earlier by its length |
| `shiftShotsAfter` | Moves every shot that starts at or after a frame |
| `setShotSpeed` | Sets a shot's speed, or fits the active take from its `sourceIn` to a `sourceOut`; each take's first picture stays |
| `addTake`, `setActiveTake`, `markTake`, `removeTake` | Alternates. The active take cannot be removed or rejected |
| `setSongStart` | Moves the song against the timeline; shots stay on their frames and synced takes show another stretch |

`ripple` on `placeShot`, `trimShot` and `removeShot` is `track` (the shot's own track moves) or `all` (every track
moves). The new shot of `placeShot` takes the next number before any shot the edit splits off.

## Checking the cut

`checkTimeline` measures the cut against the library and the song map and returns facts, each with its numbers. It
judges nothing. It checks the whole cut, or the stretch from `firstFrame` to `lastFrame`: the shots that have frames
there, and the cuts and gaps inside it.

| Finding | Is |
|---|---|
| `gaps` | Runs of frames no shot covers |
| `hidden` | Shots, or parts of them, under a shot of a later track: the frames, and the shot on top |
| `sourceProblems` | Takes, active or not, that cannot fill their shot: the source is not logged, is not video, or lacks frames for part of the shot; a synced take without a measured offset of this song |
| `mediaProblems` | Sources whose file is missing on this machine or holds other content than was logged |
| `flaggedFrames` | What `analyseSource` marked (black, frozen, spike, shotChange) among the source frames an active take shows, with those `sourceFrames` and the `cutFrames` of the timeline that show them. A black or frozen run, or a single odd frame, that the shot's speed steps over is left out; a change of picture is seen on the first frame after it |
| `sourcesNotAnalysed` | Used sources with no analysis, of which nothing can be flagged |
| `outsideUsableRanges` | Shots showing source time outside every usable range annotated on their clip |
| `cuts` | Every change of what shows, with its time in the song and its distance from the nearest beat and the nearest bar start of the song map, in seconds and in frames, positive when the cut comes after; `isNearestFrame` is true when no frame starts nearer. Of two equally near beats the earlier is named |
| `reuse` | Sources shown by more than one shot of the whole cut, and the pairs of shots that show the same frames |
| `shotLengths` | The shortest and the longest length with their shots, and the median |
| `conform` | Per used source, how it differs from the timeline: frame rate, a varying rate, picture size, shape, pixel shape, rotation |

Beats and bars are whatever the song map holds.

A long cut is read a stretch at a time, so that no result outgrows what a tool call can hand back. `checkTimeline`
checks at most 60 cuts at once: its `lastFrame` is then the frame before the next cut, `cutsFollowing` counts the
cuts left, and `nextFirstFrame` is the `firstFrame` that goes on. `listShots` lists at most 60 shots, those that
start between `firstFrame` and `lastFrame` in order of their first frame, each with what its active take shows (the
source time on its first frame and its first and last source frame), and continues the same way.

## Rendering

A stretch of the cut is rendered as **pieces**: each piece is the frames over which one shot, or nothing, is what
shows, made by one ffmpeg command and kept in `cache/pieces/` under a name that is the hash of everything that
decides its pixels: the source's SHA-256 and video stream, the source time it starts at, speed, frame count, frame
rate, frame size, colour, encoding, what is burned in and the font it is drawn with, the compiler's version and
ffmpeg's version. A piece that is in the cache is not rendered again. An edit changes the names of the pieces it
touched and of no others: after a slip, one shot is rendered; after a move of a shot that shows the same pictures,
none. Four pieces at final quality are rendered at once, or eight drafts. Pieces with the same pixels are one file.

Three things are proven at every render, and a render that fails one leaves no file under its name:

- **Every frame of every piece is the source frame the frame rule names.** ffmpeg reports a checksum of every frame
  it decodes and of every frame it puts out, before scaling; each frame put out must carry the checksum of the
  source frame that belongs there.
- **Every frame of the joined cut is on its own time.** Pieces are joined without re-encoding. Each piece's length
  is stated to the join, because a file's header may hold it rounded to the millisecond; every frame is then put on
  its exact tick and checked there, so a cut of hundreds of pieces does not drift against the song.
- **The sources are what was logged.** `renderCut` reads every source it uses, and the song, whole and compares
  its SHA-256, once per file per render, and its pieces and sound are kept apart from those of previews and
  pictures, which trust this machine's memory of the file. A final render never takes a piece made on that trust.

The sound is the song. The song's sample that plays as frame f starts is `(f - songStart) / frameRate` times the
song's sample rate, rounded down; a render carries the samples from its first frame's to its last frame's end, with
silence where the song does not reach. A stretch rendered alone carries exactly the samples the whole cut carries
there. The sound of a stretch is encoded once and kept in `cache/sound/` under the hash of what decides its
samples (the song's SHA-256, its stream, the samples taken, the encoding and the versions), so an edit that leaves
the cut's length and the song's start alone costs no encoding. A project without a song map renders without sound.

| | `renderCut` | `previewCut` |
|---|---|---|
| Size | the timeline's | `width` pixels wide (640), even, at least 64, the timeline's shape |
| Picture | H.264, preset medium, CRF 16, 4:2:0 | H.264, preset veryfast, CRF 24, 4:2:0 |
| Burned in | nothing | top left on every frame: the shot's number large, and under it the timeline frame and the time as `f150 0:06.250` (minutes, seconds, milliseconds); a dash for a frame no shot covers |
| Sound | AAC, 256 kbit/s | the same |
| Sources | read whole and hashed | checked by size and modified time |

Both take `firstFrame` and `lastFrame` for a stretch. The result names the file, the pieces rendered now and those
from the cache, the shots shown, and `framesWithoutAShot`.

## Pictures of the cut

Claude reviews the cut as stills. A picture's frames come out of the same pieces a render is joined from: the pieces
that hold the wanted frames are rendered or taken from the cache and joined as a render is, and the tiles are frames
of that join, each proven by its timestamp. With a tile width the pieces are drafts of that width; `grabCutFrame`
without a width shows the frame at the timeline's size and final quality. Each tile is labelled with its shot
(`shot 12`, or `no shot`) over its frame number and time (`f150 6.250s`), and the result lists every tile with its
row, column, frame, time and shot number.

- `grabCutFrame`: one frame, by frame number or by a time of the timeline.
- `cutFrameStrip`: a frame with the frames before and after it in a row.
- `cutPointStrip`: the cut at a shot's first frame: the frames before it and the shot's own first frames.
- `cutPointSheet`: every cut of a stretch, one row each, the frames before the cut on the left and from it on on the
  right, so the cuts run down the middle of the picture. A cut is where what shows changes, to another shot or to
  black.
- `cutContactSheet`: one tile per stretch of a shot that shows, in cut order: the middle frame of what is seen of
  the shot there.

A sheet holds `columns` times `rows` tiles (a cut point sheet `rows` cuts), at most 100. A stretch with more is
shown up to the last tile; the result counts the rest (`shotsFollowing`, `cutsFollowing`) and gives `nextFirstFrame`,
the `firstFrame` that continues with the next sheet. So a cut of hundreds of shots is read sheet by sheet.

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
and frame number as colour bands, so a test reads back exactly which frame a picture or a render shows; the clip
for the analysis has its faults planted on known frames; the colour clips are one known colour turned into YUV with
a known matrix; and the songs for sound placement are clicks over noise that repeats nowhere, so a stretch is found
to the sample. They write only into temporary folders, with a media cache of their own.

```powershell
cd python
$env:ffmpegFolder = 'C:\Program Files\WinGet\Links'
..\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

Registered for Claude Code at user scope:

```powershell
claude mcp add --scope user reelwright --env "ffmpegFolder=C:\Program Files\WinGet\Links" --env "mediaRootsFile=$env:LOCALAPPDATA\reelwright\mediaRoots.json" -- <this folder>\.venv\Scripts\python.exe -m reelwrightMcp
```
