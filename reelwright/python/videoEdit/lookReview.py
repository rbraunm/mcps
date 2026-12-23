"""The picture of a shot's looks: the frame without them beside the frame with them, and for a keyed shot what
its key leaves of it."""
import os
import tempfile
from fractions import Fraction

from videoEdit import colourReview, keyframes, shotColour
from videoEdit.cutRender import CutRenderer, Graph, Profile, renderSize
from videoEdit.cutReview import checkerboard, cutFrame, frameLabel, ownPictures
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder
from videoEdit.sourceFrames import Tile, inRows, writePicture
from videoEdit.timelineModel import loadTimeline, lookParts, neutralLook


pickedSide = 16


def pickedColour(context, name, shot, point):
  """The colour a shot's own picture has about a point of the frame, as #RRGGBB: the mean of the square of
  pickedSide pixels of the timeline's frame about it, in the picture as placed, before its key, its colour
  settings and its looks, every pixel weighed by its alpha. point is [x, y], on the shot's middle frame, or [x, y,
  frame of the timeline]."""
  timeline = loadTimeline(context.folder, name)
  track, entry = timeline.located(shot)
  if timeline.isSoundTrack(track) or entry.isAdjustment:
    raise ProjectError(f"shot {shot} has no picture of its own to take a colour from")
  if len(point) not in (2, 3) or (len(point) == 3 and point[2].denominator != 1):
    raise ProjectError("colourAt is [x, y], a point of the frame in its pixels, or [x, y, frame], with the frame of the "
      f"timeline to look on as a whole number; got {len(point)} numbers")
  found = (entry.start + entry.end - 1) // 2 if len(point) == 2 else int(point[2])
  if not entry.start <= found < entry.end:
    raise ProjectError(f"frame {found} is not one of shot {shot}'s, which are {entry.start} to {entry.end - 1}")
  region = [point[0] - pickedSide // 2, point[1] - pickedSide // 2, Fraction(pickedSide), Fraction(pickedSide)]
  with makingDerived(context.folder):
    renderer = CutRenderer(context, timeline)
    size = renderSize(timeline, Profile(min(colourReview.measuredWidth, timeline.width), False, "draft", False))
    graph = Graph()
    placed = renderer.placed(graph, entry, found, found + 1, size, False)
    levels, weights = colourReview.weighed(colourReview.levelsOf(context, graph, [placed], size),
      colourReview.regionOf(timeline, size, region))
  means, _ = shotColour.statistics(levels, weights)
  return "#" + "".join(f"{round(float(level)):02X}" for level in means)


def onFrame(look, frame):
  """A look's keyframed numbers on a frame its keyframes count, by their names."""
  return {name: keyframes.valueAt(getattr(*look.owned(name)), frame) for name in look.valueNames}


def lookLines(whose, look, numbers):
  """The lines that say what a look is on one frame, a line a part, for a tile's label."""
  said = lambda name: f"{float(numbers[name]):.3g}"
  lines = [f"{name} {said(name)}" for name in ("blur", "sharpen") if numbers[name] != 0]
  if look.glow is not None:
    lines.append(f"glow {said('glow.strength')} above {said('glow.threshold')} radius {said('glow.radius')} {look.glow.blend}")
  if look.vignette is not None:
    lines.append(f"vignette {said('vignette.amount')} radius {said('vignette.radius')} soft {said('vignette.softness')}")
  if look.grain is not None:
    lines.append(f"grain {said('grain.amount')} size {float(look.grain.size):.3g} seed {look.grain.seed}")
  if look.key is not None:
    lines.append(f"{look.key.kind} key {look.key.colour} tol {said('key.tolerance')} soft {said('key.softness')} "
      f"despill {said('key.despill')}")
  return [f"{whose} {line}" for line in lines]


def lookPicture(context, name, shot, time, frame, tileWidth):
  """A shot's looks on one frame of the cut, as tiles in a row: the frame as the render composites it without the
  looks of the shot and of its track, and the frame with them, labelled with what they are there. For a shot that
  is keyed two tiles come between: what the key leaves of the shot as black and white, white staying, and the
  shot as it is laid on the stack over a checkerboard. The frame is the shot's middle one where none is named."""
  timeline = loadTimeline(context.folder, name)
  track, entry = timeline.located(shot)
  if timeline.isSoundTrack(track):
    raise ProjectError(f"shot {shot} lies on the sound track {track.name}: it shows nothing, and has no look")
  looks = [(what, look, base) for what, look, base in (("shot", entry.look, entry.start), ("track", track.look, 0))
    if look != neutralLook()]
  if not looks:
    raise ProjectError(f"shot {shot} has no look, and neither has its track {track.name}; setLook gives one")
  found = (entry.start + entry.end - 1) // 2 if time is None and frame is None else cutFrame(timeline, time, frame)
  if not entry.start <= found < entry.end:
    raise ProjectError(f"frame {found} is not one of shot {shot}'s, which are {entry.start} to {entry.end - 1}")
  bare = timeline.model_copy(deep=True)
  bareTrack, bareEntry = bare.located(shot)
  bareTrack.look, bareEntry.look = neutralLook(), neutralLook()
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"look{shot:04d}-{found:06d}w{tileWidth}.png")
  numbers = [(what, look, onFrame(look, found - base)) for what, look, base in looks]
  lines = [line for what, look, own in numbers for line in lookLines(what, look, own)]
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph, labels, said = Graph(), [], []
    for cut, words in ((bare, (f"shot {shot} without its looks", frameLabel(timeline, found))),
        (timeline, (f"shot {shot} with its looks", *lines))):
      renderer = CutRenderer(context, cut)
      piece, = renderer.stretchPieces(found, found + 1)
      labels.append(renderer.stacked(graph, piece, size, False))
      said.append(words)
    columns = ["withoutLooks", "withLooks"]
    if renderer.layers.isKeyed(entry):
      keyed = renderer.keyed(graph, renderer.placed(graph, entry, found, found + 1, size, False), entry, found, found + 1,
        size)
      laid = renderer.layer(graph, entry, found, found + 1, size, False)
      graph.chains += [f"[{keyed}]alphaextract,format=gbrp[matte]", checkerboard(renderer, size, "checker"),
        f"[checker][{laid}]overlay=format=gbrp:alpha=straight[overchecker]"]
      labels[1:1], said[1:1] = ["matte", "overchecker"], [("what the key leaves", "white stays"),
        ("as laid on", "over a checkerboard")]
      columns[1:1] = ["key", "asLaidOn"]
    clip = ownPictures(context, graph, labels, folder)
    tiles = [Tile(clip, place, size, words) for place, words in enumerate(said)]
    cellWidth, cellHeight = writePicture(context.tools, tiles, inRows(len(tiles), len(tiles)), picture)
  return {"file": picture, "shot": shot, "frame": found, "time": formatTime(timeline.timeOf(found)),
    "width": len(tiles) * cellWidth, "height": cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "columns": columns, "looks": [{"of": what, **{part: getattr(look, part).model_dump(mode="json")
      for part in lookParts if getattr(look, part) is not None},
      "onThisFrame": {value: f"{float(number):.4f}" for value, number in own.items()}} for what, look, own in numbers]}
