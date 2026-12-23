"""Stabilizing: a shot whose camera is steadied by ffmpeg's vidstab, as data on the shot. Nothing is baked: the
shot states a run of its clip's frames and the settings, and every render steadies the clip's own frames again.

The run. A stabilized shot names the frames of its clip, firstFrame to lastFrame, that are steadied as one: the
camera's path over exactly those frames is what is smoothed, and the one zoom that hides the edges is found over
them. The shot may show any of them, at any speed, forwards or backwards, held, or as a patch of another shot: it
shows the steadied frame where it would show the clip's. So a split, a trim inwards, a slip within the run and a
patch all show the same steadied pictures, and a shot that would show a frame outside its run is refused until the
run is set again.

Detection is derived data. vidstabdetect measures, for every frame of the whole clip from its first, how the
picture moved against the frame before (the shifts of fields of the picture, with shakiness saying how large and
accuracy how many; stepsize 6 and a contrast of at least 0.25, as it has them). Its result, as text, is kept in the
project's cache (cache/stabilize) under a hash of the clip's content, its stream, the two settings, this rule and
ffmpeg's version, and is the same for every shot of the clip. Every frame it measures is first proven by the
checksum the clip was logged with. It is never a source: delete it and it is measured again.

The transform. For a piece of a render the clip's frames from the run's first to the last the piece needs are
handed to vidstabtransform, in the clip's own order and each proven by its logged checksum before the transform
touches it, with the run's part of the detection (the run's first frame counted as not having moved). The frames
the piece shows are then picked from what comes out, by their timestamps. Since the filter smooths the path and
finds the zoom over the whole run before the first frame, a steadied frame is the same picture whichever piece
asks for it and wherever the piece ends. vidstabtransform takes the camera's path as the sum of the frames' moves,
smooths it with a Gaussian kernel over smoothing frames either side (its optalgo gauss: its newer path optimizer
refuses to work without a zoom, which the edges keep does not give it; a smoothing of 0 holds the camera
where it was on the run's first frame), and moves, turns and scales each frame by the difference, sampling
bicubic.

The edges. A steadied frame is moved, so it does not cover its own frame: edges says what shows there.
  zoom   the picture is enlarged once for the whole run, by the least that hides the missing edge on all but the
         most extreme frames (vidstab's optimal static zoom), and what is still missing on those is filled by
         vidstab as under keep: no border moves in the picture, and none is black. The usual one.
  keep   no zoom: the picture keeps its size, and what a moved frame leaves uncovered is filled by vidstab from
         the picture's own edge and from the frames before (its crop keep), which smears where the camera moves.
zoom is a further enlargement in percent on top (below 0 it shrinks the picture). vidstab's black border is not
offered: on ffmpeg 9.1 it gave the same pictures as keep for moves of a few pixels, and not a black edge.

Pixels. vidstab works on the clip's stored pixels, before anything here converts them: a clip in one of the
formats it takes is handed over as it is; one in another R'G'B' format without alpha is first repacked as rgb24,
which moves no level; any other is refused, since ffmpeg would convert it by assumptions of its own.

Measured motion (stabilizeReview.py). How far a shot's picture moves from each frame to the next is measured
apart from vidstab, on the shot's own frames before and after: corner features of each frame are followed into the
next by optical flow (OpenCV), and the median of where they went is the frame's move, in pixels of the timeline's
frame."""
import hashlib
import json
import os
import re
from fractions import Fraction

from videoEdit import sourceProbe
from videoEdit.mediaTools import MediaError, decoderComplaints, pictureInput, provenFrames
from videoEdit.projectFiles import ProjectError, cacheFolderName, derivedFolder, unfinished
from videoEdit.timelineModel import Stabilize, stabilizeEdges

