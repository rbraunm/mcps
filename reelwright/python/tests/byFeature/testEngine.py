"""The compositing engine by itself: that a scene is checked and refused with a reason, that a picture is the same on
every run and however its frames are parted, and every kernel against its rule worked out here in double precision and
against the same shader on the processor."""
import math
import os
import shutil
import tempfile
import unittest
from fractions import Fraction

import numpy

from syntheticMedia import runFFmpeg, tools
from videoEdit import colourFormulas, engine as engines, imageWeights, shotColour
from videoEdit.engine import Engine, Scene
from videoEdit.mediaTools import MediaError, SettingError, ownRender
from videoEdit.timelineModel import (Change, Channels, ColourRange, Curves, Wheels, neutralColour)

size = (48, 40)


def setUpModule():
  global engine, picture, layer
  engine = Engine()
  generator = numpy.random.default_rng(12)
  alpha = numpy.clip(generator.uniform(-0.2, 1.2, (size[1], size[0], 1)), 0, 1)
  picture = numpy.concatenate([generator.uniform(0, 1, (size[1], size[0], 3)), numpy.ones((size[1], size[0], 1))], axis=2)
  layer = numpy.concatenate([generator.uniform(0, 1, (size[1], size[0], 3)) * alpha, alpha], axis=2)


def imageOf(scene, pixels):
  """An array [row, column, 4] as an image of a scene."""
  held = scene.held(pixels.astype(numpy.float32))
  return scene.run("combine", (pixels.shape[1], pixels.shape[0]), {"a": held, "b": held}, size=(pixels.shape[1], pixels.shape[0]),
    how=[0, 0], numbers=[0, 0, 0, 0])


def putOut(scene, image, onProcessor=False):
  """An image of a scene as it is, [frame, row, column, 4], in single precision."""
  output = scene.carriedOut(tools, image, onProcessor=onProcessor).tobytes()
  return numpy.frombuffer(output, dtype=numpy.float32).reshape(scene.frames, image.size[1], image.size[0], 4).astype(numpy.float64)


class KernelTestCase(unittest.TestCase):
  def assertBoth(self, made, wanted, within=2e-5, frames=1):
    """What made(scene) gives on the card and on the processor is what is wanted, and nearly each other."""
    found = []
    for onProcessor in (False, True):
      scene = Scene(engine, frames)
      found.append(putOut(scene, made(scene), onProcessor))
      self.assertLess(float(numpy.abs(found[-1] - wanted).max()), within, "on the processor" if onProcessor else "on the card")
    self.assertLess(float(numpy.abs(found[0] - found[1]).max()), within)


