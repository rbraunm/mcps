"""Looking at the cut: renders of it, and pictures taken from those renders. A picture's frames come out of the
same rendered pieces a preview is joined from, joined the same way, so what a picture shows is what the render
shows. Where a picture also shows what a render does not hold by itself (a layer alone, a shot's picture before its
transform), that is made by the compiler's own chains of the same frame, each source frame proven as in a render."""
import bisect
import math
import os
import tempfile

from videoEdit import cutRender, keyframes, sourceColour, sourceProbe
from videoEdit.cutLayers import Piece, cutsBetween, opaque, transformValues
from videoEdit.cutRender import CutRenderer, Profile, checkShownFrames, literal, renderSize
from videoEdit.exactTime import formatMilliseconds, formatTime
from videoEdit.mediaTools import provenFrames
from videoEdit.projectFiles import (ProjectError, derivedAlone, derivedFolder, makingDerived, removeHalfMade,
  rendersFolderName, reviewFolder)
from videoEdit.sourceFrames import Clip, Tile, inRows, requireTileCount, writePicture
from videoEdit.timelineModel import loadTimeline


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


def shotLabel(shots):
  return f"shot {cutRender.shotText(shots)}" if shots else "no shot"


def frameLabel(timeline, frame):
  return f"f{frame} {formatMilliseconds(timeline.timeOf(frame))}s"


def cutTiles(renderer, frames, tileWidth, folder):
  """(tiles showing frames of the cut, the shots each shows from the bottom layer up). The pieces that hold the
  frames are rendered or taken from the cache and joined into one file in folder, and the tiles are frames of that
  file."""
  timeline = renderer.timeline
  profile = Profile(tileWidth, False, "draft" if tileWidth is not None else "final", False)
  size = renderSize(timeline, profile)
  pieces = renderer.stretchPieces(0, timeline.length)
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
  return [Tile(clip, frame + place[piece], size, (shotLabel(found), frameLabel(timeline, frame)))
    for frame, piece, found in zip(frames, holding, shots)], shots


def cutPicture(context, timeline, name, frames, tileWidth, cells, fileName):
  """Writes frames of the cut as one labelled picture, each tile in its (column, row) cell."""
  requireTileCount(len(frames), f"{len(frames)} frames")
  picture = os.path.join(reviewFolder(context.folder, "cut", name), fileName)
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    tiles, shots = cutTiles(CutRenderer(context, timeline), frames, tileWidth, folder)
    cellWidth, cellHeight = writePicture(context.tools, tiles, cells, picture)
  return {"file": picture, "width": (max(column for column, _ in cells) + 1) * cellWidth,
    "height": (max(row for _, row in cells) + 1) * cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "tiles": [{"row": row, "column": column, "frame": frame, "time": formatTime(timeline.timeOf(frame)), "shots": found}
      for (column, row), frame, found in zip(cells, frames, shots)]}


def grabCutFrame(context, name, time, frame, width):
  timeline = loadTimeline(context.folder, name)
  found = cutFrame(timeline, time, frame)
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"frame{found:06d}{'' if width is None else f'w{width}'}.png")
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    (tile,), (shots,) = cutTiles(CutRenderer(context, timeline), [found], width, folder)
    writePicture(context.tools, [Tile(tile.clip, tile.index, tile.size, ())], [(0, 0)], picture)
  return {"file": picture, "frame": found, "time": formatTime(timeline.timeOf(found)), "shots": shots,
    "width": tile.size[0], "height": tile.size[1]}


def cutFrameStrip(context, name, time, frame, before, after, tileWidth):
  timeline = loadTimeline(context.folder, name)
  centre = cutFrame(timeline, time, frame)
  if before < 0 or after < 0:
    raise ProjectError(f"a strip shows 0 or more frames before and after, got {before} and {after}")
  requireTileCount(before + after + 1, f"{before} before and {after} after one frame")
  # A strip near either end of the cut shows the frames there are.
  frames = list(range(max(0, centre - before), min(timeline.length - 1, centre + after) + 1))
  return cutPicture(context, timeline, name, frames, tileWidth, inRows(len(frames), len(frames)),
    f"strip{frames[0]:06d}-{frames[-1]:06d}w{tileWidth}.png")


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
  cuts = [(earlier, later) for earlier, later in cutsBetween(pieces) if first <= later.first < end]
  if not cuts:
    raise ProjectError(f"frames {first} to {end - 1} of the cut hold no cut")
  shown, following = cuts[:rows], cuts[rows:]
  placed = [(frame, (frame - later.first + frames, row)) for row, (_, later) in enumerate(shown)
    for frame in range(max(0, later.first - frames), min(timeline.length, later.first + frames))]
  result = cutPicture(context, timeline, name, [frame for frame, _ in placed], tileWidth, [cell for _, cell in placed],
    f"cuts{shown[0][1].first:06d}-{shown[-1][1].first:06d}-{frames}w{tileWidth}.png")
  return {**result, "cuts": [{"row": row, "frame": later.first, "from": earlier.shots, "to": later.shots}
    for row, (earlier, later) in enumerate(shown)], "cutsFollowing": len(following),
    "nextFirstFrame": following[0][1].first if following else None}


