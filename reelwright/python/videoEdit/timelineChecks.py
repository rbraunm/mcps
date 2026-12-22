"""Measured checks of a timeline against the library and the song map. Nothing here judges the cut; each finding is
a fact with its numbers."""
import bisect
import statistics
from fractions import Fraction

from videoEdit import songMap, sourceColour
from videoEdit.blendModes import normal
from videoEdit.cutLayers import Layers, cutsBetween, nowhere, runsOf
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import isKeyed
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceFrames import displaySize
from videoEdit.sourceLibrary import loggedNames, requireAsLogged
from videoEdit.timelineModel import shotValues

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


def firstFrameShowing(context, timeline, entry, take, start, sourceFrame, firstFrame, endFrame):
  """The first of the frames firstFrame to endFrame - 1 of an entry on which a take shows a source frame or a later
  one; endFrame when it shows none there."""
  low, high = firstFrame, endFrame
  while low < high:
    middle = (low + high) // 2
    if context.frameShown(timeline, entry, take, start, middle) >= sourceFrame:
      high = middle
    else:
      low = middle + 1
  return low


def flaggedInside(context, timeline, entry, take, start, firstFrame, endFrame):
  """What the analysis of a take's source marked among the source frames shown on frames firstFrame to
  endFrame - 1 of the timeline, a stretch of the take's entry that is on screen, each with the frames of the
  timeline that show it. A black or frozen run, or a spike that is one odd frame, no frame of which is shown (as at
  a speed that steps over it) is left out; a shot change, or a spike after which the picture stays changed, is seen
  on the first frame that shows its frame or a later one, when the frame before it is on screen too."""
  analysis = context.source(take.source).analysis
  first, last = (context.frameShown(timeline, entry, take, start, frame) for frame in (firstFrame, endFrame - 1))
  showing = lambda sourceFrame: firstFrameShowing(context, timeline, entry, take, start, sourceFrame, firstFrame,
    endFrame)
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
  """Ways a source differs from the timeline: those the render makes up for, and its primaries and transfer curve
  where they are not what the render states, which nothing converts."""
  video = source.measured.video
  width, height = displaySize(video)
  stated = sourceColour.outputPrimariesAndTransfer(sourceColour.outputColour(timeline.width, timeline.height)[0])
  differences = []
  if source.kind != "still" and video.frameRate != timeline.frameRate:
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
  for what, tagged, rendered in (("primaries are", video.colour.primaries, stated[0]),
      ("transfer curve is", video.colour.transfer, stated[1])):
    if tagged not in (sourceColour.unknown, rendered):
      differences.append(f"its {what} tagged {tagged} and the render states {rendered}, which nothing converts")
  return differences


def hiddenParts(entries, pieces):
  """Per shot of the entries that does not reach the screen on all its frames, the stretches of it under a shot of
  a later track that hides what is below it; the lowest layer of a piece is the one that hides the rest."""
  firsts = [piece.first for piece in pieces]
  hidden = []
  for entry in entries:
    under = [piece for piece in pieces[bisect.bisect_right(firsts, entry.start) - 1:bisect.bisect_left(firsts, entry.end)]
      if all(layer is not entry for layer in piece.layers)]
    if under:
      covered = [(max(piece.first, entry.start), min(piece.end, entry.end), piece.layers[0].shot) for piece in under]
      hidden.append({"shot": entry.shot, "frames": entry.length,
        "framesHidden": sum(end - first for first, end, _ in covered),
        "under": [{"firstFrame": first, "lastFrame": end - 1, "shot": shot} for first, end, shot in covered]})
  return sorted(hidden, key=lambda found: found["shot"])


def stretchesOf(flags, first):
  """[[first frame, last frame]] of the runs of true among one flag a frame, from frame first on."""
  return [[runFirst, runEnd - 1] for runFirst, runEnd, flag in runsOf(flags, first) if flag]


def unseenParts(layers, entries):
  """Per shot of the entries, the frames on which nothing of it can reach a pixel though it is there: its opacity
  level is 0, crop leaves nothing of its picture, or its transform puts the picture outside the frame."""
  unseen = []
  for entry in entries:
    if layers.facts(entry).problem is not None:
      continue
    transparent = [level == 0 for level in layers.levels(entry, entry.start, entry.end)]
    outside = layers.outside(entry, entry.start, entry.end)
    cropped = [False] * entry.length
    if layers.isTransformed(entry):
      layout, found = layers.ownLayout(entry), {}
      cropped = [found.setdefault(values, layout.sampling(values)[4] == nowhere)
        for values in layers.placements(entry, entry.start, entry.end)]
    for why, flags in (("opacity", transparent), ("crop", cropped),
        ("outsideFrame", [out and not gone for out, gone in zip(outside, cropped)])):
      if any(flags):
        unseen.append({"shot": entry.shot, "why": why, "frames": stretchesOf(flags, entry.start),
          "wholeShot": all(flags)})
  return unseen


