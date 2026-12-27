"""Grading through the project: wheels, ranges of colour, named grades and their .cube files as levels of a rendered
composite, a shot balanced by a point and by measurement, a whole track matched to one shot, scopes, and drift inside a
clip against a drift that was put in."""
import os
import tempfile
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, rounding, timelineOf
from syntheticMedia import layerSide, makeStill, pixelAt, readPicture, roots, runFFmpeg, tools
from videoEdit import (clipMeasures, colourDrift, colourFormulas, colourGrades, colourReview, projectFiles,
  shotColour, sourceLibrary)
from videoEdit import timelineEdits as edits
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, loadTimeline

side = layerSide
tones = lambda x, y: (40 + 2 * x, 60 + 2 * y, 100 + x + y)
# A blue sky over a brown ground, with a grey stone that carries a warm cast.
scene = lambda x, y: (150, 120, 100) if 20 <= x < 40 and 40 <= y < 60 else (60, 90, 190) if y < 32 else (120, 85, 40)
count = 72


def clipOf(strayed):
  """Frames of a scene of coloured tiles; strayed(frame) gives each frame's levels from the first frame's."""
  tiles = numpy.random.default_rng(8).integers(40, 200, (9, 16, 3)).astype(numpy.float64)
  first = numpy.repeat(numpy.repeat(tiles, 18, axis=0), 18, axis=1)[:160, :240]
  return [numpy.clip(numpy.round(strayed(frame, first.copy())), 0, 255).astype(numpy.uint8) for frame in range(count)]


def drifting(frame, levels):
  """Warmer, brighter in the dark and flatter with every frame."""
  way = frame / (count - 1)
  return levels * (1 - 0.15 * way) + numpy.array([26, 14, 2]) * way


def drawnOver(frame, levels):
  """The drift with a white bar that crosses the picture and four frames of flash."""
  levels = drifting(frame, levels)
  levels[:, 3 * frame:3 * frame + 40] = 250
  return levels + 90 if 30 <= frame < 34 else levels


def flooded(frame, levels):
  return levels if frame < 20 else levels * 0 + 250 - 40 * numpy.random.default_rng(frame).random(levels.shape)


def setUpModule():
  global holder
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  media = os.path.join(holder.name, "media")
  os.makedirs(media)
  for name, pixel in (("tones", tones), ("scene", scene), ("warm", lambda x, y: tuple(min(255, level + more) for level, more
      in zip(scene(x, y), (30, 5, -25))))):
    sourceLibrary.logSource(tools, roots, holder.name, makeStill(os.path.join(media, f"{name}.png"), side, side, pixel), name, False)
  for name, strayed in (("drifting", drawnOver), ("steady", lambda frame, levels: levels), ("flooded", flooded)):
    path = os.path.join(media, f"{name}.mkv")
    runFFmpeg(["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "240x160", "-r", "24", "-i", "-", "-c:v", "ffv1", "-pix_fmt", "gbrp",
      path], b"".join(frame.tobytes() for frame in clipOf(strayed)))
    sourceLibrary.logSource(tools, roots, holder.name, path, name, False)


def tearDownModule():
  holder.cleanup()


def levelsOf(pixel):
  return numpy.array([[pixel(x, y) for x in range(side)] for y in range(side)], dtype=numpy.float64)


class GradingTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def built(self, placed, suffix="", size=(side, side), rate="30"):
    name = timelineOf(self, suffix)
    build(self.project, placed, name, size, rate)
    return name

  def colour(self, name, shot=1, track=None, numbers=None, **more):
    self.edit(name, lambda cut: edits.setColour(cut, None if track else shot, track, numbers or {}, more.pop("curves", {}), None,
      False, **more))

  def shown(self, name):
    return composite(self.context(), name)[0].transpose(1, 2, 0).astype(numpy.float64)

  def refusal(self, action):
    with self.assertRaises(Exception) as raised:
      action()
    return str(raised.exception)


