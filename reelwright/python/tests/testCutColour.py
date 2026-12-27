"""Colour as pixels: what each setting does to levels, a shot's settings and its track's one after the other,
keyframes, the table of a .cube file, adjustment layers, and the match of one shot's colour to another's. The
stills hold known levels, so every expectation is worked out from the stated formulas; a rendered level may lie a
level from the formula, because a picture's colour is taken from between the entries of a table."""
import os
import tempfile
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, keyed, plain, timelineOf
from syntheticMedia import layerSide, makeStill, readPicture, roots, tools
from videoEdit import colourReview, projectFiles, shotColour, sourceLibrary
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import CutRenderer
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import ColourTable, changeTimeline, loadTimeline

side = layerSide
# The levels of the stills at (x, y): tones holds a spread of colours, and the others are tones seen through
# another camera: a straight line per channel, and a bend.
tones = lambda x, y: (40 + 2 * x, 60 + 2 * y, 100 + x + y)
shiftedBy = ((0.8, 20), (1.1, -10), (0.9, 5))
shifted = lambda x, y: tuple(round(slope * level + offset) for level, (slope, offset) in zip(tones(x, y), shiftedBy))
bent = lambda x, y: tuple(round(255 * (level / 255) ** 1.4) for level in tones(x, y))


def setUpModule():
  global holder
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  os.makedirs(os.path.join(holder.name, "media"))
  for name, pixel in (("tones", tones), ("shifted", shifted), ("bent", bent), ("grey", lambda x, y: (4 * x, 4 * x, 4 * x)),
      ("white", lambda x, y: (255, 255, 255))):
    path = makeStill(os.path.join(holder.name, "media", f"{name}.png"), side, side, pixel)
    sourceLibrary.logSource(tools, roots, holder.name, path, name, False)


def tearDownModule():
  holder.cleanup()


def levels(pixel):
  """The levels [channel][row][column] of a still."""
  return numpy.array([[[pixel(x, y)[channel] for x in range(side)] for y in range(side)] for channel in range(3)],
    dtype=numpy.float64)


def held(values):
  return numpy.clip(values, 0, 255)


def brightness(picture):
  return 0.2126 * picture[0] + 0.7152 * picture[1] + 0.0722 * picture[2]


class ColourTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def built(self, placed=None, suffix=""):
    name = timelineOf(self, suffix)
    build(self.project, [("V1", 0, 4, "tones")] if placed is None else placed, name)
    return name

  def coloured(self, name, shot=1, track=None, curves=None, table=None, **numbers):
    self.edit(name, lambda cut: edits.setColour(cut, None if track else shot, track,
      {key: Fraction(value) for key, value in numbers.items()}, curves or {}, table, False))

  def furthest(self, found, wanted):
    """How far the levels found lie from those the formula gives, at most."""
    return float(numpy.abs(found - numpy.floor(held(wanted) + 0.5)).max())


