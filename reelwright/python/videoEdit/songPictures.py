"""The song as a picture for review: its waveform over a stretch of time with the song map drawn on it. Each row
has a lane of section names over time labels, the waveform, and a lane of beat and bar ticks; section boundaries
cross all three. Under the last row of a song with a beat map a line says whose beats the ticks are. The sound drawn in each row is checked to be the samples of the stretch asked for."""
import os
import re
import tempfile
from fractions import Fraction

from videoEdit.exactTime import formatTime, timeInName
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder, unfinished
from videoEdit.songMap import verifiedSong

labelLaneHeight = 36
waveformHeight = 96
markerLaneHeight = 20
standingLaneHeight = 20
beatTickHeight = 8
labelFontSize = 14
waveformColour = "0x40c0ff"
beatColour = "0x808080"
barColour = "0xffffff"
sectionColour = "0xffd000"
standingColour = "0xc0c0c0"
labelSpacing = 90
tickSteps = [Fraction(1, 2), Fraction(1), Fraction(2), Fraction(5), Fraction(10), Fraction(15), Fraction(30),
  Fraction(60)]
shownSamples = re.compile(
  r"\[Parsed_ashowinfo_([0-9]+) @ [^\]]+\] \[info\] n:[0-9]+ pts:(-?[0-9]+) .* nb_samples:([0-9]+) ")


def columnOf(time, rowStart, rowEnd, width):
  return int((time - rowStart) * width / (rowEnd - rowStart))


def tickStep(span, width):
  """The smallest step of time labels that keeps them a readable distance apart."""
  for step in tickSteps:
    if step * width / span >= labelSpacing:
      return step
  return tickSteps[-1]


def rowMarkers(song, rowStart, rowEnd, width):
  """What the map holds inside a row: (kind, time, column), kinds being beat, bar and section."""
  inside = lambda time: rowStart <= time < rowEnd
  markers = []
  if song.beatMap is not None:
    downbeats = set(song.beatMap.downbeats)
    markers += [("bar" if beat in downbeats else "beat", beat) for beat in song.beatMap.beats if inside(beat)]
  markers += [("section", section.start) for section in song.sections if inside(section.start)]
  return [(kind, time, columnOf(time, rowStart, rowEnd, width)) for kind, time in markers]


def standingLine(beatMap, time):
  """Whose beats a strip's ticks are, written under its rows: the tempo and bar length at its start, the map's
  note and whether it is confirmed."""
  bars = [stretch.beatsPerBar for stretch in beatMap.bars if stretch.start <= time] or [
    stretch.beatsPerBar for stretch in beatMap.bars[:1]]
  return (f"{formatTime(beatMap.tempoAt(time))} beats a minute, " + (f"bars of {bars[-1]}" if bars else "no bars")
    + (f": {beatMap.note}" if beatMap.note else "") + ("; confirmed" if beatMap.confirmed else "; not confirmed"))


