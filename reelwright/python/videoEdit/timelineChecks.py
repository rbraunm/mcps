"""Measured checks of a timeline against the library and the song map. Nothing here judges the cut; each finding is
a fact with its numbers."""
import bisect
import statistics
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import numpy

from videoEdit import (colourGrades, cutJoins, cutOutputs, cutSound, keyframes, shotColour, shotTime, shotTitles, songMap, sourceColour,
  sourceMotion)
from videoEdit.blendModes import normal
from videoEdit.cutLayers import Layers, cutsAmong, entriesOf, nowhere, runsOf, shownStretches
from videoEdit.exactTime import formatTime
from videoEdit.keyframes import isKeyed
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceFrames import displaySize
from videoEdit.sourceLibrary import loggedNames, requireAsLogged
from videoEdit.timelineEdits import isNeutral
from videoEdit.timelineModel import cleanRanges, lookParts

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


def stretchesOf(flags, first):
  """[[first frame, last frame]] of the runs of true among one flag a frame, from frame first on."""
  return [[runFirst, runEnd - 1] for runFirst, runEnd, flag in runsOf(flags, first) if flag]


def flaggedInside(analysis, shown, firstFrame):
  """What the analysis of a source marked among the source frames a shot shows on a stretch of frames of the
  timeline that starts at firstFrame, shown[k] being the source frame on its frame k, each with the frames of the
  timeline that show it. A black or frozen run, or a spike that is one odd frame, is named for each run of frames
  of the timeline that show frames of it, with the lowest and the highest of the source frames shown there; a run
  no frame of which is shown (as at a speed that steps over it) is left out. A shot change, or a spike after which
  the picture stays changed, is seen on each frame that shows the other side of it than the frame before did, in
  whichever direction the shot goes through its source."""
  runs = [(kind, run.first, run.last) for kind, found in (("black", analysis.blackRuns), ("frozen", analysis.frozenRuns))
    for run in found] + [("spike", spike.frame, spike.frame) for spike in analysis.spikes if spike.returns]
  changes = [("spike", spike.frame) for spike in analysis.spikes if not spike.returns] + [
    ("shotChange", change.frame) for change in analysis.shotChanges]
  found = []
  for kind, runFirst, runLast in runs:
    for first, last in stretchesOf([runFirst <= frame <= runLast for frame in shown], firstFrame):
      inside = shown[first - firstFrame:last - firstFrame + 1]
      found.append({"kind": kind, "sourceFrames": [min(inside), max(inside)], "cutFrames": [first, last]})
  found += [{"kind": kind, "sourceFrames": [frame, frame], "cutFrames": [firstFrame + place] * 2}
    for kind, frame in changes for place in range(1, len(shown)) if (shown[place - 1] < frame) != (shown[place] < frame)]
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
  if video.rotation or video.mirrored:
    differences.append("it is " + " and ".join(change for change in ("mirrored" if video.mirrored else None,
      f"turned {video.rotation} degrees" if video.rotation else None) if change))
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
      if all(layer is not entry for layer in piece.entries)]
    if under:
      covered = [(max(piece.first, entry.start), min(piece.end, entry.end), entriesOf(piece.layers[0])[-1].shot)
        for piece in under]
      hidden.append({"shot": entry.shot, "frames": entry.length,
        "framesHidden": sum(end - first for first, end, _ in covered),
        "under": [{"firstFrame": first, "lastFrame": end - 1, "shot": shot} for first, end, shot in covered]})
  return sorted(hidden, key=lambda found: found["shot"])


# An opacity below this moves no pixel by half a level of 8 bits.
leastSeen = Fraction(1, 510)


