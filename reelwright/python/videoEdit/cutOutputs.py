"""Outputs: one timeline rendered at several sizes and shapes. A timeline rendered without an output is itself:
its own frame at its own size. A named output is a frame of another size or shape that shows a window of the
timeline's frame.

The window. With W by H the timeline's frame and w by h the output's, fit = min(w / W, h / H) shows the whole
frame with bars where the shapes differ, and fill = max(w / W, h / H) fills the output and crops the rest away. An
output's framing names one of the two, and k = that * zoom is how many of the output's pixels one pixel of the
timeline is; the point (centreX, centreY) of the timeline's frame, in its pixels, lies in the middle of the
output's. So pixel (X, Y) of the output shows the timeline's frame at

  x = centreX + (X + 1/2 - w / 2) / k        y = centreY + (Y + 1/2 - h / 2) / k

and is black where that lies outside the frame. centreX, centreY and zoom are keyframed values: the output's own
count the timeline's frames, and a shot may have a reframe for the output, three values of its own that count the
shot's frames. On a frame the reframe of the shot that covers it decides, of several such shots the one on the
highest track, and the output's own framing where no such shot has one. A reframe moves with its shot through
every edit.

The picture. The timeline is composited as for its own render, at its own size or, where the output needs fewer
pixels of it than that, at the smallest size that still holds them. That composite is brought by ffmpeg's scale
filter, with the output's scaler, to the size it has in the output at the largest zoom of the piece, and the
output's frame is taken out of it: on whole pixels where the framing stays the same over the piece (the window's
corner rounded to the nearest pixel), and by the resampling a transformed shot gets, to a 256th of a pixel, where
it moves. A piece is also cut every placedFrames frames, counted from the timeline's first, where the framing
moves. An output larger than the timeline shows is an enlargement by that scaler: bicubic, lanczos, spline or
bilinear weigh the pixels around each place and invent no detail.

Text. The titles of a timeline are no part of that window: each is laid out again in the output's own frame
(shotTitles.py states where and how large) and laid on the output's frame after the window is taken, in the order
of the tracks. So on every frame of an output's render the titles are the top layers: a render of an output is
refused where a shot that is no title lies above one. What else a title's shot holds follows its title into the
output's frame. With W by H the timeline's frame and w by h the output's, every place and distance along the frame
takes the same share of the output's frame, across by w / W and down by h / H: the shot's position, anchor and
crop, and where its masks lie and how wide and high they are. The sizes of what is drawn are multiplied by h / H
like the title's own: a mask's feather, a blur's and a glow's radius, a grain's size, for the shot and for its
track. Scale, rotation, opacity, colour settings and blend mode are no lengths and stay."""
import re
from fractions import Fraction

from videoEdit import keyframes
from videoEdit.cutLayers import Change, Layout, Piece, placedFrames, rounded
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import Output, frameSides, framingValues

# The shapes an output is asked for by name, each (across, down).
shapes = {"wide": (16, 9), "vertical": (9, 16), "square": (1, 1)}
shapeText = re.compile(r"\A([1-9][0-9]{0,3}):([1-9][0-9]{0,3})\Z")
# The shorter side of an output that is given a shape and no size.
usualSide = 1080
usualQuality = Fraction(16)
usualSoundBitrate = 256


def sizeOf(shape, side):
  """(width, height) of a frame of a shape, a name of shapes or across:down as text, whose shorter side is side
  pixels; the longer side is the nearest even number."""
  found = shapeText.match(shape) if isinstance(shape, str) else None
  if shape not in shapes and found is None:
    raise ProjectError(f"an output's shape is one of {list(shapes)} or across:down as whole numbers, such as 4:5, got "
      f"{shape!r:.60}")
  across, down = shapes[shape] if shape in shapes else (int(found.group(1)), int(found.group(2)))
  if not frameSides[0] <= side <= frameSides[1] or side % 2:
    raise ProjectError(f"an output's size is its shorter side in pixels, an even number from {frameSides[0]} to "
      f"{frameSides[1]} (720, 1080, 1440 and 2160 are the usual ones), got {side}")
  longer = 2 * rounded(Fraction(side * max(across, down), 2 * min(across, down)))
  return (longer, side) if across >= down else (side, longer)


def usual(timeline, name, width, height):
  """An output of a size as it is when nothing else about it is stated: the whole frame where it has the
  timeline's shape, else filled and cropped about the frame's middle; bicubic; H.264 at the quality 16 with the
  preset medium in 4:2:0; AAC at 256 kilobits a second, at the timeline's own loudness."""
  sameShape = width * timeline.height == height * timeline.width
  return Output(name=name, width=width, height=height, framing="fit" if sameShape else "fill",
    centreX=Fraction(timeline.width, 2), centreY=Fraction(timeline.height, 2), zoom=Fraction(1), scaler="bicubic",
    quality=usualQuality, bitrate=None, preset="medium", pixelFormat="yuv420p", soundBitrate=usualSoundBitrate,
    loudness=None)


