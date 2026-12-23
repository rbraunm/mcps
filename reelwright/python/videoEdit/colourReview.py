"""Measuring the colour of shots as the cut shows them, matching one shot's colour to another's, and the picture
of a shot's colour beside its neighbours'.

What is measured of a shot is its picture as its transform places it in the frame and its own colour settings leave
it, before its track's colour settings, in R'G'B' at full range, every pixel weighed by the alpha it is laid on
with: so a shot with a mask is measured through its mask, and a rectangle of the frame narrows it further."""
import os
import tempfile

import numpy

from videoEdit import shotColour, timelineEdits
from videoEdit.cutRender import CutRenderer, Graph, Profile, renderSize
from videoEdit.cutReview import checkerboard, cutFrame, frameLabel, ownPictures
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import provenFrames
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder
from videoEdit.sourceFrames import Tile, inRows, writePicture
from videoEdit.timelineModel import largestOffset, loadTimeline

measuredWidth = 480
mostMeasuredFrames = 24
scopeKinds = ("histogram", "waveform", "vectorscope")


def spread(entry, count):
  """Up to count frames of the timeline spread evenly over a shot, the middle one for one."""
  if not 1 <= count <= mostMeasuredFrames:
    raise ProjectError(f"a shot's colour is measured on 1 to {mostMeasuredFrames} of its frames, got {count}")
  return list(dict.fromkeys(entry.start + (2 * place + 1) * entry.length // (2 * count) for place in range(count)))


def framesOf(timeline, entry, frame, count):
  """The frames of the timeline a shot is measured on: the one named, which is one of its own, or count spread
  over it."""
  measuredOn = spread(entry, count)
  if frame is None:
    return measuredOn
  if not entry.start <= frame < entry.end:
    raise ProjectError(f"frame {frame} is not one of shot {entry.shot}'s, which are {entry.start} to {entry.end - 1}")
  return [frame]


def layerChain(renderer, graph, entry, frame, size, coloured):
  """Adds the chains of a shot's picture on one frame as it is placed, keyed and masked, with its own colour
  settings where coloured says so and never its track's, its looks or its opacity; returns the label."""
  label = renderer.keyed(graph, renderer.placed(graph, entry, frame, frame + 1, size, False), entry, frame, frame + 1, size)
  if coloured:
    label = renderer.coloured(graph, label, entry, frame, frame + 1, False, [(entry.colour, entry.start)])
  if entry.masks:
    label = renderer.fadedBy(graph, label, renderer.maskPlane(graph, entry, frame, frame + 1, size, False))
  return label


def levelsOf(context, graph, labels, size):
  """The pixels of one frame of each labelled chain of a graph, [chain, row, column, 4] as red, green, blue and
  alpha, every source frame proven as in a render."""
  chains = [*graph.chains, *(f"[{label}]trim=end_frame=1,setpts={place},format=rgba[{label}read]"
    for place, label in enumerate(labels))]
  shown = f"[{labels[0]}read]"
  if len(labels) > 1:
    chains.append("".join(f"[{label}read]" for label in labels) + f"interleave=nb_inputs={len(labels)}[read]")
    shown = "[read]"
  with tempfile.TemporaryDirectory() as folder, graph.onDisk() as inputs:
    written = os.path.join(folder, "read.txt")
    with open(written, "w", encoding="utf-8", newline="\n") as graphFile:
      graphFile.write(";\n".join(chains))
    output, report = context.tools.runFFmpeg([*inputs, "-/filter_complex", written, "-map", shown, "-an", "-frames:v",
      str(len(labels)), "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgba", "-"], reads=provenFrames)
  graph.check(report)
  return numpy.frombuffer(output, dtype=numpy.uint8).reshape(len(labels), size[1], size[0], 4)


def regionOf(timeline, size, region):
  """(left, top, right, bottom) in a render's pixels of a rectangle [left, top, width, height] of the timeline's
  frame; the whole render where none is given."""
  if region is None:
    return 0, 0, size[0], size[1]
  if len(region) != 4:
    raise ProjectError(f"a region is the four numbers left, top, width and height of a rectangle of the frame, got "
      f"{len(region)}")
  if any(abs(number) > largestOffset for number in region) or region[2] <= 0 or region[3] <= 0:
    raise ProjectError(f"a region lies within {largestOffset} pixels of the frame's corner and has a width and a "
      f"height above 0, got {[formatTime(number) for number in region]}")
  left, top, width, height = (float(number) for number in region)
  if left < 0 or top < 0 or left + width > timeline.width or top + height > timeline.height:
    raise ProjectError(f"the region {[formatTime(number) for number in region]} does not lie inside the frame, which "
      f"is {timeline.width} by {timeline.height}")
  across, down = size[0] / timeline.width, size[1] / timeline.height
  found = (round(left * across), round(top * down), round((left + width) * across), round((top + height) * down))
  if found[0] >= found[2] or found[1] >= found[3]:
    raise ProjectError(f"the region {[formatTime(number) for number in region]} holds no pixel of the picture measured, "
      f"which is {size[0]} by {size[1]} for the frame's {timeline.width} by {timeline.height}")
  return found


def weighed(pixels, bounds):
  """(levels [count, 3], weights [count]) of measured pixels [frame, row, column, 4] inside bounds."""
  left, top, right, bottom = bounds
  inside = pixels[:, top:bottom, left:right].reshape(-1, 4).astype(numpy.float64)
  return inside[:, :3], inside[:, 3] / 255


def measured(context, renderer, entry, frames, region, coloured):
  """(levels, weights) of a shot's picture on the given frames of the timeline, inside a region of the frame."""
  timeline = renderer.timeline
  size = renderSize(timeline, Profile(min(measuredWidth, timeline.width), False, "draft", False))
  graph = Graph()
  labels = [layerChain(renderer, graph, entry, frame, size, coloured) for frame in frames]
  return weighed(levelsOf(context, graph, labels, size), regionOf(timeline, size, region))


def measuredPicture(context, renderer, name, sides):
  """Writes what a match measured as tiles in a row, each (label, shot, frame of the timeline, region, whether
  with its own colour settings): the shot's picture on that frame, cut to the region measured and fitted into
  the tile, over a checkerboard. Returns the picture's path."""
  timeline = renderer.timeline
  size = renderSize(timeline, Profile(min(measuredWidth, timeline.width), False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    "measured" + "-".join(f"{entry.shot:04d}f{frame}" for _, entry, frame, _, _ in sides) + ".png")
  with tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    graph.chains += [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(sides)}" + "".join(f"[checker{place}]" for place in range(len(sides)))]
    for place, (_, entry, frame, region, coloured) in enumerate(sides):
      left, top, right, bottom = regionOf(timeline, size, region)
      graph.chains.append(f"[{layerChain(renderer, graph, entry, frame, size, coloured)}]crop={right - left}:"
        f"{bottom - top}:{left}:{top},scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease:flags=neighbor,"
        f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2:color=black@0,setsar=1[cut{place}]")
      graph.chains.append(f"[checker{place}][cut{place}]overlay=format=gbrp:alpha=straight[tile{place}]")
    clip = ownPictures(context, graph, [f"tile{place}" for place in range(len(sides))], folder)
    tiles = [Tile(clip, place, size, (f"shot {entry.shot} {label}", frameLabel(timeline, frame),
      "the whole frame" if region is None else "region " + " ".join(formatTime(number) for number in region)))
      for place, (label, entry, frame, region, _) in enumerate(sides)]
    writePicture(context.tools, tiles, inRows(len(tiles), len(tiles)), picture)
  return picture


def described(measure):
  """A measured picture's colour for a result: per channel its mean and its spread, in levels."""
  means, spreads = shotColour.statistics(*measure)
  return {"mean": [round(float(level), 2) for level in means], "spread": [round(float(level), 2) for level in spreads]}


def apart(first, second):
  perChannel, mean = shotColour.distance(first, second)
  return {"distance": round(mean, 2), "perChannel": [round(value, 2) for value in perChannel]}


def requirePicture(entry):
  if entry.isAdjustment:
    raise ProjectError(f"shot {entry.shot} is an adjustment, which has no picture of its own to measure")


def matchColour(context, name, shot, toShot, method, frameCount, frame, toFrame, region, toRegion):
  """Measures a shot and the shot it is to look like, and writes the curves that bring the first to the second
  into the first's colour settings, in place of whatever those held. Returns what was measured before and after,
  and a picture of the first frame measured of each, cut to its region: what the two measures were taken from.
  The method measure writes nothing: both shots are measured as they render now, settings and all."""
  timeline = loadTimeline(context.folder, name)
  (_, target), (_, reference) = timeline.located(shot), timeline.located(toShot)
  for entry in (target, reference):
    requirePicture(entry)
  if shot == toShot:
    raise ProjectError("a shot is matched to another shot")
  frames, toFrames = framesOf(timeline, target, frame, frameCount), framesOf(timeline, reference, toFrame, frameCount)
  asItRenders = method == "measure"
  with makingDerived(context.folder):
    renderer = CutRenderer(context, timeline)
    before = measured(context, renderer, target, frames, region, asItRenders)
    wanted = measured(context, renderer, reference, toFrames, toRegion, True)
    picture = measuredPicture(context, renderer, name, [("as measured", target, frames[0], region, asItRenders),
      ("as measured", reference, toFrames[0], toRegion, True)])
  if asItRenders:
    return (timeline, timeline), {"shot": shot, "toShot": toShot, "method": method, "frames": frames,
      "toFrames": toFrames, "measured": picture, "reference": described(wanted),
      "asItRenders": {**described(before), **apart(before, wanted)}}
  curves = dict(zip(shotColour.channels, shotColour.matchingCurves(before, wanted, method)))
  changed = context.editTimeline(name, lambda cut: timelineEdits.setColour(cut, shot, None, {}, curves, None, True))
  with makingDerived(context.folder):
    after = measured(context, CutRenderer(context, changed[1]), changed[1].located(shot)[1], frames, region, True)
  return changed, {"shot": shot, "toShot": toShot, "method": method, "frames": frames, "toFrames": toFrames,
    "measured": picture,
    "reference": described(wanted), "before": {**described(before), **apart(before, wanted)},
    "after": {**described(after), **apart(after, wanted)},
    "curves": {channel: [[formatTime(level) for level in point] for point in points] for channel, points in curves.items()}}


def statisticsLabels(measure):
  means, spreads = shotColour.statistics(*measure)
  return ("mean " + " ".join(f"{level:.0f}" for level in means), "spread " + " ".join(f"{level:.0f}" for level in spreads))


def neighbours(timeline, entry):
  """(the shot before a shot on its track, the shot after it): those nearest to it that have a picture; None
  where there is none."""
  track, _ = timeline.located(entry.shot)
  shown = [other for other in track.entries if not other.isAdjustment]
  place = next(place for place, other in enumerate(shown) if other.shot == entry.shot)
  return shown[place - 1] if place else None, shown[place + 1] if place + 1 < len(shown) else None


def scopeChain(kind, label, size):
  """A chain that draws a scope of a labelled picture at a size: ffmpeg's histogram, waveform or vectorscope of
  its R'G'B' levels."""
  drawn = {"histogram": "format=gbrp,histogram=display_mode=parade:levels_mode=logarithmic",
    "waveform": "format=gbrp,waveform=mode=column:display=parade:components=7:intensity=0.2",
    "vectorscope": "format=gbrp,vectorscope=mode=color3:graticule=green"}[kind]
  return f"[{label}]{drawn},scale={size[0]}:{size[1]}:flags=bicubic,format=gbrp,setsar=1[{label}{kind}]"


def colourPicture(context, name, shot, time, frame, tileWidth, scopes):
  """A shot's colour on one frame beside its neighbours', in a row: the last frame of the shot before it on its
  track, the shot without its own colour settings, the shot with them, and the first frame of the shot after it,
  each as its transform places it over a checkerboard, with its own colour settings and without its track's, and
  labelled with the mean and the spread of its red, green and blue. With scopes, a second row holds the scope of
  each."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  requirePicture(entry)
  if scopes is not None and scopes not in scopeKinds:
    raise ProjectError(f"a scope is one of {list(scopeKinds)}, got {scopes!r}")
  found = (entry.start + entry.end - 1) // 2 if time is None and frame is None else cutFrame(timeline, time, frame)
  if not entry.start <= found < entry.end:
    raise ProjectError(f"frame {found} is not one of shot {shot}'s, which are {entry.start} to {entry.end - 1}")
  before, after = neighbours(timeline, entry)
  shown = [(what, other, at, coloured) for what, other, at, coloured in (("before it", before, before and before.end - 1, True),
    ("without its colour", entry, found, False), ("with its colour", entry, found, True),
    ("after it", after, after and after.start, True)) if other is not None]
  renderer = CutRenderer(context, timeline)
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"colour{shot:04d}-{found:06d}{'' if scopes is None else scopes}w{tileWidth}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    labels = [layerChain(renderer, graph, other, at, size, coloured) for _, other, at, coloured in shown]
    measures = [weighed(pixels[None], (0, 0, *size)) for pixels in levelsOf(context, graph, labels, size)]
    graph = Graph()
    labels = [layerChain(renderer, graph, other, at, size, coloured) for _, other, at, coloured in shown]
    graph.chains += [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(labels)}" + "".join(f"[checker{place}]" for place in range(len(labels)))]
    graph.chains += [f"[checker{place}][{label}]overlay=format=gbrp:alpha=straight"
      + (f",split[tile{place}][scoped{place}]" if scopes else f"[tile{place}]") for place, label in enumerate(labels)]
    drawn = [f"tile{place}" for place in range(len(labels))]
    if scopes:
      graph.chains += [scopeChain(scopes, f"scoped{place}", size) for place in range(len(labels))]
      drawn += [f"scoped{place}{scopes}" for place in range(len(labels))]
    clip = ownPictures(context, graph, drawn, folder)
    tiles = [Tile(clip, place, size, (f"shot {other.shot} {what}", frameLabel(timeline, at), *statisticsLabels(measure)))
      for place, ((what, other, at, _), measure) in enumerate(zip(shown, measures))]
    tiles += [Tile(clip, len(shown) + place, size, (f"{scopes} of shot {other.shot} {what}",))
      for place, (what, other, _, _) in enumerate(shown)] if scopes else []
    cellWidth, cellHeight = writePicture(context.tools, tiles, inRows(len(tiles), len(shown)), picture)
  own = {what: measure for (what, _, _, _), measure in zip(shown, measures)}
  against = lambda what: {} if what not in own else {"without": apart(own["without its colour"], own[what]),
    "with": apart(own["with its colour"], own[what])}
  return {"file": picture, "shot": shot, "frame": found, "time": formatTime(timeline.timeOf(found)),
    "width": len(shown) * cellWidth, "height": (2 if scopes else 1) * cellHeight, "tileWidth": cellWidth,
    "tileHeight": cellHeight, "tiles": [{"column": place, "what": what, "shot": other.shot, "frame": at, **described(measure)}
      for place, ((what, other, at, _), measure) in enumerate(zip(shown, measures))],
    "distanceToTheShotBefore": against("before it"), "distanceToTheShotAfter": against("after it")}
