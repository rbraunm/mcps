"""Operations on what the engine draws beyond a shot's clip, transform and colour: effects, expressions, links between shots,
depth and the camera, the shutter, drawings, text that moves by its parts, and looks made of several of these."""
from fractions import Fraction
from typing import Literal

from editSurface.layerOperations import Given
from editSurface.registry import Exact, Point, operation
from videoEdit import animeLook, layerEffects, layerOperations, sceneSpace, songMap, textMotion
from videoEdit.keyframes import isKeyed
from videoEdit.projectFiles import ProjectError


def setEffect(edit, kind: Literal[tuple(layerEffects.kinds)], shot: int | None = None, track: str | None = None, place: int | None = None,
    values: dict[str, Exact] | None = None, options: dict[str, str | int | None] | None = None, pins: list[list[Exact]] | None = None,
    space: Literal["picture", "frame"] | None = None, off: bool = False):
  """Puts an effect on a shot or a track; the kind alone gives something worth keeping. Its numbers are values like any other
  (setKeyframes with effect1.amount, 1 being its place in the list), in pixels of the timeline's frame and degrees. A new one
  goes last; place replaces or changes the one there; off takes it away. space: picture is before the shot's transform, frame
  after its colour. pins: [x, y, toX, toY] each bend a still where it is
  one flat picture: hair, cloth, breathing, a tilt of the head, with pins of their own on what stays. A limb that swings is a part cut
  out and linked (linkShot), or drawn.
  The kinds, their values and (options):"""
  layerOperations.setEffect(edit.cut, kind, shot, track, place, space, off, options, pins, **(values or {}))


setEffect.__doc__ += "".join(f"\n  {name}: {', '.join([*kind.values, *(f'({option})' for option in kind.options)])}" for name, kind in
  layerEffects.kinds.items() if name != "pins")
operation("layers", "blur bokeh glow bloom haze diffusion film grain chromatic light rays warp ripple distort corner pin puppet bend mesh echo ghost "
  "tilt lens fisheye whip pan streak")(setEffect)


@operation("layers", "formula script wiggle sway pulse on the beat react drive procedural")
def setExpression(edit, value: str, expression: str | None, shot: int | None = None, track: str | None = None):
  """Has a value follow a line of arithmetic on every frame, on top of the number or keyframes it has, which stand in it as
  value; null gives those back. Of a shot, a track, or with neither the camera (camera.x). Names: value, frame, time (seconds of
  the shot), timelineFrame, timelineTime, length, width, height; shot(12).positionX, shot(12, -5).scale (5 frames earlier),
  track("V1").opacity, camera().x; beat(), beat(2), bar(): 0 to 1 from one to the next, with the song's beat map; sin and cos of
  whole turns, abs, min, max, floor, round, sqrt, pow, clamp(x, low, high), mix(a, b, share), smooth(low, high, x), step(edge, x),
  pulse(x) (1 falling to 0 in every whole of x), noise(x, seed) (a smooth wander, -1 to 1), random(n, seed); + - * / % **,
  comparisons, a if b else c. A beat's push: "value * (1 + 0.04 * pulse(beat()))". A sway: "value + 20 * noise(time, 1)"."""
  layerOperations.setExpression(edit.cut, value, expression, shot, track)


@operation("layers", "parent child attach rig null group carry")
def linkShot(edit, shot: int, parent: int | None):
  """Links a shot to another, whose position, scale and rotation, and its parent's, then carry it along; null takes the link off.
  A shot kept off the screen by opacity 0 can be the one that carries several."""
  layerOperations.linkShot(edit.cut, shot, parent)


@operation("layers", "3d parallax multiplane layered still z tilt perspective")
def setDepth(edit, shot: int, away: Exact | None = None, tiltX: Exact | None = None, tiltY: Exact | None = None, off: bool = False):
  """Stands a shot in space before the timeline's camera: away pixels behind the frame's plane (before it, below 0), tilted by
  tiltX (its top going away) and tiltY (its right side going away) degrees. At the camera's rest it looks as before; when the
  camera moves, what is near moves more. The tracks' order stays the order they are laid in. Values depth.away, depth.tiltX,
  depth.tiltY. A painting made in layers, each whole and at its depth, is a scene the camera travels
  through; one flat picture cut up is not (partPicture)."""
  layerOperations.setDepth(edit.cut, shot, away, tiltX, tiltY, off)


@operation("layers", "2.5d parallax cut out layer separate foreground background multiplane clean plate split still")
def partPicture(edit, shot: int, points: list[Point], track: str, away: Exact, curved: bool = False, feather: Exact | None = None):
  """Parts a flat picture for the camera, roughly. It looks bad where it is looked at: the edges are cut, and what was behind the
  part is smeared in; a film's depth comes from layers made as layers (bringDrawn takes them with their distances). The part inside points (3 to 64, in pixels of the timeline's frame as the shot lies in it
  untransformed) goes onto a shot of its own on track, a picture track above, standing away pixels behind the frame's plane
  (before it, below 0), and the shot is painted over from around where the part was, so that nothing shows twice when the camera
  moves. Call it once for each part, the nearest last. setDepth sets how far the rest stands. The part's shot is returned."""
  return {"shot": layerOperations.partPicture(edit.cut, shot, points, track, away, curved, feather)}


