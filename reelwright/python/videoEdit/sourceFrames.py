"""Pictures of logged sources for review: one frame, a contact sheet of frames spread over a range, a strip of
consecutive frames, and the same moment of several clips side by side. Each clip is decoded in one pass, and every
frame ffmpeg returns is checked against the timestamp of the frame that was asked for and, for a logged clip,
against the checksum the frame had when the clip was logged. A source that holds transparent pixels is shown over
a grey checkerboard, as a layer of the cut is, and the result says so."""
import dataclasses
import hashlib
import math
import os
import re
import tempfile
from fractions import Fraction

import numpy

from videoEdit import sourceColour
from videoEdit.exactTime import formatMilliseconds, formatTime, timeInName
from videoEdit.mediaTools import MediaError, decoderComplaints, ownRender, pictureInput, provenFrames
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder, unfinished
from videoEdit.sourceLibrary import verifiedSource
from videoEdit import sourceProbe
from videoEdit.sourceProbe import shownFrames

labelLineHeight = 24
labelFontSize = 16
labelMargin = 4
maximumTiles = 100
checkerSquare = 16
checkerLevels = (96, 160)
gridSpacing = 32
gridFontSize = 12
gridColour = "0xFFDC00"
dimmedLevel = 90
shownTimeBase = re.compile(r"\[Parsed_showinfo_([0-9]+) @ [^\]]+\] \[info\] config in time_base: ([0-9]+)/([0-9]+)")


@dataclasses.dataclass(frozen=True, eq=False)
class Clip:
  """A video stream pictures are taken from: a logged source with its measured video, or a file this server
  rendered, which has none. colour is the (matrix, range) its pixels are in."""
  name: str
  path: str
  frameTimes: object
  video: object
  stream: int
  colour: tuple


@dataclasses.dataclass(frozen=True)
class Tile:
  """A frame of a clip at a size, with the lines of text under it; grid is None or (step, (width, height)): lines
  every step units across a picture that is width by height of those units, each labelled with its coordinate;
  boxes are rectangles drawn on the picture, each (left, top, width, height, colour) in the tile's own pixels;
  part is None or the (left, top, width, height) of the picture, in its own pixels, that alone is shown; kept is
  None or the (left, top, width, height) of the picture, in its own pixels, outside which it is shown dimmed (to
  dimmedLevel of 255) and around which a line is drawn: what a window on the picture keeps."""
  clip: Clip
  index: int
  size: tuple
  labels: tuple
  grid: tuple | None = None
  boxes: tuple = ()
  part: tuple | None = None
  kept: tuple | None = None

  @property
  def shown(self):
    return self.size if self.part is None else self.part[2:]

  @property
  def overCheckerboard(self):
    """Whether the tile's picture is laid over a checkerboard: its source holds transparent pixels."""
    return self.clip.video is not None and not self.clip.video.opaque


def checkerboard(size, frameRate, label):
  """A chain that draws grey squares, on which what is transparent shows as such."""
  across, down = (math.ceil(side / checkerSquare) for side in size)
  squares = f"{checkerLevels[0]}+{checkerLevels[1] - checkerLevels[0]}*mod(X+Y,2)"
  return (f"color=c=black:s={across}x{down}:r={frameRate},format=gbrp,"
    f"geq=r='{squares}':g='{squares}':b='{squares}',scale={across * checkerSquare}:{down * checkerSquare}:flags=neighbor,"
    f"crop={size[0]}:{size[1]}:0:0[{label}]")


def displaySize(video):
  width, height = round(video.width * video.sampleAspectRatio), video.height
  return (height, width) if video.rotation in (90, 270) else (width, height)


def fittedSize(video, width):
  displayWidth, displayHeight = displaySize(video)
  if width is None:
    return displayWidth, displayHeight
  if not 16 <= width <= 8192:
    raise ProjectError(f"a picture's width is 16 to 8192 pixels, got {width}")
  return width, max(1, round(Fraction(displayHeight * width, displayWidth)))


