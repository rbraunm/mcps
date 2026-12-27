"""Faults a clip can carry, measured over every frame in one decode by ffmpeg's own detectors and judged here
against stated limits.

What ffmpeg measures per frame:
- blackframe: the share of pixels, in percent, whose brightness is below a level (video black is 16).
- scdet: the difference from the frame before (the mean absolute difference of the pixels' brightness, in percent
  of full scale) and a scene score (the smaller of that difference and its change since the frame before).
The same scdet on every second frame gives the difference between a frame's two neighbours, which tells a frame
that differs from both (a flash) from a picture that changes and stays."""
import os
import re
import tempfile
from decimal import Decimal
from fractions import Fraction

from videoEdit import clipCondition, sourceColour
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError, decoderComplaints, pictureInput, provenFrames
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import Analysis, FrameRun, ShotChange, Spike, changeSource, verifiedSource
from videoEdit.sourceProbe import shownFrames

surroundingFrames = 12
# Of the frames around a frame, the share whose difference the surrounding level is at or above. Footage that
# moves on every second or third frame has most of its frames near zero, so a median would call each move a spike.
surroundingShare = Fraction(9, 10)
printedFrame = re.compile(r"\Aframe:([0-9]+)\s+pts:(-?[0-9]+)\s")
printedValue = re.compile(r"\Alavfi\.([a-z_.]+)=(\S+)\Z")


def printedMetadata(path):
  """{timestamp: {key: value}} from a file written by ffmpeg's metadata filter."""
  frames = {}
  values = None
  with open(path, encoding="ascii") as printed:
    for line in printed:
      if started := printedFrame.match(line):
        values = frames.setdefault(int(started.group(2)), {})
      elif stated := printedValue.match(line.strip()):
        values[stated.group(1)] = Fraction(Decimal(stated.group(2)))
  return frames


def measuredSeries(tools, path, video, frameTimes, blackLevel):
  """Per frame, in frame order: black share, difference from the frame before, scene score, and the difference
  between the frames either side of it (None at the clip's two ends). Brightness is measured at limited range in
  the clip's own matrix, whatever the clip is stored in, so that black is 16 for every clip. Every frame measured
  is first proven, by its checksum, to be the frame the clip was logged with."""
  brightness = sourceColour.asBrightness(video, sourceColour.colourOf(tools, video))
  with tempfile.TemporaryDirectory() as folder:
    files = [os.path.join(folder, f"{name}.txt") for name in ("every", "even", "odd")]
    targets = [file.replace("\\", "/").replace(":", "\\:") for file in files]
    graph = ";".join([
      f"[0:{video.stream}]showinfo,{brightness},split=3[every][even][odd]",
      f"[every]blackframe=amount=0:threshold={blackLevel},scdet=threshold=0,metadata=mode=print:file='{targets[0]}'"
      "[everyOut]",
      f"[even]select='not(mod(n,2))',scdet=threshold=0,metadata=mode=print:file='{targets[1]}'[evenOut]",
      f"[odd]select='mod(n,2)',scdet=threshold=0,metadata=mode=print:file='{targets[2]}'[oddOut]"])
    _, report = tools.runFFmpeg(["-copyts", *pictureInput(path), "-filter_complex", graph, "-map", "[everyOut]", "-f",
      "null", "-", "-map", "[evenOut]", "-f", "null", "-", "-map", "[oddOut]", "-f", "null", "-"], reads=provenFrames)
    every, even, odd = (printedMetadata(file) for file in files)
  timestamps = frameTimes.timestamps
  if [(timestamp, checksum) for _, _, timestamp, checksum in shownFrames(report)] != list(zip(timestamps,
      frameTimes.checksums)):
    raise MediaError(f"{path} does not decode to the frames it was logged with, so nothing was measured of it"
      + decoderComplaints(report))
  if sorted(every) != list(timestamps):
    raise MediaError(f"ffmpeg measured {len(every)} frames of {path} where its {len(timestamps)} frames were expected")
  halves = {**even, **odd}
  if sorted(halves) != list(timestamps):
    raise MediaError(f"ffmpeg's every-second-frame measurements of {path} do not cover its frames")
  series = []
  for index, timestamp in enumerate(timestamps):
    values = every[timestamp]
    # The stream of every second frame measures frame index + 1 against frame index - 1.
    across = halves[timestamps[index + 1]]["scd.mafd"] if 1 <= index < len(timestamps) - 1 else None
    series.append((values["blackframe.pblack"], values["scd.mafd"], values["scd.score"], across))
  return series


