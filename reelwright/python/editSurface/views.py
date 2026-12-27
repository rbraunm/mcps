"""The views of pictures: of the cut, of its shots, of its sources and of its sound."""
import hashlib
import os
from typing import Literal

from editSurface.registry import Exact, Rectangle, view
from videoEdit import colourReview, cutJoins, cutReview, lookReview, songPictures, sourceFrames, sourceLibrary, sourceMattes, sourceMotion, stabilizeReview
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder
from videoEdit.timelineModel import loadTimeline, tried


def whole(region):
  """A region in whole pixels, as pictures of the cut take it."""
  if region is not None and any(side.denominator != 1 for side in region):
    raise ProjectError("a region is given in whole pixels of the timeline's frame")
  return None if region is None else [int(side) for side in region]


def after(lastFrame):
  return None if lastFrame is None else lastFrame + 1


@view("shots", "look see grab screenshot still native full size grid region close")
def frame(project, timeline: str, at: int | None = None, time: Exact | None = None, width: int | None = None, grid: int | None = None,
    region: Rectangle | None = None):
  """One frame of the cut as it renders, at its own size unless width says less. at: its number, or time in seconds. grid: lines
  every so many pixels of the timeline's frame, numbered, to read a place off. region: [left, top, width, height], that part
  alone at the frame's own pixels: how a mask's edge, a paint-out or a key is judged."""
  return cutReview.grabCutFrame(project, timeline, time, at, width, grid, whole(region))


@view("shots", "consecutive frames glitch flicker step through sequence")
def strip(project, timeline: str, frames: list[int] | None = None, at: int | None = None, shot: int | None = None, before: int = 4, after: int = 4,
    step: int | None = None, columns: int | None = None, tileWidth: int = 320, grid: int | None = None, region: Rectangle | None = None, output: str | None = None):
  """Frames of the cut side by side: any list of frames; or those about the frame at (before, after, every step-th); or all through
  one shot, at most twelve unless step says otherwise. region: that part of each, close. output: each frame beside that
  output's, with the window drawn: how a reframe is timed."""
  cut = loadTimeline(project.folder, timeline)
  if (frames is not None) + (at is not None) + (shot is not None) != 1:
    raise ProjectError("a strip shows frames, a list; or the frames about at; or those of shot: give one")
  if frames is None:
    isAbout = at is not None
    return cutReview.cutFrameStrip(project, timeline, None, at, before if isAbout else None, after if isAbout else None, tileWidth, step, columns, grid,
      whole(region), shot, output)
  if output is not None:
    raise ProjectError("output goes with at or shot")
  strays = [frame for frame in frames if not 0 <= frame < cut.length]
  if strays or not frames:
    raise ProjectError(f"the cut has the frames 0 to {cut.length - 1}, got {strays or 'none'}")
  name = hashlib.sha256(repr((frames, tileWidth, columns, grid, region)).encode()).hexdigest()[:12]
  return cutReview.cutPicture(project, cut, timeline, frames, tileWidth, sourceFrames.inRows(len(frames), columns or min(len(frames), 6)),
    f"frames{name}.png", grid=grid, region=whole(region))


@view("shots", "edit point junction")
def cut(project, timeline: str, shot: int, frames: int = 3, tileWidth: int = 320):
  """The cut at a shot's first frame: the frames before it and the shot's own first frames, in a row."""
  return cutReview.cutPointStrip(project, timeline, shot, frames, tileWidth)


@view("review", "all edit points")
def cuts(project, timeline: str, firstFrame: int | None = None, lastFrame: int | None = None, frames: int = 2, rows: int = 6, tileWidth: int = 240):
  """Every cut of a stretch as a row, the frames before it on the left and from it on on the right, so the cuts run down the
  middle. nextFirstFrame goes on."""
  return cutReview.cutPointSheet(project, timeline, firstFrame, after(lastFrame), frames, rows, tileWidth)


@view("review", "contact sheet overview storyboard thumbnails whole cut")
def sheet(project, timeline: str, track: str | None = None, firstFrame: int | None = None, lastFrame: int | None = None, columns: int = 6, rows: int = 5,
    tileWidth: int = 240, grid: int | None = None, output: str | None = None):
  """The cut as a contact sheet: the middle frame of every stretch over which the same shots show; with track, one of every shot of
  that track, which on a layered cut is the sheet of the pictures themselves. output: each beside that output's frame.
  nextFirstFrame goes on."""
  return cutReview.cutContactSheet(project, timeline, columns, rows, firstFrame, after(lastFrame), tileWidth, grid, track, output)


@view("layers", "what is on top composite stack isolate")
def layers(project, timeline: str, at: int | None = None, time: Exact | None = None, tileWidth: int = 320):
  """One frame taken apart: every layer that reaches the screen alone over a checkerboard, from the bottom, and the frame."""
  return cutReview.cutLayerSheet(project, timeline, time, at, tileWidth)


