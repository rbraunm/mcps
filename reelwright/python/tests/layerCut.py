"""What the layer tests share: timelines of stills on tracks, and the composite of a piece as exact levels."""
import hashlib
import os
import tempfile
from fractions import Fraction

import numpy

from syntheticMedia import layerSide, tools
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer, Profile
from videoEdit.mediaTools import provenFrames
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

plain = Profile(None, False, "final", False)


def timelineOf(test, suffix=""):
  """A timeline's name of a test's own: its class and the start of its name's hash, since a test's whole name is
  longer than a name may be."""
  return f"{type(test).__name__}.{hashlib.sha256(test._testMethodName.encode('ascii')).hexdigest()[:12]}{suffix}"


def build(project, placed, name="main", size=(layerSide, layerSide), frameRate="30"):
  """Writes a timeline holding the given shots, each (track, first frame, length, source), numbered in that order;
  the tracks are layers from the bottom in the order they first appear."""
  createTimeline(project, name, Fraction(frameRate), size[0], size[1], 0)
  for track in dict.fromkeys(shot[0] for shot in placed):
    changeTimeline(project, name, lambda cut: edits.addTrack(cut, track))
  for track, start, length, source in placed:
    changeTimeline(project, name, lambda cut: edits.placeShot(cut, track, start, length,
      edits.newTake("a", source, Fraction(0), False), Fraction(1), "place", "track"))


def keyed(project, name, value, keys, shot=None, track=None):
  """Sets keyframes (frame, value, interpolation) of a value of a shot or a track."""
  for frame, level, interpolation in keys:
    changeTimeline(project, name, lambda cut: edits.setKeyframe(cut, shot, track, value, frame, Fraction(level),
      interpolation, None))


def composites(context, name, first=None, end=None, profile=plain):
  """(the pieces of a stretch of a timeline, the composite of each as levels [frame, channel, row, column], the
  channels being red, green and blue): what the compiler's graph of each piece puts out before it is encoded, every
  layer's frames proven as in a render."""
  timeline = loadTimeline(context.folder, name)
  renderer = CutRenderer(context, timeline)
  pieces = renderer.stretchPieces(*timeline.stretch(first, end))
  pictures = []
  for piece in pieces:
    compiled = renderer.compiled(piece, profile)
    width, height = compiled.size
    with tempfile.TemporaryDirectory() as folder:
      graph = os.path.join(folder, "graph.txt")
      with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
        graphFile.write(";\n".join(compiled.chains))
      with compiled.graph.onDisk() as inputs:
        output, report = tools.runFFmpeg([*inputs, "-/filter_complex", graph, "-map", "[composite]", "-frames:v",
          str(piece.frames), "-f", "rawvideo", "-pix_fmt", "gbrp", "-"], reads=provenFrames)
    compiled.check(report)
    planes = numpy.frombuffer(output, dtype=numpy.uint8).reshape(piece.frames, 3, height, width).astype(numpy.int64)
    pictures.append(planes[:, [2, 0, 1]])
  return pieces, pictures


def composite(context, name, first=None, end=None, profile=plain):
  """The composite of a stretch of a timeline, its pieces one after another."""
  return numpy.concatenate(composites(context, name, first, end, profile)[1])
