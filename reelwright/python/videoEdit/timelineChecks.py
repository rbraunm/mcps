"""Measured checks of a timeline against the library and the song map. Nothing here judges the cut; each finding is
a fact with its numbers."""
import bisect
import statistics
from fractions import Fraction

from videoEdit.cutRender import visiblePieces
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceFrames import displaySize
from videoEdit.sourceLibrary import loggedNames

halfAFrame = Fraction(1, 2)
# A result lists its cuts one by one, and a tool's result has to stay readable: a cut of hundreds of shots is
# checked a stretch at a time.
cutsPerCheck = 60


def nearest(times, time):
  """The time of a rising list nearest a time, the earlier of two equally near."""
  place = bisect.bisect_left(times, time)
  return min(times[max(place - 1, 0):place + 1], key=lambda candidate: abs(candidate - time))


def offsetTo(timeline, cutTime, markTime):
  """How far a cut is from a mark of the song, positive when the cut comes after it, and whether no frame of the
  timeline starts nearer the mark than the cut's does."""
  offset = cutTime - markTime
  frames = offset * timeline.frameRate
  return {"time": formatTime(markTime), "secondsAfter": formatTime(offset), "framesAfter": formatTime(frames),
    "isNearestFrame": abs(frames) <= halfAFrame}


def firstFrameShowing(context, timeline, entry, take, start, sourceFrame):
  """The first frame of an entry on which a take shows a source frame or a later one; the entry's end when it
  shows none."""
  low, high = entry.start, entry.end
  while low < high:
    middle = (low + high) // 2
    if context.frameShown(timeline, entry, take, start, middle) >= sourceFrame:
      high = middle
    else:
      low = middle + 1
  return low


def flaggedInside(context, timeline, entry, take, start, first, last):
  """What the analysis of a take's source marked among the source frames first to last, each with the frames of
  the timeline that show it. A black or frozen run, or a spike that is one odd frame, no frame of which is shown
  (as at a speed that steps over it) is left out; a shot change, or a spike after which the picture stays changed,
  is seen on the first frame that shows its frame or a later one."""
  analysis = context.source(take.source).analysis
  showing = lambda sourceFrame: firstFrameShowing(context, timeline, entry, take, start, sourceFrame)
  runs = [(kind, run.first, run.last) for kind, found in (("black", analysis.blackRuns), ("frozen", analysis.frozenRuns))
    for run in found] + [("spike", spike.frame, spike.frame) for spike in analysis.spikes if spike.returns]
  changes = [("spike", spike.frame) for spike in analysis.spikes if not spike.returns] + [
    ("shotChange", change.frame) for change in analysis.shotChanges]
  found = []
  for kind, runFirst, runLast in runs:
    if runFirst <= last and runLast >= first:
      shownFrom, shownUntil = showing(runFirst), showing(runLast + 1)
      if shownFrom < shownUntil:
        found.append({"kind": kind, "sourceFrames": [max(runFirst, first), min(runLast, last)],
          "cutFrames": [shownFrom, shownUntil - 1]})
  found += [{"kind": kind, "sourceFrames": [frame, frame], "cutFrames": [showing(frame)] * 2}
    for kind, frame in changes if first < frame <= last]
  return sorted(found, key=lambda flag: (flag["cutFrames"], flag["kind"]))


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
  if video.sampleAspectRatio != 1:
    differences.append(f"its pixels are {formatTime(video.sampleAspectRatio)} times as wide as they are high")
  if video.rotation:
    differences.append(f"it is turned {video.rotation} degrees")
  return differences


def hiddenParts(entries, pieces):
  """Per shot of the entries that is not seen whole, the stretches of it under shots of later tracks."""
  firsts = [piece.first for piece in pieces]
  hidden = []
  for entry in entries:
    under = [piece for piece in pieces[bisect.bisect_right(firsts, entry.start) - 1:bisect.bisect_left(firsts, entry.end)]
      if piece.entry is not entry]
    if under:
      covered = [(max(piece.first, entry.start), min(piece.end, entry.end), piece.entry.shot) for piece in under]
      hidden.append({"shot": entry.shot, "frames": entry.length,
        "framesHidden": sum(end - first for first, end, _ in covered),
        "under": [{"firstFrame": first, "lastFrame": end - 1, "shot": shot} for first, end, shot in covered]})
  return sorted(hidden, key=lambda found: found["shot"])


def cutsOf(timeline, changes, song):
  """The changes of what shows, each (piece before, piece after), with their place in the song and their distance
  from the nearest beat and bar start."""
  downbeats = song.downbeats if song is not None else []
  cuts = []
  for earlier, later in changes:
    cut = {"frame": later.first, "time": formatTime(timeline.timeOf(later.first)),
      "from": earlier.entry.shot if earlier.entry else None, "to": later.entry.shot if later.entry else None}
    if song is not None:
      songTime = timeline.songTimeOf(later.first)
      cut["songTime"] = formatTime(songTime)
      cut["nearestBeat"] = offsetTo(timeline, songTime, nearest(song.beats, songTime))
      if downbeats:
        cut["nearestBar"] = offsetTo(timeline, songTime, nearest(downbeats, songTime))
    cuts.append(cut)
  return cuts