def reframing(timeline, output):
  """The shots that have a reframe for an output, from the highest track down, each (shot, its reframe)."""
  return [(entry, entry.reframe(output.name)) for track in reversed(timeline.tracks) for entry in track.entries
    if entry.reframe(output.name) is not None]


def framingOver(timeline, output, first, end):
  """On each of the timeline's frames first to end - 1: (centreX, centreY, zoom, the shot whose reframe decides
  there or None for the output's own framing)."""
  own = list(zip(*(keyframes.valuesOver(getattr(output, name), first, end) for name in framingValues)))
  found = [(*values, None) for values in own]
  # From the lowest track up, so that the highest writes last.
  for entry, reframe in reversed(reframing(timeline, output)):
    low, high = max(first, entry.start), min(end, entry.end)
    if low < high:
      values = zip(*(keyframes.valuesOver(getattr(reframe, name), low - entry.start, high - entry.start)
        for name in framingValues))
      found[low - first:high - first] = [(*numbers, entry.shot) for numbers in values]
  return found


def scales(timeline, output):
  """(fit, the factor of the output's framing): how many of the output's pixels one of the timeline's is when the
  whole frame is shown, and at the zoom 1."""
  across, down = Fraction(output.width, timeline.width), Fraction(output.height, timeline.height)
  return min(across, down), max(across, down) if output.framing == "fill" else min(across, down)


def layoutOf(timeline, output, size, framings):
  """(the layout of the timeline's frame in a render of a size of an output, the placements of the frames whose
  framings are given): the frame as a picture fitted into the output's frame and then scaled and moved, in the
  terms a shot's transform is laid out in (cutLayers.Layout), so that both are resampled by one rule."""
  fit, base = scales(timeline, output)
  box = (timeline.width * fit, timeline.height * fit, (output.width - timeline.width * fit) / 2,
    (output.height - timeline.height * fit) / 2)
  placements = []
  for centreX, centreY, zoom, _ in framings:
    scale = base / fit * zoom
    placements.append((-scale * fit * (centreX - Fraction(timeline.width, 2)),
      -scale * fit * (centreY - Fraction(timeline.height, 2)), scale, *[Fraction(0)] * 7))
  return Layout((output.width, output.height), tuple(size), box, max(values[2] for values in placements)), placements


def window(timeline, output, framing):
  """(left, top, width, height) of what an output shows of the timeline's frame under a framing, in the frame's
  pixels; it may reach beyond the frame."""
  centreX, centreY, zoom = framing[:3]
  perPixel = scales(timeline, output)[1] * zoom
  width, height = output.width / perPixel, output.height / perPixel
  return centreX - width / 2, centreY - height / 2, width, height