def unseenParts(layers, entries):
  """Per shot of the entries, the frames on which nothing of it can reach a pixel though it is there: its opacity
  is 0 or next to it, crop leaves nothing of its picture, its transform puts the picture outside the frame, or the picture
  is so small there (scaled to under a pixel, cropped to a sliver) that it falls between the centres of the
  frame's pixels."""
  unseen = []
  for entry in entries:
    if layers.facts(entry).problem is not None:
      continue
    transparent = [opacity < leastSeen for opacity in layers.opacities(entry, entry.start, entry.end)]
    outside = layers.outside(entry, entry.start, entry.end)
    between = layers.between(entry, entry.start, entry.end)
    cropped = [False] * entry.length
    if layers.isTransformed(entry):
      layout, found = layers.ownLayout(entry), {}
      cropped = [found.setdefault(values, layout.sampling(values)[4] == nowhere)
        for values in layers.placements(entry, entry.start, entry.end)]
    for why, flags in (("opacity", transparent), ("crop", cropped),
        ("outsideFrame", [out and not gone for out, gone in zip(outside, cropped)]),
        ("betweenPixels", [small and not out for small, out in zip(between, outside)])):
      if any(flags):
        unseen.append({"shot": entry.shot, "why": why, "frames": stretchesOf(flags, entry.start),
          "wholeShot": all(flags)})
  return unseen


def maskedOf(timeline, entries):
  """Per shot of the entries that has masks: how many, and per matte among them the shot it names and the frames
  of the shot on which that shot does not lie, where the matte is empty and takes everything away."""
  found = []
  for entry in entries:
    mattes = []
    for number, mask in enumerate(entry.masks, 1):
      if mask.shape == "matte":
        matte = timeline.located(mask.matteShot)[1]
        mattes.append({"mask": number, "matteShot": matte.shot, "channel": mask.matteChannel, "framesWithoutIt":
          stretchesOf([not matte.start <= frame < matte.end for frame in range(entry.start, entry.end)], entry.start)})
    if entry.masks:
      found.append({"shot": entry.shot, "masks": len(entry.masks), "mattes": mattes})
  return found


# A title is measured on a drawing of it this wide, or as wide as the timeline's frame where that is narrower.
titleMeasureWidth = 480
titlesAtOnce = 8


def titlesOf(context, timeline, entries):
  """Per shot of the entries that shows a title: its text and the lyric line it was placed for, and, measured on a
  small drawing of the title as it is laid out on the shot's first frame and before the shot's transform, where
  its letters, outline, shadow and box reach (ink: left, top, right, bottom in pixels of the frame, each to within
  a pixel of that drawing) and whether they reach an edge of the frame, where a text that does not fit is cut
  off; lines, where its width broke its lines, as they then stand. Where the timeline has outputs the same is
  told for each, under outputs, of the title as it is laid out in that output's frame and in its pixels. A title
  whose font cannot be used here is named with the reason."""
  def measured(title, written, frame):
    width = min(titleMeasureWidth, frame[0])
    size = (width, max(1, round(Fraction(frame[1] * width, frame[0]))))
    perPixel = Fraction(frame[0], size[0]), Fraction(frame[1], size[1])
    lines = {} if title.text == written else {"lines": title.lines}
    box = shotTitles.inkBox(shotTitles.picture(context.tools, context.titleFont(title.font)[0], title,
      shotTitles.numbersOn(title, 0), frame, size))
    if box is None:
      return {**lines, "ink": None, "reachesFrameEdge": False}
    return {**lines, "ink": [int(edge * perPixel[place % 2]) for place, edge in enumerate(box)],
      "reachesFrameEdge": box[0] == 0 or box[1] == 0 or box[2] == size[0] or box[3] == size[1]}

  def checked(entry):
    title = entry.title
    found = {"shot": entry.shot, "text": title.text, **({} if title.lyricLine is None else {"lyricLine": title.lyricLine})}
    try:
      shotTitles.requireGlyphs(context.titleFont(context.styledTitle(title).font)[0], title)
      found.update(measured(context.laidOutTitle(timeline, title), title.text, (timeline.width, timeline.height)))
      if timeline.outputs:
        found["outputs"] = [{"output": output.name, **measured(context.laidOutTitle(timeline, title, output), title.text,
          (output.width, output.height))} for output in timeline.outputs]
    except (ProjectError, MediaError) as error:
      return {**found, "problem": str(error)}
    return found
  titled = [entry for entry in entries if entry.title is not None]
  with ThreadPoolExecutor(max_workers=titlesAtOnce) as pool:
    return list(pool.map(checked, titled))