def clipOf(tools, roots, projectFolder, name):
  entry, path, frameTimes = verifiedSource(tools, roots, projectFolder, name)
  if entry.measured.video is None:
    raise ProjectError(f"{name} is an audio source; it has no frames")
  video = entry.measured.video
  return Clip(name, path, frameTimes, video, video.stream, sourceColour.colourOf(tools, video))


def frameLabel(index, time):
  return f"f{index} {formatMilliseconds(time)}s"


def labelFilters(tools, size, labels):
  """Filters that put a picture of the given size on a cell with one line of text per label under it."""
  fontFile = tools.labelFont.replace("\\", "/").replace(":", "\\:")
  filters = []
  for line, label in enumerate(labels):
    # Drawn as it is: a colon would end the option, an apostrophe the quoting, and a percent sign start an expansion.
    written = label.replace("\\", "\\\\").replace("'", "\u2019").replace(":", "\\:")
    filters.append(f"drawtext=fontfile='{fontFile}':expansion=none:text='{written}':x={labelMargin}:"
      f"y={size[1] + line * labelLineHeight}+({labelLineHeight}-{labelFontSize})/2:fontsize={labelFontSize}:"
      "fontcolor=white")
  return filters


def requireGrid(step, units, size):
  """A grid for a picture of a size that shows width by height units: (step, units), or None for no step. A step
  whose lines would lie nearer than gridSpacing pixels of the picture is refused: their labels would run together."""
  if step is None:
    return None
  smallest = max(1, math.ceil(Fraction(gridSpacing * units[0], size[0])))
  if not smallest <= step <= max(units):
    raise ProjectError(f"a grid's step is {smallest} to {max(units)} here: its lines lie at least {gridSpacing} "
      f"pixels of the picture apart, and the picture shows {units[0]} by {units[1]} at {size[0]} by {size[1]}; got "
      f"{step}")
  return step, tuple(units)


def gridFilters(tools, size, grid, corner=(0, 0)):
  """Filters that draw a grid over a picture of a size: a line at every multiple of the step, across and down, each
  labelled with its coordinate, in the units the picture shows (pixels of a timeline's frame, or of a source's
  picture), which need not be the picture's own pixels. Unit c lies on the picture's pixel floor(c * size / units).
  The labels stand along the top and the left of the part of the picture whose corner is given."""
  if grid is None:
    return []
  step, units = grid
  fontFile = tools.labelFont.replace("\\", "/").replace(":", "\\:")
  filters = []
  for axis in (0, 1):
    for coordinate in range(step, units[axis], step):
      place = coordinate * size[axis] // units[axis]
      line = f"x={place}:y=0:w=1:h={size[1]}" if axis == 0 else f"x=0:y={place}:w={size[0]}:h=1"
      at = f"x={place + 2}:y={corner[1] + 1}" if axis == 0 else f"x={corner[0] + 1}:y={place + 2}"
      filters += [f"drawbox={line}:color={gridColour}@0.7:t=fill",
        f"drawtext=fontfile='{fontFile}':text='{coordinate}':{at}:fontsize={gridFontSize}:fontcolor={gridColour}:"
        "box=1:boxcolor=black@0.6:boxborderw=1"]
  return filters


def keptFilters(size, kept):
  """Filters that dim a picture of a size outside a rectangle of it and draw the rectangle's line."""
  if kept is None:
    return []
  left, top, width, height = kept
  bands = [(0, 0, size[0], top), (0, top + height, size[0], size[1] - top - height), (0, top, left, height),
    (left + width, top, size[0] - left - width, height)]
  shade = f"black@{1 - dimmedLevel / 255:.6f}"
  return [*(f"drawbox=x={x}:y={y}:w={across}:h={down}:color={shade}:t=fill" for x, y, across, down in bands
    if across > 0 and down > 0), f"drawbox=x={left}:y={top}:w={width}:h={height}:color={gridColour}:t=1"]


def requireAsLogged(frameTimes, index, checksum, what, report):
  """Stops unless a frame decoded now has the pixels it had when its clip was logged."""
  if checksum != frameTimes.checksums[index]:
    raise MediaError(f"{what} decodes to another picture than when the clip was logged (its pixels' checksum is "
      f"{checksum:08X}, and {frameTimes.checksums[index]:08X} was measured then), so it is not shown"
      + decoderComplaints(report))