@operation("layers", "3d dolly truck pan tilt focus pull rack focus depth of field aperture zoom move")
def setCamera(edit, x: Exact | None = None, y: Exact | None = None, z: Exact | None = None, pan: Exact | None = None, tilt: Exact | None = None,
    roll: Exact | None = None, zoom: Exact | None = None, focus: Exact | None = None, aperture: Exact | None = None, replace: bool = False, off: bool = False):
  """Gives the timeline a camera that sees the shots that have a depth, or changes its numbers: moved by x, y and forwards by z
  pixels; turned by pan (right), tilt (up) and roll degrees; zoom, its lens; focus, the depth that is sharp, with what lies far
  from there blurred to discs of up to aperture pixels. Keyframe them with setKeyframes, value camera.x and so on, no shot and
  no track. replace: keyframes those have may go."""
  given = {name: value for name, value in (("x", x), ("y", y), ("z", z), ("pan", pan), ("tilt", tilt), ("roll", roll), ("zoom", zoom),
    ("focus", focus), ("aperture", aperture)) if value is not None}
  held = edit.cut.camera
  keyed = [] if held is None else [name for name in (sceneSpace.Camera.model_fields if off else given) if isKeyed(held.value(name))]
  if keyed:
    edit.losing(replace, f"the keyframes of the camera's {', '.join(keyed)}")
  layerOperations.setCamera(edit.cut, off, **given)


@operation("layers", "motion blur")
def setShutter(edit, shot: int, open: Exact = Fraction(1, 2)):
  """Smears a shot by what its transform, its links and the camera do while the shutter is open: the share of a frame, 0 for
  none, 0.5 as a film camera, 1 all of it. Value shutter. The motion inside a clip is not smeared."""
  layerOperations.setShutter(edit.cut, shot, open)


@operation("timing", "animate on twos threes limited animation step posterize time")
def holdPictures(edit, shot: int, step: int):
  """Has a shot hold each of its pictures for step frames, as animation on twos (2) and threes (3) does; its transform, its links
  and the camera go on frame by frame. 1 is every frame its own."""
  layerOperations.holdPictures(edit.cut, shot, step)


class Shape(Given):
  name: str
  kind: Literal["path", "rectangle", "ellipse", "star", "polygon"] = "path"
  points: list[list[Exact]] | None = None
  closed: bool = False
  curved: bool = False
  sides: int | None = None
  fill: str | None = None
  fillTo: str | None = None
  gradient: Literal["none", "linear", "radial"] = "none"
  stroke: str | None = None
  taper: Literal["none", "start", "end", "both"] = "none"
  inside: str | None = None
  values: dict[str, Exact] = {}

  def given(self):
    return {name: getattr(self, name) for name in self.model_fields_set if name not in ("name", "kind", "values")} | dict(self.values)


@operation("layers", "vector shape graphic line arrow circle star background gradient draw motion graphics")
def placeDrawing(edit, track: str, start: int, length: int, shapes: list[Shape]):
  """Places a shot whose picture is a drawing, sharp at every size and transparent elsewhere: shapes, each over the ones before.
  kind path goes through points ([x, y] or [x, y, width], width a factor of the line there), curved or straight, closed or open;
  the others stand at x, y with width and height, a star or polygon with sides. values, keyframed as drawing.<shape>.x: x, y,
  width, height, corner, scale, rotation, opacity, strokeWidth, trimStart, trimEnd (the share of the line that is drawn: a line
  that draws itself), gradientAngle. fill, stroke, fillTo: #RRGGBB; gradient goes from fill to fillTo; taper lets a line run out;
  inside names a shape inside which alone it shows. Pixels of the timeline's frame. The shot is returned."""
  made = edit.cut.nextShot
  layerOperations.drawing(edit.cut, track, start, length, [{"name": shape.name, "kind": shape.kind, **shape.given()} for shape in shapes])
  return {"shot": made}


@operation("layers", "vector shape edit drawing")
def setShape(edit, shot: int, shape: Shape, before: str | None = None, off: bool = False):
  """Changes what is stated of a shape of a shot's drawing, by its name (placeDrawing says what a shape has), or adds it, over the
  others or just before the one named; off takes it away."""
  layerOperations.setShape(edit.cut, shot, shape.name, before, off, **{**({"kind": shape.kind} if "kind" in shape.model_fields_set else {}), **shape.given()})


Motion = Literal[tuple(textMotion.named)]


class Passage(Given):
  by: Literal[textMotion.parts] | None = None
  frames: int | None = None
  between: Exact | None = None
  order: Literal[textMotion.orders] | None = None
  easing: Literal[tuple(textMotion.ways)] | None = None
  start: int | None = None
  x: Exact | None = None
  y: Exact | None = None
  scale: Exact | None = None
  rotation: Exact | None = None
  opacity: Exact | None = None
  scatter: Exact | None = None

  def given(self):
    return {name: getattr(self, name) for name in self.model_fields_set}


