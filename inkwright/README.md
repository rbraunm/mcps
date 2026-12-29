# inkwright

Drawing and animation made for Claude instead of for a person. There is no canvas and no brush: a drawing is data with
named parts, and Claude works by reading pictures and writing lines.

- **Every line keeps its name.** A drawing is changed by naming what is wrong ("the upper lid", "the shadow of the
  cheek"), and everything built on it follows. Nothing is ever painted over.
- **A picture is evidence, never paint.** Concept pictures are laid under a drawing to read places and colours from.
- **A project is a folder** of small JSON files with a history of its own: every edit is an entry with its reason, can be
  taken back, and says what it touched and what stayed.
- **What is shown is what is made.** Pictures, sheets and movies come from the same painter at any size.

| Package | Role |
|---|---|
| `python/artwork` | Curves and constructions, the model of a project's files (`models.py`), evaluation, the painter, edits, fitting to pictures, exposure sheets, movies; `crew.py` paints the frames of a shot in up to 12 processes that wait 5 minutes for the next one |
| `python/landscapes` | Painted places: recipes, the rules of what is far and repeated, depth, wind, the painter |
| `python/people` | A person as a body in space: bones, limits, volumes; poses solved, seen from any side, measured |
| `python/stage` | A shot staged: who does what when, seen from where, in plain figures; pictures with depth |
| `python/inkwrightMcp` | The `inkwright` MCP server: its tools |
| [`../projectHistory`](../projectHistory/README.md) | The history of a project folder, a package of its own |

## Tools

| Tool | Does |
|---|---|
| `createProject` | Makes a folder a project |
| `importReference` | Copies a picture or its crop into the project to draw from; with `clear` and `part`, brings in a whole drawing made elsewhere on a plain ground, without that ground, as a part a column exposes |
| `read` | How many things of each kind there are, and with `like` those of a name, a line each; one thing by its names; one value; a reference's colour at a place (`references.face@120,40`) |
| `edit` | Several changes as one entry of the history, all of them or none; `dryRun` tries, `look` shows before and after |
| `picture` | Panels side by side in one window, a row 1920 wide unless a width is said: parts, sheets, references, frames of shots; plain, lines, silhouette, grey, mirrored; one laid over another; a grid with numbers; on white, or on the `ground` it will stand on |
| `beside` | A drawing to be judged, as large as the film shows it: as it is, as it was when it was last kept, and its concept picture and the anchor side by side |
| `tryPoses` | Many poses of a person in one picture, black and small, as bodies, half way between, from several sides, with facts of each; views of a sheet before his body at the same size, its outline over them |
| `tryHead` | Faces of a head drawn by the change `head`, large beside the picture it came from and small as in a film; writes them for a stage |
| `headsBetween` | The drawings between two faces of two heads that share named points: somebody grows young or becomes another |
| `seeStage` | Frames of the layout of a staged shot, with its place, light and all that changes, marked LAYOUT |
| `playStages` | The layouts of staged shots as small films on twos, marked LAYOUT, two versions side by side, a sheet of them, and where the line is crossed |
| `play` | A shot as a movie, a sheet of its different drawings, and its exposure sheet in text: first a quick look, small and on twos at most, whole with `quick` false; with an alpha channel if `clear`; with `into`, handed to an editor in its layers |
| `export` | One thing as a PNG, clear where nothing is drawn |
| `history` | The edits, what differs between two states, edits taken back, points named, a thing kept as it is now |

## How things are described

Units are the drawing's own, x to the right and y down; angles are degrees clockwise from the right. A thing is named by
its address: `eye` is a part, `eye.marks.lid.weight` a value in it, `styles.skin`, `pens.outline`, `palettes.dusk`,
`poses.shout`, `sheets.heads`, `shots.C2`, `references.face`, `characters.smith`, `people.smith`, `stages.6.4` the things of the other kinds.

**A part** is a drawing: `points` (landmarks), `paths`, `constructions` (ellipse, blade, band, beside, between),
`controls`, and `marks` painted in their order. **A path** is knots a curve runs through: `"x,y"`, `"tip=x,y"`, a landmark
`"inner+2,-1"`, a spot on a line `"lid@0.4"`; after it `!` for a corner, `>angle` for the direction, `~1.5` for a
straighter curve. **A mark** is a stroke along lines with a width for each share of its length, a fill within lines, a
placed part, or a painted picture; `clip` keeps it inside other marks, `soft` spreads its edge over that many units.
A pen says how a hand
draws a stroke: heavier away from the light, thinner at corners and ends, `uneven` in width, `dry` at its edges. Colours are named styles, with a texture where they are to be grained, and a palette gives them others for another light: the styles it names take its colours, and if it has a `light` and a `shade` (what white becomes in that light and on its dark side) every other style is put into that light, its light colours by the one, its dark ones by the other. A part placed in another may have a palette of its own, which says what it is: an old man's grey over the hair anyone has, his skin on a hand anyone has. The palette of a column or of a panel is the light it all stands in and comes over those: what it names is so, and what it does not name keeps the colour its own palette gives it, in the column's light and shade if it has them. **A control** says what values are when it
stands at a number (`"keys": {"1": {"paths.lid.knots": [...]}}`) and passes evenly between.

**A shot** is an exposure sheet: a `frame` in units, `rate`, `length`, a `camera` with keys of x, y, zoom and turn, and
`columns` painted in their order.

```json
{"frame": [0, 0, 1536, 864], "rate": 24, "length": 41, "cast": {"smith": "young"},
 "columns": [
  {"id": "sky", "drawings": [{"frame": 0, "part": "eveningSky"}]},
  {"id": "smith", "pivot": [900, 700], "on": 2, "redrawn": 6, "palette": "dusk",
   "drawings": [{"frame": 0, "part": "smithCalm"}, {"frame": 15, "part": "smithAfraid"}],
   "moves": {"x": [{"frame": 0, "value": 900, "way": "hold"}, {"frame": 15, "value": 912, "way": "hold"}],
             "set.wind": [{"frame": 0, "value": -1}, {"frame": 12, "value": 1}]}}]}
```

A column shows each drawing from its frame on; `"part": null` shows nothing. Moves are `x`, `y`, `scale`, `stretch`,
`turn`, `opacity`, `passed` and `set.<control>`, turned and scaled about the `pivot`, which lies at x, y; `on` 2 looks them up every
second frame. `passed`, 0 to 1, is how far all the column's colours have gone to the style its `toward` names: a hand lies in a
night's dimness until a lamp is lit, `"toward": "night", "moves": {"passed": [{"frame": 0, "value": 0.3, "way": "hold"}, {"frame": 24, "value": 0}]}`. `way` is `hold`, `even`, `ease`, `in`, `out` or a curve of four numbers. `redrawn` draws the lines anew every
so many frames, which keeps a held drawing alive. Everything a wind moves has a control of the same name, so one set of
keys sways hair, cloak and grass together.

**A character** is one body and head under several versions: `{"versions": {"young": {"never": ["scar"]}, "old": {"always":
["scar"]}}}`. A part made for one version says so (`"version": "smith.old"`). A shot whose `cast` names a version refuses
drawings of another and what is never seen on that one, and `play` tells what the version always has and the shot does
not show.

## A person in space

`people/<name>.json` holds how someone is built, in head lengths: `bones`, `limits`, `volumes`, and the `poses` he is known in.
What is left out is that of a man of seven and a half heads. A pose says what is meant, and the joints are worked out from it:

```json
{"id": "pull", "facing": "left", "hips": 60, "twist": 20, "lean": [-6, 0],
 "feet": {"right": {"at": [1.7, 0]}, "left": {"at": [-1.8, 0.4], "toes": 75}}, "pelvis": {"forward": -0.3},
 "hands": {"right": {"toward": [1, 0, 0]}, "left": {"at": "neck+0.4,0,0.25", "elbow": "out"}}}
{"id": "strike", "like": "pull", "hips": -20, "hands": {"left": {"toward": [1, 0, 0]}}}
```

`facing` is the way of the action; places and directions of the stage are `[forward, up, to his left]` from it. `hips` turns the
pelvis from there to his left, `twist` the chest from the pelvis. A hand reaches `toward` a direction with a share of its length
(`stretch`), or is `at` a place: of the stage, or of the body with an offset forward, up and out as the chest stands. The
pelvis is as high as the feet allow, less `sink`. A bone is never stretched and a joint never goes beyond its limit: such a
pose is refused with what is missing.

`force` says what carries through the whole of him, in a word and how much, and words mix (`{"braced": 1, "wrung": 0.5}`): `braced`, his
weight dropped and thrown back against what pulls; `driven`, hurled forward off the rear foot; `reared`, the back arched and the head
thrown back; `ducked`, the head driven down between the shoulders; `wrung`, the chest wound open against the hips; `shrugged`, the
shoulders up at the jaw. `eye` is from where the pose is meant to be seen: `{"turn": -28, "height": 1.8, "distance": 9}`; near and low, it
lets a fist come large towards us and the man tower.

`tryPoses` comes before any drawing. Black and small, a pose has to say to a stranger what the person does; `blind` gives
that picture without names. The facts tell what the eye passes over: how much of an arm is lost in the body's outline, whether the
head stands clear, where the weight falls, whether an arm passes before the face half way to the next pose.

With `skin`, `clothes` (coat, trousers, boots with their styles and how they are cut), `drawn` (his heads and hands as parts, each
with the way it looks) and things `hung` at his belt, the change `figure` draws him in a pose:

```json
{"do": "figure", "at": "smithPull", "person": "smith", "pose": "pull", "light": [-0.75, -0.5, -0.45], "rim": "white"}
```

Each piece of cloth is drawn whole first: a line round it and inside that its `dark` style, the colour it has where the light does not fall, or black where it has none. On it lies what the light leaves, a few long shapes with corners. Sleeves are pulled straight or fold at
the inside of a bend, the skirt of the coat lies over a raised thigh, an arm lies before or behind him as it does in space. What
comes out is an ordinary part: `copy` it and `draw` the layers again that a pose deserves better, under their own names.

## The stage

Before anything is drawn a shot is staged: people in space, in their own plain clothes, seen by an eye, played in seconds. A folder
holds `people/<name>.json` (build, `look`, poses of his own), `people/everyone.json` (the poses anybody knows, at least `stand`; without it nothing is played) and a stage is a few lines:

```json
{"length": 58,
 "people": [
  {"who": "smith", "stands": [-2.2, 0], "faces": "jones", "does": [
   {"at": 0, "pose": "standHard", "face": "cold", "looks": "jones.eyes"}, {"at": 34, "pose": "pushes", "way": "sudden", "face": "rage"}]},
  {"who": "jones", "stands": [1.7, 0], "faces": "smith", "does": [
   {"at": 12, "pose": "touchesShoulder", "hands": {"right": "smith.leftShoulder"}}, {"at": 40, "pose": "thrownBack", "to": [4.6, 0], "way": "sudden"}]}],
 "eye": [{"at": 0, "on": ["smith", "jones"], "shows": "waist", "side": "right 38", "height": "chest"},
  {"at": 34, "shows": "knee", "height": "knee", "lens": "wide", "way": "sudden", "shakes": 3}],
 "light": {"from": [-0.8, 0.5, -0.3], "dark": 0.85}}
```

Lengths are head lengths, x to the picture's right, y up, z away; `at` is the frame by which something is reached, `way` how he comes
to it: `sudden` in 4 frames, `steady` in 12, `slow` all the time since the last, `cut` at once, or `over` so many. What is not said
stays. Places are three numbers or somebody's `head`, `eyes`, `chest`, `hips`, `rightHand`, `leftShoulder`, with `+x,y,z` behind.

Where somebody `looks` is a place by its name, a place in numbers, `{"place": [4, 6, -2]}`, or a direction, `[1, 0, 0]`: three bare numbers are never a place. The playing
tells when a head goes up or down by more than 25 degrees, how far, when and what he looks at, meant or not; of one who lies it says nothing.

**A stage is changed by its names.** `createProject` makes the folder a project where it stands, with everything in it; from then on `edit` writes `people/` and `stages/` with a
history, and a file changed by hand is taken in as before. An address goes by who somebody is (his `id` if he has one), by what a thing is, and by `@` and the
frame for what is told by frames; numbers count from 0.

```json
{"do": "set", "at": "stages.6.4.eye.@34.lens", "to": "long"}
{"do": "put", "at": "stages.6.4.people.smith.does.@12", "value": {"face": "rage", "looks": "jones.eyes"}}
{"do": "put", "at": "stages.6.4.things.lamp", "value": {"what": "ball", "at": "jones.rightHand", "glows": true}}
{"do": "copy", "at": "stages.6.4", "to": "stages.6.4b"}
```

The file says no more than it was told, in its own words, and is laid out anew when it is written. Before that it is checked: every field, who is in it, that he knows his poses and can
do them, and what its words name. A name that may be a mark of the place, or what `goes`, only the playing can tell. Somebody whom a stage needs, or a pose of his, cannot be taken away. Stage files in other
folders (`version`) are no part of the project.

`Played(folder, stage).picture(frame, width, height)` of `stage.staging` answers with the picture (RGBA, clear where nobody is), how many
heads away each pixel is, the eye (`eye.seen(places, width, height)` gives pixels and depth for anything else on the stage) and where
hands, heads and shoulders are.

### The whole of it: place, things and what changes

`Shot(folder, places, name, sung).picture(frame, width)` of `stage.playing` is the shot complete, and the tools `playStages` (films) and
`seeStage` (single frames) show it. `folder` holds `stages/<name>.json` and `people/`, `places` the rough places. Beside its people, things, eye and
light a stage file says:

| Field | What it says |
|---|---|
| `at` anywhere | a frame, or a moment of the song: `"take"`, `"take 2"`, `"take+4"`, `"beat 3"`, `"end"`; what is sung when is in `folder/cues.json`, which reelwright's `playFilm` writes |
| `place`, `places` | `"hill"`; `[[60, "cave"]]`, another place from a frame on |
| `states` | names of states of the place, or `[{"at": 20, "are": ["burning"]}]` |
| `light` | one, or a list, each with `at` and `over`. `from`, and either `colour` and `dark` or `palette`: a palette of the project whose `light` is the colour of the light and whose `shade` is what white becomes where it does not fall. People, things, the place and the drawn heads then stand in one light, and a scene's colours are changed in one place. `reach`: so many head lengths the light reaches over the place from where it burns, and beyond that the place sinks into its shade; it burns at its `lamp` (a mark of the place such as `candle`, somebody's place, or three numbers), without one at the fires of the place and what glows on the stage, and where there is neither among the people. Without `reach` the light is everywhere, as the sun's is |
| `goes` | `[{"what": "barn", "at": 14, "over": 16, "how": "dark from the edges"}]`: parts of the place, people, things or `"everything"`. `how`: `fades`, `to light`, `black`, `apart`, `apart from below`, or `dark`, `black`, `grey`, `back` with `from the edges`, `left`, `right`, `top`, `bottom`, `the hand` or `from smith.head` |
| `back` | 0 to 1, how far the place steps back behind the people: fewer tones, dim, near one colour and a little soft; `0.85` behind a face that weeps |
| `floods` | `[{"at": 80, "over": 10, "much": 1, "colour": "#ffffff"}]`: the whole picture goes over to a colour; `much` 0 brings it back |
| `line` | `["jones", "smith"]`, who is left and who right; where that is broken is told |
| `things` | also `fire` (`size` how high, `thick` how broad, `wick` one narrow flame, `leans`, `to` a blast, `colours`; `burns` on a sword or a staff makes it one of fire), `sword`, `staff`, `statue`, `leaf`, `cord`, `beam`, `stream`, `ring`, `light`, `cloudsPass`, `box`, `column`, with `moves` `[[frame, [x, y, z]], ...]`, `grows` `[from, until]`, `glows` yes, no or from a frame on, and `along` a way or `[{"at": 0, "along": [1, 0, 0]}, ...]`, between which a blade turns the shortest way |