def runsWhere(flags, minimumLength):
  runs = []
  start = None
  for index, flag in enumerate([*flags, False]):
    if flag and start is None:
      start = index
    elif not flag and start is not None:
      if index - start >= minimumLength:
        runs.append((start, index - 1))
      start = None
  return runs


def surroundingLevel(differences, index):
  """The difference that nine in ten of the frames around a frame stay at or under."""
  nearby = sorted(differences[other] for other in range(max(1, index - surroundingFrames),
    min(len(differences), index + surroundingFrames + 1)) if other != index)
  if not nearby:
    return Fraction(0)
  rank = -(-len(nearby) * surroundingShare.numerator // surroundingShare.denominator)
  return nearby[rank - 1]


def judged(series, settings, condition):
  """The findings in a clip's per-frame measurements, with the condition it is in."""
  shares, differences, scores, acrosses = zip(*series)
  blackRuns = runsWhere([share >= settings.blackShare for share in shares], 1)
  # A frame that repeats the one before it extends the run of that picture, which began one frame earlier.
  repeats = [index > 0 and difference <= settings.frozenDifference for index, difference in enumerate(differences)]
  frozenRuns = [(first - 1, last) for first, last in runsWhere(repeats, settings.minimumFrozenFrames - 1)]
  spikes, shotChanges = [], []
  index = 1
  while index < len(series):
    difference = differences[index]
    surrounding = surroundingLevel(differences, index)
    standsOut = difference >= settings.spikeFloor and difference >= settings.spikeRatio * surrounding
    # The picture returns when the frames either side of this one are closer to each other than this one is to
    # the frame before it: a single odd frame, whose way out is not a second finding.
    returns = acrosses[index] is not None and 2 * acrosses[index] < difference
    scored = scores[index] >= settings.shotChangeScore
    if scored and not returns:
      shotChanges.append(ShotChange(frame=index, score=scores[index]))
    elif standsOut or scored:
      spikes.append(Spike(frame=index, difference=difference, surrounding=surrounding, returns=returns))
    index += 2 if returns and (standsOut or scored) else 1
  return Analysis(settings=settings, blackRuns=[FrameRun(first=first, last=last) for first, last in blackRuns],
    frozenRuns=[FrameRun(first=first, last=last) for first, last in frozenRuns], spikes=spikes,
    shotChanges=shotChanges, condition=condition)


def checkedSettings(settings):
  if not (0 <= settings.blackLevel <= 255 and 0 < settings.blackShare <= 100 and settings.frozenDifference >= 0
      and settings.minimumFrozenFrames >= 2 and settings.spikeRatio > 1 and settings.spikeFloor > 0
      and settings.shotChangeScore > 0):
    raise ProjectError("analysis limits: blackLevel 0 to 255, blackShare above 0 to 100, frozenDifference 0 or more, "
      "minimumFrozenFrames 2 or more, spikeRatio above 1, spikeFloor above 0, shotChangeScore above 0; got "
      + ", ".join(f"{name} {formatTime(value) if isinstance(value, Fraction) else value}"
      for name, value in settings))
  return settings


def analyseSource(tools, roots, projectFolder, name, settings):
  """Measures the clip, writes the findings into its library entry and returns the entry and its frame times."""
  checkedSettings(settings)
  entry, path, frameTimes = verifiedSource(tools, roots, projectFolder, name)
  video = entry.measured.video
  if video is None:
    raise ProjectError(f"{name} is an audio source; it has no frames to analyse")
  if video.frameCount < 2:
    raise ProjectError(f"{name} has one frame; an analysis compares each frame with the one before it")
  analysis = judged(measuredSeries(tools, path, video, frameTimes, settings.blackLevel), settings,
    clipCondition.conditionOf(ProjectContext(tools, roots, projectFolder), name))
  return changeSource(projectFolder, name, measuredFrom=entry.measured.identity,
    analysis=analysis.model_dump(mode="json")), frameTimes