@operation("text", "kinetic typography lyric video karaoke typewriter letter by letter word by word handwriting reveal")
def animateText(edit, shot: int, motion: Motion | None = None, leave: Motion | None = None, sung: str | None = None, starts: list[int] | None = None,
    ends: list[int] | None = None, wander: Exact | None = None, change: Passage | None = None, off: bool = False):
  """Has a title arrive letter by letter, word by word or line by line, by a motion's name: fade, rise, drop, pop, typewriter,
  words, spin, assemble (from all over), write (its outline draws itself, then fills); and leave by one at the shot's end. sung:
  the colour its words take from left to right as they are sung, each from its frame of the shot in starts to that in ends (the
  next word's start when left out), or evenly over the shot. wander: every word (or part) sways slowly
  about its place by so much of the text's size, 0.03 being plenty. change says more of the arrival: by,
  frames a part takes, between one part and the next, order, easing, start, and where a part comes from: x, y, scatter in the
  text's size, scale, rotation, opacity. off takes the motion away."""
  given = {} if change is None else change.given()
  layerOperations.animateText(edit.cut, shot, motion, off, **({} if off else {"leave": leave, "sung": sung, "starts": starts, "ends": ends, "wander": wander, **given}))


@operation("text", "kinetic typography lyric video karaoke all lines")
def animateLyrics(edit, motion: Motion | None = None, leave: Motion | None = None, sung: str | None = None, wander: Exact | None = None,
    change: Passage | None = None, track: str | None = None, off: bool = False):
  """Has every title that placeLyrics placed, on one track or all, move as animateText says. sung colours each word from the
  moment it is sung, by the times workOnSound alignLyrics measured; a line without them is coloured evenly and named."""
  cut, moved, guessed, given = edit.cut, [], [], {} if change is None else change.given()
  song = songMap.loadSong(edit.folder)
  for entry in list(cut.entries):
    if entry.title is None or entry.title.lyricLine is None or (track is not None and entry.shot not in [own.shot for own in cut.track(track).entries]):
      continue
    starts, ends = None, None
    if sung is not None and not off:
      starts, ends, frameOf = [], [], lambda time: max(0, round(float(cut.songStart + time * cut.frameRate) - entry.start))
      for number, text in enumerate(entry.title.text.split("\n"), entry.title.lyricLine):
        line, words = song.lyrics[number - 1], text.split()
        if line.words is None or len(line.words) != len(words):
          guessed.append(number)
          whole = sum(len(word) + 1 for word in words)
          ways = [sum(len(word) + 1 for word in words[:place]) / whole for place in range(len(words) + 1)]
          times = [line.start + (line.end - line.start) * Fraction(way) for way in ways]
          starts, ends = starts + [frameOf(time) for time in times[:-1]], ends + [frameOf(time) for time in times[1:]]
        else:
          starts, ends = starts + [frameOf(word[0]) for word in line.words], ends + [frameOf(word[1]) for word in line.words]
    layerOperations.animateText(cut, entry.shot, motion, off, **({} if off else {"leave": leave, "sung": sung, "starts": starts, "ends": ends, "wander": wander, **given}))
    moved.append(entry.shot)
  if not moved:
    raise ProjectError("no title there was placed for a lyric line; placeLyrics places them")
  return {"shots": moved, **({"wordTimesGuessed": guessed, "why": "these lines have no times of their own for their words, which lie over the line by their "
    "lengths; workOnSound with the job alignLyrics measures them"} if guessed else {})}


@operation("colour", "style retro 80s anime cel film dream preset filter")
def stylize(edit, look: Literal[tuple(animeLook.looks)], shot: int | None = None, track: str | None = None, strength: Exact = Fraction(1), replace: bool = False):
  """Gives a shot or a track a look made of several things at once, written as the ordinary colour settings and effects it is made
  of, each of which can then be changed. anime1988: hand-painted cels on 35 mm film as television showed them in the late 1980s:
  deep full colour, warm lights that glow, grain, soft lines, a weave in the gate, and a clip held on twos. cel1986: a photographed
  cel, soft edges and fine grain alone, colours and blacks as drawn. celGlow: the glow fire and light throw behind them, for a copy of their
  layer that lies under it. dreamy: a soft veil of light. memory: nearly grey, warm, soft. moonlit: day for night. bleached: little colour, hard darks and lights. On an adjustment shot over a
  scene it lies on the whole of it, on a track on each of its shots; only a shot or a track of shots weaves in the gate. replace: the colour
  settings and effects there may be changed."""
  owner = edit.cut.track(track) if shot is None and track is not None else edit.cut.located(shot)[1] if shot is not None and track is None else None
  if owner is None:
    raise ProjectError("name a shot or a track, one of the two")
  if owner.effects or owner.colour.curves is not None:
    edit.losing(replace, f"the effects {[effect.kind for effect in owner.effects]} and the curves there, of which the look sets its own")
  layerOperations.stylize(edit.cut, look, shot, track, strength)