class SettingTests(ColourTestCase):
  def testAShotWithoutColourSettingsIsUntouched(self):
    name = self.built()
    self.assertEqual(composite(self.context(), name)[0].tolist(), levels(tones).tolist())

  def testExposureMultipliesEveryChannelByTwoToTheStopsOverTwoPointTwo(self):
    name = self.built()
    self.coloured(name, exposure="1")
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0], levels(tones) * 2 ** (1 / 2.2)), 1)
    self.coloured(name, exposure="-2")
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0], levels(tones) * 2 ** (-2 / 2.2)), 1)

  def testContrastTurnsAboutTheMiddleLevel(self):
    name = self.built()
    self.coloured(name, contrast="1.5")
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0], 127.5 + (levels(tones) - 127.5) * 1.5), 2)

  def testSaturationMovesEveryChannelFromTheBrightnessAndNoneMakesGrey(self):
    name = self.built()
    self.coloured(name, saturation="1.6")
    picture = levels(tones)
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0], brightness(picture)
      + (picture - brightness(picture)) * 1.6), 1)
    self.coloured(name, saturation="0")
    found = composite(self.context(), name)[0]
    self.assertLessEqual(self.furthest(found, numpy.stack([brightness(picture)] * 3)), 1)

  def testWarmthRaisesRedAndLowersBlueAndLeavesGreen(self):
    name = self.built()
    self.coloured(name, warmth="2")
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0],
      levels(tones) * numpy.array([2 ** 0.5, 1, 2 ** -0.5])[:, None, None]), 1)

  def testACurveIsStraightLinesThroughItsPointsAndAChannelsCurveComesBeforeTheMaster(self):
    name = self.built([("V1", 0, 2, "grey")])
    red = [(Fraction(0), Fraction(0)), (Fraction(100), Fraction(200)), (Fraction(255), Fraction(255))]
    master = [(Fraction(0), Fraction(20)), (Fraction(255), Fraction(235))]
    self.coloured(name, curves={"red": red, "master": master})
    through = lambda points, values: numpy.interp(values, [float(x) for x, _ in points], [float(y) for _, y in points])
    grey = levels(lambda x, y: (4 * x, 4 * x, 4 * x))
    wanted = numpy.stack([through(master, through(red, grey[0])), through(master, grey[1]), through(master, grey[2])])
    found = composite(self.context(), name)[0]
    # Away from a bend of a curve a level is within one of the curve; at the bend the table's entries, four
    # levels apart, cut the corner.
    bend = numpy.abs(grey[0] - 100) < 6
    self.assertLessEqual(self.furthest(found[:, ~bend], wanted[:, ~bend]), 1)
    self.assertLessEqual(self.furthest(found, wanted), 3)

  def testTheSettingsApplyInTheirStatedOrderAndAShotsOwnBeforeItsTracks(self):
    name = self.built()
    self.coloured(name, exposure="1", contrast="0.8", saturation="1.2", warmth="-1")
    picture = levels(tones) * numpy.array([2 ** (-1 / 4 + 1 / 2.2), 2 ** (1 / 2.2), 2 ** (1 / 4 + 1 / 2.2)])[:, None, None]
    picture = 127.5 + (picture - 127.5) * 0.8
    own = held(brightness(picture) + (picture - brightness(picture)) * 1.2)
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0], own), 2)
    self.coloured(name, track="V1", contrast="1.4")
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0], 127.5 + (own - 127.5) * 1.4), 3)

  def testSettingsLeftOutStayAndResetPutsBackWhatChangesNothing(self):
    name = self.built()
    self.coloured(name, exposure="1")
    self.coloured(name, contrast="1.2")
    colour = loadTimeline(self.project, name).located(1)[1].colour
    self.assertEqual((colour.exposure, colour.contrast), (1, Fraction("1.2")))
    self.edit(name, lambda cut: edits.setColour(cut, 1, None, {"warmth": Fraction(1)}, {}, None, True))
    colour = loadTimeline(self.project, name).located(1)[1].colour
    self.assertEqual((colour.exposure, colour.contrast, colour.warmth, colour.curves), (0, 1, 1, None))


class MovingTests(ColourTestCase):
  def testAKeyframedNumberHasItsValueOnEveryFrameAndTheShotIsCutEveryNinetySixFrames(self):
    name = self.built([("V1", 0, 200, "tones")])
    keyed(self.project, name, "exposure", [(0, "0", "linear"), (3, "1.5", "linear")], shot=1)
    found = composite(self.context(), name, 0, 5)
    # Where a channel reaches 255 and is held there, the table's entries cut the corner by a level more.
    for frame, stops in enumerate((0, 0.5, 1, 1.5, 1.5)):
      self.assertLessEqual(self.furthest(found[frame], levels(tones) * 2 ** (stops / 2.2)), 2, frame)
    cut = loadTimeline(self.project, name)
    self.assertEqual([(piece.first, piece.end) for piece in Layers(self.context(), cut).pieces(0, 200)],
      [(0, 96), (96, 192), (192, 200)])

  def testATracksKeyframesCountTheTimelinesFramesAndAColouredPieceHasItsNumbersInItsKey(self):
    name = self.built([("V1", 2, 4, "tones")])
    keys = lambda: [CutRenderer(self.context(), cut).pieceKey(piece, plain)
      for cut in [loadTimeline(self.project, name)] for piece in Layers(self.context(), cut).pieces(2, 6)]
    before = keys()
    keyed(self.project, name, "saturation", [(2, "1", "hold"), (4, "0", "hold")], track="V1")
    self.assertNotEqual(keys(), before)
    found = composite(self.context(), name, 2, 6)
    picture = levels(tones)
    # A setting that is keyframed goes through the table on every frame, also where its numbers change nothing.
    self.assertLessEqual(self.furthest(found[0], picture), 1)
    self.assertLessEqual(self.furthest(found[2], numpy.stack([brightness(picture)] * 3)), 1)


