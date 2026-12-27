"""Cleaning a clip as pixels: noise, flicker, bands, blocks and soft lines put into clips whose clean picture is known,
and what is left of them; that a cleaned frame is the same picture whichever piece shows it; what a cleaning leaves
alone and where it is refused; and the measure that says which clips need one."""
import os
import tempfile
import unittest
from fractions import Fraction

import cv2
import numpy

import movingMedia
from layerCut import build, composite, timelineOf
from syntheticMedia import roots, runFFmpeg, tools
from videoEdit import clipCondition, clipMeasures, lookReview, projectFiles, shotStabilizing, sourceLibrary, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, loadTimeline

size = movingMedia.frameSize
count = 24
pulse = numpy.random.default_rng(3).normal(0, 0.03, 60)


def noisy(frames, deviation, seed=1):
  generator = numpy.random.default_rng(seed)
  return [numpy.clip(numpy.round(frame + generator.normal(0, deviation, frame.shape)), 0, 255).astype(numpy.uint8)
    for frame in frames]


def scene(count):
  """Large flat shapes with drawn lines and the marked square moving over them: a drawing's flats and its motion."""
  under = numpy.full((size[1], size[0]), 120, dtype=numpy.uint8)
  cv2.circle(under, (170, 60), 45, 180, -1, cv2.LINE_AA)
  cv2.circle(under, (170, 60), 45, 20, 2, cv2.LINE_AA)
  cv2.line(under, (0, 130), (240, 110), 30, 2, cv2.LINE_AA)
  mark = movingMedia.blocks(11, 4, 4, movingMedia.squareSide // 4, 60, 240)
  frames = []
  for frame in range(count):
    x, y = movingMedia.squarePath(frame)
    frames.append(movingMedia.laidOver(under, mark, numpy.array([[1, 0, x - 16], [0, 1, y - 16]])))
  return frames


def lossless(path, frames):
  """The frames as a clip in yuv420p without loss, their levels at limited range."""
  raw = numpy.stack([numpy.round(numpy.clip(frame, 0, 255).astype(float) * 219 / 255 + 16).astype(numpy.uint8) for frame in frames])
  runFFmpeg(["-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{size[0]}x{size[1]}", "-r", "24", "-i", "-", "-c:v", "ffv1", path],
    b"".join(frame.tobytes() + bytes([128]) * (size[0] * size[1] // 2) for frame in raw))
  return path


def setUpModule():
  global holder, clean
  holder = tempfile.TemporaryDirectory()
  projectFiles.createProject(holder.name)
  media = os.path.join(holder.name, "media")
  os.makedirs(media)
  clean = scene(60)
  soft = [cv2.GaussianBlur(frame, (0, 0), 0.8) for frame in clean[:count]]
  ramp = numpy.tile(numpy.linspace(60, 100, size[0]), (size[1], 1))
  made = {"noisy": noisy(clean[:count], 6), "still": [clean[0]] * 6, "soft": soft, "clean": clean,
    "pulsing": [frame * numpy.exp(level) for frame, level in zip(clean, pulse)],
    "banded": [numpy.round(ramp / 4) * 4] * 6}
  for name, frames in made.items():
    sourceLibrary.logSource(tools, roots, holder.name, lossless(os.path.join(media, f"{name}.mkv"), frames), name, False)
  # The same noise in R'G'B' as it is stored, and with a transparent half.
  coloured = movingMedia.writeClip(os.path.join(media, "noisyRGB.mkv"), noisy(clean[:count], 6))
  sourceLibrary.logSource(tools, roots, holder.name, coloured, "noisyRGB", False)
  clear = os.path.join(media, "clear.mkv")
  runFFmpeg(["-i", coloured, "-vf", "format=gbrap,lutrgb=a='val',geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(lt(X,120),255,90)'",
    "-c:v", "ffv1", "-pix_fmt", "gbrap", clear])
  sourceLibrary.logSource(tools, roots, holder.name, clear, "clear", False)
  runFFmpeg(["-f", "lavfi", "-i", "gradients=s=1280x720:c0=0x203060:c1=0x406090:x0=0:y0=0:x1=1279:y1=719:d=0.5:r=24:speed=0.00001",
    "-c:v", "mpeg4", "-q:v", "20", os.path.join(media, "blocky.avi")])
  sourceLibrary.logSource(tools, roots, holder.name, os.path.join(media, "blocky.avi"), "blocky", False)


def tearDownModule():
  holder.cleanup()


def error(found, wanted):
  """The root mean square distance of a composite from known frames, in levels."""
  return float(numpy.sqrt(numpy.mean((found.astype(numpy.float64) - numpy.stack(wanted)[:, None]) ** 2)))


class CleaningTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def edit(self, name, operation):
    changeTimeline(self.project, name, operation)

  def built(self, source, length, suffix="", track=False, **looks):
    name = timelineOf(self, suffix)
    build(self.project, [("V1", 0, length, source)], name, size, "24")
    for look, amount in looks.items():
      self.edit(name, lambda cut: edits.setLook(cut, None if track else 1, "V1" if track else None, look,
        {"amount": Fraction(amount)}, False))
    return name

  def shown(self, name, first=None, end=None):
    return composite(self.context(), name, first, end)


class CleanedFrameTests(CleaningTestCase):
  def testDenoiseTakesMostOfTheNoiseOffAStillGroundAndAMovingMarkAlike(self):
    dirty = error(self.shown(self.built("noisy", count)), clean[:count])
    self.assertTrue(5.5 < dirty < 6.5, dirty)
    self.assertLess(error(self.shown(self.built("noisy", count, "on", denoise="6")), clean[:count]), 0.35 * dirty)
    # A clip stored in R'G'B' is cleaned through 4:4:4 and comes out as clean.
    self.assertLess(error(self.shown(self.built("noisyRGB", count, "rgb", denoise="6")), clean[:count]), 0.35 * dirty)

  def testACleanedFrameIsTheSamePictureInEveryPieceItIsRenderedIn(self):
    looks = {"denoise": "6", "deblock": "2", "deband": "3", "lines": "1", "deflicker": "1"}
    name = self.built("noisy", count, **looks)
    whole = self.shown(name)
    for first, end in ((0, 1), (3, 5), (11, 12), (count - 2, count)):
      self.assertEqual(self.shown(name, first, end).tolist(), whole[first:end].tolist(), (first, end))
    # Split, and played backwards, the frames are the same pictures too.
    self.edit(name, lambda cut: edits.splitShot(cut, 1, 9))
    self.assertEqual(self.shown(name).tolist(), whole.tolist())
    turned = self.built("noisy", count, "turned", **looks)
    self.edit(turned, lambda cut: edits.reverseShot(cut, 1))
    self.assertEqual(self.shown(turned).tolist(), whole[::-1].tolist())
    # And under a transform's pieces and at another speed, where the same source frame shows on two frames.
    slow = self.built("noisy", 2 * count - 2, "slow", **looks)
    self.edit(slow, lambda cut: edits.setShotSpeed(cut, 1, Fraction(1, 2), None))
    self.assertEqual(self.shown(slow)[::2].tolist(), whole[:count - 1].tolist())

  def testATracksCleaningIsAppliedToItsClipsAndIsTheShotsOwnWhereBothSayTheSame(self):
    own, ofTrack = self.built("noisy", 6, denoise="6"), self.built("noisy", 6, "track", True, denoise="6")
    self.assertEqual(self.shown(ofTrack).tolist(), self.shown(own).tolist())

  def testLinesAreMadeCrisperAndFlatColourStaysToTheLevel(self):
    before, after = self.shown(self.built("soft", 4)), self.shown(self.built("soft", 4, "on", lines="1.2"))
    self.assertLess(error(after, clean[:4]), 0.7 * error(before, clean[:4]))
    # Six pixels and more from any line or edge nothing has changed.
    flat = cv2.dilate(cv2.Canny(clean[0], 20, 40), numpy.ones((15, 15), dtype=numpy.uint8)) == 0
    self.assertGreater(int(flat.sum()), 10000)
    self.assertEqual((after - before)[0][:, flat].any(), False)

  def testDebandingBringsTheStepsOfASlowGradientUnderAThirdOfWhatTheyWere(self):
    ramp = numpy.tile(numpy.linspace(60, 100, size[0]), (size[1], 1))
    left = lambda name: float(cv2.GaussianBlur((self.shown(name)[2, 0] - ramp).astype(numpy.float32), (0, 0), 3)[
      20:-20, 40:-40].std())
    self.assertLess(left(self.built("banded", 6, "on", deband="6")), 0.34 * left(self.built("banded", 6)))

  def testDeflickerTakesTheClipsPulseOutAndLeavesAClipWithoutOneAlone(self):
    measured = clipMeasures.pulseOf(clipMeasures.tilesOf(self.context(), "pulsing"))
    self.assertLess(float((pulse - measured).std()), 0.25 * float(pulse.std()))
    brightness = lambda name: self.shown(name).mean(axis=(1, 2, 3))
    unsteady = lambda levels: float(numpy.diff(levels).std())
    self.assertLess(unsteady(brightness(self.built("pulsing", 60, "on", deflicker="1"))),
      0.3 * unsteady(brightness(self.built("pulsing", 60))))
    self.assertLess(clipMeasures.flickerOf(clipMeasures.tilesOf(self.context(), "clean")), 0.1)

  def testTransparencyStaysAsItWasUnderACleaning(self):
    name = self.built("clear", 3, denoise="6")
    context = self.context()
    self.assertEqual(sourceLibrary.loadSource(self.project, "clear").measured.video.opaque, False)
    found = self.shown(name)
    # Over black the right half shows 90 parts of 255 of the picture the left half shows whole.
    self.assertEqual((int(round(found[1, 0, 20, 10:40].mean())), int(round(found[1, 0, 20, 225:238].mean()))),
      (120, round(120 * 90 / 255)))
    self.assertEqual(context.source("clear").kind, "video")

  def testAStabilizedShotAndGeneratedPicturesTakeCleanedFrames(self):
    name = self.built("noisy", 12, denoise="6")
    context = self.context()
    context.editTimeline(name, lambda cut: shotStabilizing.stabilized(Layers(context, cut), cut, 1, {}, None, None, False))
    whole = self.shown(name)
    self.assertEqual(self.shown(name, 7, 9).tolist(), whole[7:9].tolist())
    self.assertLess(float(numpy.diff(whole[5, 0, 5:25, 5:40].astype(float), axis=1).std()), 2.5)
    between = self.built("noisy", 20, "between", denoise="6")
    self.edit(between, lambda cut: edits.setShotSpeed(cut, 1, Fraction(1, 2), None))
    self.edit(between, lambda cut: edits.setInBetweens(cut, 1, "blend"))
    plain = self.built("noisy", 20, "plain", denoise="6")
    self.edit(plain, lambda cut: edits.setShotSpeed(cut, 1, Fraction(1, 2), None))
    self.assertEqual(self.shown(between)[::2].tolist(), self.shown(plain)[::2].tolist())


class CleaningSettingTests(CleaningTestCase):
  def refusal(self, action):
    with self.assertRaises(Exception) as raised:
      action()
    return str(raised.exception)

  def testACleaningIsSetChangedAndTakenOffByItsName(self):
    name = self.built("noisy", 3, denoise="4", lines="1")
    held = lambda: loadTimeline(self.project, name).located(1)[1].look.clean
    self.edit(name, lambda cut: edits.setLook(cut, 1, None, "deband", {}, False))
    self.assertEqual(held().model_dump(mode="json"), {"deblock": "0", "denoise": "4", "deband": "3", "lines": "1", "deflicker": "0"})
    checked = timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))
    self.assertEqual(checked["looks"][0]["own"], ["denoise", "deband", "lines"])
    for look in ("denoise", "deband", "lines"):
      self.edit(name, lambda cut: edits.setLook(cut, 1, None, look, {}, True))
    self.assertIsNone(held())
    self.assertIn("shot 1 has no lines to take off", self.refusal(lambda: self.edit(name,
      lambda cut: edits.setLook(cut, 1, None, "lines", {}, True))))
    self.assertIn("a new denoise needs its amount", self.refusal(lambda: self.edit(name,
      lambda cut: edits.setLook(cut, 1, None, "denoise", {}, False))))
    self.assertIn("a cleaning's denoise is from 0 to 40", self.refusal(lambda: self.edit(name,
      lambda cut: edits.setLook(cut, 1, None, "denoise", {"amount": Fraction(41)}, False))))

  def testAShotThatShowsNoClipTakesNoCleaning(self):
    name = self.built("noisy", 3)
    self.edit(name, lambda cut: edits.placeShot(cut, "V1", 3, 3, edits.newTake("a", None, Fraction(0), False, None, "#336699"),
      Fraction(1), "place", "track"))
    self.assertIn("shot 2 shows no logged clip: a cleaning", self.refusal(lambda: self.edit(name,
      lambda cut: edits.setLook(cut, 2, None, "deband", {}, False))))

  def testTheConditionOfAClipSaysWhichCleaningItNeeds(self):
    found = {name: clipCondition.conditionOf(self.context(), name) for name in ("noisy", "clean", "pulsing", "blocky")}
    # The noise was put in with a deviation of 6 levels at full range: 5.2 of the 219 the clip stores, 6 as shown.
    self.assertAlmostEqual(float(found["noisy"].noise), 6, delta=0.6)
    self.assertEqual({name: clipCondition.wouldHelp(condition) for name, condition in found.items()},
      {"noisy": ["denoise"], "clean": [], "pulsing": ["deflicker"], "blocky": ["deblock", "deband"]})

  def testThePictureOfALookShowsThePartItChangesMostCloseUp(self):
    name = self.built("noisy", 5, denoise="6")
    shown = lookReview.lookPicture(self.context(), name, 1, None, None, 240)
    self.assertEqual((shown["columns"], shown["close"]["columns"], shown["close"]["region"][2:], shown["width"]),
      (["withoutLooks", "withLooks"], ["without", "with", "difference"], ["40", "26"], 3 * shown["tileWidth"]))
    self.assertEqual(shown["looks"][0]["clean"], {"deblock": "0", "denoise": "6", "deband": "0", "lines": "0", "deflicker": "0"})
    named = lookReview.lookPicture(self.context(), name, 1, None, None, 240, [Fraction(number) for number in (10, 20, 60, 40)])
    self.assertEqual(named["close"]["region"], ["10", "20", "60", "40"])


if __name__ == "__main__":
  unittest.main()
