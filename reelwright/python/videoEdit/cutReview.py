"""Looking at the cut: renders of it, and pictures taken from those renders. A picture's frames come out of the
same rendered pieces a preview is joined from, joined the same way, so what a picture shows is what the render
shows. Where a picture also shows what a render does not hold by itself (a layer alone, a shot's picture before its
transform), that is made by the compiler's own chains of the same frame, each source frame proven as in a render."""
import bisect
import dataclasses
import math
import os
import tempfile
from fractions import Fraction

import numpy

from videoEdit import (cutOutputs, cutRender, cutSound, keyframes, shotTitles, sourceColour, sourceFrames, sourceMotion,
  sourceProbe)
from videoEdit.blendModes import normal
from videoEdit.cutLayers import Change, cutsAmong, opaque, shownStretches, transformValues, wipeSteps
from videoEdit.cutRender import CutRenderer, Graph, Profile, literal, renderSize
from videoEdit.exactTime import formatMilliseconds, formatTime
from videoEdit.mediaTools import ownRender, provenFrames
from videoEdit.projectFiles import (ProjectError, derivedAlone, derivedFolder, makingDerived, removeHalfMade,
  rendersFolderName, reviewFolder, unfinished)

outputsFolderName = "outputs"
from videoEdit.sourceFrames import (Clip, Tile, inRows, maximumTiles, requireGrid, requireTileCount, writePicture,
  writeSnug)
from videoEdit.timelineEdits import describedMask, nested, owner
from videoEdit.timelineModel import loadTimeline, titleValues


def requireShots(timeline):
  if timeline.length == 0:
    raise ProjectError("the timeline holds no shots, so there is no cut to look at")


def cutFrame(timeline, time, frame):
  """A frame of the cut named by its number or by a time of the timeline."""
  requireShots(timeline)
  if (time is None) == (frame is None):
    raise ProjectError("give exactly one of time and frame")
  found = timeline.frameAt(time) if frame is None else frame
  if not 0 <= found < timeline.length:
    raise ProjectError(f"frame {found} is outside the cut, which has frames 0 to {timeline.length - 1}")
  return found


def stretch(timeline, first, end):
  """(first, end) of a stretch of the cut, the whole cut where neither is given."""
  requireShots(timeline)
  return timeline.stretch(first, end)


def shotLabel(names):
  return f"shot {cutRender.shotText(names)}" if names else "no shot"


def frameLabel(timeline, frame):
  return f"f{frame} {formatMilliseconds(timeline.timeOf(frame))}s"


def cutTiles(renderer, frames, tileWidth, folder, notes=None, output=None):
  """(tiles showing frames of the cut, or of one of its outputs, named; the shots each shows from the bottom layer
  up). The pieces that hold the frames are rendered or taken from the cache and joined into one file in folder,
  and the tiles are frames of that file. Each is labelled with its layers (a transition as 3>4) and its frame, and
  with its note where notes are given."""
  timeline = renderer.timeline
  profile = Profile(tileWidth, False, "draft" if tileWidth is not None else "final", False, output)
  size = renderSize(timeline, profile)
  pieces = renderer.stretchPieces(0, timeline.length, output)
  firsts = [piece.first for piece in pieces]
  holding = [pieces[bisect.bisect_right(firsts, frame) - 1] for frame in frames]
  rendered, _, _ = renderer.rendered(sorted(set(holding), key=lambda piece: piece.first), profile)
  joined = os.path.join(folder, "pieces.mp4")
  clip = Clip("the cut", joined, renderer.joined(rendered, joined, None), None, 0, sourceColour.outputColour(*size))
  place, framesBefore = {}, 0
  for piece, _ in rendered:
    place[piece] = framesBefore - piece.first
    framesBefore += piece.frames
  shots = [piece.shots for piece in holding]
  return [Tile(clip, frame + place[piece], size, (shotLabel(piece.names), frameLabel(timeline, frame), *note))
    for frame, piece, note in zip(frames, holding, [()] * len(frames) if notes is None else [(note,) for note in notes])], shots


def regionView(timeline, region, width):
  """How a region of the timeline's frame, [left, top, width, height] in its pixels, is shown width pixels wide (its
  own width when None): (the width to render the frame at, None for the timeline's own; the part of that render).
  A region is never enlarged beyond the frame's own pixels."""
  if len(region) != 4:
    raise ProjectError(f"a region is [left, top, width, height] in pixels of the timeline's frame, got {region}")
  left, top, across, down = region
  if not (0 <= left and 0 <= top and 16 <= across and 16 <= down and left + across <= timeline.width
      and top + down <= timeline.height):
    raise ProjectError(f"a region lies inside the timeline's frame of {timeline.width} by {timeline.height} and is at "
      f"least 16 pixels each way, got {region}")
  wanted = across if width is None else width
  if not 16 <= wanted <= across:
    raise ProjectError(f"a region {across} pixels wide is shown 16 to {across} pixels wide (it is not enlarged), got "
      f"{wanted}")
  whole = min(timeline.width, max(cutRender.smallestRenderWidth, 2 * math.ceil(Fraction(wanted * timeline.width, 2 * across))))
  scaled = lambda length: length * whole // timeline.width
  return (None if whole == timeline.width else whole,
    (scaled(left), scaled(top), max(1, scaled(across)), max(1, scaled(down))))


def regionOf(region):
  """What a result says of the region a picture shows."""
  return {} if region is None else {"region": list(region)}


def cutPicture(context, timeline, name, frames, tileWidth, cells, fileName, notes=None, grid=None, region=None):
  """Writes frames of the cut as one labelled picture, each tile in its (column, row) cell, under the lines of a
  grid in pixels of the timeline's frame where a step is given, and cut to a region of the frame where one is."""
  requireTileCount(len(frames), f"{len(frames)} frames")
  picture = os.path.join(reviewFolder(context.folder, "cut", name), fileName)
  renderWidth, part = (tileWidth, None) if region is None else regionView(timeline, region, tileWidth)
  lines = frameGrid(timeline, grid, renderSize(timeline, Profile(renderWidth, False, "draft", False)))
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    tiles, shots = cutTiles(CutRenderer(context, timeline), frames, renderWidth, folder, notes)
    cellWidth, cellHeight = writePicture(context.tools, [dataclasses.replace(tile, grid=lines, part=part)
      for tile in tiles], cells, picture)
  return {**gridOf(timeline, grid), **regionOf(region), "file": picture, "width": (max(column for column, _ in cells) + 1) * cellWidth,
    "height": (max(row for _, row in cells) + 1) * cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "tiles": [{"row": row, "column": column, "frame": frame, "time": formatTime(timeline.timeOf(frame)), "shots": found}
      for (column, row), frame, found in zip(cells, frames, shots)]}


def frameGrid(timeline, step, size):
  """A grid in pixels of the timeline's frame over a picture of a size that shows the whole frame."""
  return requireGrid(step, (timeline.width, timeline.height), size)


def gridOf(timeline, step):
  """What a result says of the grid a picture was given."""
  return {} if step is None else {"grid": {"step": step, "of": [timeline.width, timeline.height],
    "unit": "pixels of the timeline's frame"}}


def regionName(region):
  return "" if region is None else "at" + "_".join(str(number) for number in region)


def grabCutFrame(context, name, time, frame, width, grid=None, region=None):
  timeline = loadTimeline(context.folder, name)
  found = cutFrame(timeline, time, frame)
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"frame{found:06d}{regionName(region)}"
    f"{'' if width is None else f'w{width}'}{'' if grid is None else f'grid{grid}'}.png")
  renderWidth, part = (width, None) if region is None else regionView(timeline, region, width)
  lines = frameGrid(timeline, grid, renderSize(timeline, Profile(renderWidth, False, "draft", False)))
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    (tile,), (shots,) = cutTiles(CutRenderer(context, timeline), [found], renderWidth, folder)
    shown = Tile(tile.clip, tile.index, tile.size, (), lines, part=part)
    writePicture(context.tools, [shown], [(0, 0)], picture)
  return {"file": picture, "frame": found, "time": formatTime(timeline.timeOf(found)), "shots": shots,
    "width": shown.shown[0], "height": shown.shown[1], **gridOf(timeline, grid), **regionOf(region)}


usualFramesEitherSide = 4
usualShotTiles = 12
widestPairedStrip = 3840