class TableTests(ColourTestCase):
  def cube(self, lines):
    path = os.path.join(self.project, "media", f"{timelineOf(self)}.cube")
    with open(path, "w", encoding="ascii") as cubeFile:
      cubeFile.write("\n".join(lines) + "\n")
    sha256, size = tools.cache.contentOf(path)
    return path, ColourTable(file=roots.referenceFor(self.project, path), sha256=sha256, size=size)

  def testATableOfThreeDimensionsIsReadWithRedFastestAndTakenBetweenItsEntries(self):
    # Two entries a side: red and blue change places and green is turned round.
    corners = [f"{blue} {1 - green} {red}" for blue in (0, 1) for green in (0, 1) for red in (0, 1)]
    _, table = self.cube(["TITLE \"swap\"", "# a comment", "LUT_3D_SIZE 2", *corners])
    name = self.built()
    self.coloured(name, table=table)
    picture = levels(tones)
    self.assertLessEqual(self.furthest(composite(self.context(), name)[0],
      numpy.stack([picture[2], 255 - picture[1], picture[0]])), 1)

  def testATableOfOneDimensionWorksOnEachChannelOverTheInputsItStates(self):
    _, table = self.cube(["LUT_1D_SIZE 3", "LUT_1D_INPUT_RANGE 0.0 1.0", "0 0 1", "0.25 0.5 0.5", "1 1 0"])
    name = self.built([("V1", 0, 2, "grey")])
    self.coloured(name, table=table)
    grey = levels(lambda x, y: (4 * x, 4 * x, 4 * x))[0]
    wanted = numpy.stack([numpy.interp(grey, [0, 127.5, 255], [0, 63.75, 255]), grey, 255 - grey])
    found = composite(self.context(), name)[0]
    bend = numpy.abs(grey - 127.5) < 6
    self.assertLessEqual(self.furthest(found[:, ~bend], wanted[:, ~bend]), 1)

  def testATableWhoseFileHoldsOtherContentThanWasSetStopsTheRender(self):
    path, table = self.cube(["LUT_1D_SIZE 2", "0 0 0", "1 1 1"])
    name = self.built()
    self.coloured(name, table=table)
    with open(path, "a", encoding="ascii") as cubeFile:
      cubeFile.write("# changed\n")
    with self.assertRaisesRegex(ProjectError, "does not hold the colour table that was set"):
      composite(self.context(), name)

  def testATableOfAnotherSizeThanTheTimelineStatesStopsTheRender(self):
    path, table = self.cube(["LUT_1D_SIZE 2", "0 0 0", "1 1 1"])
    name = self.built()
    self.coloured(name, table=table)
    def stated(cut):
      cut.located(1)[1].colour.lut.size += 1
      return cut
    changeTimeline(self.project, name, stated)
    with self.assertRaisesRegex(ProjectError, f"that had the SHA-256 {table.sha256} and {table.size + 1} bytes, and the "
        f"file has {table.sha256} and {table.size}"):
      composite(self.context(), name)

  def testAFileThatIsNoTableIsRefusedWithTheLine(self):
    path, _ = self.cube(["LUT_3D_SIZE 2", "0 0 0", "one two three"])
    with self.assertRaisesRegex(ProjectError, "line 3 of .* is no line of a .cube file: 'one two three'"):
      shotColour.readCube(path)
    path, _ = self.cube(["LUT_3D_SIZE 2", "0 0 0"])
    with self.assertRaisesRegex(ProjectError, "states a 3D table of 8 entries .* and holds 1"):
      shotColour.readCube(path)


