"""Operations on how a picture lies in the frame: tracks, keyframed values, masks, patches, motion and outputs."""
from fractions import Fraction
from typing import Literal

import pydantic
from pydantic import ConfigDict

from editSurface.registry import Exact, Point, operation
from videoEdit import cutOutputs, keyframes, shotStabilizing, sourceFrames, sourceMattes, sourceMotion, timelineEdits as edits, timelineModel
from videoEdit.cutLayers import Layers
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import Keyframe, SoundKeyframe
from videoEdit.projectFiles import ProjectError, setProjectLight
from videoEdit.timelineModel import isOfSound

Interpolation = Literal["hold", "linear", "easeIn", "easeOut", "easeInOut", "bezier"]
Light = Literal["linear", "display"]


class Given(pydantic.BaseModel):
  model_config = ConfigDict(extra="forbid", strict=True)


class Key(Given):
  frame: Exact
  value: Exact | Literal["current"]
  interpolation: Interpolation = "linear"
  bezier: list[Exact] | None = None


@operation("layers", "new layer channel")
def addTrack(edit, name: str, kind: Literal["picture", "sound"] = "picture", position: int | None = None):
  """Adds an empty track: a picture track, a layer over the others (or at position, 0 being the bottom), or a sound track,
  whose shots play the sound of logged clips and files. A name is used once among all tracks."""
  edits.addTrack(edit.cut, name, kind)
  if position is not None:
    edits.moveTrack(edit.cut, name, position)


@operation("layers", "delete layer")
def removeTrack(edit, name: str, withShots: bool = False):
  """Removes a track; one that still holds shots only with withShots: true, and they go with it."""
  if withShots:
    for shot in [entry.shot for entry in edit.cut.track(name).entries]:
      edits.removeShot(edit.cut, shot, False, "track")
  edits.removeTrack(edit.cut, name)


@operation("layers", "reorder layer above below")
def moveTrack(edit, name: str, position: int):
  """Puts a track at another place among those of its kind; among picture tracks 0 is the bottom layer."""
  edits.moveTrack(edit.cut, name, position)


@operation("layers", "constant static number opacity scale position rotation crop")
def setValue(edit, value: str, to: Exact, shot: int | list[int] | None = None, track: str | None = None, replace: bool = False):
  """Gives a value one number on every frame, for a shot, several shots or a track. Of a shot: opacity; positionX, positionY,
  scale, rotation, anchorX, anchorY, cropLeft, cropTop, cropRight, cropBottom (pixels of the timeline's frame, x right, y
  down, about the fitted, centred picture; rotation in degrees clockwise about the anchor); speed; the numbers of its colour
  (exposure, gain.red, range1.hue), looks (glow.strength), masks (mask1.centreX, mask2.x3), title (title.size), sound (gain,
  pan, filter1.frequency) and reframes (reframe.vertical.centreX). Of a track: opacity, gain, its colour and looks. With
  neither: songGain, output.vertical.zoom. inspect: curve lists every value a shot has. replace: keyframes the value has may
  go."""
  for one in shot if isinstance(shot, list) else [shot]:
    owned, what = edits.owner(edit.cut, one, track, value)
    held = owned.value(value)
    if keyframes.isKeyed(held):
      edit.losing(replace, f"the {len(held)} keyframes of {value} of {what}")
    owned.setValue(value, to)


