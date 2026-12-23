"""Masks as pixels: drawn shapes with their feather, combined, keyframed, in the picture's space and in the
frame's, mattes from another shot, the patch that paints something out, and the picture of a shot's masks. A white
still is masked over a blue one, so the red of the composite is the level the masks leave."""
import math
import unittest
from fractions import Fraction

from layerCut import build, composite, keyed, plain, timelineOf
from syntheticMedia import layerProject, layerSide, readPicture, roots, tools
from videoEdit import cutReview
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import CutRenderer
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, loadTimeline

side = layerSide


def setUpModule():
  global holder
  holder, _ = layerProject(roots, ramp="ramp.png", blue="blue.png", white="white.png", window="window.png",
    plain="plain.mp4")


def tearDownModule():
  holder.cleanup()


def levelOf(inside, feather):
  """The level a pixel has whose centre lies a distance inside a shape's edge, as the rule states it."""
  return math.floor(255 * max(0, min(1, 0.5 + inside / max(feather, 1))) + 0.5)


def insideBox(x, y, centre, size):
  beyond = (abs(x + 0.5 - centre[0]) - size[0] / 2, abs(y + 0.5 - centre[1]) - size[1] / 2)
  return -(math.hypot(max(beyond[0], 0), max(beyond[1], 0)) + min(max(beyond), 0))


def insideCircle(x, y, centre, radius):
  return radius - math.hypot(x + 0.5 - centre[0], y + 0.5 - centre[1])


def expected(level):
  """The levels [row][column] that level(x, y) gives over the frame."""
  return [[level(x, y) for x in range(side)] for y in range(side)]


def box(shape, centre, size, feather="0", space=None, combine="add", inverted=False, rotation=None):
  return edits.newMask(shape, combine, inverted, space, Fraction(feather), [Fraction(number) for number in centre],
    [Fraction(number) for number in size], rotation, None, None, None, None)


def matte(shot, channel, combine="add", inverted=False):
  return edits.newMask("matte", combine, inverted, None, None, None, None, None, None, None, shot, channel)


class MaskTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def masked(self, masks, placed=None, suffix=""):
    """A timeline of white over blue whose white shot, shot 2, has the masks given."""
    name = timelineOf(self, suffix)
    build(self.project, [("V1", 0, 4, "blue"), ("V2", 0, 4, "white")] if placed is None else placed, name)
    for mask in masks:
      self.edit(name, lambda cut: edits.setMask(cut, 2, None, mask))
    return name

  def left(self, name, frame=0):
    """What the masks leave of the white shot on a frame, as the red of the composite, [row][column]."""
    return composite(self.context(), name)[frame, 0].tolist()


class ShapeTests(MaskTestCase):
  def testARectangleOnWholePixelsIsSharpAndTheMaskedLayerNoLongerHidesWhatIsBelow(self):
    name = self.masked([box("rectangle", (32, 32), (32, 16))])
    cut = loadTimeline(self.project, name)
    self.assertEqual([piece.shots for piece in Layers(self.context(), cut).pieces(0, 4)], [[1, 2]])
    found = composite(self.context(), name)[0]
    inside = lambda x, y: 16 <= x < 48 and 24 <= y < 40
    self.assertEqual(found.tolist(), [expected(lambda x, y: 255 if inside(x, y) else 0)] * 2
      + [expected(lambda x, y: 255)])

  def testAFeatheredRectangleRampsOverItsFeatherHalfEitherSideOfItsLineAndRoundsItsCorners(self):
    name = self.masked([box("rectangle", (32, 30), (24, 20), feather="8")])
    self.assertEqual(self.left(name), expected(lambda x, y: levelOf(insideBox(x, y, (32, 30), (24, 20)), 8)))
    # Along the middle row the level goes from nothing four pixels outside the line to all four pixels inside.
    self.assertEqual(self.left(name)[30][14:26], [0, 0, 16, 48, 80, 112, 143, 175, 207, 239, 255, 255])

  def testAnEllipseIsRoundAndAnInvertedOneShowsWhatLiesOutsideIt(self):
    name = self.masked([box("ellipse", (30, 34), (40, 40), feather="6")])
    self.assertEqual(self.left(name), expected(lambda x, y: levelOf(insideCircle(x, y, (30, 34), 20), 6)))
    inverted = self.masked([box("ellipse", (30, 34), (40, 40), feather="6", inverted=True)], suffix="inverted")
    self.assertEqual(self.left(inverted), expected(lambda x, y: 255 - levelOf(insideCircle(x, y, (30, 34), 20), 6)))

  def testATurnedRectangleIsTheRectangleTurnedClockwiseAboutItsCentre(self):
    name = self.masked([box("rectangle", (32, 32), (40, 8), rotation=Fraction(90))])
    self.assertEqual(self.left(name), expected(lambda x, y: 255 if 28 <= x < 36 and 12 <= y < 52 else 0))

  def testAnOutlineIsFilledByTheEvenOddRuleAndACurvedOneBulgesBeyondItsStraightSides(self):
    points = [[Fraction(x), Fraction(y)] for x, y in ((8, 8), (56, 8), (56, 56), (8, 56))]
    outline = lambda curved: edits.newMask("outline", "add", False, None, None, None, None, None, points, curved, None, None)
    straight = self.left(self.masked([outline(False)]))
    self.assertEqual(straight, expected(lambda x, y: 255 if 8 <= x < 56 and 8 <= y < 56 else 0))
    curved = self.left(self.masked([outline(True)], suffix="curved"))
    # The curve through the four corners passes through each of them and swells out between them: the middle of a
    # side lies 48 / 8 = 6 pixels beyond the straight side.
    self.assertEqual([curved[32][x] for x in (1, 2, 3, 61, 62)], [0, 248, 255, 248, 0])
    self.assertEqual([curved[8][8], curved[7][7], curved[32][32]], [255, 0, 255])

  def testAShapeOfNoWidthCoversNothing(self):
    name = self.masked([box("ellipse", (32, 32), (0, 20))])
    self.assertEqual(self.left(name), expected(lambda x, y: 0))