class AdjustmentTests(ColourTestCase):
  def adjusted(self, suffix="", **numbers):
    name = self.built([("V1", 0, 4, "tones")], suffix)
    self.edit(name, lambda cut: edits.addTrack(cut, "grade"))
    self.edit(name, lambda cut: edits.placeShot(cut, "grade", 1, 2, edits.newTake("a", None, Fraction(0), False),
      Fraction(1), "place", "track"))
    self.coloured(name, shot=2, **numbers)
    return name

  def testAnAdjustmentAppliesItsColourToTheFrameBelowItOnItsFramesAndHidesNothing(self):
    name = self.adjusted(exposure="-1")
    cut = loadTimeline(self.project, name)
    self.assertEqual([(piece.first, piece.end, piece.shots) for piece in Layers(self.context(), cut).pieces(0, 4)],
      [(0, 1, [1]), (1, 3, [1, 2]), (3, 4, [1])])
    found = composite(self.context(), name)
    self.assertEqual([found[frame].tolist() for frame in (0, 3)], [levels(tones).tolist()] * 2)
    for frame in (1, 2):
      self.assertLessEqual(self.furthest(found[frame], levels(tones) * 2 ** (-1 / 2.2)), 1)

  def testAnAdjustmentWorksWhereItsMasksLeaveItAndAtItsOpacity(self):
    name = self.adjusted(saturation="0")
    self.edit(name, lambda cut: edits.setMask(cut, 2, None, edits.newMask("rectangle", "add", False, None, None,
      [Fraction(16), Fraction(32)], [Fraction(32), Fraction(64)], None, None, None, None, None)))
    picture = levels(tones)
    grey = numpy.stack([brightness(picture)] * 3)
    found = composite(self.context(), name)[1]
    self.assertEqual(found[:, :, 32:].tolist(), picture[:, :, 32:].tolist())
    self.assertLessEqual(self.furthest(found[:, :, :32], grey[:, :, :32]), 1)
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(1, 2)))
    half = composite(self.context(), name)[1]
    self.assertLessEqual(self.furthest(half[:, :, :32], (picture[:, :, :32] * 127 + grey[:, :, :32] * 128) / 255), 1)

  def testAnAdjustmentHasNoPictureSoItTakesNoTransformSpeedOrTransition(self):
    name = self.adjusted()
    for operation in (lambda cut: edits.clearKeyframes(cut, 2, None, "scale", Fraction(2)),
        lambda cut: edits.setShotSpeed(cut, 2, Fraction(2), None),
        lambda cut: edits.slipShot(cut, 2, None, Fraction(1))):
      with self.assertRaisesRegex(Exception, "is an adjustment"):
        self.edit(name, operation)
    self.edit(name, lambda cut: edits.trimShot(cut, 2, "start", 1, "trim", "track"))
    self.assertEqual([(entry.start, entry.length) for entry in loadTimeline(self.project, name).track("grade").entries],
      [(2, 1)])