class SettingTests(GradingTestCase):
  def testTheNewSettingsReachThePictureAsTheirFormulasSay(self):
    name = self.built([("V1", 0, 2, "tones")])
    numbers = {"tint": Fraction(1), "hue": Fraction(20), "vibrance": Fraction(1, 2), "highlights": Fraction(-1, 2),
      "shadows": Fraction(1, 2)}
    wheels = {"lift": [Fraction(1, 50), Fraction(0), Fraction(1, 25)], "gamma": [Fraction(11, 10)] * 3, "gain": [Fraction(1),
      Fraction(19, 20), Fraction(21, 20)]}
    self.colour(name, numbers=numbers, wheels=wheels)
    colours = levelsOf(tones).reshape(-1, 3) / 255
    wanted = colourFormulas.recovered(colourFormulas.balanced(colours, 0, 1), -0.5, 0.5)
    wanted = colourFormulas.wheeled(wanted, [0.02, 0, 0.04], [1.1] * 3, [1, 0.95, 1.05])
    wanted = colourFormulas.saturated(colourFormulas.turned(wanted, 20), 1, 0.5)
    self.assertLessEqual(float(numpy.abs(self.shown(name).reshape(-1, 3) - numpy.clip(wanted, 0, 1) * 255).max()), rounding)

  def testAWheelsNumberIsKeyframedByItsName(self):
    name = self.built([("V1", 0, 3, "tones")])
    self.assertIn("got 'gain.red'", self.refusal(lambda: self.edit(name, lambda cut: edits.setKeyframe(cut, 1, None, "gain.red", 0,
      Fraction(1), "linear", None))))
    self.colour(name, wheels={"gain": [Fraction(1)] * 2 + [Fraction(1, 2)]})
    for frame, level in ((0, 1), (2, 0)):
      self.edit(name, lambda cut: edits.setKeyframe(cut, 1, None, "gain.red", frame, Fraction(level), "linear", None))
    red = composite(self.context(), name)[:, 0]
    picture = levelsOf(tones)[..., 0]
    for frame, share in enumerate((1, 0.5, 0)):
      self.assertLessEqual(float(numpy.abs(red[frame] - picture * share).max()), rounding)

  def testARangeChangesTheSkyAloneAndItsMatteShowsWhat(self):
    name = self.built([("V1", 0, 2, "scene")])
    bounds = colourReview.rangeAbout("#3C5ABE")
    self.assertEqual((bounds["hue"], bounds["hueWidth"]), (226, 40))
    self.edit(name, lambda cut: edits.setColourRange(cut, 1, None, None, bounds, {"exposure": Fraction(-1), "saturation":
      Fraction(1, 2)}, False))
    found, picture = self.shown(name), levelsOf(scene)
    self.assertLessEqual(float(numpy.abs(found[32:] - picture[32:]).max()), rounding)
    dark = numpy.array([60, 90, 190]) * 2 ** (-1 / 2.2)
    grey = float(dark @ [0.2126, 0.7152, 0.0722])
    self.assertLessEqual(float(numpy.abs(found[5, 5] - (grey + (dark - grey) / 2)).max()), 1.5)
    shown = colourReview.colourPicture(self.context(), name, 1, None, None, 64, ["vectorscope"], 1)
    self.assertEqual(shown["height"], 3 * shown["tileHeight"])
    matte = readPicture(shown["file"])
    top = 2 * shown["tileHeight"]
    self.assertEqual((pixelAt(matte, 10, top + 10), pixelAt(matte, 10, top + 55)), ((255, 255, 255), (0, 0, 0)))

  def testAGradeIsNamedByShotsAndChangesThemAllAndItsCubeSaysTheSame(self):
    name = self.built([("V1", 0, 2, "tones"), ("V1", 2, 2, "tones")])
    self.colour(name, numbers={"saturation": Fraction(3, 2), "warmth": Fraction(1)})
    colourGrades.setGrade(self.project, "dusk", loadTimeline(self.project, name).located(1)[1].colour)
    own = self.shown(name)
    self.edit(name, lambda cut: edits.setColour(cut, 1, None, {}, {}, None, True, grade="dusk"))
    self.colour(name, shot=2, grade="dusk")
    both = composite(self.context(), name)
    self.assertEqual([both[frame].transpose(1, 2, 0).tolist() for frame in (0, 2)], [own.tolist()] * 2)
    self.assertEqual(len(colourGrades.usedBy(self.project, "dusk")), 2)
    self.assertIn("still named by shot 1", self.refusal(lambda: colourGrades.removeGrade(self.project, "dusk")))
    cube = colourReview.writeCube(self.context(), "dusk")
    table = shotColour.readCube(cube)
    self.assertEqual(table[0].shape, (33, 33, 33, 3))
    through = colourFormulas.throughTable(levelsOf(tones).reshape(-1, 3) / 255, table) * 255
    self.assertLessEqual(float(numpy.abs(through - own.reshape(-1, 3)).max()), 3.1)
    # A change of the grade is a change of every shot that names it.
    self.edit(name, lambda cut: edits.setColour(cut, 1, None, {"exposure": Fraction(1)}, {}, None, True))
    colourGrades.setGrade(self.project, "dusk", loadTimeline(self.project, name).located(1)[1].colour)
    self.assertLessEqual(float(numpy.abs(composite(self.context(), name)[2].transpose(1, 2, 0) - numpy.clip(levelsOf(tones)
      * 2 ** (1 / 2.2), 0, 255)).max()), 1.5)
    self.edit(name, lambda cut: edits.setKeyframe(cut, 1, None, "exposure", 0, Fraction(0), "linear", None))
    self.assertIn("has keyframes for ['exposure']", self.refusal(lambda: colourGrades.setGrade(self.project, "moving",
      loadTimeline(self.project, name).located(1)[1].colour)))


