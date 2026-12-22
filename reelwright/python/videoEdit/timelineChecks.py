"""Measured checks of a timeline against the library and the song map. Nothing here judges the cut; each finding is
a fact with its numbers."""
import statistics
from fractions import Fraction

from videoEdit import sourceProbe
from videoEdit.cutRender import visiblePieces
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceFrames import displaySize


def nearest(times, time):
  return min(times, key=lambda candidate: (abs(candidate - time), candidate))


def offsetTo(timeline, cutTime, markTime):
  """How far a cut is from a mark of the song: positive when the cut comes after it."""
  offset = cutTime - markTime
  return {"time": formatTime(markTime), "secondsAfter": formatTime(offset), "framesAfter": formatTime(offset * timeline.frameRate)}


def usedFrames(context, timeline, entry, take):
  """(first, last) source frame the take shows over the entry, by the timeline's rule."""
  source = context.source(take.source)
  video = source.measured.video
  start = context.requireFits(timeline, entry, take)
  last = start + (entry.length - 1) * entry.speed / timeline.frameRate
  if video.constantFrameRate:
    return tuple(time.numerator * video.frameRate.numerator // (time.denominator * video.frameRate.denominator)
      for time in (start, last))
  frameTimes = sourceProbe.frameTimesOf(context.tools, context.sourcePath(take.source))
  return frameTimes.indexAt(start), frameTimes.indexAt(last)


def flaggedInside(analysis, first, last):
  found = [{"kind": kind, "firstFrame": max(run.first, first), "lastFrame": min(run.last, last)}
    for kind, runs in (("black", analysis.blackRuns), ("frozen", analysis.frozenRuns))
    for run in runs if run.first <= last and run.last >= first]
  found += [{"kind": kind, "firstFrame": mark.frame, "lastFrame": mark.frame}
    for kind, marks in (("spike", analysis.spikes), ("shotChange", analysis.shotChanges))
    for mark in marks if first < mark.frame <= last]
  return found


def conformOf(timeline, source):
  """Ways a source differs from the timeline that the render has to make up for."""
  video = source.measured.video
  width, height = displaySize(video)
  differences = []
  if video.frameRate != timeline.frameRate:
    differences.append(f"its rate is {formatTime(video.frameRate)} and the timeline's {formatTime(timeline.frameRate)}")
  if not video.constantFrameRate:
    differences.append("its frame rate varies")
  if (width, height) != (timeline.width, timeline.height):
    differences.append(f"its picture is {width}x{height} and the frame {timeline.width}x{timeline.height}")
  if Fraction(width, height) != Fraction(timeline.width, timeline.height):
    differences.append("its shape differs from the frame's, so it is shown with bars")
  if (video.sampleAspectRatio, video.rotation) != (1, 0):
    differences.append(f"its pixels are {formatTime(video.sampleAspectRatio)} wide and it is turned {video.rotation} degrees")
  return differences


def checkTimeline(context, timeline):
  song = context.song()
  shots, problems, flagged, notAnalysed, uses = [], [], [], set(), {}
  for track in timeline.tracks:
    for entry in track.entries:
      shots.append({"shot": entry.shot, "track": track.name, "firstFrame": entry.start, "lastFrame": entry.end - 1,
        "frames": entry.length, "seconds": formatTime(timeline.timeOf(entry.length)), "source": entry.activeTake.source,
        "take": entry.active})
      for take in entry.takes:
        try:
          first, last = usedFrames(context, timeline, entry, take)
        except ProjectError as error:
          problems.append({"shot": entry.shot, "take": take.name, "active": take.name == entry.active,
            "problem": str(error)})
          continue
        if take.name != entry.active:
          continue
        uses.setdefault(take.source, []).append((entry.shot, first, last))
        analysis = context.source(take.source).analysis
        if analysis is None:
          notAnalysed.add(take.source)
        else:
          flagged += [{"shot": entry.shot, "source": take.source, **found} for found in flaggedInside(analysis, first, last)]
  pieces = visiblePieces(timeline, 0, timeline.length) if timeline.length else []
  seen = {}
  for piece in pieces:
    if piece.entry is not None:
      seen[piece.entry.shot] = seen.get(piece.entry.shot, 0) + piece.frames
  cuts = []
  for earlier, later in zip(pieces, pieces[1:]):
    cut = {"frame": later.first, "time": formatTime(timeline.timeOf(later.first)),
      "from": earlier.entry.shot if earlier.entry else None, "to": later.entry.shot if later.entry else None}
    if song is not None:
      songTime = timeline.songTimeOf(later.first)
      cut["songTime"] = formatTime(songTime)
      cut["nearestBeat"] = offsetTo(timeline, songTime, nearest(song.beats, songTime))
      if song.downbeats:
        cut["nearestBar"] = offsetTo(timeline, songTime, nearest(song.downbeats, songTime))
    cuts.append(cut)
  reuse = []
  for source, used in sorted(uses.items()):
    if len(used) > 1:
      overlapping = [[first[0], second[0]] for index, first in enumerate(used) for second in used[index + 1:]
        if first[1] <= second[2] and second[1] <= first[2]]
      reuse.append({"source": source, "shots": [shot for shot, _, _ in used], "showingTheSameFrames": overlapping})
  lengths = sorted(entry.length for entry in timeline.entries)
  return {"frames": timeline.length, "seconds": formatTime(timeline.timeOf(timeline.length)),
    "shots": sorted(shots, key=lambda shot: (shot["firstFrame"], shot["track"])),
    "gaps": [{"firstFrame": piece.first, "lastFrame": piece.end - 1, "frames": piece.frames} for piece in pieces
      if piece.entry is None],
    "hidden": [{"shot": entry.shot, "framesHidden": entry.length - seen.get(entry.shot, 0), "frames": entry.length}
      for entry in timeline.entries if seen.get(entry.shot, 0) < entry.length],
    "sourceProblems": problems, "flaggedFrames": flagged, "sourcesNotAnalysed": sorted(notAnalysed), "cuts": cuts,
    "reuse": reuse,
    "shotLengths": {"shortest": lengths[0], "longest": lengths[-1], "median": formatTime(Fraction(statistics.median(lengths)))}
      if lengths else None,
    "conform": [{"source": source, "differences": conformOf(timeline, context.source(source))} for source in sorted(uses)
      if conformOf(timeline, context.source(source))]}