class CombinedTests(MaskTestCase):
  def testMasksAddSubtractAndIntersectInTheirOrderByMaxAndMin(self):
    first = lambda x, y: levelOf(insideBox(x, y, (28, 32), (40, 40)), 4)
    second = lambda x, y: levelOf(insideCircle(x, y, (40, 32), 12), 4)
    rectangle = box("rectangle", (28, 32), (40, 40), feather="4")
    for combine, rule in (("add", lambda a, b: max(a, b)), ("subtract", lambda a, b: min(a, 255 - b)),
        ("intersect", min)):
      name = self.masked([rectangle, box("ellipse", (40, 32), (24, 24), feather="4", combine=combine)], suffix=combine)
      self.assertEqual(self.left(name), expected(lambda x, y: rule(first(x, y), second(x, y))), combine)

  def testAFirstMaskThatSubtractsTakesItsShapeOutOfTheWholePicture(self):
    name = self.masked([box("rectangle", (32, 32), (16, 16), combine="subtract")])
    self.assertEqual(self.left(name), expected(lambda x, y: 0 if 24 <= x < 40 and 24 <= y < 40 else 255))


class MovingTests(MaskTestCase):
  def testAKeyframedMaskHasItsValueOnEveryFrameAndFeatherIsOneOfThem(self):
    name = self.masked([box("rectangle", (16, 32), (16, 16))])
    keyed(self.project, name, "mask1.centreX", [(0, "16", "linear"), (3, "40", "linear")], shot=2)
    keyed(self.project, name, "mask1.feather", [(2, "0", "hold"), (3, "8", "hold")], shot=2)
    found = composite(self.context(), name)
    for frame, centre, feather in ((0, 16, 0), (1, 24, 0), (2, 32, 0), (3, 40, 8)):
      self.assertEqual(found[frame, 0].tolist(), expected(lambda x, y: levelOf(insideBox(x, y, (centre, 32), (16, 16)),
        feather)), frame)

  def testAShotWhoseMasksChangeIsCutEveryNinetySixFramesFromItsFirstAndOneWhoseMasksStayIsNot(self):
    name = self.masked([box("rectangle", (16, 32), (16, 16))], placed=[("V1", 0, 240, "blue"), ("V2", 10, 220, "white")])
    pieces = lambda: [(piece.first, piece.end) for piece in Layers(self.context(), loadTimeline(self.project, name)).pieces(0, 240)]
    self.assertEqual(pieces(), [(0, 10), (10, 230), (230, 240)])
    keyed(self.project, name, "mask1.centreX", [(0, "16", "linear"), (219, "40", "linear")], shot=2)
    self.assertEqual(pieces(), [(0, 10), (10, 106), (106, 202), (202, 230), (230, 240)])

  def testAMaskInThePicturesSpaceMovesWithItsShotAndOneInTheFramesStays(self):
    for space, left in (("picture", 26), ("frame", 16)):
      name = self.masked([box("rectangle", (24, 32), (16, 16), space=space)], suffix=space)
      self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "positionX", Fraction(10)))
      inside = lambda x, y: left <= x < left + 16 and 24 <= y < 40
      self.assertEqual(self.left(name), expected(lambda x, y: 255 if inside(x, y) else 0), space)

  def testAMaskInThePicturesSpaceIsScaledWithItsShotAboutTheAnchor(self):
    name = self.masked([box("rectangle", (32, 32), (16, 8))])
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "scale", Fraction(2)))
    self.assertEqual(self.left(name), expected(lambda x, y: 255 if 16 <= x < 48 and 24 <= y < 40 else 0))

  def testATrimOfAShotsHeadKeepsItsMasksOnTheirFrames(self):
    name = self.masked([box("rectangle", (16, 32), (16, 16))])
    keyed(self.project, name, "mask1.centreX", [(0, "16", "linear"), (3, "40", "linear")], shot=2)
    before = composite(self.context(), name)
    self.edit(name, lambda cut: edits.trimShot(cut, 2, "start", 2, "trim", "track"))
    after = composite(self.context(), name)
    self.assertEqual(after[2:, 0].tolist(), before[2:, 0].tolist())
    self.assertEqual(after[0, 0].tolist(), expected(lambda x, y: 0))