def soundOf(context, timeline, first, end):
  """What the checks find of the cut's sound from frame first up to frame end: whether it has any; per shot with
  sound there (a shot of a sound track, or a picture shot whose own sound is on) its source, its peak in decibels
  of full scale as it is mixed, why it is silent where it is (its source has no sound stream, or every sample
  of it is zero), and the frames its source holds no sound for; problems, the takes of sound shots that cannot play (a source without sound, a shot that runs
  past its source's sound), which a render would stop at; the mix's peak before any loudness gain, and
  framesOverFullScale, the frames in which a sample of the sum lies beyond full scale, where the encoded sound is
  cut off. The mix is put together to measure it, with the shots that cannot play left out."""
  mix = cutSound.Mix(context, timeline)
  found = {"hasSound": mix.hasSound, "sampleRate": mix.rate, "shots": [], "problems": [], "peak": None,
    "framesOverFullScale": []}
  if end is None or not mix.hasSound:
    return found
  broken = set()
  for track, entry in mix.sounding:
    if mix.span(entry)[0] >= end or mix.span(entry)[1] <= first:
      continue
    for take in entry.takes if timeline.isSoundTrack(track) else [entry.activeTake]:
      try:
        context.requireFits(timeline, entry, take)
        if context.source(take.source).measured.audio is not None:
          cutSound.requireMixable(context.source(take.source).measured.audio, take.source)
      except (ProjectError, MediaError) as error:
        broken.update({entry.shot} if take.name == entry.active else ())
        found["problems"].append({"shot": entry.shot, "take": take.name, "isActive": take.name == entry.active,
          "problem": str(error)})
  try:
    songPath = None
    if mix.song is not None:
      songPath = context.roots.resolve(context.folder, mix.song.file)
      requireAsLogged(context.tools, songPath, mix.song.measured.identity, "the song", songMap.putBack)
    mixed = mix.mixed(first, end, songPath, without=broken)
  except (ProjectError, MediaError) as error:
    return {**found, "problem": str(error)}
  loudest = numpy.abs(mixed.total).max(axis=1) if len(mixed.total) else numpy.zeros(0)
  found.update(peak=cutSound.decibels(float(loudest.max(initial=0))),
    framesOverFullScale=stretchesOf([bool(over) for over in mixed.frameOf(mix, loudest > 1)], first),
    shots=[{"shot": voice.entry.shot, "track": voice.track.name, "ownSound": not timeline.isSoundTrack(voice.track),
      "source": voice.entry.activeTake.source, "peak": cutSound.decibels(voice.peak),
      **({} if voice.silent is None else {"silent": voice.silent}),
      **({"framesWithoutSound": voice.framesWithoutSound} if voice.framesWithoutSound else {})} for voice in mixed.voices])
  return found


def blendedOntoBlack(layers, pieces, first, end):
  """The stretches whose lowest layer is laid on with another blend mode than normal: it blends with the black the
  stack starts from."""
  found = []
  for piece in pieces:
    for lowest in entriesOf(piece.layers[0]) if piece.layers else ():
      start, last = max(piece.first, first), min(piece.end, end) - 1
      if layers.blend(lowest) == normal:
        continue
      if found and found[-1]["shot"] == lowest.shot and found[-1]["lastFrame"] == start - 1:
        found[-1]["lastFrame"] = last
      else:
        found.append({"firstFrame": start, "lastFrame": last, "shot": lowest.shot, "blend": layers.blend(lowest)})
  return found


def strayKeyframes(entries):
  """Per shot and keyframed value, the keyframes that lie outside the shot's own frames: they shape the value
  inside the shot and are themselves never reached."""
  return [{"shot": entry.shot, "value": name, "keyframes": outside} for entry in entries for name in entry.valueNames
    if isKeyed(entry.value(name))
    and (outside := [keyframe.frame for keyframe in entry.value(name) if not 0 <= keyframe.frame < entry.length])]