@operation("layers", "animate fade in out move speed ramp up down automation push in change over time")
def setKeyframes(edit, value: str, keys: list[Key], shot: int | None = None, track: str | None = None, replace: bool = False):
  """Sets keyframes of a value (setValue names them), beside those it has: each {frame, value, interpolation, bezier}. Frames
  count from a shot's first; a track's, the song's and an output's are the timeline's; those of a sound may lie anywhere, as 12.5.
  value "current" is what it is there
  now, so a fade out is [{"frame": 40, "value": "current"}, {"frame": 50, "value": 0}]. interpolation is how it goes on to the
  next: linear, hold, easeIn, easeOut, easeInOut, or bezier with bezier [x1, y1, x2, y2]. Before the first keyframe and after
  the last the value stays. A value that was one number needs two keyframes or more: one alone would be that number
  everywhere. replace: the keyframes it has may go, and these alone are left."""
  owned, what = edits.owner(edit.cut, shot, track, value)
  held = owned.value(value)
  isSound = isOfSound(value)
  if not isSound and any(key.frame.denominator != 1 for key in keys):
    raise ProjectError(f"{value} is of a picture: its keyframes lie on whole frames; those of a sound may lie between two")
  made = [(SoundKeyframe if isSound else Keyframe)(frame=key.frame if isSound else int(key.frame), value=keyframes.valueAt(held, key.frame)
    if key.value == "current" else key.value, interpolation=key.interpolation, bezier=key.bezier) for key in keys]
  if not keyframes.isKeyed(held) and len({key.frame for key in keys}) < 2:
    raise ProjectError(f"{value} of {what} is {formatTime(held)} on every frame, and one keyframe alone would make it one other number on "
      "every frame: give the keyframe it starts from too (value \"current\"), or use setValue")
  if keyframes.isKeyed(held) and replace:
    edit.losing(True, f"the {len(held)} keyframes of {value} of {what}")
    held = made[0].value
  for key in made:
    held = keyframes.withKeyframe(held, key)
  owned.setValue(value, held)


@operation("layers", "delete keyframe flatten")
def removeKeyframes(edit, value: str, frames: list[int], shot: int | None = None, track: str | None = None):
  """Takes the keyframes on these frames off a value; the last one left cannot go (setValue makes the value a number)."""
  for frame in frames:
    edits.removeKeyframe(edit.cut, shot, track, value, frame)


@operation("layers", "composite multiply screen overlay add")
def setBlendMode(edit, mode: str | None, shot: int | None = None, track: str | None = None):
  """Sets how a shot, or a track's shots, are laid on the layers below: normal, add, average, multiply, screen, overlay,
  hardLight, softLight, darken, lighten, difference, exclusion, subtract, divide, burn, dodge, vividLight, linearLight,
  pinLight, hardMix, reflect, glow, heat, freeze, negation, phoenix, extremity, grainMerge, grainExtract, multiply128,
  softDifference, geometric, harmonic, hardOverlay, and, or, xor. null for a shot is its track's."""
  edits.setBlend(edit.cut, shot, track, mode)


@operation("layers", "linear light gamma resampling blur")
def setLight(edit, light: Light | None, shot: int | None = None, track: str | None = None):
  """Sets whether blur, glow and resampling mix amounts of light (linear, as a lens does) or the levels as shown (display,
  darker and flatter): for the project, with neither shot nor track; for a track or a shot, where null is what stands over it."""
  if shot is None and track is None:
    edit.settle()
    setProjectLight(edit.folder, light)
    edit.context = None
  else:
    edits.setLight(edit.cut, shot, track, light)


@operation("layers", "ken burns push in pull out pan zoom")
def animateFraming(edit, shot: int, fromFraming: list[Exact], toFraming: list[Exact], firstFrame: int | None = None, lastFrame: int | None = None,
    interpolation: Interpolation = "linear", bezier: list[Exact] | None = None, replace: bool = False):
  """Moves the frame over a shot's picture: a push-in, a pull-out, a pan. A framing is [left, top, width] of the timeline's frame
  as the shot lies in it untransformed; [0, 0, the frame's width] is all of it. Written as keyframes of scale, positionX and
  positionY from firstFrame to lastFrame of the shot. replace: keyframes those hold may go."""
  entry = edit.cut.located(shot)[1]
  held = [name for name in ("scale", "positionX", "positionY") if keyframes.isKeyed(entry.value(name))]
  if held:
    edit.losing(replace, f"the keyframes of {', '.join(held)} of shot {shot}")
  edits.animateFraming(edit.cut, shot, tuple(fromFraming), tuple(toFraming), firstFrame, lastFrame, interpolation, bezier)


