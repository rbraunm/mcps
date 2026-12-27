"""The cut through the engine: that a frame is the same to the last bit however the cut is parted and in whatever order its
parts are made, that a plain piece ffmpeg makes alone looks as the engine would make it, what the light of a layer
decides, and the reference pictures of the colour contract in the README, worked out here in double precision."""
import os
import random
import shutil
import tempfile
import unittest
from fractions import Fraction

import numpy

from layerCut import LevelTestCase, build, composite, keyed, plain, timelineOf
from standardCut import build as buildClips
from syntheticMedia import layerProject, roots, runFFmpeg, tools
from videoEdit import cutReview, projectFiles, sourceLibrary
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer, renderSize
from videoEdit.engine import Scene, builtEngine
from videoEdit.projectContext import ProjectContext
from videoEdit.timelineModel import changeTimeline, loadTimeline

side = 64
# The transparent pixels of clearRed are red and those around its opaque blue middle: what an unmultiplied mean would let
# into its edge.
clearRed = lambda x, y: (0, 0, 255, 255) if 16 <= x < 48 and 16 <= y < 48 else (255, 0, 0, 0)


def setUpModule():
  global holder
  holder, _ = layerProject(roots, plain="plain.mp4", late="late.mkv", alpha="alpha.mov", ramp="ramp.png", white="white.png",
    blue="blue.png", window="window.png")
  path = os.path.join(holder.name, "media", "clearRed.png")
  with tempfile.TemporaryDirectory() as folder:
    raw = os.path.join(folder, "clear.rgba")
    numpy.array([[clearRed(x, y) for x in range(side)] for y in range(side)], dtype=numpy.uint8).tofile(raw)
    runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgba", "-video_size", f"{side}x{side}", "-i", raw, "-frames:v", "1", "-y", path])
  sourceLibrary.logSource(tools, roots, holder.name, path, "clearRed", False)


def tearDownModule():
  holder.cleanup()


class EngineTestCase(LevelTestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def rendering(self, name):
    return CutRenderer(self.context(), loadTimeline(self.project, name))

  def deep(self, renderer, first, end, profile=plain):
    """The frames of a stretch, piece by piece, as the engine hands them to the encoder, at 16 bits a channel."""
    size, found = renderSize(renderer.timeline, profile), []
    for piece in renderer.stretchPieces(first, end):
      scene = Scene(builtEngine(), piece.frames)
      image = renderer.compositor.picture(scene, piece, size)
      found += list(numpy.frombuffer(scene.carriedOut(tools, scene.pack(image, 0)), dtype=numpy.uint16).reshape(piece.frames, -1))
    return found


class SameFrameTests(EngineTestCase):
  def everything(self):
    """A timeline whose shots do all a layer can do, much of it changing on every frame."""
    name = timelineOf(self)
    buildClips(self.project, [("V1", 0, 40, "plain", "0", "1"), ("V1", 40, 30, "late", "1", "1"), ("V2", 5, 50, "alpha", "0", "1/2"),
      ("V3", 10, 50, "window", "0", "1")], name=name)
    self.edit(name, lambda cut: edits.setTransition(cut, 2, "crossfade", 10, "centred", "easeInOut", None, None, None, None))
    self.edit(name, lambda cut: edits.setLook(cut, 3, None, "blur", {"amount": Fraction(1)}, False))
    keyed(self.project, name, "blur", [(0, 0, "linear"), (20, 0, "linear"), (40, "13.7", "linear")], shot=3)
    self.edit(name, lambda cut: edits.setLook(cut, None, "V1", "glow", {"amount": Fraction(1), "radius": Fraction(2)}, False))
    keyed(self.project, name, "glow.radius", [(0, 2, "linear"), (69, 21, "linear")], track="V1")
    self.edit(name, lambda cut: edits.setLook(cut, None, "V1", "grain", {"amount": Fraction(5)}, False))
    self.edit(name, lambda cut: edits.setLook(cut, 4, None, "sharpen", {"amount": Fraction(2)}, False))
    for value, keys in (("scale", [(0, 1, "linear"), (49, "3.3", "easeIn")]), ("rotation", [(0, 0, "linear"), (49, 35, "linear")]),
        ("positionX", [(0, 0, "linear"), (49, "22.3", "easeOut")]), ("opacity", [(0, 0, "linear"), (30, 1, "linear")])):
      keyed(self.project, name, value, keys, shot=4)
    self.edit(name, lambda cut: edits.setMask(cut, 4, None, edits.newMask("ellipse", "add", False, "picture", Fraction(9),
      [Fraction(96), Fraction(54)], [Fraction(80), Fraction(70)], None, None, None, None, None)))
    keyed(self.project, name, "mask1.centreX", [(0, 80, "linear"), (49, "110.5", "linear")], shot=4)
    self.edit(name, lambda cut: edits.setColour(cut, 1, None, {"exposure": Fraction(1, 2)}, {}, None, False))
    keyed(self.project, name, "saturation", [(0, "0.4", "linear"), (39, "1.7", "linear")], shot=1)
    return name

  def testAFrameIsTheSameToTheLastBitHoweverTheCutIsPartedAndInWhateverOrder(self):
    renderer = self.rendering(self.everything())
    length, order = renderer.timeline.length, random.Random(5)
    whole = self.deep(renderer, 0, length)
    cuts = sorted(order.sample(range(1, length), 11))
    stretches = list(zip([0, *cuts], [*cuts, length]))
    order.shuffle(stretches)
    for first, end in stretches:
      for frame, found in zip(range(first, end), self.deep(renderer, first, end)):
        self.assertTrue((found == whole[frame]).all(), (first, end, frame, int(abs(found.astype(int) - whole[frame]).max())))

  def testARenderOverACacheThatIsPartlyFromBeforeAnEditIsTheRenderFromNothing(self):
    name = self.everything()
    cutReview.renderCut(self.context(), name, None, None, None)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, None, "V1", "opacity", Fraction(4, 5)))
    keyed(self.project, name, "scale", [(25, 2, "linear")], shot=4)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, None, "V1", "opacity", Fraction(1)))
    over = cutReview.renderCut(self.context(), name, None, None, None)
    self.assertTrue(0 < over["piecesRendered"] < len(self.rendering(name).stretchPieces(0, 70)), over["piecesRendered"])
    frames = lambda result: runFFmpeg(["-i", result["file"], "-map", "0:v", "-f", "framemd5", "-"])
    held = frames(over)
    shutil.rmtree(os.path.join(self.project, "cache", "pieces"))
    self.assertEqual(frames(cutReview.renderCut(self.context(), name, None, None, None)), held)