def cutsOf(timeline, changes, song):
  """The cuts, with their place in the song and, where the song has a beat map, their distance from the nearest
  beat and bar start; a cut that transitions lie about names them."""
  beatMap = song.beatMap if song is not None else None
  downbeats = beatMap.downbeats if beatMap is not None else []
  cuts = []
  for change in changes:
    cut = {"frame": change.frame, "time": formatTime(timeline.timeOf(change.frame)), "from": change.before,
      "to": change.after}
    if change.changes:
      cut["transitions"] = [{"shot": across.incoming.shot, "kind": across.transition.kind, "firstFrame": across.first,
        "lastFrame": across.end - 1} for across in change.changes]
    if song is not None:
      songTime = timeline.songTimeOf(change.frame)
      cut["songTime"] = formatTime(songTime)
    if beatMap is not None:
      cut["nearestBeat"] = offsetTo(timeline, songTime, nearest(beatMap.beats, songTime))
      if downbeats:
        cut["nearestBar"] = offsetTo(timeline, songTime, nearest(downbeats, songTime))
    cuts.append(cut)
  return cuts


def mediaProblems(context, names, tables):
  """Per logged source of the names whose clip this machine cannot read as it was logged, per colour table whose
  file does not hold what was set, and for the song when its file cannot be read as it was, the reason: what a
  render would stop at."""
  problems = []
  for table in {table.sha256: table for table in tables}.values():
    try:
      shotColour.checkedCube(context.tools, context.roots, context.folder, table)
    except (ProjectError, MediaError) as error:
      problems.append({"lut": f"{table.file.root}: {table.file.path}", "problem": str(error)})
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


def gradesAnd(context, colours):
  """Colour settings with the grades they name that the project has; a name it lacks stops the render of its shot."""
  grades = colourGrades.loadGrades(context.folder)
  return [*colours, *(grades[name] for name in dict.fromkeys(colour.grade for colour in colours) if name in grades)]


def shownBy(context, timeline, entry, take):
  """(source time on the entry's first frame, the source frame on its first frame, the one on its last) of what a
  take shows."""
  start = context.requireFits(timeline, entry, take)
  return (start, *(context.framesShown(timeline, entry, take, start, frame, frame + 1)[0]
    for frame in (entry.start, entry.end - 1)))


def retimedOf(context, timeline, entries):
  """Per shot of the entries that does not simply play at speed 1: its speed, the frames on which it shows an
  earlier source time than on the frame before (backwards) or the same one (held), and where pictures between
  source frames are generated, how many of its frames are source frames and how many generated."""
  found = []
  for entry in entries:
    take = entry.activeTake
    if entry.playsAsItIs and entry.inBetweens == "none":
      continue
    retimed = {"shot": entry.shot, "speed": keyframes.described(entry.speed), "inBetweens": entry.inBetweens}
    try:
      times = context.sourceTimes(timeline, entry, take, entry.start, entry.end)
      steps = [None, *(shotTime.sign(later - earlier) for earlier, later in zip(times, times[1:]))]
      retimed.update(backwards=stretchesOf([step == -1 for step in steps], entry.start),
        held=stretchesOf([step == 0 for step in steps], entry.start))
      if entry.inBetweens != "none":
        own = sum(context.startsFrame(take.source, time) for time in times)
        retimed.update(sourceFrames=own, generatedFrames=entry.length - own)
    except (ProjectError, MediaError) as error:
      retimed.update(problem=str(error))
    found.append(retimed)
  return found


# A source used by many shots has a pair for every two of them: a result lists the pairs that share the most frames.
reusePairs = 20


