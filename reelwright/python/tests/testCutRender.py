import copy
import os
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import numpy

from standardCut import black, build, expected, shots, sources
from syntheticMedia import (frameHeight, frameWidth, identitiesOfVideo, identityIn, loggedProject, makeClickTrack, noise,
  pixelAt, readPicture, roots, runFFmpeg, soundOf, standardSources, tools, writeWave)
from videoEdit import cutRender, cutReview, mediaCache, songMap, sourceLibrary, sourceProbe
from videoEdit import timelineEdits as edits
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline


def edit(project, operation):
  changeTimeline(project, "main", operation)


class CutTestCase(unittest.TestCase):
  def setUp(self):
    self.holder, self.context = loggedProject(roots, **sources)
    self.project = self.holder.name
    build(self.project)

  def tearDown(self):
    self.holder.cleanup()

  def fresh(self):
    self.context = ProjectContext(tools, roots, self.project)
    return self.context

  def render(self, first=None, end=None, previewWidth=None, name="main"):
    return cutReview.renderCut(self.fresh(), name, first, end, previewWidth)


class FrameRuleTests(CutTestCase):
  def testEveryFrameOfTheRenderIsTheSourceFrameTheRuleNames(self):
    result = self.render()
    self.assertEqual(identitiesOfVideo(result["file"]), expected)
    self.assertEqual({key: value for key, value in result.items() if key != "file"}, {"firstFrame": 0, "lastFrame": 108,
      "frames": 109, "seconds": "109/30", "width": 192, "height": 108, "pieces": 11, "piecesRendered": 11,
      "piecesFromCache": 0, "hasSound": False, "shots": [1, 9, 2, 3, 4, 5, 6, 7, 8], "framesWithoutAShot": 5})

  def testAStretchOfTheCutIsThoseFramesOnly(self):
    result = self.render(40, 60)
    self.assertEqual(identitiesOfVideo(result["file"]), expected[40:60])
    self.assertEqual((os.path.basename(result["file"]), result["firstFrame"], result["lastFrame"]), ("main.40-59.mp4", 40, 59))

  def testTheJoinedFileHasTheTimelinesRateAndEveryFrameOnItsOwnTime(self):
    times = sourceProbe.frameTimesOf(tools, self.render()["file"], 0)
    self.assertEqual((times.frameRate, times.isConstant, times.count, times.duration),
      (Fraction(30), True, 109, Fraction(109, 30)))

  def testPiecesWhoseLengthsAreNoWholeMillisecondsJoinWithEveryFrameOnItsExactTime(self):
    # At 24 a second a frame lasts 41 2/3 ms, and a piece's header may hold its length rounded to the millisecond:
    # forty pieces joined on those lengths would put the last frames visibly off their times.
    lengths = [1, 2, 4, 5, 7] * 8
    starts = [sum(lengths[:number]) for number in range(len(lengths))]
    build(self.project, [("V1", start, length, "plain", f"{number % 30}/30", "1")
      for number, (start, length) in enumerate(zip(starts, lengths))], frameRate="24", name="short")
    result = self.render(name="short")
    times = sourceProbe.frameTimesOf(tools, result["file"], 0)
    self.assertEqual([(timestamp - times.timestamps[0]) * times.timeBase for timestamp in times.timestamps],
      [Fraction(frame, 24) for frame in range(152)])
    self.assertEqual(identitiesOfVideo(result["file"]), [(1, number % 30 + 5 * k // 4)
      for number, length in enumerate(lengths) for k in range(length)])
    # A piece of one or two frames has no reordered frames and one of seven has: their own decoding times would not
    # rise across the join, and are counted anew through the cut, two frames ahead of the first frame's time.
    _, packets = sourceProbe.renderedFrameTimes(tools, result["file"])
    self.assertEqual([decoded for _, decoded in packets], [1000 * (number - 2) for number in range(152)])
    self.assertEqual(sorted(shown for shown, _ in packets), [1000 * number for number in range(152)])

  def testAnNTSCTimelineKeepsItsExactRate(self):
    with loggedProject(roots, ntsc="ntsc.mp4", plain="plain.mp4")[0] as project:
      build(project, [("V1", 0, 20, "ntsc", "10010/30000", "1"), ("V1", 20, 20, "plain", "1", "1")], "30000/1001")
      result = cutReview.renderCut(ProjectContext(tools, roots, project), "main", None, None, None)
      times = sourceProbe.frameTimesOf(tools, result["file"], 0)
      self.assertEqual((times.frameRate, times.isConstant, times.count), (Fraction(30000, 1001), True, 40))
      self.assertEqual(identitiesOfVideo(result["file"]), [(2, 10 + k) for k in range(20)]
        + [(1, (30 + k * 1001 // 1000)) for k in range(20)])

  def testASourceOfAnotherShapeIsFittedInsideTheFrameWithBars(self):
    with loggedProject(roots, turned="turned.mp4")[0] as project:
      build(project, [("V1", 0, 4, "turned", "0.5", "1")])
      picture = cutReview.grabCutFrame(ProjectContext(tools, roots, project), "main", None, 2, None)
      image = readPicture(picture["file"])
      # The turned clip is 108 by 192; fitted into 192 by 108 it is 60 wide (even numbers) and stands in the middle.
      self.assertEqual(identityIn(image, 66, 0, 60, 108, vertical=True, reverse=True), (1, 17))
      self.assertEqual((pixelAt(image, 30, 54), pixelAt(image, 160, 54)), ((0, 0, 0), (0, 0, 0)))

  def testAClipOfNonSquarePixelsFillsTheFrameAtItsDisplayShape(self):
    # wide is 96 by 108 with pixels twice as wide as high, at 25 a second: frame k shows its frame 5 + 5k // 6.
    build(self.project, [("V1", 0, 4, "wide", "0.2", "1")], name="wide")
    self.assertEqual(identitiesOfVideo(self.render(name="wide")["file"]), [(6, 5), (6, 5), (6, 6), (6, 7)])

  def testAShotShowsThePictureStreamItsSourceWasLoggedWith(self):
    # twoPictures.mkv holds plain's picture as stream 0 and ntsc's, at 30000/1001 a second, as stream 1: on a timeline
    # at 30 a second its frame 30 is still on screen one frame later.
    clip = shutil.copyfile(os.path.join(standardSources(), "twoPictures.mkv"), os.path.join(self.project, "media", "two.mkv"))
    for name, stream in (("first", 0), ("second", 1)):
      sourceLibrary.logSource(tools, roots, self.project, clip, name, False, videoStream=stream)
    build(self.project, [("V1", 0, 3, "first", "1", "1"), ("V1", 3, 3, "second", "1001/1000", "1")], name="streams")
    self.assertEqual(identitiesOfVideo(self.render(name="streams")["file"]),
      [(1, 30), (1, 31), (1, 32), (2, 30), (2, 30), (2, 31)])

  def testTheSlowestAndTheFastestTimelineRateRender(self):
    # At one frame a second frame k shows the source one second on; at 240 a second each source frame shows eight
    # times.
    for rate, length, shown in (("1", 3, [(1, 30 * k) for k in range(3)]), ("240", 48, [(1, k // 8) for k in range(48)])):
      name = f"rate{rate}"
      build(self.project, [("V1", 0, length, "plain", "0", "1")], frameRate=rate, name=name)
      result = self.render(name=name)
      times = sourceProbe.frameTimesOf(tools, result["file"], 0)
      self.assertEqual((times.frameRate, times.count, identitiesOfVideo(result["file"])), (Fraction(rate), length, shown))
      self.assertEqual(identitiesOfVideo(self.render(previewWidth=192, name=name)["file"]), shown)

  def testTheSmallestTimelineFrameRendersAndPreviews(self):
    build(self.project, [("V1", 0, 4, "plain", "0.5", "1")], name="small", size=(64, 64))
    final, preview = self.render(name="small"), self.render(previewWidth=64, name="small")
    self.assertEqual([(found["width"], found["height"], found["frames"]) for found in (final, preview)], [(64, 64, 4)] * 2)
    # The clip is fitted as 64 by 36 between bars of 14 lines.
    image = readPicture(cutReview.grabCutFrame(self.fresh(), "small", None, 2, None)["file"])
    self.assertEqual((image[0], image[1], identityIn(image, 0, 14, 64, 36), pixelAt(image, 32, 6), pixelAt(image, 32, 57)),
      (64, 64, (1, 17), (0, 0, 0), (0, 0, 0)))

  def testATimelineWithoutShotsHasNoCutToRender(self):
    createTimeline(self.project, "empty", Fraction(30), frameWidth, frameHeight, 0)
    for previewWidth in (None, 96):
      with self.assertRaises(ProjectError) as raised:
        self.render(previewWidth=previewWidth, name="empty")
      self.assertEqual(str(raised.exception), "the timeline holds no shots, so there is no cut to look at")
    changeTimeline(self.project, "empty", lambda cut: edits.addTrack(cut, "V1"))
    with self.assertRaises(ProjectError) as raised:
      self.render(name="empty")
    self.assertEqual(str(raised.exception), "the timeline holds no shots, so there is no cut to look at")

  def testAStretchOutsideTheCutIsRefused(self):
    for first, end in ((0, 110), (50, 50), (-1, 20)):
      with self.assertRaises(ProjectError) as raised:
        self.render(first, end)
      self.assertEqual(str(raised.exception), f"frames {first} to {end - 1} are not a stretch of the cut, which has "
        "frames 0 to 108")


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

  def testAJoinWhoseFramesAreNotAllThereIsRefusedAndLeavesNoFile(self):
    renderer = cutRender.CutRenderer(self.context, loadTimeline(self.project, "main"))
    rendered, _ = renderer.rendered(renderer.stretchPieces(0, 15), cutRender.Profile(None, False, cutRender.draftEncoding))
    longer = [(cutRender.Piece(piece.first, piece.end + 1, piece.entry), pieceFile) for piece, pieceFile in rendered]
    folder = os.path.join(self.project, "joined")
    os.makedirs(folder)
    with self.assertRaises(MediaError) as raised:
      renderer.joined(longer, os.path.join(folder, "cut.mp4"), False)
    self.assertEqual((str(raised.exception), os.listdir(folder)),
      ("the joined pieces hold 15 frames where 18 were rendered", []))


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
    self.assertEqual(self.render(0, 10, previewWidth=64)["frames"], 10)
    moment = os.stat(clip).st_mtime_ns
    with open(clip, "r+b") as media:
      media.seek(os.path.getsize(clip) - 1)
      lastByte = media.read(1)[0]
      media.seek(os.path.getsize(clip) - 1)
      media.write(bytes([lastByte ^ 255]))
    os.utime(clip, ns=(moment, moment))
    self.assertEqual(self.render(0, 12, previewWidth=64)["frames"], 12)
    with self.assertRaises(ProjectError) as raised:
      self.render()
    self.assertEqual(str(raised.exception), f"{clip} does not hold what was logged as plain: that had the SHA-256 "
      f"{logged.sha256}, and the file read whole for this render has {mediaCache.hashOf(clip)}; log it again with "
      "replace")

  def testTheFinalRenderTakesNoPieceFromALookThatDidNotReadItsSourceWhole(self):
    # A grab at the timeline's size makes a piece in the final encoding without reading its source whole.
    cutReview.grabCutFrame(self.fresh(), "main", None, 20, None)
    self.assertEqual(len(os.listdir(os.path.join(self.project, "cache", "pieces"))), 1)
    first = self.render()
    self.assertEqual((first["piecesRendered"], first["piecesFromCache"]), (11, 0))
    self.assertEqual(self.render()["piecesRendered"], 0)
    # And a look afterwards makes its own piece again: the two kinds never stand in for each other.
    cutReview.grabCutFrame(self.fresh(), "main", None, 21, None)
    self.assertEqual(len(os.listdir(os.path.join(self.project, "cache", "pieces"))), 12)

  def testAPiecesNameChangesWithEverythingThatDecidesItsPixels(self):
    timeline = loadTimeline(self.project, "main")
    plain, burned = (cutRender.Profile(96, burnIn, cutRender.draftEncoding) for burnIn in (False, True))

    def names(usedTools, readWhole=False, compiler=cutRender.compilerVersion):
      """The cache names of shot 2's piece and of the black piece, without and with the burn-in."""
      renderer = cutRender.CutRenderer(ProjectContext(usedTools, roots, self.project), timeline)
      pieces = [piece for piece in renderer.stretchPieces(0, 109) if piece.entry is None or piece.entry.shot == 2]
      before, cutRender.compilerVersion = cutRender.compilerVersion, compiler
      try:
        return [os.path.basename(renderer.pieceFile(piece, profile, readWhole)[0]) for piece in pieces
          for profile in (plain, burned)]
      finally:
        cutRender.compilerVersion = before
    usual = names(tools)
    self.assertEqual((len(set(usual)), names(tools)), (4, usual))
    otherFont = copy.copy(tools)
    otherFont.labelFont = os.path.join(self.project, "font.ttf")
    with open(tools.labelFont, "rb") as font, open(otherFont.labelFont, "wb") as changed:
      changed.write(font.read() + b"\0")
    otherVersion = copy.copy(tools)
    otherVersion.version = "9.1-other"
    differs = lambda found: [name != known for name, known in zip(found, usual)]
    self.assertEqual(differs(names(otherFont)), [False, True, False, True])
    self.assertEqual(differs(names(otherVersion)), [True, True, True, True])
    self.assertEqual(differs(names(tools, compiler=cutRender.compilerVersion + 1)), [True, True, True, True])
    # Only a piece that shows a source can be made with that source read whole.
    self.assertEqual(differs(names(tools, readWhole=True)), [True, True, False, False])

  def testARenderInterruptedHalfwayLeavesNoPieceThatLooksFinished(self):
    renderer = cutRender.CutRenderer(self.context, loadTimeline(self.project, "main"))
    piece = renderer.stretchPieces(15, 45)[0]
    target, command, _ = renderer.pieceFile(piece, cutRender.Profile(None, False, cutRender.finalEncoding), True)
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

  def testAProjectFolderWithAQuoteInItsNameRenders(self):
    with tempfile.TemporaryDirectory() as holder:
      project = os.path.join(holder, "the owner's cut")
      shutil.copytree(self.project, project)
      result = cutReview.renderCut(ProjectContext(tools, roots, project), "main", 0, 30, 192)
      self.assertEqual(identitiesOfVideo(result["file"]), expected[:30])


class SoundTests(unittest.TestCase):
  """The song is clicks every half second from 0.5 s; the cut is 109 frames at 30 a second."""

  @classmethod
  def setUpClass(cls):
    cls.holder, cls.context = loggedProject(roots, **sources)
    cls.project = cls.holder.name
    song = makeClickTrack(os.path.join(cls.project, "song.wav"), 48000, 20, [0.5 + 0.5 * beat for beat in range(39)], set())
    songMap.mapSong(tools, roots, cls.project, song, 4, None)
    build(cls.project)

  @classmethod
  def tearDownClass(cls):
    cls.holder.cleanup()

  def clicksIn(self, songStart):
    changeTimeline(self.project, "main", lambda cut: edits.setSongStart(cut, songStart))
    result = cutReview.renderCut(ProjectContext(tools, roots, self.project), "main", None, None, 64)
    sound = soundOf(result["file"])
    loud = [index for index, sample in enumerate(sound) if abs(sample) > 6000]
    starts = [index for position, index in enumerate(loud) if position == 0 or index - loud[position - 1] > 4800]
    return len(sound), starts, result["hasSound"]

  def assertClicksAt(self, found, seconds):
    self.assertEqual(len(found), len(seconds))
    for start, second in zip(found, seconds):
      self.assertLessEqual(abs(start - second * 48000), 48, (start, second))

  def testTheSongPlaysFromItsStartUnderTheCutForTheCutsLength(self):
    length, clicks, hasSound = self.clicksIn(0)
    self.assertEqual((hasSound, length), (True, 109 * 1600))
    self.assertClicksAt(clicks, [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5])

  def testALaterSongStartDelaysTheSongAndLeavesSilenceBeforeIt(self):
    _, clicks, _ = self.clicksIn(15)
    self.assertClicksAt(clicks, [1.0, 1.5, 2.0, 2.5, 3.0, 3.5])

  def testASongStartBeforeTheCutPlaysTheSongFromInside(self):
    _, clicks, _ = self.clicksIn(-36)
    self.assertClicksAt(clicks, [0.3, 0.8, 1.3, 1.8, 2.3, 2.8, 3.3])

  def testACutThatLiesWhollyBeforeTheSongIsSilent(self):
    length, clicks, _ = self.clicksIn(200)
    self.assertEqual((clicks, length), ([], 109 * 1600))

  def testACutThatLiesWhollyAfterTheSongIsSilent(self):
    length, clicks, _ = self.clicksIn(-700)
    self.assertEqual((clicks, length), ([], 109 * 1600))


class SoundCacheTests(unittest.TestCase):
  def setUp(self):
    self.holder, _ = loggedProject(roots, **sources)
    self.project = self.holder.name
    self.song = makeClickTrack(os.path.join(self.project, "song.wav"), 48000, 6, [0.5 + 0.5 * beat for beat in range(11)],
      set())
    songMap.mapSong(tools, roots, self.project, self.song, 4, None)
    build(self.project)

  def tearDown(self):
    self.holder.cleanup()

  def render(self, previewWidth=64):
    return cutReview.renderCut(ProjectContext(tools, roots, self.project), "main", None, None, previewWidth)

  def sounds(self):
    return len(os.listdir(os.path.join(self.project, "cache", "sound")))

  def testTheSoundIsEncodedOnceForACutOfOneLengthOnOnePlaceOfTheSong(self):
    self.render()
    self.assertEqual(self.sounds(), 1)
    # A slip changes a shot and nothing of the sound; a trim of the last shot changes the cut's length, and
    # another start of the song the samples.
    changeTimeline(self.project, "main", lambda cut: edits.slipShot(cut, 1, None, Fraction(-1, 10)))
    self.assertEqual((self.render()["piecesRendered"], self.sounds()), (2, 1))
    changeTimeline(self.project, "main", lambda cut: edits.trimShot(cut, 8, "end", -1, "trim", "track"))
    self.assertEqual((self.render()["frames"], self.sounds()), (108, 2))
    changeTimeline(self.project, "main", lambda cut: edits.setSongStart(cut, 4))
    self.assertEqual((self.render()["piecesRendered"], self.sounds()), (0, 3))

  def testTheFinalRenderReadsTheSongWholeAndKeepsItsOwnSound(self):
    self.render()
    self.assertEqual((self.render(None)["hasSound"], self.sounds()), (True, 2))
    logged = songMap.loadSong(self.project).measured.identity
    moment = os.stat(self.song).st_mtime_ns
    with open(self.song, "r+b") as media:
      media.seek(os.path.getsize(self.song) - 1)
      lastByte = media.read(1)[0]
      media.seek(os.path.getsize(self.song) - 1)
      media.write(bytes([lastByte ^ 255]))
    os.utime(self.song, ns=(moment, moment))
    self.assertEqual(self.render()["frames"], 109)
    with self.assertRaises(ProjectError) as raised:
      self.render(None)
    self.assertEqual(str(raised.exception), f"{self.song} does not hold what was logged as the song: that had the "
      f"SHA-256 {logged.sha256}, and the file read whole for this render has {mediaCache.hashOf(self.song)}; put the "
      "mapped file back, or remove song.json and map this one")


class SoundPlacementTests(unittest.TestCase):
  """The song is 12 s at 44.1 kHz: clicks every half second for the beat tracker over quiet noise that repeats
  nowhere, so where a stretch of it lies can be found to the sample. The cut runs at 24 a second, 1837.5 samples a
  frame."""
  rate = 44100

  @classmethod
  def setUpClass(cls):
    cls.holder, cls.context = loggedProject(roots, plain="plain.mp4", late="late.mkv")
    cls.project = cls.holder.name
    seconds = 12
    path = makeClickTrack(os.path.join(cls.project, "clicks.wav"), cls.rate, seconds,
      [0.5 + 0.5 * beat for beat in range(2 * seconds - 1)], set())
    clicks = numpy.array(soundOf(path, cls.rate), dtype=numpy.float64) / 32768
    cls.song = clicks * 0.6 + numpy.array(noise(7, len(clicks))) * 0.03
    songMap.mapSong(tools, roots, cls.project, writeWave(os.path.join(cls.project, "song.wav"), cls.rate,
      cls.song.tolist()), 4, Fraction(120))
    build(cls.project, [("V1", 0, 40, "plain", "0", "1"), ("V1", 40, 50, "late", "0", "1")], frameRate="24")

  @classmethod
  def tearDownClass(cls):
    cls.holder.cleanup()

  def soundOfCut(self, songStart, first=None, end=None):
    changeTimeline(self.project, "main", lambda cut: edits.setSongStart(cut, songStart))
    result = cutReview.renderCut(ProjectContext(tools, roots, self.project), "main", first, end, 64)
    return numpy.array(soundOf(result["file"], self.rate), dtype=numpy.float64) / 32768

  def placeOf(self, sound, songFrom, soundFrom, length):
    """How many samples later than soundFrom the stretch of song from songFrom lies in a sound, searched 300
    samples either way, and how alike the two are there (1 is the same sound)."""
    wanted = self.song[songFrom:songFrom + length]
    alike = [float(numpy.dot(sound[soundFrom + lag:soundFrom + lag + length], wanted)
      / (numpy.linalg.norm(sound[soundFrom + lag:soundFrom + lag + length]) * numpy.linalg.norm(wanted)))
      for lag in range(-300, 301)]
    return alike.index(max(alike)) - 300, max(alike)

  def testEveryFrameStartsOnTheSongsSampleRoundedDown(self):
    sound = self.soundOfCut(0)
    self.assertEqual(len(sound), 90 * 3675 // 2)
    lag, alike = self.placeOf(sound, 20000, 20000, 40000)
    self.assertEqual(lag, 0)
    self.assertGreater(alike, 0.99)

  def testALaterSongStartIsSilentUntilTheSongsFirstSample(self):
    # The song's first sample plays 12862.5 samples into the cut; frame 0 starts on sample -12863 of the song.
    sound = self.soundOfCut(7)
    self.assertEqual(float(numpy.abs(sound[:11000]).max()), 0.0)
    self.assertEqual(self.placeOf(sound, 20000, 20000 + 12863, 40000)[0], 0)

  def testAStretchRenderedAloneCarriesTheSamplesTheWholeCutCarriesThere(self):
    # Frame 31 starts 56962.5 samples into the song: the stretch before it ends, and the stretch from it starts, on
    # sample 56962.
    before, after = self.soundOfCut(0, 0, 31), self.soundOfCut(0, 31, 90)
    self.assertEqual((len(before), len(after)), (56962, 90 * 3675 // 2 - 56962))
    self.assertEqual((self.placeOf(before, 10000, 10000, 30000)[0], self.placeOf(after, 56962 + 5000, 5000, 40000)[0]),
      (0, 0))

  def testASongStartInsideTheSongStartsTheCutOnThatSample(self):
    sound = self.soundOfCut(-25)
    self.assertEqual(self.placeOf(sound, 25 * 3675 // 2 + 30000, 30000, 40000)[0], 0)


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
    build(self.project, name="big", size=self.big)
    preview = self.render(previewWidth=self.big[0], name="big")
    for frame, shot, clock in ((0, "1", "f0 0:00.000"), (3, "1", "f3 0:00.100"), (7, "9", "f7 0:00.233"),
        (50, "3", "f50 0:01.666"), (81, "-", "f81 0:02.700"), (108, "8", "f108 0:03.600")):
      seen = self.burned(preview["file"], frame)
      right = self.differing(seen, self.drawn(shot, clock))
      time = clock.split(" ")[1]
      otherFrame = self.differing(seen, self.drawn(shot, f"f{frame - 1 if frame else 1} {time}"))
      otherShot = self.differing(seen, self.drawn("5" if shot != "5" else "6", clock))
      self.assertEqual(right, 0, (frame, clock))
      self.assertGreater(min(otherFrame, otherShot), 20, (frame, otherFrame, otherShot))

  def testTheClockCountsMinutesPastTheFirst(self):
    # Shot 1 moved to start two minutes and a third of a second in: frame 3610 of a cut at 30 a second.
    build(self.project, [("V1", 3600, 15, "plain", "1/3", "1")], name="late", size=self.big)
    preview = self.render(3608, 3612, previewWidth=self.big[0], name="late")
    self.assertEqual(self.differing(self.burned(preview["file"], 2), self.drawn("1", "f3610 2:00.333")), 0)
    self.assertGreater(self.differing(self.burned(preview["file"], 2), self.drawn("1", "f3610 0:00.333")), 20)

  def testThePreviewShowsTheSameFramesAsTheCut(self):
    self.assertEqual(identitiesOfVideo(self.render(previewWidth=192)["file"]), expected)

  def testAPreviewIsSmallAndKeepsTheFramesShape(self):
    preview = self.render(0, 30, previewWidth=96)
    probe = sourceProbe.measure(tools, preview["file"]).video
    self.assertEqual((probe.width, probe.height, probe.frameCount, os.path.basename(preview["file"]), preview["width"],
      preview["height"]), (96, 54, 30, "main.preview.0-29.mp4", 96, 54))

  def testAPreviewWidthThatIsOddOrWiderThanTheTimelineIsRefused(self):
    for width in (95, 400, 32):
      with self.assertRaises(ProjectError) as raised:
        self.render(previewWidth=width)
      self.assertEqual(str(raised.exception), f"a render's width is even, from 64 to the timeline's 192, got {width}")


if __name__ == "__main__":
  unittest.main()
