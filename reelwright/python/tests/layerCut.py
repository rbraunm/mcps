"""What the layer tests share: timelines of stills on tracks, and the composite of a piece as exact levels."""
import hashlib
import unittest
from fractions import Fraction

import numpy

from syntheticMedia import layerSide, tools
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer, Profile, renderSize
from videoEdit.engine import Scene, builtEngine
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

plain = Profile(None, False, "final", False)
# How far a level of 8 bits may lie from the level a rule gives: half a level of rounding, and what single precision adds.
rounding = 0.505
# A level of a layer of an alpha from 0 to 1 laid on the level below.
merged = lambda below, above, alpha: below * (1 - alpha) + above * alpha


class LevelTestCase(unittest.TestCase):
  def assertLevels(self, found, wanted, what=None):
    """Every level of 8 bits is what the rule gives, wanted, rounded."""
    apart = abs(numpy.asarray(found, dtype=numpy.float64) - numpy.asarray(wanted, dtype=numpy.float64))
    self.assertLessEqual(float(apart.max()), rounding, (what, numpy.argwhere(apart > rounding)[:3].tolist()))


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
  channels being red, green and blue): what the engine makes of each piece, rounded to 8 bits, every layer's frames
  proven as in a render."""
  timeline = loadTimeline(context.folder, name)
  renderer = CutRenderer(context, timeline)
  pieces, size = renderer.stretchPieces(*timeline.stretch(first, end)), renderSize(timeline, profile)
  pictures = []
  for piece in pieces:
    scene = Scene(builtEngine(), piece.frames)
    image = renderer.compositor.picture(scene, piece, size, renderer.outputOf(profile))
    levels = numpy.frombuffer(scene.carriedOut(tools, scene.pack(image, 1)), dtype=numpy.uint8)
    pictures.append(levels.reshape(piece.frames, size[1], size[0], 4)[..., :3].transpose(0, 3, 1, 2).astype(numpy.int64))
  return pieces, pictures


def proofsOf(renderer, first, end):
  """What has to be proven of the clips' frames the engine is handed for the one piece of a stretch."""
  piece, = renderer.stretchPieces(first, end)
  return [proof for stream in renderer.scene(piece, plain)[0].decoders for proof in stream.chain()[3]]


def composite(context, name, first=None, end=None, profile=plain):
  """The composite of a stretch of a timeline, its pieces one after another."""
  return numpy.concatenate(composites(context, name, first, end, profile)[1])