def reuseOf(layers, timeline, sources, within):
  """Of the given sources, those the active takes of more than one shot of the whole cut show, with the pairs of
  shots that show source frames in common and how many, each pair holding a shot of `within` (the shots of the
  stretch checked): the frames themselves are compared, whichever way a shot goes through them, those a
  transition shows of a shot beyond its own among them, so two shots that step through one stretch on different
  frames share none. Of more than reusePairs pairs those that share the most frames are listed, and
  pairsNotListed counts the rest. A shot whose frames cannot be told (it cannot be shown as it stands) is listed
  under notCompared."""
  uses, unknown = {}, {}
  for entry in timeline.entries:
    take = entry.activeTake
    if take.source in sources:
      try:
        frames = set(layers.framesShown(entry, *layers.span(entry)))
      except (ProjectError, MediaError):
        unknown.setdefault(take.source, []).append(entry.shot)
        continue
      uses.setdefault(take.source, []).append((entry.shot, frames))
  found = []
  for source, used in sorted(uses.items()):
    if len(used) + len(unknown.get(source, ())) < 2:
      continue
    pairs = [{"shots": [first[0], second[0]], "frames": len(first[1] & second[1])}
      for index, first in enumerate(used) for second in used[index + 1:]
      if (first[0] in within or second[0] in within) and first[1] & second[1]]
    most = sorted(pairs, key=lambda pair: -pair["frames"])[:reusePairs]
    found.append({"source": source, "shots": [shot for shot, _ in used],
      "showingTheSameFrames": [pair for pair in pairs if any(pair is kept for kept in most)],
      **({"pairsNotListed": len(pairs) - len(most)} if len(pairs) > len(most) else {}),
      **({"notCompared": unknown[source]} if source in unknown else {})})
  return found


def transitionsOf(context, layers, timeline, entries):
  """Per shot of the entries that comes in by a transition: what the transition is and where it lies, what each
  handle shows of its shot beyond the shot's own frames, and what is doubtful about it: the shots that are shorter
  than the transition, on how many of its frames both sides show the same frame of one source, and what the
  analysis marked among the frames its handles reach."""
  found = []
  for entry in entries:
    into = entry.transition
    if into is None:
      continue
    outgoing = timeline.located(into.fromShot)[1]
    first, end = entry.start - into.before, entry.start + into.after
    described = {"shot": entry.shot, **into.model_dump(mode="json"), "cutFrame": entry.start, "firstFrame": first,
      "lastFrame": end - 1, "shorterShots": [shot.shot for shot in (outgoing, entry) if shot.length < into.frames],
      "flaggedInHandles": []}
    sides = {}
    for side, shot, stretch in (("outgoing", outgoing, (entry.start, end)), ("incoming", entry, (first, entry.start))):
      handle = {"kind": getattr(into, f"{side}Handle"), "frames": stretch[1] - stretch[0]}
      if layers.facts(shot).problem is None and shot.activeTake.showsMedia:
        sides[side] = layers.framesShown(shot, first, end)
        if handle["frames"]:
          reached = sides[side][stretch[0] - first:stretch[1] - first]
          handle["sourceFrames"] = [reached[0], reached[-1]]
          analysis = None if shot.activeTake.source is None else context.source(shot.activeTake.source).analysis
          described["flaggedInHandles"] += [{"shot": shot.shot, "source": shot.activeTake.source, **flag}
            for flag in (flaggedInside(analysis, reached, stretch[0]) if analysis is not None else ())]
      described[f"{side}Handle"] = handle
    if len(sides) == 2 and (outgoing.activeTake.source, outgoing.activeTake.timeline) == (entry.activeTake.source,
        entry.activeTake.timeline):
      described["framesShowingOneSourceFrameOnBothSides"] = sum(before == after for before, after in
        zip(sides["outgoing"], sides["incoming"]))
      described["sourceFramesOnBothSides"] = len(set(sides["outgoing"]) & set(sides["incoming"]))
    found.append(described)
  return found


def nestedOf(context, layers, timeline, entry, take):
  """What a shot that shows another timeline shows of it: the timeline, the lowest and highest of its frames
  shown, how it differs from the timeline it is shown in, and its takes that cannot fill their shots, which a
  render of it would stop at."""
  inner = context.timeline(take.timeline)
  frames = layers.framesShown(entry, *layers.span(entry))
  differences = [f"its {what} is {own} and this timeline's {outer}" for what, own, outer in (
    ("rate", formatTime(inner.frameRate), formatTime(timeline.frameRate)),
    ("frame", f"{inner.width}x{inner.height}", f"{timeline.width}x{timeline.height}")) if own != outer]
  broken = context.brokenTakes(inner, inner.entries)
  return {"shot": entry.shot, "timeline": take.timeline, "frames": [min(frames), max(frames)],
    "timelineFrames": inner.length, "differences": differences,
    "problems": [{"shot": shot, "take": name, "problem": problem} for (shot, name), problem in broken.items()]}