def movedCuts(first, end):
  """The frames inside first to end - 1 on which a piece whose framing moves is cut: every placedFrames frames
  counted from the timeline's first."""
  return list(range((first // placedFrames + 1) * placedFrames, end, placedFrames))


acrossValues = ("positionX", "anchorX", "cropLeft", "cropRight")
downValues = ("positionY", "anchorY", "cropTop", "cropBottom")


def lookFor(look, down):
  """A look with its lengths as an output's frame has them."""
  parts = {"glow": None if look.glow is None else look.glow.model_copy(update={
    "radius": keyframes.scaled(look.glow.radius, down)}),
    "grain": None if look.grain is None else look.grain.model_copy(update={"size": look.grain.size * down})}
  return look.model_copy(update={"blur": keyframes.scaled(look.blur, down), **parts})


def maskFor(mask, across, down):
  """A drawn mask with its places and sizes as an output's frame has them."""
  if mask.shape == "outline":
    return mask.model_copy(update={"feather": keyframes.scaled(mask.feather, down), "points": [point.model_copy(update={
      "x": keyframes.scaled(point.x, across), "y": keyframes.scaled(point.y, down)}) for point in mask.points]})
  return mask.model_copy(update={"feather": keyframes.scaled(mask.feather, down),
    **{name: keyframes.scaled(getattr(mask, name), across) for name in ("centreX", "width")},
    **{name: keyframes.scaled(getattr(mask, name), down) for name in ("centreY", "height")}})


def textTimeline(context, timeline, output):
  """The titles of a timeline as one of its outputs shows them: a timeline of the output's frame that holds, track
  by track, the shots that show titles and nothing else, each title laid out in that frame and each shot's and
  track's own numbers brought into it by the rule in this module's docstring. The shots keep their numbers and
  their frames."""
  across, down = Fraction(output.width, timeline.width), Fraction(output.height, timeline.height)
  titled = {entry.shot for entry in timeline.entries if entry.title is not None}
  tracks = []
  for track in timeline.tracks:
    shots = []
    for entry in track.entries:
      if entry.shot not in titled:
        continue
      strangers = [shot for shot in entry.matteShots if shot not in titled]
      if strangers or (entry.transition is not None and entry.transition.fromShot not in titled):
        raise ProjectError(f"shot {entry.shot} is a title that " + (f"has the picture of shot {strangers[0]} as a matte"
          if strangers else f"comes in from shot {entry.transition.fromShot}, a picture, by a transition")
          + f": in the output {output.name} a title is laid out in the output's own frame, where no picture of the "
          "timeline's frame lies; a title is masked by and comes in from other titles there")
      take = entry.activeTake
      transform = entry.transform.model_copy(update={
        **{name: keyframes.scaled(getattr(entry.transform, name), across) for name in acrossValues},
        **{name: keyframes.scaled(getattr(entry.transform, name), down) for name in downValues}})
      shots.append(entry.model_copy(update={"transform": transform, "reframes": [], "look": lookFor(entry.look, down),
        "masks": [mask if mask.shape == "matte" else maskFor(mask, across, down) for mask in entry.masks],
        "takes": [take.model_copy(update={"title": context.laidOutTitle(timeline, take.title, output)})]}))
    if shots:
      tracks.append(track.model_copy(update={"entries": shots, "look": lookFor(track.look, down)}))
  return timeline.model_copy(update={"width": output.width, "height": output.height, "tracks": tracks, "soundTracks": [],
    "ducking": None, "outputs": []})


def parted(piece, text, output):
  """(a piece's layers without its titles, as a piece; its titles as layers of the output's text timeline): the
  picture an output's window is taken out of, and what is laid on the output's frame after. Stops where a layer
  that is no title lies above one."""
  shots = lambda layer: layer.entries if isinstance(layer, Change) else (layer,)
  named = lambda layer: " and ".join(str(entry.shot) for entry in shots(layer))
  for layer in piece.layers:
    if len({entry.title is None for entry in shots(layer)}) > 1:
      raise ProjectError(f"shots {named(layer)} are a title and a picture with a transition between them: in the "
        f"output {output.name} a title is laid out in the output's own frame, where the picture does not lie, so the "
        "two cannot be mixed; let the title come in and go out by its opacity (setTitle with fadeIn and fadeOut)")
  isTitle = [shots(layer)[0].title is not None for layer in piece.layers]
  count = sum(isTitle)
  if any(isTitle[:len(isTitle) - count]):
    above = next(layer for layer, titled in reversed(list(zip(piece.layers, isTitle))) if not titled)
    under = next(layer for layer, titled in zip(piece.layers, isTitle) if titled)
    raise ProjectError(f"on frames {piece.first} to {piece.end - 1} shot {named(above)}, which is no title, lies above "
      f"the title of shot {named(under)}: in the output {output.name} titles are laid out in the output's own frame "
      "and laid on after its window is taken out of the picture, so they are the top layers there; move the title's "
      "track above the others (moveTrack), or keep the text inside the picture by showing this timeline as a clip "
      "of another (placeShot with nestedTimeline)")
  own = lambda entry: text.located(entry.shot)[1]
  layers = tuple(Change(own(layer.outgoing), own(layer.incoming)) if isinstance(layer, Change) else own(layer)
    for layer in piece.layers[len(isTitle) - count:])
  return Piece(piece.first, piece.end, piece.layers[:len(isTitle) - count]), Piece(piece.first, piece.end, layers)


def described(output):
  """An output for a result: its size, its framing with each keyframed value as its number or its keyframes, and
  how it is encoded."""
  return {"name": output.name, "width": output.width, "height": output.height, "framing": output.framing,
    **{name: keyframes.described(getattr(output, name)) for name in framingValues}, "scaler": output.scaler,
    "quality": None if output.quality is None else formatTime(output.quality), "bitrate": output.bitrate,
    "preset": output.preset, "pixelFormat": output.pixelFormat, "soundBitrate": output.soundBitrate,
    "loudness": None if output.loudness is None else output.loudness.model_dump(mode="json")}


def shown(timeline, output, framing):
  """What a framing shows of the timeline's frame, for a result: the window, the share of the frame's area that
  lies inside it, and whether the window reaches beyond the frame, where the output is black."""
  left, top, width, height = window(timeline, output, framing)
  inside = (max(Fraction(0), min(left + width, timeline.width) - max(left, 0))
    * max(Fraction(0), min(top + height, timeline.height) - max(top, 0)))
  return {"centreX": formatTime(framing[0]), "centreY": formatTime(framing[1]), "zoom": formatTime(framing[2]),
    "byShot": framing[3], "window": [round(float(number), 2) for number in (left, top, width, height)],
    "shareOfTheFrameShown": round(float(inside / (timeline.width * timeline.height)), 4),
    "reachesBeyondTheFrame": left < 0 or top < 0 or left + width > timeline.width or top + height > timeline.height,
    "pixelsOfTheOutputPerPixelOfTheFrame": round(float(scales(timeline, output)[1] * framing[2]), 4)}