def rowChain(tools, song, number, rowStart, rowEnd, width, sampleRate, textFolder):
  fontFile = tools.labelFont.replace("\\", "/").replace(":", "\\:")
  height = labelLaneHeight + waveformHeight + markerLaneHeight
  firstSample, lastSample = int(rowStart * sampleRate), int(rowEnd * sampleRate)
  filters = [f"atrim=start_sample={firstSample}:end_sample={lastSample}", "ashowinfo",
    f"showwavespic=s={width}x{waveformHeight}:split_channels=0:colors={waveformColour}:filter=peak", "format=rgb24",
    f"pad={width}:{height}:0:{labelLaneHeight}:black"]
  markers = rowMarkers(song, rowStart, rowEnd, width)
  for kind, _, column in markers:
    if kind == "beat":
      filters.append(f"drawbox=x={column}:y={height - beatTickHeight}:w=1:h={beatTickHeight}:color={beatColour}:t=fill")
    elif kind == "bar":
      filters.append(f"drawbox=x={column}:y={height - markerLaneHeight}:w=1:h={markerLaneHeight}:color={barColour}:t=fill")
  step = tickStep(rowEnd - rowStart, width)
  tick = -(-rowStart // step) * step
  while tick < rowEnd:
    filters.append(f"drawtext=fontfile='{fontFile}':text='{formatTime(tick)}s':"
      f"x={columnOf(tick, rowStart, rowEnd, width) + 2}:y={labelLaneHeight - labelFontSize - 3}:"
      f"fontsize={labelFontSize}:fontcolor=0x909090")
    tick += step
  for section in song.sections:
    if rowStart <= section.start < rowEnd:
      column = columnOf(section.start, rowStart, rowEnd, width)
      # A section's name is the owner's text, so it reaches drawtext through a file, where nothing in it is syntax.
      textFile = os.path.join(textFolder, f"row{number}section{column}.txt")
      with open(textFile, "w", encoding="utf-8") as text:
        text.write(section.name)
      filters.append(f"drawbox=x={column}:y=0:w=1:h={height}:color={sectionColour}:t=fill")
      filters.append(f"drawtext=fontfile='{fontFile}':textfile='{textFile.replace(chr(92), '/').replace(':', chr(92) + ':')}'"
        f":expansion=none:x={column + 3}:y=2:fontsize={labelFontSize}:fontcolor={sectionColour}")
  return f"[row{number}in]{','.join(filters)}[row{number}]", markers, (firstSample, lastSample)


def checkShownSamples(report, sampleRanges):
  """Raises unless ffmpeg's ashowinfo lines say that each row drew exactly the samples of its stretch."""
  drawn = {}
  for number, timestamp, count in shownSamples.findall(report):
    first, total = drawn.get(int(number), (int(timestamp), 0))
    drawn[int(number)] = (first, total + int(count))
  measured = [drawn[number] for number in sorted(drawn)]
  wanted = [(first, last - first) for first, last in sampleRanges]
  if measured != wanted:
    raise MediaError(f"ffmpeg drew the samples {measured} (first sample, count) where {wanted} were asked for")


def songStrip(tools, roots, projectFolder, start, end, width, rows):
  song, path = verifiedSong(tools, roots, projectFolder)
  stripStart, stripEnd = Fraction(0) if start is None else start, song.duration if end is None else end
  if not 0 <= stripStart < stripEnd <= song.duration:
    raise ProjectError(f"the stretch {formatTime(stripStart)} to {formatTime(stripEnd)} is not inside the song, which "
      f"runs from 0 to {formatTime(song.duration)}")
  if not 200 <= width <= 8192 or not 1 <= rows <= 40:
    raise ProjectError(f"a song strip is 200 to 8192 pixels wide and has 1 to 40 rows, got {width} and {rows}")
  sampleRate = song.measured.audio.sampleRate
  edges = [stripStart + (stripEnd - stripStart) * row / rows for row in range(rows + 1)]
  picture = os.path.join(reviewFolder(projectFolder, "song"),
    f"strip-{timeInName(stripStart)}-{timeInName(stripEnd)}-{rows}rowsw{width}.png")
  with tempfile.TemporaryDirectory() as textFolder:
    chains, described, sampleRanges = [], [], []
    for number, (rowStart, rowEnd) in enumerate(zip(edges, edges[1:])):
      chain, markers, samples = rowChain(tools, song, number, rowStart, rowEnd, width, sampleRate, textFolder)
      chains.append(chain)
      sampleRanges.append(samples)
      described.append({"row": number, "start": formatTime(rowStart), "end": formatTime(rowEnd),
        "markers": [{"kind": kind, "time": formatTime(time), "x": column} for kind, time, column in markers]})
    # Samples are numbered from the first one decoded, which is the song's time 0 whatever its start in the file.
    split = f"[0:{song.measured.audio.stream}]asetpts=N/SR/TB," + (f"asplit={rows}" if rows > 1 else "anull") + "".join(
      f"[row{number}in]" for number in range(rows))
    stack = "".join(f"[row{number}]" for number in range(rows)) + (f"vstack=inputs={rows}" if rows > 1 else "null")
    if song.beatMap is not None:
      textFile = os.path.join(textFolder, "standing.txt")
      with open(textFile, "w", encoding="utf-8") as text:
        text.write(standingLine(song.beatMap, stripStart))
      stack += (f",pad=iw:ih+{standingLaneHeight}:0:0:black,drawtext=fontfile='{tools.labelFont.replace(chr(92), '/').replace(':', chr(92) + ':')}'"
        f":textfile='{textFile.replace(chr(92), '/').replace(':', chr(92) + ':')}':expansion=none:x=4"
        f":y=h-{standingLaneHeight - 3}:fontsize={labelFontSize}:fontcolor={standingColour}")
    stack += "[picture]"
    # A strip with many beats has a graph longer than the 32,767 characters Windows allows a command line, so
    # ffmpeg reads it from a file.
    graph = os.path.join(textFolder, "graph.txt")
    with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
      graphFile.write(";\n".join([split, *chains, stack]))
    with makingDerived(projectFolder), unfinished(picture) as partial:
      _, report = tools.runFFmpeg(["-i", path, "-/filter_complex", graph, "-map", "[picture]", "-frames:v", "1", "-y",
        partial])
      checkShownSamples(report, sampleRanges)
  rowHeight = labelLaneHeight + waveformHeight + markerLaneHeight
  return {"file": picture, "beatMap": None if song.beatMap is None else song.beatMap.standing, "width": width,
    "height": rows * rowHeight + (0 if song.beatMap is None else standingLaneHeight),
    "rowHeight": rowHeight,
    "lanes": {"labels": [0, labelLaneHeight], "waveform": [labelLaneHeight, labelLaneHeight + waveformHeight],
      "ticks": [labelLaneHeight + waveformHeight, rowHeight]}, "rows": described}