@operation("layers", "handheld earthquake camera wobble")
def shakeShot(edit, shot: int, amount: Exact | None = None, rotation: Exact = Fraction(1, 4), period: int | None = None, seed: int = 1,
    firstFrame: int | None = None, lastFrame: int | None = None, cover: bool = True):
  """Adds a camera shake to what a shot's position and rotation hold: amount pixels each way (a 120th of the frame's height),
  rotation degrees each way, a new place every period frames (a sixth of a second), the same for the same seed. cover: the
  shot is scaled up just enough that no edge shows; that factor is returned as scaledBy."""
  cut = edit.cut
  reach = Fraction(cut.height, 120) if amount is None else amount
  edits.shakeShot(cut, shot, reach, rotation, max(1, int(cut.frameRate / 6 + Fraction(1, 2))) if period is None else period, seed, firstFrame,
    lastFrame, cover)
  return {"scaledBy": edits.shakeCover(cut, reach, rotation) if cover else Fraction(1)}


@operation("layers", "steady deshake warp stabilizer handheld")
def stabilizeShot(edit, shot: int, smoothing: int | None = None, shakiness: int | None = None, accuracy: int | None = None,
    edges: Literal["zoom", "keep"] | None = None, zoom: Exact | None = None, firstFrame: int | None = None, lastFrame: int | None = None, off: bool = False):
  """Steadies a shot's camera at every render from the clip itself. smoothing: over how many frames either side the camera's
  path is smoothed (10; 0 holds it still). shakiness 1 to 10 (5) and accuracy up to 15: how large the shake is taken to be.
  edges: zoom enlarges the picture once so that no border shows, keep fills the edge from the frames before. zoom: more, in
  percent. firstFrame, lastFrame: the run of the clip's own frames steadied as one; the frames the shot shows when left out.
  off takes it off. pictures: stabilized measures it before and after."""
  given = {name: value for name, value in (("smoothing", smoothing), ("shakiness", shakiness), ("accuracy", accuracy), ("edges", edges), ("zoom", zoom))
    if value is not None}
  project = edit.project
  shotStabilizing.stabilized(Layers(project, edit.cut), edit.cut, shot, given, firstFrame, lastFrame, off)


@operation("layers", "attach track pin parent subject tracking")
def followMotion(edit, shot: int, motion: str, value: str = "transform", ofShot: int | None = None, firstFrame: int | None = None,
    lastFrame: int | None = None):
  """Has something of a shot move as a tracked thing does (trackMotion), a keyframe a frame. motion: a track of the clip that
  ofShot shows; ofShot is the shot it is seen through, the shot itself when left out. value: transform (its place, with a
  plane track also scale and rotation), mask1 (a mask in the space frame) or reframe.<output>. Put the value where it belongs
  on the first frame followed: from there it moves by what the thing moved. The values' earlier keyframes go. Frames the track
  does not reach are refused."""
  through = shot if ofShot is None else ofShot
  project = edit.project
  _, told = sourceMotion.followMotion(Layers(project, edit.cut), edit.cut, shot, through, motion, value, firstFrame, lastFrame)
  source = edit.cut.located(through)[1].activeTake.source
  edit.link("followMotion", shot, told["values"], {"motion": [source, motion]}, {"shot": through, "fields": ["takes", "active", "speed", "start"] + (
    ["transform"] if through != shot else [])})
  return told


