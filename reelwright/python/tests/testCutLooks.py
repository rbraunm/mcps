"""Looks as pixels: blur, sharpen, glow, vignette, grain and the two keys on stills of known levels, each against
the rule shotLooks.py states for it; that a keyframed number takes hold on its own frame; a look on a track and on
an adjustment; the shake a helper writes as keyframes; and the picture of a shot's looks."""
import hashlib
import math
import os
import tempfile
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, keyed, plain, timelineOf
from syntheticMedia import layerSide, makeStill, readPicture, roots, tools
from videoEdit import colourReview, lookReview, projectFiles, shotLooks, sourceLibrary, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import Profile
from videoEdit.keyframes import Keyframe
from videoEdit.mediaTools import ownRender
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, loadTimeline

side = layerSide
tones = lambda x, y: (40 + 2 * x, 60 + 2 * y, 100 + x + y)
step = lambda x, y: (40, 40, 40) if x < side // 2 else (200, 200, 200)
# A green screen on the left with a little of its own unevenness, a colour that holds some of its green in the
# middle, and one that holds none on the right.
screen = lambda x, y: ((x % 5, 250 + y % 5, 2 * (x % 3)) if x < 20 else (120, 200, 100) if x < 42 else (200, 50, 180))
stills = {"tones": tones, "step": step, "screen": screen, "grey": lambda x, y: (128, 128, 128),
  "flat": lambda x, y: (200, 200, 200), "white": lambda x, y: (255, 255, 255), "greys": lambda x, y: (4 * x, 4 * x, 4 * x)}


def setUpModule():
  global holder
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  os.makedirs(os.path.join(holder.name, "media"))
  for name, pixel in stills.items():
    path = makeStill(os.path.join(holder.name, "media", f"{name}.png"), side, side, pixel)
    sourceLibrary.logSource(tools, roots, holder.name, path, name, False)


def tearDownModule():
  holder.cleanup()


def levels(pixel):
  """The levels [channel][row][column] of a still."""
  return numpy.array([[[pixel(x, y)[channel] for x in range(side)] for y in range(side)] for channel in range(3)],
    dtype=numpy.int64)


def screened(below, layer):
  return 255 - (255 - below) * (255 - layer) // 255


class LookTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def built(self, placed=None, suffix="", size=(side, side)):
    name = timelineOf(self, suffix)
    build(self.project, [("V1", 0, 3, "tones")] if placed is None else placed, name, size)
    return name

  def look(self, name, kind, shot=1, track=None, off=False, **given):
    numbers = {key: value if key in ("blend", "seed", "colour") else Fraction(value) for key, value in given.items()}
    self.edit(name, lambda cut: edits.setLook(cut, None if track else shot, track, kind, numbers, off))

  def shown(self, name, first=None, end=None, profile=plain):
    return composite(self.context(), name, first, end, profile)