class BalanceTests(GradingTestCase):
  def testAPointThatShouldBeGreyIsMadeGreyAtItsBrightness(self):
    name = self.built([("V1", 0, 2, "scene")])
    gains, found = colourReview.balanceOf(self.context(), name, 1, [Fraction(30), Fraction(50)])
    self.assertEqual(found, {"from": "#967864"})
    self.colour(name, wheels={"gain": gains})
    stone = self.shown(name)[50, 30]
    self.assertLessEqual(float(numpy.abs(stone - 0.2126 * 150 - 0.7152 * 120 - 0.0722 * 100).max()), rounding)
    self.assertIn("is a colour and no grey", self.refusal(lambda: colourReview.balanceOf(self.context(), name, 1,
      [Fraction(50), Fraction(55)])))

  def testBalancedByMeasurementThePalestPartIsWhatIsMadeGrey(self):
    name = self.built([("V1", 0, 2, "scene")])
    gains, found = colourReview.balanceOf(self.context(), name, 1, None)
    self.assertEqual((found, [round(float(gain * level)) for gain, level in zip(gains, (150, 120, 100))]),
      ({"from": "#967864", "share": 0.05}, [125, 125, 125]))

  def testEveryShotOfATrackIsMatchedToOne(self):
    name = self.built([("V1", 0, 2, "scene"), ("V1", 2, 2, "warm"), ("V1", 4, 2, "warm")])
    for shot in (2, 3):
      _, report = colourReview.matchColour(self.context(), name, shot, 1, "meanAndSpread", 1, None, None, None, None)
      self.assertLess(report["after"]["distance"], 0.2 * report["before"]["distance"])