@view("layers", "matte edge feather")
def mask(project, timeline: str, shot: int, at: int | None = None, tileWidth: int = 480, grid: int | None = None):
  """A shot's masks on one frame, its middle one when left out: the shot with every shape's line, what the masks leave as black and
  white, the shot as it is laid on the stack, and the frame."""
  return cutReview.maskPicture(project, timeline, shot, None, at, tileWidth, grid)


@view("layers", "keyframes push in pan path transform")
def motion(project, timeline: str, shot: int, frames: int = 5, tileWidth: int = 320):
  """A shot's keyframed transform over its length: the frames of the cut, and under each the untransformed picture with the
  outline of what the frame shows of it."""
  return cutReview.shotMotionStrip(project, timeline, shot, frames, tileWidth)


@view("timing", "speed ramp source frames retime")
def shotTime(project, timeline: str, shot: int, frames: int = 6, tileWidth: int = 320):
  """What a shot shows of its source over its length, each picture with the source frame, its time and the speed there."""
  return cutReview.shotTimeStrip(project, timeline, shot, frames, tileWidth)


@view("timing", "dissolve wipe frame by frame")
def transition(project, timeline: str, shot: int, columns: int = 8, tileWidth: int = 240, firstFrame: int | None = None):
  """The transition a shot comes in by, every frame of it, with one before and one after, each with how far it has gone."""
  return cutReview.transitionStrip(project, timeline, shot, columns, tileWidth, firstFrame)


@view("timing", "match cut alignment difference")
def matchCut(project, timeline: str, shot: int, fromShot: int | None = None, tileWidth: int = 480):
  """The last frame before a cut and the first after it, laid over each other half and half, and their difference."""
  return cutReview.matchCutPicture(project, timeline, shot, fromShot, tileWidth)


@view("timing", "doubled frame hitch generated clip")
def join(project, timeline: str, shot: int, drop: int | None = None, length: Literal["hold", "ripple"] = "hold", ease: int = 0,
    inBetweens: Literal["motion", "blend", "none"] = "motion", tileWidth: int = 240):
  """The cut at a shot's start as it is, and as mendJoin with these arguments would make it, with how far the picture moves into
  each frame. Nothing is changed."""
  before, counts = loadTimeline(project.folder, timeline), []

  def mended(cut):
    made, count = cutJoins.joined(project, cut, shot, drop, length, ease, inBetweens)
    counts[:] = [count]
    return made
  change = tried(before, mended)
  return {"droppedFrames": counts[0], **cutJoins.joinPicture(project, timeline, before, change.after, shot, tileWidth)}


@view("timing", "nested sequence")
def nested(project, timeline: str, shot: int, frames: int = 5, tileWidth: int = 320):
  """A shot that shows another timeline: the frames of the cut, and under each the frame of that timeline."""
  return cutReview.nestedStrip(project, timeline, shot, frames, tileWidth)


@view("colour", "waveform vectorscope histogram parade scopes match neighbours before after")
def colour(project, timeline: str, shot: int, at: int | None = None, scopes: list[Literal["waveform", "parade", "histogram", "vectorscope"]] | None = None,
    range: int | None = None, tileWidth: int = 480):
  """A shot without and with its own colour settings between the shots before and after it, with the mean and spread of each
  channel; scopes add rows; range shows what one of its ranges of colour takes hold of."""
  return colourReview.colourPicture(project, timeline, shot, None, at, tileWidth, scopes, range)


@view("colour", "effect before after key matte grain close")
def look(project, timeline: str, shot: int, at: int | None = None, region: Rectangle | None = None, tileWidth: int = 480):
  """A frame without and with a shot's looks and its track's, a key as a matte, and close up, at the frame's own pixels, the part
  they change most, or region."""
  return lookReview.lookPicture(project, timeline, shot, None, at, tileWidth, region)


@view("layers", "steady shake camera path")
def stabilized(project, timeline: str, shot: int, tiles: int = 6, tileWidth: int = 320):
  """A shot's camera as the clip has it and as it is steadied: its path over time, frames of both under one grid, and how far it
  moves and jolts, measured."""
  stabilizeReview.requirePicture(tiles, tileWidth)
  return stabilizeReview.stabilizePicture(project, loadTimeline(project.folder, timeline), timeline, shot, tiles, tileWidth)


@view("text", "caption across its life")
def title(project, timeline: str, shot: int, frames: int = 5, tileWidth: int = 320, output: str | None = None):
  """A title across its life: before it, coming in, standing, going out and after, and under each the title alone, with what its
  letters reach to and how its lines broke; in an output's frame with output."""
  return cutReview.titleStrip(project, timeline, shot, frames, tileWidth, output)


@view("layers", "vertical version crop window aspect")
def outputs(project, timeline: str, at: int | None = None, time: Exact | None = None, outputs: list[str] | None = None, tileHeight: int = 360, grid: int | None = None):
  """One frame as every output shows it: the timeline's frame with each window drawn on it, and that frame of each output."""
  return cutReview.outputPicture(project, timeline, time, at, tileHeight, outputs, grid)


