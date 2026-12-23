"""Mattes of a clip: one made here from the known outline of the marked square (movingMedia.squareFrames), as any
outside tool might make it, used as a shot's mask; and, where the optional segmentation part is installed, one made
by the model from a single point, held against the same outline."""
import importlib.util
import os
import sys
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

import numpy

import movingMedia
from layerCut import composite
from syntheticMedia import readPicture, roots, tools
from videoEdit import projectFiles, sourceLibrary, sourceMattes
from videoEdit import timelineEdits as edits
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceFrames import clipOf, provenPixels
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

frames = 24
# The least share of the square and the model's matte taken together that both cover, on every frame.
leastOverlap = 0.9
modelInstalled = all(importlib.util.find_spec(name) is not None for name in ("torch", "torchvision", "transformers"))


def squareMask(frame):
  """Whether each pixel's middle lies inside the marked square on a frame, [height, width]."""
  x, y = movingMedia.squarePath(frame)
  rows, columns = numpy.indices(movingMedia.frameSize[::-1])
  half = movingMedia.squareSide / 2
  return (numpy.abs(columns + 0.5 - x) <= half) & (numpy.abs(rows + 0.5 - y) <= half)


def setUpModule():
  global holder, context
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  drawn = [numpy.where(squareMask(frame), 255, 0).astype(numpy.uint8) for frame in range(frames)]
  clips = movingMedia.movingProject(holder.name, square=movingMedia.squareFrames(frames), drawn=drawn, short=drawn[:5])
  for name, path in clips.items():
    sourceLibrary.logSource(tools, roots, holder.name, path, name, False)
  context = ProjectContext(tools, roots, holder.name)


def tearDownModule():
  holder.cleanup()


def masked(name, matte):
  """A timeline of the clip's size: white below (shot 1), the square's clip over it (shot 2) with a clip as its
  matte."""
  createTimeline(holder.name, name, Fraction(24), *movingMedia.frameSize, 0)
  def laid(cut):
    for track in ("V1", "V2"):
      edits.addTrack(cut, track)
    edits.placeShot(cut, "V1", 0, frames, edits.newTake("a", None, Fraction(0), False, fill="#FFFFFF"), Fraction(1), "place",
      "track")
    edits.placeShot(cut, "V2", 0, frames, edits.newTake("a", "square", Fraction(0), False), Fraction(1), "place", "track")
    return edits.matteFromSource(cut, 2, None, matte, None, False, "add")
  changeTimeline(holder.name, name, laid)
  return loadTimeline(holder.name, name)