def checkShownFrames(report, tiles):
  """Raises unless ffmpeg's showinfo lines say that each tile's chain passed exactly the frame it was asked for:
  the frame with that timestamp and, for a clip with logged checksums, with the pixels it was logged with."""
  timeBases = {int(number): Fraction(int(numerator), int(denominator))
    for number, numerator, denominator in shownTimeBase.findall(report)}
  shown = sorted((number, timestamp, checksum) for number, _, timestamp, checksum in shownFrames(report))
  if len(shown) != len(tiles):
    raise MediaError(f"ffmpeg returned {len(shown)} frames where {len(tiles)} were asked for"
      + decoderComplaints(report))
  for (number, timestamp, checksum), tile in zip(shown, tiles):
    frameTimes = tile.clip.frameTimes
    wanted = frameTimes.timestamps[tile.index] * frameTimes.timeBase
    if timestamp * timeBases[number] != wanted:
      raise MediaError(f"ffmpeg returned the frame of {tile.clip.name} at {formatTime(timestamp * timeBases[number])} "
        f"where frame {tile.index} at {formatTime(wanted)} was asked for")
    if frameTimes.checksums is not None:
      requireAsLogged(frameTimes, tile.index, checksum, f"frame {tile.index} of {tile.clip.name}", report)


def summed(terms):
  """An expression adding the terms up, bracketed into halves: ffmpeg reads a sum written in a row one level deeper
  for each term, and refuses an expression about a hundred levels deep."""
  if len(terms) <= 8:
    return "+".join(terms)
  return f"({summed(terms[:len(terms) // 2])})+({summed(terms[len(terms) // 2:])})"