def sourcesWithin(context, name):
  """The sources the takes of a timeline name, and of the timelines it shows."""
  return {take.source for shown in {name} | context.shownWithin(name) for entry in context.timeline(shown).entries
    for take in entry.takes if take.source is not None}


def looksOf(timeline, checked):
  """The shots that have a look, of their own or their track's: which looks, and whether a key takes part of the
  shot away, so that it hides nothing below it."""
  named = lambda look: [*(name for name in ("blur", "sharpen") if any(keyframes.levelsOf(getattr(look, name)))),
    *(part for part in lookParts if getattr(look, part) is not None),
    *(name for name in cleanRanges if look.clean is not None and getattr(look.clean, name))]
  return [{"shot": entry.shot, "track": track.name, "isAdjustment": entry.isAdjustment, "own": named(entry.look),
    "ofTrack": named(track.look),
    "isKeyed": not entry.isAdjustment and (entry.look.key is not None or track.look.key is not None)}
    for track, entry in checked if not timeline.isSoundTrack(track) and (named(entry.look) or named(track.look))]


def textProblems(context, timeline, output, pieces):
  """What keeps the titles of the pieces from being laid on an output's frame, each reason once: a shot that is no
  title above one, or a title that is masked by or comes in from a picture."""
  problems = []
  try:
    text = cutOutputs.textTimeline(context, timeline, output)
  except ProjectError as error:
    return [str(error)]
  for piece in pieces:
    try:
      cutOutputs.parted(piece, text, output)
    except ProjectError as error:
      problems.append(str(error))
  return list(dict.fromkeys(problems))


def trackedOutside(layers, timeline, first, end, pieces, tracks, windows):
  """Per shot on screen and motion track of its clip, the frames first to end - 1 on which the track's middle lies
  inside the timeline's frame and outside an output's window, the window of each frame being windows[frame - first]:
  what the wide frame shows of a tracked thing and the output does not."""
  found = []
  onScreen = {}
  for piece in pieces:
    for entry in piece.entries:
      if entry.shot in tracks:
        onScreen.setdefault(entry.shot, (entry, []))[1].append((max(piece.first, first), min(piece.end, end)))
  for shot, (entry, stretches) in sorted(onScreen.items()):
    for name, track in tracks[shot].items():
      frames, lost = [], []
      for low, high in stretches:
        for frame in range(low, high):
          centre = sourceMotion.centreIn(layers, entry, track, frame)
          if centre is None or not (0 <= centre[0] < timeline.width and 0 <= centre[1] < timeline.height):
            continue
          left, top, width, height = windows[frame - first]
          frames.append(frame)
          if not (left <= centre[0] < left + width and top <= centre[1] < top + height):
            lost.append(frame)
      if lost:
        held = set(lost)
        found.append({"shot": shot, "motion": name, "framesTrackedInTheFrame": len(frames),
          "framesOutsideTheWindow": [[runFirst, runEnd - 1] for runFirst, runEnd, outside in runsOf(
            [frame in held for frame in range(frames[0], frames[-1] + 1)], frames[0]) if outside]})
  return found