class SceneTests(KernelTestCase):
  def testTheSameSceneGivesTheSameBytesAndAFrameIsTheSameWhateverStandsBeforeIt(self):
    def made(first, frames):
      scene = Scene(engine, frames)
      start = numpy.arange(first, first + frames)[:, None] * [[0.31, -0.12]]
      matrices = numpy.zeros((frames, 12), dtype=numpy.float32)
      matrices[:, [0, 5, 10]], matrices[:, [2, 6]] = 1, start
      image = scene.run("place", size, {"a": imageOf(scene, layer), "table": scene.changing(matrices)}, **{"from": size}, size=size,
        how=[1, 0, 0, 1], kept=[0, size[0] - 1, 0, size[1] - 1])
      return scene.carriedOut(tools, scene.pack(image, 0)).tobytes()
    whole = made(0, 9)
    self.assertEqual(made(0, 9), whole)
    frame = len(whole) // 9
    self.assertEqual(made(5, 2), whole[5 * frame:7 * frame])

  def testImagesShareBuffersOnceTheyAreReadForTheLastTime(self):
    scene = Scene(engine, 1)
    image = imageOf(scene, picture)
    for _ in range(12):
      image = scene.run("combine", size, {"a": image, "b": image}, size=size, how=[0, 0], numbers=[0.5, 0, 0, 0])
    text = scene.written(image, "none", [])
    self.assertEqual(sum(line.startswith("buffer") for line in text.splitlines()), 3)

  def testANumberAKernelDoesNotTakeOrLacksIsRefusedBeforeAnythingRuns(self):
    scene = Scene(engine, 1)
    with self.assertRaisesRegex(ValueError, r"the kernel pack takes .*; not \['much'\], and it lacks \['how'\]"):
      scene.run("pack", size, {}, size=size, much=1)
    with self.assertRaisesRegex(ValueError, "takes 4 numbers for how"):
      scene.run("pack", size, {}, size=size, how=[1, 2, 3, 4, 5])

  def testAWrongSceneIsRefusedByTheEngineWithTheLine(self):
    scene = Scene(engine, 1)
    image = imageOf(scene, picture)
    written = scene.written
    for wrong, reason in (("reelwrightScene 1", "is not the version 1 this engine reads"), ("frames 1", "puts out no frame")):
      other = {"reelwrightScene 1": "reelwrightScene 7", "frames 1": "frames 0"}[wrong]
      scene.written = lambda *arguments: written(*arguments).replace(wrong, other)
      with self.assertRaisesRegex(MediaError, reason):
        scene.carriedOut(tools, image)

  def testAPictureTheCardHasNoRoomForFailsWithTheReasonAndNothingTakesOver(self):
    scene = Scene(engine, 1)
    images = [scene.run("plane", (16384, 8192), {}, (8, 8), size=(8, 8), how=[8], numbers=[1]) for _ in range(6)]
    image = images[0]
    for other in images[1:]:
      image = scene.run("combine", (16384, 8192), {"a": image, "b": other}, (8, 8), size=(8, 8), how=[0], numbers=[0.5])
    with self.assertRaisesRegex(MediaError, "the graphics card has no memory left for this picture"):
      scene.carriedOut(tools, image)

  def streamed(self, frames, sent, checked=lambda report: None, onProcessor=False):
    """A scene of a number of frames over an ffmpeg run that sends another number of them: what it puts out."""
    class Drawn:
      key = {"drawn": sent}

      def made(self, folder, place):
        return ["-f", "lavfi", "-i", f"testsrc2=s=64x48:r=10,format=rgba,showinfo", "-frames:v", str(sent)], ownRender, checked
    scene = Scene(engine, frames)
    stored = scene.stream(4 * 64 * 48, Drawn())
    image = scene.run("unpack", (64, 48), {"bytesIn": stored}, stored=(64, 48), size=(64, 48), planes=[0, 0, 0, -1], chroma=[64, 48, 1, 1],
      kind=[3, 8, 4, 0], turn=[0], levels=[0, 255, 255, 255], matrix=[0, 0, 0, 0])
    return scene.carriedOut(tools, scene.pack(image, 1), onProcessor=onProcessor).tobytes()

  def testFramesFromAPipeArriveAsTheyWereSentAndAStreamThatEndsEarlyOrARunThatFailsIsNamed(self):
    sent = runFFmpeg(["-f", "lavfi", "-i", "testsrc2=s=64x48:r=10,format=rgba", "-frames:v", "4", "-f", "rawvideo", "-"])
    for onProcessor in (False, True):
      self.assertEqual(self.streamed(4, 4, onProcessor=onProcessor), sent)
    with self.assertRaisesRegex(MediaError, r"the compositing engine failed: the stream handle:\d+ ended on frame 3, 0 bytes into it"):
      self.streamed(5, 3)

    def refused(report):
      raise MediaError("the frames are not those asked for")
    with self.assertRaisesRegex(MediaError, "the frames are not those asked for"):
      self.streamed(2, 2, refused)

  def testAnEngineBuiltFromOtherSourcesOrNotAtAllIsNamedWithTheWayToBuildIt(self):
    with tempfile.TemporaryDirectory() as folder:
      copy = os.path.join(folder, "engine")
      shutil.copytree(engines.engineFolder, copy, ignore=shutil.ignore_patterns("*.obj", "*.cpp.obj"))
      with open(os.path.join(copy, "shaders", "blend.slang"), "a", encoding="ascii") as shader:
        shader.write("// changed\n")
      with self.assertRaisesRegex(SettingError, r"was built from other sources than lie beside it \(blend.slang\); build it"):
        Engine(copy)
      os.remove(os.path.join(copy, "built", "built.json"))
      with self.assertRaisesRegex(SettingError, "the compositing engine is not built; build it"):
        Engine(copy)


