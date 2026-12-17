"""Pictures of a logged source for review: one frame, or a labelled contact sheet of frames spread over a range.
Every frame ffmpeg returns is checked against the timestamp of the frame that was asked for."""
import os
import re
from fractions import Fraction

from videoEdit.exactTime import formatMilliseconds, formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, reviewFolder
from videoEdit.sourceLibrary import verifiedSource

labelBarHeight = 24
labelFontSize = 16
labelMargin = 4
maximumTiles = 100
shownFrame = re.compile(r"\[Parsed_showinfo_(\d+) @ [^\]]+\] n:\s*\d+ pts:\s*(-?\d+) ")
shownTimeBase = re.compile(r"\[Parsed_showinfo_(\d+) @ [^\]]+\] config in time_base: (\d+)/(\d+)")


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


def requireVideo(entry, name):
  if entry.measured.video is None:
    raise ProjectError(f"{name} is an audio source; it has no frames")
  return entry.measured.video


def inputArguments(path, frameTimes, index):
  seek = frameTimes.seekPoint(index)
  return ([] if seek is None else ["-ss", f"{float(seek):.6f}"]) + ["-i", path]


def frameChain(inputNumber, size, more, label):
  # setpts puts every picked frame at time zero, where xstack can line them up whatever their place in the clip.
  filters = ["trim=end_frame=1", "showinfo", "setpts=0", f"scale={size[0]}:{size[1]}", "format=rgb24", *more]
  return f"[{inputNumber}:v]{','.join(filters)}[{label}]"


def checkShownFrames(errors, frameTimes, indexes):
  """Raises unless ffmpeg's showinfo lines say that each chain passed exactly the frame it was asked for."""
  timeBases = {int(number): Fraction(int(numerator), int(denominator))
    for number, numerator, denominator in shownTimeBase.findall(errors)}
  shown = sorted((int(number), int(timestamp)) for number, timestamp in shownFrame.findall(errors))
  if len(shown) != len(indexes):
    raise MediaError(f"ffmpeg returned {len(shown)} frames where {len(indexes)} were asked for")
  for (number, timestamp), index in zip(shown, indexes):
    wanted = frameTimes.timestamps[index] * frameTimes.timeBase
    if timestamp * timeBases[number] != wanted:
      raise MediaError(f"ffmpeg returned the frame at {formatTime(timestamp * timeBases[number])} where frame {index} "
        f"at {formatTime(wanted)} was asked for")


def frameAt(frameTimes, time, frame, duration):
  if (time is None) == (frame is None):
    raise ProjectError("give exactly one of time and frame")
  if frame is None:
    if not 0 <= time < duration:
      raise ProjectError(f"the time {formatTime(time)} is outside the clip, which runs from 0 to {formatTime(duration)}")
    return frameTimes.indexAt(time)
  if not 0 <= frame < frameTimes.count:
    raise ProjectError(f"frame {frame} is outside the clip, which has frames 0 to {frameTimes.count - 1}")
  return frame


def grabSourceFrame(tools, projectFolder, name, time, frame, width):
  entry, path, frameTimes = verifiedSource(tools, projectFolder, name)
  video = requireVideo(entry, name)
  index = frameAt(frameTimes, time, frame, video.duration)
  size = fittedSize(video, width)
  suffix = "" if width is None else f"w{width}"
  picture = os.path.join(reviewFolder(projectFolder, "sources", name), f"frame{index:06d}{suffix}.png")
  _, errors = tools.runFFmpeg(["-v", "info", "-nostats", "-copyts", *inputArguments(path, frameTimes, index),
    "-filter_complex", frameChain(0, size, (), "picture"), "-map", "[picture]", "-frames:v", "1", "-y", picture])
  checkShownFrames(errors, frameTimes, [index])
  return {"file": picture, "frame": index, "time": formatTime(frameTimes.timeOf(index)), "width": size[0],
    "height": size[1]}


def frameRange(frameTimes, start, end, duration):
  """The first and last frame on screen from start up to, not including, end."""
  if not 0 <= start < end <= duration:
    raise ProjectError(f"the range {formatTime(start)} to {formatTime(end)} is not inside the clip, which runs from 0 "
      f"to {formatTime(duration)}")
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


def tileLabel(index, time):
  return f"f{index} {formatMilliseconds(time)}s"


def labelFilters(tools, size, label):
  fontFile = tools.labelFont.replace("\\", "/").replace(":", "\\:")
  return [f"pad={size[0]}:{size[1] + labelBarHeight}:0:0:black",
    f"drawtext=fontfile='{fontFile}':text='{label}':x={labelMargin}:y={size[1]}+({labelBarHeight}-{labelFontSize})/2:"
    f"fontsize={labelFontSize}:fontcolor=white"]


def sourceContactSheet(tools, projectFolder, name, columns, rows, start, end, tileWidth):
  if columns < 1 or rows < 1 or columns * rows > maximumTiles:
    raise ProjectError(f"a contact sheet has 1 to {maximumTiles} tiles, got {columns} columns by {rows} rows")
  entry, path, frameTimes = verifiedSource(tools, projectFolder, name)
  video = requireVideo(entry, name)
  first, last = frameRange(frameTimes, Fraction(0) if start is None else start, video.duration if end is None else end,
    video.duration)
  indexes = spreadFrames(first, last, columns * rows)
  size = fittedSize(video, tileWidth)
  cellHeight = size[1] + labelBarHeight
  tiles = [{"row": tile // columns, "column": tile % columns, "frame": index,
    "time": formatTime(frameTimes.timeOf(index))} for tile, index in enumerate(indexes)]
  arguments = ["-v", "info", "-nostats", "-copyts"]
  chains = []
  for tile, index in enumerate(indexes):
    arguments += inputArguments(path, frameTimes, index)
    chains.append(frameChain(tile, size, labelFilters(tools, size, tileLabel(index, frameTimes.timeOf(index))),
      f"tile{tile}" if len(indexes) > 1 else "sheet"))
  if len(indexes) > 1:
    layout = "|".join(f"{tile['column'] * size[0]}_{tile['row'] * cellHeight}" for tile in tiles)
    chains.append("".join(f"[tile{tile}]" for tile in range(len(indexes)))
      + f"xstack=inputs={len(indexes)}:layout={layout}:fill=black[sheet]")
  picture = os.path.join(reviewFolder(projectFolder, "sources", name),
    f"sheet{first:06d}-{last:06d}-{columns}x{rows}w{tileWidth}.png")
  _, errors = tools.runFFmpeg([*arguments, "-filter_complex", ";".join(chains), "-map", "[sheet]", "-frames:v", "1",
    "-y", picture])
  checkShownFrames(errors, frameTimes, indexes)
  usedColumns = min(columns, len(indexes))
  usedRows = -(-len(indexes) // columns)
  return {"file": picture, "width": usedColumns * size[0], "height": usedRows * cellHeight, "tileWidth": size[0],
    "tileHeight": cellHeight, "tiles": tiles}