class MatteTests(MaskTestCase):
  def placed(self, source):
    return [("V1", 0, 4, "blue"), ("V3", 0, 4, "white"), ("V2", 1, 2, source)]

  def testAnAlphaMatteIsTheOtherShotsAlphaWhateverItsOpacityAndNothingWhereThatShotDoesNotLie(self):
    name = self.masked([matte(3, "alpha")], placed=self.placed("window"))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 3, None, "opacity", Fraction(0)))
    found = composite(self.context(), name)
    # window is opaque in its left half and has the alpha 4 * y in its right.
    self.assertEqual(found[1, 0].tolist(), expected(lambda x, y: 255 if x < 32 else 4 * y))
    self.assertEqual([found[frame, 0].tolist() for frame in (0, 3)], [expected(lambda x, y: 0)] * 2)

  def testABrightnessMatteIsTheOtherShotsWeightedBrightnessAndInvertsAndCombinesLikeAnyMask(self):
    brightness = lambda x, y: (54 * 4 * x + 183 * 4 * y + 128) // 256
    name = self.masked([matte(3, "brightness")], placed=self.placed("ramp"))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 3, None, "opacity", Fraction(0)))
    self.assertEqual(self.left(name, 1), expected(brightness))
    both = self.masked([box("rectangle", (32, 32), (32, 32)), matte(3, "brightness", "intersect", True)],
      placed=self.placed("ramp"), suffix="both")
    self.edit(both, lambda cut: edits.clearKeyframes(cut, 3, None, "opacity", Fraction(0)))
    inside = lambda x, y: 16 <= x < 48 and 16 <= y < 48
    self.assertEqual(self.left(both, 1), expected(lambda x, y: min(255 if inside(x, y) else 0, 255 - brightness(x, y))))

  def testAMatteIsAShotWithoutAMatteOrATransitionAndStaysWhileItIsOne(self):
    name = self.masked([matte(3, "alpha")], placed=self.placed("window"))
    for refused, operation in (("a matte is another shot", lambda cut: edits.removeShot(cut, 3, False, "track")),
        ("a matte is another shot", lambda cut: edits.setMask(cut, 3, None, matte(1, "alpha"))),
        ("a matte is another shot", lambda cut: edits.setMask(cut, 2, None, matte(2, "alpha")))):
      with self.assertRaisesRegex(Exception, refused):
        self.edit(name, operation)
    self.edit(name, lambda cut: edits.setMask(cut, 2, 1, None))
    self.edit(name, lambda cut: edits.removeShot(cut, 3, False, "track"))
    self.assertEqual(len(loadTimeline(self.project, name).entries), 2)


class CacheTests(MaskTestCase):
  def testAPiecesKeyHoldsItsMasksLevelsFrameByFrame(self):
    name = self.masked([box("rectangle", (16, 32), (16, 16))])
    key = lambda: [CutRenderer(self.context(), cut).pieceKey(piece, plain)
      for cut in [loadTimeline(self.project, name)] for piece in Layers(self.context(), cut).pieces(0, 4)]
    unmasked = self.masked([], suffix="unmasked")
    cut = loadTimeline(self.project, unmasked)
    first = key()
    self.assertNotEqual(first, [CutRenderer(self.context(), cut).pieceKey(piece, plain)
      for piece in Layers(self.context(), cut).pieces(0, 4)])
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "mask1.feather", Fraction(2)))
    second = key()
    self.assertNotEqual(first, second)
    # A keyframe that leaves the value on every frame of the shot as it was changes no key.
    self.edit(name, lambda cut: edits.setKeyframe(cut, 2, None, "mask1.feather", 9, Fraction(2), "linear", None))
    self.assertEqual(key(), second)


