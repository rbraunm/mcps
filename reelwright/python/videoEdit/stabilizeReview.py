"""A shot's motion measured and shown, before and after its stabilizing (shotStabilizing.py has the rule)."""
import os
import tempfile

import cv2
import numpy

from videoEdit import sourceMotion
from videoEdit.cutLayers import fittedBox
from videoEdit.cutRender import CutRenderer, Graph
from videoEdit.mediaTools import provenFrames
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder

measuredWidth = 480
mostMeasuredFrames = 2000


def shotPixels(renderer, entry, first, end, size):
  """A shot's own picture, before its transform, on the timeline's frames first to end - 1, as [frame, row, column,
  3] of red, green and blue at a size: what the compiler's chain of the shot puts out, its frames proven."""
  graph = Graph()
  chain = renderer.sourceChain(graph, entry, first, end, size, False)
  with tempfile.TemporaryDirectory() as folder, graph.onDisk() as inputs:
    written = os.path.join(folder, "read.txt")
    with open(written, "w", encoding="utf-8", newline="\n") as graphFile:
      graphFile.write(f"{chain},format=rgb24[read]")
    output, report = renderer.tools.runFFmpeg([*inputs, "-/filter_complex", written, "-map", "[read]", "-an", "-frames:v",
      str(end - first), "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], reads=provenFrames)
  graph.check(report)
  return numpy.frombuffer(output, dtype=numpy.uint8).reshape(end - first, size[1], size[0], 3)


def moves(pictures, perPixel):
  """How far each picture of a row lies from the one before it, [n - 1, 2] across and down, in units of which
  perPixel make one pixel of the pictures: the median of where up to 300 corner features of the earlier picture
  are found in the later one by optical flow, those kept that come back to within a pixel."""
  found = []
  greys = [sourceMotion.brightness(picture) for picture in pictures]
  for before, after in zip(greys, greys[1:]):
    features = cv2.goodFeaturesToTrack(before, maxCorners=300, qualityLevel=0.01, minDistance=8)
    if features is None or len(features) < 8:
      raise ProjectError("the shot's picture holds too few corners to measure its motion by (fewer than 8 on a frame)")
    features = features.reshape(-1, 2).astype(numpy.float64)
    moved, there = sourceMotion.flow(before, after, features, 21)
    back, returned = sourceMotion.flow(after, before, moved, 21, features)
    kept = there & returned & (numpy.hypot(*(back - features).T) <= 1)
    if kept.sum() < 8:
      raise ProjectError("fewer than 8 of the picture's corners could be followed from one frame to the next, so its "
        "motion was not measured")
    found.append(numpy.median(moved[kept] - features[kept], axis=0) * perPixel)
  return numpy.array(found)


def summed(found):
  """A shot's measured motion in short: the mean and the largest distance a frame lies from the one before, and
  the mean change of that move from one frame to the next, which is what a shake is and an even pan is not."""
  far = numpy.hypot(*found.T)
  jolts = numpy.hypot(*numpy.diff(found, axis=0).T) if len(found) > 1 else numpy.zeros(1)
  return {"meanMove": round(float(far.mean()), 3), "largestMove": round(float(far.max()), 3),
    "meanJolt": round(float(jolts.mean()), 3), "largestJolt": round(float(jolts.max()), 3)}


graphHeight, graphMargin = 200, 40
beforeColour, afterColour, gridColour = (80, 80, 255), (90, 220, 90), (0, 220, 255)


def pathGraph(width, paths):
  """A picture of the camera's path, the sum of the frames' moves, across and down, for each of the named rows of
  moves: frames run to the right, pixels up and down about the first frame's place."""
  picture = numpy.zeros((2 * graphHeight, width, 3), dtype=numpy.uint8)
  summedPaths = {name: numpy.vstack([[0, 0], numpy.cumsum(found, axis=0)]) for name, (found, _) in paths.items()}
  reach = max(1.0, max(float(numpy.abs(path).max()) for path in summedPaths.values()))
  count = max(len(path) for path in summedPaths.values())
  for axis, word in enumerate(("across", "down")):
    top = axis * graphHeight
    middle = top + graphHeight // 2
    cv2.line(picture, (graphMargin, middle), (width - 4, middle), (70, 70, 70), 1)
    cv2.putText(picture, f"path {word}, pixels: +/-{reach:.1f}", (graphMargin, top + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
      (255, 255, 255), 1, cv2.LINE_AA)
    for name, (_, colour) in paths.items():
      path = summedPaths[name][:, axis]
      points = [(graphMargin + round(place * (width - graphMargin - 5) / max(1, count - 1)),
        middle - round(float(level) / reach * (graphHeight // 2 - 20))) for place, level in enumerate(path)]
      cv2.polylines(picture, [numpy.array(points, dtype=numpy.int32)], False, colour, 1, cv2.LINE_AA)
  for place, (name, (_, colour)) in enumerate(paths.items()):
    cv2.putText(picture, name, (width - 90, 14 + 16 * place), cv2.FONT_HERSHEY_SIMPLEX, 0.45, colour, 1, cv2.LINE_AA)
  return picture


def ruled(picture):
  """A picture under a fixed grid: a line every eighth of its width and height, so that what stands still stays on
  its lines from tile to tile."""
  drawn = cv2.cvtColor(picture, cv2.COLOR_RGB2BGR)
  height, width = drawn.shape[:2]
  for part in range(1, 8):
    cv2.line(drawn, (part * width // 8, 0), (part * width // 8, height - 1), gridColour, 1)
    cv2.line(drawn, (0, part * height // 8), (width - 1, part * height // 8), gridColour, 1)
  return drawn


def motionOf(renderer, entry, timeline):
  """(a shot's own pictures on its frames at the width measured, how far each lies from the one before)."""
  if entry.length > mostMeasuredFrames:
    raise ProjectError(f"a shot's motion is measured over at most {mostMeasuredFrames} frames, and shot {entry.shot} has "
      f"{entry.length}")
  shown = renderer.context.shownSize(entry.activeTake)
  width = min(measuredWidth, shown[0] - shown[0] % 2)
  size = (width, max(2, 2 * round(shown[1] * width / shown[0] / 2)))
  pictures = shotPixels(renderer, entry, entry.start, entry.end, size)
  box = fittedBox(shown, (timeline.width, timeline.height))
  return pictures, moves(pictures, box[0] / size[0])


def requirePicture(tiles, tileWidth):
  if not 2 <= tiles <= 12 or not 64 <= tileWidth <= 960:
    raise ProjectError(f"a picture of a stabilizing has 2 to 12 tiles, 64 to 960 pixels wide, got {tiles} of {tileWidth}")


def stabilizePicture(context, timeline, name, shot, tiles, tileWidth):
  """A shot's motion before and after its stabilizing, measured and as one picture: on top the camera's path
  across and down over the shot's frames, as it is in the clip (red) and steadied (green); under it frames spread
  over the shot, each as the clip has it and under that steadied, every tile under the same fixed grid. A shot
  that is not stabilized is measured and shown as it is."""
  _, entry = timeline.located(shot)
  requirePicture(tiles, tileWidth)
  if entry.length < 2 or entry.activeTake.source is None:
    raise ProjectError(f"shot {shot} is measured from one frame to the next of a logged clip: it has {entry.length} "
      "frame" + ("" if entry.length == 1 else "s") + ("" if entry.activeTake.source is not None else " and shows no clip"))
  renderer = CutRenderer(context, timeline)
  rows = {}
  with makingDerived(context.folder):
    rows["as it is"] = (*motionOf(renderer, entry.model_copy(update={"stabilize": None}), timeline), beforeColour)
    if entry.stabilize is not None:
      rows["stabilized"] = (*motionOf(renderer, entry, timeline), afterColour)
    frames = sourceMotion.spread(0, entry.length - 1, tiles)
    made = []
    for word, (pictures, found, colour) in rows.items():
      for frame in frames:
        tile = cv2.resize(ruled(pictures[frame]), (tileWidth, max(2, round(pictures.shape[1] * tileWidth / pictures.shape[2]))),
          interpolation=cv2.INTER_AREA)
        far = "first frame" if frame == 0 else f"moved {float(numpy.hypot(*found[frame - 1])):.2f} px"
        made.append(sourceMotion.labelled(tile, [f"{word} f{entry.start + frame}", far], colour))
    sheet = sourceMotion.tiled(made, len(frames))
    graph = pathGraph(sheet.shape[1], {word: (found, colour) for word, (_, found, colour) in rows.items()})
    picture = os.path.join(reviewFolder(context.folder, "cut", name), f"stabilize{shot:04d}-{len(frames)}w{tileWidth}.png")
    sourceMotion.writePNG(numpy.vstack([graph, sheet]), picture)
  return {"file": picture, "width": int(sheet.shape[1]), "height": int(sheet.shape[0] + graph.shape[0]),
    "frames": [entry.start + frame for frame in frames], "unit": "pixels of the timeline's frame, from one frame to the next",
    "motion": {("asItIs" if word == "as it is" else word): summed(found) for word, (_, found, _) in rows.items()}}