def outputsOf(context, layers, timeline, first, end, pieces):
  """Per output of the timeline, over the frames first to end - 1: the shots there that have a reframe for it, the
  frames on which its window reaches beyond the timeline's frame, where the output is black, the most pixels
  of the output that one pixel of the frame becomes, which above 1 is an enlargement, textProblems, what a
  render of the output would stop at because its titles cannot be laid on its frame, and trackedOutsideTheWindow,
  the motion tracks of the shots on screen whose middle the timeline's frame holds and the window does not."""
  found = []
  tracks = sourceMotion.tracksAmong(context, {entry.shot: entry for piece in pieces for entry in piece.entries}.values())     if timeline.outputs else {}
  for output in timeline.outputs:
    framings = cutOutputs.framingOver(timeline, output, first, end)
    windows = {framing[:3]: cutOutputs.window(timeline, output, framing) for framing in dict.fromkeys(
      framing[:3] for framing in framings)}
    beyond = [left < 0 or top < 0 or left + width > timeline.width or top + height > timeline.height
      for left, top, width, height in (windows[framing[:3]] for framing in framings)]
    found.append({"output": output.name, "width": output.width, "height": output.height,
      "reframedShots": sorted({framing[3] for framing in framings if framing[3] is not None}),
      "framesReachingBeyondTheFrame": [[runFirst, runEnd - 1] for runFirst, runEnd, reaches in runsOf(beyond, first)
        if reaches],
      "mostPixelsOfTheOutputPerPixelOfTheFrame": round(float(cutOutputs.scales(timeline, output)[1]
        * max(framing[2] for framing in framings)), 4),
      "textProblems": textProblems(context, timeline, output, pieces),
      "trackedOutsideTheWindow": trackedOutside(layers, timeline, first, end, pieces, tracks,
        [windows[framing[:3]] for framing in framings])})
  return found


# The parts of a check's result that say how far it went.
extent = ("frames", "firstFrame", "lastFrame", "cutsFollowing", "nextFirstFrame")