def mediaProblems(context, names):
  """Per logged source of the names whose clip this machine cannot read as it was logged, the reason."""
  problems = []
  for name in sorted(set(names) & set(loggedNames(context.folder))):
    try:
      context.verifiedSource(name)
    except (ProjectError, MediaError) as error:
      problems.append({"source": name, "problem": str(error)})
  return problems


def shownBy(context, timeline, entry, take):
  """(source time on the entry's first frame, first source frame, last source frame) of what a take shows."""
  start = context.requireFits(timeline, entry, take)
  return (start, *(context.frameShown(timeline, entry, take, start, frame) for frame in (entry.start, entry.end - 1)))


def reuseOf(context, timeline, sources):
  """Of the given sources, those the active takes of more than one shot of the whole cut show, with the pairs of
  shots that show the same frames."""
  uses = {}
  for entry in timeline.entries:
    if entry.activeTake.source in sources:
      try:
        _, first, last = shownBy(context, timeline, entry, entry.activeTake)
      except (ProjectError, MediaError):
        continue
      uses.setdefault(entry.activeTake.source, []).append((entry.shot, first, last))
  return [{"source": source, "shots": [shot for shot, _, _ in used],
    "showingTheSameFrames": [[first[0], second[0]] for index, first in enumerate(used) for second in used[index + 1:]
      if first[1] <= second[2] and second[1] <= first[2]]} for source, used in sorted(uses.items()) if len(used) > 1]


def checkTimeline(context, timeline, first=None, end=None):
  """What the checks find in a stretch of the cut, from frame first up to, not including, frame end; the whole cut
  where neither is given. A stretch that holds more than cutsPerCheck cuts is checked up to the cut after those,
  and the result says where the next check goes on."""
  if timeline.length == 0 and first is None and end is None:
    pieces, changes, following = [], [], []
  else:
    first, end = timeline.stretch(first, end)
    pieces = visiblePieces(timeline, 0, timeline.length)
    changes = [(earlier, later) for earlier, later in zip(pieces, pieces[1:]) if first <= later.first < end]
    changes, following = changes[:cutsPerCheck], changes[cutsPerCheck:]
    if following:
      end = following[0][1].first
  checked = [(track, entry) for track in timeline.tracks for entry in track.entries
    if timeline.length and entry.start < end and entry.end > first]
  problems, flagged, outsideUsable, notAnalysed, shown = [], [], [], set(), set()
  for track, entry in checked:
    for take in entry.takes:
      try:
        start, firstShown, lastShown = shownBy(context, timeline, entry, take)
      except (ProjectError, MediaError) as error:
        problems.append({"shot": entry.shot, "take": take.name, "isActive": take.name == entry.active,
          "problem": str(error)})
        continue
      if take.name != entry.active:
        continue
      shown.add(take.source)
      source = context.source(take.source)
      if source.analysis is None:
        notAnalysed.add(take.source)
      else:
        flagged += [{"shot": entry.shot, "source": take.source, **found}
          for found in flaggedInside(context, timeline, entry, take, start, firstShown, lastShown)]
      last = start + (entry.length - 1) * entry.speed / timeline.frameRate
      if source.usableRanges and not any(usable.start <= start and last < usable.end for usable in source.usableRanges):
        outsideUsable.append({"shot": entry.shot, "source": take.source, "shows": [formatTime(start), formatTime(last)],
          "usableRanges": [[formatTime(usable.start), formatTime(usable.end)] for usable in source.usableRanges]})
  lengths = sorted((entry.length, entry.shot) for _, entry in checked)
  ofLength = lambda frames: {"frames": frames, "shots": [shot for length, shot in lengths if length == frames]}
  conform = [(source, conformOf(timeline, context.source(source))) for source in sorted(shown)]
  return {"frames": timeline.length, "seconds": formatTime(timeline.timeOf(timeline.length)),
    "firstFrame": first, "lastFrame": None if end is None else end - 1,
    "gaps": [{"firstFrame": max(piece.first, first), "lastFrame": min(piece.end, end) - 1,
      "frames": min(piece.end, end) - max(piece.first, first)} for piece in pieces
      if piece.entry is None and piece.first < end and piece.end > first],
    "hidden": hiddenParts([entry for _, entry in checked], pieces), "sourceProblems": problems,
    "mediaProblems": mediaProblems(context, {take.source for _, entry in checked for take in entry.takes}),
    "flaggedFrames": flagged, "sourcesNotAnalysed": sorted(notAnalysed), "outsideUsableRanges": outsideUsable,
    "cuts": cutsOf(timeline, changes, context.song()), "reuse": reuseOf(context, timeline, shown),
    "shotLengths": {"shortest": ofLength(lengths[0][0]), "longest": ofLength(lengths[-1][0]),
      "median": formatTime(Fraction(statistics.median(length for length, _ in lengths)))} if lengths else None,
    "conform": [{"source": source, "differences": differences} for source, differences in conform if differences],
    "cutsFollowing": len(following), "nextFirstFrame": following[0][1].first if following else None}