class MatchTests(ColourTestCase):
  def matched(self, target, method, **more):
    name = self.built([("V1", 0, 4, "tones"), ("V1", 4, 4, target)], suffix=method)
    arguments = {"frameCount": 2, "frame": None, "toFrame": None, "region": None, "toRegion": None, **more}
    _, report = colourReview.matchColour(self.context(), name, 2, 1, method, **arguments)
    return name, report

  def testAMatchByMeanAndSpreadUndoesAStraightLinePerChannelAndReportsTheDistanceBeforeAndAfter(self):
    name, report = self.matched("shifted", "meanAndSpread")
    reference, target = levels(tones), levels(shifted)
    means = lambda picture: [round(float(picture[channel].mean()), 2) for channel in range(3)]
    self.assertEqual((report["reference"]["mean"], report["before"]["mean"]), (means(reference), means(target)))
    # Before, each channel lies as far from the reference as the line moved it; after, within a level.
    self.assertEqual(report["before"]["perChannel"], [round(float(numpy.abs(numpy.sort(reference[channel].ravel())
      - numpy.sort(target[channel].ravel())).mean()), 2) for channel in range(3)])
    self.assertLessEqual(report["after"]["distance"], 0.6)
    self.assertLessEqual(max(abs(found - wanted) for found, wanted in zip(report["after"]["mean"], means(reference))), 1)
    self.assertLessEqual(self.furthest(composite(self.context(), name, 4, 5)[0], reference), 2)
    # The curves are the lines back: the red one has the slope 1 / 0.8.
    (lowIn, lowOut), (highIn, highOut) = [[float(Fraction(level)) for level in point] for point in report["curves"]["red"]]
    self.assertAlmostEqual((highOut - lowOut) / (highIn - lowIn), 1 / 0.8, delta=0.01)

  def testTheMethodMeasureWritesNothingAndTellsHowFarApartTheShotsRender(self):
    name, straight = self.matched("shifted", "meanAndSpread")
    before = loadTimeline(self.project, name)
    arguments = {"frameCount": 2, "frame": None, "toFrame": None, "region": None, "toRegion": None}
    (unchanged, same), report = colourReview.matchColour(self.context(), name, 2, 1, "measure", **arguments)
    self.assertEqual((unchanged, same, loadTimeline(self.project, name)), (before, before, before))
    self.assertEqual((sorted(report), report["asItRenders"], report["reference"]), (["asItRenders", "frames", "measured",
      "method", "reference", "shot", "toFrames", "toShot"], straight["after"], straight["reference"]))

  def testAMatchByToneGivesTheThreeChannelsOneLineFromTheBrightnessAlone(self):
    _, report = self.matched("shifted", "tone")
    reference, target = levels(tones), levels(shifted)
    shares = numpy.array([0.2126, 0.7152, 0.0722])
    grey = lambda picture: numpy.tensordot(shares, picture.astype(float), axes=1)
    slope = grey(reference).std() / grey(target).std()
    self.assertEqual(report["curves"]["red"], report["curves"]["green"])
    self.assertEqual(report["curves"]["red"], report["curves"]["blue"])
    (lowIn, lowOut), (highIn, highOut) = [[float(Fraction(level)) for level in point] for point in report["curves"]["red"]]
    self.assertAlmostEqual((highOut - lowOut) / (highIn - lowIn), slope, delta=0.01)
    self.assertAlmostEqual(lowOut + (grey(target).mean() - lowIn) * slope, grey(reference).mean(), delta=0.1)

  def testAMatchByQuantilesFollowsABendThatMeanAndSpreadCannot(self):
    _, straight = self.matched("bent", "meanAndSpread")
    name, report = self.matched("bent", "quantiles")
    self.assertLess(report["after"]["distance"], straight["after"]["distance"])
    self.assertLessEqual(report["after"]["distance"], 1.0)
    self.assertGreater(report["before"]["distance"], 20)
    self.assertLessEqual(self.furthest(composite(self.context(), name, 4, 5)[0], levels(tones)), 4)

  def testAMatchReplacesTheShotsSettingsAndMeasuresInsideARegionOrOnOneFrame(self):
    name = self.built([("V1", 0, 4, "tones"), ("V1", 4, 4, "shifted")])
    self.coloured(name, shot=2, exposure="2")
    _, report = colourReview.matchColour(self.context(), name, 2, 1, "meanAndSpread", 2, 5, 1,
      [Fraction(0), Fraction(0), Fraction(32), Fraction(32)], [Fraction(0), Fraction(0), Fraction(32), Fraction(32)])
    colour = loadTimeline(self.project, name).located(2)[1].colour
    self.assertEqual((colour.exposure, colour.curves is not None, report["frames"], report["toFrames"]), (0, True, [5], [1]))
    corner = levels(tones)[:, :32, :32]
    self.assertEqual(report["reference"]["mean"], [round(float(corner[channel].mean()), 2) for channel in range(3)])
    # The picture of what was measured holds each shot's region, here enlarged to the tile: the second tile's top
    # left pixel is the reference's.
    width, _, pixels = readPicture(report["measured"])
    self.assertEqual((width, tuple(pixels[3 * 64:3 * 64 + 3])), (128, tones(0, 0)))
    self.assertLessEqual(report["after"]["distance"], 0.6)

  def testAMatchByMeanMovesEveryLevelOfAChannelByTheDifferenceOfTheMeans(self):
    _, report = self.matched("shifted", "mean")
    reference, target = levels(tones), levels(shifted)
    for channel, name in enumerate(shotColour.channels):
      moved = float(reference[channel].mean() - target[channel].mean())
      (lowIn, lowOut), (highIn, highOut) = [[float(Fraction(level)) for level in point] for point in report["curves"][name]]
      self.assertEqual((round(highOut - highIn, 2), round(lowOut - lowIn, 2)), (round(moved, 2), round(moved, 2)), name)
    self.assertLessEqual(max(abs(found - wanted) for found, wanted in zip(report["after"]["mean"],
      [float(reference[channel].mean()) for channel in range(3)])), 1)

  def testAMatchNeedsTwoShotsWithPicturesAndAKnownMethod(self):
    name = self.built([("V1", 0, 4, "tones"), ("V1", 4, 4, "shifted")])
    with self.assertRaisesRegex(ProjectError, r"the region \['40', '0', '32', '32'\] does not lie inside the frame, which is 64 by 64"):
      colourReview.matchColour(self.context(), name, 2, 1, "mean", 2, None, None,
        [Fraction(40), Fraction(0), Fraction(32), Fraction(32)], None)
    for arguments, problem in (((2, 2, "meanAndSpread", 2, None, None, None, None), "a shot is matched to another shot"),
        ((2, 1, "histogram", 2, None, None, None, None), "a match's method is mean, meanAndSpread, quantiles, tone or, to write nothing, measure"),
        ((2, 1, "quantiles", 0, None, None, None, None), "measured on 1 to 24 of its frames"),
        ((2, 1, "quantiles", 2, 1, None, None, None), "frame 1 is not one of shot 2's")):
      with self.assertRaisesRegex(ProjectError, problem):
        colourReview.matchColour(self.context(), name, *arguments)