def checkTimeline(context, timeline, first=None, end=None, mostCuts=cutsPerCheck):
  """What the checks find in a stretch of the cut, from frame first up to, not including, frame end; the whole cut
  where neither is given. A stretch that holds more than mostCuts cuts, where a number is given, is checked up to the cut
  after those, and the result says where the next check goes on."""
  layers = Layers(context, timeline)
  if timeline.length == 0 and first is None and end is None:
    pieces, changes, following = [], [], []
  else:
    first, end = timeline.stretch(first, end)
    pieces = layers.pieces(0, timeline.length)
    changes = [cut for cut in cutsAmong(pieces) if first <= cut.frame < end]
    changes, following = (changes, []) if mostCuts is None else (changes[:mostCuts], changes[mostCuts:])
    if following:
      end = following[0].frame
  checked = [(track, entry) for track in timeline.tracks for entry in track.entries
    if timeline.length and entry.start < end and entry.end > first]
  # Per shot, the stretches of it that are on screen inside the stretch checked.
  onScreen = {}
  inStretch = [piece for piece in pieces if end is not None and piece.first < end and piece.end > first]
  for piece in inStretch:
    for entry in piece.entries:
      stretches = onScreen.setdefault(entry.shot, [])
      if stretches and stretches[-1][1] == max(piece.first, first):
        stretches[-1] = (stretches[-1][0], min(piece.end, end))
      else:
        stretches.append((max(piece.first, first), min(piece.end, end)))
  problems, flagged, outsideUsable, notAnalysed, shown, nested, within = [], [], [], set(), set(), [], set()
  for track, entry in checked:
    for take in entry.takes:
      if not take.showsMedia:
        # What keeps a title from being drawn (its font, a letter the font lacks) is named with the title.
        continue
      try:
        start, _, _ = shownBy(context, timeline, entry, take)
      except (ProjectError, MediaError) as error:
        problems.append({"shot": entry.shot, "take": take.name, "isActive": take.name == entry.active,
          "problem": str(error)})
        continue
      if take.timeline is not None:
        within |= sourcesWithin(context, take.timeline)
      if take.name != entry.active:
        continue
      if take.timeline is not None:
        nested.append(nestedOf(context, layers, timeline, entry, take))
        continue
      shown.add(take.source)
      source = context.source(take.source)
      if source.analysis is None and entry.shot in onScreen and source.kind != "still":
        notAnalysed.add(take.source)
      elif source.analysis is not None:
        flagged += [{"shot": entry.shot, "source": take.source, **found}
          for firstFrame, endFrame in onScreen.get(entry.shot, ())
          for found in flaggedInside(source.analysis, layers.framesShown(entry, firstFrame, endFrame), firstFrame)]
      times = context.sourceTimes(timeline, entry, take, entry.start, entry.end)
      if source.usableRanges and not any(usable.start <= min(times) and max(times) < usable.end
          for usable in source.usableRanges):
        outsideUsable.append({"shot": entry.shot, "source": take.source,
          "shows": [formatTime(min(times)), formatTime(max(times))],
          "usableRanges": [[formatTime(usable.start), formatTime(usable.end)] for usable in source.usableRanges]})
  lengths = sorted((entry.length, entry.shot) for _, entry in checked)
  ofLength = lambda frames: {"frames": frames, "shots": [shot for length, shot in lengths if length == frames]}
  conform = [(source, conformOf(timeline, context.source(source))) for source in sorted(shown)]
  song = context.song()
  return {"frames": timeline.length, "seconds": formatTime(timeline.timeOf(timeline.length)),
    "hasSong": song is not None,
    "beatMap": song.beatMap.standing if song is not None and song.beatMap is not None else None,
    "firstFrame": first, "lastFrame": None if end is None else end - 1,
    "gaps": [{"firstFrame": max(piece.first, first), "lastFrame": min(piece.end, end) - 1,
      "frames": min(piece.end, end) - max(piece.first, first)} for piece in inStretch if not piece.layers],
    "hidden": hiddenParts([entry for _, entry in checked], pieces),
    "layered": [{"firstFrame": max(piece.first, first), "lastFrame": min(piece.end, end) - 1, "shots": piece.shots,
      "blends": [layers.blend(entry) for entry in piece.entries]} for piece in shownStretches(inStretch)
      if len(piece.layers) > 1],
    "unseen": unseenParts(layers, [entry for _, entry in checked]),
    "blendedOntoBlack": blendedOntoBlack(layers, inStretch, first, end),
    "masked": maskedOf(timeline, [entry for _, entry in checked]),
    "titles": titlesOf(context, timeline, [entry for _, entry in checked]),
    "sound": soundOf(context, timeline, first, end),
    "coloured": [{"shot": entry.shot, "track": track.name, "isAdjustment": entry.isAdjustment,
      "hasOwnColour": not isNeutral(entry.colour), "hasTrackColour": not isNeutral(track.colour)}
      for track, entry in checked if entry.isAdjustment or not isNeutral(entry.colour) or not isNeutral(track.colour)],
    "looks": looksOf(timeline, checked), "outputs": [] if first is None else outputsOf(context, layers, timeline, first, end, inStretch),
    "keyframesOutsideTheirShot": strayKeyframes([entry for _, entry in checked]), "sourceProblems": problems,
    "nested": nested,
    "mediaProblems": mediaProblems(context, within | {take.source for _, entry in checked for take in entry.takes}
      | {entry.transition.pattern for _, entry in checked if entry.transition is not None and entry.transition.pattern},
      [colour.lut for colour in gradesAnd(context, [*(entry.colour for _, entry in checked),
        *(track.colour for track in timeline.tracks)]) if colour.lut is not None]),
    "flaggedFrames": flagged, "sourcesNotAnalysed": sorted(notAnalysed), "outsideUsableRanges": outsideUsable,
    "retimed": retimedOf(context, timeline, [entry for _, entry in checked]),
    "transitions": transitionsOf(context, layers, timeline, [entry for _, entry in checked]),
    "doubledJoins": [] if end is None else cutJoins.doubledJoins(context, layers, timeline, first, end),
    "cuts": cutsOf(timeline, changes, song), "reuse": reuseOf(layers, timeline, shown, {entry.shot for _, entry in checked}),
    "shotLengths": {"shortest": ofLength(lengths[0][0]), "longest": ofLength(lengths[-1][0]),
      "median": formatTime(Fraction(statistics.median(length for length, _ in lengths)))} if lengths else None,
    "conform": [{"source": source, "differences": differences} for source, differences in conform if differences],
    "cutsFollowing": len(following),
    "nextFirstFrame": following[0].frame if following else None}
