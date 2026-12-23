import math
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, composites, keyed, timelineOf
from syntheticMedia import identityIn, layerProject, layerSide, roots, tools
from videoEdit import cutReview, keyframes
from videoEdit import timelineEdits as edits
from videoEdit.blendModes import blendModes
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import CutRenderer, Profile
from videoEdit.mediaTools import pictureInput
from videoEdit.projectContext import ProjectContext
from videoEdit.timelineModel import changeTimeline, loadTimeline

clipped = lambda level: max(0, min(255, level))
multiplied = lambda scale, first, second: scale * (first * second // 255)
screened = lambda scale, first, second: 255 - scale * ((255 - first) * (255 - second) // 255)
burned = lambda first, second: first if first == 0 else max(0, 255 - ((255 - second) << 8) // first)
dodged = lambda first, second: first if first == 255 else min(255, (second << 8) // (255 - first))
# What each blend mode makes of b, the level below, and s, the layer's level, in whole numbers; a division drops
# its remainder.
formulas = {
  "add": lambda b, s: min(255, b + s),
  "average": lambda b, s: (b + s) // 2,
  "multiply": lambda b, s: b * s // 255,
  "screen": lambda b, s: 255 - (255 - b) * (255 - s) // 255,
  "overlay": lambda b, s: multiplied(2, b, s) if b < 128 else screened(2, b, s),
  "hardLight": lambda b, s: multiplied(2, s, b) if s < 128 else screened(2, s, b),
  "softLight": lambda b, s: clipped(b * b // 255 + 2 * (s * (b * (255 - b) // 255) // 255)),
  "darken": min,
  "lighten": max,
  "difference": lambda b, s: abs(b - s),
  "exclusion": lambda b, s: b + s - 2 * b * s // 255,
  "subtract": lambda b, s: max(0, b - s),
  "divide": lambda b, s: 255 if s == 0 else clipped(255 * b // s),
  "burn": lambda b, s: burned(s, b),
  "dodge": lambda b, s: dodged(s, b),
  "vividLight": lambda b, s: burned(2 * s, b) if s < 128 else dodged(2 * (s - 128), b),
  "linearLight": lambda b, s: clipped(b + 2 * s - 255 if b < 128 else b + 2 * (s - 128)),
  "pinLight": lambda b, s: min(b, 2 * s) if s < 128 else max(b, 2 * (s - 128)),
  "hardMix": lambda b, s: 0 if b < 255 - s else 255,
  "reflect": lambda b, s: 255 if s == 255 else min(255, b * b // (255 - s)),
  "glow": lambda b, s: 255 if b == 255 else min(255, s * s // (255 - b)),
  "heat": lambda b, s: 0 if b == 0 else 255 - min((255 - s) ** 2 // b, 255),
  "freeze": lambda b, s: 0 if s == 0 else 255 - min((255 - b) ** 2 // s, 255),
  "negation": lambda b, s: 255 - abs(255 - b - s),
  "phoenix": lambda b, s: min(b, s) - max(b, s) + 255,
  "extremity": lambda b, s: abs(255 - b - s),
  "grainMerge": lambda b, s: clipped(b + s - 128),
  "grainExtract": lambda b, s: clipped(128 + b - s),
  "multiply128": lambda b, s: clipped(int((b - 128) * s / 32 + 128)),
  "softDifference": lambda b, s: clipped((b - s) * 255 // (255 - s) if b > s else 0 if s == 0 else (s - b) * 255 // s),
  "geometric": lambda b, s: round(math.sqrt(b * s)),
  "harmonic": lambda b, s: 0 if b == s == 0 else 2 * b * s // (b + s),
  "hardOverlay": lambda b, s: 255 if b == 255 else min(255, 255 * s // (510 - 2 * b) if b > 128 else 2 * b * s // 255),
  "and": lambda b, s: b & s,
  "or": lambda b, s: b | s,
  "xor": lambda b, s: b ^ s}
merged = lambda below, blended, alpha: (2 * (below * (255 - alpha) + blended * alpha) + 255) // 510
ramp = numpy.array([[4 * x for x in range(layerSide)]] * layerSide)
half = Fraction(1, 2)


def setUpModule():
  global holder, template
  holder, template = layerProject(roots, across="across.png", down="down.png", ramp="ramp.png", blue="blue.png",
    white="white.png", window="window.png", narrow="narrow.png", mark="mark.png", alpha="alpha.mov", plain="plain.mp4",
    late="late.mkv",
    coarse="coarse.avi", ntsc="ntsc.mp4", turned="turned.mp4")


def tearDownModule():
  holder.cleanup()


class LayerTestCase(unittest.TestCase):
  """Every test builds timelines of its own name in one project that holds the sources logged."""
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def name(self, suffix=""):
    return timelineOf(self, suffix)

  def built(self, placed, suffix="", **settings):
    build(self.project, placed, self.name(suffix), **settings)
    return self.name(suffix)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def pieces(self, name):
    cut = loadTimeline(self.project, name)
    return [(piece.first, piece.end, piece.shots) for piece in Layers(self.context(), cut).pieces(0, cut.length)]


class StackTests(LayerTestCase):
  def testALayerWithoutAnAlphaChannelThatFillsTheFrameHidesWhatIsBelowIt(self):
    name = self.built([("V1", 0, 6, "blue"), ("V2", 2, 2, "ramp")])
    self.assertEqual(self.pieces(name), [(0, 2, [1]), (2, 4, [2]), (4, 6, [1])])
    found = composite(self.context(), name)
    self.assertEqual([found[frame, :, 9, 20].tolist() for frame in range(6)],
      [[0, 0, 255]] * 2 + [[80, 36, 0]] * 2 + [[0, 0, 255]] * 2)

  def testALayerThatDoesNotFillTheFrameIsTransparentOutsideItsPictureAndOnBlackAtTheBottom(self):
    # narrow is 32 by 64 and is fitted as that, in the middle of the frame.
    name = self.built([("V1", 0, 2, "narrow"), ("V1", 2, 2, "blue"), ("V2", 2, 2, "narrow")])
    self.assertEqual(self.pieces(name), [(0, 2, [1]), (2, 4, [2, 3])])
    found = composite(self.context(), name)
    alone, onBlue = found[0], found[2]
    self.assertEqual([alone[:, 30, x].tolist() for x in (15, 16, 47, 48)], [[0, 0, 0], [255, 128, 0], [255, 128, 0], [0, 0, 0]])
    self.assertEqual([onBlue[:, 30, x].tolist() for x in (15, 16, 47, 48)],
      [[0, 0, 255], [255, 128, 0], [255, 128, 0], [0, 0, 255]])

  def testASourceWithAnAlphaChannelKeepsIt(self):
    # window is the ramp, opaque in its left half and with alpha 4 * y in its right; over blue, the result's blue is
    # 255 less the alpha, and its red the ramp's times the alpha.
    name = self.built([("V1", 0, 1, "blue"), ("V2", 0, 1, "window")])
    self.assertEqual(self.pieces(name), [(0, 1, [1, 2])])
    found = composite(self.context(), name)[0]
    alpha = numpy.array([[255 if x < 32 else 4 * y for x in range(64)] for y in range(64)])
    self.assertTrue((found[2] == 255 - alpha).all())
    self.assertTrue((found[0] == merged(0, ramp, alpha)).all())
    self.assertTrue((found[1] == merged(0, ramp.T, alpha)).all())

  def testAClipWithAlphaShowsTheClipBelowThroughItsTransparentPartAndBothAreProvenFrameByFrame(self):
    # alpha is opaque in its upper half; plain runs under it. Frame k shows alpha's frame 3 + k over plain's 10 + k.
    name = self.name()
    build(self.project, [("V1", 0, 8, "plain"), ("V2", 0, 8, "alpha")], name, size=(192, 108))
    self.edit(name, lambda cut: edits.slipShot(edits.slipShot(cut, 1, None, Fraction(1, 3)), 2, None, Fraction(1, 10)))
    pieces, (found,) = composites(self.context(), name)
    self.assertEqual([piece.shots for piece in pieces], [[1, 2]])
    pictures = [(192, 108, bytes(frame.transpose(1, 2, 0).astype(numpy.uint8).tobytes())) for frame in found]
    self.assertEqual([(identityIn(picture, 0, 0, 192, 54), identityIn(picture, 0, 54, 192, 54)) for picture in pictures],
      [((18, 3 + k), (1, 10 + k)) for k in range(8)])

  def testLayersOfSourcesThatCountTimeDifferentlyMeetFrameForFrame(self):
    # A Matroska clip in milliseconds at 24 a second, an AVI in frames of its own 25 a second and the clip with
    # alpha, on a timeline at 30000/1001: each layer shows on every frame the source frame the rule names.
    name = self.name()
    build(self.project, [("V1", 0, 12, "late"), ("V2", 0, 12, "alpha")], name, size=(192, 108), frameRate="30000/1001")
    build(self.project, [("V1", 0, 12, "coarse"), ("V2", 0, 12, "alpha")], name + ".avi", size=(192, 108),
      frameRate="30000/1001")
    for timeline, clip, rate in ((name, 3, 24), (name + ".avi", 15, 25)):
      _, (found,) = composites(self.context(), timeline)
      pictures = [(192, 108, bytes(frame.transpose(1, 2, 0).astype(numpy.uint8).tobytes())) for frame in found]
      self.assertEqual([(identityIn(picture, 0, 0, 192, 54), identityIn(picture, 0, 54, 192, 54)) for picture in pictures],
        [((18, k * 1001 // 1000), (clip, k * 1001 * rate // 30000)) for k in range(12)])

  def testTheOrderOfTheTracksIsTheOrderOfTheLayersAndMovingATrackChangesIt(self):
    name = self.built([("V1", 0, 1, "blue"), ("V2", 0, 1, "narrow"), ("V3", 0, 1, "ramp")])
    self.assertEqual(self.pieces(name), [(0, 1, [3])])
    self.edit(name, lambda cut: edits.moveTrack(cut, "V3", 0))
    self.assertEqual(([track.name for track in loadTimeline(self.project, name).tracks], self.pieces(name)),
      (["V3", "V1", "V2"], [(0, 1, [1, 2])]))
    self.assertEqual([composite(self.context(), name)[0][:, 5, x].tolist() for x in (10, 20)], [[0, 0, 255], [255, 128, 0]])
    self.edit(name, lambda cut: edits.moveTrack(cut, "V2", 1))
    self.assertEqual(([track.name for track in loadTimeline(self.project, name).tracks], self.pieces(name)),
      (["V3", "V2", "V1"], [(0, 1, [1])]))

  def testAPieceEndsWhereTheLayersThatReachTheScreenChange(self):
    # Shot 2 fades in over shot 1 from frame 4 and is opaque from frame 8 on; shot 3 is screened over both.
    name = self.built([("V1", 0, 20, "blue"), ("V2", 4, 12, "white"), ("V3", 10, 4, "ramp")])
    keyed(self.project, name, "opacity", [(0, 0, "linear"), (4, 1, "linear")], shot=2)
    self.edit(name, lambda cut: edits.setBlend(cut, 3, None, "screen"))
    self.assertEqual(self.pieces(name), [(0, 4, [1]), (4, 8, [1, 2]), (8, 10, [2]), (10, 14, [2, 3]), (14, 16, [2]),
      (16, 20, [1])])

  def testALayerHidesWhatIsBelowOnlyWhileItIsOpaqueNormalWholeAndCoversTheFrame(self):
    cases = {"opaque": lambda cut: cut, "halfOpacity": lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", half),
      "trackOpacity": lambda cut: edits.clearKeyframes(cut, None, "V2", "opacity", Fraction(254, 255)),
      "blended": lambda cut: edits.setBlend(cut, None, "V2", "multiply"),
      "moved": lambda cut: edits.clearKeyframes(cut, 2, None, "positionX", Fraction(1)),
      "cropped": lambda cut: edits.clearKeyframes(cut, 2, None, "cropTop", Fraction(1, 4)),
      "turned": lambda cut: edits.clearKeyframes(cut, 2, None, "rotation", Fraction(90)),
      "turnedALittle": lambda cut: edits.clearKeyframes(cut, 2, None, "rotation", Fraction(1)),
      "pushedIn": lambda cut: edits.clearKeyframes(cut, 2, None, "scale", Fraction(5, 4)),
      "pushedInAndMoved": lambda cut: edits.clearKeyframes(edits.clearKeyframes(cut, 2, None, "scale", Fraction(5, 4)),
        2, None, "positionX", Fraction(8)),
      "pushedInAndMovedTooFar": lambda cut: edits.clearKeyframes(edits.clearKeyframes(cut, 2, None, "scale",
        Fraction(5, 4)), 2, None, "positionX", Fraction(17, 2)),
      "shrunk": lambda cut: edits.clearKeyframes(cut, 2, None, "scale", Fraction(63, 64))}
    hides = {}
    for case, change in cases.items():
      name = self.built([("V1", 0, 2, "blue"), ("V2", 0, 2, "ramp")], suffix=case)
      self.edit(name, change)
      hides[case] = self.pieces(name) == [(0, 2, [2])]
      self.assertIn(self.pieces(name), ([(0, 2, [2])], [(0, 2, [1, 2])]))
    # At 5/4 the 64 pixels are 80, 8 beyond each edge of the frame: moved by 8 they still reach the edge, and by
    # 8.5 they do not. A quarter turn of a square picture covers the frame.
    self.assertEqual(hides, {"opaque": True, "halfOpacity": False, "trackOpacity": False, "blended": False,
      "moved": False, "cropped": False, "turned": True, "turnedALittle": False, "pushedIn": True,
      "pushedInAndMoved": True, "pushedInAndMovedTooFar": False, "shrunk": False})
    for case in ("pushedIn", "pushedInAndMoved"):
      self.assertTrue((composite(self.context(), self.name(case))[:, 2] == 0).all())

  def testASourceWithAnAlphaChannelOrOfAnotherShapeNeverHides(self):
    for source in ("window", "narrow"):
      name = self.built([("V1", 0, 2, "blue"), ("V2", 0, 2, source)], suffix=source)
      self.assertEqual(self.pieces(name), [(0, 2, [1, 2])])


class BlendTests(LayerTestCase):
  def testEveryBlendModeGivesItsFormulaForEveryPairOfLevels(self):
    # across holds level x in column x and down level y in row y: laid on it, pixel (x, y) blends b = x and s = y.
    modes = [mode for mode in blendModes if mode != "normal"]
    self.assertEqual(sorted(modes), sorted(formulas))
    name = self.built([("V1", 0, len(modes), "across"), *(("V2", place, 1, "down") for place in range(len(modes)))],
      size=(256, 256))
    for place, mode in enumerate(modes):
      self.edit(name, lambda cut: edits.setBlend(cut, place + 2, None, mode))
    pieces, pictures = composites(self.context(), name)
    self.assertEqual([piece.shots for piece in pieces], [[1, place + 2] for place in range(len(modes))])
    for mode, (picture,) in zip(modes, pictures):
      with self.subTest(mode=mode):
        wanted = numpy.array([[formulas[mode](below, layer) for below in range(256)] for layer in range(256)])
        self.assertTrue((picture == wanted).all(), numpy.argwhere(picture[0] != wanted)[:3].tolist())

  def testNormalShowsTheLayer(self):
    name = self.built([("V1", 0, 1, "across"), ("V2", 0, 1, "window"), ("V3", 0, 1, "down")], size=(256, 256))
    self.assertEqual(self.pieces(name), [(0, 1, [3])])
    self.assertTrue((composite(self.context(), name)[0] == numpy.arange(256).reshape(256, 1)).all())

  def testABlendedLayerIsMergedByItsAlpha(self):
    # The stack below is the ramp, the layer the ramp with the window's alpha: where alpha is 255 the result is the
    # blend, where it is 0 what was below, and between the two the rounded mean by alpha.
    for mode in ("screen", "subtract", "burn"):
      name = self.built([("V1", 0, 1, "ramp"), ("V2", 0, 1, "window")], suffix=mode)
      self.edit(name, lambda cut: edits.setBlend(cut, 2, None, mode))
      found = composite(self.context(), name)[0]
      alpha = numpy.array([[255 if x < 32 else 4 * y for x in range(64)] for y in range(64)])
      for channel, levels in ((0, ramp), (1, ramp.T)):
        blended = numpy.vectorize(formulas[mode])(levels, levels)
        self.assertTrue((found[channel] == merged(levels, blended, alpha)).all(), (mode, channel))

  def testAShotWithoutABlendModeOfItsOwnTakesItsTracksAndOneWithItsOwnKeepsIt(self):
    name = self.built([("V1", 0, 2, "ramp"), ("V2", 0, 1, "ramp"), ("V2", 1, 1, "ramp")])
    self.edit(name, lambda cut: edits.setBlend(edits.setBlend(cut, None, "V2", "add"), 3, None, "difference"))
    cut = loadTimeline(self.project, name)
    self.assertEqual([cut.blendOf(*cut.located(shot)) for shot in (1, 2, 3)], ["normal", "add", "difference"])
    found = composite(self.context(), name)
    self.assertTrue((found[0, 0] == numpy.minimum(255, 2 * ramp)).all() and (found[1, 0] == 0).all())
    self.edit(name, lambda cut: edits.setBlend(cut, 3, None, None))
    self.assertTrue((composite(self.context(), name)[1, 0] == numpy.minimum(255, 2 * ramp)).all())


class OpacityTests(LayerTestCase):
  def levelsOf(self, name, shot):
    cut = loadTimeline(self.project, name)
    track, entry = cut.located(shot)
    return [math.floor(255 * keyframes.valueAt(track.opacity, frame) * keyframes.valueAt(entry.opacity, frame - entry.start)
      + half) for frame in range(entry.start, entry.end)]

  def testTheLevelOnEveryFrameIsTheKeyframedOpacityInWhole255ths(self):
    # White over blue: red is the layer's opacity level on that frame.
    name = self.built([("V1", 0, 24, "blue"), ("V2", 0, 24, "white")])
    keyed(self.project, name, "opacity", [(0, 0, "easeInOut"), (10, "0.8", "hold"), (14, "0.3", "linear"), (23, 1, "linear")],
      shot=2)
    found = composite(self.context(), name)
    levels = self.levelsOf(name, 2)
    self.assertEqual((levels[0], levels[5], levels[10:15], levels[23]), (0, 102, [204, 204, 204, 204, 77], 255))
    self.assertEqual(([int(frame[0].min()) for frame in found], [int(frame[0].max()) for frame in found]), (levels, levels))
    self.assertTrue((found[:, 2] == 255).all())

  def testATracksOpacityCountsFramesOfTheTimelineAndMultipliesTheShots(self):
    name = self.built([("V1", 0, 30, "blue"), ("V2", 8, 16, "white")])
    keyed(self.project, name, "opacity", [(10, 1, "linear"), (20, 0, "linear")], track="V2")
    keyed(self.project, name, "opacity", [(0, half, "linear")], shot=2)
    found = composite(self.context(), name, 8, 24)
    wanted = [math.floor(255 * half * min(1, max(0, Fraction(20 - frame, 10))) + half) for frame in range(8, 24)]
    self.assertEqual(wanted[:4] + wanted[-5:], [128, 128, 128, 115, 13, 0, 0, 0, 0])
    self.assertEqual([int(frame[0, 30, 30]) for frame in found], wanted)
    self.assertEqual(self.levelsOf(name, 2), wanted)

  def testKeyframedValuesArePickedByEachFramesTimeAtARateThatIsNoWholeNumber(self):
    # At 30000/1001 a second a frame's time is no round number; white fades in over blue while it moves a pixel a
    # frame, and each frame has its own level and its own place.
    name = self.built([("V1", 0, 9, "blue"), ("V2", 0, 9, "white")], frameRate="30000/1001")
    keyed(self.project, name, "opacity", [(0, 0, "linear"), (8, "0.8", "linear")], shot=2)
    keyed(self.project, name, "positionX", [(0, 0, "linear"), (8, 8, "linear")], shot=2)
    found = composite(self.context(), name)
    self.assertEqual([(int(frame[0, 30, k]), int(frame[0, 30, k - 1]) if k else 0) for k, frame in enumerate(found)],
      [(math.floor(255 * Fraction(k, 10) + half), 0) for k in range(9)])

  def testALayersOwnAlphaTimesItsLevelIsRoundedDown(self):
    name = self.built([("V1", 0, 1, "blue"), ("V2", 0, 1, "window")])
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", half))
    found = composite(self.context(), name)[0]
    alpha = numpy.array([[(255 if x < 32 else 4 * y) * 128 // 255 for x in range(64)] for y in range(64)])
    self.assertEqual(sorted(set(alpha[:, 40].tolist()))[:4], [0, 2, 4, 6])
    self.assertTrue((found[2] == 255 - alpha).all() and (found[0] == merged(0, ramp, alpha)).all())

  def testOpacityZeroLeavesTheStackAsItWas(self):
    name = self.built([("V1", 0, 1, "ramp"), ("V2", 0, 1, "white")])
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(0)))
    found = composite(self.context(), name)[0]
    self.assertTrue((found[0] == ramp).all() and (found[1] == ramp.T).all() and (found[2] == 0).all())


def taken(values, x, y):
  """(column, row, alpha) of the ramp that pixel (x, y) of the 64 by 64 frame takes under a transform that does not
  turn it and scales it by 1 at most: where the transform maps the pixel's centre back to, held inside what crop
  leaves, and the alpha that falls to 0 over one pixel beyond it."""
  positionX, positionY, scale, anchorX, anchorY, cropLeft, cropTop, cropRight, cropBottom = values
  column = 32 + anchorX + (x + half - 32 - anchorX - positionX) / scale - half
  row = 32 + anchorY + (y + half - 32 - anchorY - positionY) / scale - half
  inside = lambda share: max(Fraction(0), min(Fraction(1), share))
  cover = (inside(column - cropLeft + 1) * inside(63 - cropRight - column + 1) * inside(row - cropTop + 1)
    * inside(63 - cropBottom - row + 1))
  if cropLeft > 63 - cropRight or cropTop > 63 - cropBottom:
    cover = 0
  return (max(cropLeft, min(63 - cropRight, column)), max(cropTop, min(63 - cropBottom, row)), math.floor(255 * cover + half))


def overBlue(values):
  """The picture the ramp gives over blue under a transform: red and green the ramp's levels at the place taken,
  rounded, merged by alpha onto 0; blue 255 less the alpha."""
  picture = numpy.zeros((3, 64, 64), dtype=numpy.int64)
  for y in range(64):
    for x in range(64):
      column, row, alpha = taken(values, x, y)
      picture[:, y, x] = (merged(0, math.floor(4 * column + half), alpha), merged(0, math.floor(4 * row + half), alpha),
        255 - alpha)
  return picture


unmoved = (0, 0, 1, 0, 0, 0, 0, 0, 0)
valueNames = ("positionX", "positionY", "scale", "anchorX", "anchorY", "cropLeft", "cropTop", "cropRight", "cropBottom")


class TransformTests(LayerTestCase):
  def placed(self, suffix="", length=1):
    return self.built([("V1", 0, length, "blue"), ("V2", 0, length, "ramp")], suffix=suffix)

  def set(self, name, **values):
    for value, level in values.items():
      self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, value, Fraction(level)))

  def valuesOn(self, name, frame):
    entry = loadTimeline(self.project, name).located(2)[1]
    return tuple(keyframes.valueAt(entry.value(value), frame - entry.start) for value in valueNames)

  def testNoTransformIsThePictureFittedOnWholePixels(self):
    self.assertTrue((overBlue(unmoved) == numpy.array([ramp, ramp.T, numpy.zeros((64, 64))])).all())
    self.assertTrue((composite(self.context(), self.placed())[0] == overBlue(unmoved)).all())

  def testAResampledShotOnAFrameWhereItsTransformIsNoneHasThePixelsOfAShotWithoutATransform(self):
    name = self.placed(length=4)
    keyed(self.project, name, "positionX", [(0, 0, "linear"), (3, 3, "linear")], shot=2)
    found = composite(self.context(), name)
    self.assertTrue((found[0] == composite(self.context(), self.placed("plain"))[0]).all())
    # And moved by whole pixels the pixels are copied: frame k shows the ramp k columns to the right.
    for k in range(4):
      self.assertTrue((found[k, 0, :, k:] == ramp[:, :64 - k]).all() and (found[k, 2, :, k:] == 0).all()
        and (found[k, 2, :, :k] == 255).all() and (found[k, 0, :, :k] == 0).all(), k)

  def testBetweenPixelsAPixelIsTheMeanOfItsNeighboursAndTheEdgeIsHalfTransparent(self):
    name = self.placed()
    self.set(name, positionX="0.5", positionY="-0.25")
    found = composite(self.context(), name)[0]
    # Half a pixel to the right: column x is the mean of the ramp's columns x - 1 and x, 4 * x - 2, and column 0
    # takes the edge's colour at half its alpha, 128 of 255. A quarter pixel up: row y is 4 * y + 1.
    self.assertEqual((found[0, 5, :4].tolist(), found[2, 5, :3].tolist(), found[1, :3, 9].tolist(), found[1, 61:, 9].tolist(),
      found[2, 61:, 9].tolist()), ([0, 2, 6, 10], [127, 0, 0], [1, 5, 9], [245, 249, 189], [0, 0, 64]))
    self.assertTrue((found == overBlue((half, Fraction(-1, 4), 1, 0, 0, 0, 0, 0, 0))).all())

  def testAKeyframedMoveIsOnEveryFrameWhereTheKeyframesPutIt(self):
    # The place is kept to a 256th of a pixel, so a level is within one of the exact mean; on the frames whose
    # place is a whole number of 256ths the pixels are the exact ones.
    name = self.placed(length=13)
    keyed(self.project, name, "positionX", [(0, 0, "easeInOut"), (12, "10.5", "linear")], shot=2)
    keyed(self.project, name, "positionY", [(2, -3, "linear"), (8, "4.5", "hold"), (10, 0, "linear")], shot=2)
    found = composite(self.context(), name)
    self.assertEqual([self.valuesOn(name, frame)[:2] for frame in (0, 6, 9, 12)],
      [(0, -3), (Fraction(21, 4), 2), (Fraction(567, 64), Fraction(9, 2)), (Fraction(21, 2), 0)])
    for frame in range(13):
      self.assertLessEqual(abs(found[frame] - overBlue(self.valuesOn(name, frame))).max(), 1, frame)
    for frame in (0, 6, 9, 12):
      self.assertTrue((found[frame] == overBlue(self.valuesOn(name, frame))).all(), frame)

  def testASlowMoveAndAPushInPlaceAMarkWhereTheKeyframesHaveItOnEveryFrameWithoutSteps(self):
    # The mark moves a tenth of a pixel a frame; its place, the middle of its brightness, is measured on every
    # frame of the composite against the keyframes' line.
    def middles(name):
      found = composite(self.context(), name)[:, 0].astype(float)
      across, down = numpy.meshgrid(numpy.arange(64), numpy.arange(64))
      return [((frame * across).sum() / frame.sum(), (frame * down).sum() / frame.sum()) for frame in found]
    name = self.built([("V1", 0, 25, "mark")], suffix="moved")
    keyed(self.project, name, "positionX", [(0, 0, "linear"), (24, "2.4", "linear")], shot=1)
    keyed(self.project, name, "positionY", [(0, 0, "linear"), (24, "-1.2", "linear")], shot=1)
    found = middles(name)
    self.assertLessEqual(max(abs(x - found[0][0] - 0.1 * k) for k, (x, _) in enumerate(found)), 0.02)
    self.assertLessEqual(max(abs(y - found[0][1] + 0.05 * k) for k, (_, y) in enumerate(found)), 0.02)
    self.assertLessEqual(max(abs(later[0] - earlier[0] - 0.1) for earlier, later in zip(found, found[1:])), 0.02)
    # Pushed in from 1 to 1.25 about the frame's centre, which lies between pixels 31 and 32, the mark moves away
    # from the centre in proportion.
    name = self.built([("V1", 0, 25, "mark")], suffix="pushed")
    keyed(self.project, name, "scale", [(0, 1, "linear"), (24, "1.25", "linear")], shot=1)
    found = middles(name)
    for axis in (0, 1):
      wanted = [31.5 + (1 + k / 96) * (found[0][axis] - 31.5) for k in range(25)]
      self.assertLessEqual(max(abs(middle[axis] - place) for middle, place in zip(found, wanted)), 0.05, axis)
      steps = [later[axis] - earlier[axis] for earlier, later in zip(found, found[1:])]
      self.assertLessEqual(max(steps) - min(steps), 0.05, axis)

  def testScaleIsAboutTheAnchorAndPositionMovesTheAnchor(self):
    # Half size about the picture's centre: the 64 pixels lie in the 32 in the middle of the frame, each the mean
    # of four. About the anchor 32 right and 32 below the centre, the picture's bottom right corner stays put.
    name = self.placed()
    self.set(name, scale="0.5")
    found = composite(self.context(), name)[0]
    self.assertEqual((found[2, 30, 14:18].tolist(), found[0, 30, 16:19].tolist(), found[2, 30, 46:50].tolist()),
      ([255, 255, 0, 0], [2, 10, 18], [0, 0, 255, 255]))
    self.assertTrue((found == overBlue((0, 0, half, 0, 0, 0, 0, 0, 0))).all())
    self.set(name, anchorX=32, anchorY=32)
    found = composite(self.context(), name)[0]
    self.assertEqual((found[2, 40, 30:34].tolist(), found[0, 63, 62:].tolist(), found[1, 62:, 63].tolist()),
      ([255, 255, 0, 0], [242, 250], [242, 250]))
    self.assertTrue((found == overBlue((0, 0, half, 32, 32, 0, 0, 0, 0))).all())
    self.set(name, positionX=-32, positionY=-16)
    self.assertTrue((composite(self.context(), name)[0] == overBlue((-32, -16, half, 32, 32, 0, 0, 0, 0))).all())

  def testCropTakesWholePixelsOffExactlyAndPartsOfAPixelAsAlpha(self):
    name = self.placed()
    self.set(name, cropLeft=10, cropTop=3, cropRight="5.5", cropBottom=60)
    found = composite(self.context(), name)[0]
    # Row 3 is all that the top and bottom leave. Column 58 lies half a pixel beyond what the right leaves: it
    # keeps half of its alpha, 128 of 255, and its own colour.
    self.assertEqual((found[2, 3, 8:12].tolist(), found[0, 3, 9:12].tolist(), found[2, 3, 56:60].tolist(),
      found[0, 3, 56:60].tolist(), found[2, 2:5, 20].tolist()),
      ([255, 255, 0, 0], [0, 40, 44], [0, 0, 127, 255], [224, 228, 116, 0], [255, 0, 255]))
    alpha = numpy.zeros((64, 64), dtype=numpy.int64)
    alpha[3, 10:58], alpha[3, 58] = 255, 128
    self.assertTrue((found == numpy.array([merged(0, ramp, alpha), merged(0, ramp.T, alpha), 255 - alpha])).all())

  def testAKeyframedCropUncoversThePictureAndIsResampledWithIt(self):
    # The right side's crop goes from the whole picture to nothing, eight columns a frame, while the picture lies
    # half a pixel to the right: column x of the frame is the mean of the picture's columns x - 1 and x, of their
    # colour and of what crop leaves of their alpha.
    name = self.placed(length=9)
    keyed(self.project, name, "cropRight", [(0, 64, "linear"), (8, 0, "linear")], shot=2)
    self.set(name, positionX="0.5")
    found = composite(self.context(), name)
    colour = numpy.array([[(4 * max(x - 1, 0) + 4 * x + 1) // 2 for x in range(64)]] * 64)
    for frame in range(9):
      left = numpy.array([255 if 0 <= x < 8 * frame else 0 for x in range(-1, 64)])
      alpha = numpy.array([(left[:-1] + left[1:] + 1) // 2] * 64)
      self.assertTrue((found[frame, 0] == merged(0, colour, alpha)).all() and (found[frame, 2] == 255 - alpha).all(), frame)
    self.assertTrue((found[0, 2] == 255).all() and (found[8, 2, :, 1:] == 0).all())

  def testCropThatLeavesNothingShowsNothing(self):
    name = self.placed()
    self.set(name, cropLeft=40, cropRight="24.5")
    self.assertTrue((composite(self.context(), name)[0] == numpy.array([[[0]], [[0]], [[255]]])).all())

  def testAQuarterTurnIsClockwiseAndCopiesPixels(self):
    name = self.placed()
    self.set(name, rotation=90)
    found = composite(self.context(), name)[0]
    # The picture's top left corner is at the frame's top right: pixel (x, y) shows the ramp's column y and row
    # 63 - x.
    self.assertTrue((found[0] == ramp.T).all() and (found[1] == ramp[:, ::-1]).all() and (found[2] == 0).all())

  def testATurnByAnyAngleIsWithinOneLevelOfTheBilinearMeanWhereTheTurnedPointLies(self):
    # The place is worked out with a cosine and a sine in binary fractions, here as there; a level may round
    # the other way.
    name = self.placed()
    self.set(name, rotation=30, positionX=3)
    found = composite(self.context(), name)[0]
    cosine, sine = math.cos(math.radians(30)), math.sin(math.radians(30))
    worst = 0
    for y in range(64):
      for x in range(64):
        fromPivot = (x + 0.5 - 32 - 3, y + 0.5 - 32)
        column = 32 + (cosine * fromPivot[0] + sine * fromPivot[1]) - 0.5
        row = 32 + (-sine * fromPivot[0] + cosine * fromPivot[1]) - 0.5
        inside = lambda share: max(0.0, min(1.0, share))
        alpha = math.floor(255 * inside(column + 1) * inside(64 - column) * inside(row + 1) * inside(64 - row) + 0.5)
        wanted = (merged(0, math.floor(4 * max(0.0, min(63.0, column)) + 0.5), alpha),
          merged(0, math.floor(4 * max(0.0, min(63.0, row)) + 0.5), alpha), 255 - alpha)
        worst = max(worst, *(abs(int(found[channel, y, x]) - wanted[channel]) for channel in range(3)))
    self.assertLessEqual(worst, 1)
    # The centre stays put under a turn about it, three pixels to the right here.
    self.assertEqual(found[:, 31:33, 34:36].reshape(3, 4).mean(axis=1).tolist(), [126.0, 126.0, 0.0])

  def testAShotScaledUpIsResampledFromItsSourceAtItsLargestScale(self):
    # Twice the size about the centre shows the ramp's columns 16 to 48, two frame pixels to each: the picture is
    # the source scaled to 128 by 128 once by ffmpeg's bicubic scaler, of which the frame takes the middle. Away
    # from the picture's own edges that scaler keeps a ramp a ramp, to within a level.
    name = self.placed(length=5)
    keyed(self.project, name, "scale", [(0, 1, "linear"), (4, 2, "linear")], shot=2)
    found = composite(self.context(), name)
    for frame, scale in enumerate((Fraction(1), Fraction(5, 4), Fraction(3, 2), Fraction(7, 4), Fraction(2))):
      wanted = numpy.array([float(4 * (32 + (x + half - 32) / scale - half)) for x in range(64)])
      inner = slice(8, 56)
      self.assertLessEqual(abs(found[frame, 0, 20, inner] - wanted[inner]).max(), 1, frame)
      self.assertLessEqual(abs(found[frame, 1, inner, 20] - wanted[inner]).max(), 1, frame)
    self.assertTrue((found[1:, 2] == 0).all())

  def testADraftPlacesAPictureWhereTheFullSizeDoesAtItsOwnScale(self):
    # The frame is 128 by 128 and the draft 64: a move of 16 pixels of the timeline is 8 of the draft.
    name = self.name()
    build(self.project, [("V1", 0, 1, "blue"), ("V2", 0, 1, "white")], name, size=(128, 128))
    self.edit(name, lambda cut: edits.clearKeyframes(edits.clearKeyframes(cut, 2, None, "positionX", Fraction(16)), 2,
      None, "cropTop", Fraction(4)))
    full = composite(self.context(), name)[0]
    draft = composite(self.context(), name, profile=Profile(64, False, "draft", False))[0]
    self.assertEqual((full.shape, draft.shape), ((3, 128, 128), (3, 64, 64)))
    for picture, edge, top in ((full, 16, 4), (draft, 8, 2)):
      self.assertTrue((picture[0, top:, edge:] == 255).all() and (picture[0, top:, :edge] == 0).all()
        and (picture[0, :top] == 0).all())

  def testAnAnimatedFramingGoesFromOneRectangleOfTheFrameToAnother(self):
    # From the whole frame to its lower right quarter: scale 1 to 2, the quarter's centre brought to the frame's.
    name = self.placed(length=5)
    self.edit(name, lambda cut: edits.animateFraming(cut, 2, (Fraction(0), Fraction(0), Fraction(64)),
      (Fraction(32), Fraction(32), Fraction(32)), None, None, "linear", None))
    entry = loadTimeline(self.project, name).located(2)[1]
    self.assertEqual([[(keyframe.frame, keyframe.value) for keyframe in entry.value(value)]
      for value in ("scale", "positionX", "positionY")], [[(0, 1), (4, 2)], [(0, 0), (4, -32)], [(0, 0), (4, -32)]])
    found = composite(self.context(), name)
    # On the first frame the frame shows the whole ramp, on the last its columns and rows 32 to 64, two pixels to
    # each, both taken from the source scaled to twice its size.
    self.assertLessEqual(max(abs(found[0, 0, 20, 4:60] - ramp[20, 4:60]).max(), abs(found[0, 1, 4:60, 20] - ramp[20, 4:60]).max()), 1)
    wanted = numpy.array([4 * (32 + (place + 0.5) / 2 - 0.5) for place in range(4, 56)])
    self.assertLessEqual(max(abs(found[4, 0, 20, 4:56] - wanted).max(), abs(found[4, 1, 4:56, 20] - wanted).max()), 1)


class CacheTests(LayerTestCase):
  def render(self, name):
    return cutReview.renderCut(self.context(), name, None, None, None)

  def testAShotWhoseTransformMovesIsCutIntoPiecesOfNinetySixFramesCountedFromItsFirstAndOneThatStaysPutIsNot(self):
    name = self.built([("V1", 10, 200, "ramp"), ("V1", 210, 200, "ramp")])
    keyed(self.project, name, "positionX", [(0, 0, "linear"), (199, 5, "linear")], shot=1)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "scale", Fraction(3, 2)))
    self.assertEqual(self.pieces(name), [(0, 10, []), (10, 106, [1]), (106, 202, [1]), (202, 210, [1]), (210, 410, [2])])

  def testAShotThatZoomsIsAlsoCutWhereThePartOfItsPictureTheFrameTakesHasHalvedOnTheSameFramesInAnyStretch(self):
    # A push from 1 to 4 over sixty frames: the picture is scaled to four times its size, of which the first frame
    # takes all and the last a sixteenth. A piece ends where its frames take half the area its first frame takes,
    # so that no frame is resampled from much more of the picture than it shows.
    name = self.built([("V1", 10, 60, "ramp")])
    keyed(self.project, name, "scale", [(0, 1, "linear"), (59, 4, "linear")], shot=1)
    self.assertEqual(self.pieces(name), [(0, 10, []), (10, 19, [1]), (19, 32, [1]), (32, 51, [1]), (51, 70, [1])])
    cut = loadTimeline(self.project, name)
    layers = Layers(self.context(), cut)
    layout = layers.ownLayout(cut.entries[0])
    areas = [width * height for _, _, width, height in (layout.taken([values])
      for values in layers.placements(cut.entries[0], 10, 70))]
    self.assertEqual((areas[0], areas[-1], layout.picture), (256 * 256, 66 * 66, (256, 256)))
    for first, end in ((10, 19), (19, 32), (32, 51), (51, 70)):
      taken = areas[first - 10:end - 10]
      self.assertTrue(all(2 * area > taken[0] for area in taken), (first, end))
      self.assertTrue(end == 70 or 2 * areas[end - 10] <= taken[0], (first, end))
    # The cuts are counted from the shot's own frames: a stretch of the cut is cut on the same frames.
    self.assertEqual([(piece.first, piece.end) for piece in layers.pieces(20, 50)], [(20, 32), (32, 50)])
    self.assertEqual([(piece.first, piece.end) for piece in layers.pieces(25, 33)], [(25, 32), (32, 33)])
    # Whoever looks at the cut sees one stretch: one tile on a contact sheet, one stretch of layers in a check.
    sheet = cutReview.cutContactSheet(self.context(), name, 4, 1, None, None, 64)
    self.assertEqual([(tile["frame"], tile["shots"]) for tile in sheet["tiles"]], [(39, [1])])

  def testAShotThatShowsAPartOfAMuchEnlargedPictureHasThatPartAloneScaledAndResampled(self):
    # Four times the size of a clip that fills the frame of 192 by 108, moved to show its right end, where its
    # frame number stands: the picture is 768 by 432, of which the frame takes columns 576 to 767 and rows 162 to
    # 269, a pixel to a pixel. With the pixel either side that a mean reaches and one more for the resampler's
    # 256ths, held inside the picture, the part is 193 by 110 from (575, 161); the source's part that gives it
    # reaches 8 pixels further on every fourth pixel.
    name = self.built([("V1", 0, 4, "plain")], size=(192, 108))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 1, None, "scale", Fraction(4)))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 1, None, "positionX", Fraction(-288)))
    cut = loadTimeline(self.project, name)
    renderer = CutRenderer(self.context(), cut)
    piece, = renderer.stretchPieces(0, 4)
    layout = renderer.layers.ownLayout(cut.entries[0])
    self.assertEqual((layout.picture, layout.taken(renderer.layers.placements(cut.entries[0], 0, 4))),
      ((768, 432), (575, 161, 193, 110)))
    compiled = renderer.compiled(piece, Profile(None, False, "final", False))
    written = compiled.written()
    self.assertEqual([step in written for step in ("crop=60:44:132:32,", "scale=240:176:", "crop=193:110:47:33,",
      "scale=768:432")], [True, True, True, False])
    self.assertEqual(compiled.graph.largestPlane, 195 * 112)
    # The frame is, pixel for pixel, that part of the whole picture scaled at once, on each of its four frames.
    video = self.context().source("plain").measured.video
    whole = tools.runFFmpeg([*pictureInput(self.context().sourcePath("plain")), "-vf", ",".join([
      *renderer.scaling(video, (768, 432), (0, 0, 768, 432)), "crop=192:108:576:162"]), "-frames:v", "4", "-f",
      "rawvideo", "-pix_fmt", "gbrp", "-"])[0]
    wanted = numpy.frombuffer(whole, dtype=numpy.uint8).reshape(4, 3, 108, 192).astype(numpy.int64)[:, [2, 0, 1]]
    self.assertTrue(numpy.array_equal(composite(self.context(), name), wanted))
    self.assertEqual(len({frame.tobytes() for frame in wanted}), 4)

  def testAChangedKeyframeRendersThePiecesWhoseFramesItChangesAndNoOthers(self):
    # Shot 3 lies over the second half of shots 1 and 2, so the cut is two pieces.
    name = self.built([("V1", 0, 30, "blue"), ("V2", 0, 30, "white"), ("V3", 15, 15, "narrow")])
    keyed(self.project, name, "opacity", [(0, "0.9", "linear"), (10, "0.9", "linear"), (20, half, "linear"),
      (29, "0.25", "linear")], shot=2)
    self.assertEqual(self.pieces(name), [(0, 15, [1, 2]), (15, 30, [1, 2, 3])])
    self.assertEqual((self.render(name)["piecesRendered"], self.render(name)["piecesRendered"]), (2, 0))
    changes = (("the last keyframe's value: frames 21 to 29", 29, "0.75", 1), ("a keyframe at 5: frames 1 to 9", 5, "0.5", 1),
      ("a keyframe past the shot's end at the last one's value", 40, "0.75", 0))
    for what, frame, level, rendered in changes:
      keyed(self.project, name, "opacity", [(frame, level, "linear")], shot=2)
      self.assertEqual(self.render(name)["piecesRendered"], rendered, what)
    self.assertEqual(self.pieces(name), [(0, 15, [1, 2]), (15, 30, [1, 2, 3])])

  def testAPiecesNameCoversBlendOpacityTransformAndTheOrderOfItsLayers(self):
    name = self.built([("V1", 0, 4, "blue"), ("V2", 0, 4, "window"), ("V3", 0, 4, "narrow")])
    changes = {"blend": lambda cut: edits.setBlend(cut, 2, None, "screen"),
      "trackBlend": lambda cut: edits.setBlend(cut, None, "V3", "add"),
      "opacity": lambda cut: edits.clearKeyframes(cut, 3, None, "opacity", half),
      "trackOpacity": lambda cut: edits.clearKeyframes(cut, None, "V2", "opacity", half),
      "position": lambda cut: edits.clearKeyframes(cut, 3, None, "positionY", Fraction(1, 3)),
      "largestScale": lambda cut: edits.setKeyframe(cut, 3, None, "scale", 40, Fraction(2), "linear", None),
      "order": lambda cut: edits.moveTrack(cut, "V3", 1)}
    key = lambda timeline: cutReview.CutRenderer(self.context(), loadTimeline(self.project, timeline)).pieceKey(
      cutReview.CutRenderer(self.context(), loadTimeline(self.project, timeline)).stretchPieces(0, 4)[0],
      Profile(None, False, "final", True))
    keys = {"asBuilt": key(name)}
    for what, change in changes.items():
      copy = self.built([("V1", 0, 4, "blue"), ("V2", 0, 4, "window"), ("V3", 0, 4, "narrow")], suffix=what)
      self.assertEqual(key(copy), keys["asBuilt"])
      self.edit(copy, change)
      keys[what] = key(copy)
    self.assertEqual(len(set(keys.values())), len(keys))

  def testADraftsPieceIsNamedByTheTimelinesOwnFrameToo(self):
    # The same shot moved by the same pixels in frames of two sizes lies elsewhere in a draft of one width.
    placed = [("V1", 0, 4, "blue"), ("V2", 0, 4, "narrow")]
    keys = []
    for suffix, size in (("small", (128, 128)), ("large", (256, 256))):
      name = self.built(placed, suffix=suffix, size=size)
      self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "positionX", Fraction(8)))
      renderer = cutReview.CutRenderer(self.context(), loadTimeline(self.project, name))
      keys.append(renderer.pieceKey(renderer.stretchPieces(0, 4)[0], Profile(64, False, "draft", False)))
    self.assertNotEqual(*keys)

  def testAValueSetToWhatItAlreadyIsOnEveryFrameRendersNothing(self):
    name = self.built([("V1", 0, 6, "blue"), ("V2", 0, 6, "ramp")])
    keyed(self.project, name, "positionX", [(0, 2, "linear"), (5, 7, "linear")], shot=2)
    self.assertEqual(self.render(name)["piecesRendered"], 1)
    # The same line written with a keyframe more, and the same values under another interpolation that gives them.
    keyed(self.project, name, "positionX", [(2, 4, "linear")], shot=2)
    keyed(self.project, name, "rotation", [(0, 0, "easeIn"), (5, 0, "hold")], shot=2)
    self.assertEqual(self.render(name)["piecesRendered"], 0)


if __name__ == "__main__":
  unittest.main()
