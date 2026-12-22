import os
import shutil
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from syntheticMedia import (frameHeight, frameWidth, identitiesOfVideo, identityOfPicture, loggedProject, makeClickTrack,
  roots, runFFmpeg, soundOf, standardSources, tools)
from videoEdit import cutRender, cutReview, mediaCache, songMap, sourceLibrary, sourceProbe
from videoEdit import timelineEdits as edits
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

sources = {"plain": "plain.mp4", "ntsc": "ntsc.mp4", "late": "late.mkv", "jitter": "jitter.mp4", "wide": "wide.mp4"}
# (track, first frame, length, source, sourceIn, speed): the cut every test of this file starts from, at 30 a second.
shots = [("V1", 0, 15, "plain", "1/3", "1"), ("V1", 15, 30, "late", "1", "1"), ("V1", 45, 12, "jitter", "0.3", "1"),
  ("V1", 57, 10, "plain", "121/60", "1"), ("V1", 67, 12, "late", "3", "2"), ("V1", 84, 10, "plain", "8/3", "1"),
  ("V1", 94, 12, "late", "3.5", "1/2"), ("V1", 106, 3, "plain", "89/30", "1/4"), ("V2", 5, 6, "ntsc", "0", "1")]
black = (0, 0)
# What each frame of that cut shows, by the rule: the source frame on screen at in + k * speed / 30.
expected = ([(1, 10 + k) for k in range(5)] + [(2, frame) for frame in (0, 0, 1, 2, 3, 4)] + [(1, 21 + k) for k in range(4)]
  + [(3, 24 + 4 * k // 5) for k in range(30)] + [(4, frame) for frame in (9, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19)]
  + [(1, 60 + k) for k in range(10)] + [(3, 72 + 8 * k // 5) for k in range(12)] + [black] * 5
  + [(1, 80 + k) for k in range(10)] + [(3, 84 + 2 * k // 5) for k in range(12)] + [(1, 89)] * 3)


def build(project, placed, frameRate="30", songStart=0, name="main", size=(frameWidth, frameHeight)):
  createTimeline(project, name, Fraction(frameRate), size[0], size[1], songStart)
  for track in dict.fromkeys(shot[0] for shot in placed):
    changeTimeline(project, name, lambda cut: edits.addTrack(cut, track))
  for track, start, length, source, sourceIn, speed in placed:
    changeTimeline(project, name, lambda cut: edits.placeShot(cut, track, start, length,
      edits.newTake("a", source, Fraction(sourceIn), False), Fraction(speed), "place", "track"))


def edit(project, operation):
  changeTimeline(project, "main", operation)


class CutTestCase(unittest.TestCase):
  def setUp(self):
    self.holder, self.context = loggedProject(roots, **sources)
    self.project = self.holder.name
    build(self.project, shots)

  def tearDown(self):
    self.holder.cleanup()

  def fresh(self):
    self.context = type(self.context)(tools, roots, self.project)
    return self.context

  def render(self, first=None, end=None, previewWidth=None):
    return cutReview.renderCut(self.fresh(), "main", first, end, previewWidth)


class FrameRuleTests(CutTestCase):
  def testEveryFrameOfTheRenderIsTheSourceFrameTheRuleNames(self):
    result = self.render()
    self.assertEqual(identitiesOfVideo(result["file"]), expected)
    self.assertEqual((result["frames"], result["pieces"], result["piecesRendered"], result["shots"]),
      (109, 11, 11, [1, 9, 1, 2, 3, 4, 5, 6, 7, 8]))

  def testAStretchOfTheCutIsThoseFramesOnly(self):
    result = self.render(40, 60)
    self.assertEqual(identitiesOfVideo(result["file"]), expected[40:60])
    self.assertEqual((os.path.basename(result["file"]), result["firstFrame"], result["lastFrame"]), ("main.40-59.mp4", 40, 59))

  def testTheJoinedFileHasTheTimelinesRateAndEveryFrameOnItsOwnTime(self):
    times = sourceProbe.frameTimesOf(tools, self.render()["file"], 0)
    self.assertEqual((times.frameRate, times.isConstant, times.count, times.duration),
      (Fraction(30), True, 109, Fraction(109, 30)))

  def testAnNTSCTimelineKeepsItsExactRate(self):
    with loggedProject(roots, ntsc="ntsc.mp4", plain="plain.mp4")[0] as project:
      build(project, [("V1", 0, 20, "ntsc", "10010/30000", "1"), ("V1", 20, 20, "plain", "1", "1")], "30000/1001")
      result = cutReview.renderCut(type(self.context)(tools, roots, project), "main", None, None, None)
      times = sourceProbe.frameTimesOf(tools, result["file"], 0)
      self.assertEqual((times.frameRate, times.isConstant, times.count), (Fraction(30000, 1001), True, 40))
      self.assertEqual(identitiesOfVideo(result["file"]), [(2, 10 + k) for k in range(20)]
        + [(1, (30 + k * 1001 // 1000)) for k in range(20)])

  def testASourceOfAnotherShapeIsFittedInsideTheFrameWithBars(self):
    with loggedProject(roots, turned="turned.mp4")[0] as project:
      build(project, [("V1", 0, 4, "turned", "0.5", "1")])
      context = type(self.context)(tools, roots, project)
      picture = cutReview.grabCutFrame(context, "main", None, 2, None)
      from syntheticMedia import identityIn, pixelAt, readPicture
      image = readPicture(picture["file"])
      # The turned clip is 108 by 192; fitted into 192 by 108 it is 60 wide (even numbers) and stands in the middle.
      self.assertEqual(identityIn(image, 66, 0, 60, 108, vertical=True, reverse=True), (1, 17))
      self.assertEqual((pixelAt(image, 30, 54), pixelAt(image, 160, 54)), ((0, 0, 0), (0, 0, 0)))


class ProofTests(CutTestCase):
  def testAPieceThatShowsOtherFramesThanTheRuleNamesIsRefused(self):
    renderer = cutRender.CutRenderer(self.context, loadTimeline(self.project, "main"))
    piece = [found for found in renderer.stretchPieces(0, 109) if found.entry and found.entry.shot == 2][0]
    target, command, check = renderer.pieceFile(piece, cutRender.Profile(None, False, cutRender.draftEncoding), False)
    _, report = tools.runFFmpeg(command(os.path.join(self.project, "piece.mp4")), withReport=True)
    check(report)
    frameTimes = sourceProbe.frameTimesOf(tools, self.context.sourcePath("late"), 0)
    nearest = [24 + (8 * k + 5) // 10 for k in range(30)]
    with self.assertRaises(MediaError) as raised:
      cutRender.checkShownFrames(report, frameTimes, nearest, piece)
    self.assertEqual(str(raised.exception), "frame 16 of the cut (shot 2) should show source frame 25, and ffmpeg put "
      "out another picture there")

  def testTheSetptsFrameCounterAndFpsFilterPlaceFramesAsTheCompilerAssumes(self):
    # 24 a second into 30: slot k must take the last source frame that starts at or before k / 30.
    frameTimes = sourceProbe.frameTimesOf(tools, self.context.sourcePath("late"), 0)
    expression = cutRender.slotExpression(frameTimes, Fraction(0), Fraction(1), Fraction(30))
    target = os.path.join(self.project, "slots.mp4")
    tools.runFFmpeg(["-copyts", "-i", self.context.sourcePath("late"), "-vf",
      f"setpts='{expression}',fps=30:start_time=0", "-frames:v", "20", "-c:v", "libx264", "-qp", "0", "-y", target])
    self.assertEqual(identitiesOfVideo(target), [(3, 4 * k // 5) for k in range(20)])


class CacheTests(CutTestCase):
  def testASecondRenderMakesNothingAndAnEditMakesOnlyWhatItTouched(self):
    self.assertEqual(self.render()["piecesRendered"], 11)
    again = self.render()
    self.assertEqual((again["piecesRendered"], again["piecesFromCache"]), (0, 11))
    edit(self.project, lambda cut: edits.trimShot(cut, 4, "end", -2, "trim", "track"))
    trimmed = self.render()
    self.assertEqual((trimmed["piecesRendered"], trimmed["pieces"]), (2, 12))
    self.assertEqual(identitiesOfVideo(trimmed["file"]), expected[:65] + [black] * 2 + expected[67:])

  def testMovingAShotWithoutChangingItsPictureRendersNothing(self):
    self.render()
    edit(self.project, lambda cut: edits.shiftAfter(cut, 84, 6, None))
    moved = self.render()
    self.assertEqual((moved["piecesRendered"], moved["frames"]), (1, 115))
    self.assertEqual(identitiesOfVideo(moved["file"]), expected[:79] + [black] * 11 + expected[84:])

  def testASlipRendersThatShotAgainWithItsNewFrames(self):
    self.render()
    edit(self.project, lambda cut: edits.slipShot(cut, 1, None, Fraction(-1, 10)))
    slipped = self.render()
    self.assertEqual(slipped["piecesRendered"], 2)
    self.assertEqual(identitiesOfVideo(slipped["file"]), [(1, 7 + k) for k in range(5)] + expected[5:11]
      + [(1, 18 + k) for k in range(4)] + expected[15:])

  def testAClipLoggedAgainFromOtherContentIsRenderedAgain(self):
    self.render()
    shutil.copyfile(os.path.join(standardSources(), "ntsc.mp4"), os.path.join(self.project, "media", "plain.mp4"))
    sourceLibrary.logSource(tools, roots, self.project, os.path.join(self.project, "media", "plain.mp4"), "plain", True)
    relogged = self.render()
    self.assertEqual(relogged["piecesRendered"], 5)
    self.assertEqual([clip for clip, _ in identitiesOfVideo(relogged["file"])[:5]], [2] * 5)

  def testAClipChangedWithoutBeingLoggedAgainIsRefused(self):
    clip = os.path.join(self.project, "media", "plain.mp4")
    logged = sourceLibrary.loadSource(self.project, "plain").measured.identity
    shutil.copyfile(os.path.join(standardSources(), "ntsc.mp4"), clip)
    with self.assertRaises(ProjectError) as raised:
      self.render(0, 10, previewWidth=64)
    self.assertEqual(str(raised.exception), f"{clip} does not hold what was logged as plain: that had the SHA-256 "
      f"{logged.sha256} and {logged.size} bytes, and this has {mediaCache.hashOf(clip)} and {os.path.getsize(clip)} "
      "bytes; log it again with replace")

  def testTheFinalRenderReadsEachSourceWholeAndADraftTrustsWhatThisMachineRemembers(self):
    # Bytes changed behind an unchanged size and modified time: only reading the file whole can tell.
    clip = os.path.join(self.project, "media", "plain.mp4")
    logged = sourceLibrary.loadSource(self.project, "plain").measured.identity
    moment = os.stat(clip).st_mtime_ns
    with open(clip, "r+b") as media:
      media.seek(os.path.getsize(clip) - 1)
      lastByte = media.read(1)[0]
      media.seek(os.path.getsize(clip) - 1)
      media.write(bytes([lastByte ^ 255]))
    os.utime(clip, ns=(moment, moment))
    self.assertEqual(self.render(0, 10, previewWidth=64)["frames"], 10)
    with self.assertRaises(ProjectError) as raised:
      self.render()
    self.assertEqual(str(raised.exception), f"{clip} does not hold what was logged as plain: that had the SHA-256 "
      f"{logged.sha256}, and the file read whole for this render has {mediaCache.hashOf(clip)}; log it again with "
      "replace")

  def testARenderInterruptedHalfwayLeavesNoPieceThatLooksFinished(self):
    renderer = cutRender.CutRenderer(self.context, loadTimeline(self.project, "main"))
    piece = renderer.stretchPieces(15, 45)[0]
    target, command, _ = renderer.pieceFile(piece, cutRender.Profile(None, False, cutRender.finalEncoding), False)
    folder, fileName = os.path.split(target)
    with open(os.path.join(folder, f"{'0' * 32}.partial.{fileName}"), "wb") as partial:
      partial.write(b"half a file")
    self.assertFalse(os.path.exists(target))
    self.assertEqual(identitiesOfVideo(self.render(15, 45)["file"]), expected[15:45])

  def testARenderThatFailsLeavesNothingUnderAPiecesOrARendersName(self):
    renderer = cutRender.CutRenderer(self.context, loadTimeline(self.project, "main"))
    piece = renderer.stretchPieces(15, 45)[0]
    profile = cutRender.Profile(None, False, ("-c:v", "noSuchEncoder"))
    with self.assertRaises(MediaError):
      renderer.rendered([piece], profile)
    self.assertEqual(os.listdir(renderer.cache), [])

  def testTwoRendersOfTheSamePiecesAtOnceBothFinish(self):
    with ThreadPoolExecutor(max_workers=2) as pool:
      rendered = list(pool.map(lambda width: self.render(0, 60, previewWidth=width)["frames"], (192, 192)))
    self.assertEqual(rendered, [60, 60])
    self.assertEqual(identitiesOfVideo(os.path.join(self.project, "renders", "main.preview.0-59.mp4")), expected[:60])
    self.assertEqual(sorted(name for name in os.listdir(os.path.join(self.project, "cache", "pieces"))
      if ".partial." in name), [])
    self.assertEqual(os.listdir(os.path.join(self.project, "renders")), [".gitignore", "main.preview.0-59.mp4"])


class SoundTests(unittest.TestCase):
  """The song is clicks every half second from 0.5 s; the cut is 109 frames at 30 a second."""

  @classmethod
  def setUpClass(cls):
    cls.holder, cls.context = loggedProject(roots, **sources)
    cls.project = cls.holder.name
    song = makeClickTrack(os.path.join(cls.project, "song.wav"), 48000, 20, [0.5 + 0.5 * beat for beat in range(39)], set())
    songMap.mapSong(tools, roots, cls.project, song, 4, None)
    build(cls.project, shots)

  @classmethod
  def tearDownClass(cls):
    cls.holder.cleanup()

  def clicksIn(self, songStart):
    changeTimeline(self.project, "main", lambda cut: edits.setSongStart(cut, songStart))
    result = cutReview.renderCut(type(self.context)(tools, roots, self.project), "main", None, None, 64)
    sound = soundOf(result["file"])
    loud = [index for index, sample in enumerate(sound) if abs(sample) > 6000]
    starts = [index for position, index in enumerate(loud) if position == 0 or index - loud[position - 1] > 4800]
    return len(sound), starts

  def assertClicksAt(self, found, seconds):
    self.assertEqual(len(found), len(seconds))
    for start, second in zip(found, seconds):
      self.assertLessEqual(abs(start - second * 48000), 48, (start, second))

  def testTheSongPlaysFromItsStartUnderTheCutForTheCutsLength(self):
    length, clicks = self.clicksIn(0)
    self.assertLessEqual(abs(length - 109 * 1600), 1024)
    self.assertClicksAt(clicks, [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5])

  def testALaterSongStartDelaysTheSongAndLeavesSilenceBeforeIt(self):
    _, clicks = self.clicksIn(15)
    self.assertClicksAt(clicks, [1.0, 1.5, 2.0, 2.5, 3.0, 3.5])

  def testASongStartBeforeTheCutPlaysTheSongFromInside(self):
    _, clicks = self.clicksIn(-36)
    self.assertClicksAt(clicks, [0.3, 0.8, 1.3, 1.8, 2.3, 2.8, 3.3])

  def testACutThatLiesWhollyBeforeTheSongIsSilent(self):
    length, clicks = self.clicksIn(200)
    self.assertEqual((clicks, abs(length - 109 * 1600) <= 1024), ([], True))


class BurnInTests(CutTestCase):
  big = (768, 432)
  area = (420, 150)

  def glyphs(self, picture):
    """Which pixels of the top-left burn-in area are bright."""
    pixels = runFFmpeg(["-i", picture, "-vf", f"crop={self.area[0]}:{self.area[1]}:0:0", "-frames:v", "1", "-f",
      "rawvideo", "-pix_fmt", "gray", "-"])
    return [level > 128 for level in pixels]

  def drawn(self, shotText, clockText):
    """The burn-in as it must look for a shot number and a clock text, drawn here from the literal texts."""
    large, small = cutRender.burnInSizes(self.big)
    target = os.path.join(self.project, "reference.png")
    runFFmpeg(["-f", "lavfi", "-i", f"color=black:s={self.big[0]}x{self.big[1]}", "-vf", "format=yuv420p,"
      + cutRender.burnInLine(tools, shotText, 8, large) + "," + cutRender.burnInLine(tools, clockText, 16 + large, small),
      "-frames:v", "1", target])
    return self.glyphs(target)

  def burned(self, preview, frame):
    target = os.path.join(self.project, f"burned{frame}.png")
    runFFmpeg(["-i", preview, "-vf", f"select='eq(n,{frame})'", "-frames:v", "1", target])
    return self.glyphs(target)

  def differing(self, seen, reference):
    """How many pixels differ between the first and last bright pixel of each row of the reference, which is inside
    the burn-in's black box, counting only pixels the reference shows away from a glyph's edge, where the preview's
    lossy encoding cannot flip them."""
    width = self.area[0]
    inside = lambda index: all(0 <= other < len(reference) and reference[other] == reference[index]
      for other in (index - 1, index + 1, index - width, index + width))
    count = 0
    for row in range(len(reference) // width):
      bright = [column for column in range(width) if reference[row * width + column]]
      if bright:
        count += sum(seen[index] != reference[index] for index in range(row * width + bright[0],
          row * width + bright[-1] + 1) if inside(index))
    return count

  def testEachFrameCarriesItsShotNumberItsFrameNumberAndItsTime(self):
    build(self.project, shots, name="big", size=self.big)
    preview = cutReview.renderCut(self.fresh(), "big", None, None, self.big[0])
    for frame, shot, clock in ((0, "1", "f0 0:00.000"), (3, "1", "f3 0:00.100"), (7, "9", "f7 0:00.233"),
        (50, "3", "f50 0:01.666"), (81, "-", "f81 0:02.700"), (108, "8", "f108 0:03.600")):
      seen = self.burned(preview["file"], frame)
      right = self.differing(seen, self.drawn(shot, clock))
      time = clock.split(" ")[1]
      otherFrame = self.differing(seen, self.drawn(shot, f"f{frame - 1 if frame else 1} {time}"))
      otherShot = self.differing(seen, self.drawn("5" if shot != "5" else "6", clock))
      self.assertEqual(right, 0, (frame, clock))
      self.assertGreater(min(otherFrame, otherShot), 20, (frame, otherFrame, otherShot))

  def testThePreviewShowsTheSameFramesAsTheCut(self):
    self.assertEqual(identitiesOfVideo(self.render(previewWidth=192)["file"]), expected)

  def testAPreviewIsSmallAndKeepsTheFramesShape(self):
    preview = self.render(0, 30, previewWidth=96)
    probe = sourceProbe.measure(tools, preview["file"]).video
    self.assertEqual((probe.width, probe.height, probe.frameCount, os.path.basename(preview["file"])),
      (96, 54, 30, "main.preview.0-29.mp4"))

  def testAPreviewWidthThatIsOddOrWiderThanTheTimelineIsRefused(self):
    for width in (95, 400, 32):
      with self.assertRaises(ProjectError) as raised:
        self.render(previewWidth=width)
      self.assertEqual(str(raised.exception), f"a render's width is even, from 64 to the timeline's 192, got {width}")


class GrabTests(CutTestCase):
  def testAGrabOfTheCutIsThatFrameOfTheFinalRender(self):
    grabbed = cutReview.grabCutFrame(self.context, "main", None, 47, None)
    self.assertEqual((identityOfPicture(grabbed["file"]), grabbed["shot"], grabbed["time"], grabbed["width"]),
      (expected[47], "shot 3", "47/30", 192))

  def testAGrabByTimeIsTheFrameOnScreenThen(self):
    grabbed = cutReview.grabCutFrame(self.context, "main", Fraction("0.52"), None, None)
    self.assertEqual((grabbed["frame"], identityOfPicture(grabbed["file"])), (15, expected[15]))

  def testAFrameOutsideTheCutIsRefused(self):
    with self.assertRaises(ProjectError) as raised:
      cutReview.grabCutFrame(self.context, "main", None, 109, None)
    self.assertEqual(str(raised.exception), "frame 109 is outside the cut, which has frames 0 to 108")


if __name__ == "__main__":
  unittest.main()