**On a stage the people are drawn the same way.** Whoever wears what a figure draws (a coat, trousers, boots, a cloak; no shawl or braid yet) has his body in every picture of the stage as that drawing: from the body the stage has posed, seen through its eye, in the clothes of his `look`, lit as the slot is, with lines as fine as he is seen large. His head, neck and collar stay the stage's: a drawing hung on him, or his own in space. The hands are those `people/everyone.json` names under `drawn`, one for each shape a pose gives a hand (`fist`, `open`, `loose`, `holds`, `points`). `playStages` tells who is still a plain figure and why.

**The place is painted, the people are drawn.** The faces of a place carry no ink: where one of its things ends before another the line is its own colour, darker. They stand in the light of the slot as a drawing does, light colours in the colour of the light and dark ones in that of its dark side, a little lighter and darker in patches that lie on them and stay there when the eye moves, and beyond the reach of a light they sink into its shade. Things on the stage and the people keep their ink.

**A drawn head** hangs on somebody in place of his head in space, sized, leaning and as deep as that is, covered by what is nearer, in the light of
the shot and in all that changes. The stage says which one from which frame on, `"heads": {"smith": [{"at": 0, "drawing": "smithCalm"}, {"at": 30,
"drawing": "smithShouts", "over": 4}, {"at": 60, "drawing": null}]}` (`over` lets it come out of the one before, `null` gives him his own again; `tilt`, `size`,
`mirrored`, and `trembles`, 1 as in weeping), and `heads/smithCalm.json` in the stage's folder what it is:

```json
{"who": "smith", "picture": "smithCalm.png", "shadow": "smithCalm, shadow.png", "neck": [412, 980], "perHead": 760, "side": -45, "rise": 0, "tilt": 0}
```

`picture` is clear where nothing is drawn and has no shadow in it but the black; `shadow`, as large, is white where the drawn shadow lies, which the shot's light darkens. `neck` is
the pixel where the head sits on the neck, `perHead` how many pixels make a head length, `side` which way he looks in the picture (0 at us, 90 to the
right), `rise` how many degrees we stand above his eyes. `loose`, a third picture, is black
where the drawing is firm and the lighter the more it waves in the stage's `wind`, white at the tips of hair. `"collar": {"#8e2030": "collar", "#c79a34": "trim"}` names the flat
colours in which cloth is drawn and what of his clothes each is (coat, collar, trim, shirt, cloak): it takes their colours and the light and shade of his breast, and his own collar is
left out. `jaw`, a line from ear to ear, is needed only where the chin
is another than a common one: no cloth of his own comes above it. Seen more than 25 degrees off its side, it is refused; the eye stays
where the stage has it, and the playing tells what covers the drawing.

A field, a name or a word that is not known is refused with those that are: the shot shows a red board that says so. A place, `places/<name>.json`, is flat faces in plain colours:

```json
{"colours": {"wall": "#7a4a58"}, "marks": {"door": [4, 0, 9]}, "parts": {
  "sky": {"far": true, "faces": {"wall": ["-900,0,900 900,0,900 900,900,900 -900,900,900"]}},
  "tree": {"stands": [[3, 0, 8, 40, 1.2]], "without": ["burned"], "faces": {"wall": ["0,0,0 1,0,0 0.5,4,0"]}}}}
```

What a place has too much of is not said face by face but grows from a few numbers and a seed, in any part (fields and what they mean in `stage/growing.py`):

```json
"sky": {"gradient": [[-90, "ground"], [0, "glow"], [8, "blue"], [90, "night"]]},
"clouds": {"clouds": [{"colour": "cloud", "lit": "cloudLit", "count": 40, "band": [6, 50], "long": 30, "high": 4, "slant": 12, "torn": 0.8}]},
"tower": {"courses": [{"joint": "black", "stones": ["stoneWarm"], "corner": [0, 0, 9], "sides": [[12, 0, 0], [0, 20, 0]]}],
  "shades": [{"colour": "black", "corner": [0, 0, 9], "sides": [[12, 0, 0], [0, 20, 0]], "edge": "left", "reach": 0.4}]}
```

`gradient` is the sky by degrees above the horizon; `clouds` torn streaks on it, round a `centre` if they wheel, or flat on a `level` below one; `peaks` jagged mountains; `blades` grass;
`fires` living fire on a spot or a wick; `courses` the joints of stones and boards; `cracks`; `shades` a dark that lies along one edge of a wall and ends in points. The colours are names. Faces of a place get thin lines in
their own dark where they end or bend, weaker with the distance, so that the people's stay the strongest; what grows gets none. A part that fills the picture right before the eye is told.

`far` goes with the eye behind everything, `veil` (0 to 1) is painted over what lies behind it, `stands` are places, turns and sizes, `only` and
`without` name states.

**A place drawn in parts.** Where the eye hardly travels a place can be a drawing instead: its parts, ordinary parts of the project the stage lies in
(`parts/<name>.json`), each on a wall so far `away` from the spot it was drawn from, or on the ground at a `level`:

```json
"painted": [{"at": [0.5, 5.2, -17], "around": 0, "focal": 996, "middle": [836, 600], "without": ["night"], "layers": [
  {"name": "ground", "part": "hallFloor", "level": 0, "beyond": "stone"}, {"name": "wall", "part": "hallWall", "away": 62, "beyond": "ink"},
  {"name": "hanging", "part": "hallHanging", "away": 55, "waves": 1.3}, {"name": "sunbeam", "part": "hallBeam", "away": 50, "veil": 0.4}]}]
```

Seen from `at`, looking `around` degrees to the right, it is the drawing itself: `focal` is how many units of it a thing one head large and one head away measures,
`middle` the point straight ahead on the horizon. When the eye moves the parts shift against each other. `beyond` is the style that goes on past the edge of a part, `waves` how far
the lower end of hanging cloth swings, `moved` shifts a part to the right and up. What `goes` may name each part. Faces, `parts` and marks may stand in the same file; people
stand on the ground and throw their shadows on it. It holds while the eye goes a third of the way to what it looks at, or round it by some 15 degrees.