def cutContactSheet(context, name, columns, rows, first, end, tileWidth):
  """One tile per piece of the stretch that shows a shot, in cut order: the middle frame of what is seen of the shot
  there. A stretch with more of them than the sheet has tiles is shown up to the last tile, and the result says
  where the next sheet starts."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  if columns < 1 or rows < 1:
    raise ProjectError(f"a contact sheet has at least one column and one row, got {columns} by {rows}")
  requireTileCount(columns * rows, f"{columns} columns by {rows} rows")
  pieces = [piece for piece in CutRenderer(context, timeline).stretchPieces(first, end) if piece.layers]
  if not pieces:
    raise ProjectError(f"no shot shows in frames {first} to {end - 1} of the cut")
  shown, following = pieces[:columns * rows], pieces[columns * rows:]
  result = cutPicture(context, timeline, name, [(piece.first + piece.end - 1) // 2 for piece in shown], tileWidth,
    inRows(len(shown), columns), f"sheet{first:06d}-{shown[-1].end - 1:06d}-{columns}x{rows}w{tileWidth}.png")
  return {**result, "shotsFollowing": len(following), "nextFirstFrame": following[0].first if following else None}


checkerSquare = 16
outline = (255, 220, 0)
largestStrip = 12
largestCurve = 2000


def checkerboard(renderer, size, label):
  """A chain that draws grey squares, on which what is transparent shows as such."""
  across, down = (math.ceil(side / checkerSquare) for side in size)
  squares = "96+64*mod(X+Y,2)"
  return (f"color=c=black:s={across}x{down}:r={renderer.timeline.frameRate},format=gbrp,"
    f"geq=r='{squares}':g='{squares}':b='{squares}',scale={across * checkerSquare}:{down * checkerSquare}:flags=neighbor,"
    f"crop={size[0]}:{size[1]}:0:0[{label}]")


def ownPictures(context, inputs, chains, labels, proofs, folder):
  """A clip of one frame per labelled chain, in a file of the folder: frames that no render holds by themselves,
  made from proven source frames."""
  path = os.path.join(folder, "own.mov")
  # Each chain's one frame is given its place in the clip as its time, and the frames are put out in that order.
  chains = [*chains, *(f"[{label}]trim=end_frame=1,setpts={place}[{label}one]" for place, label in enumerate(labels))]
  if len(labels) > 1:
    chains.append("".join(f"[{label}one]" for label in labels) + f"interleave=nb_inputs={len(labels)}[own]")
    shown = "[own]"
  else:
    shown = f"[{labels[0]}one]"
  graph = os.path.join(folder, "own.txt")
  with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
    graphFile.write(";\n".join(chains))
  _, report = context.tools.runFFmpeg([*inputs, "-/filter_complex", graph, "-map", shown, "-an", "-frames:v",
    str(len(labels)), "-fps_mode", "passthrough", "-c:v", "png", "-y", path], reads=provenFrames)
  checkShownFrames(report, proofs)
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
  requireTileCount(len(piece.layers) + 1, f"{len(piece.layers)} layers and the result")
  size = renderSize(timeline, Profile(tileWidth, False, "draft", False))
  picture = os.path.join(reviewFolder(context.folder, "cut", name), f"layers{found:06d}w{tileWidth}.png")
  described = [{"shot": entry.shot, "track": layers.trackOf[entry.shot].name, "blend": layers.blend(entry),
    "opacityLevel": layers.levels(entry, found, found + 1)[0], "isTransformed": layers.isTransformed(entry)}
    for entry in piece.layers]
  under = [entry for track in timeline.tracks for entry in track.entries if entry.start <= found < entry.end
    and all(entry is not layer for layer in piece.layers)]
  with makingDerived(context.folder), tempfile.TemporaryDirectory() as folder:
    inputs, chains, labels, proofs = renderer.layerChains(piece, size, False)
    chains.append(checkerboard(renderer, size, "checker"))
    chains.append(f"[checker]split={len(labels)}" + "".join(f"[checker{place}]" for place in range(len(labels))))
    chains += [f"[checker{place}][{label}]overlay=format=gbrp:alpha=straight[alone{place}]"
      for place, label in enumerate(labels)]
    clip = ownPictures(context, inputs, chains, [f"alone{place}" for place in range(len(labels))], proofs, folder)
    tiles = [Tile(clip, place, size, (f"shot {layer['shot']} on {layer['track']}",
      f"{layer['blend']} {layer['opacityLevel']}/{opaque}")) for place, layer in enumerate(described)]
    (result,), _ = cutTiles(renderer, [found], tileWidth, folder)
    tiles.append(Tile(result.clip, result.index, result.size, ("result", frameLabel(timeline, found))))
    cells = inRows(len(tiles), len(tiles))
    cellWidth, cellHeight = writePicture(context.tools, tiles, cells, picture)
  return {"file": picture, "frame": found, "time": formatTime(timeline.timeOf(found)), "width": len(tiles) * cellWidth,
    "height": cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "layers": [{"column": place, **layer} for place, layer in enumerate(described)], "resultColumn": len(described),
    "hidden": [entry.shot for entry in under]}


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
  if not 2 <= count <= largestStrip:
    raise ProjectError(f"a strip that follows a shot has 2 to {largestStrip} frames, got {count}")
  renderer = CutRenderer(context, timeline)
  layers = renderer.layers
  facts = layers.shown(entry)
  frames = list(dict.fromkeys(entry.start + place * (entry.length - 1) // (count - 1) for place in range(count)))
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
    inputs, chains, proofs = ["-copyts"], [checkerboard(renderer, size, "checker"),
      f"[checker]split={len(frames)}" + "".join(f"[checker{place}]" for place in range(len(frames)))], []
    for place, (found, values) in enumerate(zip(frames, placements)):
      source, chain, proof = renderer.sourceChain(Piece(found, found + 1, (entry,)), place, entry, placed[:2], False)
      inputs += source
      proofs.append(proof)
      chains += [f"{chain}[own{place}]", f"[checker{place}][own{place}]overlay=x={placed[2]}:y={placed[3]}:format=gbrp:"
        f"alpha=straight,{outlined(timeline, values, view, zoom)}[framed{place}]"]
    clip = ownPictures(context, inputs, chains, [f"framed{place}" for place in range(len(frames))], proofs, folder)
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


def valueCurve(context, name, shot, track, value, first, end):
  """A keyframed value of a shot or a track as numbers: its keyframes, and its value on each frame of a stretch of
  the frames it counts (a shot's own frames from its first, the timeline's frames for a track)."""
  timeline = loadTimeline(context.folder, name)
  if (shot is None) == (track is None):
    raise ProjectError("give exactly one of shot and track")
  owned = timeline.located(shot)[1] if track is None else timeline.track(track)
  length = owned.length if track is None else timeline.length
  curve = owned.value(value)
  first, end = 0 if first is None else first, length if end is None else end
  if not first < end or end - first > largestCurve:
    raise ProjectError(f"a curve is read over 1 to {largestCurve} frames, got {first} to {end - 1}")
  levels = keyframes.valuesOver(curve, first, end)
  return {"value": value, "countsFrom": "the shot's first frame" if track is None else "the timeline's first frame",
    "keyframes": keyframes.described(curve) if keyframes.isKeyed(curve) else [], "firstFrame": first, "lastFrame": end - 1,
    "values": [formatTime(level) for level in levels], "decimals": [f"{float(level):.6f}" for level in levels]}


def renderFile(projectFolder, name, isPreview, stretchOfCut):
  """Where a render goes: a folder of its timeline's name, and in it a file named by what it is (the cut or a
  preview) and, for a stretch, the stretch's first and last frame. No two renders share a file: a timeline's name
  is its own folder, and the names inside are made of fixed words and numbers."""
  kind = "preview" if isPreview else "cut"
  fileName = f"{kind}.mp4" if stretchOfCut is None else f"{kind}.{stretchOfCut[0]}-{stretchOfCut[1] - 1}.mp4"
  return os.path.join(derivedFolder(projectFolder, rendersFolderName, name), fileName)


def renderCut(context, name, first, end, previewWidth):
  """Renders a stretch of the cut to a file in the project's renders folder: the final picture with every source
  checked by its whole content, or with previewWidth a small draft with shot numbers and timecode burned in.
  Everything the render needs (every source, the song, room for the burn-in) is checked before a piece is made."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  renderer = CutRenderer(context, timeline)
  isPreview = previewWidth is not None
  profile = Profile(previewWidth, True, "draft", False) if isPreview else Profile(None, False, "final", True)
  size = renderSize(timeline, profile)
  pieces = renderer.stretchPieces(first, end)
  if profile.burnIn:
    cutRender.requireBurnInFits(timeline, profile, pieces)
  output = renderFile(context.folder, name, isPreview, None if (first, end) == (0, timeline.length) else (first, end))
  with makingDerived(context.folder):
    done = renderer.cut(pieces, profile, output)
  return {"file": output, "firstFrame": first, "lastFrame": end - 1, "frames": end - first,
    "seconds": formatTime(timeline.timeOf(end - first)), "width": size[0], "height": size[1], "pieces": len(pieces),
    "piecesFromCache": len(pieces) - done["piecesRendered"], **done,
    "shots": list(dict.fromkeys(shot for piece in pieces for shot in piece.shots)),
    "framesWithoutAShot": sum(piece.frames for piece in pieces if not piece.layers)}


def pruneCache(context):
  """Removes from the render cache what no render of a whole timeline, as the timelines stand, is joined from, and
  what a stopped process left half made; refused while another call is making pictures or renders."""
  with derivedAlone(context.folder, "prune the cache"):
    halfMade = removeHalfMade(context.folder)
    return {**cutRender.pruneCache(context), "halfMadeFilesRemoved": len(halfMade)}