def blendedOntoBlack(layers, pieces, first, end):
  """The stretches whose lowest layer is laid on with another blend mode than normal: it blends with the black the
  stack starts from."""
  found = []
  for piece in pieces:
    if piece.layers and layers.blend(piece.layers[0]) != normal:
      lowest, start, last = piece.layers[0], max(piece.first, first), min(piece.end, end) - 1
      if found and found[-1]["shot"] == lowest.shot and found[-1]["lastFrame"] == start - 1:
        found[-1]["lastFrame"] = last
      else:
        found.append({"firstFrame": start, "lastFrame": last, "shot": lowest.shot, "blend": layers.blend(lowest)})
  return found


def strayKeyframes(entries):
  """Per shot and keyframed value, the keyframes that lie outside the shot's own frames: they shape the value
  inside the shot and are themselves never reached."""
  return [{"shot": entry.shot, "value": name, "keyframes": outside} for entry in entries for name in shotValues
    if isKeyed(entry.value(name))
    and (outside := [keyframe.frame for keyframe in entry.value(name) if not 0 <= keyframe.frame < entry.length])]


def cutsOf(timeline, changes, song):
  """The changes of what shows, each (piece before, piece after), with their place in the song and, where the song
  has a beat map, their distance from the nearest beat and bar start."""
  beatMap = song.beatMap if song is not None else None
  downbeats = beatMap.downbeats if beatMap is not None else []
  cuts = []
  for earlier, later in changes:
    cut = {"frame": later.first, "time": formatTime(timeline.timeOf(later.first)), "from": earlier.shots,
      "to": later.shots}
    if song is not None:
      songTime = timeline.songTimeOf(later.first)
      cut["songTime"] = formatTime(songTime)
    if beatMap is not None:
      cut["nearestBeat"] = offsetTo(timeline, songTime, nearest(beatMap.beats, songTime))
      if downbeats:
        cut["nearestBar"] = offsetTo(timeline, songTime, nearest(downbeats, songTime))
    cuts.append(cut)
  return cuts


def mediaProblems(context, names):
  """Per logged source of the names whose clip this machine cannot read as it was logged, and for the song when its
  file cannot be, the reason: what a render would stop at."""
  problems = []
  for name in sorted(set(names) & set(loggedNames(context.folder))):
    try:
      context.verifiedSource(name)
    except (ProjectError, MediaError) as error:
      problems.append({"source": name, "problem": str(error)})
  song = context.song()
  if song is not None:
    try:
      requireAsLogged(context.tools, context.roots.resolve(context.folder, song.file), song.measured.identity,
        "the song", songMap.putBack)
    except (ProjectError, MediaError) as error:
      problems.append({"song": f"{song.file.root}: {song.file.path}", "problem": str(error)})
  return problems


def shownBy(context, timeline, entry, take):
  """(source time on the entry's first frame, first source frame, last source frame) of what a take shows."""
  start = context.requireFits(timeline, entry, take)
  return (start, *(context.frameShown(timeline, entry, take, start, frame) for frame in (entry.start, entry.end - 1)))


def reuseOf(context, timeline, sources):
  """Of the given sources, those the active takes of more than one shot of the whole cut show, with the pairs of
  shots that show source frames in common and how many: the frames themselves are compared, so two shots that step
  through one stretch on different frames share none."""
  uses = {}
  for entry in timeline.entries:
    take = entry.activeTake
    if take.source in sources:
      try:
        start = context.requireFits(timeline, entry, take)
        frames = {context.frameShown(timeline, entry, take, start, frame) for frame in range(entry.start, entry.end)}
      except (ProjectError, MediaError):
        continue
      uses.setdefault(take.source, []).append((entry.shot, frames))
  return [{"source": source, "shots": [shot for shot, _ in used],
    "showingTheSameFrames": [{"shots": [first[0], second[0]], "frames": len(first[1] & second[1])}
      for index, first in enumerate(used) for second in used[index + 1:] if first[1] & second[1]]}
    for source, used in sorted(uses.items()) if len(used) > 1]