A low eye (`ground`, `knee`) stands so far off that it looks up at somebody and not under him. Where `waist` to `eyes` is asked for and the
face is turned away or something stands before it, the eye goes to the nearest side from which the face is free, by the same way from one cut to the next; `Played.told` says
where and how far. Who wants somebody's back says `his back`, or goes round him by more than 110 degrees. A light from below leaves a shape on
every face. `"becomes": [{"who": "jones", "at": 4,
"over": 70, "share": 0.5}]` lets somebody go over into another person: every number of his body, hair, face and clothes is on its way from
frame 4 on, the hair takes its new colour from the roots, and what cannot be between the two changes at half. A face is a word or several and how much of each, `"face": {"grief": 0.6, "calm": 0.4, "trembles": 0.5}`; from one to the next the eyes go first, then the brow, then the mouth. `look` of a person
has the build of his face (`face`: chin, nose, soft, wide, eyes, brow), his hair as one mass of locks (length, fringe, thick, rough, crown, wave, swept, tips, streak) and his coat with its `collar`. `"threads": true` at one of the people puts black threads into the whites of his eyes.

## From a staged slot to a drawn shot

A stage is a layout: it says who is where, what he does when, and from where it is seen. Its pictures are marked LAYOUT and are never the film's. The
film's picture of a slot is a shot of drawings, and the change `expose` makes its beginning from the stage:

```json
{"do": "expose", "at": "slot64", "stage": "6.4", "places": "<the folder of the rough places>"}
```