@view("sound", "waveform levels loudness audio ducking")
def mix(project, timeline: str, firstFrame: int | None = None, lastFrame: int | None = None, width: int = 1600):
  """The sound of a stretch as waveforms under one another: every sound track, the shots' own sound, the song, and the mix, each
  after its gains, with its level as a line, its peak, and the mix's loudness."""
  return cutReview.mixPicture(project, timeline, firstFrame, after(lastFrame), width)


@view("sources", "clip still logged grab")
def sourceFrame(project, source: str, at: int | None = None, time: Exact | None = None, width: int | None = None, grid: int | None = None):
  """One frame of a logged clip, by its number or its time in the clip. grid: numbered lines every so many of its pixels."""
  return sourceFrames.grabSourceFrame(project.tools, project.roots, project.folder, source, time, at, width, grid)


@view("sources", "clip overview thumbnails footage")
def sourceSheet(project, source: str, start: Exact | None = None, end: Exact | None = None, columns: int = 5, rows: int = 4, tileWidth: int = 240):
  """A logged clip as a contact sheet: frames spread evenly over it, or from start to end in seconds."""
  return sourceFrames.sourceContactSheet(project.tools, project.roots, project.folder, source, columns, rows, start, end, tileWidth)


@view("sources", "footage library all clips overview compare what is there")
def library(project, sources: list[str] | None = None, search: str = "", frames: int = 6, most: int = 10, tileWidth: int = 230):
  """Several logged clips under one another, a row each, frames spread evenly over the clip: those named, or those whose name,
  description or tags hold search, at most most of them. How footage is looked through in one picture."""
  named = sources if sources is not None else [name for name in sourceLibrary.loggedNames(project.folder) if project.source(name).kind != "audio" and any(
    search.lower() in text.lower() for text in (name, project.source(name).description, *project.source(name).tags))]
  if not named:
    raise ProjectError("no logged clip with a picture fits")
  sourceFrames.requireTileCount(frames * min(len(named), most), f"{frames} frames of {min(len(named), most)} clips")
  tiles, cells = [], []
  for row, name in enumerate(named[:most]):
    clip = sourceFrames.clipOf(project.tools, project.roots, project.folder, name)
    count = clip.frameTimes.count
    for column, frame in enumerate(dict.fromkeys((2 * place + 1) * count // (2 * frames) for place in range(frames))):
      tiles.append(sourceFrames.labelledTile(clip, frame, tileWidth, True))
      cells.append((column, row))
  picture = os.path.join(reviewFolder(project.folder, "sources"), f"library{hashlib.sha256(repr((named[:most], frames, tileWidth)).encode()).hexdigest()[:12]}.png")
  with makingDerived(project.folder):
    sourceFrames.writePicture(project.tools, tiles, cells, picture)
  return {"file": picture, "rows": named[:most], **({"notShown": named[most:]} if len(named) > most else {})}


@view("sources", "clip consecutive frames")
def sourceStrip(project, source: str, at: int | None = None, time: Exact | None = None, before: int = 4, after: int = 4, tileWidth: int = 320):
  """Consecutive frames of a logged clip about one of them: how a glitch or a cut inside a clip is looked at."""
  return sourceFrames.sourceFrameStrip(project.tools, project.roots, project.folder, source, time, at, before, after, tileWidth)


@view("sources", "takes side by side versions")
def compareSources(project, sources: list[str], at: int | None = None, time: Exact | None = None, columns: int = 4, tileWidth: int = 480):
  """The same moment of several logged clips side by side, by frame number or time."""
  return sourceFrames.compareSourceFrames(project.tools, project.roots, project.folder, sources, time, at, columns, tileWidth)


@view("sources", "tracking point plane")
def motionTrack(project, source: str, motion: str, tiles: int = 8, tileWidth: int = 240):
  """A motion track of a logged clip (trackMotion): frames with the point or the plane drawn on them, and each place close up."""
  sourceMotion.requirePicture(tiles, tileWidth)
  return sourceMotion.motionPicture(project, source, motion, tiles, tileWidth)


@view("sources", "segmentation cut out alpha")
def matte(project, source: str, matte: str, firstFrame: int | None = None, lastFrame: int | None = None, tiles: int = 8, tileWidth: int = 240):
  """A matte clip over the clip it belongs to: its line on frames of it, and what it keeps over a checkerboard."""
  sourceMattes.requirePicture(tiles, tileWidth)
  return sourceMattes.mattePicture(project, source, matte, firstFrame, lastFrame, tiles, tileWidth)


@view("song", "waveform beats bars sections")
def song(project, start: Exact | None = None, end: Exact | None = None, width: int = 1600, rows: int = 1):
  """The song's waveform with its beats, its bars and its sections, from start to end in song time."""
  return songPictures.songStrip(project.tools, project.roots, project.folder, start, end, width, rows)