class PatchTests(MaskTestCase):
  def patch(self, name, shot, centre, size, takenFrom=None, heldFrame=None, track=None, feather="0"):
    self.edit(name, lambda cut: edits.patchShot(cut, shot, box("rectangle", centre, size, feather=feather, space="frame"),
      None if takenFrom is None else [Fraction(number) for number in takenFrom], heldFrame, track))

  def testAPatchLaysTheShotsOwnPictureFromBesideOverThePlaceInANewTrackJustAboveIt(self):
    name = timelineOf(self)
    build(self.project, [("V1", 0, 4, "ramp"), ("V2", 0, 4, "blue")], name)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(0)))
    self.patch(name, 1, (40, 32), (8, 8), takenFrom=(20, 32))
    cut = loadTimeline(self.project, name)
    self.assertEqual([(track.name, [entry.shot for entry in track.entries]) for track in cut.tracks],
      [("V1", [1]), ("patch1", [3]), ("V2", [2])])
    found = composite(self.context(), name)[0]
    # ramp's red is 4 * x: inside the patch the picture from 20 pixels to the left shows.
    self.assertEqual(found[0].tolist(), expected(lambda x, y: 4 * (x - 20) if 36 <= x < 44 and 28 <= y < 36 else 4 * x))
    self.assertEqual(found[1].tolist(), expected(lambda x, y: 4 * y))

  def testAPatchGoesOnTheTrackAboveWhereThatIsFreeAndHoldsTheFrameNamed(self):
    name = timelineOf(self)
    build(self.project, [("V1", 10, 20, "plain"), ("V2", 40, 5, "blue")], name)
    self.edit(name, lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 2)))
    self.patch(name, 1, (40, 32), (8, 8), heldFrame=13)
    cut = loadTimeline(self.project, name)
    track, patch = cut.located(3)
    self.assertEqual((track.name, patch.start, patch.length, patch.speed, patch.activeTake.sourceIn),
      ("V2", 10, 20, 0, Fraction(1, 2) + Fraction(3, 30)))
    self.assertEqual([(mask.shape, mask.space) for mask in patch.masks], [("rectangle", "frame")])
    shown = Layers(self.context(), cut).framesShown(patch, 10, 30)
    self.assertEqual(set(shown), {Layers(self.context(), cut).framesShown(cut.located(1)[1], 13, 14)[0]})

  def testAPatchOverPartOfAShotFollowsAMarkThatDriftsAndTakesFromTheSameDistanceAllAlong(self):
    name = timelineOf(self)
    build(self.project, [("V1", 0, 6, "ramp")], name)
    self.edit(name, lambda cut: edits.patchShot(cut, 1, box("rectangle", (40, 32), (8, 8), space="frame"),
      [Fraction(20), Fraction(32)], None, None, 2, 4, [Fraction(48), Fraction(32)]))
    patch = loadTimeline(self.project, name).located(2)[1]
    self.assertEqual((patch.start, patch.length), (2, 3))
    found = composite(self.context(), name)
    for frame, left in ((0, None), (2, 36), (3, 40), (4, 44), (5, None)):
      inside = lambda x, y: left is not None and left <= x < left + 8 and 28 <= y < 36
      self.assertEqual(found[frame, 0].tolist(), expected(lambda x, y: 4 * (x - 20) if inside(x, y) else 4 * x), frame)

  def testAPatchLaidInPlaceOfEarlierOnesTakesThemAwayAndTheirTrack(self):
    name = timelineOf(self)
    build(self.project, [("V1", 0, 2, "ramp"), ("V2", 0, 2, "blue")], name)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(0)))
    place = lambda **more: self.edit(name, lambda cut: edits.patchShot(cut, 1, box("rectangle", (32, 32), (8, 8),
      space="frame"), [Fraction(22), Fraction(32)], None, None, **more))
    place(mirrored=True)
    place(replaces=(3, 4))
    cut = loadTimeline(self.project, name)
    self.assertEqual([(track.name, [entry.shot for entry in track.entries]) for track in cut.tracks],
      [("V1", [1]), ("patch1", [5]), ("patch2", []), ("V2", [2])])
    self.assertEqual(composite(self.context(), name)[0, 0].tolist(),
      expected(lambda x, y: 4 * (x - 10) if 28 <= x < 36 and 28 <= y < 36 else 4 * x))
    for other in (1, 2):
      with self.assertRaises(ProjectError) as raised:
        place(replaces=(other,))
      self.assertEqual(str(raised.exception), "replaces names patches of shot 1: masked shots of its source on its "
        f"frames, on tracks above its own; shot {other} is not one")

  def testAMirroredPatchFillsThePlaceWithTheMeanOfItsTwoSides(self):
    name = timelineOf(self)
    build(self.project, [("V1", 0, 2, "ramp")], name)
    self.edit(name, lambda cut: edits.patchShot(cut, 1, box("rectangle", (32, 32), (8, 8), space="frame"),
      [Fraction(22), Fraction(32)], None, None, mirrored=True))
    cut = loadTimeline(self.project, name)
    self.assertEqual([(track.name, [(entry.shot, entry.opacity, entry.transform.positionX) for entry in track.entries])
      for track in cut.tracks], [("V1", [(1, 1, 0)]), ("patch1", [(2, 1, 10)]), ("patch2", [(3, Fraction(1, 2), -10)])])
    # ramp's red is 4 * x: the mean of the picture from ten pixels to the left and to the right is the picture.
    # Half opacity is the level 128 of 255, so the upper patch weighs a little more than the lower.
    inside = lambda x, y: 28 <= x < 36 and 28 <= y < 36
    self.assertEqual(composite(self.context(), name)[0, 0].tolist(),
      expected(lambda x, y: (2 * (4 * (x - 10) * 127 + 4 * (x + 10) * 128) + 255) // 510 if inside(x, y) else 4 * x))

  def testAPatchNeedsSomethingElseToShowAndATrackAboveItsShot(self):
    name = timelineOf(self)
    build(self.project, [("V1", 0, 4, "blue"), ("V2", 0, 4, "ramp")], name)
    with self.assertRaisesRegex(ProjectError, "give at least one"):
      self.patch(name, 2, (40, 32), (8, 8))
    with self.assertRaisesRegex(ProjectError, "track V1 is not above track V2"):
      self.patch(name, 2, (40, 32), (8, 8), takenFrom=(20, 32), track="V1")


class PictureTests(MaskTestCase):
  def testThePictureOfAShotsMasksShowsTheShotDimmedOutsideThemTheirLineAndWhatTheyLeave(self):
    name = self.masked([box("ellipse", (32, 32), (32, 32), feather="4")])
    result = cutReview.maskPicture(self.context(), name, 2, None, 1, 64)
    self.assertEqual((result["frame"], result["columns"], result["width"], result["shots"]),
      (1, ["masksOverShot", "matte", "asLaidOn", "result"], 4 * 64, [1, 2]))
    self.assertEqual(result["masks"][0]["onThisFrame"], {"feather": "4.000", "centreX": "32.000", "centreY": "32.000",
      "width": "32.000", "height": "32.000", "rotation": "0.000"})
    width, _, pixels = readPicture(result["file"])
    at = lambda tile, x, y: tuple(pixels[3 * ((y * width) + tile * 64 + x):][:3])
    # White inside the mask and dimmed outside it; the line of the ellipse, 16 from its centre, in yellow.
    self.assertEqual([at(0, 32, 32), at(0, 4, 4), at(0, 32, 16)], [(255, 255, 255), (90, 90, 90), (255, 220, 0)])
    self.assertEqual([at(1, 32, 32), at(1, 4, 4)], [(255, 255, 255), (0, 0, 0)])
    # As laid on, the checkerboard shows where the masks take the shot away; the result, which is a frame of an
    # encoded draft, has the blue below there.
    self.assertEqual([at(2, 32, 32), at(2, 4, 4)], [(255, 255, 255), (96, 96, 96)])
    self.assertEqual([[level >= 245 for level in at(3, 32, 32)], [level >= 245 for level in at(3, 4, 4)]],
      [[True, True, True], [False, False, True]])

  def testAShotWithoutMasksHasNoPictureOfThemAndTheFrameIsOneOfTheShots(self):
    name = self.masked([])
    with self.assertRaisesRegex(ProjectError, "shot 2 has no masks"):
      cutReview.maskPicture(self.context(), name, 2, None, None, 64)
    with self.assertRaisesRegex(ProjectError, "shot 1 has no masks"):
      cutReview.maskPicture(self.context(), name, 1, None, 9, 64)


if __name__ == "__main__":
  unittest.main()
