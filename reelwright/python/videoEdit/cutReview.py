"""Looking at the cut: renders of it, and pictures taken from those renders. A picture's frames come out of the
same rendered pieces a preview is joined from, joined the same way, so what a picture shows is what the render
shows."""
import bisect
import os
import tempfile

from videoEdit import sourceColour
from videoEdit.cutRender import CutRenderer, Profile, draftEncoding, finalEncoding, renderSize
from videoEdit.exactTime import formatMilliseconds, formatTime
from videoEdit.projectFiles import ProjectError, derivedFolder, reviewFolder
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
  first, end = 0 if first is None else first, timeline.length if end is None else end
  if not 0 <= first < end <= timeline.length:
    raise ProjectError(f"frames {first} to {end - 1} are not a stretch of the cut, which has frames 0 to "
      f"{timeline.length - 1}")
  return first, end


def shotLabel(shot):
  return "no shot" if shot is None else f"shot {shot}"


def frameLabel(timeline, frame):
  return f"f{frame} {formatMilliseconds(timeline.timeOf(frame))}s"


def cutTiles(renderer, frames, tileWidth, folder):
  """(tiles showing frames of the cut, the shot each shows or None). The pieces that hold the frames are rendered
  or taken from the cache and joined into one file in folder, and the tiles are frames of that file."""
  timeline = renderer.timeline
  profile = Profile(tileWidth, False, draftEncoding if tileWidth is not None else finalEncoding)
  size = renderSize(timeline, profile)
  pieces = renderer.stretchPieces(0, timeline.length)
  firsts = [piece.first for piece in pieces]
  holding = [pieces[bisect.bisect_right(firsts, frame) - 1] for frame in frames]
  rendered, _ = renderer.rendered(sorted(set(holding), key=lambda piece: piece.first), profile)
  joined = os.path.join(folder, "pieces.mp4")
  clip = Clip("the cut", joined, renderer.joined(rendered, joined, False), None, 0, sourceColour.outputColour(*size))
  place, framesBefore = {}, 0
  for piece, _ in rendered:
    place[piece] = framesBefore - piece.first
    framesBefore += piece.frames
  shots = [piece.entry.shot if piece.entry else None for piece in holding]
  return [Tile(clip, frame + place[piece], size, (shotLabel(shot), frameLabel(timeline, frame)))
    for frame, piece, shot in zip(frames, holding, shots)], shots


def cutPicture(context, timeline, name, frames, tileWidth, cells, fileName):
  """Writes frames of the cut as one labelled picture, each tile in its (column, row) cell."""
  requireTileCount(len(frames), f"{len(frames)} frames")
  picture = os.path.join(reviewFolder(context.folder, "cut", name), fileName)
  with tempfile.TemporaryDirectory() as folder:
    tiles, shots = cutTiles(CutRenderer(context, timeline), frames, tileWidth, folder)
    cellWidth, cellHeight = writePicture(context.tools, tiles, cells, picture)
  return {"file": picture, "width": (max(column for column, _ in cells) + 1) * cellWidth,
    "height": (max(row for _, row in cells) + 1) * cellHeight, "tileWidth": cellWidth, "tileHeight": cellHeight,
    "tiles": [{"row": row, "column": column, "frame": frame, "time": formatTime(timeline.timeOf(frame)), "shot": shot}
      for (column, row), frame, shot in zip(cells, frames, shots)]}


def grabCutFrame(context, name, time, frame, width):
  timeline = loadTimeline(context.folder, name)
  found = cutFrame(timeline, time, frame)
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"frame{found:06d}{'' if width is None else f'w{width}'}.png")
  with tempfile.TemporaryDirectory() as folder:
    (tile,), (shot,) = cutTiles(CutRenderer(context, timeline), [found], width, folder)
    writePicture(context.tools, [Tile(tile.clip, tile.index, tile.size, ())], [(0, 0)], picture)
  return {"file": picture, "frame": found, "time": formatTime(timeline.timeOf(found)), "shot": shot,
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
  cuts = [(earlier, later) for earlier, later in zip(pieces, pieces[1:]) if first <= later.first < end]
  if not cuts:
    raise ProjectError(f"frames {first} to {end - 1} of the cut hold no cut")
  shown, following = cuts[:rows], cuts[rows:]
  placed = [(frame, (frame - later.first + frames, row)) for row, (_, later) in enumerate(shown)
    for frame in range(max(0, later.first - frames), min(timeline.length, later.first + frames))]
  result = cutPicture(context, timeline, name, [frame for frame, _ in placed], tileWidth, [cell for _, cell in placed],
    f"cuts{shown[0][1].first:06d}-{shown[-1][1].first:06d}-{frames}w{tileWidth}.png")
  shotOf = lambda piece: piece.entry.shot if piece.entry else None
  return {**result, "cuts": [{"row": row, "frame": later.first, "from": shotOf(earlier), "to": shotOf(later)}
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
  pieces = [piece for piece in CutRenderer(context, timeline).stretchPieces(first, end) if piece.entry is not None]
  if not pieces:
    raise ProjectError(f"no shot shows in frames {first} to {end - 1} of the cut")
  shown, following = pieces[:columns * rows], pieces[columns * rows:]
  result = cutPicture(context, timeline, name, [(piece.first + piece.end - 1) // 2 for piece in shown], tileWidth,
    inRows(len(shown), columns), f"sheet{first:06d}-{shown[-1].end - 1:06d}-{columns}x{rows}w{tileWidth}.png")
  return {**result, "shotsFollowing": len(following), "nextFirstFrame": following[0].first if following else None}


def renderCut(context, name, first, end, previewWidth):
  """Renders a stretch of the cut to a file in the project's renders folder: the final picture with every source
  checked by its whole content, or with previewWidth a small draft with shot numbers and timecode burned in."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  renderer = CutRenderer(context, timeline)
  isPreview = previewWidth is not None
  profile = Profile(previewWidth, True, draftEncoding) if isPreview else Profile(None, False, finalEncoding)
  rendered, madeNow = renderer.rendered(renderer.stretchPieces(first, end), profile, fullHash=not isPreview)
  whole = (first, end) == (0, timeline.length)
  fileName = name + (".preview" if isPreview else "") + ("" if whole else f".{first}-{end - 1}") + ".mp4"
  output = os.path.join(derivedFolder(context.folder, "renders"), fileName)
  renderer.joined(rendered, output, True)
  size = renderSize(timeline, profile)
  return {"file": output, "firstFrame": first, "lastFrame": end - 1, "frames": end - first,
    "seconds": formatTime(timeline.timeOf(end - first)), "width": size[0], "height": size[1], "pieces": len(rendered),
    "piecesRendered": madeNow, "piecesFromCache": len(rendered) - madeNow, "hasSound": context.song() is not None,
    "shots": list(dict.fromkeys(piece.entry.shot for piece, _ in rendered if piece.entry is not None)),
    "framesWithoutAShot": sum(piece.frames for piece, _ in rendered if piece.entry is None)}