def inRows(count, columns):
  """The (column, row) cells of tiles that read left to right, then down."""
  return [(number % columns, number // columns) for number in range(count)]


def writePicture(tools, tiles, cells, picture):
  """Writes the tiles as one picture, each in its (column, row) cell, every cell as large as the largest tile
  needs, and returns (cell width, cell height)."""
  cellWidth = max(tile.shown[0] for tile in tiles)
  cellHeight = max(tile.shown[1] + len(tile.labels) * labelLineHeight for tile in tiles)
  writeCells(tools, tiles, cells, picture, [cellWidth] * (max(column for column, _ in cells) + 1),
    [cellHeight] * (max(row for _, row in cells) + 1))
  return cellWidth, cellHeight


def writeSnug(tools, tiles, cells, picture):
  """Writes the tiles as one picture, each in its (column, row) cell, every column as wide as its widest tile and
  every row as high as its highest, and returns (the columns' widths, the rows' heights)."""
  widths = [max(tile.shown[0] for tile, (column, _) in zip(tiles, cells) if column == place)
    for place in range(max(column for column, _ in cells) + 1)]
  heights = [max(tile.shown[1] + len(tile.labels) * labelLineHeight for tile, (_, row) in zip(tiles, cells) if row == place)
    for place in range(max(row for _, row in cells) + 1)]
  writeCells(tools, tiles, cells, picture, widths, heights)
  return widths, heights


def writeCells(tools, tiles, cells, picture, widths, heights):
  """Writes the tiles as one picture, each in its (column, row) cell of columns and rows of the given sizes. Each
  clip is one input decoded once from its earliest tile on; select hands each wanted frame, found by its timestamp,
  to the chain of each tile that shows it. The picture appears under its name only once its frames are proven."""
  clips = list(dict.fromkeys(tile.clip for tile in tiles))
  arguments = ["-copyts"]
  chains = []
  for inputNumber, clip in enumerate(clips):
    # The tiles that show each wanted frame of the clip: a frame may stand in several tiles of one picture.
    wanted = {}
    for number, tile in enumerate(tiles):
      if tile.clip is clip:
        wanted.setdefault(tile.index, []).append(number)
    arguments += pictureInput(clip.path, clip.frameTimes.seekPoint(min(wanted)))
    choice = summed([f"{place + 1}*eq(pts,{clip.frameTimes.timestamps[index]})" for place, index in enumerate(wanted)])
    picked = {index: f"[frame{numbers[0]}]" if len(numbers) == 1 else f"[clip{inputNumber}frame{index}]"
      for index, numbers in wanted.items()}
    chains.append(f"[{inputNumber}:{clip.stream}]select=n={len(wanted)}:e='{choice}'" + "".join(picked.values()))
    chains += [f"{picked[index]}split={len(numbers)}" + "".join(f"[frame{number}]" for number in numbers)
      for index, numbers in wanted.items() if len(numbers) > 1]
  for number, (tile, (column, row)) in enumerate(zip(tiles, cells)):
    # setpts puts every picked frame at time zero, where xstack can line them up whatever their place in the clip.
    # A logged source's picture is turned as it was logged once it holds R'G'B'.
    stored, turn = (tile.size, []) if tile.clip.video is None else sourceProbe.upright(tile.clip.video, tile.size)
    scaled = ["showinfo", "setpts=0", sourceColour.stated(tile.clip.colour), f"scale={stored[0]}:{stored[1]}"]
    if tile.overCheckerboard:
      chains += [checkerboard(tile.size, 1, f"checker{number}"),
        f"[frame{number}]{','.join([*scaled, 'format=gbrap', *turn])}[clear{number}]"]
      upright = f"[checker{number}][clear{number}]overlay=format=gbrp:alpha=straight:shortest=1,format=rgb24"
    else:
      upright = f"[frame{number}]" + ",".join([*scaled, "format=rgb24", *turn])
    drawn = [f"drawbox=x={left}:y={top}:w={width}:h={height}:color={colour}:t=2"
      for left, top, width, height, colour in tile.boxes]
    cut = [] if tile.part is None else ["crop={2}:{3}:{0}:{1}".format(*tile.part)]
    filters = [upright, *gridFilters(tools, tile.size, tile.grid, (0, 0) if tile.part is None else tile.part[:2]),
      *keptFilters(tile.size, tile.kept), *drawn, *cut, f"pad={widths[column]}:{heights[row]}:0:0:black",
      *labelFilters(tools, tile.shown, tile.labels)]
    chains.append(f"{','.join(filters)}[{'tile' + str(number) if len(tiles) > 1 else 'picture'}]")
  if len(tiles) > 1:
    layout = "|".join(f"{sum(widths[:column])}_{sum(heights[:row])}" for column, row in cells)
    chains.append("".join(f"[tile{number}]" for number in range(len(tiles)))
      + f"xstack=inputs={len(tiles)}:layout={layout}:fill=black[picture]")
  with tempfile.TemporaryDirectory() as graphFolder, unfinished(picture) as partial:
    # The graph of a sheet of many tiles is longer than the 32,767 characters Windows allows a command line, so
    # ffmpeg reads it from a file.
    graph = os.path.join(graphFolder, "graph.txt")
    with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
      graphFile.write(";\n".join(chains))
    # What a decoder says on the way to frames that are each proven by their logged checksum is no failure; the
    # frames of a file this server rendered have none, and there every error line is one.
    logged = all(clip.frameTimes.checksums is not None for clip in clips)
    _, report = tools.runFFmpeg([*arguments, "-/filter_complex", graph, "-map", "[picture]", "-frames:v", "1", "-y",
      partial], reads=provenFrames if logged else ownRender)
    checkShownFrames(report, tiles)


def overCheckerboard(tiles):
  """The sources among the tiles that are shown over a checkerboard: those that hold transparent pixels."""
  return sorted({tile.clip.name for tile in tiles if tile.overCheckerboard})


def writeSheet(tools, tiles, columns, picture):
  """Writes tiles reading left to right, then down, and returns what the picture holds."""
  cells = inRows(len(tiles), columns)
  cellWidth, cellHeight = writePicture(tools, tiles, cells, picture)
  return {"file": picture, "width": min(columns, len(tiles)) * cellWidth, "height": (cells[-1][1] + 1) * cellHeight,
    "tileWidth": cellWidth, "tileHeight": cellHeight, "overCheckerboard": overCheckerboard(tiles),
    "tiles": [{"row": row, "column": column, "source": tile.clip.name, "frame": tile.index,
    "time": formatTime(tile.clip.frameTimes.timeOf(tile.index))} for (column, row), tile in zip(cells, tiles)]}


def frameAt(clip, time, frame):
  if (time is None) == (frame is None):
    raise ProjectError("give exactly one of time and frame")
  if frame is None:
    duration = clip.video.duration
    if not 0 <= time < duration:
      raise ProjectError(f"the time {formatTime(time)} is outside {clip.name}, which runs from 0 to "
        f"{formatTime(duration)}")
    return clip.frameTimes.indexAt(time)
  if not 0 <= frame < clip.frameTimes.count:
    raise ProjectError(f"frame {frame} is outside {clip.name}, which has frames 0 to {clip.frameTimes.count - 1}")
  return frame


def labelledTile(clip, index, tileWidth, withName):
  label = frameLabel(index, clip.frameTimes.timeOf(index))
  return Tile(clip, index, fittedSize(clip.video, tileWidth), (clip.name, label) if withName else (label,))


def grabSourceFrame(tools, roots, projectFolder, name, time, frame, width, grid=None):
  clip = clipOf(tools, roots, projectFolder, name)
  index = frameAt(clip, time, frame)
  size = fittedSize(clip.video, width)
  suffix = ("" if width is None else f"w{width}") + ("" if grid is None else f"grid{grid}")
  picture = os.path.join(reviewFolder(projectFolder, "sources", name), f"frame{index:06d}{suffix}.png")
  tile = Tile(clip, index, size, (), requireGrid(grid, displaySize(clip.video), size))
  with makingDerived(projectFolder):
    writePicture(tools, [tile], [(0, 0)], picture)
  return {"file": picture, "frame": index, "time": formatTime(clip.frameTimes.timeOf(index)), "width": size[0],
    "height": size[1], "overCheckerboard": overCheckerboard([tile]),
    **({} if grid is None else {"grid": {"step": grid, "of": list(displaySize(clip.video)), "unit": "pixels of the source's picture"}})}


def frameRange(clip, start, end):
  """The first and last frame on screen from start up to, not including, end."""
  frameTimes, duration = clip.frameTimes, clip.video.duration
  if not 0 <= start < end <= duration:
    raise ProjectError(f"the range {formatTime(start)} to {formatTime(end)} is not inside {clip.name}, which runs "
      f"from 0 to {formatTime(duration)}")
  first, last = frameTimes.indexAt(start), frameTimes.indexAt(end)
  if last == frameTimes.count or frameTimes.timeOf(last) == end:
    last -= 1
  return first, last


def spreadFrames(first, last, tileCount):
  """Every frame of the range when they fit, else the frame at the middle of each of tileCount equal parts."""
  frameCount = last - first + 1
  if frameCount <= tileCount:
    return list(range(first, last + 1))
  return [first + (2 * tile + 1) * frameCount // (2 * tileCount) for tile in range(tileCount)]


def requireTileCount(count, what):
  if not 1 <= count <= maximumTiles:
    raise ProjectError(f"a picture has 1 to {maximumTiles} tiles, got {what}")


def sourceContactSheet(tools, roots, projectFolder, name, columns, rows, start, end, tileWidth):
  if columns < 1 or rows < 1:
    raise ProjectError(f"a contact sheet has at least one column and one row, got {columns} by {rows}")
  requireTileCount(columns * rows, f"{columns} columns by {rows} rows")
  clip = clipOf(tools, roots, projectFolder, name)
  first, last = frameRange(clip, Fraction(0) if start is None else start,
    clip.video.duration if end is None else end)
  tiles = [labelledTile(clip, index, tileWidth, False) for index in spreadFrames(first, last, columns * rows)]
  picture = os.path.join(reviewFolder(projectFolder, "sources", name),
    f"sheet{first:06d}-{last:06d}-{columns}x{rows}w{tileWidth}.png")
  with makingDerived(projectFolder):
    return writeSheet(tools, tiles, columns, picture)


def sourceFrameStrip(tools, roots, projectFolder, name, time, frame, before, after, tileWidth):
  if before < 0 or after < 0:
    raise ProjectError(f"a strip shows 0 or more frames before and after, got {before} and {after}")
  requireTileCount(before + after + 1, f"{before} before and {after} after one frame")
  clip = clipOf(tools, roots, projectFolder, name)
  centre = frameAt(clip, time, frame)
  # A strip near either end of the clip shows the frames there are.
  indexes = range(max(0, centre - before), min(clip.frameTimes.count - 1, centre + after) + 1)
  tiles = [labelledTile(clip, index, tileWidth, False) for index in indexes]
  picture = os.path.join(reviewFolder(projectFolder, "sources", name),
    f"strip{indexes[0]:06d}-{indexes[-1]:06d}w{tileWidth}.png")
  with makingDerived(projectFolder):
    return writeSheet(tools, tiles, len(tiles), picture)


def compareSourceFrames(tools, roots, projectFolder, names, time, frame, columns, tileWidth):
  if len(names) < 2 or len(set(names)) != len(names):
    raise ProjectError(f"a comparison is of two or more different sources, got {names}")
  if columns < 1:
    raise ProjectError(f"a comparison has at least one column, got {columns}")
  requireTileCount(len(names), f"{len(names)} sources")
  clips = [clipOf(tools, roots, projectFolder, name) for name in names]
  tiles = [labelledTile(clip, frameAt(clip, time, frame), tileWidth, True) for clip in clips]
  moment = f"f{frame}" if time is None else f"t{timeInName(time)}"
  digest = hashlib.sha256("+".join(names).encode("ascii")).hexdigest()[:12]
  picture = os.path.join(reviewFolder(projectFolder, "compare"), f"{len(names)}clips-{digest}-{moment}w{tileWidth}.png")
  with makingDerived(projectFolder):
    return writeSheet(tools, tiles, columns, picture)


decodedRun = 32


def provenPixels(tools, clip, indexes, size=None):
  """The frames of a logged clip named by indexes, in any order, as pixels: (index, [height, width, 3] of red,
  green and blue) of each in that order, upright, at the clip's display size or the size given. They are decoded
  decodedRun frames at a time, each run one decode; every frame is proven by its timestamp and by the checksum it
  was logged with before it is converted, which is what ties anything measured on these pixels (a motion track, a
  matte) to the frames a render proves."""
  size = displaySize(clip.video) if size is None else size
  stored, turn = sourceProbe.upright(clip.video, size)
  timestamps = clip.frameTimes.timestamps
  for place in range(0, len(indexes), decodedRun):
    run = indexes[place:place + decodedRun]
    ordered = sorted(set(run))
    chosen = (f"between(pts,{timestamps[ordered[0]]},{timestamps[ordered[-1]]})"
      if ordered == list(range(ordered[0], ordered[-1] + 1)) else summed([f"eq(pts,{timestamps[index]})" for index in ordered]))
    chain = (f"[0:{clip.stream}]select='{chosen}',showinfo,"
      + ",".join([sourceColour.stated(clip.colour), f"scale={stored[0]}:{stored[1]}", "format=rgb24", *turn]) + "[read]")
    output, report = tools.runFFmpeg(["-copyts", *pictureInput(clip.path, clip.frameTimes.seekPoint(ordered[0])),
      "-filter_complex", chain, "-map", "[read]", "-an", "-frames:v", str(len(ordered)), "-fps_mode", "passthrough",
      "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], reads=provenFrames)
    shown = [(timestamp, checksum) for _, _, timestamp, checksum in shownFrames(report)]
    if shown != [(timestamps[index], clip.frameTimes.checksums[index]) for index in ordered]:
      raise MediaError(f"frames {ordered[0]} to {ordered[-1]} of {clip.name} do not decode to the frames the clip was "
        "logged with, so nothing was measured on them" + decoderComplaints(report))
    pixels = numpy.frombuffer(output, dtype=numpy.uint8).reshape(len(ordered), size[1], size[0], 3)
    for index in run:
      yield index, pixels[ordered.index(index)]
