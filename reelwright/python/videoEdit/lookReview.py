"""The picture of a shot's looks: the frame without them beside the frame with them, and for a keyed shot what
its key leaves of it."""
import os
import tempfile
from fractions import Fraction

import cv2
import numpy

from videoEdit import colourReview, keyframes, shotColour
from videoEdit.cutRender import CutRenderer, Graph, Profile, renderSize
from videoEdit.cutReview import checkerboard, cutFrame, frameLabel, ownPictures
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder
from videoEdit.sourceFrames import Tile, writePicture
from videoEdit.timelineModel import cleanRanges, loadTimeline, lookParts, neutralLook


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
  if look.clean is not None:
    lines += [f"{name} {float(getattr(look.clean, name)):.3g}" for name in cleanRanges if getattr(look.clean, name)]
  return [f"{whose} {line}" for line in lines]


# The close look is this share of the frame's width across, unless a region is named.
closeShare = 6


def mostChanged(timeline, without, withLooks):
  """[left, top, width, height] of the part of the frame, a closeShare-th of it across, that a look changes most."""
  width, height = timeline.width // closeShare, timeline.height // closeShare
  changed = numpy.abs(withLooks.astype(numpy.float32) - without.astype(numpy.float32)).sum(axis=2)
  held = cv2.boxFilter(changed, cv2.CV_32F, (width, height), normalize=False, anchor=(0, 0))[
    :timeline.height - height + 1, :timeline.width - width + 1]
  top, left = numpy.unravel_index(int(numpy.argmax(held)), held.shape)
  return [Fraction(int(left)), Fraction(int(top)), Fraction(width), Fraction(height)]


def closeUps(context, timeline, cuts, frame, region, size):
  """(planes of the part of a frame named, or of the part that changes most, as each cut composites it at the
  timeline's own size, enlarged pixel by pixel to a tile's size, and their difference made visible; the part; by how
  many times the difference is shown)."""
  whole = (timeline.width, timeline.height)
  graph, labels = Graph(), []
  for cut in cuts:
    renderer = CutRenderer(context, cut)
    piece, = renderer.stretchPieces(frame, frame + 1)
    labels.append(renderer.stacked(graph, piece, whole, False))
  without, withLooks = (pixels[..., :3] for pixels in colourReview.levelsOf(context, graph, labels, whole))
  region = mostChanged(timeline, without, withLooks) if region is None else region
  left, top, right, bottom = colourReview.regionOf(timeline, whole, region)
  parts = [pixels[top:bottom, left:right] for pixels in (without, withLooks)]
  apart = numpy.abs(parts[1].astype(numpy.int64) - parts[0]).astype(numpy.float64)
  times = max(1, min(32, int(128 / max(1.0, float(numpy.percentile(apart, 99.5))))))
  parts.append(numpy.clip(apart * times, 0, 255).astype(numpy.uint8))
  shown = []
  for part in parts:
    factor = min(size[0] / part.shape[1], size[1] / part.shape[0])
    enlarged = cv2.resize(part, (max(1, round(part.shape[1] * factor)), max(1, round(part.shape[0] * factor))),
      interpolation=cv2.INTER_NEAREST if factor >= 1 else cv2.INTER_AREA)
    tile = numpy.zeros((size[1], size[0], 3), dtype=numpy.uint8)
    tile[:enlarged.shape[0], :enlarged.shape[1]] = enlarged
    shown.append(tile)
  return shown, region, times


def lookPicture(context, name, shot, time, frame, tileWidth, region=None):
  """A shot's looks on one frame of the cut, as tiles in a row: the frame as the render composites it without the
  looks of the shot and of its track, and the frame with them, labelled with what they are there. For a shot that
  is keyed two tiles come between: what the key leaves of the shot as black and white, white staying, and the
  shot as it is laid on the stack over a checkerboard. Under them a part of the frame close up, at the timeline's own
  size and enlarged: without the looks, with them, and their difference made visible; the part named by region, or
  the one the looks change most. The frame is the shot's middle one where none is named."""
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
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"look{shot:04d}-{found:06d}w{tileWidth}"
    + ("" if region is None else "at" + "-".join(str(round(number)) for number in region)) + ".png")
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
    close, part, times = closeUps(context, timeline, (bare, timeline), found, region, size)
    where = "close at " + " ".join(formatTime(number) for number in part)
    across = max(len(labels), len(close))
    cells = [(place, 0) for place in range(len(labels))] + [(place, 1) for place in range(len(close))]
    for place, words in enumerate((("without", where), ("with", where), (f"difference, {times} times", where))):
      label = graph.label("close")
      graph.chains.append(f"[{graph.planeInput(close[place][None], timeline.frameRate)}:0]format=gbrp,setsar=1[{label}]")
      labels.append(label)
      said.append(words)
    clip = ownPictures(context, graph, labels, folder)
    tiles = [Tile(clip, place, size, words) for place, words in enumerate(said)]
    cellWidth, cellHeight = writePicture(context.tools, tiles, cells, picture)
  return {"file": picture, "shot": shot, "frame": found, "time": formatTime(timeline.timeOf(found)),
    "width": across * cellWidth, "height": 2 * cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "columns": columns, "close": {"columns": ["without", "with", "difference"], "region": [formatTime(number)
      for number in part], "differenceTimes": times}, "looks": [{"of": what, **{part: getattr(look, part).model_dump(mode="json")
      for part in (*lookParts, "clean") if getattr(look, part) is not None},
      "onThisFrame": {value: f"{float(number):.4f}" for value, number in own.items()}} for what, look, own in numbers]}