For everybody whose sheet has a head the shot gets a column: that head, joined to his neck where the stage sees it, as large and as tilted on every frame,
and from frame to frame the pose his sheet gives the word of his face, each from half way into the time he takes to come to it. What comes out is an ordinary
shot: its drawings, keys and camera are changed like any other's, and `play` plays it. `expose` tells what the drawings do not follow: who has no drawn head,
on which frames he is seen from a side no head of his is drawn for, a face shown as another (the head's `standIns`; without one a word that has no pose is refused), the
light of the slot. The same stands in the shot's `about`.

**A person's sheet** is `drawn` in `people/<name>.json`: his heads and hands as parts.

```json
"drawn": [{"part": "smithHead", "shows": "head", "faces": 40, "rise": -8, "points": 5, "unitsPerHead": 1400, "joint": [700, 950], "set": {"longHair": 1},
  "palette": "storm", "says": {"cold": "smithCold", "pain": "smithPain"}, "standIns": {"grief": "pain"}, "collar": false, "said": "this one is great"}]
```

`faces` is which way he looks in it (0 at us, 90 to the picture's right), `rise` from how far above his eyes it is seen, `points` how far it leans as
drawn, `joint` the place in it where the head sits on the neck, `unitsPerHead` how many of its units make a head length. `says` names for each word of a face
(those of a stage: calm, afraid, rage, grief, laughing, smile, cold, awe, cry, pain, closed, greed, empty) the pose that is it; a pose may be of another part, a
whole head drawn for that face. `standIns` names for a word that has no pose yet the word shown in its place. `palette` is the light it stands in where the light of a slot names none. `collar` says that the drawing brings his collar, so that his own in space is left out. `said` holds what the owner said of the drawing, in their own words; while it is empty `expose` tells that they have not spoken of it.

**In the layout the same heads hang.** Whoever is seen through a whole slot within 25 degrees of the side one of his heads is drawn from, as drawn or turned over, and whose every face that head has a pose or a stand-in for, has it on his neck in the stage's pictures, in the palette of the slot's light, in place of his head in space and of any picture hung there. `playStages` and `seeStage` tell of whom this does not hold and why, and the record of a played slot names the head each person is shown with. So a head drawn once for a side stands in every slot that sees him from there, and a new side or a new face is seen in all of them at the next playing.

**Judged at the size it is shown.** `beside` shows a part, a sheet or a frame of a shot 1920 wide, the same as it was when it was last kept, and its concept
picture and the look's anchor side by side. The kept one stays unless the new one is clearly nearer to what it is aimed at. `history` with `keep` names the
state as it is now the one a thing is kept at; with `takeBack`, at the point `beside` names, it goes back.

## Drawing from a picture

1. `importReference` the concept picture, saying where the drawing's 0,0 lies in it and how many of its pixels make a unit.
2. `picture` it with a `grid`, large, one window at a time, and read places off it.
3. `edit` with one `draw`: every layer from the back to the front, its knots as `"x,y x,y! ..."`. With `seen`, the window's
   left and top and the `pixelsPerUnit` of that picture, the knots are written in its pixels as read. A shape that runs
   through several enlarged pictures has `seen` as those windows by name and says among its knots which was read where:
   `"seen": {"head": [400, 100, 2.5], "lap": [400, 500, 2.5]}`, `"knots": "@head 700,880! 650,780! @lap 60,935! 120,950!"`.
4. `picture` the reference and the drawing side by side in one window; name what differs; draw those layers again.
   The light table, a panel of the reference with `over` the part, shows each miss as a place.

A colour is read, not judged by eye: `read` with `references.<name>@x,y` gives the reference's colour about that place in units.
What holds as a construction for a figure in hard light is its anatomy stated as separate shapes: a neck in a collar, shoulders
that slope, each sleeve a shape of its own with a dark line where it leaves the body, legs with a lit side, boots with a foot;
then the shadows as a few long shapes lying on them, thin pale shapes on the edges a light catches, thin lines last. The whole
figure as one lit outline with dark wedges on it, or as one dark mass with lit bands, reads as cut paper, and so do mirrored
halves. Leave the knots unmarked and let `corners` find the corners (about 40 for cloth): an outline that turns a corner at every
knot reads as shards beside a head whose outline flows. A body typed for one shot has not passed a reader, whatever its
construction; what passes is a sheet, as heads have: the body drawn once, large, in parts with their joints, and posed by a shot.

**A body sheet** is one part that places the others: legs, torso, each upper arm with its forearm placed under it at the elbow and the hand under the forearm at the wrist, a piece of the garment over the top of each shoulder, the head. Each limb has its joint at its 0,0 (move the windows it is read in by the joint), and a control with keys on `marks.<id>.turn` turns what is placed there; the body hands them on by `marks.<id>.set.<control>`, so that a shot sets `shoulderNear`, `elbowNear`, `wristNear`. A sleeve's top is round about the shoulder and turns under the piece laid over it; one that follows the shoulder's slope sticks out as a horn when the arm lifts. The head turns about the neck by keys on both its `turn` and its `at`. Drawn large toward one concept of the whole man with his arms clear, a garment holds as one dark shape with its lit bands laid on it, each band one layer from where it starts to the hem, through every window it was read in: typed window by window, folds end in level cuts and read as blocks. A sleeve wants a dark band along its inner edge, or arm and body merge; its folds start at the shoulder or the crook of the elbow, or they read as chips. A shot poses the sheet by `set`, gives an arm another hand by `swap` with the path `armNear.forearm.hand`, puts it into its light by the column's `palette`, and names the lights that give it `edges` and `shadows`. A wide sleeve bent far is two stiff tubes: stage the figure so that the arm reaches with a small bend, or swap a drawn arm in. A thing a figure stands behind and touches, a chair, is a drawing of the
shot and not part of its place. An edge of light that a light in the shot gives is not typed: the column names the light in `edges`.

```json
{"do": "draw", "at": "smithFace", "seen": [540, 160, 2.969], "layers": [
  {"id": "face", "fill": "skin", "line": 6, "knots": "735,205! 850,150 970,135 1090,155! 1310,330! ..."},
  {"id": "cheek", "fill": "ink", "knots": "645,862! 720,890! 780,870 ..."},
  {"id": "frown", "line": 7, "knots": "1115,370! 1180,410 1210,480!"}]}
```

## The drawings in between

A thing that moves is drawn at two places, and the tool makes what lies between. The second key is a `copy` of the first,
posed: `bend` turns what lies beyond a line about a place, as a hand turns at the wrist and a forearm at the elbow, with
`fade` for an outline that is to stay whole across the joint; `draw` gives single layers of the copy their new shape, with
as many knots as before. `carry` then gives the first drawing a control that carries it into the second, straight or, with
`about`, on arcs round that place. A column moves the control, and every frame in between is a drawing of its own.

```json
{"do": "copy", "at": "arm", "to": "armLow"},
{"do": "bend", "at": "armLow", "across": [[1090, 520], [1140, 600]], "toward": [1300, 400], "by": 18, "about": [1110, 560], "fade": 40},
{"do": "carry", "at": "arm", "to": "armLow", "control": "low", "about": [640, 900]}
```

A path that both drawings have has as many knots in both, or `carry` refuses; what only one has is told and stays as it is.

A thing in a column whose outline has a character, cloth in rags, a cloud that turns as one drawing, takes a fill's `edge`, the
same as a landscape's: `{"id": "bank", "fill": "cloudDark", "edge": {"rule": "torn", "size": 12, "turn": -30}, "knots": "..."}`
has tongues that point along `turn`; `broken` is rock, `brushed` a loaded brush. The ground a shot stands on is not typed as
parts in columns at all: a sky, cloud, ranges, woods and rock typed as a few fills read as cut paper. They are a landscape.

**Take a thing as it lies in the picture.** `take` names one thing, points at it and says what colours it is of; the picture says
where exactly it lies. What comes back are closed shapes of few knots with their corners, stacked so that none gapes against the
next, or with `ink` single strokes with their widths. Everything after that is ordinary: knots, marks and styles to correct.

```json
{"do": "take", "at": "oldStone", "reference": "hill", "window": [210, 610, 210, 90], "points": ["300,640"],
 "tones": [{"id": "lit", "like": ["#dcb3a0", "330,650"]}, {"id": "shade", "like": ["250,670"]}, {"id": "crack", "like": ["#30305a"]}],
 "leaveOut": ["#808d27", "#0b2f86"]}
```

- `tones` go from the lowest to the uppermost, their colours as `#rrggbb` or as places to read them at. A tone without
  colours is what the thing closes in of its surroundings' colours: leaves before a meadow of the same green.
- `leaveOut` names the colours beside it, `points` the pieces that are meant, `outline` (instead of `window`) cuts by hand.
- `hand` is the smallest thing one would draw by hand, in units: smaller specks go to the tone round them, and with `straight` the edges run from corner
  to corner. A place taken without it is a traced picture of hundreds of pieces; with it a column is five.
- `bridge` is the widest gap in the ink that is no way out, and with `ink` the widest a line is drawn through.
- `behind` names things drawn already that stand before this one: under them it goes on.
- A thing that runs out of its window is refused: it leaks into its neighbour, or its side belongs in `open`. So is one of
  more than `most` pieces: one thing at a time, never a whole picture.

At a landscape's mark (`landscapes.hill.parts.near.marks.stone`) the same change draws that mark.

**A head from a picture.** `head` draws the whole head at once, with every tone, and takes off the skin what a face moves:

```json
{"do": "head", "at": "smith", "reference": "smithSheet", "window": [0, 0, 440, 455], "keep": "0,0! 440,0! 440,220! 318,345! ...",
 "ground": ["#1c2433"], "ink": ["#08080a"], "tones": [{"id": "hair", "like": ["#7a111c"]}, {"id": "skin", "like": ["#d6a080"]},
  {"id": "shade", "like": ["#634840"]}, {"id": "white", "like": ["#e0dcd8"], "within": ["nearEye"]}, {"id": "iris", "like": ["#6a7488"], "within": ["nearEye"]}],
 "middle": "320,186", "mouth": "314,269", "side": 38, "eyes": {"nearEye": {"off": "238,164! 262,167! ...", "upper": "244,170 256,171 270,172 286,176 300,188",
  "lower": "248,173 258,182 272,188 286,191 300,190", "iris": "280,180", "size": 15}},
 "loose": {"mouth": ["284,262! 346,262! 346,298! 304,298!"]}, "shadows": {"below": {"within": ["200,100! 400,100! ..."]}}}
```

- `keep` goes round what of the picture is drawn, neck and collar with it. The ink's fine lines, which `take` loses under their soft edges, stay.
- `waves` names the tones that go with the wind, the hair's, and `ink` with them where the hair is black; `collar`, `{"cloth": "collar", "gold": "trim"}`, those
  that are cloth, so that a stage gives them the colours of his clothes; `tilt` says how far the head leans as drawn.
- `points` (`{"crown": "230,8", "chin": "300,350", ...}`) names places that another head has too, eight at least: `headsBetween` leads one over into the other by them.
- `middle`, between the eyes, and `mouth` say how large the head hangs on a stage: a head is three times as long as they are apart. An open mouth reaches far
  down; `mouth` is where its line would lie if it were shut, just under the upper lip, or the head comes out too small.
- A tone with `style` takes a style that is there, so that two heads of one man share their colours. A thing of the same colour as another, a gold collar as dark as the
  shaded skin, goes into `loose` by its outline, and a tone of its own has that name in `within`.
- Eyes without white and iris, of fire or without any lid that shuts, leave out `upper`; other eyes are parts then, and a pose swaps them in.
- `head` once more on the same name draws the head and the `...Own` parts anew, and what was changed in them by hand is gone: change a copy of them.
- `skin` and `shade` are named so; the drawn shadow is a part of its own, `smithShadowOwn`, and each entry of `shadows` another, for a light from that side.
- The part gets the controls `lids` (0 open, 1 shut), `lookX`, `lookY` (-1 to 1), `brows` and `light` (0 the picture's own, 1 left, 2 right, 3 below,
  4 above, -1 none). As the picture has them, the features lie in `smithNearEyeOwn`, `smithMouthOwn` and so on.
- Another mouth or tears are parts drawn with `draw`, and a face is a pose: `{"do": "put", "at": "poses.smithShouts", "value": {"part": "smith",
  "set": {"lids": 0.2, "lookX": -0.5}, "swap": {"mouth": "smithMouthWide"}}}`. A lock, a lid's line or a colour is changed like anything drawn, by `set`.
  A part that lies deeper is named through the parts it lies in, mark by mark: `"swap": {"armNear.forearm.hand": "handFist"}` gives a body's near arm
  another hand, in a pose, a shot's drawing, a column's `swaps` or a panel of `picture`. A path that reaches into a part swapped away is refused.
- A drawing seen more than 25 degrees off its side is refused by the stage. Three to a person are enough for most: from the front, three quarters and from the side;
  between them it changes on a blink, a cut or a turn of the head.
- `tryHead` shows faces and, with `into`, writes them with neck, size and side for a stage, where a drawn head hangs on somebody.

The other changes: `put`, `set` (to, times, plus), `remove`, `copy`, `sway` (controls that
move hair or cloth as one field), `locks` (hair or torn cloth as named locks: each a tongue from
its root to its tip in an arc, its dark under it as a wedge, painted in their order so that each lies
on the one before; `wind` names controls that carry the tips, the longer the lock the farther; `clip` names shapes of the part they lie
within and nowhere else, as dark tongues on a sleeve stay within the sleeve),
`bring` (things of another project with all they need).

## Fire

A living fire is one file, `fires/<name>.json`, and lies on a column of its own (`"drawings": [{"frame": 0, "fire": "camp"}]`), without
any glow round it: that is made in the finish, and the light it throws is a light of the shot.

```json
{"shapes": ["0,300! 20,240 200,225 390,245 400,300!"], "size": 180, "tones": ["orange", "yellow", "pale"], "cycle": 12, "seed": 3}
```

What burns is `shapes`, the outline of a part (`"of": "blade"`), or one narrow `flame` (`at`, `height`, `width`). `size` is how high the
tallest tongues shoot, `broad` how broad they are of that, `density` how many, `towards` which way, `rise` how many times its size
it climbs in a second, `sway` how far tongues bend. `tones` go from the outermost to the heart. A drawing is a twelfth of a
second, and after `cycle` of them the fire begins again. What is slender
keeps its own shape with a thin rim and burns on one side alone, the first of its outlines, with a few unequal tongues, most of them
near the place `most` names; swung, it draws a short torn trail. The column
moves it as anything else; what has risen from it stays where it was then, so a swung blade drags its fire behind it. The
move `left`, 1 to 0, puts it out.

## Landscapes

A painted place is one file, `landscapes/<name>.json`: a `frame`, a `palette` (a colour, or a wash: rows of colours over a box), a
`wind`, and `parts` from the farthest to the nearest. A part has a `depth`, the ground at the lower edge of the picture being 1 (one
number, or two or three places `[x, y, depth]` of a plane that leans), and `marks`:

| Marks | What they are for |
|---|---|
| `drawn`, `area`, `line` | Things drawn for their place: taken from a reference, or set by hand, with an `edge` (torn, broken, brushed) if wanted |
| `crowns`, `trees`, `grass`, `strokes`, `litter`, `ripples`, `masonry` | What is far or repeated, made by a rule and a seed |
| `tree`, `fir`, `bush`, `stone`, `crystals`, `glow` | Single things by a rule, for a rough state |
| `fitted` | A reference painted over in strokes within an outline: a quick rough state, with the reference's own manner |

What a mark draws by chance hangs on its own name and seed, so a change to one leaves every other as it was. `within` keeps a
mark inside another, `soft` spreads it, `magnified` is the range of magnification it is drawn for: a thing drawn anew for the near
view stands in for the one of the wide view. A part's `grade` puts it in another light. The wind bends what is rooted (`sway`,
`stir`, blades) in gusts that travel, held on `on` frames; `drift` slides a part, as clouds do; `wheel` turns it about its `pivot`, so many degrees a second, and `flat` is how much lower
than broad that turning is seen, for a storm that wheels overhead.
`built` gives flat faces by their corners in space, `"x,y,z"` seen from the landscape's `eye`, for halls and what a camera passes.

A place painted by rule, without `fitted`, is typed from its concept picture enlarged with a `grid`: an `area` for each mass, its
`edge` torn along the way that mass flows, `strokes` over it in two neighbouring tones (few and large for a body, more and
smaller for what is lit; `within` keeps them inside rock), a paler area and a lit one on the side of the light, mist as soft
areas between the ranges. A cloud is three such tones, never one fill. A thin curved strip begins on a corner (`!`), or its end
bulges.

A shot takes a place by `"landscape": {"of": "hill", "front": ["fence"], "soft": ["valley", 4]}`: the parts named in `front` stand
before its columns, those up to the one in `soft` are out of focus; a column with `behind` stands next behind the part it names. `lights` take the place of the light it was painted in: each has a
`colour`, keys of `amount` and, for one with a place, of `x`, `y` and `reach`, the parts it falls on (`of`), and falls off softly or in
torn `steps`; what none reaches is black. Its `colour` may be keys too, `[{"frame": 12, "value": "#262834"}, {"frame": 44, "value": "#2b2b2d"}]`,
for a room whose colour drains. A light of the landscape puts its edge on a column that names it in `edges`, `"edges": [{"light": "candle", "width": 4}]`: a band of the light's colour along the column's outline where that turns toward the light, which comes and goes with the light's `amount`, breathes with it and fades as it does toward its `reach`; for a light without a place the edge says `toward` where it comes from, across and down, `[-1, -0.2]`. The edge follows whatever the column shows on that frame, so a posed figure needs none typed for it. The same light throws the column's shadow on the ground when the column names it in `shadows`, `"shadows": [{"light": "candle", "long": 0.8, "down": 0.09, "dark": 0.7}]`: what the column shows, laid down from where its `pivot` stands (give a figure its pivot at its feet), `long` times its height to the side away from the light and `down` times its height down the picture, `soft` at its edge; it comes and goes with the light. A sheet stands on no shadow of its own. A mark that is `shownBy` a light is there only as far as that light reaches: with
`steps` of 1 and a `reach` that grows, a sky is torn open over a storm painted beneath it, and a second light a little farther
out shows a white edge that runs before the tear. Such a light names the part it shows in `of`, or it also floods everything
it passes over. `during`, `{"wall": [0, 40], "rubble": [40, null]}`, says from
which frame to which a part is there; a part that `waits` is in no picture until a shot says so. Its camera then has `aside`, `rise` and `forward`, its own way
through the place, and a column with a `depth` moves as what stands there does. `picture` shows `landscapes.<name>`.

## Handing a shot over

`play` with `into`, a folder, writes every column and the landscape behind and before them as films of their own with transparency
(what never changes as a picture), and `layers.json`, which states them from the back to the front. The shot's camera is in each of
them, its way through a landscape too, so they fit on one another as they are. What gives light, a column with `isLight` or a fire, a part of the
landscape with a `halo`, is named `isLight` and comes without its halo: the editor spreads its light. A part of the landscape that is haze alone is a film to be added. Handed over
again into the same folder, a shot keeps what `layers.json` says besides: blend modes, opacities and the editor's `operations`.
[reelwright](../reelwright)'s `bringDrawn` takes such a folder whole.

## History

The project's history is a private git repository inside it (`history.git`) with a line for each edit; it takes about the
same few milliseconds however large the project is. A file changed by hand is taken in at the next call as an edit of its
own, and one that no longer reads is told. `inkwright.json`, `styles.json` and the folders `parts`, `poses`, `sheets`,
`shots`, `landscapes`, `fires`, `references` and `characters` are the project; `media` holds the pictures, and the outlines a landscape's marks have taken from them, by their content, `cache` what can be worked out again, and `review` what
was made to look at.

## Setup

Python 3.14 and ffmpeg.

```powershell
python -m venv inkwright\.venv
inkwright\.venv\Scripts\python -m pip install -e projectHistory -e inkwright
```

The server is registered for no session. It belongs to the agent `artist` ([`agents/artist.md`](agents/artist.md)): Claude Code starts
it with that agent and stops it after the last one, and every other session knows of it only the agent's one line. The file is put
in place for all sessions with this machine's paths, from the repository's folder:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.claude\agents" | Out-Null
(Get-Content -Raw inkwright\agents\artist.md).Replace('<repo>', "$PWD").Replace('<ffmpegFolder>', '<folder holding ffmpeg.exe>') | Set-Content -Encoding ascii "$env:USERPROFILE\.claude\agents\artist.md"
```

A session that is to be the artist itself starts with `claude --agent artist`.

Tests: `inkwright\.venv\Scripts\python -m unittest discover -s inkwright\python\tests`
