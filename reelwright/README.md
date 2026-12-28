# reelwright

A video editor made for Claude instead of for a person. An editing program is an interface, a timeline and a render
engine; Claude needs no interface, so this server is the other two as tools. The edit is data in the video
project's own folder, never a pile of trimmed clips:

- **Source clips are only read.** Nothing here cuts, trims or re-encodes a clip as an editing step.
- **The cut is a timeline.** Shots on tracks, each naming a source and the exact place in it, on the song's time.
  Tracks are layers: a shot has an opacity, a blend mode and a transform, and what changes over time is keyframed.
  ffmpeg decodes, encodes and joins, and an engine of its own composites on the graphics card; every render and every
  picture of the cut is made from the original clips again, and only what an edit touched is made anew.
- **The project is a folder**, usually a git repository. Its files are plain JSON, and every edit is an entry of the
  project's own history, so any edit can be taken back and any session can pick the work up. Every tool takes the folder as
  `projectFolder`.
- **A project holds nothing of any one machine.** It names each media file by a root and a path under it, and knows
  a file by its content; each machine maps root names to its own folders and remembers which of its files it has
  already read, outside git.
- **Claude sees stills, not motion.** The source library records what was measured about each clip and what Claude
  saw in it, and review tools turn any moment into a picture.
- **Nothing is trusted to stay the same.** A clip is logged with the SHA-256 of its file and a checksum of the
  pixels of every one of its frames; a file that holds other content than its log entry is refused, and every frame
  a picture shows or a render holds is proven to be the frame asked for, with the pixels it was logged with.

| Package | Role |
|---|---|
| `python/videoEdit` | Exact times (`exactTime.py`), ffmpeg and ffprobe (`mediaTools.py`), this machine's media cache (`mediaCache.py`), media roots (`mediaRoots.py`), what is measured about a media file, its frame times and frame checksums (`sourceProbe.py`), the rule for what a stream's colour means (`sourceColour.py`), the project's files, their edits and its marker (`projectFiles.py`, `strictModel.py`), each project's opened history (`projectHistories.py`), the source library (`sourceLibrary.py`), frame grabs, contact sheets, strips and comparisons (`sourceFrames.py`), per-frame fault analysis (`sourceAnalysis.py`), what is measured of a whole clip frame by frame and its pulse (`clipMeasures.py`), the condition a clip is in (`clipCondition.py`), beat tracking (`beatAnalysis.py`), the song and its beat map (`songMap.py`), the song strip (`songPictures.py`), where a clip sits against the song (`sourceSync.py`), the timeline (`timelineModel.py`), keyframed values (`keyframes.py`), titles, their fonts, how text is drawn and how it is laid out in a frame (`shotTitles.py`), the project's text styles (`textStyles.py`), the mix that is a cut's sound (`cutSound.py`), what is done to a sound (`soundFilters.py`), which source time a shot shows on each frame (`shotTime.py`), the blend modes (`blendModes.py`), the editing operations (`timelineEdits.py`), one tool call's view of a project and the edit of a timeline file (`projectContext.py`), the layers of a cut, where a shot's picture lies and which shots reach the screen (`cutLayers.py`), masks and their levels (`shotMasks.py`), the colour formulas (`colourFormulas.py`), how the engine is given them, and the measures a match is made from (`shotColour.py`), named grades (`colourGrades.py`), drift inside a clip (`colourDrift.py`), looks and keys, their rules and the seeded grain (`shotLooks.py`), the cleaning of a clip's own frames (`shotCleaning.py`), joins of clips pinned on one picture (`cutJoins.py`), the measured checks (`timelineChecks.py`), the renderer and the render cache (`cutRender.py`), the frames of a clip on their way into a render and their proof (`sourceStreams.py`), a piece of the cut as the passes of the engine (`compositor.py`), the engine as Python hands it work (`engine.py`), the weights a picture is scaled by (`imageWeights.py`), pictures of what no render holds by itself (`layerPictures.py`), renders and pictures of the cut (`cutReview.py`), the measuring and matching of shots' colour and its picture (`colourReview.py`), motion tracks, their pictures and what follows them (`sourceMotion.py`), stabilizing, its detection and filters (`shotStabilizing.py`) and its measure and picture (`stabilizeReview.py`), mattes from the segmentation model and their picture (`sourceMattes.py`), the picture of a shot's looks (`lookReview.py`), the outputs of a timeline, their windows and usual sizes (`cutOutputs.py`), the OpenTimelineIO export and its reader (`otioExport.py`), and the server's daily log (`dailyLog.py`) |
| `python/videoEdit`, seeing and hearing | What is looked at or listened to and what is kept of it (`perceivedMedia.py`), the measures of every frame step and what they come to (`eyeMeasures.py`, `eyeFindings.py`, `eyeCuts.py`, `eyeRemakes.py`, `eyeSlides.py`, `eyeThings.py`), the sound's (`earMeasures.py`, `earMusic.py`, `earParts.py`, `earWords.py`), both together (`eyeAndEar.py`), the form of findings and answers (`evidence.py`), the answers (`eyeAccount.py`, `earAccount.py`, `momentAccount.py`, `comparison.py`, `momentFinder.py`, `cutCritique.py`), their pictures (`drawing.py`, `eyePictures.py`, `earPictures.py`), the models and the process that runs them (`modelRunner.py`, `modelWorker.py`), work on sound, ElevenLabs and its ledger (`soundWork.py`, `paidWork`), the other AI (`secondOpinion.py`) |
| `python/editSurface` | What can be asked: the registry (`registry.py`), the operations by what they are about (`timingOperations.py`, `layerOperations.py`, `colourOperations.py`, `textOperations.py`, `soundOperations.py`, `musicOperations.py`, `projectOperations.py`), what operations on sound go by (`soundMeasures.py`), an edit run whole or not at all (`editing.py`), the views (`views.py`) and their budget (`looks.py`), the readings (`readings.py`), what helps with the work itself (`editorialReadings.py`), what was worked out from what (`links.py`), what was looked at (`seen.py`), a check sorted (`findings.py`), the project as it was (`past.py`), its brief (`briefs.py`), finding things (`discovery.py`), and the lists in this file (`documentation.py`) |
| `python/paidWork` | Paid services, for every server of this repository: ElevenLabs (`elevenLabs.py`), pictures (`pictures.py`), the ledger and its limits (`ledger.py`) |
| [`../projectHistory`](../projectHistory/README.md) | The history of a project folder, a package of its own |
| `python/reelwrightMcp` | The `reelwright` MCP server: its tools |
| `engine` | The compositing engine: its host for the graphics card and the reference on the processor (`host`, C++), its kernels (`shaders`, Slang), and the script that builds them (`build.ps1`) |

## Tools

Six tools do most of the work, and a session has them before it from the start; Claude Code fetches the others when they
are looked for.

| Tool | Does |
|---|---|
| `discover` | Finds operations, views, readings and tools by the words of a task, and tells one exactly: its arguments with their types and defaults, and how it is used |
| `inspect` | Reads the project, several things in one call: what is on screen, a shot, a value, the song, any time or point in every other clock and space, what changed, what was not looked at |
| `edit` | Changes the project by one or many operations in order as one step, all of it kept or nothing; tries it with `keep: false`; holds it to what must stay (`require`) |
| `pictures` | Shows, several views in one call, the pictures in the answer, within a budget |
| `checkTimeline` | Measures the cut and sorts what it finds into faults, what is worth a look, and what follows from the edit; or the full facts of the parts named |
| `renderCut` | The cut with its sound, as a draft with shot numbers and time burned in, or final, as itself or as one of its outputs; or with `soundOnly` its sound alone, as a WAV file of 24 bits |
| `createProject`, `machine` | A folder made a project; the names that stand for this machine's folders, and the projects worked on here lately |
| `logSource`, `analyseSource` | A clip, still or sound measured into the library; every frame of a clip looked through for faults |
| `trackMotion`, `segmentSource` | A thing followed through a clip; a thing cut out of a clip as a matte |
| `song`, `measureSourceSync` | The song and its beat map; where a clip lies against the song |
| `history` | The edits with their reasons; what differs between two states; edits taken back; points named |
| `exportOTIO`, `pruneCache` | The cut for another editor; the render cache rid of what nothing uses |
| `watch`, `listen`, `inspectMoment`, `compareVersions`, `findMoments`, `reviewCut` | What happens to the eye and the ear over a stretch, told in words |
| `workOnSound`, `makeSound`, `makePicture`, `spending`, `askOpinion` | Sound parted and made, pictures made, what was paid for it; another opinion on a few pictures |

**One registry** (`editSurface/registry.py`) knows every operation, view and reading: each is a function, and its name, its
arguments and its docstring are what a call is checked against, what `discover` finds and what the lists below say. A new
one is a function with a decorator in a module that `editSurface/__init__.py` names.

**An operation** is `{"op": name, ...its arguments}`. It works on the project as the ones before it left it. One with an
`id` can be named by a later one, `{"ref": "id.output"}`, for what it made. A number is written as JSON has it or as text
(`0.5`, `"1/3"`), and is taken exactly as written. An operation that would wipe earlier work (keyframes, colour settings,
titles changed by hand) is refused with what would be lost until it states `replace: true`.

**What an edit answers** is the net change: each shot changed with `[before, after]` of what differs, shots moved along as one
line, the frames that may look or sound another way, the outputs and other timelines touched, and what has gone stale:
keyframes that follow a track, patches, matched colours and lyric lines whose origin has changed since (`links.json`).

**What was looked at** is noted (`review/seen.json`): the frames of each shot a picture showed, and how the shot was then.
`inspect: unlooked` tells what no picture has shown as it is now. That a picture was shown is all it knows.

<!-- from the registry -->

### Operations of `edit`

**timing** (placing, trimming, moving, speed)

- `placeShot`: puts a new shot on a track
- `placeShots`: lays several clips in a row on a track, each starting where the one before ends
- `cutOnBeats`: moves the cuts of a track onto the song's beats, or bars
- `trimShot`: moves one edge of a shot by frames, later when positive
- `slipShot`: shows another stretch of the source on the same frames
- `slideShot`: moves a shot between its neighbours without changing what it shows
- `moveShot`: moves a shot to another first frame (start, or the frame nearest atSongTime) and, where given, to another track
- `splitShot`: cuts a shot in two at a frame of the timeline
- `removeShot`: removes a shot, or several
- `shiftShotsAfter`: moves every shot that starts at or after a frame by frames, later when positive, on one track or on all
- `makeRoom`: opens frames free frames at a cut (at, a frame a shot starts on) without moving anything from the frame until on
- `setShotSpeed`: plays a shot's source at one speed on the same frames, from what it shows on its first
- `reverseShot`: plays a shot's frames in the opposite order on the same frames of the timeline
- `freezeFrame`: holds what a shot shows on a frame of the timeline for frames frames before it goes on
- `setInBetweens`: what a shot shows where a frame's time falls between two source frames
- `setTransition`: sets how a shot comes in from the shot that ends where it starts, in place of what it had
- `mendJoin`: mends the cut at a shot's start where one clip was made to begin on the picture the other ends on, so that it plays twice and the motion hitches
- `addTake`: adds an alternate to a shot without showing it
- `setActiveTake`: makes another of a shot's takes the one that shows
- `markTake`: records a verdict on a take, with the reason
- `removeTake`: takes an alternate off a shot
- `setSongStart`: sets the frame of the timeline on which the song's time 0 plays, below 0 for a cut that starts inside the song
- `holdPictures`: has a shot hold each of its pictures for step frames, as animation on twos (2) and threes (3) does
- `readPlan`: reads the film's plan, a Markdown file by its full path, and makes the track hold it
- `numberSlots`: writes every slot's number small into the upper left corner of the picture, on a track of its own, with the word stand-in beside it where what stands there does not show the shot itself (a concept picture)
- `bringDrawn`: brings the pictures made for planned shots in, round after round
- `keepTake`: makes a take of a slot the one that stands, after it was judged beside what stood there

**layers** (tracks, transforms, opacity, masks, outputs)

- `addTrack`: adds an empty track
- `removeTrack`: removes a track
- `moveTrack`: puts a track at another place among those of its kind
- `setValue`: gives a value one number on every frame, for a shot, several shots or a track
- `setKeyframes`: sets keyframes of a value (setValue names them), beside those it has
- `removeKeyframes`: takes the keyframes on these frames off a value
- `setBlendMode`: sets how a shot, or a track's shots, are laid on the layers below
- `setLight`: sets whether blur, glow and resampling mix amounts of light (linear, as a lens does) or the levels as shown (display, darker and flatter)
- `animateFraming`: moves the frame over a shot's picture
- `shakeShot`: adds a camera shake to what a shot's position and rotation hold
- `stabilizeShot`: steadies a shot's camera at every render from the clip itself
- `followMotion`: has something of a shot move as a tracked thing does (trackMotion), a keyframe a frame
- `setMask`: says where a shot's picture shows
- `patchShot`: paints something out of a shot by laying a copy of the shot over the place, inside a soft shape at centre of size
- `setOutput`: makes a named output of the timeline, or changes one
- `removeOutput`: takes an output off, and with it every shot's reframe and every title's layout for it
- `reframeShot`: says where an output's window lies on one shot, in place of the output's own framing
- `setEffect`: puts an effect on a shot or a track
- `setExpression`: has a value follow a line of arithmetic on every frame, on top of the number or keyframes it has, which stand in it as value
- `linkShot`: links a shot to another, whose position, scale and rotation, and its parent's, then carry it along
- `setDepth`: stands a shot in space before the timeline's camera
- `partPicture`: parts a flat picture for the camera, roughly
- `setCamera`: gives the timeline a camera that sees the shots that have a depth, or changes its numbers
- `setShutter`: smears a shot by what its transform, its links and the camera do while the shutter is open
- `placeDrawing`: places a shot whose picture is a drawing, sharp at every size and transparent elsewhere
- `setShape`: changes what is stated of a shape of a shot's drawing, by its name (placeDrawing says what a shape has), or adds it, over the others or just before the one named

**colour** (colour, looks, cleaning, keys)

- `stylize`: gives a shot or a track a look made of several things at once, written as the ordinary colour settings and effects it is made of, each of which can then be changed
- `setColour`: sets colour settings of a shot, of several shots or of a track
- `setColourRange`: changes one range of colour alone
- `matchColour`: brings a shot's colours to another shot's by measurement, as curves in place of its settings
- `correctDrift`: corrects a clip whose colour or brightness slides away over its length, as generated clips do
- `setLook`: gives a shot, several shots, a track or an adjustment a look, or changes one

**text** (titles and lyric lines)

- `animateText`: has a title arrive letter by letter, word by word or line by line, by a motion's name
- `animateLyrics`: has every title that placeLyrics placed, on one track or all, move as animateText says
- `placeTitle`: places a title
- `changeTitle`: changes a title
- `layoutTitle`: gives a title a place of its own in one output
- `placeLyrics`: places the song's lyric lines (setSongLyrics) as titles on a track, each over its time in the song, in place of those an earlier call put there

**sound** (gains, filters, mix)

- `setSound`: sets the sound of a shot, of several shots, or the gain and pan of a track
- `filterSound`: puts a filter on the sound of a shot, a track, the song or the whole mix (on), after those it has, or before one of them
- `setMix`: sets what the mix does with the song and with its own level
- `levelClips`: brings the sounds of shots to one loudness by their gains, so that none stands out
- `drawLevel`: draws the gain of a shot, a track or the song as keyframes by a rule, in one call
- `cleanVoice`: cleans up a recorded voice in one call, by measuring it
- `voiceOverMusic`: puts a voice over music in one call
- `soundAs`: makes a sound as if it came from a phone, a radio, a megaphone or from behind a door