@operation("layers", "vignette shape window matte alpha hide part reveal")
def setMask(edit, shot: int, shape: Literal["rectangle", "ellipse", "outline", "matte", "none"], mask: int | None = None, centre: Point | None = None,
    size: Point | None = None, rotation: Exact | None = None, points: list[Point] | None = None, curved: bool | None = None,
    matteShot: int | None = None, matteSource: str | None = None, matteChannel: Literal["brightness", "alpha"] | None = None,
    feather: Exact | None = None, inverted: bool = False, combine: Literal["add", "subtract", "intersect"] = "add",
    space: Literal["picture", "frame"] | None = None):
  """Says where a shot's picture shows. mask: the number, from 1, of the mask this replaces; left out it is one more. shape:
  rectangle or ellipse with centre and size; outline with 3 to 64 points, curved or straight; matte with matteShot, another
  shot whose brightness or alpha is the level (kept off the screen by opacity 0), or with matteSource, a logged clip that has the
  shot's own clip's frames one for one (segmentSource makes one), which is laid as such a shot in the same edit and returned
  as matteShot; none takes the mask numbered mask off. All in pixels of the timeline's frame. space picture: the mask moves with
  the shot; frame: it stays. feather: how wide the edge is. combine: how it joins the masks before it."""
  cut = edit.cut
  if shape == "none":
    edits.setMask(cut, shot, mask, None)
    return
  if matteSource is not None:
    if shape != "matte" or matteShot is not None:
      raise ProjectError("matteSource goes with the shape matte, in matteShot's place")
    own = cut.located(shot)[1].activeTake.source
    if own is not None:
      sourceMattes.requireMatteOf(sourceFrames.clipOf(edit.tools, edit.roots, edit.folder, own), sourceFrames.clipOf(edit.tools, edit.roots,
        edit.folder, matteSource))
    made = cut.nextShot
    edits.matteFromSource(cut, shot, mask, matteSource, matteChannel, inverted, combine)
    edit.link("setMask", made, ["takes", "speed", "transform", "start", "length"], {"shot": shot, "fields": ["takes", "speed", "transform", "start", "length"]})
    return {"matteShot": made}
  edits.setMask(cut, shot, mask, edits.newMask(shape, combine, inverted, space, feather, centre, size, rotation, points, curved, matteShot,
    matteChannel))


@operation("layers", "paint out clone stamp remove watermark logo blemish cover wire")
def patchShot(edit, shot: int, centre: Point, size: Point, takenFrom: Point | None = None, heldFrame: int | None = None, firstFrame: int | None = None,
    lastFrame: int | None = None, centreAtEnd: Point | None = None, mirrored: bool = False, shape: Literal["ellipse", "rectangle"] = "ellipse",
    feather: Exact | None = None, rotation: Exact | None = None, track: str | None = None, replaces: list[int] | None = None, motion: str | None = None):
  """Paints something out of a shot by laying a copy of the shot over the place, inside a soft shape at centre of size. It shows
  the shot's picture from another place (takenFrom: the point whose surroundings are laid on the centre), another moment
  (heldFrame, a frame of the timeline) or both. firstFrame, lastFrame: the frames it lies on. centreAtEnd: where the shape is on
  the last of them, for a mark that drifts; motion: a motion track of the clip it follows instead. mirrored: filled with the
  mean of the two sides, for a sky that grows lighter across. feather: a quarter of the smaller side when left out. replaces:
  patches it is laid in place of. The patch, returned as patchShot (mirroredPatchShot), is a shot on the track above."""
  if motion is not None and centreAtEnd is not None:
    raise ProjectError("a patch's shape follows a motion track or goes evenly to centreAtEnd, not both")
  cut = edit.cut
  patches = [cut.nextShot, *([cut.nextShot + 1] if mirrored else [])]
  mask = edits.newMask(shape, "add", False, "frame", min(size) / 4 if feather is None else feather, centre, size, rotation, None, None, None, None)
  edits.patchShot(cut, shot, mask, takenFrom, heldFrame, track, firstFrame, lastFrame, centreAtEnd, mirrored, replaces or ())
  told = {}
  source = cut.located(shot)[1].activeTake.source
  for patch in patches:
    if motion is not None:
      project = edit.project
      _, told["followed"] = sourceMotion.followMotion(Layers(project, edit.cut), edit.cut, patch, shot, motion, "mask1", None, None)
    edit.link("patchShot", patch, ["takes", "speed", "transform", "start", "length", "mask1.centreX", "mask1.centreY"], {"shot": shot, "fields": ["takes",
      "active", "speed", "transform", "start"]}, *([{"motion": [source, motion]}] if motion else []))
  return {**dict(zip(("patchShot", "mirroredPatchShot"), patches)), **told}