class PictureTests(ColourTestCase):
  def testTheColourPictureShowsAShotWithoutAndWithItsSettingsBetweenItsNeighboursWithTheirStatistics(self):
    name = self.built([("V1", 0, 4, "white"), ("V1", 4, 4, "tones"), ("V1", 8, 4, "shifted")])
    self.coloured(name, shot=2, saturation="0")
    result = colourReview.colourPicture(self.context(), name, 2, None, None, 64, None)
    picture = levels(tones)
    self.assertEqual([(tile["what"], tile["shot"], tile["frame"]) for tile in result["tiles"]],
      [("before it", 1, 3), ("without its colour", 2, 5), ("with its colour", 2, 5), ("after it", 3, 8)])
    self.assertEqual((result["tiles"][0]["mean"], result["tiles"][0]["spread"]), ([255.0] * 3, [0.0] * 3))
    self.assertEqual(result["tiles"][1]["mean"], [round(float(picture[channel].mean()), 2) for channel in range(3)])
    grey = float(brightness(picture).mean())
    self.assertTrue(all(abs(level - grey) <= 1 for level in result["tiles"][2]["mean"]), result["tiles"][2]["mean"])
    # The distance is measured at 256 shares of the pixels, which holds it to within a tenth of a level.
    self.assertEqual([round(distance, 1) for distance in result["distanceToTheShotBefore"]["without"]["perChannel"]],
      [round(float(255 - picture[channel].mean()), 1) for channel in range(3)])
    width, _, pixels = readPicture(result["file"])
    at = lambda tile, x, y: tuple(pixels[3 * (y * width + tile * 64 + x):][:3])
    self.assertEqual((result["width"], at(0, 10, 10), at(1, 10, 20)), (4 * 64, (255, 255, 255), tones(10, 20)))
    self.assertEqual(len(set(at(2, 10, 20))), 1)

  def testAScopeOfEachTileIsDrawnInASecondRow(self):
    name = self.built([("V1", 0, 4, "tones")])
    result = colourReview.colourPicture(self.context(), name, 1, None, 2, 64, ["histogram"])
    self.assertEqual((len(result["tiles"]), result["height"], result["width"]), (2, 2 * result["tileHeight"], 2 * 64))
    with self.assertRaisesRegex(ProjectError, "a scope is one of"):
      colourReview.colourPicture(self.context(), name, 1, None, 2, 64, ["spectrum"])


class TrapTests(unittest.TestCase):
  def testHaldclutTakesALevelFromBetweenTheEntriesOfTheLatticeToWithinOneLevel(self):
    """What the colour settings lean on: a table that leaves every lattice colour as it is gives back every level
    of a ramp to within one, and the same on every run."""
    hald = shotColour.haldOf([])
    with tempfile.TemporaryDirectory() as folder:
      table, ramp = os.path.join(folder, "table.rgb"), os.path.join(folder, "ramp.rgb")
      hald.tofile(table)
      numpy.array([[(level, 255 - level, (level * 7) % 256) for level in range(256)]], dtype=numpy.uint8).tofile(ramp)
      raw = lambda size, path: ["-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", size, "-i", path]
      output, _ = tools.runFFmpeg([*raw("256x1", ramp), *raw("512x512", table), "-filter_complex",
        "[0:0]format=gbrap,format=rgba[picture];[picture][1:0]haldclut=interp=tetrahedral,format=gbrap", "-frames:v", "1",
        "-f", "rawvideo",
        "-pix_fmt", "rgba", "-"])
    found = numpy.frombuffer(output, dtype=numpy.uint8).reshape(256, 4).astype(int)
    wanted = numpy.array([(level, 255 - level, (level * 7) % 256, 255) for level in range(256)])
    self.assertEqual((int(numpy.abs(found - wanted).max()), found[:, 3].tolist()), (1, [255] * 256))


if __name__ == "__main__":
  unittest.main()