def stripFrames(timeline, time, frame, shot, before, after, step):
  """(the frames a strip shows, the step between them, what its file's name starts with): the frames either side
  of a frame or a time, or with a shot the shot's frames from its first to its last, the last always among them."""
  if step is not None and not 1 <= step <= keyframes.mostFrames:
    raise ProjectError(f"a strip's step is 1 to {keyframes.mostFrames} frames from tile to tile, got {step}")
  if shot is not None:
    if time is not None or frame is not None or before is not None or after is not None:
      raise ProjectError("a strip through a shot runs from the shot's first frame to its last: shot goes with step "
        "and without time, frame, before and after")
    _, entry = timeline.located(shot)
    step = max(1, -(-(entry.length - 1) // (usualShotTiles - 1))) if step is None else step
    frames = list(dict.fromkeys([*range(entry.start, entry.end, step), entry.end - 1]))
    requireTileCount(len(frames), f"shot {shot}'s {entry.length} frames at every {step}")
    return frames, step, f"shot{shot:04d}"
  centre = cutFrame(timeline, time, frame)
  before, after = (usualFramesEitherSide if count is None else count for count in (before, after))
  if before < 0 or after < 0:
    raise ProjectError(f"a strip shows 0 or more frames before and after, got {before} and {after}")
  step = 1 if step is None else step
  requireTileCount(before + after + 1, f"{before} before and {after} after one frame")
  # A strip near either end of the cut shows the frames there are.
  frames = [centre + step * place for place in range(-before, after + 1) if 0 <= centre + step * place < timeline.length]
  return frames, step, "strip"


def cutFrameStrip(context, name, time, frame, before, after, tileWidth, step=None, columns=None, grid=None, region=None,
    shot=None, output=None):
  timeline = loadTimeline(context.folder, name)
  requireShots(timeline)
  frames, step, start = stripFrames(timeline, time, frame, shot, before, after, step)
  if columns is not None and columns < 1:
    raise ProjectError(f"a strip has at least 1 tile a row, got {columns}")
  fileName = (f"{start}{frames[0]:06d}-{frames[-1]:06d}{regionName(region)}w{tileWidth}{'' if step == 1 else f'step{step}'}"
    f"{'' if columns is None else f'in{columns}'}{'' if grid is None else f'grid{grid}'}"
    f"{'' if output is None else f'-{output}'}.png")
  if output is None:
    return cutPicture(context, timeline, name, frames, tileWidth, inRows(len(frames), columns or len(frames)), fileName,
      grid=grid, region=region)
  if region is not None:
    raise ProjectError("a region is a part of the timeline's frame shown close; with output every frame is the "
      "timeline's whole frame beside the output's, so the two do not go together")
  stated = timeline.output(output)
  pairWidth = tileWidth + besideWidth(timeline, renderSize(timeline, Profile(tileWidth, False, "draft", False, output))[1])
  return outputSheet(context, timeline, name, frames, tileWidth, columns or max(1, widestPairedStrip // pairWidth),
    fileName, grid, stated)


def requireFramesEitherSide(frames):
  if frames < 1:
    raise ProjectError(f"a cut is shown with at least one frame either side, got {frames}")


def cutPointStrip(context, name, shot, frames, tileWidth):
  """The cut at a shot's first frame: the frames before it and the shot's own first frames."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  requireFramesEitherSide(frames)
  requireTileCount(2 * frames, f"{frames} frames either side of the cut")
  shown = list(range(max(0, entry.start - frames), min(timeline.length, entry.start + frames)))
  return {"cutFrame": entry.start, **cutPicture(context, timeline, name, shown, tileWidth,
    inRows(len(shown), len(shown)), f"cutAtShot{shot:04d}-{frames}w{tileWidth}.png")}


def cutPointSheet(context, name, first, end, frames, rows, tileWidth):
  """A row per cut of a stretch, each the frames before the cut and the frames from it on, the cut running down the
  middle of the picture. A stretch with more cuts than rows is shown up to the last row, and the result says where
  the next sheet starts."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  requireFramesEitherSide(frames)
  if rows < 1:
    raise ProjectError(f"a sheet has at least one row, got {rows}")
  requireTileCount(2 * frames * rows, f"{rows} rows of {frames} frames either side of a cut")
  pieces = CutRenderer(context, timeline).stretchPieces(0, timeline.length)
  cuts = [cut for cut in cutsAmong(pieces) if first <= cut.frame < end]
  if not cuts:
    raise ProjectError(f"frames {first} to {end - 1} of the cut hold no cut")
  shown, following = cuts[:rows], cuts[rows:]
  placed = [(frame, (frame - cut.frame + frames, row)) for row, cut in enumerate(shown)
    for frame in range(max(0, cut.frame - frames), min(timeline.length, cut.frame + frames))]
  result = cutPicture(context, timeline, name, [frame for frame, _ in placed], tileWidth, [cell for _, cell in placed],
    f"cuts{shown[0].frame:06d}-{shown[-1].frame:06d}-{frames}w{tileWidth}.png")
  return {**result, "cuts": [{"row": row, "frame": cut.frame, "from": cut.before, "to": cut.after}
    for row, cut in enumerate(shown)], "cutsFollowing": len(following),
    "nextFirstFrame": following[0].frame if following else None}


def cutContactSheet(context, name, columns, rows, first, end, tileWidth, grid=None, track=None, output=None):
  """One tile per stretch of the cut over which the same layers reach the screen, in cut order: its middle frame.
  A stretch of the cut with more of them than the sheet has tiles is shown up to the last tile, and the result says
  where the next sheet starts."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  if columns < 1 or rows < 1:
    raise ProjectError(f"a contact sheet has at least one column and one row, got {columns} by {rows}")
  requireTileCount(columns * rows, f"{columns} columns by {rows} rows")
  if track is None:
    pieces = [(piece.first, piece.end) for piece in shownStretches(CutRenderer(context, timeline).stretchPieces(first, end))
      if piece.layers]
  else:
    pieces = sorted((max(entry.start, first), min(entry.end, end)) for entry in timeline.track(track).entries
      if entry.start < end and entry.end > first)
  if not pieces:
    raise ProjectError(f"no shot {'shows' if track is None else f'of the track {track} lies'} in frames {first} to "
      f"{end - 1} of the cut")
  shown, following = pieces[:columns * rows], pieces[columns * rows:]
  frames = [(start + stop - 1) // 2 for start, stop in shown]
  fileName = (f"sheet{first:06d}-{shown[-1][1] - 1:06d}-{columns}x{rows}w{tileWidth}"
    f"{'' if grid is None else f'grid{grid}'}{'' if track is None else f'of{track}'}"
    f"{'' if output is None else f'-{output}'}.png")
  result = (cutPicture(context, timeline, name, frames, tileWidth, inRows(len(shown), columns), fileName, grid=grid)
    if output is None else outputSheet(context, timeline, name, frames, tileWidth, columns, fileName, grid,
    timeline.output(output)))
  return {**result, "shotsFollowing": len(following), "nextFirstFrame": following[0][0] if following else None}


def windowOn(timeline, size, window):
  """(left, top, width, height), in the pixels of a picture of a size that shows the timeline's whole frame, of the
  part of a window [left, top, width, height] of the frame that lies inside it; at least two pixels each way."""
  left, top, width, height = window
  edges = [min(size[0] - 1, max(0, round(left * size[0] / timeline.width))),
    min(size[1] - 1, max(0, round(top * size[1] / timeline.height))),
    min(size[0], max(1, round((left + width) * size[0] / timeline.width))),
    min(size[1], max(1, round((top + height) * size[1] / timeline.height)))]
  return edges[0], edges[1], max(2, edges[2] - edges[0]), max(2, edges[3] - edges[1])


def besideWidth(timeline, height):
  """The width at which the timeline's frame is rendered to stand about height pixels high beside an output's."""
  return min(timeline.width, max(cutRender.smallestRenderWidth, 2 * round(Fraction(timeline.width * height, 2 * timeline.height))))


trackedColour = "0x00E5FF"
trackedMark = 9


def trackedOn(renderer, frames, windows):
  """Per frame of the cut, the motion tracks of the shots on screen there: each with its shot, its name, the middle
  of its points in the timeline's frame and whether the frame's window, [left, top, width, height], holds it.
  Tracks whose middle lies outside the timeline's frame are left out."""
  timeline, layers = renderer.timeline, renderer.layers
  found = []
  tracks = {}
  for frame, (left, top, width, height) in zip(frames, windows):
    piece, = renderer.stretchPieces(frame, frame + 1)
    for entry in piece.entries:
      if entry.shot not in tracks:
        tracks.update(sourceMotion.tracksAmong(renderer.context, [entry]) or {entry.shot: {}})
    marks = []
    for entry in piece.entries:
      for motion, track in tracks[entry.shot].items():
        centre = sourceMotion.centreIn(layers, entry, track, frame)
        if centre is not None and 0 <= centre[0] < timeline.width and 0 <= centre[1] < timeline.height:
          marks.append({"shot": entry.shot, "motion": motion, "x": round(centre[0], 1), "y": round(centre[1], 1),
            "inTheWindow": left <= centre[0] < left + width and top <= centre[1] < top + height})
    found.append(marks)
  return found


def markOn(timeline, size, mark):
  """The box drawn on a picture of a size that shows the timeline's whole frame about a tracked thing's middle."""
  x, y = int(mark["x"] * size[0] / timeline.width), int(mark["y"] * size[1] / timeline.height)
  left, top = max(0, x - trackedMark // 2), max(0, y - trackedMark // 2)
  return left, top, min(trackedMark, size[0] - left), min(trackedMark, size[1] - top), trackedColour


def outputSheet(context, timeline, name, frames, tileWidth, columns, fileName, grid, output):
  """Frames of the cut as one of its outputs shows them, each as a pair of tiles at one height: the timeline's own
  frame, bright where the output's window on that frame keeps it and dimmed where the window crops it away, with
  the window's line drawn and, where a step is given, under a grid in the frame's pixels; and beside it that frame
  of the output, its titles laid out in its own frame. So what a reframing loses stands next to what it shows. The
  middle of every motion track of the shots on screen is boxed on the timeline's frame, and named under it where
  the window does not hold it."""
  requireTileCount(2 * len(frames), f"{len(frames)} frames, each as the timeline's frame and the output's")
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False, output.name))
  own = besideWidth(timeline, size[1])
  ownSize = renderSize(timeline, Profile(own, False, "draft", False))
  lines = frameGrid(timeline, grid, ownSize)
  framings = [cutOutputs.framingOver(timeline, output, frame, frame + 1)[0] for frame in frames]
  facts = [cutOutputs.shown(timeline, output, framing) for framing in framings]
  picture = os.path.join(reviewFolder(context.folder, "cut", name), fileName)
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as inside:
    renderer = CutRenderer(context, timeline)
    tracked = trackedOn(renderer, frames, [cutOutputs.window(timeline, output, framing) for framing in framings])
    whole, shots = cutTiles(renderer, frames, own, folder)
    framed, _ = cutTiles(renderer, frames, tileWidth, inside, None, output.name)
    kept = [dataclasses.replace(tile, grid=lines, kept=windowOn(timeline, ownSize, fact["window"]),
      boxes=tuple(markOn(timeline, ownSize, mark) for mark in marks),
      labels=(*tile.labels, f"{output.name} keeps {100 * fact['shareOfTheFrameShown']:.0f} percent"
        + "".join(f", not {mark['motion']}" for mark in marks if not mark["inTheWindow"])))
      for tile, fact, marks in zip(whole, facts, tracked)]
    cells = [(2 * column + side, row) for side in (0, 1) for column, row in inRows(len(frames), columns)]
    widths, heights = writeSnug(context.tools, [*kept, *framed], cells, picture)
  return {**gridOf(timeline, grid), "file": picture, "output": output.name, "width": sum(widths), "height": sum(heights),
    "timelineTile": list(ownSize), "tileWidth": size[0], "tileHeight": size[1],
    "tiles": [{"row": row, "column": column, "frame": frame, "time": formatTime(timeline.timeOf(frame)), "shots": found,
      **fact, "tracked": marks} for (column, row), frame, found, fact, marks in zip(inRows(len(frames), columns), frames,
      shots, facts, tracked)]}


outline = (255, 220, 0)
largestStrip = 12
largestCurve = 2000


def checkerboard(renderer, size, label):
  """The checkerboard a layer is shown over, on the frames of a renderer's timeline."""
  return sourceFrames.checkerboard(size, renderer.timeline.frameRate, label)


def ownPictures(context, graph, labels, folder):
  """A clip of one frame per labelled chain of a graph, in a file of the folder: frames that no render holds by
  themselves, made from proven source frames."""
  path = os.path.join(folder, "own.mov")
  # Each chain's one frame is given its place in the clip as its time, and the frames are put out in that order.
  chains = [*graph.chains,
    *(f"[{label}]trim=end_frame=1,setpts={place}[{label}one]" for place, label in enumerate(labels))]
  if len(labels) > 1:
    chains.append("".join(f"[{label}one]" for label in labels) + f"interleave=nb_inputs={len(labels)}[own]")
    shown = "[own]"
  else:
    shown = f"[{labels[0]}one]"
  written = os.path.join(folder, "own.txt")
  with open(written, "w", encoding="utf-8", newline="\n") as graphFile:
    graphFile.write(";\n".join(chains))
  with graph.onDisk() as inputs:
    _, report = context.tools.runFFmpeg([*inputs, "-/filter_complex", written, "-map", shown, "-an", "-frames:v",
      str(len(labels)), "-fps_mode", "passthrough", "-c:v", "png", "-y", path], reads=provenFrames)
  graph.check(report)
  return Clip("own", path, sourceProbe.renderedFrameTimes(context.tools, path)[0], None, 0, cutRender.composited)


def cutLayerSheet(context, name, time, frame, tileWidth):
  """The layers that reach the screen on one frame of the cut, each alone over a checkerboard as it is laid on the
  stack (placed by its transform, with its opacity), from the bottom, and then the frame as the render has it."""
  timeline = loadTimeline(context.folder, name)
  found = cutFrame(timeline, time, frame)
  renderer = CutRenderer(context, timeline)
  layers = renderer.layers
  piece, = renderer.stretchPieces(found, found + 1)
  if not piece.layers:
    raise ProjectError(f"no shot covers frame {found} of the cut, so it has no layers to show")
  requireTileCount(len(piece.entries) + 1, f"{len(piece.entries)} layers and the result")
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"layers{found:06d}w{tileWidth}.png")
  across = {entry.shot: layer.transition.kind for layer in piece.layers if isinstance(layer, Change)
    for entry in layer.entries}
  described = [{"shot": entry.shot, "track": layers.trackOf[entry.shot].name, "blend": layers.blend(entry),
    "opacityLevel": layers.levels(entry, found, found + 1)[0], "isTransformed": layers.isTransformed(entry),
    **({"transition": across[entry.shot]} if entry.shot in across else {}),
    **({"masks": len(entry.masks)} if entry.masks else {})} for entry in piece.entries]
  under = [entry for track in timeline.tracks for entry in track.entries if entry.start <= found < entry.end
    and all(entry is not layer for layer in piece.entries)]
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    labels = renderer.layerChains(graph, piece, size, False)
    graph.chains.append(checkerboard(renderer, size, "checker"))
    graph.chains.append(f"[checker]split={len(labels)}" + "".join(f"[checker{place}]" for place in range(len(labels))))
    graph.chains += [f"[checker{place}][{label}]overlay=format=gbrp:alpha=straight[alone{place}]"
      for place, label in enumerate(labels)]
    clip = ownPictures(context, graph, [f"alone{place}" for place in range(len(labels))], folder)
    tiles = [Tile(clip, place, size, (f"shot {layer['shot']} on {layer['track']}",
      f"{layer['blend']} {layer['opacityLevel']}/{opaque}{' masked' if 'masks' in layer else ''}"))
      for place, layer in enumerate(described)]
    (result,), _ = cutTiles(renderer, [found], tileWidth, folder)
    tiles.append(Tile(result.clip, result.index, result.size, ("result", frameLabel(timeline, found))))
    cells = inRows(len(tiles), len(tiles))
    cellWidth, cellHeight = writePicture(context.tools, tiles, cells, picture)
  return {"file": picture, "frame": found, "time": formatTime(timeline.timeOf(found)), "width": len(tiles) * cellWidth,
    "height": cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "layers": [{"column": place, **layer} for place, layer in enumerate(described)], "resultColumn": len(described),
    "hidden": [entry.shot for entry in under]}


# How bright the part of a shot that its masks take away is shown in a picture of the masks, of 255.
maskedAway = 90


def maskPicture(context, name, shot, time, frame, tileWidth, grid=None):
  """A shot's masks on one frame of the cut, four tiles in a row: the shot's picture as its transform places it,
  over a checkerboard, dimmed where the masks take it away and so by the soft edge too, with the line of every
  drawn shape in yellow; what the masks leave as black and white; the shot as it is laid on the stack; and the
  frame as the render has it. The frame is the shot's middle one where none is named."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  if not entry.masks:
    raise ProjectError(f"shot {shot} has no masks to show; setMask gives it one")
  found = (entry.start + entry.end - 1) // 2 if time is None and frame is None else cutFrame(timeline, time, frame)
  if not entry.start <= found < entry.end:
    raise ProjectError(f"frame {found} is not one of shot {shot}'s, which are {entry.start} to {entry.end - 1}")
  renderer = CutRenderer(context, timeline)
  layers = renderer.layers
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"masks{shot:04d}-{found:06d}w{tileWidth}{'' if grid is None else f'grid{grid}'}.png")
  ruled = frameGrid(timeline, grid, size)
  drawn = [mask for mask in entry.masks if mask.shape != "matte"]
  lines = numpy.zeros((1, size[1], size[0]), dtype=numpy.uint8)
  for mask in drawn:
    lines = numpy.maximum(lines, 255 * layers.maskDrawn(entry, mask, found, found + 1, size)[1])
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    placed = renderer.placed(graph, entry, found, found + 1, size, False)
    plane = renderer.maskPlane(graph, entry, found, found + 1, size, False)
    yellow = "0x" + "".join(f"{level:02X}" for level in outline)
    graph.chains += [checkerboard(renderer, size, "checker"), "[checker]split[checkerwhole][checkerleft]",
      f"[{placed}]split[placedwhole][placedleft]", f"[{plane}]split=3[planeshown][planeleft][planealone]",
      "[checkerwhole][placedwhole]overlay=format=gbrp:alpha=straight,split[whole][dimmed]",
      f"[dimmed]lutrgb=r='val*{maskedAway}/255':g='val*{maskedAway}/255':b='val*{maskedAway}/255'[away]",
      f"color=c={yellow}:s={size[0]}x{size[1]}:r={timeline.frameRate},format=gbrp[yellow]", "[planealone]format=gbrp[matte]"]
    over = renderer.mixedBy(graph, renderer.mixedBy(graph, "away", "whole", "planeshown"), "yellow",
      renderer.handedPlane(graph, lines))
    left = renderer.fadedBy(graph, "placedleft", "planeleft")
    graph.chains.append(f"[checkerleft][{left}]overlay=format=gbrp:alpha=straight[masked]")
    clip = ownPictures(context, graph, [over, "matte", "masked"], folder)
    labels = [(f"shot {shot} and its {len(entry.masks)} mask{'s' if len(entry.masks) > 1 else ''}", frameLabel(timeline, found)),
      ("what the masks leave", "white shows"), ("as laid on", "over a checkerboard")]
    tiles = [Tile(clip, place, size, lines, ruled) for place, lines in enumerate(labels)]
    (result,), (shots,) = cutTiles(renderer, [found], tileWidth, folder)
    tiles.append(Tile(result.clip, result.index, result.size, ("result", shotLabel([str(seen) for seen in shots])), ruled))
    cellWidth, cellHeight = writePicture(context.tools, tiles, inRows(4, 4), picture)
  values = lambda mask: {value: f"{float(keyframes.valueAt(mask.value(value), found - entry.start)):.3f}"
    for value in mask.valueNames}
  return {"file": picture, "shot": shot, "frame": found, "time": formatTime(timeline.timeOf(found)),
    "width": 4 * cellWidth, "height": cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "columns": ["masksOverShot", "matte", "asLaidOn", "result"], "shots": shots, **gridOf(timeline, grid),
    "masks": [{"mask": number, **describedMask(mask), "onThisFrame": values(mask)}
      for number, mask in enumerate(entry.masks, 1)]}


def turned(rotation):
  return math.cos(math.radians(rotation)), math.sin(math.radians(rotation))


def shownOf(timeline, values):
  """The corners, in the timeline's frame as the shot lies in it untransformed, of what the frame shows of the shot
  under a transform."""
  positionX, positionY, scale, rotation, anchorX, anchorY = (float(value) for value in values[:6])
  cosine, sine = turned(rotation)
  pivot = (timeline.width / 2 + anchorX, timeline.height / 2 + anchorY)
  corners = []
  for x in (0, timeline.width):
    for y in (0, timeline.height):
      fromPivot = (x - pivot[0] - positionX, y - pivot[1] - positionY)
      corners.append((pivot[0] + (cosine * fromPivot[0] + sine * fromPivot[1]) / scale,
        pivot[1] + (-sine * fromPivot[0] + cosine * fromPivot[1]) / scale))
  return corners


def outlined(timeline, values, view, zoom):
  """A filter that draws, on a view of the untransformed frame (its left, top and how many of its pixels one of the
  timeline's is), the outline of what the frame shows under a transform: the pixels whose place in the frame is
  within a pixel of the view of the frame's edge."""
  positionX, positionY, scale, rotation, anchorX, anchorY = (float(value) for value in values[:6])
  cosine, sine = turned(rotation)
  pivot = (timeline.width / 2 + anchorX, timeline.height / 2 + anchorY)
  # Where pixel (X, Y) of the view lies in the frame: its place in the untransformed frame, scaled and turned about
  # the pivot and moved.
  first = (view[0] + 0.5 / zoom - pivot[0], view[1] + 0.5 / zoom - pivot[1])
  across = (scale * cosine / zoom, -scale * sine / zoom, pivot[0] + positionX + scale * (cosine * first[0] - sine * first[1]))
  down = (scale * sine / zoom, scale * cosine / zoom, pivot[1] + positionY + scale * (sine * first[0] + cosine * first[1]))
  place = ";".join(f"st({number},({literal(perColumn)})*X+({literal(perRow)})*Y+({literal(start)}))"
    for number, (perColumn, perRow, start) in ((1, across), (2, down)))
  edge = literal(scale / zoom)
  onEdge = (f"between(ld(1),-{edge},{timeline.width}+{edge})*between(ld(2),-{edge},{timeline.height}+{edge})"
    f"*(1-between(ld(1),{edge},{timeline.width}-{edge})*between(ld(2),{edge},{timeline.height}-{edge}))")
  return "geq=" + ":".join(f"{plane}='{place};if({onEdge},{level},p(X,Y))'" for plane, level in zip("rgb", outline))


def motionLabels(values, level):
  """The lines under a tile that shows a shot's picture before its transform: the transform there, in short."""
  return (f"scale {float(values[2]):.3f} turn {float(values[3]):.1f}", f"move {float(values[0]):.1f} {float(values[1]):.1f}",
    f"level {level}")


def shotMotionStrip(context, name, shot, count, tileWidth):
  """A shot at frames spread over its length, in two rows: the cut's frame as the render has it, and under it the
  shot's own picture before its transform, over a checkerboard, with the outline of what the frame shows of it
  drawn in. Every tile of the lower row shows the same stretch of the untransformed frame, wide enough for the
  picture and every outline."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  frames = spreadOver(entry, count)
  renderSize(timeline, Profile(tileWidth, False, "draft", False))
  renderer = CutRenderer(context, timeline)
  layers = renderer.layers
  facts = layers.shown(entry)
  placements = [layers.placements(entry, found, found + 1)[0] for found in frames]
  levels = [layers.levels(entry, found, found + 1)[0] for found in frames]
  width, height, left, top = facts.box
  points = [(left, top), (left + width, top + height), *(corner for values in placements
    for corner in shownOf(timeline, values))]
  view = (min(x for x, _ in points), min(y for _, y in points))
  extent = (max(x for x, _ in points) - view[0], max(y for _, y in points) - view[1])
  zoom = tileWidth / extent[0]
  size = (tileWidth, max(2, round(extent[1] * zoom)))
  placed = (max(1, round(width * zoom)), max(1, round(height * zoom)), round((left - view[0]) * zoom),
    round((top - view[1]) * zoom))
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"motion{shot:04d}-{len(frames)}w{tileWidth}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    graph.chains += [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(frames)}" + "".join(f"[checker{place}]" for place in range(len(frames)))]
    for place, (found, values) in enumerate(zip(frames, placements)):
      chain = renderer.sourceChain(graph, entry, found, found + 1, placed[:2], False)
      graph.chains += [f"{chain}[own{place}]", f"[checker{place}][own{place}]overlay=x={placed[2]}:y={placed[3]}:"
        f"format=gbrp:alpha=straight,{outlined(timeline, values, view, zoom)}[framed{place}]"]
    clip = ownPictures(context, graph, [f"framed{place}" for place in range(len(frames))], folder)
    rendered, shots = cutTiles(renderer, frames, tileWidth, folder)
    own = [Tile(clip, place, size, motionLabels(values, level))
      for place, (values, level) in enumerate(zip(placements, levels))]
    cells = [(place, row) for row in (0, 1) for place in range(len(frames))]
    cellWidth, cellHeight = writePicture(context.tools, [*rendered, *own], cells, picture)
  return {"file": picture, "shot": shot, "width": len(frames) * cellWidth, "height": 2 * cellHeight,
    "tileWidth": cellWidth, "tileHeight": cellHeight,
    "view": {key: f"{float(length):.3f}" for key, length in zip(("left", "top", "width", "height"), (*view, *extent))},
    "tiles": [{"column": place, "frame": found, "time": formatTime(timeline.timeOf(found)), "shots": seen,
      "opacityLevel": level, **{value: formatTime(level) for value, level in zip(transformValues, values)}}
      for place, (found, seen, values, level) in enumerate(zip(frames, shots, placements, levels))]}


def changeOf(renderer, entry):
  """The transition a shot comes in by, as it lies on the timeline."""
  if entry.transition is None:
    raise ProjectError(f"shot {entry.shot} comes in by a cut; it has no transition to show")
  return next(layer for spans in renderer.layers.laid for _, _, layer in spans
    if isinstance(layer, Change) and layer.incoming is entry)


def weightNote(kind, weight):
  """What a transition mixes by on a frame, in short, for a tile's label."""
  if kind == "crossfade":
    return f"in {weight}/{opaque}"
  if isinstance(weight, tuple):
    return f"dip {weight[0]}/{opaque}" if weight[1] == 0 else f"in {weight[1]}/{opaque}"
  return f"wipe {weight / wipeSteps:.3f}"


def transitionStrip(context, name, shot, columns, tileWidth, first):
  """The transition a shot comes in by, frame by frame: the frame before it, every frame of it and the frame after
  it, in rows, each tile labelled with what the transition mixes by there. A transition of more frames than a
  picture holds is shown from frame first on, and the result says where the next picture goes on."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  renderer = CutRenderer(context, timeline)
  change = changeOf(renderer, entry)
  if columns < 1:
    raise ProjectError(f"a strip has at least one column, got {columns}")
  whole = range(max(0, change.first - 1), min(timeline.length, change.end + 1))
  start = whole[0] if first is None else first
  if start not in whole:
    raise ProjectError(f"the transition into shot {shot} is shown from frame {whole[0]} to {whole[-1]}, got {start}")
  frames = list(range(start, whole[-1] + 1))[:maximumTiles]
  inside = [change.first <= frame < change.end for frame in frames]
  progress = [formatTime(renderer.layers.progress(change, frame, frame + 1)[0]) if within else None
    for frame, within in zip(frames, inside)]
  weights = [renderer.layers.weights(change, frame, frame + 1)[0] if within else None
    for frame, within in zip(frames, inside)]
  notes = [weightNote(change.transition.kind, weight) if within else ("before" if frame < change.first else "after")
    for frame, within, weight in zip(frames, inside, weights)]
  result = cutPicture(context, timeline, name, frames, tileWidth, inRows(len(frames), columns),
    f"transition{shot:04d}-{frames[0]:06d}-{frames[-1]:06d}x{columns}w{tileWidth}.png", notes)
  following = whole[-1] - frames[-1]
  return {**result, "shot": shot, "fromShot": change.outgoing.shot, "kind": change.transition.kind, "cutFrame": change.cut,
    "firstFrame": change.first, "lastFrame": change.end - 1,
    "tiles": [{**tile, "inTransition": within, "progress": share, "weight": weight}
      for tile, within, share, weight in zip(result["tiles"], inside, progress, weights)],
    "framesFollowing": following, "nextFirstFrame": frames[-1] + 1 if following else None}


def matchCutPicture(context, name, shot, fromShot, tileWidth):
  """The cut at a shot's first frame as a match cut is judged, in one row: the last frame of the shot before it
  and the shot's own first frame, each as its transform places it in the frame, over black and at full opacity;
  the two at half and half; and their difference, black where they are alike. The shot before is the one that
  ends on its track where the shot starts, or the one named."""
  timeline = loadTimeline(context.folder, name)
  track, entry = timeline.located(shot)
  if fromShot is None:
    touching = [other for other in track.entries if other.end == entry.start]
    if not touching:
      raise ProjectError(f"no shot of track {track.name} ends where shot {shot} starts, at frame {entry.start}; name "
        "the shot whose last frame it is to be laid over as fromShot")
    outgoing = touching[0]
  else:
    outgoing = timeline.located(fromShot)[1]
  renderer = CutRenderer(context, timeline)
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False))
  sides = [(outgoing, outgoing.end - 1), (entry, entry.start)]
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"match{outgoing.shot:04d}to{shot:04d}w{tileWidth}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    pictures = [renderer.laidOn(graph, renderer.black(graph, size), renderer.placed(graph, side, frame, frame + 1, size,
      False), normal) for side, frame in sides]
    graph.chains += [f"[{label}]split=3[{label}alone][{label}mixed][{label}compared]" for label in pictures]
    half = renderer.mixedBy(graph, f"{pictures[0]}mixed", f"{pictures[1]}mixed", renderer.levelPlane(graph, [128], size))
    graph.chains.append(f"[{pictures[0]}compared][{pictures[1]}compared]blend=all_mode=difference[apart]")
    clip = ownPictures(context, graph, [f"{pictures[0]}alone", f"{pictures[1]}alone", half, "apart"], folder)
    labels = [(f"shot {side.shot} {'last' if place == 0 else 'first'}", frameLabel(timeline, frame))
      for place, (side, frame) in enumerate(sides)] + [("half and half", f"{outgoing.shot} under {shot}"),
      ("difference", f"{outgoing.shot} against {shot}")]
    tiles = [Tile(clip, place, size, lines) for place, lines in enumerate(labels)]
    cellWidth, cellHeight = writePicture(context.tools, tiles, inRows(4, 4), picture)
  shown = lambda side, frame: {"shot": side.shot, "frame": frame, "source": side.activeTake.source,
    **nested(side.activeTake),
    "sourceFrame": renderer.layers.framesShown(side, frame, frame + 1)[0]}
  return {"file": picture, "width": 4 * cellWidth, "height": cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "outgoing": shown(*sides[0]), "incoming": shown(*sides[1]),
    "columns": ["outgoing", "incoming", "halfAndHalf", "difference"]}


def titleStrip(context, name, shot, count, tileWidth, output=None):
  """A title across its life, in two rows. On top the frame of the cut before the shot, frames spread over the shot
  (and the middle of the first and of the last change of its opacity, where it comes in and goes out), and the
  frame after it, each as the render has it. Under each of the shot's own frames the title alone, as it is laid on
  the stack (placed, masked, faded), over a checkerboard. With an output, named, both rows are of that output's
  frame, in which the title is laid out again."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  if entry.title is None:
    raise ProjectError(f"shot {shot} shows no title; setTitle places one")
  keyed = [(keyframe.frame, keyframe.value) for keyframe in entry.opacity] if keyframes.isKeyed(entry.opacity) else []
  ramps = [entry.start + (first + last) // 2 for (first, was), (last, now) in zip(keyed, keyed[1:]) if was != now]
  own = sorted({*spreadOver(entry, count), *(frame for frame in (ramps[:1] + ramps[-1:]) if entry.start <= frame < entry.end)})
  before = [entry.start - 1] if entry.start > 0 else []
  after = [entry.end] if entry.end < timeline.length else []
  frames = [*before, *own, *after]
  requireTileCount(len(frames) + len(own), f"{len(frames)} frames of the cut and the title alone on {len(own)} of them")
  renderer = CutRenderer(context, timeline)
  # The renderer of the frame the title is laid out in, and the shot as it is there.
  laying = renderer if output is None else renderer.text(timeline.output(output))
  entry = laying.timeline.located(shot)[1]
  layers = laying.layers
  title = layers.shown(entry).title
  face = laying.titleFace(entry, False)
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False, output))
  levels = [layers.levels(entry, found, found + 1)[0] for found in own]
  numbers = [shotTitles.numbersOn(title, found - entry.start) for found in own]
  whole = (laying.timeline.width, laying.timeline.height)
  drawn = {state: shotTitles.inkBox(shotTitles.picture(context.tools, face, title, state, whole, size))
    for state in dict.fromkeys(numbers)}
  perPixel = Fraction(whole[0], size[0]), Fraction(whole[1], size[1])
  inks = [None if drawn[state] is None else [int(edge * perPixel[place % 2]) for place, edge in enumerate(drawn[state])]
    for state in numbers]
  reaching = [drawn[state] is not None and (drawn[state][0] == 0 or drawn[state][1] == 0 or drawn[state][2] == size[0]
    or drawn[state][3] == size[1]) for state in numbers]
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"title{shot:04d}-{len(own)}w{tileWidth}"
    f"{'' if output is None else f'-{output}'}.png")
  notes = [*["before"] * len(before), *(f"level {level}/{opaque}" for level in levels), *["after"] * len(after)]
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    graph.chains += [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(own)}" + "".join(f"[checker{place}]" for place in range(len(own)))]
    for place, found in enumerate(own):
      alone = laying.layer(graph, entry, found, found + 1, size, False)
      graph.chains.append(f"[checker{place}][{alone}]overlay=format=gbrp:alpha=straight[alone{place}]")
    clip = ownPictures(context, graph, [f"alone{place}" for place in range(len(own))], folder)
    rendered, shots = cutTiles(renderer, frames, tileWidth, folder, notes, output)
    alone = [Tile(clip, place, size, ("the title alone", f"size {float(state[0]):.1f}",
      "reaches the frame's edge" if reaches else "inside the frame"))
      for place, (state, reaches) in enumerate(zip(numbers, reaching))]
    cells = [*((place, 0) for place in range(len(frames))), *((len(before) + place, 1) for place in range(len(own)))]
    cellWidth, cellHeight = writePicture(context.tools, [*rendered, *alone], cells, picture)
  where = [*["before"] * len(before), *["inside"] * len(own), *["after"] * len(after)]
  return {"file": picture, "shot": shot, **({} if output is None else {"output": output}), "text": title.text,
    "width": len(frames) * cellWidth, "height": 2 * cellHeight,
    "tileWidth": cellWidth, "tileHeight": cellHeight,
    "tiles": [{"column": place, "frame": found, "time": formatTime(timeline.timeOf(found)), "shots": seen, "where": lies}
      for place, (found, seen, lies) in enumerate(zip(frames, shots, where))],
    "title": [{"column": len(before) + place, "frame": found, "opacityLevel": level, "ink": ink,
      "reachesFrameEdge": reaches, **{value: f"{float(number):.3f}" for value, number in zip(titleValues, state)}}
      for place, (found, level, ink, reaches, state) in enumerate(zip(own, levels, inks, reaching, numbers))]}