class PictureKernelTests(KernelTestCase):
  def testWeighTakesTheSumsItsTableSays(self):
    first, weights = imageWeights.scaling(size[0], 31)
    wanted = numpy.stack([sum(weight * picture[:, min(start + tap, size[0] - 1)] for tap, weight in enumerate(row)) for start, row
      in zip(first, weights)], axis=1)
    self.assertBoth(lambda scene: scene.run("weigh", (31, size[1]), {"a": imageOf(scene, picture), "table": scene.held(weights),
      "lists": scene.held(first)}, **{"from": size}, size=(31, size[1]), how=[0, weights.shape[1], 0]), wanted)

  def testGaussMeansByAGaussianAndTheEdgeGoesOn(self):
    for deviation in (0.8, 5.0):
      away = numpy.arange(-math.ceil(4 * deviation), math.ceil(4 * deviation) + 1)
      away = away[abs(away) <= 4 * deviation]
      weights = numpy.exp(-0.5 * (away / deviation) ** 2)
      wanted = sum(weight * picture[:, numpy.clip(numpy.arange(size[0]) + step, 0, size[0] - 1)] for step, weight in zip(away, weights))
      self.assertBoth(lambda scene: scene.run("gauss", size, {"a": imageOf(scene, picture)}, **{"from": size}, size=size,
        how=[0, 1], numbers=[deviation]), wanted / weights.sum())

  def testPlaceTakesTheBilinearMeanAndLetsTheEdgeFallAwayOverAPixel(self):
    columns, rows = numpy.meshgrid(numpy.arange(size[0]) + 0.5, numpy.arange(size[1]) + 0.5)
    matrix = numpy.array([[0.8, 0.3, -2.2], [-0.3, 0.9, 6.1], [0, 0, 1]])
    x, y = matrix[0, 0] * columns + matrix[0, 1] * rows + matrix[0, 2] - 0.5, matrix[1, 0] * columns + matrix[1, 1] * rows + matrix[1, 2] - 0.5
    framed = numpy.pad(layer, ((2, 2), (2, 2), (0, 0)))
    low = numpy.floor(numpy.stack([x, y])).astype(int)
    share = numpy.stack([x, y]) - low
    wanted = numpy.zeros((size[1], size[0], 4))
    for right in (0, 1):
      for down in (0, 1):
        at = [numpy.clip(low[0] + right + 2, 0, size[0] + 3), numpy.clip(low[1] + down + 2, 0, size[1] + 3)]
        wanted += ((share[0] if right else 1 - share[0]) * (share[1] if down else 1 - share[1]))[..., None] * framed[at[1], at[0]]
    table = numpy.zeros((1, 12), dtype=numpy.float32)
    table[0, :3], table[0, 4:7], table[0, 8:11] = matrix
    self.assertBoth(lambda scene: scene.run("place", size, {"a": imageOf(scene, layer), "table": scene.held(table)}, **{"from": size},
      size=size, how=[0, 0, 0, 1], kept=[0, size[0] - 1, 0, size[1] - 1]), wanted)

  def testAPictureOnWholePixelsIsCopiedBitForBit(self):
    scene = Scene(engine, 1)
    table = numpy.zeros((1, 12), dtype=numpy.float32)
    table[0, [0, 5, 10]], table[0, 2], table[0, 6] = 1, -7, 3
    found = putOut(scene, scene.run("place", size, {"a": imageOf(scene, layer), "table": scene.held(table)}, **{"from": size}, size=size,
      how=[0, 0, 0, 1], kept=[0, size[0] - 1, 0, size[1] - 1]))[0]
    self.assertEqual(found[:size[1] - 3, 7:].tolist(), layer.astype(numpy.float32)[3:, :-7].astype(numpy.float64).tolist())
    self.assertEqual((found[:, :7].any(), found[size[1] - 3:].any()), (False, False))

  def testAMeanInLightIsBrighterThanOneOfLevels(self):
    halves = numpy.zeros((2, 8, 4))
    halves[..., 3], halves[:, 4:, :3] = 1, 1
    table = numpy.zeros((1, 12), dtype=numpy.float32)
    table[0, [0, 5, 10]], table[0, 2] = 1, 0.5
    for light, level in ((0, 0.5), (1, 0.5 ** (1 / 2.2))):
      wanted = halves.copy()
      wanted[:, 3, :3] = level
      wanted[:, 7] = [0.5, 0.5, 0.5, 0.5]
      self.assertBoth(lambda scene: scene.run("place", (8, 2), {"a": imageOf(scene, halves), "table": scene.held(table)},
        **{"from": (8, 2)}, size=(8, 2), how=[light, 0, 0, 1], kept=[0, 7, 0, 1]), wanted)