**project** (timelines, the library's notes, grades, styles)

- `setGrade`: keeps the colour settings of a shot or a track as a grade of the project under a name
- `setTextStyle`: sets how the project's text looks, once
- `createTimeline`: creates a timeline
- `copyTimeline`: writes a timeline again under another name, shots and their numbers alike, to try another cut beside it
- `removeTimeline`: removes a timeline from the project
- `annotateSource`: records what was judged of a logged clip
- `renameSource`: gives a logged source another name, in the library and wherever a timeline names it
- `removeSource`: takes a source out of the library
- `setSourceSync`: states where a clip lies against the song
- `setSongBars`: records a listener's judgement of the song's beat map
- `setSongSections`: records the song's sections in place of those it had
- `setSongLyrics`: records the song's lyric lines in place of those it had
- `bringFrom`: brings things over from another project of this machine

**review** (what changed, what is left to look at)

- `setBrief`: records what the project is for and what a session that takes it up must know

**music** (going with the sound)

- `followSound`: writes keyframes that make one of a shot's values go with a sound

### Views of `pictures`

**timing** (placing, trimming, moving, speed)

- `shotTime`: what a shot shows of its source over its length, each picture with the source frame, its time and the speed there
- `transition`: the transition a shot comes in by, every frame of it, with one before and one after, each with how far it has gone
- `matchCut`: the last frame before a cut and the first after it, laid over each other half and half, and their difference
- `join`: the cut at a shot's start as it is, and as mendJoin with these arguments would make it, with how far the picture moves into each frame
- `nested`: a shot that shows another timeline

**layers** (tracks, transforms, opacity, masks, outputs)

- `layers`: one frame taken apart
- `mask`: a shot's masks on one frame, its middle one when left out
- `motion`: a shot's keyframed transform over its length
- `stabilized`: a shot's camera as the clip has it and as it is steadied
- `outputs`: one frame as every output shows it

**colour** (colour, looks, cleaning, keys)

- `colour`: a shot without and with its own colour settings between the shots before and after it, with the mean and spread of each channel
- `look`: a frame without and with a shot's looks and its track's, a key as a matte, and close up, at the frame's own pixels, the part they change most, or region

**text** (titles and lyric lines)

- `title`: a title across its life

**sound** (gains, filters, mix)

- `sound`: a sound before and after what is done to it, as two waveforms and one spectrum, grey before and blue after, with its loudness, its level in low, middle and high, and what each filter did
- `mix`: the sound of a stretch as waveforms under one another

**shots** (single shots and frames)

- `frame`: one frame of the cut as it renders, at its own size unless width says less
- `strip`: frames of the cut side by side
- `cut`: the cut at a shot's first frame

**sources** (logged clips)

- `sourceFrame`: one frame of a logged clip, by its number or its time in the clip
- `sourceSheet`: a logged clip as a contact sheet
- `library`: several logged clips under one another, a row each, frames spread evenly over the clip
- `sourceStrip`: consecutive frames of a logged clip about one of them
- `compareSources`: the same moment of several logged clips side by side, by frame number or time
- `motionTrack`: a motion track of a logged clip (trackMotion)
- `matte`: a matte clip over the clip it belongs to

**song** (the song)

- `song`: the song's waveform with its beats, its bars and its sections, from start to end in song time

**review** (what changed, what is left to look at)

- `filmPlan`: the film as its plan
- `alike`: the planned shots that are made like one another, side by side
- `cuts`: every cut of a stretch as a row, the frames before it on the left and from it on on the right, so the cuts run down the middle
- `sheet`: the cut as a contact sheet
- `changes`: only what changed since an edit, the last one of this timeline when left out
- `without`: a shot as it is and without one decision, everything else alike, with how much of the picture changes
- `variants`: the same frames of the cut as it is and as each variant would make it, a row each

### Readings of `inspect`

**timing** (placing, trimming, moving, speed)

- `curve`: a keyframed value of a shot, a track or the timeline (songGain, output.vertical.zoom)
- `shotTime`: how a shot goes through its source

**project** (timelines, the library's notes, grades, styles)

- `project`: the project in short
- `timelines`: the timelines
- `uses`: where a source, a timeline, a grade or a text style of the project is used

**shots** (single shots and frames)

- `shots`: the shots that lie on the frames firstFrame to lastFrame, those that began earlier among them
- `shot`: one shot whole
- `map`: turns a place in time from one clock into all others

**sources** (logged clips)

- `sources`: the logged sources, those whose name, description or tags hold search
- `source`: one logged source whole
- `candidates`: the parts of the logged clips that would fill length frames of the timeline

**song** (the song)

- `song`: the song

**review** (what changed, what is left to look at)

- `film`: the film's board
- `changes`: what became of the project since an edit or a named point
- `unlooked`: what of a cut no picture has shown as it is now
- `stale`: what was worked out from something that has changed since
- `resume`: what a session that takes the project up has to know

<!-- end of what is from the registry -->

## The project folder

| Path | Holds |
|---|---|
| `reelwright.json` | The marker that makes the folder a project, with the format of all its files and the space blur, glow and resampling work in ("Colour and alpha in a composite"): `{"format": 10, "light": "linear"}` |
| `sources/<name>.json` | One logged clip: `file` (root and path), `measured` (what ffprobe and ffmpeg measured), `analysis` (the findings of `analyseSource` with the limits used, or null), `sync`, and `description`, `tags` and `usableRanges` (what Claude judged) |
| `mattes/` | Matte clips made by `segmentSource`, each logged as a source; derived, so it keeps itself out of git |
| `motion/<source>.json` | The motion tracks measured on one logged clip, with the content they were measured on |
| `textStyles.json` | The project's text styles by name, once one was set: each a font, colours, and outline, shadow and box as shares of a text's size |
| `grades.json` | The project's named grades, once one was kept: colour settings under a name; `grades/` their `.cube` files |
| `song.json` | The song: `file` and `measured` as for a clip, `beatMap` (`tempos`, `beats`, `bars`, `note` and `confirmed`, or null while the beats are not mapped), `sections` and `lyrics` |
| `timelines/<name>.json` | One cut: its frame rate, frame size, `songStart`, `nextShot`, its tracks of shots, each track and shot with its layer settings, its sound tracks, what its mix does and its outputs |
| `links.json` | What of the cut was worked out from what, and how that was then |
| `brief.json` | What the project is for, what must be kept, and what is open, in the words of who directs it |
| `review/` | Pictures made for review, and `seen.json`, what they showed |
| `renders/<timeline>/` | Rendered cuts of one timeline: `cut.mp4`, `preview.mp4`, and `cut.<first>-<last>.mp4` or `preview.<first>-<last>.mp4` for a stretch; the same of each of its outputs under `outputs/<output>/` |
| `cache/` | What renders and pictures are joined from: rendered pieces in `pieces/<how they were made>/`, groups of them in `groups/`, encoded sound in `sound/`, what vidstab measured of stabilized clips in `stabilize/`, the tiles measured of every frame of a clip in `measures/` |
| `history.git/` | The project's history: every edit as an entry of its own, which the owner's git never sees |
| `locks/` | `derived.lock`, which every maker of pictures and renders holds |

`review/`, `renders/`, `cache/` and `locks/` are derived, so each holds a `.gitignore` that keeps it out of git; all
but `locks/` can be deleted at any time.

No two renders share a file, whatever timelines and outputs are named: a timeline's name is a folder of its own,
an output's a folder of its own under `outputs` inside that, and the names inside are made of the words `cut` and
`preview` and of frame numbers.

A folder is a project only once `createProject` has written its marker; every other tool refuses a folder without
it, so a mistyped path stops the tool instead of starting an empty second project. `createProject` takes an existing
folder, or makes the folder when the one that holds it exists.

Every file is checked whole when it is read: a field of the wrong type, an unknown field, a range outside its
clip or beats out of order stop the tool with the file and field named. A project of another format than this
server's is refused; see "The format of a project's files".

Names (of sources, media roots, timelines, tracks and takes) are letters, digits, dots, hyphens and underscores,
at most 100 of them, starting with a letter or digit. A name may not end with a dot or be a device name of Windows
such as `NUL`: Windows
would fold `take1.` into `take1` and open a device for `NUL.json`.

### The format of a project's files

**A project has one format number**, in its marker: `{"format": 10, "light": "linear"}`. It speaks for every file of the project. A
project's files are read together (a render reads the timeline, the sources it names and the song) and by one
version of this code, so they change shape together; one number is checked at the door of every tool, and git
shows the marker change in the same commit as the files it speaks for. A number in each file would allow a
project half in one format and half in another, which no tool could work on.

Reading stays strict: a field has its exact type, and one the format does not know is refused. A timeline leaves out
every field that changes nothing (an opacity of 1, a shot without masks) and has one line for every shot, so a plain shot
is about a hundred characters and an edit changes the lines of the shots it touched. **Every
tool refuses a project whose marker states another format than this server's**, with both numbers, and leaves it
as it is. There is no upgrade tool and no reader of an older shape: nothing here has a consumer whose files must
be kept readable, so when a file's shape changes the number is raised (`projectFiles.projectFormat`), the old
shape is deleted from the code, and scratch and example projects are built again in the new format by their
scripts.

### Changing a project's files

**Every change is an edit**: of one file or several, kept together as one entry of the project's history, or not at all.
Whatever a tool or an operation changes inside one edit (`projectFiles.changeProject`) stands in memory until the edit
ends well; then the history takes it, one record in its journal and the files moved into place. A process that dies in
between leaves an edit that is either wholly there when the project is next opened, or was never made; the history says
which. Git is written behind it, many edits at a time.

**The work of an edit is done without holding the project.** What it read is noted with the time and size the disk gave
each file; if another session, a script or a hand changed one of them meanwhile, the work is done once more, this time
holding the project, so two sessions lose nothing. A change made by a hand becomes an entry of its own before the edit
that follows it.

**The server keeps what it read.** A file is read again only when the disk shows another time or size than before, and of a
timeline then only the shots whose lines differ. A timeline in memory is held: nobody changes it, an edit works on a copy
that shares every shot it does not touch, and what is checked afterwards is what it touched: the shots changed, the shots
beside them on their track, and, where a synced take moved against the song, that take. So an edit costs about the same
whether the cut has thirty shots or three thousand.

Windows refuses to replace a file while another program holds it open, and to open one at the moment it is replaced; both
are tried again for up to 10 seconds.

Pictures, renders and the files of the cache are made under a name of their own that becomes the real
one only when the result is proven. Every call that makes any holds `locks/derived.lock` while it does, shared with
every other such call, in this server or another. A call that finds itself alone with that lock first removes every
file of `review/`, `renders/` and `cache/` that still carries the name it was being made under: with nobody making
any, each is what a stopped process left. A file another call is making at that moment is never touched.

`logSource`, `analyseSource`, `song`, `song` and `song` measure first and then make their edit. What a
measurement was made from is checked in it: findings of
a clip that was logged again from other content in the meantime are not written, and a stretch of beats is put into
the song as it stands at that moment, so sections recorded while it was tracked stay.

## Media roots

A media file is named as `{"root": "footage", "path": "day1/take3.mp4"}`. The root `project` is the project folder
itself. Every other root is a name that this machine maps to a folder in its roots file, a JSON object such as
`{"footage": "D:\\shoot"}` kept outside any repository; the `mediaRootsFile` environment variable names that file.
`logSource` and `song` take a full path and store the reference: the project root when the file is inside the
project, else the deepest mapped root that holds it; a file under no root is refused. A reference to a root this
machine does not map stops the tool, naming the root and the roots file. The file is read at every use, so a root
added with `machine` works at once. Another machine opens the same project by mapping the same names to its
own folders.

## A clip's identity

A project file says what a clip's content is: its SHA-256 and its size, which are the same on every machine. Where
the file lies and when it was last written are facts of one machine and stay out of git, in that machine's media
cache (`%LOCALAPPDATA%\reelwright\mediaCache.sqlite3`): for each file path, the size and modified time it had when
this machine last read it whole, and the hash it then had; and for each content, the time of every frame and the
checksum of every frame's pixels, as the whole decode at logging put them out.

Every look at a clip (a grab, a sheet, a strip, a comparison, an analysis, a song strip, a render) first asks the
cache. A file with the size and modified time the cache holds is not read again, so a look costs one `stat`. Any
other file is hashed: a copy, a move, a restore from backup or a touch of the same content passes and is
remembered, and a file with other content stops the tool with both hashes; logging the clip again with `replace` is
the fix for a clip, and putting the file back, or `song` with `replace`, for the song. Nothing Claude or a
listener judged is ever lost to a changed modified time. Frame times and checksums are likewise measured once per
machine and then read from the cache; they must be the frames the entry was logged with, or the tool stops.

A file changed without changing its size or modified time is not noticed by the `stat`. It is noticed by its
frames: every frame a picture shows, an analysis measures or a render holds is compared with the checksum it was
logged with, and a frame that decodes to other pixels stops the tool. The final render also reads every source it
uses whole and hashes it, once per source per render, whatever the cache says.

The cache can be deleted at any time; every row is measured again when it is next needed. Several servers share it.

## What a clip may be

The frames of a clip are the frames a decode puts out, with the timestamps it gives them, not the packets of the
file. `logSource` decodes the whole clip once for this, so logging takes as long as decoding, unless this machine
has measured the same content before. This is what makes these right:

- An MP4 trimmed without re-encoding carries packets before its first shown frame and an edit list that cuts them
  away; its frames are the ones shown, and its time 0 is the first of them.
- AVI packets carry no presentation time; the decode gives each frame one.
- A stream that starts between two keyframes (a recording cut out of a broadcast) carries packets no decoder can
  turn into pictures; its frames start with its first keyframe.

Keyframes are read from the packets and used only to seek.

A file with more than one video or audio stream is refused with its streams listed until `videoStream` or
`audioStream` names the one the source uses, by its number in the file; a stream is never picked for the caller. The
numbers are recorded, and every later read of the clip names its stream.

**Whether a clip is interlaced is seen, not only read.** A file's own field order is believed where it says
interlaced; where it says progressive, or says nothing, the decode at logging looks at every frame as well (the
decoder's own flags, and ffmpeg's `idet`, frame by frame, for the combing of two fields of different moments, counted
where one order of fields is at least four times as common as the other: moving hard lines look combed in either
order as often). A clip with more interlaced frames than whole ones, and at least a quarter of them, is taken for an
interlaced one, with the count in the reason; `logSource` with `fieldOrder` `progressive` states what a look at the
frames shows, and stands over both.

Refused at logging, each with what was found: interlaced video, video of more than 16 bits
a sample or of floating point (the pixel format), high dynamic range video (the transfer curve), a display matrix that does more than turn
by quarter turns and mirror, a colour matrix nothing here converts, frames whose timestamps do not rise, a file
that changes while it is being measured, and the kinds of picture named under "Pictures of every kind".

### Turned and mirrored pictures

A file may say that its picture is to be turned or mirrored for display: a phone's video carries a display matrix
on its stream, and a JPEG the EXIF orientation of the camera that took it, which ffmpeg reads into a display matrix
on the frame. `logSource` reads both (the stream's, and the first frame's) and records what they say as
`rotation`, the quarter turns counter-clockwise in degrees (0, 90, 180, 270), and `mirrored`, whether the picture
is mirrored left to right before it is turned. The eight EXIF orientations are these:

| EXIF orientation | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|
| `rotation` | 0 | 0 | 180 | 180 | 90 | 270 | 270 | 90 |
| `mirrored` | no | yes | no | yes | yes | no | yes | no |

`width` and `height` stay those of the stored picture; a source turned by 90 or 270 is shown, fitted and laid out
by its turned shape everywhere. **ffmpeg is told to turn nothing by itself wherever a source is opened**
(`-noautorotate`): left to itself it turns the frames of some files before any filter sees them, a JPEG's among
them, so that a picture logged as lying was handed on standing and squeezed into the lying shape. The turn is made
here, in one place for pictures and renders (`sourceProbe.upright`): the stored picture is scaled, turned into
R'G'B', and then mirrored and turned as it was logged. A stream whose matrix and whose first frame's matrix differ
is refused. A TIFF's own orientation tag is not read by ffmpeg, so a TIFF is shown as it is stored.

### Pictures of every kind

- **Grey.** A grey PNG, JPEG or TIFF, with or without alpha, and a clip stored without colour, are grey levels at
  full range: a level is that level of red, green and blue. See "Colour".
- **Alpha is what the pixels hold.** A format that can hold transparency says nothing of whether a file does: a
  palette PNG's always can, and a GIF's frames always come with an alpha channel. `logSource` looks at the alpha of
  every pixel of every frame and records `opaque`. A source that is opaque hides what is below it like one without
  an alpha channel; one that is not is laid on by its alpha, and pictures of it show it over a checkerboard.
- **Animated GIF, animated PNG, animated WebP: clips.** Each is a clip of its frames at the times the file gives
  them, of a varying rate like any other, and plays once: the file's loop count is not followed. A GIF and an
  animated PNG say how long their last frame stays; an animated WebP's last frame is given the length ffmpeg
  gives it.
- **Progressive JPEG, TIFF and WebP with alpha, BMP:** stills like any other.
- **Refused, saying what they are:** a **TIFF of several pages** (ffmpeg decodes the first page and nothing would
  say that there are others: save the page wanted as a file of its own), a **CMYK JPEG** and a **CMYK TIFF**
  (printing inks become colours only through the colour profile of a printing process, which nothing here reads;
  ffmpeg would hand a JPEG's black on as alpha), and pictures of 1 or 16 bits a channel.
- Not looked at here: HEIC and AVIF, colour profiles and wide gamuts, and clips with alpha in ProRes 4444, HEVC or
  VP9.

### What ffmpeg reports

**Anything ffmpeg or ffprobe reports at error level is a failure of the tool, with their words as the reason**, even
when the program exits 0, as ffmpeg does after decoding a damaged file. So a damaged clip is not logged. Four
things ffmpeg reports only as warnings are failures too: a seek it could not make, after which it reads on from
somewhere else; a decoding time that does not rise; a packet its container marks as damaged (a transport stream's
own counters tell); and a frame its decoder marks so.

Two kinds of error line are not failures, and both are a decoder's own lines only (told from a demuxer's and an
encoder's by the name ffmpeg gives each input's streams):

- **What a decoder says while an input is being opened.** To find out what a file's streams are, ffmpeg takes a look
  at its first packets, and a stream that starts between two keyframes makes the decoder complain about them there.
  The decode proper reads every packet again and answers for itself; at logging nothing it says is let pass.
- **What a decoder says during a decode whose every used frame is proven by its logged checksum.** Broadcast
  streams, Blu-ray and AVCHD leave their groups of pictures open: the pictures shown just before a keyframe are
  stored after it and lean on the group before. A seek that lands on such a keyframe makes the decoder complain
  about those pictures, which nobody asked for. The frames that were asked for are each compared with the checksum
  the whole decode at logging gave them, so a complaint that did touch one of them still stops the tool, saying
  which frame and what the decoder reported.

A file this server rendered itself gets neither allowance: where its pieces are joined, its packets counted or a
picture of the cut taken from it, any error line is a failure.

What no line reports cannot be refused: a transport stream that lost whole packets where neither its counters nor
the decoder notice (H.264 fills in for a picture it never got without a word above debug level) decodes with
frames missing and, where later pictures leaned on them, with wrong ones, and is logged as it decodes. Every later
use is then proven against those frames, not against the pictures the camera took.

Limits, each a refusal at logging with the decoder's words: a stream cut out of the middle of a longer one *whose
first keyframe leaves its group open* makes the decode itself complain at its start, which nothing here can tell
from damage; cut it at a keyframe that closes its group, or wrap it again from the whole recording. A bare H.264 or
HEVC stream (no container) is read by a demuxer named as its decoder is, and gets neither allowance.

A run of ffmpeg or ffprobe is stopped when it stands still: when for 120 seconds it has read nothing, written
nothing and used no processor time, as when the share a file is on stops answering. Work of any length goes on.

## Times

A time is text holding exact seconds: a decimal (`"12.5"`) or a fraction (`"1001/30000"`). Binary floats are never
used for times, and a number given where a time belongs is refused. A source's time 0 is its first frame, whatever
the container's own start time. A frame is on screen from its own time until the next frame's time, so the frame
"at" a time is the last one that starts at or before it. For a constant-rate clip frame n starts at n divided by
the frame rate; for a variable-rate clip each frame starts at its own timestamp. A song's time 0 is the first
sample of its sound, whatever the sound's start time in its file.

A range of times has an exclusive end: it runs from its start up to, not including, its end. That holds for usable
ranges, sections, lyric lines, and the runs `analyseSource` returns, whose `end` is the time the run's last frame
leaves the screen. A usable range that starts at a black run's `end` starts on the first frame after the run.
A range of frames given as `firstFrame` and `lastFrame` has both in it: `lastFrame` is the last frame of the range,
and one frame alone has the same number in both.

## Review pictures

Every picture tool takes the timestamp of each frame from the clip's frame times, opens each clip once, decodes it
from the earliest wanted frame to the latest, and hands each wanted frame, found by its timestamp, to every tile
that shows it. ffmpeg reports the timestamp and a checksum of every frame it puts in a tile; a frame other than the
one asked for, or one whose pixels are not those it was logged with, stops the tool. Pictures are shown at display
shape: non-square pixels are scaled out and a turned or mirrored source is turned and mirrored as it was logged.
**A source that holds transparent pixels is shown over a grey checkerboard** of 16-pixel squares at the levels 96
and 160, each tile's own from its top left corner, merged by the source's alpha as a layer is; the result names
those sources under `overCheckerboard`, an empty list for a picture of opaque sources. Tiles read left to right,
then down; each is
labelled with its frame number and its time in seconds cut to the millisecond (`f120 5.000s`), and in a comparison
with its clip's name above that. A picture holds up to 100 tiles.

To reach a frame, ffmpeg seeks to a keyframe known from the clip's frame times: the keyframe before the one the
frame is decoded from, because a demuxer lands near the time asked for and landing late would lose the frame. A
frame within a second of the clip's start, or within its first two keyframes, is decoded from the start. This holds
for every container: MP4, MOV, Matroska, WebM, FLV, MPEG transport streams and AVI.

A contact sheet decodes the whole stretch between its first and last tile, so a sheet over a long clip takes as
long as decoding that stretch.

**Reading a place off a picture.** Masks, patches, titles, framings and the regions of a colour match are placed
by numbers, in pixels of the timeline's frame. The view `frame` and the view `mask` take `grid`, a step in those
pixels, and draw a yellow line at every multiple of it across and down, each labelled with its coordinate (x at
the top of a line that runs down, y at the left of one that runs across), whatever the picture's own width: on a
draft 640 wide of a frame 1920 wide, the line labelled 960 is the frame's middle. The view `sourceFrame` takes the same
in pixels of the source's displayed picture. The lines lie at least 32 pixels of the picture apart; a smaller step
is refused with the smallest that fits.

## Colour

What a stream's pixels mean is decided in one place (`sourceColour.py`) and told to ffmpeg wherever pixels are
converted: review pictures, the renderer and the analysis. ffmpeg is never left to assume.

- A stream's own matrix and range tags are believed.
- Untagged RGB pixels (a PNG, a still) are RGB at full range.
- **Grey pixels have no matrix**: a grey level is that level of red, green and blue, at full range, whatever
  matrix the file is tagged with (a grey PNG says `gbr`, a grey JPEG `bt470bg`). ffmpeg itself reads every grey
  stream as full range, whatever the file says, and its scaler turns grey into R'G'B' level for level whatever
  range it is told; a test holds it to that. So a clip stored without colour whose levels are in fact limited range
  is shown as it is stored, with black at 16. A grey stream that reads as limited range is refused. For the
  analysis, grey levels are brought into limited range by a table, so that black is 16 for grey as for any clip.
- Untagged YUV pixels are limited range, with a matrix decided by frame size as players decide it: **BT.709 for a
  frame at least 1280 wide or more than 576 high, BT.601 for a smaller one.**

The assumption can be wrong for a file that carries no tag: a small clip made with BT.709 and not tagged shows green
as (45, 216, 68) where the source had (32, 192, 64). The tags a clip carries are in its library entry, `unknown`
where it carries none.

A render is limited range in the matrix of its own frame size by the same rule; between the two, layers are laid on one
another as "Colour and alpha in a composite" states. **Every piece of a render states one whole colour description**: that matrix
and range, and the primaries
and transfer curve of the same standard (BT.709 for both in a BT.709 render, SMPTE 170M for both in a BT.601 one),
so the joined stream carries one description, and one sequence parameter set, from its first frame to its last,
whatever its sources state. Primaries and transfer curves are not converted: a source tagged with others than the
render states is shown with its numbers as they are, and `checkTimeline` names it under `conform`.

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
  that moves on every second or third frame has most frames near zero, and a median would call every move a spike.)
  `returns` is true when the frames either side are closer to each
  other than the spike is to the frame before it: one odd frame, reported once. Flicker and the jumps of generated
  clips show here; so does any sudden real movement, so a spike is a place to look with the view `sourceStrip`, not a
  verdict.

**The condition a clip is in** is measured beside them (`condition`), on eight frames spread over the clip and, for
its flicker, on all of them, and `wouldHelp` names the cleanings (see "Cleaning a clip") it passes the limit for:

| Measure | Is | From | Look |
|---|---|---|---|
| `noise` | the standard deviation, in levels, of what changes from pixel to pixel where the picture is flat: 1.4826 / 6 of the median of the mask 1 -2 1, -2 4 -2, 1 -2 1 laid on the brightness | 1.5 | `denoise` |
| `blocks` | how many times the steps between neighbouring pixels elsewhere those across the edges of the blocks of 8 by 8 are, where the picture changes slowly | 3 | `deblock` |
| `banding` | of how much slow gradients rise, the percent they rise by in steps of two levels or so with flat levels either side | 25 | `deband` |
| `flicker` | the root mean square of the clip's pulse, in percent | 0.6 | `deflicker` |
| `drift` | how far, in levels, the clip strays from the colours of its own start (see "Colour"); 0 for a clip whose picture turns into another | 4 | `correctDrift` |

On one drawn clip spoiled in known ways: noise put in with a deviation of 4.9 levels read 4.9; the clean clips read
0; gently compressed clips have `blocks` of 1.8 to 2.1, one compressed at a constant rate factor of 36 without its
own deblocking 4.9, an MPEG-4 at a quantiser of 14 96; a pulse of 3 percent read 2.7, clean clips 0.1 to 0.4.

A run is stored by its first and last frame. A source of one frame is refused: there is nothing to compare.

## The song

**A song is its file and its place on the timeline.** `song` measures a file's sound and writes `song.json`;
with that, every render lays the song under the cut from the timeline's `songStart`. Of a file with a picture only
the sound is used, and of a file with several sounds the one `audioStream` names. Setting the same sound again,
from wherever its file now lies, keeps everything recorded about it; another sound is refused unless `replace` is
set, and then starts without the beat map, sections and lyrics, which were of the other.

### The beat map

The beat map is a layer on top of the song, and nothing needs it but what reads beats: `checkTimeline` measures
each cut against the nearest beat and bar when the song has one and says `beatMap: null` when it has not,
The view `song` draws its ticks or none, and `song` and `setSongBars` refuse a song without one, naming
`song`.

`song` decodes the song with ffmpeg and tracks beats with librosa on a 10 ms grid. The sound is brought to 48 kHz
and its samples numbered from the first before anything is cut from it, so a time means the same place in the song
whatever the file's sample rate and whatever the sound's start time in the file.

A beat tracker follows one pulse of the music; it cannot hear which pulse a listener would tap or which beat starts
the bar, and it can lock onto double, half or a cross-rhythm of the true beat. So `song` returns its evidence
beside the beats: `tempoCandidates`, the strongest repeat periods of the song's onsets, and `barPhaseAccents`, the
mean low-frequency accent on the beats that would be downbeats for each possible bar start. A listener settles
both.

Tempo and bar length may change along a song, so both are lists of stretches:

- `tempos`: each `{"start", "beatsPerMinute"}` is the tempo the beats from that time on were tracked at.
  `song` tracks one stretch again at its own tempo and leaves the beats outside it untouched.
- `bars`: each `{"start", "beatsPerBar"}` says that from the beat at that time bars have that many beats, until the
  next entry. Beats before the first entry belong to no bar. `setSongBars` replaces the list; a bar of another
  length is one more entry at its first beat and another where the usual length resumes.

A song with one tempo and one bar length has one entry in each. Sections and lyric lines are entered, not detected,
and need no beats.

**Whose beats they are is part of the map.** `note` says whose count the tempo and bars are or how they were
settled, and `confirmed` whether the one whose song it is has confirmed them; `song` writes both (no note and
not confirmed unless told: a tracker's reading is nobody's judgement), `song` and `setSongBars` change
them when given them, and `setSongBars` with `confirmed` alone records a confirmation without tracking again.
Every reader of beats tells them with the beats: each song tool's result, `checkTimeline` in `beatMap` beside
its cuts (tempos, bars, note, confirmed), and the view `song` in its result and as a line under its last
row, such as "120 beats a minute, bars of 4: counted by the editor; not confirmed". A cut's distance from a beat
is a fact about that reading of the song; no tool moves a cut to a beat.

A tracker given a stretch alone loses or misplaces the beat next to its ends: it has no run-in there. So a stretch
is tracked inside a window three seconds wider at each end, holding the song's own sound there and silence beyond
the song's start and end, and the beats inside the stretch are kept. Measured on click tracks, that places the
first and last beat of a stretch exactly: with the same tempo either side, with another tempo starting or ending at
the stretch's edge, and at the song's own first and last beats. A tempo left out is estimated from the stretch
alone.

The tracker lays beats on through silence, and the beats before the first onset and after the last are no beats.
Which those are is decided here, not by librosa: a beat stands when its onset is over half as strong as the median
of the beats in the stretch, and the beats from the first that stands to the last are kept. (librosa's own rule
measures every beat against the root mean square of all, which one onset far above the rest raises until no other
beat passes. Sound that starts out of silence on the song's first sample is such an onset: a song of clicks over
steady noise a tenth of full scale lost all its beats but one to it.)

What the tracker cannot do is hear a beat that does not stand out of the sound around it. Measured on clicks of half
of full scale, 4 ms long, every half second over white noise: over noise a tenth of full scale every click is a
beat; over noise a fifth of full scale the clicks' onsets (1.6) are down among the noise's own (up to 1.4), and the
tracked beats drift off the clicks, 52 of 59 on them. `song` then returns beats that are not the song's; the
The view `song` shows it, and the song stays usable without a beat map.

The view `song` draws the waveform of a stretch in one or more rows of equal time: section names over time labels in
seconds, the waveform, and under it a grey tick at every beat and a taller white tick at every beat that starts a
bar, with a yellow line through the row where a section starts. The samples drawn in each row are checked to be the
stretch asked for.

## The timeline

A cut is `timelines/<name>.json`, `main` unless a tool names another:

```json
{
  "frameRate": "24", "width": 1920, "height": 1080, "songStart": -744, "nextShot": 8,
  "soundTracks": [], "songGain": "0", "ducking": null, "loudness": null,
  "outputs": [{"name": "vertical", "width": 1080, "height": 1920, "framing": "fill", "centreX": "960",
    "centreY": "540", "zoom": "1", "scaler": "bicubic", "quality": "16", "bitrate": null, "preset": "medium",
    "pixelFormat": "yuv420p", "soundBitrate": 256, "loudness": null}],
  "tracks": [{"name": "V1", "opacity": "1", "blend": "normal", "gain": "0",
    "colour": {"grade": null, "exposure": "0", "contrast": "1", "saturation": "1", "warmth": "0", "tint": "0", "hue": "0",
      "vibrance": "0", "highlights": "0", "shadows": "0", "curves": null, "wheels": null, "ranges": [], "lut": null},
    "look": {"blur": "0", "sharpen": "0", "glow": null, "grain": null, "vignette": null, "key": null, "clean": null},
    "entries": [
    {"shot": 3, "start": 122, "length": 60, "speed": "1.6", "inBetweens": "none",
      "takes": [{"name": "a", "source": "sc", "timeline": null, "title": null, "fill": null, "synced": false, "sourceIn": "7/240",
        "rejected": false, "note": ""}],
      "active": "a",
      "opacity": [{"frame": 0, "value": "0", "interpolation": "easeOut", "bezier": null},
        {"frame": 12, "value": "1", "interpolation": "linear", "bezier": null}],
      "blend": null,
      "transform": {"positionX": "0", "positionY": "0", "scale": "1.04", "rotation": "0", "anchorX": "0",
        "anchorY": "0", "cropLeft": "0", "cropTop": "0", "cropRight": "0", "cropBottom": "0"},
      "transition": {"fromShot": 2, "kind": "crossfade", "frames": 12, "place": "centred", "easing": "linear",
        "softness": null, "pattern": null, "outgoingHandle": "source", "incomingHandle": "source"},
      "masks": [{"shape": "ellipse", "combine": "add", "inverted": false, "space": "picture", "feather": "24",
        "centreX": "960", "centreY": "400", "width": "600", "height": "420", "rotation": "0", "points": null,
        "curved": null, "matteShot": null, "matteChannel": null}],
      "colour": {"grade": "dusk", "exposure": "0.3", "contrast": "1", "saturation": "1", "warmth": "0", "tint": "0",
        "hue": "0", "vibrance": "0", "highlights": "0", "shadows": "0", "wheels": null, "ranges": [],
        "curves": {"master": [["0", "0"], ["255", "255"]], "red": [["0", "12"], ["255", "240"]],
          "green": [["0", "0"], ["255", "255"]], "blue": [["0", "0"], ["255", "255"]], "smooth": false},
        "lut": {"file": {"root": "project", "path": "looks/tv86.cube"}, "sha256": "9f2c...", "size": 921744}},
      "look": {"blur": "0", "sharpen": "0", "glow": {"strength": "0.6", "threshold": "0.6", "radius": "30",
        "blend": "screen"}, "grain": null, "vignette": null, "key": null, "clean": null},
      "sound": null,
      "reframes": [{"output": "vertical", "centreX": "1280", "centreY": "540", "zoom": "1"}]}
  ]}]
}
```

- **Frames.** Every count of frames is in frames of the timeline's own rate. Frame 0 is the first, and frame f is on
  screen from f / frameRate seconds. The rate is exact, such as `30000/1001`, from 1 to 240; width and height are
  even, from 64 to 8192, and the frame is no larger than H.264 has a level for (8192 by 4320 fits, either way up).
  **A timeline runs for at most 20,736,000 frames**, a day at 240 frames a second: no shot ends later, and a
  keyframe's frame and `songStart` lie within that many frames of 0.
- **Shots.** A shot is a slot of whole frames on a track (`start`, `length`) filled from its active take. Shots are
  numbered once, from `nextShot`, and keep their number for life, through every move, trim and swap of takes; the
  later half of a split is a new shot. A track's shots are in order and do not overlap.
- **Tracks.** Tracks are layers, listed from the bottom. Where shots of several tracks cover a frame, they are laid
  on one another from the bottom (see "Layers"). Frames no shot covers are black in a render, and `checkTimeline`
  lists them as gaps.
- **The song.** `songStart` is the timeline frame on which the song's first sample plays, negative when the cut
  starts inside the song. The cut's sound is the mix of the song from there with whatever else the timeline plays
  (see "Sound").
- **The frame rule.** A shot's first frame shows the source time `sourceIn`, and every frame after it the source
  time of the frame before plus that frame's `speed` over the frame rate; the picture is the source frame on
  screen at that time. At one speed that is `sourceIn + k * speed / frameRate` on frame k. The rule is the same
  for a source of any frame rate and of a varying one, so it is also how a clip of another rate is conformed: a
  24 a second clip on a 30 a second timeline shows every fourth frame twice. `sourceIn` is an exact time, not a
  frame number: at a speed other than 1 it decides which source frames the shot's frames land on. See "Time" for
  speeds that change, stand still or run backwards.
- **Size.** A source of another size or shape is scaled to fit inside the frame, keeping its shape, centred: its
  fitted picture has an even width and height, so the centre falls between whole pixels. Outside its picture a
  layer is transparent, so the lowest one stands on black and an upper one shows what is below. A rotated clip and
  a clip of non-square pixels are shown at display shape.
- **Stills.** A logged still (a PNG, a JPEG: a source of one frame without sound) fills a shot of any length. Its
  one frame is on screen at every time, so every frame of the shot shows that frame, whatever the take's
  `sourceIn`, which a trim or a split moves as for any clip and which changes nothing. **A still has no head**: its
  shot is trimmed, rolled and rippled at its start as freely as at its end, and its `sourceIn` may come to lie
  before 0, where a clip has nothing. **Speed means nothing for a still, so a still's shot plays at speed 1** and
  any other is refused, as is a synced take and generated in-betweens.
- **Every number is held to what a render can carry**, in the file as in a tool's arguments, and refused beyond it
  with the limits named: a speed from -90000 to 90000, a `sourceIn` within 20,736,000 seconds of 0, and the limits
  of a transform (see "Transforms").

### Time

**A shot's speed is a keyframed value**: source seconds per second of the timeline, on each frame of the shot.
With `time(k)` the source time on the shot's frame k (0 is its first),

    time(0) = sourceIn        time(k + 1) = time(k) + speed(k) / frameRate

in exact fractions: `time(k)` is `sourceIn` plus the **sum** of the speeds of the frames 0 to k - 1, over the
frame rate. (The sum of the per-frame speeds, not an integral of the curve between keyframes: the speed on a frame
holds for that whole frame.) The same step holds before the shot's first frame and after its last, where a
transition shows frames of it beyond its own. The picture on a frame is the source frame on screen at that time.

- **One speed** (`setShotSpeed`, or `placeShot`'s `speed`): `"1"`, `"0.5"`, `"8/5"`.
- **Reverse**: a speed below 0. `sourceIn` is still the time on the shot's first frame, and the shot goes back from
  there. `reverseShot` turns a shot of one speed round in place: the speed changes sign and every take's
  `sourceIn` becomes the time its last frame showed, so the same frames show in the opposite order.
- **Freeze**: a speed of 0 holds the picture: a shot at speed 0 shows the frame on screen at `sourceIn` on every
  frame, and a stretch of a shot is held by keyframes of its speed with the value 0. `freezeFrame` holds the
  picture of one frame of a shot for a number of frames as ordinary timeline data: it splits the shot at that
  frame, moves everything from there on later, and fills the frames between with a new shot of speed 0 whose takes
  start on the source time that frame showed and whose opacity and transform are the numbers they were on that
  frame.
- **Speed ramps**: keyframes of the value `speed` (`setKeyframes`), with every interpolation a keyframed value has.
  A ramp may cross 0 and turn the shot round.
- **A time outside the clip is refused at the edit**, on whichever frame it falls: every frame's source time lies
  from 0 up to, not including, the clip's length, as it must at one speed.
- **Conform**: the rule is the same for a source of any rate, of a varying rate, of a coarse time base (AVI) and
  with open groups of pictures, forwards, backwards, held and ramped; the tests hold each to it frame by frame.
- A synced take plays at speed 1 on every frame.

The reading `shotTime` returns the speed, the exact source time and the source frame of every frame of a shot, and
The view `shotTime` shows the shot's own source picture on frames spread over it with those numbers under each.

An edit that moves a shot's first frame while its picture stays (a trim or roll of its head, the later half of a
split) moves every take's `sourceIn` by the source time the speeds of the frames it steps over add up to, and the
speed's keyframes with all the others, so every frame the shot keeps shows the picture it showed.

**In-betweens.** Where a frame's source time falls between two source frames (slow motion, or a clip on a timeline
of a higher rate), `inBetweens` says what shows:

| `inBetweens` | A frame whose time falls between two source frames shows |
|---|---|
| `none` | the source frame on screen at that time: frames repeat |
| `blend` | the two source frames either side mixed by how far between them the time lies, by ffmpeg's `minterpolate` |
| `motion` | a picture `minterpolate` makes by following what moves from one frame to the other (`mci` with bilateral motion estimation, searched by hexagons); where the two frames differ too much to be one scene (its scene detection at the threshold 10), the nearer frame instead |

**What is proven and what is not.** With `blend` and `motion` a frame whose source time is *exactly* the time a
source frame starts at still shows that source frame, and it is proven by its checksum like every other frame; so
are the frames the generator takes (the frames the shot's time passes, and up to two more either side). **Every
other frame is a generated picture, not a source frame, and nothing proves its content**: no checksum of a
source frame can. What is held by tests is that the picture is the same in whichever piece it is rendered (the
motion search used looks at the two frames alone; ffmpeg's default search carries what it found from one pair of
frames to the next, so that a picture depended on where its piece started), that a blend lies within a few levels
of the stated mix, and that a moving shape lies between its two places. `motion` can tear or smear where things
cross, appear or change shape, and has to be looked at (the view `shotTime`, the view `strip`). The reading `shotTime` and
`checkTimeline` say which frames are source frames and how many are generated. Generating needs a speed above 0 on
every frame the shot is shown on, or below 0 on every one, and a clip stored in a planar YUV or grey format
(`yuv420p` and its like, with or without alpha): the generator would convert any other by assumptions of its own
about colour. **Cost**, measured on two clips of 1920 by 1080: `motion` 0.65 s for every frame of a shot at half
speed and 1.4 s for one whose speed falls from 1 to a quarter; it goes with the source frames the shot passes,
1.3 to 2.5 s each, and is paid at the source's own size whatever the render's, so a preview or a review picture of
such a shot costs as much as the final render. `blend` costs a few hundredths of a second a frame.

### Takes

A shot holds one or more takes: alternates for the same slot. Each take names a logged source with a picture, a
clip or a still (or, in place of a source, another timeline of the project: see "A timeline as a clip"), and its
own place in it; the slot, the speed, the opacity, the blend mode and the transform belong
to the shot. So every take fills the same frames, and making another
take active moves nothing on the timeline. A take's out-point is not stored: it follows from its in-point, the
slot's length and the speed. An edit that moves a shot's first frame while its picture stays put (a trim or roll of
its head, a split) moves every take's `sourceIn` by the same source time, and the shot's keyframes, which count
from its first frame, the other way, so each alternate goes on showing the same picture, placed and faded the
same, on the same frame. `markTake` records a verdict on a take, rejected or not, with a note; a rejected take
stays on the shot and cannot be the active one.

A take has its place in one of two ways:

- `sourceIn`: the source time shown on the shot's first frame.
- `synced`: the take follows the song. Frame f shows the source at `(f - songStart) / frameRate - songOffset`, where
  `songOffset` is in the source's library entry: the song time at which the clip's first frame plays, measured by
  `measureSourceSync` or stated with `setSourceSync`. Moving the shot, or `songStart`, moves the take's place with
  it. A shot with a synced take plays at speed 1, and a synced take cannot slip.

### Where a clip sits against the song

`measureSourceSync` slides the clip's own sound along the song's and takes the place where the two are most alike.
How alike they are at a place is the product of the clip's sound and the stretch of song under it, each brought to
the same loudness: 1 for the same sound at any level, 0 for unrelated sound. Every place is tried at 8 kHz; the best
four that can be the answer and the best four that cannot, each at least 50 ms from the others, are then settled to
the sample at 48 kHz. **Best and runner-up are both the 48 kHz figures**, so a lead compares like with like.

How much of a sound lies on the other at a place is counted in the samples that have sound: a hundredth of a second
has sound when its power is within 30 dB of the whole sound's, so the silence before a take's playback starts
counts for nothing. The clip may start before the song or run past its end.

- A place **can be the answer** when at least half of the clip's sound, or half of the song's, lies on the other.
- A place with less, down to an eighth, cannot be the answer and **is still compared**: where it is as alike as the
  answer, or more, the place cannot be told from sound.

The entry gets `sync`: the song's SHA-256 and audio stream, `songOffset` (the place of the sound's first sample,
less the time by which the clip's sound starts after its first frame) and `measured`: `strength` (how alike at that
place) and `runnerUp` (how alike at the best other place). Two results are refused, each naming both places with
their numbers, and nothing is recorded: a strength under `minimumStrength` (0.2), which is not the song, and a
strength that leads the runner-up by less than `minimumLead` (0.05), which is a stretch the song repeats or a place
that cannot be the answer and is as alike. Places as alike as each other are named in the order of their offsets,
the same on every run.

`setSourceSync` records the offset that a look or a listen settles when a measurement cannot: the entry's `sync`
then has `measured: null`, which marks it as stated. A synced take whose offset holds for another song than the
project now has is refused at every use.

Measured only on synthetic sound: noise, clicks and stretches of them. How strengths and leads fall for recorded
music played back in a room is not known yet.

## The compositing engine

ffmpeg decodes, encodes, joins and mixes; every picture that is more than a plain cut is put together by an engine of this
package (`engine`): a host in C++ that computes on the graphics card through Vulkan, and kernels in Slang, one for each
kind of step (a source's pixels unpacked, a picture scaled, placed, blurred, graded, keyed, masked, blended). The host
knows nothing of shots or effects. It is handed a **scene**, a text file with a version in its first line: the buffers, the
passes in their order with the kernel, what is bound to it and where its numbers lie, and the streams of raw frames it
reads. It checks the whole of it before anything runs, works it through frame by frame, and writes the finished frames,
which ffmpeg encodes. What a scene says is decided in Python (`compositor.py`), so a new effect is a kernel and the lines
that call it. `engine.py` is all of it another program needs: it puts a scene together, feeds it from any ffmpeg runs and
arrays, and returns the frames or hands them to an encoder, and knows no timeline, shot or project.

One process of it runs for as long as the server: it is started and its card opened at the server's start, and it is then
given one scene after another, up to three at a time, by renders, previews and single pictures alike, so that none pays for a
start (a picture of one still takes 60 ms). When it dies the call that was at work says why, and the next starts another.

**What it needs.** A graphics card with Vulkan 1.2 and a driver of its own (of several cards, the one with the most memory
is used), and to have been built on this machine:

```powershell
winget install --id KhronosGroup.VulkanSDK --exact --scope machine
powershell -ExecutionPolicy Bypass -File engine\build.ps1
```

with Visual Studio 2022 and its C++ tools. It takes about two minutes and writes `engine\built`. **The server stops at
startup, naming what is missing**, without a card, without a build, or when the build was made from other sources than lie
beside it. There is no second way of making a picture that takes over: where the card is lost, reset or full in the middle
of a render, the call fails with those words and leaves no file. The same kernels are also built for the processor; that
build is a reference for the tests and nothing else calls it.

### Colour and alpha in a composite

**How a source is read.** Its stored levels become R'G'B' by the matrix and range the rule of "Colour" gives; colour stored
at half the size is brought to every pixel by the bicubic weights ffmpeg's scaler has. Its transfer curve is not looked at:
a level is taken as the level it is shown at. Alpha is read as straight, and the colour is multiplied by it on the way in,
so the colour of a transparent pixel is gone from there on.

**What the working picture is.** Red, green and blue as they are shown, 0 for black and 1 for white, **premultiplied by the
alpha beside them, in single precision**. Nothing is rounded until the frame leaves the engine, and a level may lie beyond
1 until an operation that states otherwise holds it.

**What an operation works on belongs to the operation.** A level `x` is the light `x ^ 2.2`.

| Works on | Operations |
|---|---|
| light, where `light` is `linear`; levels as they are shown, where it is `display` | what light does: blur, glow, and the resampling of a picture that a transform moves, turns or scales. (A picture without a transform is only scaled to its fitted size, by levels, exactly as in a plain cut) |
| levels as they are shown, always | opacity and fades, masks and coverage, crossfades, dips and wipes, titles, the named blend modes, colour settings, sharpening, keys, vignette, grain |

`light` is stated for the whole project (in `reelwright.json`; `linear` in a new project), and a track or a shot may state
another (`setLight`). In light, the mean of black and white is a brighter grey than halfway between their levels, as a lens
would make it: a glow spreads, a bright edge keeps its weight when the picture is made smaller. On levels, everything is
as editors and earlier formats of this one did it, darker and flatter.

**Text** is coverage: how much of a pixel a letter covers is its alpha, and it is laid on by levels whatever `light` says, so
a text is as bold on a dark picture as on a bright one. Letters are shapes the engine draws ("Titles").

**Groups.** A timeline shown as a clip is composited by itself on opaque black, and the result is one opaque layer: at half
opacity the whole of it is faded, not each of its layers. An adjustment works on the frame as the layers below it built it
and is laid back on that frame.

**What is held to 0 to 1, and where**: the result of a shot's colour settings, of a sharpening, a grain, a brightening by
the deflicker, and of the blend modes whose formula says so. A glow in light is not held, so a picture may be brighter than
white until the frame leaves.

**What leaves.** Each channel is brought into 0 to 1, turned into the render's matrix at limited range, the colour brought to
the size it is stored at by the scaler's bicubic weights, and rounded once, to the bits the encoder takes (8, or 10 for an output that
states such a `pixelFormat`), **with an ordered dither**, so that a slow gradient does not break into bands. A picture for review is rounded to 8 bits without dither.

### What "the same" means

| Of what | Is the same |
|---|---|
| The scene of a piece: every pass and every number, worked out in exact fractions and double precision | everywhere |
| The pixels of a frame, to the last bit | on one card and driver, on every run, however the cut is parted into pieces and in whatever order they are made; the card and the driver are in every key, so a new driver renders anew |
| The same between cards, and against the reference on the processor | to within a tolerance the tests state: 2 parts in 100000 for the plain kernels, 2 in 10000 for colour settings |
| What a model or a service makes (a matte, a beat map) | not at all; it is made once, kept as a file with its hash, and no render makes it again |

The frames a kernel works on may not differ by which others it is worked with: a number that chooses how something is
computed (how coarsely a wide blur is sampled, which part of a picture is at hand) follows from the frame's own numbers or
the whole shot's, never from the piece's.

## Layers

Tracks are layers from the bottom, and a frame is built from the bottom up, starting from opaque black, by the
compositing engine under the contract of "The compositing engine".

A layer on a frame is a shot that covers it. It brings:

- **Its picture's own alpha**: 1 inside the picture of a source without an alpha channel, the source's own where
  it has one (a PNG, a clip with alpha), and 0 outside the picture, where the source is of another shape than the
  frame or its transform has moved it.
- **Its opacity**: the track's times the shot's on that frame, exact. The layer's alpha on a pixel is its own alpha
  times that.
- **Its blend mode**: the shot's own, or its track's where the shot names none.

With `b` the level of the stack below, `s` the layer's level, `m` what the blend mode makes of the two (for
`normal`, `s`) and `a` the layer's alpha, the stack with the layer on it is `b * (1 - a) + m * a`. The lowest layer
blends with the black the stack starts from, which `checkTimeline` names when its mode is not `normal`.

**A layer hides everything below it** on a frame when it is laid on with `normal`, its opacity is 1, every
pixel of its source is opaque, its picture covers every pixel of the frame and it has no mask. What is hidden is not rendered and
need not be renderable: a broken take under such a layer stops nothing. Nothing else hides: a layer at an opacity of 0.999,
one moved by a pixel, or one whose source holds a pixel that is not opaque lets the layers below be rendered under
it. Whether a source is opaque is what its pixels hold, as the whole decode at logging found them (`opaque` in its
library entry), not what its format could hold: a palette PNG without a transparent colour hides, and one with
such a colour does not.

`moveTrack` changes the order of the layers. `addTrack` adds one on top.

### Blend modes

The modes work on levels as they are shown, whatever `light` says, so `multiply` and `screen` do to two pictures what
they do in an editing program. `b` is the level below and `s` the layer's, both from 0 to 1; "held" means brought into
0 to 1. The tests hold every mode to its formula over all 65536 pairs of 8-bit levels.

| Mode | Result |
|---|---|
| `normal` | `s` |
| `add` | `min(1, b + s)` |
| `average` | `(b + s) / 2` |
| `multiply` | `b * s` |
| `screen` | `1 - (1 - b) * (1 - s)` |
| `overlay` | below 1/2 of `b`: `2 * b * s`; else `1 - 2 * (1 - b) * (1 - s)` |
| `hardLight` | below 1/2 of `s`: `2 * b * s`; else `1 - 2 * (1 - b) * (1 - s)` |
| `softLight` | `b * b + 2 * s * b * (1 - b)`, held |
| `darken`, `lighten` | `min(b, s)`, `max(b, s)` |
| `difference` | the distance between `b` and `s` |
| `exclusion` | `b + s - 2 * b * s` |
| `subtract` | `max(0, b - s)` |
| `divide` | 1 for `s` = 0; else `min(1, b / s)` |
| `burn` | 0 for `s` = 0; else `max(0, 1 - (1 - b) / s)` |
| `dodge` | 1 for `s` = 1; else `min(1, b / (1 - s))` |
| `vividLight` | below 1/2 of `s`: `burn` with `2 * s` for `s`; else `dodge` with `2 * s - 1` for `s` |
| `linearLight` | `b + 2 * s - 1`, held |
| `pinLight` | below 1/2 of `s`: `min(b, 2 * s)`; else `max(b, 2 * s - 1)` |
| `hardMix` | 0 while `b + s` is below 1, else 1 |
| `reflect` | 1 for `s` = 1; else `min(1, b * b / (1 - s))` |
| `glow` | 1 for `b` = 1; else `min(1, s * s / (1 - b))` |
| `heat` | 0 for `b` = 0; else `1 - min(1, (1 - s) * (1 - s) / b)` |
| `freeze` | 0 for `s` = 0; else `1 - min(1, (1 - b) * (1 - b) / s)` |
| `negation` | 1 less the distance between `b + s` and 1 |
| `phoenix` | `min(b, s) - max(b, s) + 1` |
| `extremity` | the distance between `b + s` and 1 |
| `grainMerge`, `grainExtract` | `b + s - 1/2`, `b - s + 1/2`, held |
| `multiply128` | `(b - 1/2) * s * 255 / 32 + 1/2`, held |
| `softDifference` | for `b` above `s`: `(b - s) / (1 - s)`; else 0 for `s` = 0, else `(s - b) / s` |
| `geometric` | the square root of `b * s` |
| `harmonic` | 0 for `b` = `s` = 0; else `2 * b * s / (b + s)` |
| `hardOverlay` | 1 for `b` = 1; above 1/2 of `b`: `min(1, s / (2 - 2 * b))`; else `2 * b * s` |
| `and`, `or`, `xor` | the bits of the two levels, rounded to 8 bits, combined so |

### Keyframes

**Every value that can change over time is a keyframed value**, and there is one mechanism for all of them
(`keyframes.py`): a shot's opacity and the ten values of its transform, a track's opacity, and whatever later
gets one. A keyframed value is

- a number, as text (`"0.5"`, `"1/3"`), which it then is on every frame; or
- a list of keyframes in order of their frames, each `{"frame", "value", "interpolation", "bezier"}`.

A keyframe's `frame` is a whole frame of the timeline's rate, **counted from the first frame of what owns the
value**: from the shot's first frame for a shot's values (0 is its first frame), from the timeline's frame 0 for a
track's. It may lie before or after the owner's own frames, as a trim leaves it: such a keyframe shapes the value
inside the shot and is itself never reached. Before the first keyframe the value is the first one's; from the last
one on, the last one's.

`interpolation` says how the value leaves that keyframe for the next. Between a keyframe on frame f0 with value
v0 and the next on f1 with v1, the value on frame f is `v0 + (v1 - v0) * e(x)` with `x = (f - f0) / (f1 - f0)`,
worked out in exact fractions:

| Interpolation | e(x) |
|---|---|
| `hold` | 0: the value stays until the next keyframe's own frame |
| `linear` | x |
| `easeIn` | x * x |
| `easeOut` | 1 - (1 - x) * (1 - x) |
| `easeInOut` | x * x * (3 - 2 * x) |
| `bezier` | the cubic Bezier curve from (0, 0) to (1, 1) through the control points (x1, y1) and (x2, y2) that `bezier` holds as `[x1, y1, x2, y2]`, each from 0 to 1: the curve's y at the parameter t whose x is x. t is found by halving the range from 0 to 1 thirty-two times and taking the lower end, so it is the largest multiple of 2^-32 whose x does not pass x |

Every e runs from 0 to 1 without leaving that range, so a value never leaves the range between two keyframes (no
overshoot), and a limit that holds for the keyframes (an opacity from 0 to 1, a scale above 0) holds on every
frame. The last keyframe's interpolation is used once a later keyframe is set.

`setKeyframes` sets one keyframe, in place of the one on its frame or as one more. **Set on a value that was a
number, it makes that one keyframe the whole value**: the number is gone, so a change over time needs a keyframe
where it starts as well as where it ends. `removeKeyframes` takes one off. **`setKeyframes` without a frame makes
the value a number again**, whatever keyframes it had, and is how a value that does not change is set.
The reading `curve` returns a value's keyframes and its
exact value on every frame of a stretch, as fractions and as decimals.

An edit that moves a shot's first frame while its picture stays (a trim or roll of its head, the later half of a
split) moves the shot's keyframes the other way, so every frame keeps its values. A move of the whole shot takes
its keyframes along. A track's keyframes stay on their timeline frames whatever moves.

The engine is handed each keyframed value as the number it has on every frame of a piece, worked out here.

### Transforms

A shot's `transform` places its picture. The numbers are **pixels of the timeline's frame, x to the right and y
down**. The picture is first fitted inside the frame, centred; that is the shot without a transform.

| Value | Is | Without a transform |
|---|---|---|
| `anchorX`, `anchorY` | the anchor: a point of the fitted picture, counted from the picture's centre, from -65536 to 65536 | 0, 0: the centre |
| `scale` | the factor by which the picture is scaled about its anchor, from 1/64 to 64. **Scale 1 is the fitted picture**, whatever the source's own size | 1 |
| `rotation` | degrees by which the picture is turned about its anchor, clockwise, from -3600000 to 3600000 (ten thousand turns) | 0 |
| `positionX`, `positionY` | how far the anchor is moved from where it lay, from -65536 to 65536 | 0, 0 |
| `cropLeft`, `cropTop`, `cropRight`, `cropBottom` | pixels of the fitted picture taken off that side, before scaling and turning, from 0 to 8192 | 0 |

So a point of the fitted picture at `q` in the frame, with the anchor at `A`, is shown at
`A + position + turned(scale * (q - A))`. All ten are keyframed values.

**A shot whose transform values all hold "without a transform", on every keyframe, is not resampled**: its source
is scaled to its fitted size once, by the bicubic weights ffmpeg's scaler has, and placed on whole pixels. Any other shot is
resampled, on all of its frames, by one stated rule:

- The source is scaled once, by the same scaler, to the size the fitted picture has **at the largest value among
  the shot's scale keyframes**, so that no frame of the shot enlarges it further and a push-in on a still larger
  than the frame is drawn from the still's own pixels. A picture that would be larger than 16384 pixels a side is
  refused when the scale is set.
- Every pixel of the frame takes **the bilinear mean of the four pixels of that picture around the point the
  transform maps the pixel's centre back to**, a mean of light or of levels as `light` says ("The compositing engine").
  On whole pixels that is a copy; half a pixel across, the mean of two neighbours.
- Beyond an edge of the picture the colour at the edge goes on and **the alpha falls to 0 over one pixel of that
  picture**: an edge on whole pixels is sharp, one between pixels soft. The mean is one of premultiplied pixels, so what
  colour a transparent pixel holds is never seen.
- **Crop is taken off the picture's alpha before it is resampled**, pixel by pixel of that picture: a pixel whose
  centre lies inside what crop leaves keeps its alpha, one whose centre lies up to a pixel beyond the crop's line
  keeps the share of it that is left of that pixel (half a pixel beyond: half), and one further
  out none. So a crop on whole pixels is sharp, one between pixels soft, and at the crop's line the picture's own
  colour goes on, at the alpha that is left: what crop took off is not replaced by the colour at the line. A crop
  that leaves nothing shows nothing.

**How exact it is.** The tests hold every pixel of every frame of a keyframed move to the exact bilinear mean, rounded
once. **Motion is smooth at steps far below a pixel**: a soft mark moved a tenth of a pixel a frame is found, on every
frame, within 0.02 pixels of where the keyframes have it, and under a push-in from 1 to 1.25 within 0.05 (it is drawn
from a picture scaled up once), with no step from frame to frame beyond that. Frames where a shot scaled up elsewhere is
small are drawn from the larger picture by the same bilinear rule, without a filter for the reduction; a shot that goes
from 1 to 4 shows that as shimmer at its small end.

**A picture under a pixel across can fall between the pixels.** A pixel takes the picture at its centre, so a
picture scaled or cropped so small that, with the pixel around it over which its alpha falls, no pixel's centre
lies in it, draws nothing on that frame; a quarter of a pixel further on it may reach a centre and show.
`checkTimeline` lists such frames under `unseen` as `betweenPixels`.

**Only the part of the scaled picture that a piece's frames take pixels from is scaled and resampled.** Every pixel's
place lies between the places the frame's four corner pixels are taken at, and the part reaches two pixels further. So a
frame at four times the size costs what a frame costs and not sixteen. The part is the whole picture's, level for level.

**A shot whose transform changes is cut into pieces of at most 96 frames**, counted from its first frame, so that a
change of one keyframe renders the frames about it and not the whole shot. **It is
also cut where the part of the scaled picture that the frame takes has halved or doubled in area since the piece
began**, counted from the same frames: a piece is resampled from the part all its frames take between them, so a
push from 1 to 4 in one piece would cost on every frame what its first frame costs. A transform that stays the
same over a piece costs nothing of the kind and cuts nothing. The cuts change no pixel, and `checkTimeline` and the
contact sheet show such a shot as the one stretch it is.

A frame on which a resampled shot's transform happens to be none shows the pixels of a shot without a transform,
as long as its largest scale is 1.

`animateFraming` writes a push-in, a pull-out or a pan as ordinary keyframes: two each of `scale`, `positionX` and
`positionY`, so that the frame shows one framing on one frame of the shot and another on a later one. A framing is
`[left, top, width]`, a rectangle of the frame as the shot lies in it without a transform, its height following
from the frame's shape: `[0, 0, 1920]` is all of a 1920 wide frame, `[480, 270, 960]` its middle at twice the size.
Scale and position then move by the interpolation given, so every point of the picture moves on a straight line.

A draft or a picture at a smaller width places everything as the full size does, at its own scale.

**What it costs.** At 1920 by 1080 on a Quadro RTX 4000 the engine takes 8 to 13 ms for a frame of three layers with a blur,
a glow and an adjustment; decoding the clips and encoding the frame take more than that.

### Masks

**A shot's masks say where its picture shows.** They are data on the shot (`masks`), drawn again from the numbers
at every render, and go into the key of every piece the shot is in. A mask is a share from 0 to 1 for every pixel
of the frame, and the layer's alpha on a pixel is its own alpha times what its masks leave there, before its opacity. **A masked shot hides nothing below it.**

| `shape` | Is given by |
|---|---|
| `rectangle`, `ellipse` | `centreX`, `centreY`, `width`, `height` and `rotation`, the degrees it is turned clockwise about its centre |
| `outline` | `points`, three to 64 of `{"x", "y"}`, joined in order into a closed shape: by straight lines, or with `curved` by the closed Catmull-Rom curve through them, each span drawn as 8 straight sides. Inside is decided by the even-odd rule |
| `matte` | `matteShot`, another shot of the timeline, and `matteChannel`, `brightness` or `alpha` |

**Every number of a drawn shape is in pixels of the timeline's frame**, x to the right and y down from the frame's
top left corner, **and is a keyframed value**: `setKeyframes` names them `mask1.centreX`, `mask1.centreY`,
`mask1.width`, `mask1.height`, `mask1.rotation`, `mask1.feather`, and `mask1.x1`, `mask1.y1`, `mask1.x2` ... for
the points of an outline, the first number being the mask's place among the shot's masks, from 1. They count frames
from the shot's first, and an edit that moves the shot's head keeps them on their frames like every other
keyframe.

**The share of a drawn shape** on a pixel follows from the distance `d` of the pixel's centre inside the shape's
line, negative outside, in the mask's own pixels:

    share = hold(1/2 + d / max(feather, pixel))        hold: brought into 0 to 1

`pixel` is the width of one of the render's pixels in the mask's pixels: 1 at the timeline's size for a shot that
is not scaled, 3 in a draft a third as wide. So **the edge goes from nothing to all over `feather` pixels, half of
them either side of the shape's line**, and a shape without feather has an edge one pixel of the render wide: sharp
where its line lies on whole pixels, soft between them, as a crop is. For a rectangle `d` is the distance to the
nearest side inside it and the distance to the rectangle outside it, so a feathered corner is round. For an ellipse
with half axes a and b and a point (u, v) from its centre, `d = k * (1 - k) / hypot(u / a^2, v / b^2)` with
`k = hypot(u / a, v / b)`: the distance itself for a circle, and near the line for any ellipse. For an outline it is
the distance to the nearest of its sides. A rectangle or an ellipse of no width or no height covers nothing.

**`space` says whether a mask moves with its shot.** `picture`: the mask is drawn on the shot as it lies in the
frame without its transform and goes through the transform with the picture: it moves, scales and turns with it,
and its feather scales too. `frame`: the mask stays where it is drawn, whatever the shot's transform. For a shot
without a transform the two are the same.

**A matte is another shot's picture used as a mask**: the shot `matteShot` as its transform places it in the frame
on that frame, whatever its opacity and its blend mode. `alpha` takes its alpha; `brightness` takes
`0.2126 * red + 0.7152 * green + 0.0722 * blue` times its alpha, so black takes away
and white shows. A matte from a logged source or from another timeline is that source placed as a shot on a track
of its own; **an opacity of 0 keeps the matte itself off the screen** (`checkTimeline` then lists it under `unseen`,
which is what it is). On frames where the matte's shot does not lie, the matte is black. A matte's shot has no
matte of its own and no transition at either end, and the timeline file cannot hold it otherwise: an edit that
removes it or gives it a transition is refused until the mask is taken off.

**Several masks are combined in the order they are listed.** With `M` what the masks before left and `m` the
mask's own share (1 less it for an `inverted` mask):

| `combine` | What is left | Before the first mask, `M` is |
|---|---|---|
| `add` | `max(M, m)` | 0: nothing |
| `subtract` | `min(M, 1 - m)` | 1: everything |
| `intersect` | `min(M, m)` | 1: everything |

A shot whose drawn masks change from frame to frame is cut into pieces of at most 96 frames, counted from its
first, as one whose transform moves is. The shot that is a matte is drawn
with every piece of the shot it is the matte of, and cuts it where its own source turns round or its transform
moves.

`setMask` sets, replaces (`mask`: its number) or takes off (`shape: none`) one mask. The view `mask` shows a shot's
masks on a frame; the view `layers` shows a masked layer as it is laid on, the checkerboard showing through what its
masks take away, and labels it `masked`; `checkTimeline` lists under `masked` the shots that have masks and, per
matte, the frames on which the matte's shot does not lie.