stabilizeRule = 1
stabilizeFolder = "stabilize"
vidstabFormats = ("yuv444p", "yuv422p", "yuv420p", "yuv411p", "yuv410p", "yuv440p", "gray", "rgb24", "bgr24")
usual = {"shakiness": 5, "accuracy": 15, "smoothing": 10, "edges": "zoom", "zoom": Fraction(0)}
edgeOptions = {"zoom": "optzoom=1:crop=keep", "keep": "optzoom=0:crop=keep"}
trfFrame = re.compile(r"\AFrame [0-9]+ ")


def repacked(tools, video):
  """The filters that bring a stream's stored pixels to a format vidstab takes without changing a level: none
  for a format it takes, a repacking for R'G'B' without alpha, and for anything else a refusal."""
  if video.pixelFormat in vidstabFormats:
    return []
  held = tools.pixelFormat(video.pixelFormat)
  if held.isRGB and not held.holdsAlpha and not held.isPalette and held.bits == 8:
    return ["format=rgb24"]
  raise ProjectError(f"the clip's pixels are {video.pixelFormat}, which vidstab does not take as they are (it takes "
    f"{', '.join(vidstabFormats)}, and R'G'B' of 8 bits without alpha repacked); ffmpeg would convert them by "
    "assumptions of its own, so the shot is not stabilized")


def escaped(path):
  """A path as a filter's option holds it."""
  return path.replace("\\", "/").replace(":", "\\:")


def detectionKey(tools, source, stabilize):
  video = source.measured.video
  return hashlib.sha256(json.dumps({"rule": stabilizeRule, "ffmpeg": tools.version, "source": source.measured.identity.sha256,
    "stream": video.stream, "shakiness": stabilize.shakiness, "accuracy": stabilize.accuracy}, sort_keys=True).encode(
    "ascii")).hexdigest()


def detection(context, source, path, frameTimes, stabilize):
  """The file that holds vidstabdetect's measure of every frame of a clip, from the project's cache or measured
  into it now: one line a frame, in the clip's order."""
  video = source.measured.video
  target = os.path.join(derivedFolder(context.folder, cacheFolderName, stabilizeFolder),
    f"{detectionKey(context.tools, source, stabilize)}.trf")
  if os.path.exists(target):
    return target
  with unfinished(target) as partial:
    chain = ",".join(["showinfo", *repacked(context.tools, video), f"vidstabdetect=result='{escaped(partial)}':"
      f"shakiness={stabilize.shakiness}:accuracy={stabilize.accuracy}:stepsize=6:mincontrast=0.25:fileformat=ascii"])
    _, report = context.tools.runFFmpeg(["-copyts", *pictureInput(path), "-map", f"0:{video.stream}", "-vf", chain,
      "-f", "null", "-"], reads=provenFrames)
    shown = [(timestamp, checksum) for _, _, timestamp, checksum in sourceProbe.shownFrames(report)]
    if shown != list(zip(frameTimes.timestamps, frameTimes.checksums)):
      raise MediaError(f"{path} does not decode to the frames it was logged with, so its motion was not measured"
        + decoderComplaints(report))
    if len(frameLines(partial)[1]) != frameTimes.count:
      raise MediaError(f"vidstabdetect measured {len(frameLines(partial)[1])} frames of {path}, which has "
        f"{frameTimes.count}")
  return target


def frameLines(path):
  """(the lines before the frames, the line of each frame) of a detection's file."""
  with open(path, encoding="ascii") as held:
    lines = held.read().splitlines()
  return [line for line in lines if not trfFrame.match(line)], [line for line in lines if trfFrame.match(line)]


def runDetection(context, source, path, frameTimes, stabilize):
  """The file that holds a run's part of a clip's detection as vidstabtransform reads it: the run's frames counted
  from 1, the first as not having moved against a frame before."""
  whole = detection(context, source, path, frameTimes, stabilize)
  target = f"{whole[:-len('.trf')]}.{stabilize.firstFrame}-{stabilize.lastFrame}.trf"
  if not os.path.exists(target):
    header, frames = frameLines(whole)
    run = frames[stabilize.firstFrame:stabilize.lastFrame + 1]
    lines = ["Frame 1 (List 0 [])", *(trfFrame.sub(f"Frame {place} ", line) for place, line in enumerate(run[1:], 2))]
    with unfinished(target) as partial:
      with open(partial, "w", encoding="ascii", newline="\n") as written:
        written.write("\n".join([*header, *lines]) + "\n")
  return target