class GradeTests(KernelTestCase):
  def testTheKernelOfColourSettingsIsTheFormulas(self):
    point = lambda *points: [[Fraction(into), Fraction(out)] for into, out in points]
    three = lambda *levels: Channels(**dict(zip(("red", "green", "blue"), (Fraction(str(level)) for level in levels))))
    change = Change(exposure=Fraction(1, 2), warmth=Fraction(-1), tint=Fraction(1, 3), hue=Fraction(40), saturation=Fraction(3, 2))
    settings = {
      "numbers": {"exposure": Fraction(2, 5), "contrast": Fraction(5, 4), "saturation": Fraction(4, 5), "warmth": Fraction(1, 2),
        "tint": Fraction(-1, 2), "hue": Fraction(-25), "vibrance": Fraction(1, 2), "highlights": Fraction(-3, 5), "shadows": Fraction(1, 2)},
      "lifted highlights": {"highlights": Fraction(1, 2), "shadows": Fraction(-1, 2)},
      "curves": {"curves": Curves(master=point((0, 10), (90, 120), (255, 240)), red=point((0, 0), (128, 100), (255, 255)),
        green=point((0, 0), (255, 255)), blue=point((20, 0), (255, 230)), smooth=True)},
      "wheels": {"wheels": Wheels(lift=three(0.05, 0, -0.04), gamma=three(1.2, 1, 0.8), gain=three(0.9, 1.1, 1))},
      "ranges": {"ranges": [ColourRange(hue=Fraction(240), hueWidth=Fraction(120), saturations=[Fraction(1, 5), Fraction(1)],
        brightnesses=[Fraction(0), Fraction(4, 5)], softness=Fraction(1, 5), change=change), ColourRange(hue=Fraction(0),
        hueWidth=Fraction(360), saturations=[Fraction(0), Fraction(1, 2)], brightnesses=[Fraction(1, 2), Fraction(1)],
        softness=Fraction(1, 10), change=change)]}}
    for what, given in settings.items():
      with self.subTest(what=what):
        colour = neutralColour().model_copy(update=given)
        numbers = shotColour.numbersOn(colour, 0)
        wanted = numpy.concatenate([colourFormulas.graded(picture[..., :3].reshape(-1, 3), colour, dict(zip(colour.valueNames, numbers)),
          None).reshape(size[1], size[0], 3), picture[..., 3:]], axis=2)
        self.assertBoth(lambda scene: shotColour.gradedImage(scene, imageOf(scene, picture), colour, [numbers], None), wanted, 2e-4)

  def testATableIsReadBetweenItsEntriesAsTheFormulasReadIt(self):
    generator = numpy.random.default_rng(2)
    colour = neutralColour()
    for cube in ((generator.uniform(0, 1, (5, 5, 5, 3)), [0.0] * 3, [1.0] * 3), (generator.uniform(0, 1, (9, 3)), [0.1, 0.0, 0.0], [0.9] * 3)):
      numbers = shotColour.numbersOn(colour, 0)
      wanted = numpy.concatenate([colourFormulas.throughTable(picture[..., :3].reshape(-1, 3), cube).reshape(size[1], size[0], 3),
        picture[..., 3:]], axis=2)
      self.assertBoth(lambda scene: shotColour.gradedImage(scene, imageOf(scene, picture), colour, [numbers], cube), wanted, 2e-5)


if __name__ == "__main__":
  unittest.main()