**Painting something out** is a patch: a copy of the shot on a track above it that shows only inside a soft
shape. `patchShot` does it in one call: the copy has the shot's takes, speed, transform and opacity, lies on the
shot's frames or on `firstFrame` to `lastFrame` of them, and has one mask, a `rectangle` or `ellipse` in the space
`frame` with a feather of a quarter of its smaller side unless one is given. What shows inside it:

- `takenFrom`: the point of the frame whose surroundings are laid on the shape's centre. The copy is the shot moved
  by the centre less that point, so sky from beside a mark covers the mark, on every frame from the same distance
  away, and moves as the shot's picture moves.
- `heldFrame`: a frame of the timeline whose picture the copy holds (speed 0): the place as it was before the mark
  appeared, for a shot whose camera stands still.
- `replaces`: patches of the shot from earlier calls, removed in the same edit: a patch is tried again with
  another size, feather, source or path by one call. The view `strip` with `step` and `region` shows the place close
  up on many frames at once, before and after.
- `centreAtEnd`: the shape's centre goes evenly from `centre` on the patch's first frame to there on its last, for
  a mark that drifts.
- `motion`: a motion track of the shot's clip (see "Motion tracks") that the shape follows instead: `centre` is
  where it lies on the patch's first frame, and from there it moves as the tracked mark moves, a keyframe a frame.
- `mirrored`: a second copy, taken from the point opposite `takenFrom` across the centre, is laid over the first
  at half its opacity: the place is filled with the mean of its two sides, which is right for a sky that grows
  evenly lighter across it, where one side alone leaves a darker or lighter spot. Its opacity can be set
  afterwards to weigh the two sides otherwise.

The patch goes on `track`, or on the track just above the shot's where that has the frames free, else on a new
track put there (`patch1`, `patch2`). It is an ordinary shot: its mask is `mask1`, `setKeyframes` moves it,
`setMask` adds a second mask (a `subtract` outline keeps the patch off something in front of the mark), and
`removeShot` takes it away. A patch does not follow a transition of the shot it lies on: over a transition's
frames it shows at its own opacity.

### Motion tracks

**A motion track is where a thing in a clip lies on each of the clip's frames**, measured with OpenCV by
`trackMotion` and kept with the source, in `motion/<source>.json`. It is kept with the source and not with a shot
because it is a measurement of the clip's own pixels, as the clip's analysis is: every shot, take and timeline that
shows the clip uses the same track, and no edit of a shot (a slip, a trim, another speed, a transform) changes it.
The file states the content it was measured on (SHA-256 and size); tracks of a clip that was logged again from other
content are refused.

```json
{"measuredFrom": {"sha256": "...", "size": 1234567}, "tracks": {"moon": {"kind": "point", "startFrame": 40,
  "size": 41, "against": "start", "errorLimit": "1", "leastConfidence": "0.6",
  "frames": [{"frame": 38, "points": [["351.204", "224.87"]], "error": "0.012", "confidence": "0.991"}],
  "lostBefore": {"frame": 37, "reason": "its confidence, 0.41, is under the least of 0.6: ..."}, "lostAfter":
null}}}
```

**Coordinates** are pixels of the source's upright picture at its display size, x to the right and y down from the
top left corner, a pixel's centre half a pixel in, kept to a thousandth of a pixel; the view `sourceFrame` with `grid`
shows them. **The frames are the proven frames:** a track is measured on frames decoded as every picture of a source
is, each proven by its timestamp and by the checksum it was logged with before a pixel of it is used, so frame n of
a track is the frame n every render proves.

- **A point track** (`point`, with `size`) follows the square of `size` pixels about a point by pyramidal
  Lucas-Kanade optical flow on the frames' brightness. Give the size of the thing or less: a square that holds the
  thing and its background follows neither.
- **A plane track** (`corners`, four points going round a flat thing) finds up to 400 corner features inside the
  corners on the start frame, follows them the same way, and fits a homography to where they went (RANSAC, 2
  pixels); the corners go with it. A thing with fewer than 12 such features is refused.
- `against` is `start` or `previous`. **Against the start frame** every frame's place is matched against the start
  frame's own pixels, from where the frame before had it (a plane's picture is first brought back by the motion
  found so far, its turn and scale undone): errors do not add up, and a thing that changes its look is lost.
  **Against the previous frame** each frame is matched against the one before: a thing that turns or changes is
  followed, and errors add up.
- **Every frame has an error and a confidence.** A point's error is how far, in pixels, the match comes back from
  where it started when it is followed back the other way; its confidence is how alike the square about it is to the
  start frame's square (normalised cross-correlation, 1 for alike). A plane's error is the root mean square
  distance, in pixels, of its agreeing features from where the fitted homography puts them; its confidence is the
  share of the followed features that agree.
- **A lost track ends; it never drifts on.** From the start frame the clip is followed forwards to `lastFrame` and
  backwards to `firstFrame`. The track ends on the first frame whose error is above `errorLimit` (1 pixel), whose
  confidence is under `leastConfidence` (0.6 for a point, 0.5 for a plane), where the flow finds no match, where a
  point leaves the picture or a plane keeps fewer than 12 features, and says so as `lostBefore` or `lostAfter` with
  the frame and the reason.

On clips drawn with a known motion (a marked square on a curved path between pixels; a marked plane that moves,
turns by 19.5 degrees and grows by 15.6 percent over 40 frames) a point track lies within 0.1 pixel of the path on
every frame, against either, and a plane's corners within 0.2 pixel against the start frame; against the previous
frame the same plane's corners were 2.1 pixels out after 39 frames.

**The picture** (`trackMotion` returns it, and makes it again for a kept track when called without `frame`): frames
spread over the track, each whole with the point's cross or the plane's outline drawn on it, and under each the
place close up, labelled with its frame, error and confidence. A frame on which the track was lost is the last tile
at that end, in red with the reason, so a lost track is seen in the stills.

**Following a track** is `followMotion`: it writes the track into a shot as ordinary keyframes, one a frame, linear
between them. The track is mapped into the timeline's frame through the shot that shows the clip (`ofShot`, the shot
itself unless named): the source frame that shot shows on each frame of the timeline, where its fitted picture lies,
and its transform. So a shot that plays its clip faster, backwards or from another start, moved or scaled, still has
the tracked thing where the render shows it. What follows is `value`:

| `value` | Keyframes written |
|---|---|
| `transform` | the shot's `positionX` and `positionY`, so its picture (a title, a layer over the clip) moves with the thing; for a plane also `scale` and `rotation` |
| `mask<N>` | the centre of a rectangle or an ellipse in the space `frame`, or every point of an outline; for a plane also a shape's `width`, `height` and `rotation` |
| `reframe.<output>` | the centre of the shot's reframe for an output: a vertical version's window follows its subject |

**On the first frame followed the value keeps what it held; on every later frame it is moved as the thing moved
since**: by a point's displacement, or for a plane by the similarity (a move, a turn and one scale) that fits its
four corners best in the least squares sense. So the mask, title or layer is placed by eye on the first frame, with
whatever offset from the tracked thing it should keep, and the track carries it. **A corner pin is not carried**: a
shot's transform is a position, one scale and a rotation, so a plane's perspective is left out, and
`cornersFromTheFit` in the result says how many pixels the corners lie from the similarity at worst. (A corner pin
would take eight keyframed corner values on a shot, and the layout, which works out what part of a
picture a frame takes, what a layer covers and where a mask lies from an affine placement, redone for a projective
one.) The frames followed are those both shots lie on, or `firstFrame` to `lastFrame`; **a frame on which the clip's
frame is not in the track is refused**, with the frames the track does reach. The value's earlier keyframes are
replaced; results tell long keyframe lists in short, and the reading `curve` has every frame.

`patchShot` with `motion` is the first user: the patch's shape follows the mark it covers, where `centreAtEnd` could
only go evenly from one place to another.

### Stabilizing

**A stabilized shot is data**: `stabilizeShot` writes onto the shot the run of its clip's frames that is steadied
and the settings, and every render steadies the clip's own frames again with ffmpeg's vidstab. No steadied file is
ever made, and the added camera shake (`shakeShot`) is a different thing, keyframes of a shot's transform.

```json
"stabilize": {"firstFrame": 8, "lastFrame": 96, "shakiness": 5, "accuracy": 15, "smoothing": 10, "edges": "zoom",
"zoom": "0"}
```

- **The run** is the frames of the clip, `firstFrame` to `lastFrame`, that are steadied as one: the camera's path is
  smoothed over exactly those frames, and the one zoom that hides the edges is found over them. `stabilizeShot`
  takes the frames the shot shows (those its transitions show of it among them) unless a run is given. The shot
  shows the steadied frame wherever it showed the clip's: at any speed, backwards, held, split, trimmed inwards,
  slipped within the run, or as a patch of itself. **An edit that would have the shot show a frame outside its run
  is refused** until `stabilizeShot` sets the run again (with the shot alone it keeps the settings).
- **Detection is derived data, kept in the cache.** `vidstabdetect` measures how each frame of the whole clip moved
  against the one before (`shakiness` 5 and `accuracy` 15 unless given; its stepsize 6 and contrast 0.25). The
  result is a text file in `cache/stabilize/`, named by a hash of the clip's content, its stream, the two settings,
  the rule's number and ffmpeg's version: one for all shots of the clip, measured again whenever it is missing,
  never a source. A test holds that two detections of one clip are the same file byte for byte.
- **The frame proof comes before the transform**, as before every effect. Detection reads the whole clip with every
  frame proven by its logged checksum. For a piece, the clip's frames from the run's first to the last the piece
  needs are handed to `vidstabtransform` in the clip's order, each proven by its checksum before it is moved; the
  frames the piece shows are picked from what comes out and held to their timestamps, since a moved picture has no
  checksum to hold. The filter smooths the path and finds the zoom over the whole run before its first frame, so **a
  steadied frame is the same picture whichever piece shows it** (a test compares them level for level, and across a
  split).
- **Smoothing** is a Gaussian kernel over `smoothing` frames either side (10 unless given); 0 holds the camera where
  it was on the run's first frame. Each frame is moved, turned and scaled by the difference between the camera's
  path and the smoothed one, sampled bicubic.
- **The edges.** A moved frame does not cover its own frame. `edges` `zoom`, the usual one, enlarges the picture
  once for the whole run, by the least that hides the missing edge on all but the most extreme frames (vidstab's
  optimal static zoom): **no border moves in the picture and none is black**. `keep` leaves the picture its size and
  has vidstab fill what is uncovered from the picture's own edge and the frames before, which smears where the
  camera moves. `zoom` (a number, -50 to 50) is a further enlargement in percent. vidstab's black border is not
  offered: on ffmpeg 9.1 it gave the same pictures as keep for moves of a few pixels, not a black edge.
- **Pixels.** vidstab works on the clip's stored pixels before anything is converted: a clip in a format it takes
  (`yuv420p`, `yuv422p`, `yuv444p`, `yuv410p`, `yuv411p`, `yuv440p`, `gray`, `rgb24`, `bgr24`) is handed over as it
  is, another R'G'B' format of 8 bits without alpha is repacked as `rgb24`, which moves no level, and any other is
  refused, since ffmpeg would convert it by assumptions of its own.
- A stabilized shot has one take and no generated in-betweens; a still is refused; and no motion track is followed
  through a stabilized shot, since the transform vidstab applies stays inside it.

**What it measures and shows.** `stabilizeShot` returns the shot's motion before and after, measured apart from
vidstab: up to 300 corner features of each of the shot's frames are followed into the next by optical flow (OpenCV),
and the median of where they went is the frame's move, in pixels of the timeline's frame. `meanMove` and
`largestMove` are how far a frame lies from the one before, and `meanJolt` how much that move changes from frame to
frame, which is the shake itself (an even pan moves and does not jolt). With `measure` nothing is written: the shot
is measured as it is, and as the settings given would make it, which is how a clip is judged before it is touched.
The picture has the camera's path across and down on top, as the clip has it in red and steadied in green, and under
it frames spread over the shot as they are and steadied, every tile under the same fixed grid.

On a still scene drawn jumping by up to 3 pixels either way on every frame (a mean of 2.96 pixels from frame to
frame), encoded as a camera's H.264 file, the measure reads 2.97 pixels before and 0.35 after, the largest move
0.54: **under half a pixel in the mean and under one at most**, which a test holds. vidstab measures a frame's move
in whole pixels, so about a third of a pixel stays.

### Mattes from a segmentation model

**`segmentSource` cuts a thing out of a clip**: the thing is named on one frame by points on it, points beside it
(`excluded`) and, or, a box round it; SAM 2.1 follows it through the clip forwards and backwards; and the result is
a **matte**, a grey clip that is white where the thing is, which `setMask` with `matteSource` makes a shot's mask.

**This part is optional.** It needs PyTorch, torchvision and the transformers library, which are not requirements of
the server: they are the extra `segmentation` of `pyproject.toml`, and without them the tool stops with the line
that installs them. From this folder, for a machine with an NVIDIA card:

```powershell
.venv\Scripts\python.exe -m pip install --only-binary=:all: --index-url https://download.pytorch.org/whl/cu135 --extra-index-url https://pypi.org/simple -e ".[segmentation]"
```

That is about 2.5 GB of wheels (PyTorch 2.16.0 with CUDA 13.5 and its libraries) and 3.8 GB installed. The model's
weights are fetched once from the Hugging Face hub, without an account, into **this machine's models folder,
`%LOCALAPPDATA%\reelwright\models`**, never into a project or the repository: 156 MB for `tiny`
(`facebook/sam2.1-hiera-tiny`), 184 MB for `small`, 324 MB for `basePlus`, 898 MB for `large`; code (transformers,
Apache-2.0; PyTorch, BSD) and weights (Apache-2.0) are free to use. The model runs on the graphics card where
PyTorch can use one, in 16-bit floats, else on the processor in 32-bit; the result says which (`device`).

- **The frames are the proven frames.** The clip's frames from `firstFrame` to `lastFrame` are decoded as every
  picture of a source is, each proven by its timestamp and the checksum it was logged with, at their display size or
  with the longer side brought to 1024 pixels, the size the model looks at them at anyway.
- **The matte** is white inside the model's line and black outside, with an edge one pixel wide: for the model's
  belief at a pixel (above 0 where it takes the thing to be) and the slope of that belief from pixel to pixel, the
  level is round(255 * hold(1/2 + belief / slope)); 128 is on the line. It has every frame of the clip, at the
  clip's size and frame rate, black outside the frames followed, and is written without loss (FFV1, grey) to
  `mattes/<name>.mkv` in the project.
- **It is media, logged like any clip**: `mattes/` is derived (it keeps itself out of git), and the matte is the
  source named `matte`, known by its content from then on, so the key and the proof of every piece that uses it
  hold. A model's result is not the same bit for bit on another machine or card: the logged content is what a
  project holds to. Its description states the clip, the model and the prompts it was made from, which is what makes
  it again (`replace`) where the file is gone.
- **Using it.** `setMask` with shape `matte` and `matteSource` lays the matte clip as a shot of its own on a track
  above, over the masked shot's frames, with that shot's speed, place in its source and transform and with the
  opacity 0 (so it is drawn for the shot and not seen), and makes it the shot's matte in the same edit. Since the
  matte has the clip's frames one for one, it lies on the thing on every frame, however the shot is retimed or
  transformed at the time. `inverted` keeps everything but the thing. A shot that is synced or stabilized takes no
  matte this way.
- **A matte from any other tool** goes the same way: a grey clip with the clip's frames one for one at its size,
  logged with `logSource`, is looked at with `segmentSource` without `frame` and used with `matteSource`. A clip of
  other frames or another size is refused.

**The picture** (`segmentSource` returns it): frames spread over the stretch, each with the matte's line drawn on
it, and under each what the matte keeps of the frame over a checkerboard, labelled with the share of the picture
kept. The result also names the frames on which the thing was not found.

On a clip drawn with a marked square 32 pixels wide on a curved path over a busy still background, one point on the
square on one frame gave a matte that covers the square with an overlap (the share of square and matte together that
both cover) of 0.94 at least over 48 frames; a test holds 0.9. On this machine's Quadro RTX 4000, 48 frames of that
clip took 8 s with the model loaded (the first call of a process loads it, about 2 s from the folder).

### A shot of one colour

**A take may show one colour in place of a source** (`fill`, `#RRGGBB`; `placeShot` with `colour`): every pixel of
the frame, opaque, on every frame of the shot. White to end on, black under a title, a flash: the shot is a layer
like any other, so it fades by its opacity, takes masks, a blend mode, a transform and a look, hides what is below
it where it is opaque, and comes in from the shot before it by a transition. The colour's levels reach the
composite as they are written. Such a shot has one take, the speed 1 and no sound, and the reading `shots` says `colour`
for what it shows.

### Titles

**A title is a shot whose picture is text.** Its take names no source: it holds a `title`, and the shot is a layer
like any other, with its track and slot, opacity, transform, masks, colour settings, blend mode and transitions,
and every edit a shot takes (move, trim, split, remove). The picture is the timeline's frame, transparent wherever
nothing is drawn, so a title hides nothing below it.

```json
{"name": "a", "source": null, "timeline": null, "synced": false, "sourceIn": "0", "rejected": false, "note": "",
  "title": {"text": "EXAMPLE\na second line", "style": "project",
    "font": null, "size": "120", "colour": null, "outline": null, "outlineColour": null,
    "shadowX": null, "shadowY": null, "shadowBlur": null, "shadowOpacity": null, "shadowColour": null,
    "boxPadding": null, "boxOpacity": "0.4", "boxColour": null,
    "x": "960", "y": "540", "width": "1728", "align": "centre", "verticalAlign": "middle",
    "layouts": [{"output": "vertical", "x": null, "y": "700", "width": null, "scale": "0.8"}], "lyricLine": null}}
```

**One look for a project's text.** How text looks is said once, as a **text style** of the project
(`textStyles.json`, `setTextStyle`): a font, the letters' colour, an outline, a shadow and a box. Every title names
a style (`style`), and whatever it holds null for is its style's: the title above takes everything from the style
`project` but its box's opacity, which it states itself. So a title and the lyric lines share one look without
anything being copied, one `setTextStyle` call restyles every text that follows the style, in every timeline and
every output, and a title's own value (`setTitle` with `colour`, `font` and so on) stands over the style for that
title alone until `follow` hands it back.

**A style's lengths are shares of the text's size**, so one style serves a large title and a small caption:
`outline`, `shadowX`, `shadowY`, `shadowBlur` and `boxPadding` of a style are multiplied by the title's `size`, on
every frame where the size is keyframed, and become the pixels the sections below speak of. Colours, opacities and
the font are the style's as they are. A title's own `outline` and so on are pixels.

```json
{"styles": {"project": {"font": {"family": "Georgia", "bold": true, "italic": false, "file": null},
  "colour": "#F2ECDD", "outline": "1/16", "outlineColour": "#000000", "shadowX": "1/24", "shadowY": "1/24",
  "shadowBlur": "1/16", "shadowOpacity": "0.6", "shadowColour": "#000000",
  "boxPadding": "0.25", "boxOpacity": "0", "boxColour": "#000000"}}}
```

**The style `project` always exists**, and is the one new titles and `placeLyrics` take. Until it is set it is
this, chosen to read on dark and on bright pictures and to look like a decision: **Franklin Gothic Medium in a
warm white (`#F5F0E6`), a thin outline that is nearly black (a twenty-fourth of the size, `#14110F`), and a soft
black shadow straight below the letters** (an eighteenth of the size down, blurred by a ninth, at 0.7), without a
box. `setTextStyle` with another name makes a further style, which starts as the project's own is; `remove` takes
one off once no title names it, and for `project` puts the built-in look back. A style is set only as it can be
drawn: its font must be one this machine has, with a glyph for every character of the titles that take it. A
title that names a style the project lacks cannot be placed, and one whose style was taken out of the file by
hand is named by `checkTimeline` and stops a render. A style holds no place and no size: where a text stands and
how large it is belong to the title, and `placeLyrics` gives all the lines theirs in one call.

**How text is drawn.** HarfBuzz lays the letters of a line out (its kerning, its ligatures, its marks) and gives their
outlines (`textOutlines.py`), and the engine draws those as shapes at whatever size they are shown: the box, over it the
shadow (the letters with their outline, moved by the offset and blurred), then the outlines, then the letters. **Nothing in a
text is syntax**: an apostrophe, a quote, a colon, a percent sign, a backslash and a brace are drawn as they are. **Nothing is
rounded to whole pixels**: a size that is keyframed grows evenly, a title scaled up by its shot is drawn at that size, and a
pixel an edge crosses is covered by exactly the share it covers.

**Which characters.** `text` is 1 to 2000 characters in at most 40 lines parted by line feeds. Every character that
has a picture is allowed and drawn: punctuation of every kind, accented and non-Latin letters. A tab, a carriage
return and other control or format characters are refused, having none. **A character the font has no glyph for is
refused** with the character named, for an empty box would stand in its place. Scripts that need more than that (text that runs right to left in a line of
text that runs left to right) were not looked at.

**Fonts.** `font` names a family of this machine's fonts, `bold` and `italic` choosing among its four faces; the
machine's fonts are read from Windows' font folder and the user's own (the name table and style of each file's
first face). Every Windows 11 has Arial, Arial Black, Bahnschrift, Calibri, Cambria, Candara, Comic Sans MS,
Consolas, Constantia, Corbel, Courier New, Franklin Gothic Medium, Georgia, Impact, Lucida Console, Segoe UI,
Tahoma, Times New Roman, Trebuchet MS and Verdana, among others. **A family the machine does not have is refused, with the families it
has**; no other font is put in its place. `fontFile` names a `.ttf`, `.otf` or `.ttc` file in the project or under a
media root instead; it is known by its content (SHA-256 and size) from then on, which is the same on every machine,
and a file that holds other content stops a render. Of a collection (`.ttc`) the first face is used.

**Where it lies.** `x` and `y` are a point of the timeline's frame in its pixels from the top left corner. The
lines stand under one another, each as tall as its font says (ascent plus descent at that size) **whatever letters
it holds**, so lines of different words stand at one height. `align` (`left`, `centre`, `right`) says which of the
lines' ends, or their middle, lies on `x`, and lines them up with one another; `verticalAlign` (`top`, `middle`,
`bottom`) whether the first line's top, the lines' middle or the last line's bottom lies on `y`. The box is the lines' rectangle grown by `boxPadding` on every side. The view `frame` with
`grid` shows where a point lies.

**Lines that break themselves.** `width` is the widest a line may be, in pixels of the timeline's frame (nine tenths
of the frame's width for a new title; null, which `setTitle` takes as `"0"`, for lines that are never broken). A
line that is wider is broken between words, **after punctuation where that is within reason, and else at the
balanced break**:

- A line's width is that of its words, each as its letters are laid out, with a space between each two.
- The line is put into **the fewest lines** that hold it with none wider than `width`. A word wider than the width
  by itself stands on a line of its own.
- **The balanced break** is, of all the ways to do that, the one whose widest line is narrowest.
- A break **after punctuation** is worth 2 after the end of a sentence (a word that ends in `.`, `!`, `?` or an
  ellipsis) and 1 after the end of a clause (`,`, `;`, `:` or a dash); closing quotes and brackets after the mark
  are not counted.
- **Within reason is exactly this:** among the ways in which no line is narrower than half the widest line of the
  balanced break, the one whose breaks are worth most together is taken, and of several worth the same the one whose
  widest line is narrowest. Where no such way has a break after punctuation, the balanced break is taken. Of ways
  equal in all of this, the one whose earlier lines hold more words.

So "You do not ask it. You take it," breaks into "You do not ask it." and "You take it," where a line filled as far
as the width goes would have ended in "You"; and "No, we will never bow down" breaks into "No, we will" and "never
bow down", the comma being no place to break: "No," alone is narrower than half of the balanced break's wider line.
The space at a break is not drawn. A line feed in the text always starts a line, a no-break space (U+00A0) is drawn
as a space and is no place to break, and a size that is keyframed breaks the lines as its largest keyframe needs.

**Text is laid out again in every output.** A render of the timeline as itself lays a title out in the timeline's
frame, by the numbers above. A render of one of the timeline's outputs (see "Outputs") lays the same title out
again in **that output's own frame, after the output's window has been taken out of the picture**: no window ever
crops or shrinks a text, and one timeline carries the text of every output. With W by H the timeline's frame and
w by h the output's:

| Of the title | In the output |
|---|---|
| the point `x`, `y` | `x * w / W`, `y * h / H`: the same share of the way across and down the frame |
| `width` | `width * w / W`: the same share of the frame's width |
| `size`, `outline`, `shadowX`, `shadowY`, `shadowBlur`, `boxPadding` | times `h / H`: the letters keep their share of the frame's height |
| the line breaks | made again, for that size and that width |

So a caption whose last line stands a tenth of the height above the bottom edge of a 1920 by 1080 frame stands a
tenth above the bottom edge of a 1080 by 1920 output, 1.78 times as large, in as many lines as nine tenths of that
frame's width hold. **A title may have a layout of its own for an output** (`layouts`; `setTitle` with `shot` and
`output`): `x`, `y` and `width` there are pixels of the output's frame and stand in for what the rule gives, and
`scale` multiplies the size and the other lengths there; what a layout leaves null follows the rule. `placeLyrics`
takes `outputs`, one such layout per output for every line it places. Removing an output takes the layouts for it
along.