def steadying(context, source, path, frameTimes, stabilize):
  """The filters that steady the frames of a clip's run, handed over from the run's first frame on in order."""
  options = (f"input='{escaped(runDetection(context, source, path, frameTimes, stabilize))}':smoothing={stabilize.smoothing}:"
    f"optalgo=gauss:{edgeOptions[stabilize.edges]}:zoom={float(stabilize.zoom):.6f}:interpol=bicubic")
  return [*repacked(context.tools, source.measured.video), f"vidstabtransform={options}"]


def described(stabilize):
  """What a stabilizing adds to the key of a piece its shot is in."""
  return {"rule": stabilizeRule, **stabilize.model_dump(mode="json")}


def requireRun(context, entry, source, frames):
  """Stops unless a stabilized shot's clip can be steadied and every frame the shot shows lies in its run."""
  stabilize, video = entry.stabilize, source.measured.video
  if source.kind == "still":
    raise ProjectError(f"shot {entry.shot} shows {entry.activeTake.source}, a still: one picture has no shake to take out")
  repacked(context.tools, video)
  if stabilize.lastFrame >= video.frameCount:
    raise ProjectError(f"shot {entry.shot} is stabilized over frames {stabilize.firstFrame} to {stabilize.lastFrame} of "
      f"{entry.activeTake.source}, which has frames 0 to {video.frameCount - 1}; stabilizeShot sets the run again")
  if min(frames) < stabilize.firstFrame or max(frames) > stabilize.lastFrame:
    raise ProjectError(f"shot {entry.shot} would show frames {min(frames)} to {max(frames)} of its clip, and the run "
      f"that is stabilized as one is {stabilize.firstFrame} to {stabilize.lastFrame}: the camera's path is smoothed "
      "over the run, so a frame outside it has no steadied picture; stabilizeShot sets the run again for the frames "
      "the shot now shows")


def stabilized(layers, timeline, shot, given, firstFrame, lastFrame, off):
  """Sets, changes or takes off a shot's stabilizing: given is {setting: value} of what is stated, in place of what
  the shot held or, for a shot that was not stabilized, of the usual settings; the run is firstFrame to lastFrame
  of the clip, and where neither is given the frames the shot shows now, those its transitions show of it among
  them."""
  track, entry = timeline.located(shot)
  if off:
    if entry.stabilize is None or given or firstFrame is not None or lastFrame is not None:
      raise ProjectError(f"off takes the stabilizing off a shot that has one, and goes with no setting; shot {shot} "
        + ("has none" if entry.stabilize is None else "was given settings as well"))
    entry.stabilize = None
    return timeline
  if timeline.isSoundTrack(track) or entry.activeTake.source is None:
    raise ProjectError(f"shot {shot} shows no logged clip to stabilize")
  held = entry.stabilize
  entry.stabilize = None
  shown = layers.framesShown(entry, *layers.span(entry))
  run = (held.firstFrame, held.lastFrame) if held is not None and firstFrame is None and lastFrame is None else (
    min(shown) if firstFrame is None else firstFrame, max(shown) if lastFrame is None else lastFrame)
  settings = {**(usual if held is None else held.model_dump()), **given, "firstFrame": run[0], "lastFrame": run[1]}
  if settings["edges"] not in stabilizeEdges:
    raise ProjectError(f"edges is one of {list(stabilizeEdges)}, got {settings['edges']!r:.60}")
  if run[0] >= run[1]:
    raise ProjectError(f"shot {shot} shows one frame of its clip, {run[0]}: a run that is stabilized is two frames or "
      "more that follow one another")
  entry.stabilize = Stabilize.model_validate(settings)
  return timeline