class ScopeTests(unittest.TestCase):
  def testAFlatColourStandsOnItsLevelInEachScope(self):
    pixels = numpy.full((20, 30, 4), 255, dtype=numpy.uint8)
    pixels[..., :3] = (200, 100, 50)
    lit = lambda kind: numpy.argwhere(colourReview.scopePicture(kind, pixels, (300, 200)).max(axis=2) > 150)
    up = lambda level: round((1 - level / 255) * 187) + 6
    y = 0.2126 * 200 + 0.7152 * 100 + 0.0722 * 50
    self.assertEqual(sorted(set(lit("waveform")[:, 0].tolist())), [up(y)])
    rows = {place: sorted({int(row) for row, column in lit("parade") if place * 100 <= column < place * 100 + 100}) for place in range(3)}
    self.assertEqual(rows, {0: [up(200)], 1: [up(100)], 2: [up(50)]})
    # Orange lies up and to the left of the middle: more red than its brightness, less blue.
    spot = max(((int(row), int(column)) for row, column in lit("vectorscope")), key=lambda at: at == (100 - round((200 - y) / 255
      / 1.5748 * 2 * 96 * 0.95), 150 + round((50 - y) / 255 / 1.8556 * 2 * 96 * 0.95)))
    self.assertEqual(spot, (100 - round((200 - y) / 255 / 1.5748 * 2 * 96 * 0.95), 150 + round((50 - y) / 255 / 1.8556 * 2 * 96 * 0.95)))


class DriftTests(GradingTestCase):
  def testADriftIsTakenOutThoughABarCrossesThePictureAndAFlashInterrupts(self):
    name = self.built([("V1", 0, count, "drifting")], size=(240, 160), rate="24")
    report = colourDrift.correctDrift(self.context(), name, 1, None, None, None, None, "tone", False, 160)
    self.assertTrue(report["drift"]["before"] > 10 and report["drift"]["after"] < 1.5, report["drift"])
    self.assertTrue(os.path.isfile(report["picture"]))
    shown = composite(self.context(), name).transpose(0, 2, 3, 1).astype(numpy.float64)
    first = clipOf(lambda frame, levels: levels)[0].astype(numpy.float64)
    for frame in (10, 25, 50, 71):
      beside = numpy.ones(240, dtype=bool)
      beside[3 * frame:3 * frame + 40] = False
      self.assertLess(float(numpy.abs(shown[frame][:, beside] - first[:, beside]).mean()), 2.5, frame)
    # The flash stays a flash: the correction does not follow it.
    self.assertGreater(float((shown[31] - shown[28])[:, 200:].mean()), 60)

  def testTheCorrectionIsStraightBetweenAFewKnotsThatCanBeReadAndChanged(self):
    name = self.built([("V1", 0, count, "drifting")], size=(240, 160), rate="24")
    colourDrift.correctDrift(self.context(), name, 1, None, None, None, None, "tone", False, 160)
    entry = loadTimeline(self.project, name).located(1)[1]
    for value in ("lift.red", "gain.blue"):
      keys = entry.value(value)
      self.assertEqual(([key.frame for key in keys], {key.interpolation for key in keys}), ([0, 24, 47, 71], {"linear"}))
      self.assertEqual(float(keys[0].value), {"lift.red": 0.0, "gain.blue": 1.0}[value])

  def testASteadyClipHasNoneAndAPictureThatTurnsIntoAnotherIsRefused(self):
    self.assertLess(colourDrift.driftAmount(clipMeasures.tilesOf(self.context(), "steady")), 0.05)
    name = self.built([("V1", 0, count, "flooded")], size=(240, 160), rate="24")
    self.assertRegex(self.refusal(lambda: colourDrift.correctDrift(self.context(), name, 1, None, None, None, None, "tone", True,
      160)), "on 5[0-9] of shot 1's 72 frames the picture holds other things than at its start")

  def testTheStartIsBroughtToAStillOnTop(self):
    name = self.built([("V1", 0, count, "steady")], size=(240, 160), rate="24")
    report = colourDrift.correctDrift(self.context(), name, 1, "tones", None, None, None, "meanAndSpread", False, 160)
    self.assertEqual(report["written"], True)
    shown = composite(self.context(), name)[60].reshape(3, -1).astype(numpy.float64)
    wanted = levelsOf(tones).reshape(-1, 3).T
    self.assertLess(float(numpy.abs(shown.mean(axis=1) - wanted.mean(axis=1)).max()), 2)
    self.assertLess(float(numpy.abs(shown.std(axis=1) - wanted.std(axis=1)).max()), 2)


if __name__ == "__main__":
  unittest.main()