Since the text comes after the window, **in an output the titles are the top layers**: they are laid on the
output's frame in the order of their tracks, and a render of an output is refused, with the shots and frames named,
where a shot that is no title lies above a title, or where a title is masked by or comes in by a transition from a
picture. The timeline's own render keeps its order of layers whatever it is. A text that has to lie inside the
picture (under a grade's grain, behind a foreground) is a timeline shown as a clip of another (see "A timeline as
a clip"): there it is picture, and a window crops it. A title used as another shot's matte is drawn as the
timeline's frame has it, being part of that shot's picture. What else a title's shot holds follows the title into
the output's frame: every place and distance along the frame takes the same share of the output's frame, across
by `w / W` and down by `h / H` (the shot's position, anchor and crop, where its masks lie and how wide and high
they are), and the sizes of what is drawn are multiplied by `h / H` like the title's own (a mask's feather, a
blur's and a glow's radius, a grain's size, for the shot and for its track); scale, rotation, opacity, colour
settings and blend mode are no lengths and stay.

**A text that does not fit is named, never dropped.** `checkTimeline` lists every title under `titles` with where
its drawing reaches in the timeline's frame (`ink`), whether it reaches an edge of the frame
(`reachesFrameEdge`, which is where a text too large for the frame is cut off), its `lines` where its width broke
them, and under `outputs` the same for each output, in that output's pixels and with the lines as they break
there. Under `outputs` of the check itself, `textProblems` holds what a render of an output would stop at.
The view `outputs` shows one frame in every output's frame side by side, and the view `title` with `output` a title
across its life in one output's frame.

**What size means.** `size` is the font's size in pixels of the timeline's frame: the height of its em square, of
which capital letters fill about seven tenths, so a size of 108 on a frame 1080 high has capitals about 7 percent
of the frame's height. `outline` is the outline's width, `shadowX`, `shadowY` the shadow's offset and `shadowBlur`
the standard deviation of its blur, all in those pixels.

**Keyframes.** `size`, and `outline`, `shadowX`, `shadowY`, `shadowBlur`, `shadowOpacity`, `boxPadding` and
`boxOpacity` where the title states them itself, are keyframed values (`setKeyframes` with `title.size` and so on),
counted from the shot's first frame; one that the title leaves to its style is refused there with the reason,
since it follows the size already.

`setTitle` places a title (with `track`, `start` or `atSongTime`, and `length`) or changes one (with `shot`; what
is left out stays). Left to itself a new title takes the style `project`, is a twelfth of the frame's height in
size, stands in the middle of the frame, and breaks its lines at nine tenths of the frame's width.
`fadeIn` and `fadeOut` write keyframes of the shot's opacity: on frame j of a fade of n frames the opacity is
(j + 1) / (n + 1), so the shot's first and last frame already show the title.

**Lyric lines in one call.** `placeLyrics` places the lines `setSongLyrics` recorded as titles on a track: a
line's first frame is the frame that starts nearest its start in the song, through the timeline's `songStart`, and
its last the frame before the one that starts nearest its end. `lead` and `hold` show a line earlier and longer, up
to where the next one comes in; `fadeIn` and `fadeOut` (3 frames each unless given) fade each; `style` holds any
of `setTitle`'s names that every line then states itself, `textStyle` the style they take (`project` unless
named, the titles' own), and `outputs` a layout of their own per output for all the lines. Left to itself a
caption is an eighteenth of the frame's height in size, centred, its lines broken at nine tenths of the frame's
width, its last line's bottom a tenth of the frame's height above the bottom edge. Each title records its
line as `lyricLine`, which is how the next `placeLyrics` on that track finds the titles to replace; titles placed
any other way stay, and the placed ones are ordinary shots to move, trim, restyle or remove; `remove` takes all
of a track's lyric lines away in one call and leaves its other titles. A line that would lie
wholly before frame 0 is left out and named. The result tells the titles in short, as `placedLines` (line, shot,
first frame, frames) and `replacedShots`: each in full is over a thousand characters, and the reading `shots` has that.

The view `title` shows a title across its life. A title whose font this machine lacks is named under `titles` of
`checkTimeline` with the reason, and under `sourceProblems` nothing, a title having no source.

**Text that moves by its parts.** `animateText` has the letters, words or lines of a title arrive one after another by a
motion's name (`fade`, `rise`, `drop`, `pop`, `typewriter`, `words`, `spin`, `assemble`, `write`), leave by one, sway, and take
a colour as they are sung; every number of a motion can be stated beside its name. `animateLyrics` does that for every title
`placeLyrics` placed. `sung` runs through each word from the moment it is sung to the moment it ends, by the times
`workOnSound` `alignLyrics` measured and wrote into the song map beside the lines; a line without such times is coloured
evenly, by the lengths of its words, and named under `wordTimesGuessed`.

### Drawings

A shot may show a drawing (`placeDrawing`, `setShape`): shapes in the order they are laid on one another, transparent
elsewhere, drawn anew at every size (`drawings.py`, `vectorPaths.py`). A shape is a path through points, straight or curved,
open or closed, or a rectangle, an ellipse, a star or a polygon; filled with a colour or a gradient, stroked by a line whose
width differs from point to point and may taper; shown inside another shape alone where `inside` names one. Its numbers are
keyframed as `drawing.<shape>.x` and so on; `trimStart` and `trimEnd`, the share of the line that is there, let a line draw
itself.

### Effects

Beyond its colour and its looks a shot, a track or an adjustment has a list of effects, worked through in order (`setEffect`;
`layerEffects.py` says what each is, `effectPasses.py` how it is made). Each has a kind, numbers that are keyframed as
`effect1.amount`, 1 being its place in the list, options that are not, and a space: `picture`, before the shot's transform, so
that it goes along with the picture, or `frame`, after its colour and looks. The kind alone gives a usual one.

| Kinds | |
|---|---|
| `softness`, `halation`, `rays`, `aberration`, `filmGrain`, `celGrain` | what lenses and film do: a soft veil over what is darker, the red rim of bright things, light streaming out of them, colours parting towards the corners, soft clumps of grain, or the fine grain of a photographed cel |
| `defocus`, `motionStreak`, `trails` | an even disc of blur, a smear along a line, the frames before left behind |
| `displace`, `wave`, `twirl`, `bulge`, `lens` | the picture bent, by another shot's brightness or a drawn turbulence, by waves, about a point, as a wide lens bends it; past its edge it goes on as in a mirror, or with `edges` `empty` ends |
| `corners` | the picture's four corners pinned to four points |
| `pins` | a still bent a little where it is one flat picture, for hair, cloth, breathing or a tilt of the head: a mesh over what is not transparent, carried by its pins as rigidly as it can be, that holds together loosely across ink lines (`pinnedMesh.py`) |
| `behind` | the picture painted over from around where a part cut out of it was (`partPicture` sets it) |

In light, the light of `halation`, `rays` and a glow shines out over what lies around a title, a drawing or a cut-out layer. An
adjustment's effects work in the frame. `stylize` writes a look of several parts as ordinary colour settings and effects:
`anime1988`, hand-painted cels on 35 mm film, `cel1986`, which leaves colours and blacks as they are drawn and adds what a photographed
cel measures, `celGlow` for a copy of a fire's or a light's layer under it, and `dreamy`.

`lightFrom` has the light of another shot fall on one: what is lit gives it back by its own colour, more the nearer it is, and
its edges towards the light catch a rim.

### Links, depth, the camera and the shutter

`linkShot` has a shot's position, scale and rotation, and its parent's, carry another along. `setDepth` stands a shot so many
pixels behind the frame's plane before the timeline's camera (`setCamera`), and tilts it; at the camera's rest it looks as
before, and when the camera moves what is near moves more. The camera has a place, a direction, a zoom, a depth that is sharp and
an aperture, keyframed as `camera.x` and so on. Depth is for layers that were made as layers: a flat picture cut apart along a rough
outline (`partPicture`) shows it, for its edges are cut and what was behind them is smeared. Where the camera looks past the edge
of what is painted, `checkTimeline` names the frames and the edge. The order of layers stays that of the tracks, whatever
their depths. `setShutter` smears a shot by what its transform, its links and the camera do while the shutter is open, meaned
over 32 moments. `holdPictures` holds each picture for two or three frames while the rest goes on frame by frame. `sceneSpace.py`
holds the arithmetic.

### Expressions

A value may follow a line of arithmetic instead of keyframes, or on top of them (`setExpression`): `value * (1 + 0.04 *
pulse(beat()))` pushes in on every beat, `shot(12).positionX` is another shot's value on the same frame. The language is a small
one of its own (`expressions.py` lists it); it knows no clock, no file, no unseeded chance and no memory of the frame before, so
a frame is the same however the cut is parted. An edit is refused where an expression cannot be worked out on every frame, or
leaves what its value may be, with the frame and what it gave.

### Sound

**The cut's sound is a mix**: the song, the shots of the sound tracks, and the own sound of picture shots that
have it turned on. It is data like the picture: every render mixes it again from the original files, and it is
kept in the cache under a hash of everything that decides its samples.

- **Sound tracks** (`soundTracks`) stand beside the picture tracks (`addTrack` with `kind: sound`). Their shots are
  shots like any other, placed, moved, trimmed, slipped, split and removed by the same tools and numbered with the
  same numbers; each plays the sound of a logged source (a sound file, or a clip, of which only the sound is used)
  and shows nothing, so it has no opacity, transform, masks or colour of its own. A shot ripples with `ripple: all`
  like the picture shots. A source without sound, or of more than two channels, is refused there, and so is a shot
  that would run past its source's sound.
- **A picture shot's own sound** is off until `setSound` turns it on. It then **follows its picture by the same
  time rule**: the sample on which the shot's first frame starts plays the source's sound at the source time that
  frame shows, and from there sample for sample, through every trim, slip, split and move. **A shot at another speed keeps its
  sound**: `retime` says how, `keepPitch` (stretched at its own pitch, in grains laid over one another where they go on from
  each other best) or `withPitch` (its pitch goes along, as a tape's does, and backwards too); where a speed goes to 0 its
  sound goes out. `pitch` moves any sound by semitones at the same length. `freezeFrame` leaves the held frames silent, the
  sound stopping before them and going on after. A title, an adjustment and a shot that shows a timeline have no sound. A
  patch (`patchShot`) is picture only. A shot's sound plays whether or not its picture reaches the screen.
- **The mix's clock.** The mix runs at the song's sample rate (48000 Hz in a project without a song), in two
  channels, and counts its samples from the song's first: **frame f starts on sample floor((f - songStart) * rate /
  frameRate)**, a whole sample, rounded down. A stretch of the cut is the samples from its first frame's to its
  end's, so a stretch rendered alone carries the samples the whole cut carries there.
- **Where a sound starts.** With q the sample of a source's sound at the source time on a shot's first frame,
  rounded down, **the mix's sample on which that frame starts plays the source's sample q**, and each later sample
  the next. The tests place known samples and find each on its exact sample of the mix. Sound of another rate
  than the mix's is first brought to it whole by ffmpeg's resampler, and q counts its samples then. Sound of one
  channel is laid on both sides at its level; sound of two is taken as it is. Of a clip whose sound stream starts
  later or ends earlier than its picture, there is silence where the stream, by what was logged of it, has nothing,
  and `checkTimeline` and the view `mix` give the frames of the shot that hold none of it (`framesWithoutSound`). A
  stream that decodes to fewer samples than it was logged with is refused, on a picture track as on a sound track.

**What is done to a sound.** A shot, a track, the song and the whole mix each have a row of filters (`filterSound`), worked in
order: a shot's on its sound before its gain, a track's on the sum of its shots before the track's gain, the mix's on the
sum of all.

| Filter | Does |
|---|---|
| `highPass`, `lowPass` | takes away below or above a frequency, 12, 24 or 48 decibels an octave |
| `lowShelf`, `highShelf`, `bell` | an equalizer's bands |
| `notch` | one tone and, with `harmonics`, its overtones: a mains hum |
| `denoise` | a steady noise, learnt from the source's quietest parts or from a stretch that is nothing else |
| `declick`, `declip` | clicks drawn over from what surrounds them; peaks a recording cut off drawn anew |
| `gate`, `expander` | what is quiet made silent, or quieter |
| `compressor`, `limiter`, `deEsser` | what is loud held; no true peak over a ceiling; hissing consonants alone |
| `echo`, `drive`, `gain`, `width` | repeats, a soft overload, louder or quieter at that place in the row, how far left and right lie apart |

**Every number of a filter is a keyframed value**, as `filter1.frequency` of a shot or a track, `songFilter1.gain`,
`mixFilter1.threshold`, and so are gain, pan and pitch: **a sound's keyframes may lie at any time**, 12.5 as well as 12, and
between two the value moves on every sample.

**A stretch rendered alone is the same stretch of the whole cut, sample for sample.** A filter remembers what came before, a
stretched sound is laid together from its start, a limiter looks ahead: so what has a memory is always worked over the whole
of its sound (the shot, the track, the cut) and the stretch cut out of that.

**A long cut takes no more memory than a short one.** Sounds are worked on in pieces of eleven seconds that hand on what a
filter remembers, and what comes of them is kept in memory up to 44 seconds a sound and in temporary files of this machine
beyond that, about 1.4 GB for an hour of each sound held; they go when the server ends or others need the room.

**An echo rings on past its shot**, over whatever comes there, until it is 60 decibels down, 30 seconds have passed or the cut
ends; the setting `ring` at 0 has it stop with the shot. The shot's fades go into such an echo, not over it.

**Whole jobs in one operation**, each of which writes ordinary settings that can be changed afterwards: `cleanVoice` measures a
recording and puts on what it needs; `voiceOverMusic` has the music go down only while the voice is heard, by as much as
the measuring asks for, and opens it where words are understood; `soundAs` makes a sound a phone's, a radio's, a megaphone's or
one from behind a door, by how loud it was measured; `levelClips` brings clips to one loudness; `drawLevel` draws a gain by a rule: going with another sound,
holding a level, or dipping at words. **How any of it sounds, no measurement says**: the view `sound` shows a sound before and
after as waveform and spectrum with its loudness, and someone has to listen.

**Levels.** Every sample of a sound is multiplied by

- `10 ^ ((the shot's gain + its track's gain) / 20)`: **gains are decibels**, from -96 to 24, 0 leaving the sound
  as it is, and keyframed values (`gain` of a shot or a track; `songGain` with neither). A gain's value on a frame holds on
  the sample that frame starts on.
- its **pan**, from -1 (left) to 1 (right): a sound of one channel moves at the same power, one of two has the side it leaves
  taken down.
- its **fades**: `fadeIn` frames over which the level rises evenly from 0 on the shot's first sample to 1, and
  `fadeOut` frames over which it falls evenly to 0 at the shot's end; together at most the shot's length.
- where the shot comes in or goes out by a transition, **the transition's share. A crossfade between two sound
  shots that touch is `setTransition` with `crossfade` on the later one**, as between pictures: with x going
  evenly from 0 on the transition's first sample to 1 at its end and p the transition's easing of x, the incoming
  sound is multiplied by `sqrt(p)` and the outgoing one by `sqrt(1 - p)`. The two powers add up to one (an
  equal-power crossfade), which holds the loudness of two unlike sounds. Each sound goes on beyond its own frames
  over the transition, which its source must have sound for. **A transition between two picture shots does the
  same to their own sound**, whatever its kind; where a handle holds a shot's edge frame, that shot's sound is not
  there beyond its own frames.

**Ducking** (`ducking`; `setMix`). What is ducked, the song or tracks (`duck`), goes down by `amount` decibels (12 unless
given) under the tracks named. By `shots`, under every shot with sound there, whatever is heard in it; by `level`, only while
those tracks are heard over a `threshold`; in a pause the ducked sound comes up only where it can stay up for a second. It falls there evenly, in decibels, over the `fall` frames
**before** (a quarter of a second unless given), so that it is already down when the sound starts, and rises over the `rise`
frames after it (half a second). Where several such places are near one another the deepest counts.

**Loudness.** `setMix` with `loudness` gives the timeline a target in LUFS with a true peak limit (`truePeak`, -1 unless given).
**The whole cut's mix is measured by ffmpeg's `ebur128` and brought to the target**: by one gain, and where that would lift true
peaks over the limit, a limiter takes down those peaks alone, the gain being raised until the measured loudness is the
target, within a tenth. A mix a limiter cannot bring there is told as such. Every render tells what was done under
`encoding.normalising`: the gain, how far the limiter went at most and for what share of the time, and the loudness and true
peak that follow; a mix too quiet or too short to be measured is left as it is. A stretch of the cut is the whole cut's.

**How it is made.** ffmpeg decodes each sound and brings it to the mix's rate; the samples are multiplied by their
levels and added up here, in double precision; ffmpeg encodes the sum (AAC, 256 kbit/s) once, and the picture is
joined to it as before. Without a loudness target or a limiter among the mix's filters nothing limits the sum: **where it goes
beyond full scale the encoded sound is cut off there**, which `checkTimeline` and the view `mix` name.

`checkTimeline` reports under `sound`: `shots`, every shot with sound in the stretch with its peak as mixed and,
where it is `silent`, why (**its source has no sound stream**, which a picture shot with its sound on may have, or
every sample of it is zero); `problems`, the takes of sound shots that cannot play (**a shot that runs past its
source's sound**, as after its source was logged again from a shorter file), which a render stops at with the same
words; `peak`, the mix's peak before any loudness gain, and `framesOverFullScale`, **the frames in which the sum
lies beyond full scale**.

The view `mix` draws the mix: a row for each sound track, for each picture track with shots whose own sound is on,
for the song and, last, for the mix as it is rendered, all over the same frames, with frame numbers and seconds on
top. A row shows the peak of its samples under each column as a bar about its middle (red beyond full scale), the
level the sound was multiplied by as a yellow line, where a fade, a crossfade and the song's ducking show as
shapes, and a white line where each shot starts; its labels name each shot with its gain and fades, each row's
peak, and the mix's loudness and true peak.

### Colour

**Colour settings are data** on a shot, on a track, and on an adjustment layer; a render works them out from the
numbers every time, and they go into the key of every piece they touch. All of it happens where the layers are
laid on one another, on R'G'B' levels as they are shown, whatever `light` says. **The formulas stand by themselves** in `colourFormulas.py`, in double precision and knowing nothing of what
carries them out on a picture; `testColourFormulas.py` holds them to numbers worked out by hand. With `x` a channel's
level over 255 and `y = 0.2126 * red + 0.7152 * green + 0.0722 * blue`, the settings apply **in this order, and nothing
is cut off between the steps**:

| Setting | Range, and what changes nothing | Does |
|---|---|---|
| `curves` | `master`, `red`, `green`, `blue`: each 2 to 64 points `[in, out]` in levels 0 to 255, in rising order of `in`; null for none | a channel goes through its own curve and then through `master`: the points joined by straight lines, or with `smooth` by the monotone cubic through them (Fritsch and Carlson), which makes no hump the points have not; flat before the first and after the last |
| `warmth` w | -4 to 4; 0 | red `* 2^(w / 4)` and blue `* 2^(-w / 4)`: at 1, red gains 19 percent and blue loses 16 |
| `tint` t | -4 to 4; 0 | green `* 2^(-t / 4)`, red and blue `* 2^(t / 8)`: towards magenta, below 0 towards green |
| `exposure` e | -8 to 8; 0 | every channel `* 2^(e / 2.2)`: e stops of light for levels with a gamma of 2.2 |
| `shadows` s, `highlights` h | -1 to 1; 0 | the colour `* y' / y`, with `y' = y + 0.9 s y (1 - y)^2` below white, and above the middle, with `u = 2 (y - 1/2)`, for h below 0 `1/2 + u / (2 (1 - h u))`, which brings back what lies at and beyond white, for h above 0 `1/2 + u (1 + h u / 2) / 2` |
| `contrast` c | 0 to 8; 1 | `1/2 + (x - 1/2) * c` |
| `lift`, `gamma`, `gain` | each for red, green and blue: -1 to 1 and 0; 0.1 to 10 and 1; 0 to 8 and 1 | `max(0, gain * (x + lift * (1 - x))) ^ (1 / gamma)`: lift moves the dark end and leaves white, gain the bright end and leaves black, gamma the middle; three unlike numbers are a colour in the shadows, the middle or the highlights |
| `hue` d | -180 to 180; 0 | the colour difference (Cb, Cr by BT.709) turned by d degrees at the same `y` |
| `saturation` s | 0 to 8; 1 | `y + (x - y) * s` |
| `vibrance` v | -1 to 4; 0 | `y + (x - y) * (1 + v * (1 - S))` with `S = (max - min) / max` of the three channels: what is pale takes the most of it |
| `ranges` | up to 16; none | one range of colour changed alone, see below |
| | | the result is brought into 0 to 1 |
| `lut` | a `.cube` file; null for none | the file's table: a 1D table (`LUT_1D_SIZE`) works on each channel alone, a 3D table (`LUT_3D_SIZE`, up to 129 a side) on the three together, the colour taken between the table's entries by straight lines (trilinear for 3D), over the input range the file states (`DOMAIN_MIN`, `DOMAIN_MAX`, or `LUT_3D_INPUT_RANGE`; 0 to 1 otherwise) |

Every number is a **keyframed value** (`setKeyframes` with its name on a shot or a track: `exposure`, `tint`, a wheel's
channel as `gain.red` once the shot has wheels, a range's as `range1.exposure`); curves, a range's bounds and the table
are not.

**One range of colour alone** (`setColourRange`): skin, a sky, one costume. A range is the colours whose hue lies within
`hueWidth` degrees about `hue`, whose saturation `S` and whose brightness `y` lie between two bounds each. Its weight is
the product of three windows, each 1 inside its bounds and falling to 0 by `3 z^2 - 2 z^3` over `softness` beyond them
(of 180 degrees for the hue). What lies in it is changed by an exposure, a warmth, a tint, a turn of its hue and a
saturation of its own: `x + weight * (changed - x)`. `at` lays a new range about the colour picked at a point of the
shot (40 degrees of hue, 0.3 either way of the other two). The call returns the picture of its **matte**, white for
what is wholly changed, beside the shot with everything else in grey. A range knows colours and no places: a mask on an
adjustment parts two things of one colour.

**Named grades** (`setGrade`, in `grades.json`): a shot's settings kept under a name. A shot or a track takes one with
`setColour` `grade`: it *names* the grade, whose settings apply before its own, so a grade kept anew under its name
regrades everything that names it, in every timeline, and the pieces concerned are rendered again. A grade has no
keyframes and names no other. `cube` writes it as a `.cube` file (a 3D table of 33 entries a channel) for other
programs.

**Balancing a shot** is one argument of `setColour`: `greyAt` names a place that should be grey, and `balance` finds
grey by measurement, as the twentieth of the shot's pixels with the least colour, judged again after each of eight
corrections. Either sets the gain that makes it grey at its own brightness. A place that would need a channel more
than doubled is no grey with a cast, and a picture whose palest part holds more than 30 percent of colour has no grey to
go by: both are refused.

**Where settings apply.**

- **A shot's** change its own picture, once it is placed and before its masks and opacity.
- **A track's** change the picture of every shot on the track, after the shot's own. Its keyframes count frames of
  the timeline.
- **An adjustment** is a shot with no picture of its own (`placeShot` with `adjustment: true`; in the file, a take
  that names neither a source nor a timeline). **Its settings apply to the frame as the layers below it have built
  it**, over its frames: that frame, put through the settings, is laid back on itself where the adjustment's masks
  leave it, at its opacity and by its blend mode. So an adjustment with a soft ellipse grades inside the ellipse,
  one at opacity 0.5 goes half way, and a fade of its opacity fades the grade in. It hides nothing, has the speed 1
  and takes no transform, no transition, no second take and no pictures between frames; it cannot be a matte.

**How a picture gets its colour.** The engine's kernel `grade` works the formulas out on every pixel, in single
precision; the tests hold it to `colourFormulas.py` to a 5000th of the way from black to white. A curve is held as 4096
steps joined by straight lines. Settings that follow one another (a grade, a shot's own, its track's) are a pass each,
with nothing rounded between them, and settings that change nothing are not applied at all. A shot whose numbers change
from frame to frame is cut into pieces of at most 96 frames, like one whose masks move.

**A table file is media.** `setColour` takes the full path of a `.cube` file in the project or under a media root
and records the root and path with the file's SHA-256 and size, and the hash goes into the cache key. A file that
later holds other content, or is gone, stops a render with the reason, and `checkTimeline` lists it under
`mediaProblems`. A final render reads it whole like every source.

**Matching one shot's colour to another's is a measurement.** `matchColour` measures `shot` and `toShot` and
writes curves into `shot`'s settings, in place of whatever settings it had, where `setColour` reads and changes
them like any others.

- **What is measured**: the shot's picture as its transform places it in the frame, every pixel weighed by the
  alpha it is laid on with, so **a masked shot is measured through its mask**; on `frames` frames spread evenly
  over each shot (5), or on the one `frame` and `toFrame` named; inside the rectangles `region` and `toRegion` of
  the frame where given. `shot` is measured without its own settings, `toShot` with them, neither with its track's
  (two shots of one track get the same from it). The pictures are measured 480 pixels wide.
- **`mean`**: per channel every level is moved by `toMean - mean`. The safe match from a region that holds a
  narrow range of levels (a patch of grass, of sky): such a region's spread says little about the rest of the
  frame, and a line fitted to it is wrong away from it.
- **`meanAndSpread`** (taken when no method is named): per channel the straight line that gives the shot the mean
  and the standard deviation of `toShot`: `out = toMean + (in - mean) * toSpread / spread`, its slope held from
  1/16 to 16, written as the two points where the line leaves the levels 0 to 255.
- **`quantiles`**: per channel the curve through the points (the shot's level, `toShot`'s level) below which 1, 5,
  10, 25, 50, 75, 90, 95 and 99 percent of each picture's pixels lie, carried on to 0 and 255 by the slope of its
  last two points: a histogram match, which also follows a different tone curve.
- **`tone`**: the line of `meanAndSpread` worked out once, from the two pictures' brightness (0.2126 red + 0.7152
  green + 0.0722 blue), and written for red, green and blue alike: the shot gets `toShot`'s lightness and contrast
  and keeps its own colour balance. The match for pictures of different places, as where a painted still meets a
  clip: a per-channel match there tints what is grey (measured on a sample cut: a cavern still against the
  hilltop clip turned its stone pink by `meanAndSpread` and stayed grey by `tone`).
- **`measure`**: writes nothing. Both shots are measured as they render now, `shot` with its own settings, and
  `asItRenders` holds the shot's mean, spread and distance from `toShot`: the look before a match (the `measured`
  picture shows whether the two regions hold the same thing) and the check after one.
- **What it returns**: `reference`, `before` and `after`, each with the mean and spread per channel, and
  **`distance`: how far the shot's colours are from `toShot`'s, in levels**: per channel the mean distance between
  the levels below which the same share of each picture's pixels lies, measured at 256 shares (the earth mover's
  distance between the channel's two histograms), and the mean of the three. `after` is measured from the shot as
  it then renders. And the curves written, and **`measured`: a picture of the first frame measured of each shot,
  cut to its region, side by side**, to see that the two measures were taken from the same things.

A match brings two *measured distributions* together, and that is all it knows. Two shots of the same things, lit
and rendered differently, are brought to each other by it. **Two shots of different things are not made alike by
it, and a whole-frame match between them changes colours that were right**: a close-up and a wide shot of one
scene differ in their statistics because they hold other shares of sky and cloak. There `region` and `toRegion`,
on something both shots hold, measure the scene and not the framing, and a wrong pair of regions gives a wrong
match: the `measured` picture shows what each region held. The curves are per channel, so they cannot turn one hue into another where the two differ by more than
that (a daylight sky into a dusk one).

**A whole track** is matched to one shot in one call (`track` in place of `shot`), each shot by itself, with every
one's distance before and after.

**Drift inside one clip** (`correctDrift`) is what no single match can mend: a generated clip starts on its style and
slides away from it. The clip's 16 by 9 tiles of mean colour (the ones its pulse is measured from) are each held, on
every frame, against themselves at the clip's start, and per channel the straight line that most tiles agree on is
taken (Tukey's biweight), so a figure that enters or an arm that moves is left out. **Where fewer than half the tiles
agree on a line to within 8 levels the picture itself has changed** (a light that floods it, a camera that has
travelled on): such frames say nothing and are named, and a shot with more of them than not is refused. Along the clip
the correction is straight between knots about 24 frames apart, 2 to 9 of them, fitted to the frames that agree, so a
flash bends nothing and it cannot pulse. It is written as keyframes of `lift` and `gain`, a line `a x + b` on a channel
being the gain `a + b` and the lift `b / (a + b)`. A `still` (a style frame) or `toShot` brings the clip's start to that
picture by one more line, from the brightness alone (`tone`) or per channel. `analyseSource` gives a clip's `drift` in
levels, from 4 on worth correcting. A drift put into a clip (the contrast down by 18 percent, 14 levels lifted, warmer)
measured 11.4 levels and 0.4 after the correction; seven sample clips measure 1.1 to 3.3 but for one, which a light
floods and which is refused.

The view `colour` is the picture to judge by: the shot without and with its own settings between the last frame of
the shot before it on its track and the first frame of the one after, each labelled with the mean and the spread
of its red, green and blue. With `scopes` a row for each scope named, drawn here from the tile's own pixels: `waveform`
(every pixel's brightness upwards over the picture's width), `parade` (the same of red, green and blue side by side),
`histogram`, and `vectorscope` (hue as direction, colourfulness as distance, the six full colours boxed at three
quarters, and the line that skin of every lightness lies about). Its result gives the distance to each neighbour without and with the settings.

### Looks

**A look is data** on a shot, on a track, and on an adjustment layer (`setLook`): a blur, a sharpening, a glow,
film grain, a vignette, and a key that takes a colour or a brightness out of the picture. One call with the look's
name alone sets numbers that make it look like itself on the timeline it is on (`setLook(shot, look="glow")`);
whatever is named replaces those, and what a look already holds stays (a blur's amount and its keyframes too);
`off` takes a look off, and is refused where there is none of that kind to take. A shot's looks change its own picture, a
track's change the picture of every shot on it after the shot's own, and an adjustment's change the frame as the
layers below it built it, where its masks leave it and at its opacity: grain and a vignette over a whole stretch
of a cut are one adjustment shot above it.

A layer's picture goes through **the cleaning of its clip, the key, the colour settings, then blur, sharpen, glow, vignette and grain** (the
shot's looks and then its track's), and after them through its masks and its opacity. Lengths are **pixels of the timeline's
frame**, scaled with a render of another size. Each number is a keyframed value (`setKeyframes` with the name in
the table and a shot or a track; a shot's keyframes count its own frames, a track's the timeline's) and takes
hold on its own frame. Levels run from 0 to 1, and `hold` below brings a number into that. Blur and glow work on light or
on levels as `light` says ("The compositing engine"); the others on levels always.

| Look | Numbers (what `setLook` takes them by; what they are when left out) | Definition |
|---|---|---|
| `blur` | `blur` (`amount`; a sixtieth of the frame's height) 0 to 256 | a Gaussian blur of that standard deviation, summed out to four of it. Beyond the frame's edge the edge pixel goes on. A layer that does not fill the frame goes soft at its edge without a dark rim |
| `sharpen` | `sharpen` (`amount`; 0.5) 0 to 8 | `hold(level + sharpen * (level - blurred))`, `blurred` being the picture blurred by a 720th of the frame's height |
| `glow` | `glow.strength` (`amount`; 0.6) 0 to 4, `glow.threshold` (`threshold`; 0.6) 0 to 0.99, `glow.radius` (`radius`; a thirty-sixth of the frame's height) 0 to 256, `blend` screen or add (screen) | in light: a pixel gives off `strength * light * x * x * (3 - 2 * x)` with `x = hold((its brightest channel - threshold) / (1 - threshold))`, that is blurred by `radius` and added to the picture's light, and `blend` changes nothing. On levels: `bright = hold(strength * (level - threshold) / (1 - threshold))`, blurred by `radius`, is laid back by screen, `1 - (1 - level) * (1 - glow)`, or by add, `min(1, level + glow)`. In light a glow shines out over what lies around its layer; on levels it stays inside the layer's alpha |
| `vignette` | `vignette.amount` (`amount`; 0.4) 0 to 1, `vignette.radius` (`radius`; 0.8) 0 to 2, `vignette.softness` (`softness`; 0.6) 0.01 to 2 | each channel is multiplied by `1 - amount * x * x * (3 - 2 * x)`, with `d` the distance of a pixel's centre from the frame's centre, across and down each as a share of half the frame, over `sqrt(2)` (0 at the centre, 1 in the corners) and `x = hold((d - radius) / softness + 1/2)` |
| `grain` | `grain.amount` (`amount`; 3.7) 0 to 64, `size` 1 to 64 (1 at 1080 lines), `seed` (1) | each channel is `hold(level + g / 255)`, `g = round(amount * n)` held to -128 to 127: one field for red, green and blue, so the grain is in the brightness. The seed rule follows |
| `chromaKey` | `colour` (#00FF00) or `colourAt`, `key.tolerance` (`tolerance`) 0.001 to 1, `key.softness` (`softness`) 0 to 1, `key.despill` (`despill`; 1, or 0 for a colour with more red than green and blue) 0 to 1 | with Cb and Cr by the BT.709 matrix and `d = sqrt(((Cb - keyCb)^2 + (Cr - keyCr)^2) / 2)` meaned over the pixel and its eight neighbours, the share kept is `hold((d - tolerance) / softness)` (softness 0: all where `d` is above tolerance, else nothing). Brightness plays no part, so an unevenly lit screen keys as one. What stays then has the key's colour taken out: for a key with more green than blue, `green - despill * max(0, green - (red + blue) / 2)`, for one with more blue the same of blue; a key with more red than either takes no despill |
| `lumaKey` | `colour` (#000000: the dark goes; #FFFFFF takes the bright), `key.tolerance` (0.1), `key.softness` (0.1) | with `b` how far the pixel's brightness lies beyond `tolerance` from the colour's, either way: nothing is kept where it does not, and `hold(b / softness)` where it does |

**A chroma key's usual tolerance and softness follow from its colour.** The distance the key measures is one in
the colour plane, where a dark or a pale colour lies near grey: pure green lies 0.42 from grey, the dark blue of a
drawn night sky 0.16. A fixed tolerance that suits green would take every grey with that sky. So a new key's
tolerance is 0.36 and its softness 0.24 of how far its colour lies from grey (0.152 and 0.101 for #00FF00), and a
colour nearer than 0.03 to grey is refused for a chroma key. `colourAt` takes the colour from the shot's own
picture in place of a guess: `[x, y]`, a point of the frame read off the view `frame` with `grid`, gives the mean of
the 16 by 16 pixels about it on the shot's middle frame (`[x, y, frame]` on another), in the picture as placed,
before key, colour settings and looks, and the result names it as `pickedColour`. With it one call keys a
background out: `setLook(shot, look="chromaKey", colourAt=["100", "100"])`.

**A key becomes part of the layer's alpha**: what it keeps is multiplied in like a mask's,
before the colour settings, so a key composes with masks, opacity, blend modes and transitions, and a keyed shot
hides nothing below it. A track's key keys every shot on it. An adjustment has no picture of its own to key.

**The grain of a frame is the same in every render, piece and picture.** The timeline's frame is divided into
cells of `size` pixels, `ceil(width / size)` across and `ceil(height / size)` down. For frame `f` of the timeline
and a grain of seed `s`, numpy's PCG64 generator, seeded with the two numbers `(s, f)`, puts out one number of 64
bits a cell, row by row, and a cell's `n` is the sum of that number's four parts of 16 bits, less its mean
(131070), over its deviation (37837.2...): mean 0, deviation 1, near a normal curve, and unrelated between
neighbouring cells and frames. A pixel of a render takes the cell its centre lies in, so a draft shows a sample of
the final's grain, not another grain. Nothing else enters: not where a piece starts, not the size of the render, not
what was rendered before. A shot with grain is cut into pieces of at most 96 frames, the grain being handed to
the engine a plane a frame.

The usual amount is a measurement. Some earlier test cuts carry noise that measures 3.0 levels against their
source clips in the stored brightness of the middle of the frame, unrelated between neighbouring pixels (0.05) and
frames. A final render of the same frames under a grain of 3.7 measures 3.05 the same way (the encoder takes about
a fifth of a grain off), so 3.7 is what `grain` alone gives. Those cuts' noise is also in their colour planes (2.7
levels in the stored U), which a grain in the brightness is not: the same render measures 1.05 there.

**A camera shake is keyframes** (`shakeShot`), not a look: it writes a shot's `positionX`, `positionY` and
`rotation`, on top of whatever those held, so a push-in stays a push-in and every keyframe tool works on the
result. Knot `j` of a shake lies on frame `firstFrame + j * period` of the shot, and one on `lastFrame`; at a knot
each of the three values is out by its reach (`amount` pixels, a 120th of the frame's height unless given, and
`rotation` degrees, 0.25) times a number from -1 to 1: the first four bytes of the SHA-256 of the text `reelwright
shake <seed> <x, y or turn> <j>`, as a whole number, modulo 2001, less 1000, over 1000. Between two knots a value
goes from one to the other by `easeInOut`; a shake that starts or ends inside its shot does so at rest. A value
that was a number gets a keyframe a knot, one that was keyframed a keyframe on every frame (what it held there
plus the shake). With `cover`, which is taken unless refused, the shot's scale is multiplied by the factor, in
thousandths rounded up, at which a picture that filled the frame still fills it at the far end of the shake:
`max(2 * ((w/2 + a) * cos r + (h/2 + a) * sin r) / w, 2 * ((h/2 + a) * cos r + (w/2 + a) * sin r) / h)` for a
frame `w` by `h`, `a` pixels and `r` degrees.

The view `look` is the picture to judge by: the frame as it is composited without the looks of a shot and its
track beside the frame with them, labelled with each look's numbers on that frame; for a keyed shot, between the
two, what the key leaves of it as black and white and the shot as it is laid on over a checkerboard, the last
tile showing it over the layers below. **Under them the same close up**: the part of the frame a sixth of it across
that the looks change most, or the `region` named, at the timeline's own size and enlarged pixel by pixel, without
the looks, with them, and their difference made visible. Fine detail (a grain, a sharpening, a cleaning) is judged
there; a whole frame at 480 pixels across shows none of it.

#### Cleaning a clip

Five looks clean a shot's clip, or the clips of all the shots of a track that show one: they are numbers under `clean`
in the look, each staying over the shot, and work on **the clip's own frames, at their own size, before anything
else**, each frame proven by its logged checksum before it is touched. In this order:

| Look | `amount` (when left out) | Does |
|---|---|---|
| `deblock` | 0 to 10 (2) | ffmpeg's `deblock` (weak) over the edges of 8 by 8 blocks, then `nlmeans` of that strength |
| `denoise` | the noise's standard deviation in levels, 0 to 40 (as measured from the clip; one with too little is refused) | every pixel meaned with its own values on the four frames either side that lie within 4 times the amount of it, as long as they stray no more than 8 times in all (`atadenoise`), then `nlmeans` of half the amount within the frame |
| `deband` | the largest step taken for a band, in levels, 0 to 32 (3) | ffmpeg's `deband` at 16 bits over 32 pixels, brought back to the clip's bits with a dither |
| `lines` | 0 to 4 (1.2) | a sharpening (`unsharp`, 5 by 5) through a mask of the drawn edges, so flat colour and what noise it has stay to the level |
| `deflicker` | the share of the pulse taken out, 0 to 1 (1) | each frame's levels times `exp(-amount * pulse)` |

**Why these filters.** Noise of a known deviation was put into drawn clips and what was left compared with the clean
frame (decibels gained, at 1920 by 1080 with a deviation of 3 levels): `atadenoise` alone 3.7, with `nlmeans` 7.1 to
8.5, and 1.4 to 2.2 on the drawn lines, which `nlmeans` or `vaguedenoiser` by themselves left as they were or worse
at 960 by 540. `hqdn3d` gained 2 to 3 and remembers every frame before the one it works on, so a frame would come
out another in every piece; it is not used. A denoised frame takes about 0.25 s at 1920 by 1080. For blocks,
`deblock` alone gave back 0.1 decibels and `nlmeans` 0.35 to 0.6. A sky stored in steps of 3 levels kept a fifth of
its bands (0.55 levels of error after a blur, then 0.09). Lines softened by a blur of 0.7 to 1.1 pixels came 2.7 to
3.3 decibels back with the flats untouched, where a plain `unsharp` cost the flats 5 to 7.

**The pulse of a clip** is how far each frame's brightness lies from what the frames around it lead to, by what most
of the picture says: every frame is measured as 16 by 9 tiles, each tile's logarithm of brightness is taken less its
own trend (a Gaussian of 8 frames), and the median of the tiles is the pulse, so a light that comes on in one part
of the picture or a figure that walks in is not taken for one. A random pulse of 3 percent put into a clip was
brought to 0.6. The tiles are derived data, kept in `cache/measures`.

A filter that looks at other frames is handed the clip's frames around the piece's own, so **a cleaned frame is the
same picture whichever piece shows it**: a test holds that level for level for all five at once, across splits, other
speeds and backwards. A cleaned shot may be stabilized (the cleaned frames are steadied) and have generated
in-betweens. A clip not stored in planar Y'CbCr of 8 or 10 bits is cleaned in 4:4:4; transparency stays as it was. A shot
that shows no clip takes no cleaning; a track's is for the shots on it that show one.

What looks do not do: grain is one field for the three channels, with no grain of its own in the colours; a
sharpening's radius is fixed; a blur is the same across and down and has no direction; despill knows green and
blue screens; a key has no garbage matte of its own (a mask does that) and no edge shrink or blur of its matte.

### A timeline as a clip

A take may show **another timeline of the same project** in place of a source: `"source": null, "timeline":
"scene"`. The shot then shows that timeline as if it were a clip:

- **Its frames are that timeline's frames as a render has them**: its layers, transitions and time composited,
  black where it has no shot, at its own frame rate and size. The frame rule holds as for any clip: the shot shows
  the frame of the shown timeline on screen at its source time, frame `floor(time * that timeline's rate)`, and
  speed, reverse, holds and ramps go through those frames. `sourceIn` is a time of it, from 0 up to its length.
- **It is opaque and silent**: a rendered timeline stands on black, so the shot has no alpha of its own and hides
  what is below it where its picture covers the frame, and the shown timeline's own mix (its sound tracks, its
  shots' own sound) is not carried into the cut that shows it. A shown
  timeline of another shape is fitted into the frame like any picture, and the shot is a layer like any other: its
  opacity, blend mode, transform and transitions apply to it.
- **It is composited with the cut, not rendered first.** Its layers are passes of the same scene of the engine as the
  layers of the shot that shows it, at the size the shot needs (the shown timeline's own size, or less for a smaller
  picture such as a draft). Nothing is encoded or rounded in between, and every source frame under the shown timeline is
  proven by its checksum in the same run. A shot's piece ends wherever the shown timeline's own pieces do.
- **The cache stays right**: the key of a piece that shows a timeline holds, for the frames it shows, what
  decides the pixels of that timeline's pieces. A change of the shown timeline on those frames renders the shot's
  pieces again at the next render; a change elsewhere in it renders nothing.
- **Not inside itself**: a timeline that shows itself, directly or through the timelines it shows, is refused at
  the edit. A file that says so all the same holds a take that cannot fill its shot.
- The shown timeline is read as its file stands at each render. If it has grown shorter than a shot needs, the
  take cannot fill its shot, as with a clip logged again from a shorter file. If one of its own takes cannot be
  shown, `checkTimeline` lists that under `nested` and a render stops with the shot and the problem named.
- Not for it: a synced take (a timeline has no measured place against the song), generated in-betweens, and the
  checks that read a clip's analysis and usable ranges.

`placeShot` and `addTake` take `nestedTimeline` in place of `source`. The view `nested` shows such a shot's frames over
the shown timeline's own.

## The plan of a film

A timeline can hold a whole film before its pictures exist. `readPlan` reads the film's plan, a Markdown file with tables of shots (`#`,
`In`, `Out`, the picture, and if there are any words, staging, animation, state and like), and makes a track hold it: every row is a
slot, a shot with its name, exact frames and all that is said of it; a time in brackets inside a picture's text is a point on
which that sentence happens. Read again after the plan was changed, it changes what the slots say, and tells what lies elsewhere than the
plan has it. A slot holds its place with a card of its text, or with a stand-in (`standIns`): one picture or several in turn, in
a timeline of its own, `standIn-<name>`, framed, slowed and laid over as need be, so that nothing of that stays on the slot when the
real picture comes. A stand-in is a `clip` of that very shot, or a `concept picture`, which only shows something near it.

`playFilm` plays the whole film from its stages (inkwright), before anything is drawn: with `cuesOnly` it writes what is sung in each
slot on which frame, `cues.json`, by which the stages name their moments; then inkwright's `playStages` plays the slots, and `playFilm` joins
them to one film with the song. With it come strips of the whole film a third of a second apart, one line of how much moves at each
moment, for every slot how much of it stands still, how long at the longest and how much of it the eye moves, the two in which least
happens, and where one flat colour fills the picture for half a second. A film with a refused slot is written as `..., NOT WHOLE.mp4` and
says so first. `versions` plays a stretch once for each folder of other stagings, one after another.

`bringDrawn` brings the pictures made for the slots in, round after round, from three folders: `held`, rough drawings that stand still for their slot,
`layout`, the layouts inkwright's `playStages` has played, and `moving`, the shots drawn. A file or a folder of layers belongs to the slot its name begins with (`5.3 the thrust.mov`);
`5.3a` and `5.3b` are drawings of one slot, shown in turn, changing at the points the plan
names inside the slot, else on the song's beats; what is named for two slots is left out and named. Each new or changed
picture becomes a take of its own (`held-1`, `layout-1`, `moving-1`), whole and at its own speed. It stands in the slot when it is a step
further than what stands there: a layout before a rough drawing, a drawn shot before a layout. A take of the same step waits beside what stands, and the
answer names it under `waits`: it is laid beside what stands (the view `variants`), and `keepTake` with a line that says why makes it the one that stands. Newer is
not better. What stood there before stays as takes, and the files are
copied into the project's folder `drawn`, since the folders they come from are drawn into again. One that is shorter than its slot is named and not put in. Layers may hold transparency (ProRes 4444, PNG) and are stated from the back to the front
in `layers.json`, with how far behind the frame's plane each stands, which layer's light falls on it, a camera, and the operations of
an edit that make the shot out of them, so that a layer drawn anew falls into all of it by one call (`videoEdit/shotPlan.py` has the
form). inkwright's `play` writes such a folder with `into`; a layer it names as a light gets its glow under it; a camera that would look past what is painted is refused with the frames, the edge and the
layer.

The reading `film` is the board: how many slots stand at which step, and for each slot a line with the take that stands, what was said when it was kept and what waits; the view `filmPlan` shows it, and `alike` lays the slots that are made
like one another side by side. `numberSlots` writes every slot's number small into the picture, with the word stand-in beside it
where what is seen is not the shot itself, and LAYOUT where it is its layout. `renderCut` with `into` writes the film to a place where others watch it.

## Transitions

A cut is the default between two shots, and `setTransition` with the kind `cut` makes it one again. **A
transition is data on the incoming shot**: `transition` says how the
shot comes in from the shot before it on its track, `fromShot`, which must end where the shot starts. It lasts
`frames` frames and lies about the cut by `place`:

| `place` | Its frames, the cut being the incoming shot's first frame c |
|---|---|
| `centred` | c - n // 2 to c + (n + 1) // 2 - 1: of an odd number, the one more frame lies after the cut |
| `endsAtCut` | c - n to c - 1 |
| `startsAtCut` | c to c + n - 1 |

**Progress.** Frame j of the n frames, counted from 0, lies at `x = (j + 1) / (n + 1)` of the way, and the
progress is `p = e(x)` with `easing` one of `linear`, `easeIn`, `easeOut`, `easeInOut` as for keyframes. **Neither
end is full**: p is above 0 on the first frame and below 1 on the last; the frame before the transition is all
the outgoing shot and the frame after it all the incoming one. A crossfade of one frame is the two half and half.

**What is mixed.** With `S` the frame as the layers below this track have built it, `O` is `S` with the outgoing
shot laid on it and `I` is `S` with the incoming shot laid on it, each by its own blend mode, opacity, transform
and alpha. The track's result is a mix of `O` and `I` per pixel and channel, and the layers above are laid on
that. So two shots that do not fill the frame, or have an alpha channel, or different blend modes, dissolve as
what they are, and a transition between two shots that both hide what is below hides it too. `mix(a, b, w)` is
`a * (1 - w) + b * w`, of levels as they are shown.

| `kind` | The result on a frame of progress p |
|---|---|
| `crossfade` | `mix(O, I, p)` |
| `dipToBlack`, `dipToWhite` | with `K` the colour over the whole frame: `mix(mix(O, K, min(1, 2p)), I, max(0, 2p - 1))`: to the colour over the first half of the way, all colour at p = 1/2, and from it over the second half. The dip covers what is below the track as well |
| `wipeRight`, `wipeLeft`, `wipeDown`, `wipeUp` | `mix(O, I, w)` with a `w` for every pixel: the incoming shot is uncovered by an edge that travels that way |
| `lumaWipe` | the same, the pixels switching in the order of the grey levels of `pattern`, dark first |

**A wipe's `w` on a pixel.** Every pixel has a place `g` in the order in which pixels switch, from 0 to 1. For
a wipe to the right, column x of a frame w wide lies at `g = (2x + 1) / 2w` (its centre), for `wipeLeft` at 1 less
that, and `wipeDown` and `wipeUp` go by rows the same way. For a `lumaWipe` the pattern, a logged still, is
stretched to the frame's size and turned into R'G'B' by the colour rule, and `g` is its green level. With `softness` s, from 0 to 1,

    w = hold((p * (1 + s) - g) / s)        hold: brought into 0 to 1

and with softness 0, `w` is 1 where `g < p` and 0 elsewhere: a hard edge. So a pixel goes from the outgoing
shot to the incoming one over a share s of the way, the first pixels start on the first frame and the last ones
end on the last. The tests hold every pixel of every frame of every kind to it.

**Handles.** On its frames after the cut a transition shows the outgoing shot beyond its own last frame, and on
its frames before the cut the incoming shot before its own first. What a shot shows there is stated, never
assumed:

- `source`: the shot goes on through its source by its own speed, as the frame rule says for frames outside the
  shot: the clip must hold those times, or the edit is refused. Its keyframed opacity and transform go on too.
- `hold`: the shot's edge frame is held: the source time of its last frame after the cut, of its first before it.

`outgoingHandle` and `incomingHandle` are null where the place needs nothing beyond a shot's own frames
(`endsAtCut` needs no outgoing handle, `startsAtCut` no incoming one). `setTransition` takes `source` where none
is named. A still has every frame it is asked for. A shot with generated in-betweens gives `source` handles only.

**Room.** A transition's frames lie inside its two shots, and the transitions at a shot's two ends share no
frame; a transition may be longer than either shot's length alone (16 frames about a cut between two shots of 10),
which `checkTimeline` names.

**Editing next to a transition.** A transition belongs to the cut between its two shots, and the timeline file
cannot hold one whose shots do not touch.

| Operation | With a transition on the cut |
|---|---|
| `trimShot` `roll` of the cut, `slideShot` | the transition goes with the cut |
| `trimShot` `ripple` of either shot, `shiftShotsAfter` from elsewhere, a ripple elsewhere | the two shots move together and the transition with them |
| `trimShot` of either shot's far edge, `slipShot`, `setShotSpeed`, `reverseShot`, keyframes | allowed while the transition has room and its `source` handles have frames; else refused with the reason |
| `trimShot` `trim` of an edge on the cut, `moveShot` of either shot, `shiftShotsAfter` from the cut, `placeShot` `insert` on the cut or `overwrite` of the outgoing shot, `freezeFrame` of the incoming shot's first frame | refused: the edit would part the two shots or put another shot between them; `setTransition` with the kind `cut` first |
| `splitShot` | of the outgoing shot: the later half is now the shot the transition comes from. Of the incoming shot: the earlier half keeps the transition. A split inside the transition's frames is refused |
| `removeShot` of either shot | takes the transition off; the result shows it |
| `setTransition` on a shot that has one | replaces it |

**The cache.** A transition's frames are pieces of their own, whose key holds both shots' layers on those frames
(with the frames their handles show), the kind, what it mixes by on every frame, the softness and the pattern's
content. Setting a transition renders its piece and the two shots' pieces beside it, which have become shorter;
changing its easing or kind renders the one piece.

The view `transition` shows a transition frame by frame with what it mixes by, and the view `matchCut` lays the last
frame before any cut over the first after it.

### Joins

A generated clip may be made to start on the picture another ends on. Cut together, the picture they share plays
twice, and the motion that dies down in the one and starts up in the other hitches there. `checkTimeline` lists such
cuts (`doubledJoins`), and `mendJoin` mends one in one call.

- **Alike** means near-equal, each clip having been encoded apart: the mean distance of the two frames' brightness, 320
  pixels wide, is at most 2.5 levels and at most half of what the picture moves by from frame to frame on the livelier
  side of the cut. Up to three frames of the later shot are compared with the earlier shot's last.
- **Dropped with the length held** (`length` `hold`, taken): every shot keeps its frames on the timeline; the later one
  shows its clip from the first frame that is not doubled, and where the clip has no frame left at the shot's end its
  speed is lowered by the little that lets it end on the frame it ended on (28/29 for a clip of 30 frames). With
  `ripple` the later shot loses the doubled frames, everything after it on its track moves earlier, and the cut is
  that much shorter.
- **Eased** (`ease`, a number of frames either side): the motion of each clip is measured from frame to frame (the
  mean of OpenCV's DIS optical flow) and its way over those frames is shared out anew by keyframes of its speed: from
  the motion outside them, over a level, to one amount at the cut that both sides meet in. What a clip lost by
  slowing down is made up over those frames, so more of them dip less: a pan of 4 pixels a frame that died to 0 over
  ten frames either side of the cut kept 1.3 to 2.3 with 12 frames and 1.7 to 3.2 with 24. No shot changes its length
  and no clip runs out. At such speeds frames fall between two of the clip's, and repeating and skipping them is a
  worse hitch than the one mended (measured), so `ease` has them generated (`inBetweens`, `motion` unless named).
- **The picture** has four frames either side before and after, each labelled with how far the picture as rendered
  moves into it, and the result the motions over twelve frames either side with `leastMotionShare`, the least motion of
  three frames in a row as a share of the mean: near 0 the picture stands at the join, near 1 it runs on.

## Editing

Each editing tool is one read, change and write of the timeline file under its lock. The changed timeline is
checked whole before it is written, and **an edit may not leave a take, active or not, without a source frame for
each of its shot's frames**: the source must be logged, have a picture, and hold the range the frame rule asks of
it (a clip holds the times from 0 up to its length, so a head trimmed or slipped to before 0 is refused with the
range it would need; a still holds any time, before 0 as well), and the shot's largest scale must leave its
picture within 16384 pixels a side. An edit
that fails any of this is refused with the reason, and the file stays byte for byte as it was. A source of sound
alone is not placed on a timeline.

### A take that no longer fits

The library changes under a timeline: a clip is logged again from a shorter file, an entry is removed, the song is
replaced. A take that could fill its shot then cannot. The timeline file holds such a take as it is, and it is
shown wherever the shot is: `checkTimeline` lists it under `sourceProblems`, the reading `shots` gives the problem where it
would give what the shot shows, every edit of the shot names it in its result's `brokenTakes`, and a render or a
picture that needs its frames refuses with the same words; renders and pictures of the rest of the cut go on.

**An edit is refused when it makes something worse, and only then**: when it leaves a take broken that was not
broken before it (a new shot or take, a slot grown past the clip's end), or makes a broken take the active one. So
the shot can be repaired without losing its number or its other takes: make another take active, remove the broken
one, slip it, trim the shot until it fits, or log the clip again.

An edit returns what it changed by shot number: `added` and `removed` shots as they are or were, and `changed` shots
with the value before and after of only the fields that differ (a keyframed value as its number or its
keyframes), plus `tracks` (each with its opacity and blend mode) and `songStart` when the edit changed them, and
`brokenTakes`. `placeShot` also returns the new shot's number as `shot`, and `splitShot` the later half's
as `newShot`.

| Tool | Operation |
|---|---|
| `placeShot` | `place`: the frames must be free. `overwrite`: what is there gives way: covered shots go, shots across an edge are trimmed, a shot across the whole range is split around it. `insert`: everything from the start frame on moves later by the shot's length, a shot across that frame being split there. The first frame is given as `start` or as `atSongTime`, the frame that starts nearest a time of the song, and the shot's end as `length` or as `untilSongTime`, the frame starting nearest which is the first after the shot, so shots placed from a plan's times meet without frame arithmetic. The speed is given as `speed`, or as `sourceOut`, the source time the shot stops short of, which sets the speed that fits `sourceIn` to `sourceOut` into the shot's frames |
| `trimShot` | Moves the `start` or `end` of a shot by frames. `trim`: nothing else moves, so lengthening needs free frames. `ripple`: the shot changes length and everything after it moves to match; its own first frame stays. `roll`: the shot touching that edge gives or takes the frames, so only the cut moves. Every frame the shot keeps shows what it showed |
| `slipShot` | Moves a take's `sourceIn` by a source time: another stretch of the source in the same frames |
| `slideShot` | Moves a shot by frames without changing what it shows; a shot touching it gives or takes the frames at that edge, and a gap gives them where there is one |
| `moveShot` | Puts a shot on another first frame and, when given, another track; the frames must be free |
| `splitShot` | Cuts a shot at a frame inside it; both halves show what they showed |
| `removeShot` | Removes a shot; with `closeGap` later shots move earlier by its length |
| `shiftShotsAfter` | Moves every shot that starts at or after a frame |
| `setShotSpeed` | Sets a shot's speed to one number, or fits the active take from its `sourceIn` to a `sourceOut` (backwards when that lies before it); each take's first picture stays, and the speed's keyframes go |
| `reverseShot` | Turns a shot of one speed round: the speed changes sign and each take starts where it ended |
| `freezeFrame` | Splits a shot at a frame, moves everything from there on later by `frames` (on its track or on all, as an insert does) and puts a shot of speed 0 between, holding what that frame showed. Returns its number as `freezeShot` |
| `setInBetweens` | Sets a shot's `inBetweens`; see "Time" |
| `setTransition` | Sets the transition a shot comes in by, or with the kind `cut` takes it off; see "Transitions" |
| `addTake`, `setActiveTake`, `markTake`, `removeTake` | Alternates. The active take cannot be removed or rejected |
| `setSongStart` | Moves the song against the timeline; shots stay on their frames and synced takes show another stretch |
| `moveTrack` | Puts a track at `position` among the layers, 0 being the bottom |
| `setBlendMode` | Sets the blend mode of a track or of a shot; a shot's `null` means its track's |
| `setKeyframes`, `removeKeyframes` | Edit a keyframed value of a shot or a track, named by `value`; see "Keyframes". A shot's `speed` is one of them |
| `animateFraming` | Replaces a shot's scale and position keyframes by those of a move from one framing to another; the shot's rotation must be 0 and its anchor not keyframed |

`ripple` on `placeShot`, `trimShot` and `removeShot` is `track` (the shot's own track moves) or `all` (every track
moves); it goes with an edit that moves later shots along (`placeShot` with `insert`, `removeShot` with `closeGap`,
`trimShot` with `ripple`), and `all` is refused with any other, which would move nothing. The new shot of `placeShot` takes the next number before any shot the edit splits off.

Two rules of moving that are meant as they are:

- **A shift keeps every track's order.** `shiftShotsAfter`, and the moves a ripple makes, never carry a shot over
  another one, not even onto free frames beyond it: an edit that would is refused, as one that makes shots overlap
  is. `moveShot` is the tool that puts a shot anywhere its frames are free.
- **A ripple moves the shots that start after its edit point.** A ripple of a shot's end moves the shots that start
  at or after the frame the shot ended on. A ripple of a shot's start leaves the shot's first frame where it is and
  moves the shots that start after that frame; with `ripple: all` that goes for the other tracks too, so a shot of
  another track that starts on the very same frame stays with the trimmed shot, and one that starts later moves.

## Checking the cut

`checkTimeline` measures the cut against the library and the song and returns facts, each with its numbers. It
judges nothing. It checks the whole cut, or the stretch from `firstFrame` to `lastFrame`: the shots that have frames
there, and the cuts, gaps and flagged frames inside it.

| Finding | Is |
|---|---|
| `gaps` | Runs of frames no shot covers |
| `hidden` | Shots, or parts of them, under a shot of a later track that hides everything below it (see "Layers"): the frames, and that shot |
| `layered` | The stretches where more than one layer reaches the screen: the shots from the bottom, and the blend mode of each. A stretch is as long as its layers stay the same, however many pieces a render cuts it into |
| `unseen` | Shots on frames where nothing of them can reach a pixel though nothing hides them, by `why`: `opacity` (it is 0), `crop` (nothing is left of the picture), `outsideFrame` (the transform puts the picture wholly outside the frame, to within a pixel), `betweenPixels` (the picture lies in the frame and is so small there, scaled to under a pixel or cropped to a sliver, that no pixel's centre lies in it or in the pixel around it over which its alpha falls); `wholeShot` says whether that holds for every frame of the shot |
| `blendedOntoBlack` | Stretches whose lowest layer has another blend mode than `normal`, and so blends with black |
| `masked` | Shots that have masks: how many, and per matte the shot it names and the frames on which that shot does not lie, where the matte takes everything away |
| `coloured` | Shots that are adjustments, or have colour settings of their own or from their track |
| `keyframesOutsideTheirShot` | Keyframes on frames before a shot's first or after its last |
| `sourceProblems` | Takes, active or not, that cannot fill their shot: the source is not logged, has no picture, or lacks frames for part of the shot (those a transition's `source` handle needs among them); a wipe's pattern that is not logged or no still; a shown timeline that is not there, is empty, is too short or shows itself; a still at another speed than 1 or synced; a picture scaled past 16384 pixels a side; a synced take without an offset that holds for this song |
| `mediaProblems` | Sources, colour tables, and the song, whose file is missing on this machine or holds other content than was logged or set: what a render would stop at |
| `flaggedFrames` | What `analyseSource` marked (black, frozen, spike, shotChange) among the source frames an active take shows **on screen**, with those `sourceFrames` and the `cutFrames` of the timeline that show them, the frames a transition shows of a shot beyond its own among them. Frames hidden under a shot of a later track are not looked at, and a wholly hidden shot has nothing flagged. A black or frozen run, or a single odd frame, is named for each run of frames of the cut that show frames of it, with the lowest and the highest source frame shown there, so a run that a shot passes twice is named twice and one that its speed steps over is left out; a change of picture is seen on each frame that shows the other side of it than the frame before, whichever way the shot runs |
| `retimed` | Shots that do not simply play at speed 1: the speed (a number or its keyframes), the `inBetweens`, the frames that show an earlier source time than the frame before (`backwards`) and the same one (`held`), and for a shot with generated in-betweens how many of its frames are `sourceFrames` and how many `generatedFrames` |
| `nested` | Shots whose active take shows another timeline: the timeline, the lowest and highest of its `frames` shown, its length as `timelineFrames`, how its rate and frame differ from this timeline's, and under `problems` its takes that cannot fill their shots, which a render would stop at |
| `transitions` | Per shot that comes in by a transition: its kind, frames, place, easing, softness and pattern, its `cutFrame`, `firstFrame` and `lastFrame`, and per handle its kind, how many frames it shows and the first and last source frame it reaches. What is doubtful: `shorterShots` (its shots that are shorter than the transition), `framesShowingOneSourceFrameOnBothSides` and `sourceFramesOnBothSides` where both shots are of one source (a picture mixed with itself, as at a split; frames that are on screen twice), and `flaggedInHandles`, what the analysis marked among the frames the handles reach |
| `doubledJoins` | Cuts at which a picture plays twice (see "Joins"): the `cutFrame`, the two shots, how many `doubledFrames` the later one starts with, how far the pictures are apart (`difference`, in levels) and how far the picture moves from frame to frame there (`usualDifference`) |
| `sourcesNotAnalysed` | Clips on screen with no analysis, of which nothing can be flagged; a still has one frame and nothing to analyse |
| `outsideUsableRanges` | Shots whose frames, on screen or hidden, show source time outside every usable range annotated on their clip |
| `cuts` | Every frame on which a layer that reaches the screen starts or one that reached it ends, and the cut of every transition that reaches the screen (the frame its incoming shot starts on, with the transition's kind and frames under `transitions`; before it the transition counts as its outgoing shot and from it on as its incoming one), with the shots on screen before and after it from the bottom (`from`, `to`), its time in the song and, where the song has a beat map, its distance from the nearest beat and the nearest bar start, in seconds and in frames, positive when the cut comes after; `isNearestFrame` is true when no frame starts nearer. Of two equally near beats the earlier is named |
| `reuse` | Sources shown by more than one shot of the whole cut, on screen or hidden, and the pairs of shots that show source frames in common, with how many. The frames themselves are compared, whichever way a shot goes through them and those a transition's handle shows among them: two shots that step through one stretch of a clip on different frames share none. Listed are the pairs that hold a shot of the stretch checked; of more than twenty for a source, the twenty that share the most frames, with `pairsNotListed` counting the rest. A shot whose frames cannot be told is under `notCompared` |
| `shotLengths` | The shortest and the longest length with their shots, and the median |
| `conform` | Per used source, how it differs from the timeline: frame rate, a varying rate, picture size, shape, pixel shape, and whether it is mirrored or turned, which the render makes up for; and primaries or a transfer curve tagged otherwise than the render states, which nothing converts |

`hasSong` and `beatMap` say what the cuts could be measured against: a cut has its `songTime` when the project
has a song, and its `nearestBeat` and `nearestBar` when the song has a beat map with beats and bars; `beatMap` is
then that map's tempos and bars with its `note` and `confirmed` (whose count they are and whether the song's owner
confirmed them), and null without a map.

A check's whole result runs to many thousands of characters on a layered cut (every lyric line's start and end is
a cut). `only` names the parts wanted, such as `["gaps", "cuts"]`; what says how far the check went (`frames`,
`firstFrame`, `lastFrame`, `cutsFollowing`, `nextFirstFrame`) always comes with them.

A long cut is read a stretch at a time, so that no result outgrows what a tool call can hand back. `checkTimeline`
checks at most 60 cuts at once (`mostCutsChecked` in its result): its `lastFrame` is then the frame before the next
cut, `cutsFollowing` counts the cuts left, and `nextFirstFrame` is the `firstFrame` that goes on. The reading `shots` lists
at most 60 shots (`mostShotsListed`), those that start between `firstFrame` and `lastFrame` in order of their first
frame, each with what its active take shows (the source time on its first frame and its first and last source
frame), and continues the same way.

## Rendering

A stretch of the cut is rendered as **pieces**: each piece is the frames over which the same layers reach the
screen (one shot, several laid on one another, or none), made in one run and kept in the cache under a key that is the
hash of everything that decides its pixels. **Nothing is listed for that by hand**: a composited piece is a scene handed
to the engine, and its key is the hash of that scene (every pass, every number on every frame, and for what is costly to
make, a clip's frames, a title's letters, a frame's grain, a description that decides it), of the engine's sources, the
card and its driver, and of the encoding, the colour description and what is burned in. What is not in the scene cannot
change a pixel. A clip's frames are described by its SHA-256, its stream, the source time on every frame of the piece,
what cleans, steadies or generates them, and ffmpeg's version. A piece that is in the cache is not rendered again. An
edit changes the keys of the pieces it touched and of no others: after a slip, one shot is rendered; after a move
of a shot that shows the same pictures, none; **after a change of a keyframe, the pieces on whose frames a value
changed**, since the key holds the values and not the keyframes (a keyframe that leaves every frame's value as it
was renders nothing; one that raises a shot's largest scale renders all of that shot's pieces). Four pieces at
final quality are made at once, or eight drafts, of which the engine works at most three, and only as many as hold their
images in half of the card's memory. Pieces with the same pixels are one file.

**Which program makes a piece.** A piece that shows one clip filling the frame, opaque, with nothing done to it but a
scaling and the cleaning of the clip (a plain cut), and a piece that shows nothing, are made by ffmpeg alone; every other
is composited by the engine. A plain clip
is taken through R'G'B' at 16 bits a channel as the engine takes it, and the tests hold a plain piece to the picture the
engine would make of it, so that a clip does not change where its fade begins: over the stored brightness and colour, under
a third of a level apart in the mean, and within 2 levels on 99 of 100 samples.

A piece ends wherever the layers that reach the screen change: where a shot starts or ends, where a transition's
frames begin and end, and where a layer begins or ceases to hide what is below it, as on the frame a fade-in
reaches full opacity. It also ends where a layer's source turns round in time (a speed ramp through 0), so that
within a piece every layer goes through its source one way; a layer that goes backwards is cut into pieces of
at most as many frames as fit into 512 MB at four bytes a pixel (64 frames of 1920 by 1080), because ffmpeg turns
the order of frames round by holding them all in memory; and a shot whose transform changes is cut every 96
frames, counted from its first, and where the part of its picture that the frame takes has halved or doubled (see
"Transforms").

A clip's frames reach the engine from an ffmpeg run of their own, one for each clip a piece shows: the frames the piece
shows are picked from the stream by their timestamps, turned round for a layer that goes backwards, and each held until
the next one's time. The engine pairs the frames of several clips by their count, each stream holding exactly the piece's.

Everything a render needs is checked before its first piece is made: every source it shows, the song's file, and
room in the frame for what is burned in.

Three things are proven at every render, and a render that fails one leaves no file under its name:

- **Every frame of every layer of every piece is the source frame the frame rule names, with the pixels it was
  logged with.** ffmpeg reports a checksum of every frame it picks from a clip, before anything is done to
  its pixels; each must be the checksum the frame that belongs there had in the whole decode at logging. On the way to
  the engine it is checked again: ffmpeg reports a checksum of every frame as it leaves, the engine one of every frame it
  took, and the two lists have to be the same. A still's
  one frame is proven once a piece and then held, and so is a wipe's pattern. Of a shot with generated in-betweens
  the frames handed to the generator are proven so, and of what it puts out the frames that are source frames;
  see "Time" for what cannot be.
- **Every frame of the joined cut is on its own time.** Pieces are joined without re-encoding. Each piece's length
  is stated to the join, because a file's header may hold it rounded to the millisecond; every frame is then put on
  its exact tick and checked there, so a cut of hundreds of pieces does not drift against the song.
- **The sources are what was logged.** `renderCut` reads every source it uses, and the song, whole and compares
  its SHA-256, once per file per render, and its pieces and sound are kept apart from those of previews and
  pictures, which trust this machine's memory of the file. A final render never takes a piece made on that trust.

A source frame is given its place in a piece by its timestamp, in whole numbers. A stream may count time in ticks
longer than a frame of the timeline: every AVI counts in frames of its own rate, and a MOV may be written so. Two
frames of a faster timeline would then start inside one tick, so the frames are first put on finer ticks, a whole
number of which make up one of the stream's own and at least one of which starts in every frame of the timeline. A
25 a second AVI renders on a timeline of 30, of 30000/1001 or of 60 a second like any other clip.

The sound is the cut's mix (see "Sound"): the song, whether or not its beats are mapped, the sound tracks' shots and
the own sound of picture shots that have it turned on. A render carries the mix's samples from its first frame's
start to its last frame's end, so a stretch rendered alone carries exactly the samples the whole cut carries there.
The sound of a stretch is encoded once and kept in the cache under the hash of what decides its samples (per sound
its file's SHA-256, its stream, the samples taken and its levels; the loudness gain, the encoding and the versions),
so an edit of the pictures alone costs no encoding. A project with neither a song nor a shot that has sound renders
without a sound stream, and the result says `hasSound: false`.

| | `renderCut` | `renderCut` with `draft` |
|---|---|---|
| File | `renders/<timeline>/cut.mp4` | `renders/<timeline>/preview.mp4` |
| Size | the timeline's | `width` pixels wide (640), even, at least 64, the timeline's shape |
| Picture | H.264, preset medium, CRF 16, 4:2:0 | H.264, preset veryfast, CRF 24, 4:2:0 |
| Burned in | nothing | top left on every frame: the shot's number large (the numbers of all the layers on screen from the bottom, as `12+47`, a transition as `12>13`; where they are wider than the frame, the lowest layer's whole and how many lie on it, as `22 (+3)`), and under it the timeline frame and the time as `f150 0:06.250` (minutes, seconds, milliseconds); a dash for a frame no shot covers |
| Sound | AAC, 256 kbit/s | the same |
| Sources | read whole and hashed | checked by size and modified time, and every frame by its checksum |

Both take `firstFrame` and `lastFrame` for a stretch, which goes to `cut.<first>-<last>.mp4` or
`preview.<first>-<last>.mp4`. The result names the file, the pieces rendered now and those from the cache, the
`groups` the cut was joined through and how many of them were joined now (`groupsJoined`),
`cacheFilesThatFailedTheirProof`, the shots shown, `hasSound` and `framesWithoutAShot`.

The shot number is drawn in a font a sixth of the frame's height, the frame and time line in one a fourteenth, never
under 16 and 10 pixels. **A preview too small to carry them is refused, with the smallest width that does**: the
longest shot number, as it is written there, and the clock of the stretch's last frame have to lie whole inside the frame. A cut of ten
minutes on a timeline of 1920 by 1080 previews from 96 wide.

### Outputs

**A timeline rendered without an output is itself**: its own frame, at its own size, as every render and picture
above. **A named output** (`setOutput`) is the same cut in a frame of another size or shape: vertical for a phone,
square, a smaller copy, a larger delivery size. An output is data of the timeline: its frame, where its window
lies on the timeline's frame, how it is encoded and how loud it is; `renderCut` and `renderCut` with `draft` take its name.
One call makes one: `setOutput(output="vertical")` is a 1080 by 1920 frame filled from the middle of the
timeline's.

| Field | When left out | Holds |
|---|---|---|
| `shape` with `size`, or `width` and `height` | an output named `wide`, `vertical` or `square` has that shape; `size` 1080 | the frame. `shape` is `wide` (16:9), `vertical` (9:16), `square`, or across:down as whole numbers (`4:5`, `21:9`); `size` is the shorter side in pixels, 720, 1080, 1440 and 2160 being the usual ones, and the longer side is the nearest even number. Width and height are even, 64 to 8192, no larger than 8192 by 4320 either way up |
| `framing` | `fill` for another shape than the timeline's, `fit` for the same | with the zoom 1: `fit` shows the whole frame, with black bars where the shapes differ; `fill` shows as much as fills the output and crops the rest |
| `centre` | the middle of the timeline's frame | `[x, y]`, the point of the timeline's frame, in its pixels, in the middle of the output's |
| `zoom` | 1 | how much larger than `fit` or `fill` the frame is shown, 1/64 to 64 |
| `scaler` | `bicubic` | how the timeline's frame is brought to its size in the output: `bicubic`, `lanczos`, `spline` or `bilinear` |
| `quality` or `bitrate` | quality 16 | H.264 by x264 at a constant rate factor (0 to 51, lower is better and larger; 0 is lossless, which few players take) or at a bitrate in kilobits a second, one of the two |
| `preset` | `medium` | x264's: `veryfast`, `faster`, `fast`, `medium`, `slow`, `slower`, `veryslow` |
| `pixelFormat` | `yuv420p` | `yuv420p`, `yuv422p` or `yuv444p`, 8 bits; with `10le` after it, 10 bits, which not every player shows |
| `soundBitrate` | 256 | AAC, kilobits a second, 32 to 512 |
| `loudness`, `truePeak` | the timeline's own target | a loudness target of the output's own, as `setMix` states one; `none` goes back to the timeline's |

**The window.** With `W` by `H` the timeline's frame and `w` by `h` the output's, `fit = min(w / W, h / H)` and
`fill = max(w / W, h / H)`; `k`, the one the framing names times the zoom, is how many of the output's pixels one
pixel of the timeline is. Pixel `(X, Y)` of the output shows the timeline's frame at

```
x = centreX + (X + 1/2 - w / 2) / k        y = centreY + (Y + 1/2 - h / 2) / k
```

and is black where that lies outside the frame. `centreX`, `centreY` and `zoom` are keyframed values: an output's
own are `output.<name>.centreX` and so on, set by `setKeyframes` with neither shot nor track, on the timeline's
frames. **A shot may have a reframe for an output** (`setOutput` with `shot`, then `reframe.<name>.centreX` and so
on with the shot, on the shot's own frames): three values of its own that stand in the place of the output's on the
shot's frames, which is how a vertical cut follows its subject shot by shot. `centreAtEnd` beside `centre` makes
the reframe a pan in one call: the centre goes evenly from `centre` on the shot's first frame to `centreAtEnd` on
its last. Of several shots with a reframe that
cover a frame the one on the highest track decides. A reframe is part of its shot: it moves, trims and splits with
it, and goes when the shot or the output goes.

**How an output is made.** Its pieces are the timeline's own, cut again every 96 frames (counted from the
timeline's first) where its framing moves. Each piece is composited as for the timeline's own render, at the
timeline's size or, where the output takes fewer pixels of the frame than that, at the smallest size that still
holds them (a draft, and an output smaller than the timeline, never composite more than they show). That composite
is brought by the output's scaler (the weights ffmpeg's scaler has under that name) to
the size it has in the output at the piece's largest zoom, and the output's frame is taken out of it: **on whole
pixels where the framing stays the same over the piece** (the window's corner rounded to the nearest
pixel), and where it moves by the resampling a transformed shot gets, of levels, so a slow
reframing does not step. An output that shows the frame at its own scale (a square crop of a 1080 frame at 1080)
holds the timeline's very pixels. Every proof of a render holds for an output's: the frames of its layers are
proven before anything is done to them, its pieces are joined by copy, and every frame of the join is on its tick.

**Encoding.** The picture is H.264 by libx264, the one encoder whose stream the join of pieces is proven for: it
puts at most two frames out of order with every preset offered, which the join counts on (`ultrafast` and
`superfast` change that and are not offered). `quality` is x264's constant rate factor; `bitrate` is one pass,
held piece by piece, so a short piece may be over or under it. The pixel format is 8-bit 4:2:0 unless stated;
4:2:2 and 4:4:4 are for a further step in another program, since few players take them. **The colour tags follow
the one colour rule**, by the size of the rendered frame: BT.709 for a frame at least 1280 wide or more than 576
high, BT.601 for a smaller one, limited range, with the primaries and transfer curve of the same standard. The
result of `renderCut` states all of it under `encoding`. A draft (`renderCut` with `draft`) of an output is encoded as every
draft is.

ffmpeg here could also write H.265 (libx265), AV1 (libsvtav1, libaom-av1, librav1e), VP9 (libvpx-vp9), ProRes
(prores_ks), DNxHD, FFV1 and others, could encode through the graphics card (h264_nvenc and its kin), and x264
itself takes 10-bit formats. None of these is offered: the proofs of the join (decoding order, frame times, the
reorder depth) were made for libx264's 8-bit streams, a stream of another encoder would need them made again, and
an encoder of its own would be one more thing that machines have or lack. A master for
another program is the 4:4:4 output at a low `quality`.

**Sound.** An output's sound is the timeline's mix, encoded as AAC by ffmpeg's own encoder at `soundBitrate` and
brought to the output's loudness target where it states one, else to the timeline's: one gain for the whole cut,
measured as `setMix` describes. Outputs that state the same of the sound share one encoded file in the cache.
ffmpeg here also has Opus, MP3, AC-3, FLAC and uncompressed sound; AAC in an MP4 is what every player and site
takes, and it is the one offered.

**Enlarging.** An output that shows the frame larger than it is (a 1080 by 1920 vertical filled from a 1920 by
1080 timeline shows 608 of its columns at 1.78 times their size; a 2160 output of a 1080 timeline at twice) is an
enlargement by the scaler: `bicubic` weighs the sixteen pixels around each place, `lanczos` more of them, sharper
and with some ringing along hard edges, `spline` between the two, `bilinear` four and softest. **None of them adds
detail**: the enlarged picture holds what the timeline's frame held, softer. ffmpeg's scaler also has `area`,
`gauss`, `sinc`, `neighbor` and others, and this build has `zscale`, `libplacebo` (on the graphics card) and the
pixel-art enlargers `xbr`, `hqx` and `super2xsai`; it has no learned upscaler (no `sr`, no `dnn_processing`), and
none is used here. Where the size matters, the timeline itself is made at the delivery size, so that sources are
scaled once and masks and looks are drawn at full size. (Titles are drawn at the output's own size in any case.)

**The cache keeps outputs apart.** A piece's key holds the passes that take the output's frame out of the timeline's, and its encoding; the sound's
key holds its bitrate and loudness target. So rendering one output never renders another's pieces again, an edit
of one output's framing renders that output's pieces alone, and `pruneCache` keeps what every output of every
timeline is joined from. Renders go to `renders/<timeline>/outputs/<output>/`.

The view `outputs` is the picture to judge by: one frame of the timeline with every output's window drawn on it,
each in a colour of its own, and beside it that frame of each output at the same height, labelled with its size,
its framing and zoom there, the shot whose reframe decides, and the share of the frame it shows. What a vertical
cut loses lies outside its rectangle, and where one output alone is shown that part of the timeline's frame is
dimmed; with `grid` the timeline's frame is ruled in its pixels, to read a centre off. Every column is as wide as
its own tile. For every shot of a cut at once, see the view `sheet` with `output`. The titles of the frame stand in each output's tile as that output lays them out. `checkTimeline` lists, per
output, the shots whose reframe decides, the frames on which its window reaches beyond the frame, how far it
enlarges, what of its titles a render would stop at, and `trackedOutsideTheWindow`: **for every shot on screen
whose clip has a motion track (`trackMotion`), the frames on which the track's middle lies inside the timeline's
frame and outside the output's window**, with the number of frames the track was followed in the frame. A track
is the one way the check knows where a thing is; a subject that was tracked and that a reframe loses is named
there without a picture being looked at, and a track of something that is no subject (a mark to paint out) is
named the same way, to be read past. A stabilized shot's tracks are left out (its picture is moved by a transform
that vidstab keeps to itself). Its result gives each window in pixels of the timeline's frame, whether it
reaches beyond the frame (black in the output), and how many of the output's pixels one of the frame's is: above
1, an enlargement.

**Text is no part of the window.** Every title is laid out again in the output's own frame and laid on after the
window is taken ("Titles" has the rule): its place and the width its lines break at keep their share of the frame,
its size keeps its share of the frame's height, and a title may have a layout of its own per output. One timeline
so carries the wide and the vertical version, text and all.

What outputs do not do: an output is one window on the picture, with no second layout of the picture's layers (a
picture-in-picture placed for the wide frame may fall outside a vertical one; only titles are laid out again); a
window does not turn; a framing that stays is placed on whole pixels, so where a moving framing comes to
rest the picture may settle by up to half a pixel; grain and a vignette are those of the timeline's frame, cropped
with it.

### The render cache

| Folder | Holds |
|---|---|
| `cache/pieces/whole-full-plain-final/` | The pieces of final renders, each made while its source was read whole |
| `cache/pieces/seen-full-plain-final/` | Pieces at the timeline's size for pictures of the cut |
| `cache/pieces/seen-<width>-burned-draft/` | The pieces of previews of that width |
| `cache/pieces/seen-<width>-plain-draft/` | Drafts of that width for pictures of the cut |
| `cache/groups/<as for pieces>/` | Pieces of a long cut joined into groups, from which the cut is joined |
| `cache/sound/whole/`, `cache/sound/seen/` | The encoded sound of final renders, and of previews |

**A file of the cache carries its own proof in its name**: its key, its size in bytes and the first 16 digits of
its SHA-256. Previews and pictures take a file when it has the size its name states; a final render reads every
file it takes whole and takes it when it has the content. A file that fails (cut short by something else, or
changed) is thrown away and made again in the same render, and the render's result counts it in
`cacheFilesThatFailedTheirProof`. Two renders that make the same piece at once each finish their own file, and
both files are right.

**A cut of 32 pieces or more is joined through groups.** To join files without re-encoding, ffmpeg opens each one
and looks into it, and for H.264 that look decodes a frame: 39 ms a piece at 1920 by 1080 on the machine this was
measured on, whatever the piece's length. Joined straight from its pieces, a ten-minute cut of 300 pieces takes
12.6 s to join, of which 0.7 s is moving its bytes. So the pieces are first joined into groups of sixteen on
average, kept in the cache under the hash of their pieces' keys, and the cut is joined from the groups: 4.7 s for
that cut in 19 groups. Where a group ends is decided by its pieces' own keys (one key in sixteen ends a group, and
64 pieces do
at the latest), not by their place in the cut, so an edit joins the one or two groups it touched again and leaves
the others, also when it moves every later shot. Each group is proven as a join is, every frame on its own time.
An unchanged final render of that cut, every file of the cache read whole for its proof, takes 11 to 12.5 s in
all, and a preview 640 wide 3.4 s. The first render of a cut pays for the groups with one join each, about a second
at that size.

A render stopped halfway (a killed process, a closed session) leaves the files it was making under the names they
were being made under, and none under a name that looks finished. The next call that makes pictures or renders
alone removes them; see "Changing a project's files". **Every ffmpeg and ffprobe the server starts ends with the
server.** At startup the server puts itself into a job of Windows that ends its processes when its last handle
closes; the server holds the only handle, and a program belongs to its starter's job from its first moment. So
however the server ends (its session closes, it is killed, it crashes), Windows ends what it had started, and no
ffmpeg is left to write a piece after the next call has cleaned up. (Stopping them from outside is not enough:
Windows' `taskkill /T` left such runs alive in 6 of 30 trials, and one could write a half-made piece after the
clean-up.) The next call still waits up to 10
seconds for a file that a process stopped a moment ago has not let go of. A server that cannot put itself into
such a job does not start, and says so.

The cache grows with every state of the cut that was rendered: nothing is removed from it by rendering. Measured
on a moving test pattern at 1920 by 1080, 30 frames a second: a piece of two seconds is 2.8 MB at final quality
(1.4 MB for each second of cut, 830 MB for ten minutes of pieces that are all different) and 80 kB as a preview 640
wide (24 MB for ten minutes); the groups hold their pieces' bytes a second time; ten minutes of sound are 19 MB,
once for final renders and once for previews. Footage is not a test pattern, and its sizes follow its content.

`pruneCache` removes every piece, every group and every encoded sound that no render of a *whole* timeline of the
project, as the timelines stand, is joined from, in every kind the cache holds: pieces of earlier states of the
cut, of shots no timeline holds any more, of stretches rendered alone, of other versions of the renderer, the engine, the card's driver or ffmpeg. What a
copy of a timeline still uses stays. It also removes what a stopped process left half made. It is refused while
any call is making pictures or renders, which holds `locks/derived.lock`, so nothing a running render is about to
join is ever removed. A shot that cannot be rendered as it stands (a take that no longer fits, a colour table or a
font file that is not there) has no piece, so its pieces go with the others; the result names each such reason,
with its timeline, under `notNamed`. The whole `cache/` folder can also be deleted while no call is running;
everything is rendered again when asked for.

## OpenTimelineIO

`exportOTIO` writes a timeline as `renders/<timeline>/<timeline>.otio`, for an editor that reads OpenTimelineIO
(DaVinci Resolve imports `.otio`). The `opentimelineio` package has no build for this Python, and the file is plain
JSON, so it is written directly, in the schema OpenTimelineIO 0.18 documents: `Timeline.1`, `Stack.1`, `Track.1`,
`Clip.2` with `media_references` and `active_media_reference_key`, `Gap.1`, `Transition.1`, `Marker.2`,
`ExternalReference.1`, `RationalTime.1`, `TimeRange.1`, `LinearTimeWarp.1` and `FreezeFrame.1`.

| Of the timeline | In the file |
|---|---|
| Picture tracks, sound tracks, the song | Tracks of the stack, in that order, the picture tracks from the bottom; `Video` or `Audio` |
| A shot that shows a logged source | A clip named `shot <number>`: its frames as the duration and the source time of its first frame as the start of its source range, both in frames of the timeline's rate |
| A shot's takes | The clip's media references, each under the take's name, with its `sourceIn` in the reference's metadata; the active take's name is the active key |
| Frames no shot covers | A gap |
| A constant speed, a held picture | `LinearTimeWarp` with the speed as `time_scalar` (below 0 for backwards); `FreezeFrame` |
| A crossfade | A `Transition` of the type `SMPTE_Dissolve` before the incoming clip: `in_offset` the frames it lies before the cut, `out_offset` those after |
| Any other transition | A `Transition` of the type `Custom`, named by its kind (`dipToWhite`, `wipeRight`) |
| A shot that shows another timeline | A clip whose reference is that timeline's file in the project |
| The song | A clip over the cut's frames from `songStart`, with the song map as markers at their times of the song: `beat`, `bar`, `section` (named in its comment) and `lyric` (its text in its comment) |

**Media is named by this machine's resolved paths**, as `file:` URLs: a file for another program can name no media
root, so the file belongs to the machine it was written on.

**Not carried**, there being no place for it in the format: masks and mattes; colour settings and matches; looks;
titles and text styles; adjustments and shots of one colour (titles, adjustments and colours are gaps named by
their shot, so the tracks keep their length); keyframes of any value; blend modes, opacity and transforms; the mix
(gains, fades, crossfades of sound, ducking, loudness, a picture shot's own sound); outputs and reframes; speed
ramps, which are written at their mean speed so that the clip covers the same stretch of its source, and generated
in-betweens; what a nested timeline holds; and how a transition other than a crossfade looks. Every result lists
this under `notCarried`, with the shots of this timeline it concerns by number.

**The file is checked by reading it back**: a reader of its own goes through the written JSON, adds up each
track's durations into frames, and every clip's frames, source start, speed, references and markers and every
transition have to be what the timeline says, worked out from the timeline and not from what was written;
otherwise the file is removed and the call refused. The file was also loaded with the real `opentimelineio` 0.18.1
once, outside this repository's tests. **Nobody has opened one in DaVinci Resolve**: what Resolve makes of the
references, the time warps, a negative `time_scalar` and the `Custom` transitions is not known.

## Pictures of the cut

Claude reviews the cut as stills. A picture's frames come out of the same pieces a render is joined from: the pieces
that hold the wanted frames are rendered or taken from the cache and joined as a render is, and the tiles are frames
of that join, each proven by its timestamp. With a tile width the pieces are drafts of that width; the view `frame`
without a width shows the frame at the timeline's size and final quality. Each tile is labelled with its shots
(`shot 12`, `shot 12+47` for two layers from the bottom, or `no shot`) over its frame number and time
(`f150 6.250s`), and the result lists every tile with its row, column, frame, time and shots. **Every picture of
the cut shows the composite**: what the layers, blends, opacities and transforms make of the frame.

- the view `frame`: one frame, by frame number or by a time of the timeline.
- the view `strip`: a frame with the frames before and after it in a row, or with `shot` that shot from its first
  frame to its last (every `step`-th frame, the last always shown; without a step, the step that gives at most
  twelve tiles); with `step` every so many frames, with
  `columns` in several rows, with `grid` each under coordinate lines: one picture that follows a mark, a move or a
  light through a shot and gives its place on each frame as numbers. With `region` (`[left, top, width, height]`
  in pixels of the timeline's frame, also on the view `frame`) every tile shows that part of the frame alone, up to
  the frame's own pixels: the close look a paint-out or a mask's edge is judged by, on many frames at once.
  With `output` every frame is the pair that the view `sheet` with `output` shows: the timeline's frame, bright
  where the output's window keeps it, beside the output's frame. **With `shot`, `step` and `output` this is the
  picture a moving reframe is timed by**: a window that is empty for some frames, and a thing the shot is about
  that happens outside the window, stand in it frame by frame (`columns` then counts pairs; left out, a row holds
  the pairs that lie within 3840 pixels). The middle of every motion track of the shots on screen is boxed in
  cyan on the timeline's frame, and a track the window does not hold is named under the tile (`not subject`); each
  tile of the result lists them under `tracked` with `inTheWindow`.
- the view `cut`: the cut at a shot's first frame: the frames before it and the shot's own first frames.
- the view `cuts`: every cut of a stretch, one row each, the frames before the cut on the left and from it on on the
  right, so the cuts run down the middle of the picture. A cut is where what shows changes, to another shot or to
  black. Cuts closer together than the frames shown either side share frames between their rows: a gap of one
  frame, or a shot of two, shows whole in each row it belongs to.
- the view `sheet`: one tile per piece that shows a shot, in cut order: the middle frame of the stretch over which
  the same layers reach the screen. Every patch, adjustment, title and lyric line starts and ends a stretch, so
  on a layered cut that is several tiles a shot; with `track` the sheet has one tile for each shot of that track,
  the frame of the cut in the middle of the shot, which for the picture track is the sheet of the cut's pictures.
  With `grid` every tile carries coordinate lines (to read off regions that several shots hold). With `output`
  every frame is a pair of tiles at one height: **the timeline's frame, bright where that output's window keeps
  it and dimmed (to 90 of 255) where the window crops it away**, the window's line drawn in yellow, and beside it
  that frame of the output with its text laid out. With `track` that is the one picture by which a vertical cut's
  reframing is judged shot by shot: a face the window cuts through stands half bright and half dimmed, next to
  the frame that shows half of it. `grid` then rules the timeline's tiles, so the centre that would hold the
  subject is read off the same picture; each tile of the result has its window, centre and zoom, the shot whose
  reframe decides, the share of the frame shown and the motion tracks on screen (`tracked`, as in a strip of an
  output). A sheet shows each shot's middle frame: a reframe that moves is judged with the view `strip` with
  `shot` and `output`.
- the view `transition`: the transition a shot comes in by, in rows: the frame before it, every one of its frames and
  the frame after it, each labelled with its layers (the transition as `3>4`), its frame, and what the transition
  mixes by there: `in 0.429` for a crossfade, `dip 0.500` and then `in 0.250` for a dip, `wipe 0.250` (the
  progress) for a wipe. The result gives each tile's exact progress; a transition of more than 98
  frames is read picture by picture.
- the view `matchCut`: the cut at a shot's first frame as a match cut is judged, four tiles in a row: the last frame
  of the shot before it, the shot's first frame, the two **half and half** and their
  **difference** (black where they are alike). Each shot is shown as its transform places it, over black and at
  full opacity, whatever its opacity and whatever transition lies on the cut; the shot before is the one that
  touches on the same track, or any shot named as `fromShot`.
- the view `nested`: a shot that shows another timeline, at frames spread evenly over it, in two rows: the cut's frame,
  and under it the frame of the shown timeline that the shot shows there, from that timeline's own pieces,
  labelled with that timeline's shots, frame and time.
- the view `shotTime`: a shot's own source picture, over a checkerboard and before its transform and opacity, at
  frames spread evenly over it, each labelled with the cut's frame, the source frame and time (`source f31
  1.033s`, or `made after f31` for a generated picture between frames 31 and 32) and the speed there.
- the view `layers`: the layers of one frame in a row, from the bottom: each layer that reaches the screen **alone
  over a grey checkerboard**, as it is laid on the stack (placed by its transform, at its opacity, the checkerboard
  showing where it is transparent; its blend mode is named, not applied), labelled with its shot and track and
  with its blend mode and opacity (`screen opacity 0.500`); last the frame as the render has it. The result also
  names the shots that cover the frame and are hidden. On a frame of a transition both its shots are shown, each
  as it is laid on, and the result names the transition with each.
- the view `mask`: a shot's masks on one frame (the shot's middle frame unless one is named), four tiles in a row:
  the shot's picture as its transform places it, over a checkerboard, **dimmed where the masks take it away** (to
  the level 90 of 255, so a soft edge shows as a ramp) **with the line of every drawn shape in yellow**; what the
  masks leave as black and white, white showing; the shot as it is laid on the stack, the checkerboard showing
  through; and the frame as the render has it. The result gives each mask with the numbers it has on that frame.
- the view `colour`: a shot's colour on one frame (its middle frame unless one is named) beside its neighbours', in a
  row: the last frame of the shot before it on its track, the shot **without its own colour settings**, the shot
  **with them**, and the first frame of the shot after it; each as its transform places it over a checkerboard,
  with its own settings and without its track's, and labelled with the mean and spread of its red, green and blue.
  With `scopes` (`waveform`, `parade`, `histogram`, `vectorscope`) a row for each holds that scope of each tile, and with
  `range` a last row the matte of one of the shot's ranges of colour.
- the view `motion`: a shot at frames spread evenly from its first to its last, in two rows, for following a
  keyframed transform as stills. On top the cut's frame as the render has it. Under it the shot's own picture
  before its transform, over a checkerboard, with **a yellow outline of what the frame shows of it** on that frame:
  a push-in is an outline that shrinks, a pan one that travels, a turn one that tilts the other way. The lower
  tiles all show the same stretch of the untransformed frame, wide enough for the picture and every outline, and
  are labelled with the scale, rotation, position and opacity; the result gives every value on each frame.

The layer tiles, the lower row of a motion strip, a time strip's tiles and a match cut's are not in any render by
themselves; they are made by the engine, by the passes a render makes them by, every source frame proven by its checksum as
in a render, and what is drawn on them (a checkerboard, a line) is laid on afterwards.

A sheet holds `columns` times `rows` tiles (a cut point sheet `rows` cuts), at most 100. A stretch with more is
shown up to the last tile; the result counts the rest (`shotsFollowing`, `cutsFollowing`) and gives `nextFirstFrame`,
the `firstFrame` that continues with the next sheet. So a cut of hundreds of shots is read sheet by sheet.

## Seeing over time, and hearing

The user of these tools sees still pictures and reads text and numbers. It sees no motion and hears nothing, and what it
can hold at once is small. Six tools tell it what a viewer and a listener would know, in words with times, in numbers, and
in pictures made to hold a stretch of time in one still. Five more do work on sound, make pictures, or ask another AI, and the operation
`followSound` has a picture go with a sound.

| Tool | Tells |
|---|---|
| `watch` | What happens to the eye: camera, cadence, what moves, people and text, light, what changes that no movement explains, how each cut meets a viewer |
| `listen` | What happens to the ear: loudness, sections, the beat and its alternatives, voice, drums, bass and the rest, words with their times, faults |
| `inspectMoment` | One moment, for a question: `what` is there, does a movement `hitch`, does a patch show its `seam`, does a title `jump`, how does the `cut` meet a viewer, what `sound` is there |
| `compareVersions` | Two versions, two takes, before and after an effect, or a mix against a reference: what changed to the eye and to the ear |
| `findMoments` | Moments of the library by a description, by a picture, or by what is said |
| `reviewCut` | A whole cut: what is worth a look, by how sure and how serious; how picture and sound meet; the score; what no measure can know |

**One shape.** Each names one thing (`source`, a logged clip; `timeline`, with `output` for one of its outputs, seen as a
draft and heard as its mix; or the `song`), one stretch (`start` up to `end`), and one level of `detail`: `whole`, `close`
or `moment`. An answer has `account` (lines), `findings`, `pictures` (files, each with why it was made; the first `showPictures` of
them, one unless told, come in the answer itself), `limits` (what was
looked at and what was not judged), `madeWith` (how each thing was measured, by which model at which version), and
`cursor` where the rest is in the next answer. **Every answer has a stated number of characters and stays under it**; what
gave way is counted under `leftOut`.

**One form for a finding** (`evidence.py`): what was `found`; whether it `is` a `fact`, something `expected` (a drawing held
on purpose) or something to `act` on, and then its `kind`: `certain fault`, `likely fault`, `to look at` (a measure found
something odd that may well be meant) or `matter of taste`; its `frames` as a start and an exclusive end; its `region`
(`[left, top, right, bottom]` in percent of the picture); `from`, for a cut, the shots and source frames it shows; `by`,
how it was found; how `sure` that is; `shownBy`, the frames that show it; and its `state`, a hash of the pictures or the
sound it was found on: an edit that touches them gives them another. `reviewCut` keeps what it found in
`review/perception/<name>/findings.json` and says next time what is gone, what is new, and how much of it stood on
pictures that have changed since.

**Nothing is called good.** A measure that finds nothing has found nothing; `reviewCut` says so in its second line and ends
with what cannot be known from any measurement.

Everything measured is kept on this machine, in `%LOCALAPPDATA%\reelwright\perception`, by the content it was measured
on, the measure's rule and the model's revision: 240 frames a file, so an edit of a cut measures anew only the stretches it
touched. The folder can be deleted at any time; what was bought from a service is in it too, and would be bought again.

### What is measured without a model

- **Movement** (`eyeMeasures.py`, `eyeFindings.py`). Between every two frames each pixel is followed by OpenCV's DIS
  optical flow, 480 pixels wide, there and back. The camera's move is the one shift, turn and scale that most of what
  could be followed agrees on; what is left is what moves in the picture. On drawn pictures moved by known amounts a pan
  is found within 0.02 pixels a frame, a push of 0.1 percent a frame within 0.006 percent.
- **Cadence.** Whether there is a new drawing on every frame, on twos or threes with some held longer, on one and then
  another, in layers of twos and threes, or each for as long as it stands, judged on what the camera's move leaves: a figure on threes over a background
  that pans on every frame is told as that. All of these are `expected`: drawn animation is timed by hand. The fault is
  even pictures played at another speed than their own, where a new one is due every 1.4 frames, say, and comes after
  one frame and after two in turns: that is told as a stutter with its rate. A frame shown twice or missing is told
  only in a motion that is even round it. A camera's move that comes in one step is a snap, with how far it went past its
  end; a drawing that stands for two or three frames between two others is a stretch or a smear, and no fault.
- **One drawing that is moved** (`eyeSlides.py`): a part of the picture that slides, turns or grows and stays the same
  drawing, line for line, which on a figure is the look of cut-out animation; with where, how far and how long. It was found in
  two drawn puppets and on no walking or turning figure of nine drawn clips. A cloud that drifts is told as well.
- **Sudden changes**: places that are another from one frame to the next by no movement, each against its own usual change,
  with what a moving thing uncovers taken off. They are candidates: a flash or a thing meant to pop up looks the same.
- **Text that stands too short** for 17 characters a second, or with less than 4.5:1 between its letters and what is next to
  them; **flashing** as the web's guideline counts it; **jump cuts**, by corners matched across the cut.
- **Sound** (`earMeasures.py`): loudness by BS.1770 (within 0.1 LU of ffmpeg's meter), spectrum, stereo; samples over full
  scale, tops cut flat, clicks, holes, ends cut short, mains hum, noise, sides that cancel, a level that ducks with the kick.
  A click under a drum hit is not found.
- **Music** (`earMusic.py`): hits by kind; the counts a piece can be beaten in, each with what speaks for it. The strongest
  reason is the drummer's: where kick and snare take turns, a beat is from the one to the other. On made drums of six
  kinds at seven tempos 41 of 42 were counted as made. Key and chords are a guess, and say so.
- **Together** (`eyeAndEar.py`): cuts against onsets, beats, bars and lines of words, always beside what cuts set blindly
  would have met; movement against loudness; mouths against the voice.

### What needs the optional models

| Job | Model | Licence | Fetched |
|---|---|---|---|
| People, faces, things named in words | `IDEA-Research/grounding-dino-tiny` | Apache-2.0 | 689 MB |
| Text read back | PP-OCRv6 (medium finder, small reader) | Apache-2.0 | 110 MB |
| A thing that turns into another; two people told apart | `facebook/dinov2-with-registers-base` | Apache-2.0 | 346 MB |
| What is near and far | `Depth-Anything-V2-Small` | Apache-2.0 | 99 MB |
| Finding by words or a picture | `google/siglip2-base-patch16-256` | Apache-2.0 | 1.5 GB |
| Voice, drums, bass, the rest | Hybrid Demucs, as torchaudio carries it | MIT | 335 MB |
| Words | `openai/whisper-large-v3-turbo` | MIT | 1.6 GB |
| When known words are sung (English) | `facebook/wav2vec2-large-960h-lv60-self` | Apache-2.0 | 1.3 GB |
| What sounds, by name; finding by sound | `facebook/pe-a-frame-small` | Apache-2.0 | 1.8 GB |
| Speaking a line (English, one voice) | `gradium/phonon-31m-en` | Apache-2.0 | 104 MB |

Each is there for what the measures above cannot do. From this folder, the packages and then the weights, which are
fetched once, at pinned revisions, into this machine's models folder:

```powershell
.venv\Scripts\python.exe -m pip install --only-binary=:all: --index-url https://download.pytorch.org/whl/cu135 --extra-index-url https://pypi.org/simple -e ".[perception]"
.venv\Scripts\python.exe -m videoEdit.modelRunner
```

Nothing is fetched unasked. Without them `watch`, `listen`, `inspectMoment`, `compareVersions` and `reviewCut` answer from the
measures and say in `limits` that no model was asked; the others stop with the line that is missing. The models run in a
process of their own (`modelWorker.py`), one at a time, which ends 90 seconds after its last job and leaves the graphics
card empty; a card with too little memory free stops the call with both numbers.

- **Something becomes something else** is the fault generated footage has most: a rope where a ribbon of light was, a face
  that melts into another. Every quarter of a second each patch of the picture is described by what it is, carried along the movement,
  and held against what it was. On generated drawn clips it found such changes that no difference between frames showed;
  a burst into flame that is meant, and a thing uncovered by another, look the same to it, so each comes close up in a picture.
- **Words** are written down from the voice part and laid on it letter by letter; `sure` is how plainly a word's own letters
  sound where it was laid. On a sung sample it was over 0.9 where the words were right and under 0.4 where they were not.
  What a listener can make out of the whole mix is asked by having that written down too.
- **A separated part** holds traces of the others, and a model makes up what was covered.

### Work on sound: this machine, or ElevenLabs

`workOnSound` parts a sound, lifts a voice out, writes down words, or lays the lyrics on the song and records their times in
the song map; `makeSound` makes a voice line, an effect or music. What they make is logged as a source, in the project's
`sounds` folder. The operation `followSound` writes keyframes that go with a part's level or its hits; they are told as stale
when the song, its place or the sound they follow changes.

**Who does it is chosen by the call**: `provider` is `local`, the models above, or `elevenLabs`, which **is sent the sound
or the text** and is paid. Left out, it is what the project states (`soundServices.json`, set by `spending`), and
without that `local`. One is never put in the place of the other. Everything but effects and music can be done here; no
model that makes those passes the rule for packages and licences. No review, comparison or render calls a service.

**Every paid call is in a ledger** (`%LOCALAPPDATA%\paidWork\ledger.sqlite3`, one for every server that uses `paidWork`), one entry a call. What it is thought
to cost is set aside before it is made, so two calls cannot spend one allowance; what it did cost comes from the
service's own answer, or, where that says nothing (music, separation, pictures), from its account of usage (`settle`). A call
the service refused cost nothing; one whose connection broke is `unknown`, counts against the limits, and is not made again
until it is settled. **Limits** a call (2000 credits), a project (20000) and a month (50000) stop a call before it is made;
`spending` sets them, and shows the totals beside what the account itself says is left. A result is kept by its
content, provider, model and settings: the same work is never bought twice.

**The key** is read from OpenBao (`services/elevenlabs/api`, field `apiKey`) through `facetClient`, a part of the `facet` server that is
not needed for anything else here:

```powershell
.venv\Scripts\python.exe -m pip install pyyaml==6.0.3
.venv\Scripts\python.exe -m pip install --no-deps -e ..\facet
```

Without it `provider` `elevenLabs` stops with that reason, and everything local works.

### Pictures

`makePicture` has a picture made from a description, and from stills of the library it is to go by, and logs it as a source in the
project's `pictures` folder. ElevenLabs makes it, **is sent the prompt and those stills**, and is paid; `provider` has to
say so, since nothing on this machine makes pictures yet. The models are Gemini's, OpenAI's and ByteDance's; the last are
refused until ElevenLabs' support has opened them for the account.

The service publishes no price of a picture and its answer does not say one. A kind that was bought before is thought to
cost what it did; any other needs `mostCredits`. On 2026-12-27 `gpt-image-2` at low quality took 48 credits,
`gemini-3.1-flash-lite-image` 206, and 309 with one picture to go by. The charge comes from the account a minute later
(`spending` with `settle`). A picture is bought once: its prompt, model, settings and references name it, and a call that
was cut off while it waited finds the same job again. `take` 2 makes another.

**For other servers**: `python/paidWork` needs nothing of reelwright's own. It is installed with it, and used as

```python
from paidWork import ElevenLabs, makePicture

made = makePicture(ElevenLabs("my project", "conceptPicture"), "a farm in the late afternoon", "gpt-image-2",
  {"aspectRatio": "16:9", "quality": "low"}, references=[pathOfAPicture], mostCredits=100)
made["file"], made["record"], made["ledger"]
```

It raises `PaidWorkError` with the reason; `ElevenLabs(...).ledger` has `totals()`, `entries()` and `setLimit()`, and
`settle()` asks what is still open.

### Asking another AI

`askOpinion` sends the pictures of one to eight moments, 1024 pixels at most, with one question to the Codex command line of this
machine, and nothing else. **The pictures leave the machine**, so no other tool calls it. Two versions come as A and B in an
order drawn by chance, without their names; it says first what it notices unprompted, then answers the question, and only
then is told what is `suspected`; it may answer that they are equal or that it cannot tell. What was sent and what
came back is kept in the project's `opinions` folder. It is worth asking about composition, readability, colour and
consistency, and weak on smoothness, rhythm, sound and faults of a frame or two.

### What stays beyond these tools

Whether a cut moves anyone; whether its rhythm feels right; what a face expresses; whether a sung line is sung well; whether
what stands out was meant. Where the eye goes is a rule of thumb that was held against no recording of eyes. A stutter in a motion
that is itself uneven, a click under a drum, and a small thing that changes slowly are missed.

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
days, the media cache, `mediaCache.sqlite3`, and the projects worked on lately, `projects.json`.

## Setup

The compositing engine is built first ("The compositing engine" says what that needs). Then, with Python 3.14, from this
folder:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ..\projectHistory -e .
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\reelwright" | Out-Null
if (-not (Test-Path "$env:LOCALAPPDATA\reelwright\mediaRoots.json")) { Set-Content -Encoding ascii "$env:LOCALAPPDATA\reelwright\mediaRoots.json" '{}' }
```

### Tests

The suite holds the few tests whose failure means the editor cannot be trusted, each of them broad and on real media it
makes itself: the right frames and the right sound in place (`testCut.py`, `testScene.py`), nothing stale after an edit,
damaged media refused and a render that was killed picked up again (`testCut.py`), an edit whole or not at all, by hand and
by several sessions (`testProject.py`), and the server over the protocol (`testServer.py`). Every frame of a generated clip carries its clip number and frame number as
colour bands, so a test reads back which frame a picture shows. The files run side by side, from this folder:

```powershell
cd python
$env:ffmpegFolder = 'C:\Program Files\WinGet\Links'
..\.venv\Scripts\python.exe tests\sideBySide.py
```

which prints each file's time and result and exits with 1 when any failed; file names after it run those alone. A new
feature is tried by using it, and gets no test of its own unless it can lose or falsify work.

The server is registered for no session. It belongs to the agent `editor` ([`agents/editor.md`](agents/editor.md)): Claude Code
starts it with that agent and stops it after the last one, and every other session knows of it only the agent's one line. The file
is put in place for all sessions with this machine's paths, from the repository's folder:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.claude\agents" | Out-Null
(Get-Content -Raw reelwright\agents\editor.md).Replace('<repo>', "$PWD").Replace('<ffmpegFolder>', '<folder holding ffmpeg.exe>').Replace('<mediaRootsFile>', "$env:LOCALAPPDATA\reelwright\mediaRoots.json") | Set-Content -Encoding ascii "$env:USERPROFILE\.claude\agents\editor.md"
```

A session that is to be the editor itself starts with `claude --agent editor`.