def fittedTo(shown, width):
  """(width, height) of a picture of a display size at a tile's width."""
  if not 16 <= width <= 8192:
    raise ProjectError(f"a picture's width is 16 to 8192 pixels, got {width}")
  return width, max(1, round(Fraction(shown[1] * width, shown[0])))


def nestedStrip(context, name, shot, count, tileWidth):
  """A shot that shows another timeline, at frames spread over its length, in two rows: the cut's frame as the
  render has it, and under it the frame of the shown timeline that the shot shows there, as that timeline's own
  render has it, labelled with that timeline's shots and frame."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  take = entry.activeTake
  if take.timeline is None:
    raise ProjectError(f"shot {shot} shows the source {take.source}, not a timeline")
  frames = spreadOver(entry, count)
  renderer = CutRenderer(context, timeline)
  shown = [renderer.layers.framesShown(entry, found, found + 1)[0] for found in frames]
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"nested{shot:04d}-{len(frames)}w{tileWidth}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as inside:
    outer, shots = cutTiles(renderer, frames, tileWidth, folder)
    inner, innerShots = cutTiles(renderer.inner(entry), shown, tileWidth, inside,
      [f"in {take.timeline}"] * len(frames))
    cells = [(place, row) for row in (0, 1) for place in range(len(frames))]
    cellWidth, cellHeight = writePicture(context.tools, [*outer, *inner], cells, picture)
  return {"file": picture, "shot": shot, "timeline": take.timeline, "width": len(frames) * cellWidth,
    "height": 2 * cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "tiles": [{"column": place, "frame": found, "time": formatTime(timeline.timeOf(found)), "shots": seen,
      "timelineFrame": frame, "timelineShots": within}
      for place, (found, seen, frame, within) in enumerate(zip(frames, shots, shown, innerShots))]}


def spreadOver(entry, count):
  """Frames of the timeline spread evenly from a shot's first to its last, at most count of them."""
  if not 2 <= count <= largestStrip:
    raise ProjectError(f"a strip that follows a shot has 2 to {largestStrip} frames, got {count}")
  return list(dict.fromkeys(entry.start + place * (entry.length - 1) // (count - 1) for place in range(count)))


def shotTimes(context, name, shot, first, end):
  """What a shot's active take shows on each of a stretch of the shot's frames, counted from its first: the speed,
  the source time, the source frame on screen then, and where pictures between source frames are generated,
  whether the frame is a source frame."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  take = entry.activeTake
  context.requireFits(timeline, entry, take)
  first, end = 0 if first is None else first, entry.length if end is None else end
  if not 0 <= first < end <= entry.length or end - first > largestCurve:
    raise ProjectError(f"a shot's time is read over 1 to {largestCurve} of its frames, which are 0 to "
      f"{entry.length - 1}, got {first} to {end - 1}")
  times = context.sourceTimes(timeline, entry, take, entry.start + first, entry.start + end)
  speeds = keyframes.valuesOver(entry.speed, first, end)
  generated = {} if entry.inBetweens == "none" else {"isSourceFrame": [context.startsFrame(take.source, time)
    for time in times]}
  return {"shot": shot, "take": take.name, "source": take.source, **nested(take), "inBetweens": entry.inBetweens,
    "countsFrom": "the shot's first frame", "firstFrame": first, "lastFrame": end - 1,
    "speeds": [formatTime(speed) for speed in speeds], "sourceTimes": [formatTime(time) for time in times],
    "sourceFrames": [context.frameOf(take, time) for time in times], **generated}


def shotTimeStrip(context, name, shot, count, tileWidth):
  """A shot's own source picture at frames spread over its length, each labelled with the source frame and time it
  shows there and with the speed: how a speed ramp, a hold or a reverse goes through the source, read as stills."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  frames = spreadOver(entry, count)
  renderer = CutRenderer(context, timeline)
  take = entry.activeTake
  renderer.layers.shown(entry)
  size = fittedTo(context.shownSize(take), tileWidth)
  times = [context.sourceTimes(timeline, entry, take, found, found + 1)[0] for found in frames]
  shown = [context.frameOf(take, time) for time in times]
  own = [entry.inBetweens == "none" or context.startsFrame(take.source, time) for time in times]
  speeds = [keyframes.valueAt(entry.speed, found - entry.start) for found in frames]
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"time{shot:04d}-{len(frames)}w{tileWidth}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    graph = Graph()
    graph.chains += [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(frames)}" + "".join(f"[checker{place}]" for place in range(len(frames)))]
    for place, found in enumerate(frames):
      chain = renderer.sourceChain(graph, entry, found, found + 1, size, False)
      graph.chains += [f"{chain}[own{place}]",
        f"[checker{place}][own{place}]overlay=format=gbrp:alpha=straight[shown{place}]"]
    clip = ownPictures(context, graph, [f"shown{place}" for place in range(len(frames))], folder)
    tiles = [Tile(clip, place, size, (f"shot {shot} f{found}",
      f"{'source' if isOwn else 'made after'} f{index} {formatMilliseconds(time)}s", f"speed {float(speed):.3f}"))
      for place, (found, index, time, isOwn, speed) in enumerate(zip(frames, shown, times, own, speeds))]
    cellWidth, cellHeight = writePicture(context.tools, tiles, inRows(len(tiles), len(tiles)), picture)
  return {"file": picture, "shot": shot, "source": take.source, **nested(take), "width": len(frames) * cellWidth,
    "height": cellHeight,
    "tileWidth": cellWidth, "tileHeight": cellHeight,
    "tiles": [{"column": place, "frame": found, "time": formatTime(timeline.timeOf(found)), "speed": formatTime(speed),
      "sourceTime": formatTime(time), "sourceFrame": index, "isSourceFrame": isOwn}
      for place, (found, index, time, isOwn, speed) in enumerate(zip(frames, shown, times, own, speeds))]}


def valueCurve(context, name, shot, track, value, first, end):
  """A keyframed value of a shot, of a track or of the timeline (the song's gain) as numbers: its keyframes, and
  its value on each frame of a stretch of the frames it counts (a shot's own frames from its first, the timeline's
  frames for a track and for the song)."""
  timeline = loadTimeline(context.folder, name)
  owned, _ = owner(timeline, shot, track, value)
  track = track if shot is not None or track is not None else "the song"
  length = owned.length if shot is not None else timeline.length
  curve = owned.value(value)
  first, end = 0 if first is None else first, length if end is None else end
  if not first < end or end - first > largestCurve:
    raise ProjectError(f"a curve is read over 1 to {largestCurve} frames, got {first} to {end - 1}")
  levels = keyframes.valuesOver(curve, first, end)
  return {"value": value, "countsFrom": "the shot's first frame" if track is None else "the timeline's first frame",
    "keyframes": keyframes.described(curve) if keyframes.isKeyed(curve) else [], "firstFrame": first, "lastFrame": end - 1,
    "values": [formatTime(level) for level in levels], "decimals": [f"{float(level):.6f}" for level in levels]}


mixRowHeight, mixLabelHeight, mixAxisHeight, mixFontSize = 96, 34, 20, 13
mixColours = {"wave": (64, 192, 255), "over": (255, 48, 48), "level": (255, 220, 0), "start": (255, 255, 255),
  "end": (120, 120, 120), "lane": (28, 28, 28)}


def mixRow(width, samples, levels, marks, levelTop):
  """One row of the mix's picture as levels [height, width, 3]: the peak of the samples under each column as a bar
  about the row's middle, red where it lies beyond full scale, and nothing where every sample is zero; the level line, the factor each sample was multiplied
  by, with levelTop at the row's top and 0 at its bottom; and a line down the row where each shot starts and where
  it ends. levels are (first sample, level per sample or one number) counted in the row's samples, marks are
  (first sample, sample after the last)."""
  picture = numpy.zeros((mixRowHeight, width, 3), dtype=numpy.uint8)
  count = len(samples)
  bounds = numpy.arange(width + 1) * count // width
  columnOf = lambda sample: min(width - 1, sample * width // count)
  loudest = numpy.abs(samples).max(axis=1)
  filled = bounds[1:] > bounds[:-1]
  peaks = numpy.zeros(width)
  peaks[filled] = numpy.maximum.reduceat(loudest, bounds[:-1][filled])
  middle, reach = mixRowHeight // 2, mixRowHeight // 2 - 1
  rows = numpy.arange(mixRowHeight)[:, None]
  bars = (numpy.abs(rows - middle) <= numpy.round(numpy.minimum(peaks, 1) * reach)[None, :]) & (peaks > 0)[None, :]
  picture[bars & (peaks <= 1)[None, :]] = mixColours["wave"]
  picture[bars & (peaks > 1)[None, :]] = mixColours["over"]
  for first, level in levels:
    held = numpy.full(1, level) if not isinstance(level, numpy.ndarray) else level
    last = first + (len(level) if isinstance(level, numpy.ndarray) else 0)
    for column in range(columnOf(first), (columnOf(max(first, last - 1)) if isinstance(level, numpy.ndarray) else width - 1) + 1):
      shown = held[min(len(held) - 1, max(0, bounds[column] - first))]
      picture[mixRowHeight - 1 - int(round(min(float(shown), levelTop) / levelTop * (mixRowHeight - 1))), column] = \
        mixColours["level"]
  for first, end in marks:
    picture[:, columnOf(first)] = mixColours["start"]
    picture[:, columnOf(max(first, end - 1))] = mixColours["end"]
  return picture


def mixPicture(context, name, first, end, width):
  """The mix of a stretch of the cut as waveforms: a row for each sound track, for each picture track with shots
  whose own sound is on, for the song and, last, for the mix as it is rendered, all over the same frames. Each
  row shows its sound as it enters the mix, after gains, fades and ducking, with the level it was multiplied by
  as a yellow line and a line where each shot starts; the labels name the shots with their gain and fades, each
  row's peak, and the mix's loudness."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  if not 320 <= width <= 8192:
    raise ProjectError(f"a picture of the mix is 320 to 8192 pixels wide, got {width}")
  renderer = CutRenderer(context, timeline)
  mix = renderer.mix
  if not mix.hasSound:
    raise ProjectError("the cut has no sound to show: the project has no song, the timeline no shot on a sound track "
      "and no picture shot whose own sound is on")
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"mix{first:06d}-{end - 1:06d}w{width}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    song = renderer.checkedSong(False)
    songPath = None if song is None else song[1]
    mixed = mix.mixed(first, end, songPath)
    normalising = None if timeline.loudness is None else renderer.measuredMix(songPath, False,
      timeline.loudness)["normalising"]
    final = mixed.total * 10 ** ((normalising["gain"] if normalising else 0.0) / 20)
    integrated, truePeak = mix.loudnessOf(final)
    count = len(final)
    highest = max([1.0, *(float(numpy.max(voice.level)) for voice in mixed.voices),
      *([float(numpy.max(mixed.songLevel))] if mixed.song is not None else [])])
    levelTop = 2 ** math.ceil(math.log2(highest))
    columnOf = lambda sample: min(width - 1, sample * width // count)
    described, bands, labels = [], [], []
    ordered = [*((row, "soundTrack" if any(row == track.name for track in timeline.soundTracks) else "ownSound",
      mixed.rows[row]) for row in mixed.rows), *([("song", "song", mixed.song)] if mixed.song is not None else []),
      ("mix", "mix", final)]
    for place, (row, kind, samples) in enumerate(ordered):
      top = mixAxisHeight + place * (mixLabelHeight + mixRowHeight)
      voices = [voice for voice in mixed.voices if voice.row == row]
      levels = [(voice.first - mixed.start, voice.level) for voice in voices]
      if kind == "song":
        levels = [(0, mixed.songLevel)]
      bands += [numpy.full((mixLabelHeight, width, 3), mixColours["lane"], dtype=numpy.uint8), mixRow(width, samples,
        levels, [(voice.first - mixed.start, voice.end - mixed.start) for voice in voices], levelTop)]
      peak = cutSound.decibels(float(numpy.abs(samples).max(initial=0)))
      loud = "silent" if peak is None else f"peak {peak:+.1f} dBFS"
      if kind == "mix":
        loud += ("" if integrated is None else f"  {integrated:.1f} LUFS") + (
          "" if truePeak is None else f"  true peak {truePeak:+.1f} dBFS") + (
          f"  brought there by {normalising['gain']:+.2f} dB" if normalising else "")
      labels.append((4, top + 2, f"{row}  {loud}"))
      shots = []
      for voice in voices:
        sound = voice.entry.sound
        gain = cutSound.decibels(float(numpy.atleast_1d(voice.level)[0])) if not (sound.fadeIn or voice.entry.transition) \
          else float(keyframes.valueAt(sound.gain, 0) + keyframes.valueAt(voice.track.gain, voice.entry.start))
        fades = "".join(f" {word} {frames}f" for word, frames in (("in", sound.fadeIn), ("out", sound.fadeOut)) if frames)
        labels.append((columnOf(voice.first - mixed.start) + 3, top + 2 + mixFontSize + 3,
          f"shot {voice.entry.shot} {gain:+.1f} dB{fades}" if gain is not None else f"shot {voice.entry.shot} off{fades}"))
        shots.append({"shot": voice.entry.shot, "source": voice.entry.activeTake.source,
          "firstFrame": voice.entry.start, "lastFrame": voice.entry.end - 1,
          "x": [columnOf(voice.first - mixed.start), columnOf(voice.end - 1 - mixed.start)], "gain": gain,
          "fadeIn": sound.fadeIn, "fadeOut": sound.fadeOut, "peak": cutSound.decibels(voice.peak),
          **({} if voice.silent is None else {"silent": voice.silent}),
          **({"framesWithoutSound": voice.framesWithoutSound} if voice.framesWithoutSound else {})})
      described.append({"row": row, "kind": kind, "top": top + mixLabelHeight, "bottom": top + mixLabelHeight + mixRowHeight,
        "peak": peak, **({"shots": shots} if kind in ("soundTrack", "ownSound") else {})})
    axis = numpy.zeros((mixAxisHeight, width, 3), dtype=numpy.uint8)
    step = next((step for step in (1, 2, 5, 10, 24, 25, 30, 48, 50, 60, 100, 120, 240, 250, 300, 500, 600, 1000, 1200, 2400,
      5000, 6000, 12000, 24000, 60000, 120000) if step * width / (end - first) >= 110), 240000)
    for frame in range(-(-first // step) * step, end, step):
      column = columnOf(mix.sample(frame) - mixed.start)
      axis[:, column] = mixColours["end"]
      labels.append((column + 3, 3, f"f{frame} {float(timeline.timeOf(frame)):.2f}s"))
    image = numpy.concatenate([axis, *bands])
    raw = os.path.join(folder, "mix.rgb")
    image.tofile(raw)
    fontFile = context.tools.labelFont.replace("\\", "/").replace(":", "\\:")
    graph = os.path.join(folder, "graph.txt")
    with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
      graphFile.write("[0:v]" + ",".join(["null", *(f"drawtext=fontfile='{fontFile}':expansion=none:text='{text}':x={x}:"
        f"y={y}:fontsize={mixFontSize}:fontcolor=white" for x, y, text in labels)]) + "[picture]")
    with unfinished(picture) as partial:
      context.tools.runFFmpeg(["-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{image.shape[0]}",
        "-i", raw, "-/filter_complex", graph, "-map", "[picture]", "-frames:v", "1", "-y", partial], reads=ownRender)
    over = mixed.frameOf(mix, numpy.abs(final).max(axis=1) > 1)
  ducked = [entry.shot for entry in mix.duckedUnder(mixed.start, mixed.start + count)]
  return {"file": picture, "width": width, "height": int(image.shape[0]), "firstFrame": first, "lastFrame": end - 1,
    "sampleRate": mixed.rate, "samples": count, "levelLineTop": cutSound.decibels(levelTop), "rows": described,
    "song": None if mixed.song is None else {"gain": keyframes.described(timeline.songGain),
      "lowestLevel": cutSound.decibels(float(numpy.min(mixed.songLevel))), "ducksUnderShots": ducked},
    "mix": {"peak": cutSound.decibels(float(numpy.abs(final).max(initial=0))),
      "framesOverFullScale": [[runFirst, runEnd - 1] for runFirst, runEnd, flag in cutRender.runsOf(
        [bool(flag) for flag in over], first) if flag],
      "integratedLoudness": integrated, "truePeak": truePeak, "normalising": normalising}}


def renderFile(projectFolder, name, isPreview, stretchOfCut, output=None):
  """Where a render goes: a folder of its timeline's name, for an output a folder of the output's name inside
  that under outputs, and in it a file named by what it is (the cut or a preview) and, for a stretch, the
  stretch's first and last frame. No two renders share a file: a timeline's and an output's name are each their
  own folder, and the names inside are made of fixed words and numbers."""
  kind = "preview" if isPreview else "cut"
  fileName = f"{kind}.mp4" if stretchOfCut is None else f"{kind}.{stretchOfCut[0]}-{stretchOfCut[1] - 1}.mp4"
  return os.path.join(derivedFolder(projectFolder, rendersFolderName, name, *(() if output is None
    else (outputsFolderName, output))), fileName)


def renderCut(context, name, first, end, previewWidth, output=None):
  """Renders a stretch of the cut to a file in the project's renders folder, as the timeline itself or as one of
  its outputs, named: the final picture with every source checked by its whole content, or with previewWidth a
  small draft with shot numbers and timecode burned in. Everything the render needs (every source, the song, room
  for the burn-in) is checked before a piece is made."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  renderer = CutRenderer(context, timeline)
  isPreview = previewWidth is not None
  stated = None if output is None else timeline.output(output)
  profile = Profile(previewWidth, True, "draft", False, output) if isPreview else Profile(None, False, "final", True, output)
  size = renderSize(timeline, profile)
  pieces = renderer.stretchPieces(first, end, output)
  if profile.burnIn:
    cutRender.requireBurnInFits(timeline, profile, pieces)
  target = renderFile(context.folder, name, isPreview, None if (first, end) == (0, timeline.length) else (first, end),
    output)
  loudness, said = renderer.loudnessOf(output), lambda arguments: " ".join(part.lstrip("-") for part in arguments[1:])
  with makingDerived(context.folder):
    done = renderer.cut(pieces, profile, target)
    normalised = {}
    if done["hasSound"] and loudness is not None:
      song = renderer.checkedSong(profile.readWhole)
      normalised = {"normalising": renderer.measuredMix(None if song is None else song[1], profile.readWhole,
        loudness)["normalising"]}
  encoding, pixelFormat = renderer.encodingOf(profile)
  return {"file": target, **({} if stated is None else {"output": output}), "firstFrame": first, "lastFrame": end - 1,
    "frames": end - first, "encoding": {"picture": said(encoding), "pixelFormat": pixelFormat,
      "colour": " ".join(sourceColour.outputColour(*size)), **({"sound": said(renderer.soundEncoding(output)),
      "loudness": None if loudness is None else loudness.model_dump(mode="json"), **normalised}
      if done["hasSound"] else {})},
    "seconds": formatTime(timeline.timeOf(end - first)), "width": size[0], "height": size[1], "pieces": len(pieces),
    "piecesFromCache": len(pieces) - done["piecesRendered"], **done,
    "shots": list(dict.fromkeys(shot for piece in pieces for shot in piece.shots)),
    "framesWithoutAShot": sum(piece.frames for piece in pieces if not piece.layers)}


outputColours = ("0xFFDC00", "0x00E5FF", "0xFF4FD8", "0x5CFF5C", "0xFF8A1E", "0xFFFFFF")
outputColourNames = ("yellow", "cyan", "pink", "green", "orange", "white")


def outputPicture(context, name, time, frame, tileHeight, outputs, grid=None):
  """One frame of a timeline as each of its outputs shows it, in a row: first the timeline's own frame with the
  window of every output drawn on it, each in a colour of its own, and then that frame of each output, all at one
  height. What an output crops away lies outside its rectangle; a window that reaches beyond the frame is drawn
  where it lies inside, and the output is black beyond. With grid the timeline's frame is ruled in its pixels, so
  that a reframing's centre can be read off it."""
  timeline = loadTimeline(context.folder, name)
  found = cutFrame(timeline, time, frame)
  if not timeline.outputs:
    raise ProjectError(f"the timeline {name} has no outputs to show beside itself; setOutput makes one")
  shown = [timeline.output(output) for output in (outputs if outputs is not None else
    [output.name for output in timeline.outputs])]
  if not 1 <= len(shown) <= len(outputColours) or len({output.name for output in shown}) != len(shown):
    raise ProjectError(f"a picture shows 1 to {len(outputColours)} outputs beside the timeline's frame, each once, got "
      f"{len(shown)}")
  if not 64 <= tileHeight <= 2160 or tileHeight % 2:
    raise ProjectError(f"a tile's height is an even number from 64 to 2160, got {tileHeight}")
  widthAt = lambda size: max(cutRender.smallestRenderWidth, 2 * round(Fraction(size[0] * tileHeight, 2 * size[1])))
  own = besideWidth(timeline, tileHeight)
  ownSize = renderSize(timeline, Profile(own, False, "draft", False))
  framings = [cutOutputs.framingOver(timeline, output, found, found + 1)[0] for output in shown]
  facts = [cutOutputs.shown(timeline, output, framing) for output, framing in zip(shown, framings)]
  boxes = [(*windowOn(timeline, ownSize, fact["window"]), colour) for colour, fact in zip(outputColours, facts)]
  ruled = frameGrid(timeline, grid, ownSize)
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"outputs{found:06d}h{tileHeight}{'' if grid is None else f'grid{grid}'}-{'-'.join(output.name for output in shown)}"[:150]
    + ".png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    renderer = CutRenderer(context, timeline)
    (whole,), (shots,) = cutTiles(renderer, [found], own, folder)
    tiles = [Tile(whole.clip, whole.index, whole.size, (f"the timeline {timeline.width}x{timeline.height}",
      frameLabel(timeline, found), *(f"{colourName} {output.name}" for colourName, output in zip(outputColourNames, shown))),
      ruled, tuple(boxes), kept=boxes[0][:4] if len(shown) == 1 else None)]
    widths = []
    for output, colourName, fact, framing in zip(shown, outputColourNames, facts, framings):
      widths.append(min(output.width, widthAt((output.width, output.height))))
      holder = os.path.join(folder, output.name)
      os.makedirs(holder)
      (tile,), _ = cutTiles(renderer, [found], widths[-1], holder, None, output.name)
      tiles.append(Tile(tile.clip, tile.index, tile.size, (f"{output.name} {output.width}x{output.height} ({colourName})",
        f"{output.framing} zoom {float(framing[2]):.3g}"
        + ("" if fact["byShot"] is None else f" by shot {fact['byShot']}"),
        f"shows {100 * fact['shareOfTheFrameShown']:.0f} percent of the frame")))
    columns, (height,) = writeSnug(context.tools, tiles, inRows(len(tiles), len(tiles)), picture)
  return {"file": picture, "frame": found, "time": formatTime(timeline.timeOf(found)), "shots": shots,
    "width": sum(columns), "height": height,
    "timeline": {"column": 0, "width": timeline.width, "height": timeline.height, "tile": list(ownSize)},
    **gridOf(timeline, grid),
    "outputs": [{"column": place, "left": sum(columns[:place]), "output": output.name, "width": output.width,
      "height": output.height, "framing": output.framing, "colour": colourName, "tile": [width, tile.size[1]], **fact}
      for place, (output, colourName, fact, width, tile) in enumerate(zip(shown, outputColourNames, facts, widths, tiles[1:]), 1)]}


def pruneCache(context):
  """Removes from the render cache what no render of a whole timeline, as the timelines stand, is joined from, and
  what a stopped process left half made; refused while another call is making pictures or renders."""
  with derivedAlone(context.folder, "prune the cache"):
    halfMade = removeHalfMade(context.folder)
    return {**cutRender.pruneCache(context), "halfMadeFilesRemoved": len(halfMade)}