class OutsideMatteTests(unittest.TestCase):
  def testAClipMadeElsewhereIsLaidAsAShotThatIsNotSeenAndCutsItsShotOutFrameForFrame(self):
    cut = masked("outside", "drawn")
    matte = cut.located(3)[1]
    self.assertEqual((cut.located(2)[1].masks[0].matteShot, [track.name for track in cut.tracks], matte.opacity,
      matte.takes[0].source, matte.start, matte.length), (3, ["V1", "V2", "patch1"], Fraction(0), "drawn", 0, frames))
    shown = composite(context, "outside")
    clip = numpy.array(movingMedia.squareFrames(frames))
    for frame in (0, 11, 23):
      inside = squareMask(frame)
      # Well inside the square the clip shows, well outside it the white below; the matte's edge lies between.
      x, y = (round(number) for number in movingMedia.squarePath(frame))
      self.assertTrue((shown[frame, 0][y - 12:y + 12, x - 12:x + 12] == clip[frame][y - 12:y + 12, x - 12:x + 12]).all(), frame)
      far = ~numpy.pad(inside, 2)[2:-2, 2:-2] & ~numpy.roll(inside, 2, 0) & ~numpy.roll(inside, -2, 0) & ~numpy.roll(
        inside, 2, 1) & ~numpy.roll(inside, -2, 1)
      self.assertEqual(int(shown[frame, 0][far].min()), 255, frame)

  def testAMatteOfOtherFramesThanItsClipIsRefusedAndThePictureShowsAMatteOverItsClip(self):
    with self.assertRaisesRegex(ProjectError, "short has 5 frames of 240x160 at 24 a second, and square has 24 of "
        "240x160 at 24: a matte of a clip has its frames one for one"):
      sourceMattes.mattePicture(context, "square", "short", None, None, 4, 120)
    shown = sourceMattes.mattePicture(context, "square", "drawn", 2, 20, 4, 120)
    width, height, _ = readPicture(shown["file"])
    # The square covers 32 by 32 of 240 by 160 pixels.
    self.assertEqual(([tile["frame"] for tile in shown["tiles"]], width, height), ([2, 8, 14, 20], 4 * 120, 80 + 20 + 80))
    for tile in shown["tiles"]:
      self.assertAlmostEqual(tile["shareOfThePicture"], 32 * 32 / (240 * 160), delta=0.004)

  def testWithoutThePackagesTheToolStopsWithTheLineThatInstallsThem(self):
    with mock.patch.dict(sys.modules, {"torch": None}):
      with self.assertRaisesRegex(ProjectError, "need PyTorch, torchvision and transformers, which are an optional part "
          r"of this server and are not installed .*: \.venv\\Scripts\\python\.exe -m pip install --only-binary=:all: "
          r"--index-url https://download\.pytorch\.org/whl/cu135 --extra-index-url https://pypi\.org/simple -e "
          r'"\.\[segmentation\]"'):
        sourceMattes.segmenter(tools)


@unittest.skipUnless(modelInstalled, "the optional segmentation part (PyTorch, torchvision, transformers) is not installed")
class ModelTests(unittest.TestCase):
  def testOnePointOnTheSquareGivesAMatteThatCoversTheSquareOnEveryFrameFollowed(self):
    x, y = movingMedia.squarePath(10)
    entry, told = sourceMattes.segmentSource(context, "square", "byModel", 10, [[Fraction(round(x)), Fraction(round(y))]],
      [], None, 3, 20, "tiny", False)
    self.assertEqual((told["firstFrame"], told["lastFrame"], told["framesWithoutTheThing"], entry.tags,
      entry.file.path, entry.measured.video.frameCount, entry.measured.video.pixelFormat), (3, 20, [], ["matte"],
      "mattes/byModel.mkv", frames, "gray"))
    self.assertIn(f"matte of square by facebook/sam2.1-hiera-tiny: frame 10, points [['{round(x)}', '{round(y)}']]",
      entry.description)
    matte = clipOf(tools, roots, holder.name, "byModel")
    overlaps = {}
    for index, pixels in provenPixels(tools, matte, list(range(frames))):
      found, truth = pixels[:, :, 0] >= 128, squareMask(index)
      overlaps[index] = (found & truth).sum() / (found | truth).sum() if found.any() else 0.0
    self.assertGreater(min(overlaps[index] for index in range(3, 21)), leastOverlap)
    # Outside the frames it was followed over the matte is black.
    self.assertEqual([overlaps[index] for index in (0, 1, 2, 21, 22, 23)], [0.0] * 6)
    # As a shot's matte it cuts the square out over the white below.
    masked("model", "byModel")
    shown = composite(context, "model")
    x, y = (round(number) for number in movingMedia.squarePath(12))
    clip = movingMedia.squareFrames(13)[12]
    self.assertTrue((shown[12, 0][y - 10:y + 10, x - 10:x + 10] == clip[y - 10:y + 10, x - 10:x + 10]).all())
    self.assertEqual(int(shown[12, 0][:20, :20].min()), 255)
    with self.assertRaisesRegex(ProjectError, "a source named byModel is already logged; a matte takes a name of its own"):
      sourceMattes.segmentSource(context, "square", "byModel", 10, [[Fraction(60), Fraction(80)]], [], None, None, None,
        "tiny", False)


if __name__ == "__main__":
  unittest.main()