def checkTimeline(context, timeline, first=None, end=None):
  """What the checks find in a stretch of the cut, from frame first up to, not including, frame end; the whole cut
  where neither is given. A stretch that holds more than cutsPerCheck cuts is checked up to the cut after those,
  and the result says where the next check goes on."""
  layers = Layers(context, timeline)
  if timeline.length == 0 and first is None and end is None:
    pieces, changes, following = [], [], []
  else:
    first, end = timeline.stretch(first, end)
    pieces = layers.pieces(0, timeline.length)
    changes = [(earlier, later) for earlier, later in cutsBetween(pieces) if first <= later.first < end]
    changes, following = changes[:cutsPerCheck], changes[cutsPerCheck:]
    if following:
      end = following[0][1].first
  checked = [(track, entry) for track in timeline.tracks for entry in track.entries
    if timeline.length and entry.start < end and entry.end > first]
  # Per shot, the stretches of it that are on screen inside the stretch checked.
  onScreen = {}
  inStretch = [piece for piece in pieces if end is not None and piece.first < end and piece.end > first]
  for piece in inStretch:
    for entry in piece.layers:
      stretches = onScreen.setdefault(entry.shot, [])
      if stretches and stretches[-1][1] == max(piece.first, first):
        stretches[-1] = (stretches[-1][0], min(piece.end, end))
      else:
        stretches.append((max(piece.first, first), min(piece.end, end)))
  problems, flagged, outsideUsable, notAnalysed, shown = [], [], [], set(), set()
  for track, entry in checked:
    for take in entry.takes:
      try:
        start, _, _ = shownBy(context, timeline, entry, take)
      except (ProjectError, MediaError) as error:
        problems.append({"shot": entry.shot, "take": take.name, "isActive": take.name == entry.active,
          "problem": str(error)})
        continue
      if take.name != entry.active:
        continue
      shown.add(take.source)
      source = context.source(take.source)
      if source.analysis is None and entry.shot in onScreen and source.kind != "still":
        notAnalysed.add(take.source)
      elif source.analysis is not None:
        flagged += [{"shot": entry.shot, "source": take.source, **found}
          for firstFrame, endFrame in onScreen.get(entry.shot, ())
          for found in flaggedInside(context, timeline, entry, take, start, firstFrame, endFrame)]
      last = start + (entry.length - 1) * entry.speed / timeline.frameRate
      if source.usableRanges and not any(usable.start <= start and last < usable.end for usable in source.usableRanges):
        outsideUsable.append({"shot": entry.shot, "source": take.source, "shows": [formatTime(start), formatTime(last)],
          "usableRanges": [[formatTime(usable.start), formatTime(usable.end)] for usable in source.usableRanges]})
  lengths = sorted((entry.length, entry.shot) for _, entry in checked)
  ofLength = lambda frames: {"frames": frames, "shots": [shot for length, shot in lengths if length == frames]}
  conform = [(source, conformOf(timeline, context.source(source))) for source in sorted(shown)]
  song = context.song()
  return {"frames": timeline.length, "seconds": formatTime(timeline.timeOf(timeline.length)),
    "hasSong": song is not None, "hasBeatMap": song is not None and song.beatMap is not None,
    "firstFrame": first, "lastFrame": None if end is None else end - 1,
    "gaps": [{"firstFrame": max(piece.first, first), "lastFrame": min(piece.end, end) - 1,
      "frames": min(piece.end, end) - max(piece.first, first)} for piece in inStretch if not piece.layers],
    "hidden": hiddenParts([entry for _, entry in checked], pieces),
    "layered": [{"firstFrame": max(piece.first, first), "lastFrame": min(piece.end, end) - 1, "shots": piece.shots,
      "blends": [layers.blend(entry) for entry in piece.layers]} for piece in inStretch if len(piece.layers) > 1],
    "unseen": unseenParts(layers, [entry for _, entry in checked]),
    "blendedOntoBlack": blendedOntoBlack(layers, inStretch, first, end),
    "keyframesOutsideTheirShot": strayKeyframes([entry for _, entry in checked]), "sourceProblems": problems,
    "mediaProblems": mediaProblems(context, {take.source for _, entry in checked for take in entry.takes}),
    "flaggedFrames": flagged, "sourcesNotAnalysed": sorted(notAnalysed), "outsideUsableRanges": outsideUsable,
    "cuts": cutsOf(timeline, changes, song), "reuse": reuseOf(context, timeline, shown),
    "shotLengths": {"shortest": ofLength(lengths[0][0]), "longest": ofLength(lengths[-1][0]),
      "median": formatTime(Fraction(statistics.median(length for length, _ in lengths)))} if lengths else None,
    "conform": [{"source": source, "differences": differences} for source, differences in conform if differences],
    "mostCutsChecked": cutsPerCheck, "cutsFollowing": len(following),
    "nextFirstFrame": following[0][1].first if following else None}