class RuleTests(LookTestCase):
  def testABlurLeavesAFlatPictureAloneAndIsAGaussianToWithinFiveLevels(self):
    name = self.built([("V1", 0, 1, "flat")])
    self.look(name, "blur", amount="5")
    self.assertEqual(numpy.unique(self.shown(name)).tolist(), [200])
    name = self.built([("V1", 0, 1, "step")], "step")
    self.look(name, "blur", amount="3")
    gaussian = [40 + 160 * 0.5 * (1 + math.erf((x + 0.5 - side / 2) / (3 * math.sqrt(2)))) for x in range(side)]
    found = self.shown(name)[0]
    self.assertLessEqual(float(numpy.abs(found - numpy.array(gaussian)[None, None, :]).max()), 5)
    # Beyond the frame's edge the edge pixel goes on: the columns far from the step keep their level.
    self.assertEqual((found[:, :, 0].tolist(), found[:, :, -1].tolist()), ([[40] * side] * 3, [[200] * side] * 3))

  def testSharpenAddsTheRoundedDifferenceFromTheBlurredPictureBack(self):
    # The blur a sharpening measures against is a 720th of the frame's height: one pixel of a frame 720 high.
    high = (720, 720)
    placed = [("V1", 0, 1, "step")]
    name, soft, bare = self.built(placed, size=high), self.built(placed, "soft", high), self.built(placed, "bare", high)
    self.look(name, "sharpen", amount="1.5")
    self.look(soft, "blur", amount="1")
    picture, blurred = self.shown(bare)[0], self.shown(soft)[0]
    difference = numpy.clip(128 + picture - blurred, 0, 255)
    detail = numpy.clip(numpy.floor(128.5 + 1.5 * (difference - 128)), 0, 255).astype(numpy.int64)
    found = self.shown(name)[0]
    self.assertEqual(found.tolist(), numpy.clip(picture + detail - 128, 0, 255).tolist())
    # Either side of the step the picture overshoots, and away from it nothing changes.
    self.assertEqual((int(found[0, 360, 100]), int(found[0, 360, 600]), int(found.min()) < 40, int(found.max()) > 200),
      (40, 200, True, True))

  def testAGlowIsTheBrightPartBlurredAndLaidBackByScreenOrAdd(self):
    # With the threshold 0 and the strength 1 the bright part is the picture itself.
    name, soft = self.built(), self.built(suffix="soft")
    self.look(name, "glow", amount="1", threshold="0", radius="4")
    self.look(soft, "blur", amount="4")
    picture, blurred = levels(tones), self.shown(soft)[0]
    self.assertEqual(self.shown(name)[0].tolist(), screened(picture, blurred).tolist())
    self.look(name, "glow", blend="add")
    self.assertEqual(self.shown(name)[0].tolist(), numpy.minimum(255, picture + blurred).tolist())
    # On a flat picture the blur changes nothing, so the bright part is read off: floor(0.5 + 0.5 * (200 - 153) / 0.4).
    flat = self.built([("V1", 0, 1, "flat")], "flat")
    self.look(flat, "glow", amount="0.5", threshold="0.6", radius="4")
    self.assertEqual(numpy.unique(self.shown(flat)).tolist(), [screened(200, 59)])

  def testAVignetteMultipliesEveryChannelByItsLevel(self):
    name = self.built()
    self.look(name, "vignette", amount="0.5", radius="0.6", softness="0.4")
    centres = (numpy.arange(side) + 0.5 - side / 2) / (side / 2)
    distance = numpy.hypot(centres[None, :], centres[:, None]) / math.sqrt(2)
    x = numpy.clip((distance - 0.6) / 0.4 + 0.5, 0, 1)
    level = numpy.floor(255 * (1 - 0.5 * x * x * (3 - 2 * x)) + 0.5).astype(numpy.int64)
    self.assertEqual((int(level[32, 32]), int(level[0, 0])), (255, 128))
    self.assertEqual(self.shown(name)[0].tolist(), (levels(tones) * level[None] // 255).tolist())

  def grainOf(self, seed, frame, amount):
    """The grain the rule gives a frame of the timeline, [row][column], in levels."""
    raw = numpy.random.PCG64(numpy.random.SeedSequence([seed, frame])).random_raw(4 * side * side)
    total = sum(((raw >> numpy.uint64(16 * part)) & numpy.uint64(65535)).astype(numpy.int64) for part in range(4))
    grain = numpy.floor((total - 2 * 65535) * amount / math.sqrt(4 * (65536 ** 2 - 1) / 12) + 0.5)
    return numpy.clip(grain, -128, 127).astype(numpy.int64).reshape(2 * side, 2 * side)

  def testAFramesGrainIsDecidedBySeedAndFrameAloneInEveryPieceAndRender(self):
    name = self.built([("V1", 0, 100, "grey")], size=(2 * side, 2 * side))
    self.look(name, "grain", amount="4", seed=7)
    context = self.context()
    self.assertEqual([piece.frames for piece in Layers(context, loadTimeline(self.project, name)).pieces(0, 100)], [96, 4])
    whole = self.shown(name)
    for frame in (0, 95, 96, 99):
      self.assertEqual(whole[frame].tolist(), [(128 + self.grainOf(7, frame, 4)).tolist()] * 3, frame)
    # A stretch rendered alone, which starts another piece, holds the same grain on the same frames.
    self.assertEqual(self.shown(name, 97, 100).tolist(), whole[97:100].tolist())
    grain = (whole[:8, 0] - 128).astype(numpy.float64)
    self.assertAlmostEqual(float(grain.std()), 4.0, delta=0.15)
    self.assertLess(abs(float(numpy.corrcoef(grain[:-1].ravel(), grain[1:].ravel())[0, 1])), 0.03)
    self.assertLess(abs(float(numpy.corrcoef(grain[:, :, :-1].ravel(), grain[:, :, 1:].ravel())[0, 1])), 0.03)
    # A render at half the size takes, for each of its pixels, the grain of the cell its centre lies in.
    half = composite(context, name, 0, 1, Profile(side, False, "final", False))
    self.assertEqual(half[0, 0].tolist(), whole[0, 0][1::2, 1::2].tolist())
    self.look(name, "grain", seed=8)
    self.assertNotEqual(self.shown(name, 0, 1).tolist(), whole[:1].tolist())

  def testAGrainsSizeIsTheSideOfItsCellsInPixelsOfTheFrame(self):
    name = self.built([("V1", 0, 1, "grey")])
    self.look(name, "grain", amount="6", size="4")
    found = self.shown(name)[0, 0]
    cells = found.reshape(side // 4, 4, side // 4, 4)
    self.assertTrue((cells == cells[:, :1, :, :1]).all())
    self.assertGreater(len(numpy.unique(found)), 8)


class KeyTests(LookTestCase):
  def keyedOverWhite(self, suffix="", **given):
    name = self.built([("V1", 0, 3, "white"), ("V2", 0, 3, "screen")], suffix)
    self.look(name, "chromaKey", shot=2, **given)
    return name

  def testAChromaKeyTakesItsColourAwayWhateverItsBrightnessAndDespillTakesTheGreenOutOfWhatStays(self):
    name = self.keyedOverWhite()
    found = self.shown(name)[0]
    # The screen, which is not one green, is gone and the white below shows; the other colours stay.
    self.assertEqual(numpy.unique(found[:, :, :19]).tolist(), [255])
    self.assertEqual(found[:, :, 43:].tolist(), levels(screen)[:, :, 43:].tolist())
    # (120, 200, 100) holds more green than the mean of its red and blue, 110: despill takes that much out.
    middle = found[:, :, 21:41]
    self.assertEqual((numpy.unique(middle[0]).tolist(), numpy.unique(middle[2]).tolist()), ([120], [100]))
    self.assertLessEqual(int(numpy.abs(middle[1] - 110).max()), 1)
    self.look(name, "chromaKey", shot=2, despill="0")
    self.assertEqual(self.shown(name)[0][:, :, 21:41].tolist(), levels(screen)[:, :, 21:41].tolist())
    # A keyed shot hides nothing: the layer below reaches the screen under it.
    context = self.context()
    self.assertEqual([piece.shots for piece in Layers(context, loadTimeline(self.project, name)).pieces(0, 3)], [[1, 2]])
    self.look(name, "grain", track="V2")
    self.assertEqual(timelineChecks.checkTimeline(context, loadTimeline(self.project, name))["looks"],
      [{"shot": 2, "track": "V2", "isAdjustment": False, "own": ["key"], "ofTrack": ["grain"], "isKeyed": True}])

  def testAChromaKeysEdgeIsTheStatedRampOfTheDistanceInTheColourPlane(self):
    # A tolerance that ends, and a softness that begins, between the screen and the colour beside it: the level is
    # 255 * hold((d - tolerance) / softness) of the mean of d over a pixel and its eight neighbours.
    name = self.keyedOverWhite(tolerance="0.2", softness="0.15", despill="0")
    found = self.shown(name)[0]
    red, green, blue = (levels(screen)[channel].astype(numpy.float64) for channel in range(3))
    brightness = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    _, keyBlue, keyRed = shotLooks.keyColour("#00FF00")
    distance = numpy.sqrt(((numpy.floor(128 + (blue - brightness) / 1.8556 + 0.5) - keyBlue) ** 2
      + (numpy.floor(128 + (red - brightness) / 1.5748 + 0.5) - keyRed) ** 2) / (2 * 255 * 255))
    around = numpy.pad(distance, 1, mode="edge")
    mean = sum(around[1 + down:1 + down + side, 1 + across:1 + across + side] for down in (-1, 0, 1) for across in (-1, 0, 1)) / 9
    alpha = numpy.clip((mean - 0.2) / 0.15, 0, 1) * 255
    wanted = (255 * (255 - alpha) + levels(screen) * alpha[None]) / 255
    self.assertTrue(40 < float(alpha[30, 30]) < 215, alpha[30, 30])
    # The picture reaches the key through ffmpeg's own conversion to Y'CbCr, a level either way of the formula's,
    # which this ramp turns into up to seven levels of alpha and so into four of the picture over white.
    self.assertLessEqual(float(numpy.abs(found - wanted).max()), 4.5)

  def testALumaKeyTakesTheDarkAwayByItsWholeNumberRule(self):
    name = self.built([("V1", 0, 1, "white"), ("V2", 0, 1, "greys")])
    self.look(name, "lumaKey", shot=2, tolerance="0.2", softness="0.3")
    y = levels(stills["greys"])[0]
    high, soft = math.floor(255 * 0.2), math.floor(255 * 0.3)
    alpha = numpy.where(y <= high, 0, numpy.where(y < high + soft, (y - high) * 255 // soft, 255))
    wanted = (255 * (255 - alpha) + y * alpha + 127) // 255
    self.assertEqual((int(alpha[0, 10]), int(alpha[0, 20]), int(alpha[0, 40])), (0, 97, 255))
    self.assertEqual(self.shown(name)[0].tolist(), [wanted.tolist()] * 3)

  def testAKeysColourIsTakenFromTheShotsPictureAndItsTolerancesFollowFromHowFarThatLiesFromGrey(self):
    name = self.built([("V1", 0, 3, "white"), ("V2", 0, 3, "screen")])
    # The mean of the sixteen by sixteen pixels about (10, 32): columns 2 to 17, rows 24 to 39.
    mean = [sum(screen(x, y)[channel] for x in range(2, 18) for y in range(24, 40)) / 256 for channel in range(3)]
    picked = colourReview.pickedColour(self.context(), name, 2, [Fraction(10), Fraction(32)])
    self.assertEqual(picked, "#" + "".join(f"{round(level):02X}" for level in mean))
    self.assertEqual(colourReview.pickedColour(self.context(), name, 2, [Fraction(50), Fraction(32), Fraction(2)]), "#C832B4")
    key = lambda: loadTimeline(self.project, name).tracks[1].entries[0].look.key.model_dump(mode="json")
    # Pure green lies 0.421 from grey in the colour plane, a dark blue 0.164: 0.36 and 0.24 of that.
    self.look(name, "chromaKey", shot=2)
    self.assertEqual(key(), {"kind": "chroma", "colour": "#00FF00", "tolerance": "0.152", "softness": "0.101", "despill": "1"})
    self.look(name, "chromaKey", shot=2, off=True)
    self.look(name, "chromaKey", shot=2, colour="#001D87")
    self.assertEqual(key(), {"kind": "chroma", "colour": "#001D87", "tolerance": "0.059", "softness": "0.039", "despill": "1"})
    # What a key holds stays when its colour changes; a new key of a colour with more red than green and blue
    # takes no despill.
    self.look(name, "chromaKey", shot=2, colour="#00FF00")
    self.assertEqual((key()["tolerance"], key()["softness"]), ("0.059", "0.039"))
    self.look(name, "chromaKey", shot=2, off=True)
    self.look(name, "chromaKey", shot=2, colour="#FF2010")
    self.assertEqual((key()["colour"], key()["despill"]), ("#FF2010", "0"))

  def testAKeyBelongsToAPictureAndDespillToAGreenOrBlueKey(self):
    name = self.built([("V1", 0, 2, "white")])
    self.edit(name, lambda cut: edits.placeShot(edits.addTrack(cut, "grade"), "grade", 0, 2,
      edits.newTake("a", None, Fraction(0), False), Fraction(1), "place", "track"))
    with self.assertRaisesRegex(Exception, "shot 2 is an adjustment: it has no picture of its own to key"):
      self.look(name, "chromaKey", shot=2)
    with self.assertRaisesRegex(Exception, "despill takes green out of what a green key leaves"):
      self.look(name, "chromaKey", colour="#FF2010", despill="1")
    with self.assertRaisesRegex(ProjectError, "#808488 is grey or nearly so"):
      self.look(name, "chromaKey", colour="#808488")
    with self.assertRaisesRegex(ProjectError, r"the look lumaKey takes \['colour', 'tolerance', 'softness'\], got \['despill'\]"):
      self.look(name, "lumaKey", despill="1")


class OverTimeTests(LookTestCase):
  def testAKeyframedNumberOfEveryLookTakesHoldOnItsOwnFrame(self):
    """Each look whose numbers ffmpeg is given by command while it runs: three frames with three numbers show
    what three shots with one number each show."""
    cases = (("blur", "blur", {"amount": "1"}, ("1", "5", "2.5"), "tones"),
      ("sharpen", "sharpen", {"amount": "1"}, ("0.5", "3", "1.5"), "step"),
      ("glow", "glow.radius", {"amount": "1", "threshold": "0.2"}, ("1", "6", "3"), "tones"),
      ("glow", "glow.threshold", {"amount": "1", "radius": "3"}, ("0.1", "0.7", "0.4"), "tones"),
      ("chromaKey", "key.tolerance", {"softness": "0.3"}, ("0.05", "0.5", "0.2"), "screen"),
      ("chromaKey", "key.despill", {}, ("0.2", "1", "0.5"), "screen"),
      ("lumaKey", "key.softness", {"tolerance": "0.2"}, ("0.1", "0.6", "0.3"), "greys"))
    for number, (kind, value, given, numbers, still) in enumerate(cases):
      placed = [("V1", 0, 3, "white"), ("V2", 0, 3, still)]
      # A sharpening reaches a 720th of the frame's height: the frame is high so that it reaches a pixel.
      size = (side, 720) if kind == "sharpen" else (side, side)
      name = self.built(placed, f"k{number}", size)
      self.look(name, kind, shot=2, **given)
      keyed(self.project, name, value, [(frame, level, "hold") for frame, level in enumerate(numbers)], shot=2)
      found = self.shown(name)
      for frame, level in enumerate(numbers):
        alone = self.built(placed, f"a{number}{frame}", size)
        self.look(alone, kind, shot=2, **given)
        self.edit(alone, lambda cut: edits.clearKeyframes(cut, 2, None, value, Fraction(level)))
        self.assertEqual(found[frame].tolist(), self.shown(alone, frame, frame + 1)[0].tolist(), (value, frame))
      self.assertNotEqual(found[0].tolist(), found[1].tolist(), value)

  def testAGblurCommandedItsSigmaAloneKeepsItsFirstBlurDownTheFrame(self):
    """Why a blur's sigma and sigmaV are always given together: ffmpeg's gblur takes the one for the other only
    when it starts."""
    with tempfile.TemporaryDirectory() as folder:
      raw = os.path.join(folder, "steps.rgb")
      numpy.array([[step(x, y) if frame else step(y, x) for x in range(side)] for frame in (0, 1) for y in range(side)],
        dtype=numpy.uint8).tofile(raw)

      def blurred(commands):
        output, _ = tools.runFFmpeg(["-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{side}x{side * 2}",
          "-framerate", "1", "-i", raw, "-vf", f"format=gbrp,sendcmd=c='{commands}',gblur@a=sigma=0.01:steps=3", "-f",
          "rawvideo", "-pix_fmt", "gray", "-"], reads=ownRender)
        return numpy.frombuffer(output, dtype=numpy.uint8).reshape(side * 2, side).astype(numpy.int64)
      # The upper half steps down the frame, the lower half across it.
      alone, both = blurred("0 gblur@a sigma 4"), blurred("0 gblur@a sigma 4,gblur@a sigmaV 4")
    levelsDown = lambda found: len(numpy.unique(found[:side - 16, 0]))
    levelsAcross = lambda found: len(numpy.unique(found[side + side // 2]))
    self.assertEqual((levelsDown(alone), levelsAcross(alone) > 10), (2, True))
    self.assertEqual((levelsDown(both) > 10, levelsAcross(both)), (True, levelsAcross(alone)))


class WhereTests(LookTestCase):
  def testATracksLookComesAfterItsShotsOwn(self):
    name, soft = self.built(), self.built(suffix="soft")
    self.look(soft, "blur", amount="3")
    self.look(name, "blur", amount="3")
    self.look(name, "vignette", track="V1", amount="1", radius="0.5", softness="0.5")
    level = shotLooks.vignettePlane(1.0, 0.5, 0.5, (side, side)).astype(numpy.int64)
    self.assertEqual(self.shown(name)[0].tolist(), (self.shown(soft)[0] * level[None] // 255).tolist())

  def testAnAdjustmentsLookWorksOnTheFrameBelowItAtItsOpacity(self):
    name = self.built()
    self.edit(name, lambda cut: edits.placeShot(edits.addTrack(cut, "grade"), "grade", 1, 2,
      edits.newTake("a", None, Fraction(0), False), Fraction(1), "place", "track"))
    self.look(name, "vignette", shot=2, amount="1", radius="0.5", softness="0.5")
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 2, None, "opacity", Fraction(128, 255)))
    picture = levels(tones)
    level = shotLooks.vignettePlane(1.0, 0.5, 0.5, (side, side)).astype(numpy.int64)
    found = self.shown(name)
    self.assertEqual(found[0].tolist(), picture.tolist())
    self.assertEqual(found[1].tolist(), ((picture * 127 + (picture * level[None] // 255) * 128 + 127) // 255).tolist())

  def testSetLookGivesALookItsUsualNumbersKeepsWhatIsNotNamedAndTakesLooksOff(self):
    name = self.built()
    self.look(name, "glow")
    held = lambda: loadTimeline(self.project, name).tracks[0].entries[0].look.model_dump(mode="json")
    usual = {"strength": "0.6", "threshold": "0.6", "radius": "16/9", "blend": "screen"}
    self.assertEqual(held(), {"blur": "0", "sharpen": "0", "glow": usual, "grain": None, "vignette": None, "key": None, "clean": None})
    self.look(name, "glow", amount="1.5")
    self.look(name, "grain")
    self.look(name, "blur")
    self.assertEqual(held(), {"blur": "16/15", "sharpen": "0", "glow": {**usual, "strength": "1.5"},
      "grain": {"amount": "3.7", "size": "1", "seed": 1}, "vignette": None, "key": None, "clean": None})
    self.look(name, "glow", off=True)
    self.assertEqual((held()["glow"], held()["grain"]["seed"]), (None, 1))
    self.assertEqual(loadTimeline(self.project, name).tracks[0].entries[0].valueNames[21:], ("blur", "sharpen", "grain.amount"))
    self.look(name, "none")
    self.assertEqual(held(), {"blur": "0", "sharpen": "0", "glow": None, "grain": None, "vignette": None, "key": None, "clean": None})
    with self.assertRaisesRegex(ProjectError, r"the look blur takes \['amount'\], got \['radius'\]"):
      self.look(name, "blur", radius="3")

  def testALookNamedAgainKeepsItsNumbersAndOffIsRefusedWhereThereIsNoneOfItsKind(self):
    name = self.built()
    self.look(name, "blur", amount="5")
    self.edit(name, lambda cut: edits.setKeyframe(cut, 1, None, "blur", 3, Fraction(2), "linear", None))
    keyed = loadTimeline(self.project, name).tracks[0].entries[0].look.model_dump(mode="json")["blur"]
    self.look(name, "blur")
    self.look(name, "lumaKey")
    held = lambda: loadTimeline(self.project, name).tracks[0].entries[0].look.model_dump(mode="json")
    self.assertEqual((held()["blur"], held()["key"]["kind"]), (keyed, "luma"))
    for kind in ("sharpen", "glow", "chromaKey"):
      with self.assertRaisesRegex(ProjectError, f"shot 1 has no {kind} to take off"):
        self.look(name, kind, off=True)
    self.assertEqual((held()["blur"], held()["key"]["kind"]), (keyed, "luma"))
    self.look(name, "blur", off=True)
    self.look(name, "lumaKey", off=True)
    self.assertEqual((held()["blur"], held()["key"]), ("0", None))
    with self.assertRaisesRegex(ProjectError, "a look is one of"):
      self.look(name, "bloom")


class ShakeTests(LookTestCase):
  def unit(self, seed, axis, knot):
    digest = hashlib.sha256(f"reelwright shake {seed} {axis} {knot}".encode("ascii")).digest()
    return Fraction(int.from_bytes(digest[:4], "big") % 2001 - 1000, 1000)

  def testAShakeIsSeededKeyframesOnTopOfWhatTheTransformHeld(self):
    name = self.built([("V1", 0, 12, "tones")])
    keyed(self.project, name, "positionY", [(0, "0", "linear"), (11, "22", "linear")], shot=1)
    self.edit(name, lambda cut: edits.shakeShot(cut, 1, Fraction(6), Fraction(1, 2), 4, 9, 2, None, True))
    entry = loadTimeline(self.project, name).tracks[0].entries[0]
    # Knots on frames 2, 6 and 10 and on the last, 11; the shake starts inside the shot, so at rest.
    key = lambda frame, value, interpolation="easeInOut": Keyframe(frame=frame, value=value, interpolation=interpolation,
      bezier=None)
    self.assertEqual(entry.value("positionX"), [key(2, Fraction(0)), key(6, 6 * self.unit(9, "x", 1)),
      key(10, 6 * self.unit(9, "x", 2)), key(11, 6 * self.unit(9, "x", 3))])
    self.assertEqual(entry.value("rotation")[1], key(6, self.unit(9, "turn", 1) / 2))
    # What was keyframed has a keyframe on every frame: what it held there plus the shake, eased between knots.
    out = [Fraction(0), 6 * self.unit(9, "y", 1)]
    self.assertEqual([(found.frame, found.value) for found in entry.value("positionY")][:6], [(0, Fraction(0)),
      (1, Fraction(2)), (2, Fraction(4)), (3, 6 + out[1] * Fraction(5, 32)), (4, 8 + out[1] / 2), (5, 10 + out[1] * Fraction(27, 32))])
    self.assertEqual({found.interpolation for found in entry.value("positionY")}, {"linear"})
    # The picture is scaled so that it fills the frame however far it is moved and turned.
    cosine, sine = math.cos(math.radians(0.5)), math.sin(math.radians(0.5))
    self.assertEqual(entry.value("scale"), Fraction(math.ceil((38 * cosine + 38 * sine) * 2 / 64 * 1000), 1000))
    self.assertEqual(edits.shakeCover(loadTimeline(self.project, name), Fraction(6), Fraction(1, 2)), entry.value("scale"))

  def testAShakeIsRefusedForAnAdjustmentAndOutsideTheShot(self):
    name = self.built([("V1", 0, 12, "tones")])
    self.edit(name, lambda cut: edits.placeShot(edits.addTrack(cut, "grade"), "grade", 0, 4,
      edits.newTake("a", None, Fraction(0), False), Fraction(1), "place", "track"))
    with self.assertRaisesRegex(ProjectError, "shot 2 has no picture of its own to shake"):
      self.edit(name, lambda cut: edits.shakeShot(cut, 2, Fraction(6), Fraction(0), 4, 1, None, None, True))
    with self.assertRaisesRegex(ProjectError, "has frames 0 to 11, got 3 to 12"):
      self.edit(name, lambda cut: edits.shakeShot(cut, 1, Fraction(6), Fraction(0), 4, 1, 3, 12, True))


class PictureTests(LookTestCase):
  def testThePictureOfAKeyedShotsLooksShowsTheFrameWithoutAndWithThemAndTheKeyAsAMatte(self):
    name = self.built([("V1", 0, 3, "white"), ("V2", 0, 3, "screen")])
    self.look(name, "chromaKey", shot=2)
    self.look(name, "vignette", track="V2", amount="0.5")
    result = lookReview.lookPicture(self.context(), name, 2, None, 1, 64)
    self.assertEqual((result["frame"], result["columns"], result["width"]),
      (1, ["withoutLooks", "key", "asLaidOn", "withLooks"], 4 * 64))
    self.assertEqual([(look["of"], sorted(look["onThisFrame"])) for look in result["looks"]],
      [("shot", ["blur", "key.despill", "key.softness", "key.tolerance", "sharpen"]),
        ("track", ["blur", "sharpen", "vignette.amount", "vignette.radius", "vignette.softness"])])
    width, _, pixels = readPicture(result["file"])
    at = lambda tile, x, y: tuple(pixels[3 * ((y * width) + tile * 64 + x):][:3])
    # Without the looks the screen is there; the matte is black on it and white on what stays; as laid on, the
    # checkerboard shows through it; with the looks the white below does.
    self.assertEqual([at(0, 10, 32), at(1, 10, 32), at(1, 50, 32), at(2, 10, 32), at(3, 10, 32), at(3, 50, 32)],
      [screen(10, 32), (0, 0, 0), (255, 255, 255), (96, 96, 96), (255, 255, 255), (200, 50, 180)])

  def testAShotWithoutALookHasNoPictureOfOne(self):
    name = self.built()
    with self.assertRaisesRegex(ProjectError, "shot 1 has no look, and neither has its track V1"):
      lookReview.lookPicture(self.context(), name, 1, None, None, 64)


if __name__ == "__main__":
  unittest.main()
