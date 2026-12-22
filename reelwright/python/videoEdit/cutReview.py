"""Looking at the cut: renders of it, and pictures taken from those renders. A picture's frames come out of the
same rendered pieces a preview is joined from, so what a picture shows is what the render shows."""
import os

from videoEdit import sourceColour, sourceProbe
from videoEdit.cutRender import CutRenderer, Profile, draftEncoding, finalEncoding, renderSize
from videoEdit.exactTime import formatMilliseconds, formatTime
from videoEdit.projectFiles import ProjectError, derivedFolder, reviewFolder
from videoEdit.sourceFrames import Clip, Tile, maximumTiles, sheetResult, writePicture
from videoEdit.timelineModel import loadTimeline


def cutFrame(timeline, time, frame):
  """A frame of the cut named by its number or by a time of the timeline."""
  if (time is None) == (frame is None):
    raise ProjectError("give exactly one of time and frame")
  found = timeline.frameAt(time) if frame is None else frame
  if not 0 <= found < timeline.length:
    raise ProjectError(f"frame {found} is outside the cut, which has frames 0 to {timeline.length - 1}")
  return found


def stretch(timeline, first, end):
  """(first, end) of a stretch of the cut, the whole cut where neither is given."""
  if timeline.length == 0:
    raise ProjectError("the timeline holds no shots")
  first, end = 0 if first is None else first, timeline.length if end is None else end
  if not 0 <= first < end <= timeline.length:
    raise ProjectError(f"the stretch {first} to {end} is not inside the cut, which has frames 0 to {timeline.length - 1}")
  return first, end


def frameLabels(timeline, piece, frame):
  shot = "no shot" if piece.entry is None else f"shot {piece.entry.shot}"
  return (shot, f"f{frame} {formatMilliseconds(timeline.timeOf(frame))}s")


def cutTiles(renderer, frames, tileWidth):
  """Tiles showing frames of the cut, taken from the rendered pieces that hold them."""
  timeline = renderer.timeline
  profile = Profile(tileWidth, False, draftEncoding if tileWidth is not None else finalEncoding)
  size = renderSize(timeline, profile)
  everyPiece = renderer.stretchPieces(0, timeline.length)
  holding = {frame: next(piece for piece in everyPiece if piece.first <= frame < piece.end) for frame in frames}
  needed = list(dict.fromkeys(holding.values()))
  rendered, _ = renderer.rendered(needed, profile)
  clips = {piece: Clip(f"the cut's frames {piece.first} to {piece.end - 1}", pieceFile,
    sourceProbe.frameTimesOfFile(renderer.tools, pieceFile), None, 0, sourceColour.outputColour(*size))
    for piece, pieceFile in rendered}
  return [Tile(clips[holding[frame]], frame - holding[frame].first, size, frameLabels(timeline, holding[frame], frame))
    for frame in frames]


def describedTiles(timeline, tiles, frames, columns):
  return [{"row": number // columns, "column": number % columns, "frame": frame,
    "time": formatTime(timeline.timeOf(frame)), "shot": tile.labels[0]} for number, (tile, frame) in
    enumerate(zip(tiles, frames))]


def cutPicture(context, name, frames, tileWidth, columns, fileName):
  timeline = loadTimeline(context.folder, name)
  if not 1 <= len(frames) <= maximumTiles:
    raise ProjectError(f"a picture has 1 to {maximumTiles} tiles, got {len(frames)}")
  tiles = cutTiles(CutRenderer(context, timeline), frames, tileWidth)
  picture = os.path.join(reviewFolder(context.folder, "cut", name), fileName)
  result = sheetResult(picture, tiles, columns, writePicture(context.tools, tiles, columns, picture))
  return {**result, "tiles": describedTiles(timeline, tiles, frames, columns)}


def grabCutFrame(context, name, time, frame, width):
  timeline = loadTimeline(context.folder, name)
  found = cutFrame(timeline, time, frame)
  tile = cutTiles(CutRenderer(context, timeline), [found], width)[0]
  bare = Tile(tile.clip, tile.index, tile.size, ())
  picture = os.path.join(reviewFolder(context.folder, "cut", name),
    f"frame{found:06d}{'' if width is None else f'w{width}'}.png")
  writePicture(context.tools, [bare], 1, picture)
  return {"file": picture, "frame": found, "time": formatTime(timeline.timeOf(found)), "shot": tile.labels[0],
    "width": tile.size[0], "height": tile.size[1]}


def cutFrameStrip(context, name, time, frame, before, after, tileWidth):
  timeline = loadTimeline(context.folder, name)
  centre = cutFrame(timeline, time, frame)
  if before < 0 or after < 0:
    raise ProjectError(f"a strip shows 0 or more frames before and after, got {before} and {after}")
  frames = list(range(max(0, centre - before), min(timeline.length - 1, centre + after) + 1))
  return cutPicture(context, name, frames, tileWidth, len(frames), f"strip{frames[0]:06d}-{frames[-1]:06d}w{tileWidth}.png")


def cutPointStrip(context, name, shot, frames, tileWidth):
  """The cut at a shot's first frame: the frames before it and the shot's own first frames."""
  timeline = loadTimeline(context.folder, name)
  _, entry = timeline.located(shot)
  if frames < 1:
    raise ProjectError(f"a cut point strip shows at least one frame either side, got {frames}")
  shown = list(range(max(0, entry.start - frames), min(timeline.length, entry.start + frames)))
  return cutPicture(context, name, shown, tileWidth, len(shown), f"cutAtShot{shot:04d}-{frames}w{tileWidth}.png")


def cutContactSheet(context, name, columns, first, end, tileWidth):
  """One tile per shot showing in the stretch: the middle frame of what is seen of it."""
  timeline = loadTimeline(context.folder, name)
  first, end = stretch(timeline, first, end)
  if columns < 1:
    raise ProjectError(f"a contact sheet has at least one column, got {columns}")
  pieces = [piece for piece in CutRenderer(context, timeline).stretchPieces(first, end) if piece.entry is not None]
  if len(pieces) > maximumTiles:
    raise ProjectError(f"the stretch shows {len(pieces)} shots and a sheet holds {maximumTiles}; give a shorter stretch")
  frames = [(piece.first + piece.end - 1) // 2 for piece in pieces]
  return cutPicture(context, name, frames, tileWidth, columns, f"sheet{first:06d}-{end - 1:06d}-{columns}w{tileWidth}.png")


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
  output = renderer.joined(rendered, os.path.join(derivedFolder(context.folder, "renders"), fileName), True)
  return {"file": output, "firstFrame": first, "lastFrame": end - 1, "frames": end - first,
    "seconds": formatTime(timeline.timeOf(end - first)), "pieces": len(rendered), "piecesRendered": madeNow,
    "piecesFromCache": len(rendered) - madeNow, "hasSound": context.song() is not None,
    "shots": [piece.entry.shot for piece, _ in rendered if piece.entry is not None]}