@operation("layers", "vertical square aspect ratio delivery version format resolution encoding bitrate")
def setOutput(edit, output: str, shape: str | None = None, size: int | None = None, width: int | None = None, height: int | None = None,
    framing: Literal["fit", "fill"] | None = None, centre: Point | None = None, zoom: Exact | None = None,
    scaler: Literal["bicubic", "lanczos", "spline", "bilinear"] | None = None, quality: Exact | None = None, bitrate: int | None = None,
    preset: str | None = None, pixelFormat: Literal[timelineModel.outputPixelFormats] | None = None, soundBitrate: int | None = None,
    loudness: Exact | Literal["none"] | None = None, truePeak: Exact | None = None):
  """Makes a named output of the timeline, or changes one: a frame of another size or shape that shows a window of the
  timeline's, with its own encoding and loudness; renderCut takes its name. setOutput(output: "vertical") alone is 1080 by
  1920, filled from the middle. shape: wide, vertical, square or across:down such as 4:5, with size, its shorter side; or width
  and height. framing fit shows all with bars, fill crops. centre: the point of the timeline's frame in the middle of the
  output's; zoom about it (keyframed values output.<name>.centreX ...). quality: x264's rate factor, 0 to 51, 16 when left out;
  or bitrate in kilobits a second. preset: veryfast to veryslow. pixelFormat yuv420p10le is 10 bits, without bands in soft gradients, which not
  every player shows. loudness: a target in LUFS, or none for the timeline's own.
  Titles are laid out again in every output's frame. reframeShot follows a subject shot by shot."""
  given = {name: said for name, said in (("framing", framing), ("zoom", zoom), ("scaler", scaler), ("quality", quality), ("bitrate", bitrate),
    ("preset", preset), ("pixelFormat", pixelFormat), ("soundBitrate", soundBitrate)) if said is not None}
  if centre is not None:
    given["centreX"], given["centreY"] = centre
  edits.setOutput(edit.cut, output, shape, size, width, height, given, False if loudness == "none" else loudness, truePeak)


@operation("layers", "delete version")
def removeOutput(edit, output: str, replace: bool = False):
  """Takes an output off, and with it every shot's reframe and every title's layout for it; where there are any, only with
  replace: true."""
  cut = edit.cut
  hung = [entry.shot for entry in cut.allEntries if entry.reframe(output) is not None or (entry.title is not None and entry.title.layout(output) is not None)]
  if hung:
    edit.losing(replace, f"the reframes and title layouts of the shots {hung} for the output {output}")
  edits.removeOutput(cut, output)


@operation("layers", "vertical version follow subject crop window per shot")
def reframeShot(edit, shot: int, output: str, centre: Point | None = None, zoom: Exact | None = None, centreAtEnd: Point | None = None, off: bool = False):
  """Says where an output's window lies on one shot, in place of the output's own framing: centre, the point of the timeline's
  frame in the middle of the output, and zoom; centreAtEnd: where the centre is on the shot's last frame, going there evenly.
  Of several such shots on a frame the highest layer decides. off takes the shot's reframe off."""
  if off == (centre is not None or zoom is not None or centreAtEnd is not None):
    raise ProjectError("a reframe is centre, zoom or both; or off, alone, to take it off")
  edits.setReframe(edit.cut, shot, output, centre, zoom, centreAtEnd)