class PlainTests(EngineTestCase):
  def testAPlainPieceLooksAsTheEngineMakesItToWithinALevel(self):
    """The frames of a clip pass from a piece ffmpeg makes alone into one the engine makes, as where a fade begins: the two
    may not be told apart. Compared are the brightness and the colour as they are stored, before encoding."""
    name = timelineOf(self)
    buildClips(self.project, [("V1", 0, 6, "plain", "1", "1")], name=name)
    renderer = self.rendering(name)
    piece, = renderer.stretchPieces(0, 6)
    with tempfile.TemporaryDirectory() as folder:
      planes = []
      for isPlain in (True, False):
        made = CutRenderer(self.context(), renderer.timeline)
        made.encodingOf = lambda profile: (("-c:v", "ffv1"), "yuv420p")
        if not isPlain:
          made.isPlain = lambda piece, profile: False
        path = os.path.join(folder, f"{isPlain}.mkv")
        self.assertEqual(renderer.isPlain(piece, plain), True)
        made.makePiece(piece, plain, path)
        planes.append(numpy.frombuffer(runFFmpeg(["-i", path, "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]), dtype=numpy.uint8))
    apart = abs(planes[0].astype(int) - planes[1])
    self.assertEqual(len(planes[0]), 6 * 192 * 108 * 3 // 2)
    self.assertLess(float(apart.mean()), 0.3)
    self.assertLessEqual(float(numpy.quantile(apart, 0.99)), 2)


class ContractTests(EngineTestCase):
  """The README's "Colour and alpha in a composite", clause by clause."""
  light = staticmethod(lambda level: (level / 255) ** 2.2)
  level = staticmethod(lambda light: 255 * light ** (1 / 2.2))

  def moved(self, source, light, suffix=""):
    """A source half a pixel to the right over blue or white, on a layer of a light."""
    name = timelineOf(self, suffix)
    build(self.project, [("V1", 0, 1, "white"), ("V2", 0, 1, source)], name)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "positionX", Fraction(1, 2)))
    self.edit(name, lambda cut: edits.setLight(cut, 2, None, light))
    return composite(self.context(), name)[0]

  def testAnEdgeTakesNoColourFromTransparentPixelsAndIsLaidOnByItsCoverage(self):
    for light in ("linear", "display"):
      found = self.moved("clearRed", light, light)
      # Column 16 is half covered by blue: it is the mean of blue and the white below, of levels as shown, and holds
      # nothing of the red that lies unseen beside it.
      self.assertLevels(found[:, 32, 14:19], [[255, 255, 127.5, 0, 0], [255, 255, 127.5, 0, 0], [255] * 5], light)

  def testResamplingMeansLightOrLevelsAsTheLayerItsTrackOrTheProjectSays(self):
    ramp = numpy.array([4 * x for x in range(side)], dtype=float)
    meaned = {"display": (ramp[:-1] + ramp[1:]) / 2, "linear": self.level((self.light(ramp[:-1]) + self.light(ramp[1:])) / 2)}
    self.assertGreater(float(abs(meaned["linear"] - meaned["display"]).max()), 0.5)
    for light in ("linear", "display"):
      self.assertLevels(self.moved("ramp", light, light)[0, 9, 1:], meaned[light], light)
    # A shot that states nothing takes its track's, and a track that states nothing the project's, linear in a new one.
    name = timelineOf(self, "linear")
    self.edit(name, lambda cut: edits.setLight(cut, 2, None, None))
    self.edit(name, lambda cut: edits.setLight(cut, None, "V2", "display"))
    self.assertLevels(composite(self.context(), name)[0, 0, 9, 1:], meaned["display"])
    self.edit(name, lambda cut: edits.setLight(cut, None, "V2", None))
    self.assertEqual(projectFiles.projectLight(self.project), "linear")
    self.assertLevels(composite(self.context(), name)[0, 0, 9, 1:], meaned["linear"])

  def testOpacityFadesAndNamedBlendModesWorkOnLevelsWhateverTheLight(self):
    name = timelineOf(self)
    build(self.project, [("V1", 0, 1, "ramp"), ("V2", 0, 1, "white"), ("V3", 0, 1, "ramp")], name)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(1, 4)))
    self.edit(name, lambda cut: edits.setBlend(cut, 3, None, "multiply"))
    ramp = numpy.array([[4 * x for x in range(side)]] * side)
    self.assertLevels(composite(self.context(), name)[0, 0], (0.75 * ramp + 0.25 * 255) * ramp / 255)

  def testATimelineShownAsAClipIsLaidOnAsItsOwnPicture(self):
    """A group: what lies in it is composited first, on black, and the whole is then faded, which is not the same as each
    of its layers faded."""
    inner, name = timelineOf(self, "inner"), timelineOf(self)
    build(self.project, [("V1", 0, 1, "ramp"), ("V2", 0, 1, "window")], inner)
    self.edit(inner, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(1, 2)))
    build(self.project, [("V1", 0, 1, "white")], name)
    self.edit(name, lambda cut: edits.addTrack(cut, "V2"))
    self.edit(name, lambda cut: edits.placeShot(cut, "V2", 0, 1, edits.newTake("a", None, Fraction(0), False, inner), Fraction(1),
      "place", "track"))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(1, 2)))
    scene = lambda which: self.deep(self.rendering(which), 0, 1)[0].astype(float)
    self.assertLessEqual(float(abs(scene(name) - (scene(inner) + 65535) / 2).max()), 1)

  def testWhatIsBrighterThanWhiteIsKeptUntilItLeavesAndNearlyTransparentBlackStaysBlack(self):
    """An exposure and a glow drive a picture past white and a second layer at a small opacity comes over it: levels are
    held to white by the operations that say so, and none wraps round or turns to another colour."""
    name = timelineOf(self)
    build(self.project, [("V1", 0, 1, "white"), ("V2", 0, 1, "ramp")], name)
    self.edit(name, lambda cut: edits.setLook(cut, 1, None, "glow", {"amount": Fraction(3), "threshold": Fraction(1, 10),
      "radius": Fraction(4)}, False))
    self.edit(name, lambda cut: edits.setColour(cut, 2, None, {"exposure": Fraction(-4)}, {}, None, False))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(1, 1000)))
    found = composite(self.context(), name)[0]
    self.assertEqual((int(found.min()), int(found.max())), (255, 255))
    self.edit(name, lambda cut: edits.setColour(cut, 1, None, {}, {"master": [(Fraction(0), Fraction(0)),
      (Fraction(255), Fraction(0))]}, None, False))
    self.edit(name, lambda cut: edits.setLook(cut, 1, None, "none", {}, False))
    self.assertLessEqual(int(composite(self.context(), name)[0].max()), 1)


if __name__ == "__main__":
  unittest.main()
