import copy
import dataclasses
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import numpy

from standardCut import black, build, expected, sources
from syntheticMedia import (frameHeight, frameWidth, h264, identitiesOfVideo, identityIn, loggedProject, makeClickTrack,
  makeVideo, noise, pixelAt, readPicture, roots, runFFmpeg, soundOf, standardSources, tools, watchedTools, writeWave)
from layerCut import proofsOf
from videoEdit import cutRender, cutReview, mediaCache, projectFiles, songMap, sourceLibrary, sourceProbe, sourceStreams
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import Profile
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceProbe import FrameTimes
from videoEdit.timelineModel import changeTimeline, copyTimeline, createTimeline, loadTimeline


def edit(project, operation, name="main"):
  changeTimeline(project, name, operation)


def cached(project, kind="pieces"):
  """{folder of the cache: its files} for the folders of pieces, or of sound, that hold any."""
  root = os.path.join(project, "cache", kind)
  return {name: sorted(os.listdir(os.path.join(root, name))) for name in sorted(os.listdir(root))} \
    if os.path.isdir(root) else {}


def halfMade(project):
  """The files under a project's derived folders that still carry the name they were being made under."""
  return sorted(os.path.join(folder, fileName) for name in ("review", "renders", "cache")
    for folder, _, fileNames in os.walk(os.path.join(project, name)) for fileName in fileNames if ".partial." in fileName)


def rendersIn(project):
  """The process numbers of every ffmpeg that is working in a project's folder."""
  listed = ("Get-CimInstance Win32_Process -Filter \"Name='ffmpeg.exe'\" | Where-Object { $_.CommandLine -like '*"
    + os.path.basename(project) + "*' } | ForEach-Object { $_.ProcessId }")
  return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", listed], capture_output=True,
    text=True).stdout.split()


def isWholeVideo(path):
  """Whether a file is a video ffprobe can read to its end, as one that ffmpeg finished writing is."""
  try:
    tools.runFFprobe(["-show_entries", "format=duration", path])
  except MediaError:
    return False
  return True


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

  def swapPlainBehindThisMachinesBack(self):
    """Puts other pictures, on the same frames at the same times, into plain's file and tells this machine it has
    read the file: what a look that trusts a size and a modified time cannot see."""
    clip = os.path.join(self.project, "media", "plain.mp4")
    logged = sourceLibrary.loadSource(self.project, "plain").measured.identity
    makeVideo(clip, 9, 90, "30", [*h264, "-c:a", "aac"], audioSeconds=3)
    tools.cache.remember(clip, mediaCache.stampOf(clip), logged.sha256)


class FrameRuleTests(CutTestCase):
  def testEveryFrameOfTheRenderIsTheSourceFrameTheRuleNames(self):
    result = self.render()
    self.assertEqual(identitiesOfVideo(result["file"]), expected)
    self.assertEqual(result, {"file": os.path.join(self.project, "renders", "main", "cut.mp4"), "firstFrame": 0,
      "lastFrame": 108, "frames": 109, "encoding": {"picture": "libx264 preset medium crf 16", "pixelFormat": "yuv420p",
      "colour": "smpte170m tv"}, "seconds": "109/30", "width": 192, "height": 108, "pieces": 11,
      "piecesRendered": 11, "piecesFromCache": 0, "groups": 0, "groupsJoined": 0,
      "cacheFilesThatFailedTheirProof": 0, "hasSound": False,
      "shots": [1, 9, 2, 3, 4, 5, 6, 7, 8], "framesWithoutAShot": 5})

  def testAStretchOfTheCutIsThoseFramesOnly(self):
    result = self.render(40, 60)
    self.assertEqual(identitiesOfVideo(result["file"]), expected[40:60])
    self.assertEqual((result["file"], result["firstFrame"], result["lastFrame"]),
      (os.path.join(self.project, "renders", "main", "cut.40-59.mp4"), 40, 59))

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
      result = cutReview.renderCut(ProjectContext(tools, roots, project), "main", None, None, None, None)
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

  def testTheSmallestTimelineFrameRendersAndIsTooSmallForAPreview(self):
    build(self.project, [("V1", 0, 4, "plain", "0.5", "1")], name="small", size=(64, 64))
    final = self.render(name="small")
    self.assertEqual((final["width"], final["height"], final["frames"]), (64, 64, 4))
    # The clip is fitted as 64 by 36 between bars of 14 lines.
    image = readPicture(cutReview.grabCutFrame(self.fresh(), "small", None, 2, None)["file"])
    self.assertEqual((image[0], image[1], identityIn(image, 0, 14, 64, 36), pixelAt(image, 32, 6), pixelAt(image, 32, 57)),
      (64, 64, (1, 17), (0, 0, 0), (0, 0, 0)))
    with self.assertRaises(ProjectError) as raised:
      self.render(previewWidth=64, name="small")
    self.assertEqual(str(raised.exception), "a preview 64 wide is too small for what is burned into it: the shot "
      "number \"1\" and the line \"f3 0:00.100\" reach 73 pixels across and 44 down a frame of 64 by 64; no preview of "
      "this timeline, which is 64 wide, carries them")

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


class OtherSourceTests(unittest.TestCase):
  """Sources a camera, a broadcast or an old capture hands over, each on timelines of other rates than its own."""

  @classmethod
  def setUpClass(cls):
    cls.holder, _ = loggedProject(roots, avi="coarse.avi", aviNTSC="coarseNTSC.avi", mov="coarse.mov",
      openStream="openGroups.ts", openFile="openGroups.mp4", midGroup="midGroup.ts")
    cls.project = cls.holder.name

  @classmethod
  def tearDownClass(cls):
    cls.holder.cleanup()

  def rendered(self, name, placed, frameRate):
    build(self.project, placed, frameRate=frameRate, name=name)
    return identitiesOfVideo(cutReview.renderCut(ProjectContext(tools, roots, self.project), name, None, None, None)["file"])

  def testAStreamThatCountsTimeInWholeFramesRendersOnAFasterTimeline(self):
    # Every AVI counts time in frames of its own rate, and a MOV may: on a faster timeline two frames of the
    # timeline start inside one such tick. (name, clip number, its rate, timeline rate, speed, sourceIn, frames)
    cases = (("avi", 15, 25, "30", "1", "0", 24), ("avi", 15, 25, "30000/1001", "1", "0", 24),
      ("avi", 15, 25, "60", "1", "1/3", 30), ("avi", 15, 25, "24", "1", "0", 12), ("avi", 15, 25, "25", "3/4", "0", 20),
      ("aviNTSC", 16, Fraction(30000, 1001), "60", "1", "0", 30), ("aviNTSC", 16, Fraction(30000, 1001), "30", "1", "0", 20),
      ("mov", 17, 30, "50", "1", "0", 30), ("mov", 17, 30, "60", "3/4", "0", 30))
    for number, (source, clip, rate, timelineRate, speed, sourceIn, frames) in enumerate(cases):
      with self.subTest(source=source, timelineRate=timelineRate, speed=speed):
        self.assertEqual(self.rendered(f"coarse{number}", [("V1", 0, frames, source, sourceIn, speed)], timelineRate),
          [(clip, int((Fraction(sourceIn) + k * Fraction(speed) / Fraction(timelineRate)) * rate)) for k in range(frames)])

  def testTheFinerTicksAreAWholeNumberToTheStreamsOwnAndNoLongerThanAFrameOfTheTimeline(self):
    # 25 frames a second counted in twenty-fifths, on 30 a second: fiftieths, two to a tick of the stream. Source
    # frame j, at tick 2j, first shows in slot ceil(6j / 5), which starts at tick 5/3 of a fiftieth times the slot.
    coarse = FrameTimes(tuple(range(75)), Fraction(1, 25), Fraction(25), True, Fraction(3), Fraction(0), (0,), None, None, None, None)
    ticks = sourceStreams.Ticks.of(coarse, Fraction(30))
    self.assertEqual((ticks.aSecond, ticks.timestamps[:4]), (50, (0, 2, 4, 6)))
    # The first six frames of the timeline show source frames 0, 0, 1, 2, 3, 4: the stream ends after frame 4, at
    # tick 8, and each frame is stamped with the slot it first shows in.
    self.assertEqual(sourceStreams.slotFilters(ticks, [0, 0, 1, 2, 3, 4], Fraction(30)), ["settb=expr=1/50", "trim=end_pts=9",
      "select='if(lt(pts,0),0,if(lt(pts,9),1,0))'", "setpts='if(lt(PTS,4),if(lt(PTS,2),0,3),if(lt(PTS,6),5,if(lt(PTS,8),7,8)))'",
      "tpad=stop=-1:stop_mode=clone", "fps=30:start_time=0"])
    # Backwards the frames are picked the same way, turned round, and stamped in the order they then come in: the
    # stream's first frame, which carries frame 2's timestamp, is frame 4 and shows in slot 0.
    self.assertEqual(sourceStreams.slotFilters(ticks, [4, 3, 2], Fraction(30)), ["settb=expr=1/50", "trim=end_pts=9",
      "select='if(lt(pts,4),0,if(lt(pts,9),1,0))'", "reverse", "setpts='if(lt(PTS,6),0,if(lt(PTS,8),2,3))'",
      "tpad=stop=-1:stop_mode=clone", "fps=30:start_time=0"])
    # Frames that are stepped over are dropped run by run.
    self.assertEqual(sourceStreams.slotFilters(ticks, [0, 1, 4, 5], Fraction(25))[2],
      "select='if(lt(pts,3),if(lt(pts,0),0,1),if(lt(pts,8),0,if(lt(pts,11),1,0)))'")
    # Ticks of 1/15360 s are finer than a frame already and stay.
    fine = FrameTimes(tuple(range(0, 46080, 512)), Fraction(1, 15360), Fraction(30), True, Fraction(3), Fraction(0),
      (0,), None, None, None, None)
    self.assertEqual(sourceStreams.Ticks.of(fine, Fraction(30)).aSecond, 15360)

  def testShotsOfClipsWithOpenGroupsRenderWhereverTheyStart(self):
    # Shots that start just after, on and just before keyframes that leave their group open, and so are reached
    # by seeks that make the decoder complain about pictures no shot shows.
    placed = [("V1", 20 * number, 20, source, f"{first}/30", "1") for number, (source, first) in enumerate(
      (("openStream", 31), ("openFile", 58), ("openStream", 89), ("openFile", 90), ("openStream", 119), ("openFile", 62)))]
    self.assertEqual(self.rendered("open", placed, "30"), [(13 if source == "openStream" else 14, first + k)
      for source, first in (("openStream", 31), ("openFile", 58), ("openStream", 89), ("openFile", 90),
      ("openStream", 119), ("openFile", 62)) for k in range(20)])

  def testAStreamThatStartsBetweenKeyframesRendersFromItsFirstKeyframe(self):
    # midGroup.ts starts on frame 30 of the stream it was cut from.
    self.assertEqual(self.rendered("mid", [("V1", 0, 12, "midGroup", "0", "1"), ("V1", 12, 6, "midGroup", "0.8", "1")], "30"),
      [(12, 30 + k) for k in range(12)] + [(12, 54 + k) for k in range(6)])


class ProofTests(CutTestCase):
  def testAPieceThatShowsOtherFramesThanTheRuleNamesIsRefused(self):
    renderer = cutRender.CutRenderer(self.context, loadTimeline(self.project, "main"))
    piece = [found for found in renderer.stretchPieces(0, 109) if found.shots == [2]][0]
    profile = Profile(None, False, "draft", False)
    renderer.makePiece(piece, profile, os.path.join(self.project, "piece.mp4"))
    proof, = proofsOf(renderer, piece.first, piece.end)
    nearest = [24 + (8 * k + 5) // 10 for k in range(30)]
    self.assertEqual((proof.wanted, proof.first, proof.entry.shot, proof.role), ([24 + 4 * k // 5 for k in range(30)], 15, 2,
      "shown"))
    stream = renderer.sourceStream

    def misled(entry, at):
      """The shot's stream, asked to prove the source frames nearest in time and not those on screen."""
      found = stream(entry, at)
      *chain, proofs = found.chain()
      found.chain = lambda: (*chain, [dataclasses.replace(proofs[0], wanted=nearest)])
      return found
    renderer.sourceStream = misled
    # By ffmpeg alone, and through the engine.
    for opacity in (1, Fraction(1, 2)):
      renderer.timeline.located(2)[1].opacity = Fraction(opacity)
      piece = [found for found in renderer.stretchPieces(0, 109) if found.shots == [2]][0]
      self.assertEqual(renderer.isPlain(piece, profile), opacity == 1)
      with self.assertRaises(MediaError) as raised:
        renderer.makePiece(piece, profile, os.path.join(self.project, "other.mp4"))
      self.assertEqual(str(raised.exception), "frame 16 of the cut (shot 2) should show source frame 25, and ffmpeg put "
        "out another picture there")

  def testAPieceWhoseSourceDecodesToOtherPixelsThanItWasLoggedWithIsRefusedAndLeavesNoFile(self):
    self.swapPlainBehindThisMachinesBack()
    with self.assertRaises(MediaError) as raised:
      self.render(0, 5, previewWidth=96)
    self.assertEqual(str(raised.exception), "frame 0 of the cut (shot 1) should show source frame 10, and ffmpeg put "
      "out another picture there")
    self.assertEqual((cached(self.project), os.listdir(os.path.join(self.project, "renders", "main")),
      halfMade(self.project)), ({"seen-96-burned-draft": []}, [], []))

  def testTheSlotFiltersPutEachSourceFrameOnTheFramesThatShowIt(self):
    # 24 a second into 30: slot k takes the last source frame that starts at or before k / 30.
    frameTimes = sourceProbe.frameTimesOf(tools, self.context.sourcePath("late"), 0)
    filters = sourceStreams.slotFilters(sourceStreams.Ticks.of(frameTimes, Fraction(30)), [4 * k // 5 for k in range(20)], Fraction(30))
    target = os.path.join(self.project, "slots.mp4")
    tools.runFFmpeg(["-copyts", "-i", self.context.sourcePath("late"), "-vf", ",".join(filters),
      "-frames:v", "20", "-c:v", "libx264", "-qp", "0", "-y", target])
    self.assertEqual(identitiesOfVideo(target), [(3, 4 * k // 5) for k in range(20)])

  def testAJoinWhoseFramesAreNotAllThereIsRefusedAndLeavesNoFile(self):
    renderer = cutRender.CutRenderer(self.context, loadTimeline(self.project, "main"))
    rendered, _, _ = renderer.rendered(renderer.stretchPieces(0, 15), Profile(None, False, "draft", False))
    longer = [(cutRender.Piece(piece.first, piece.end + 1, piece.layers), pieceFile) for piece, pieceFile in rendered]
    folder = os.path.join(self.project, "joined")
    os.makedirs(folder)
    with self.assertRaises(MediaError) as raised:
      renderer.joined(longer, os.path.join(folder, "cut.mp4"), None)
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
      self.render(0, 10, previewWidth=96)
    self.assertEqual(str(raised.exception), f"{clip} does not hold what was logged as plain: that had the SHA-256 "
      f"{logged.sha256} and {logged.size} bytes, and this has {mediaCache.hashOf(clip)} and {os.path.getsize(clip)} "
      "bytes; log it again with replace")

  def testTheFinalRenderReadsEachSourceWholeAndADraftTrustsWhatThisMachineRemembers(self):
    # A byte outside the pictures changed behind an unchanged size and modified time: only reading the file whole
    # can tell, and every frame a draft shows still has the pixels it was logged with.
    clip = os.path.join(self.project, "media", "plain.mp4")
    logged = sourceLibrary.loadSource(self.project, "plain").measured.identity
    self.assertEqual(self.render(0, 10, previewWidth=96)["frames"], 10)
    moment = os.stat(clip).st_mtime_ns
    with open(clip, "r+b") as media:
      media.seek(os.path.getsize(clip) - 1)
      lastByte = media.read(1)[0]
      media.seek(os.path.getsize(clip) - 1)
      media.write(bytes([lastByte ^ 255]))
    os.utime(clip, ns=(moment, moment))
    self.assertEqual(self.render(0, 12, previewWidth=96)["frames"], 12)
    with self.assertRaises(ProjectError) as raised:
      self.render()
    self.assertEqual(str(raised.exception), f"{clip} does not hold what was logged as plain: that had the SHA-256 "
      f"{logged.sha256}, and the file read whole for this render has {mediaCache.hashOf(clip)}; log it again with "
      "replace")

  def testTheFinalRenderTakesNoPieceFromALookThatDidNotReadItsSourceWhole(self):
    # A grab at the timeline's size makes a piece in the final encoding without reading its source whole.
    cutReview.grabCutFrame(self.fresh(), "main", None, 20, None)
    self.assertEqual({name: len(files) for name, files in cached(self.project).items()}, {"seen-full-plain-final": 1})
    first = self.render()
    self.assertEqual((first["piecesRendered"], first["piecesFromCache"]), (11, 0))
    self.assertEqual(self.render()["piecesRendered"], 0)
    # And a look afterwards takes its own piece again: the two kinds never stand in for each other.
    cutReview.grabCutFrame(self.fresh(), "main", None, 21, None)
    self.assertEqual({name: len(files) for name, files in cached(self.project).items()},
      {"seen-full-plain-final": 1, "whole-full-plain-final": 11})

  def testAPiecesNameChangesWithEverythingThatDecidesItsPixels(self):
    timeline = loadTimeline(self.project, "main")
    plain, burned = (Profile(96, burnIn, "draft", False) for burnIn in (False, True))

    def names(usedTools, compiler=cutRender.compilerVersion, encoding="draft"):
      """The cache names of shot 2's piece and of the black piece, without and with the burn-in."""
      renderer = cutRender.CutRenderer(ProjectContext(usedTools, roots, self.project), timeline)
      pieces = [piece for piece in renderer.stretchPieces(0, 109) if not piece.layers or piece.shots == [2]]
      before, cutRender.compilerVersion = cutRender.compilerVersion, compiler
      try:
        return [renderer.pieceKey(piece, dataclasses.replace(profile, encoding=encoding)) for piece in pieces
          for profile in (plain, burned)]
      finally:
        cutRender.compilerVersion = before
    usual = names(tools)
    self.assertEqual((len(set(usual)), names(tools), [len(name) for name in usual]), (4, usual, [40] * 4))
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
    self.assertEqual(differs(names(tools, encoding="final")), [True, True, True, True])

  def testAProfilesFolderOfTheCacheSaysHowItsPiecesWereMadeAndReadsBackAsTheProfile(self):
    named = {Profile(None, False, "final", True): "whole-full-plain-final", Profile(96, True, "draft", False):
      "seen-96-burned-draft", Profile(640, False, "draft", False): "seen-640-plain-draft",
      Profile(None, False, "final", False): "seen-full-plain-final"}
    self.assertEqual({profile: profile.folderName for profile in named}, named)
    self.assertEqual({name: Profile.ofFolder(name) for name in named.values()}, {name: profile
      for profile, name in named.items()})
    self.assertEqual([Profile.ofFolder(name) for name in ("seen-096-plain-draft", "seen-96-plain", "other",
      "whole-full-plain-lossless")], [None] * 4)

  def testAPieceOfTheCacheThatIsNoLongerWhatItWasKeptAsIsThrownAwayAndMadeAgain(self):
    self.assertEqual(self.render(previewWidth=96)["cacheFilesThatFailedTheirProof"], 0)
    folder = os.path.join(self.project, "cache", "pieces", "seen-96-burned-draft")
    # Something else cuts a piece short: it no longer has the size its name states.
    short = os.path.join(folder, cached(self.project)["seen-96-burned-draft"][3])
    with open(short, "r+b") as piece:
      piece.truncate(os.path.getsize(short) // 2)
    again = self.render(previewWidth=96)
    self.assertEqual((again["piecesRendered"], again["piecesFromCache"], again["cacheFilesThatFailedTheirProof"],
      os.path.exists(short) and os.path.getsize(short) == int(os.path.basename(short).split("-")[1]),
      identitiesOfVideo(again["file"], scaled=True)), (1, 10, 1, True, expected))
    self.assertEqual(self.render(previewWidth=96)["cacheFilesThatFailedTheirProof"], 0)

  def testTheFinalRenderReadsEveryPieceWholeAndADraftTrustsItsSize(self):
    self.render()
    self.render(previewWidth=96)
    for folderName in ("whole-full-plain-final", "seen-96-burned-draft"):
      # A byte changed inside a piece that keeps its size.
      path = os.path.join(self.project, "cache", "pieces", folderName, cached(self.project)[folderName][5])
      with open(path, "r+b") as piece:
        piece.seek(os.path.getsize(path) - 9)
        byte = piece.read(1)[0]
        piece.seek(os.path.getsize(path) - 9)
        piece.write(bytes([byte ^ 255]))
    final, draft = self.render(), self.render(previewWidth=96)
    self.assertEqual([(found["piecesRendered"], found["cacheFilesThatFailedTheirProof"]) for found in (final, draft)],
      [(1, 1), (0, 0)])
    self.assertEqual(identitiesOfVideo(final["file"]), expected)

  def testTwoRendersOfTheSamePiecesAtOnceBothFinish(self):
    with ThreadPoolExecutor(max_workers=2) as pool:
      rendered = list(pool.map(lambda width: self.render(0, 60, previewWidth=width)["frames"], (192, 192)))
    self.assertEqual(rendered, [60, 60])
    self.assertEqual(identitiesOfVideo(os.path.join(self.project, "renders", "main", "preview.0-59.mp4")), expected[:60])
    self.assertEqual((halfMade(self.project), os.listdir(os.path.join(self.project, "renders", "main"))),
      ([], ["preview.0-59.mp4"]))

  def testAProjectFolderWithAQuoteInItsNameRenders(self):
    with tempfile.TemporaryDirectory() as holder:
      project = os.path.join(holder, "the owner's cut")
      shutil.copytree(self.project, project)
      result = cutReview.renderCut(ProjectContext(tools, roots, project), "main", 0, 30, 192)
      self.assertEqual(identitiesOfVideo(result["file"]), expected[:30])


class GroupedJoinTests(CutTestCase):
  """A cut of forty shots of three frames: more pieces than are joined straight, so they are joined through
  groups."""

  def setUp(self):
    super().setUp()
    build(self.project, [("V1", 3 * number, 3, "plain", f"{number}/30", "1") for number in range(40)], name="long")

  def groupKeys(self):
    """The key of each group the long cut is joined through as it stands, in order."""
    renderer = cutRender.CutRenderer(self.fresh(), loadTimeline(self.project, "long"))
    return renderer.groupKeys(renderer.stretchPieces(0, renderer.timeline.length), Profile(None, False, "final", True))[1]

  def kept(self):
    return [name.split("-")[0] for name in cached(self.project, "groups").get("whole-full-plain-final", [])]

  def shotWhoseSlipEndsNoGroup(self):
    """A shot of the long cut whose piece ends no group, neither as it is nor slipped by half a frame: where a
    group ends is decided by its pieces' keys, so the slip of such a shot changes one group and moves no bound."""
    profile, timeline = Profile(None, False, "final", True), loadTimeline(self.project, "long")
    for shot in range(21, 41):
      keys = []
      for cut in (timeline, edits.slipShot(timeline.model_copy(deep=True), shot, None, Fraction(1, 60))):
        renderer = cutRender.CutRenderer(self.fresh(), cut)
        piece = next(piece for piece in renderer.stretchPieces(0, cut.length) if piece.shots == [shot])
        keys.append(renderer.pieceKey(piece, profile))
      if all(int(key[:8], 16) % cutRender.groupEvery for key in keys):
        return shot

  def testWhereAGroupEndsIsDecidedByItsPiecesKeysAndAtTheLatestAfterSixtyFourPieces(self):
    key = lambda number: f"{number:08x}" + "0" * 32
    self.assertEqual(cutRender.groupsOf([key(number) for number in (5, 16, 3, 7, 4096, 1)]), [[0, 1], [2, 3, 4], [5]])
    self.assertEqual(cutRender.groupsOf([key(1)] * 70), [list(range(64)), list(range(64, 70))])
    # A piece taken out of the first group leaves the others' pieces, and so their keys, as they were.
    before = [key(number) for number in (5, 9, 16, 3, 7, 32, 1, 2)]
    grouped = lambda keys: [[keys[place] for place in group] for group in cutRender.groupsOf(keys)]
    self.assertEqual((grouped(before)[1:], grouped(before[1:])[1:]), ([before[3:6], before[6:]],) * 2)

  def testACutOfManyPiecesIsJoinedThroughGroupsWithEveryFrameOnItsTime(self):
    keys = self.groupKeys()
    result = self.render(name="long")
    self.assertEqual((result["pieces"], result["piecesRendered"], result["groups"], result["groupsJoined"],
      sorted(self.kept())), (40, 40, len(keys), len(keys), sorted(keys)))
    self.assertEqual(identitiesOfVideo(result["file"]), [(1, number + k) for number in range(40) for k in range(3)])
    times = sourceProbe.frameTimesOf(tools, result["file"], 0)
    self.assertEqual([(timestamp - times.timestamps[0]) * times.timeBase for timestamp in times.timestamps],
      [Fraction(frame, 30) for frame in range(120)])
    again = self.render(name="long")
    self.assertEqual((again["piecesRendered"], again["piecesFromCache"], again["groups"], again["groupsJoined"]),
      (0, 40, len(keys), 0))

  def testAnEditJoinsTheGroupsItTouchedAgainAndNoOther(self):
    before = self.groupKeys()
    self.render(name="long")
    # Half a frame on, a shot shows the frames it showed, from another place in its clip: a piece of its own.
    slippedShot = self.shotWhoseSlipEndsNoGroup()
    edit(self.project, lambda cut: edits.slipShot(cut, slippedShot, None, Fraction(1, 60)), "long")
    slipped = self.groupKeys()
    result = self.render(name="long")
    self.assertEqual((sum(was != now for was, now in zip(before, slipped)), len(slipped), result["piecesRendered"],
      result["groupsJoined"]), (1, len(before), 1, 1))
    self.assertEqual(identitiesOfVideo(result["file"]), [(1, number + k) for number in range(40) for k in range(3)])
    # A shot taken out, the later ones closing the gap: no picture changes, so no piece is made, and only the
    # groups whose pieces changed are joined.
    edit(self.project, lambda cut: edits.removeShot(cut, 6, True, "track"), "long")
    closed = self.groupKeys()
    result = self.render(name="long")
    self.assertEqual((result["piecesRendered"], result["groupsJoined"], result["frames"]),
      (0, len(set(closed) - set(slipped)), 117))
    self.assertLess(len(set(closed) - set(slipped)), 3)

  def testAGroupOfTheCacheCutShortIsJoinedAgainFromItsPieces(self):
    self.render(name="long")
    folder = os.path.join(self.project, "cache", "groups", "whole-full-plain-final")
    short = os.path.join(folder, cached(self.project, "groups")["whole-full-plain-final"][0])
    with open(short, "r+b") as group:
      group.truncate(os.path.getsize(short) // 2)
    again = self.render(name="long")
    self.assertEqual((again["piecesRendered"], again["groupsJoined"], again["cacheFilesThatFailedTheirProof"],
      identitiesOfVideo(again["file"])), (0, 1, 1, [(1, number + k) for number in range(40) for k in range(3)]))

  def testPruningKeepsTheGroupsTheCutIsJoinedThroughAsItStands(self):
    self.render(name="long")
    slippedShot = self.shotWhoseSlipEndsNoGroup()
    edit(self.project, lambda cut: edits.slipShot(cut, slippedShot, None, Fraction(1, 60)), "long")
    self.render(name="long")
    now = self.groupKeys()
    self.assertEqual(len(self.kept()), len(now) + 1)
    cutReview.pruneCache(self.fresh())
    self.assertEqual((sorted(self.kept()), self.render(name="long")["groupsJoined"]), (sorted(now), 0))


class RenderFileTests(CutTestCase):
  def testNoTwoRendersShareAFileWhateverTheTimelinesAreNamed(self):
    # A timeline named as a preview's or a stretch's file once was: each render still has a file of its own.
    for name in ("cut", "cut.preview", "cut.0-9"):
      copyTimeline(self.project, "main", name)
    edit(self.project, lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 10)), "cut.preview")
    edit(self.project, lambda cut: edits.slipShot(cut, 1, None, Fraction(2, 10)), "cut.0-9")
    made = {(name, width, stretch): cutReview.renderCut(self.fresh(), name, *stretch, width)["file"]
      for name in ("cut", "cut.preview", "cut.0-9") for width in (None, 192) for stretch in ((None, None), (0, 10))}
    renders = os.path.join(self.project, "renders")
    self.assertEqual(made, {(name, width, stretch): os.path.join(renders, name, ("cut" if width is None else "preview")
      + ("" if stretch == (None, None) else ".0-9") + ".mp4") for name, width, stretch in made})
    self.assertEqual(len(set(made.values())), 12)
    # Shot 1 starts on plain's frame 10 in cut, 13 in cut.preview and 16 in cut.0-9, in every render of each.
    self.assertEqual({key: identitiesOfVideo(file)[0] for key, file in made.items()},
      {(name, width, stretch): (1, first) for name, first in (("cut", 10), ("cut.preview", 13), ("cut.0-9", 16))
      for width in (None, 192) for stretch in ((None, None), (0, 10))})


class KilledRenderTests(CutTestCase):
  """A render of forty-eight shots at 1920 by 1080, long enough to be stopped halfway."""
  shotCount = 48

  def setUp(self):
    super().setUp()
    # Every shot starts on another frame of its clip, so no two pieces are one file.
    build(self.project, [("V1", 45 * number, 45, ("plain", "ntsc")[number % 2], f"{number}/40", "1")
      for number in range(self.shotCount)], name="big", size=(1920, 1080))
    self.wanted = [((1, 2)[number % 2], int((Fraction(number, 40) + Fraction(k, 30))
      * (Fraction(30), Fraction(30000, 1001))[number % 2])) for number in range(self.shotCount) for k in range(45)]

  def testARenderStoppedHalfwayTakesItsFFmpegsWithItAndLeavesHalfMadeFilesThatTheNextRenderRemoves(self):
    child = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
      "renderInAnotherProcess.py"), self.project, "big"], stdout=subprocess.PIPE, text=True,
      cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
      env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    try:
      self.assertEqual(child.stdout.readline(), "rendering\n")
      beingMade = lambda: [path for path in halfMade(self.project) if os.path.getsize(path) > 0]
      deadline = time.monotonic() + 120
      while not beingMade():
        self.assertIsNone(child.poll(), "the render ended before a piece of it was seen half made")
        self.assertLess(time.monotonic(), deadline)
        time.sleep(0.05)
      # Another render of the project can be made meanwhile, and the first goes on.
      self.assertEqual(identitiesOfVideo(self.render(0, 30, previewWidth=96)["file"], scaled=True), expected[:30])
      stillRendering, working = child.poll() is None, len(rendersIn(self.project))
    finally:
      # The rendering process alone is stopped, as a server is whose session closes: nothing here stops the
      # ffmpegs it started, which belong to its job and end with it.
      child.kill()
      child.wait()
      child.stdout.close()
    deadline = time.monotonic() + 30
    while rendersIn(self.project) and time.monotonic() < deadline:
      time.sleep(0.1)
    left = halfMade(self.project)
    finished = cached(self.project)["whole-full-plain-final"]
    self.assertEqual((stillRendering, working > 0, rendersIn(self.project), len(left) > 0, [name for name in os.listdir(
      os.path.join(self.project, "renders", "big")) if ".partial." not in name]), (True, True, [], True, []))
    # An ffmpeg that had outlived the render would have written its piece to the end, and by the time no ffmpeg
    # is left every piece left half made would be a whole video. (One may be whole all the same: a piece whose
    # ffmpeg had just finished when the render was stopped, before the piece was given its name.) The ffmpegs that
    # ended with the render left theirs cut off in the middle, which nothing reads as a video.
    self.assertTrue([path for path in left if path.endswith(".mp4") and not isWholeVideo(path)], left)
    result = self.render(name="big")
    self.assertEqual((halfMade(self.project), result["pieces"], result["piecesFromCache"],
      result["cacheFilesThatFailedTheirProof"]), ([], self.shotCount, len([name for name in finished
      if ".partial." not in name]), 0))
    self.assertEqual(identitiesOfVideo(result["file"], scaled=True), self.wanted)


class PruneTests(CutTestCase):
  def files(self):
    return {os.path.join(folder, fileName): os.path.getsize(os.path.join(folder, fileName))
      for folder, _, fileNames in os.walk(os.path.join(self.project, "cache")) for fileName in fileNames
      if fileName != ".gitignore"}

  def testPruningRemovesWhatNoTimelineIsJoinedFromAndKeepsTheRest(self):
    self.render()
    self.render(previewWidth=96)
    self.render(40, 60)
    copyTimeline(self.project, "main", "other")
    edit(self.project, lambda cut: edits.slipShot(cut, 1, None, Fraction(-1, 10)))
    edit(self.project, lambda cut: edits.slipShot(cut, 4, None, Fraction(-1, 10)))
    edit(self.project, lambda cut: edits.slipShot(cut, 4, None, Fraction(-1, 10)), "other")
    self.render()
    before = self.files()
    # Eleven pieces of the cut as it was, final and preview; the two ends of the stretch rendered alone; and the
    # three final pieces the slips of shots 1 and 4 made. The other timeline still has shot 1 as it was, so its two
    # pieces stay in both kinds; shot 4 as it was is in no timeline, and the ends of the stretch never were.
    self.assertEqual({name: len(found) for name, found in cached(self.project).items()},
      {"seen-96-burned-draft": 11, "whole-full-plain-final": 16})
    pruned = cutReview.pruneCache(self.fresh())
    after = self.files()
    gone = set(before) - set(after)
    self.assertEqual(({name: len(found) for name, found in cached(self.project).items()}, pruned),
      ({"seen-96-burned-draft": 10, "whole-full-plain-final": 13}, {"removedFiles": 4,
      "removedBytes": sum(before[path] for path in gone), "keptFiles": 23, "keptBytes": sum(after.values()),
      "notNamed": [], "halfMadeFilesRemoved": 0}))
    self.assertEqual((len(gone), set(after) <= set(before)), (4, True))
    # Nothing a render of either timeline needs went: the final renders take every piece from the cache, and the
    # previews make only what the slips changed, shot 4 for both and the two stretches of shot 1 for main.
    self.assertEqual([self.render(name=name)["piecesRendered"] for name in ("main", "other")], [0, 0])
    self.assertEqual([self.render(previewWidth=96, name=name)["piecesRendered"] for name in ("other", "main")], [1, 2])

  def testPruningTellsWhyTheShotsItCouldNotNameHaveNoPieceAnyMore(self):
    self.render(previewWidth=96)
    # Shot 1, whose pieces are the cut's first and third, is slipped past its clip's end without a check.
    edit(self.project, lambda cut: edits.slipShot(cut, 1, None, Fraction(10)))
    pruned = cutReview.pruneCache(self.fresh())
    self.assertEqual((pruned["removedFiles"], [found["timeline"] for found in pruned["notNamed"]],
      [found["problem"][:34] for found in pruned["notNamed"]]), (2, ["main"], ["take a of shot 1 needs plain from "]))

  def testPruningRemovesWhatAStoppedProcessLeftHalfMadeAndFoldersItEmpties(self):
    self.render(previewWidth=96)
    left = [os.path.join(self.project, *parts) for parts in (("cache", "pieces", "seen-96-burned-draft",
      f"{'0' * 32}.partial.{'a' * 40}.mp4"), ("renders", "main", f"{'1' * 32}.partial.cut.mp4"),
      ("review", f"{'2' * 32}.partial.frame.png"), ("cache", "pieces", "seen-640-plain-draft", "stray.mp4"),
      # A piece as an older layout of the cache kept it, beside the folders.
      ("cache", "pieces", f"{'b' * 40}.mp4"))]
    for path in left:
      os.makedirs(os.path.dirname(path), exist_ok=True)
      with open(path, "wb") as partial:
        partial.write(b"half a file")
    pruned = cutReview.pruneCache(self.fresh())
    self.assertEqual(([os.path.exists(path) for path in left], pruned["halfMadeFilesRemoved"], pruned["removedFiles"],
      pruned["removedBytes"], pruned["keptFiles"], sorted(os.listdir(os.path.join(self.project, "cache", "pieces")))),
      ([False] * 5, 3, 2, 22, 11, ["seen-96-burned-draft"]))

  def testPruningIsRefusedWhileAnotherCallMakesPicturesOrRenders(self):
    self.render(previewWidth=96)
    before = self.files()
    with projectFiles.makingDerived(self.project):
      with self.assertRaises(ProjectError) as raised:
        cutReview.pruneCache(self.fresh())
    self.assertEqual((str(raised.exception), self.files()), ("another reelwright call is making pictures or renders "
      f"of {self.project}; prune the cache when it has finished", before))

  def testARenderDoesNotWaitForAnotherAndRemovesNothingItIsMaking(self):
    partial = os.path.join(self.project, "cache", "pieces", f"{'0' * 32}.partial.{'a' * 40}.mp4")
    os.makedirs(os.path.dirname(partial))
    with open(partial, "wb") as file:
      file.write(b"half a file")
    with projectFiles.makingDerived(self.project):
      # The file was there before anybody held the lock, so the first holder removed it; one made now stays.
      self.assertFalse(os.path.exists(partial))
      with open(partial, "wb") as file:
        file.write(b"half a file")
      self.assertEqual(self.render(0, 10, previewWidth=96)["frames"], 10)
      self.assertTrue(os.path.exists(partial))
    self.render(0, 10, previewWidth=96)
    self.assertFalse(os.path.exists(partial))


class SoundTests(unittest.TestCase):
  """The song is clicks every half second from 0.5 s, set as the project's song without a beat map; the cut is 109
  frames at 30 a second."""

  @classmethod
  def setUpClass(cls):
    cls.holder, cls.context = loggedProject(roots, **sources)
    cls.project = cls.holder.name
    song = makeClickTrack(os.path.join(cls.project, "song.wav"), 48000, 20, [0.5 + 0.5 * beat for beat in range(39)], set())
    songMap.setSong(tools, roots, cls.project, song, False)
    build(cls.project)

  @classmethod
  def tearDownClass(cls):
    cls.holder.cleanup()

  def clicksIn(self, songStart):
    changeTimeline(self.project, "main", lambda cut: edits.setSongStart(cut, songStart))
    result = cutReview.renderCut(ProjectContext(tools, roots, self.project), "main", None, None, 96)
    sound = soundOf(result["file"])
    loud = [index for index, sample in enumerate(sound) if abs(sample) > 6000]
    starts = [index for position, index in enumerate(loud) if position == 0 or index - loud[position - 1] > 4800]
    return len(sound), starts, result["hasSound"]

  def assertClicksAt(self, found, seconds):
    self.assertEqual(len(found), len(seconds))
    for start, second in zip(found, seconds):
      self.assertLessEqual(abs(start - second * 48000), 48, (start, second))

  def testTheSongPlaysFromItsStartUnderTheCutForTheCutsLengthThoughItsBeatsAreNotMapped(self):
    self.assertIsNone(songMap.loadSong(self.project).beatMap)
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
    songMap.setSong(tools, roots, self.project, self.song, False)
    build(self.project)

  def tearDown(self):
    self.holder.cleanup()

  def render(self, previewWidth=96, usedTools=tools):
    return cutReview.renderCut(ProjectContext(usedTools, roots, self.project), "main", None, None, previewWidth)

  def sounds(self):
    return {name: len(files) for name, files in cached(self.project, "sound").items()}

  def testTheSoundIsEncodedOnceForACutOfOneLengthOnOnePlaceOfTheSong(self):
    self.render()
    self.assertEqual(self.sounds(), {"seen": 1})
    # A slip changes a shot and nothing of the sound; a trim of the last shot changes the cut's length, and
    # another start of the song the samples.
    changeTimeline(self.project, "main", lambda cut: edits.slipShot(cut, 1, None, Fraction(-1, 10)))
    self.assertEqual((self.render()["piecesRendered"], self.sounds()), (2, {"seen": 1}))
    changeTimeline(self.project, "main", lambda cut: edits.trimShot(cut, 8, "end", -1, "trim", "track"))
    self.assertEqual((self.render()["frames"], self.sounds()), (108, {"seen": 2}))
    changeTimeline(self.project, "main", lambda cut: edits.setSongStart(cut, 4))
    self.assertEqual((self.render()["piecesRendered"], self.sounds()), (0, {"seen": 3}))
    # Only the sound of the cut as it stands is what a render is joined from: the two other sounds go, and the
    # three pieces the slip and the trim left behind.
    pruned = cutReview.pruneCache(ProjectContext(tools, roots, self.project))
    self.assertEqual((self.sounds(), pruned["removedFiles"], self.render()["piecesRendered"], self.sounds()),
      ({"seen": 1}, 5, 0, {"seen": 1}))

  def testTheFinalRenderReadsTheSongWholeAndKeepsItsOwnSound(self):
    self.render()
    self.assertEqual((self.render(None)["hasSound"], self.sounds()), (True, {"seen": 1, "whole": 1}))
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
      "song's file back, or make this file the song with setSong and replace")

  def testASongWhoseFileIsMissingStopsTheRenderBeforeAnyPieceIsMade(self):
    os.remove(self.song)
    for previewWidth in (96, None):
      runs = []
      with self.assertRaises(ProjectError) as raised:
        self.render(previewWidth, watchedTools(runs))
      self.assertEqual((str(raised.exception), runs, cached(self.project), halfMade(self.project)),
        (f"{self.song}, logged as the song, is not there", [], {}, []))

  def testASoundOfTheCacheCutShortIsEncodedAgain(self):
    first = soundOf(self.render()["file"])
    kept = os.path.join(self.project, "cache", "sound", "seen", cached(self.project, "sound")["seen"][0])
    with open(kept, "r+b") as sound:
      sound.truncate(os.path.getsize(kept) // 2)
    again = self.render()
    self.assertEqual((soundOf(again["file"]), self.sounds(), again["cacheFilesThatFailedTheirProof"],
      self.render()["cacheFilesThatFailedTheirProof"]), (first, {"seen": 1}, 1, 0))


class SoundPlacementTests(unittest.TestCase):
  """The song is 12 s at 44.1 kHz: clicks every half second over quiet noise that repeats nowhere, so where a
  stretch of it lies can be found to the sample. The cut runs at 24 a second, 1837.5 samples a frame."""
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
    songMap.setSong(tools, roots, cls.project, writeWave(os.path.join(cls.project, "song.wav"), cls.rate,
      cls.song.tolist()), False)
    build(cls.project, [("V1", 0, 40, "plain", "0", "1"), ("V1", 40, 50, "late", "0", "1")], frameRate="24")

  @classmethod
  def tearDownClass(cls):
    cls.holder.cleanup()

  def soundOfCut(self, songStart, first=None, end=None):
    changeTimeline(self.project, "main", lambda cut: edits.setSongStart(cut, songStart))
    result = cutReview.renderCut(ProjectContext(tools, roots, self.project), "main", first, end, 96)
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

  def boxes(self, preview, frame, size):
    """(left, top, right, bottom) of each of the burn-in's black boxes on a frame of a preview of the standard cut,
    whose pictures are nowhere as dark: the runs of rows that hold dark pixels, and the columns those reach."""
    pixels = runFFmpeg(["-i", preview, "-vf", f"select='eq(n,{frame})'", "-frames:v", "1", "-f", "rawvideo",
      "-pix_fmt", "gray", "-"])
    dark = [[column for column in range(size[0]) if pixels[row * size[0] + column] < 12] for row in range(size[1])]
    found = []
    for row, columns in enumerate(dark):
      if columns and (row == 0 or not dark[row - 1]):
        found.append([min(columns), row, max(columns), row])
      elif columns:
        found[-1] = [min(found[-1][0], min(columns)), found[-1][1], max(found[-1][2], max(columns)), row]
    return [tuple(box) for box in found]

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

  def testTheBurnInIsDrawnInTheSizesAndPlacesStatedHere(self):
    # Stated here and not taken from the renderer: a sixth and a fourteenth of the frame's height, never under 16
    # and 10; the shot number 8 from the left and top, the clock 8 under the number's line; a black border of 4.
    self.assertEqual([cutRender.burnInSizes(size) for size in ((768, 432), (640, 360), (192, 108), (96, 54), (1920, 1080))],
      [(72, 30), (60, 25), (18, 10), (16, 10), (180, 77)])
    self.assertEqual(cutRender.burnInLine(tools, "f3 0:00.100", 88, 30), "drawtext=fontfile='"
      + tools.labelFont.replace(chr(92), "/").replace(":", chr(92) + ":") + "':fontcolor=white:box=1:boxcolor=black:"
      "boxborderw=4:text='f3 0" + chr(92) + ":00.100':x=8:y=88:fontsize=30")
    self.assertEqual((cutRender.clockText(loadTimeline(self.project, "main"), 3610), cutRender.burnInExtent((768, 432),
      "47", "f108 0:03.600")), ("f3610 2:00.333", (227, 115)))
    build(self.project, name="big", size=self.big)
    preview = self.render(previewWidth=self.big[0], name="big")
    # Frame 50 carries "3" in a 72 pixel font and "f50 0:01.666" in a 30 pixel one, each on its black box.
    self.assertEqual(self.boxes(preview["file"], 50, self.big), [(4, 4, 51, 59), (4, 84, 209, 113)])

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
    self.assertEqual((probe.width, probe.height, probe.frameCount, preview["file"], preview["width"],
      preview["height"]), (96, 54, 30, os.path.join(self.project, "renders", "main", "preview.0-29.mp4"), 96, 54))

  def testAPreviewWidthThatIsOddOrWiderThanTheTimelineIsRefused(self):
    for width in (95, 400, 32):
      with self.assertRaises(ProjectError) as raised:
        self.render(previewWidth=width)
      self.assertEqual(str(raised.exception), f"a render's width is even, from 64 to the timeline's 192, got {width}")

  def testManyLayersAreBurnedInAsTheLowestShotAndHowManyLieOnItWhereTheirNumbersAreWiderThanTheFrame(self):
    # At 96 by 54 a character of the shot line is 16 * 1126 / 2048 = 8.8 pixels: nine of them reach 8 + 80 + 4 = 92.
    self.assertEqual([cutRender.burnedShots((96, 54), names) for names in (["22", "303", "331"], ["22", "303"],
      ["1", "2", "3", "4", "5"], ["22>23", "303", "331"], ["1234567890"], [])],
      ["22 (+2)", "22+303", "1+2+3+4+5", "22>23 (+2)", "1234567890", "-"])
    name = "stacked"
    createTimeline(self.project, name, Fraction(30), frameWidth, frameHeight, 0)
    for number in range(12):
      changeTimeline(self.project, name, lambda cut: edits.addTrack(cut, f"V{number}"))
      changeTimeline(self.project, name, lambda cut: edits.placeShot(cut, f"V{number}", 0, 3,
        edits.newTake("a", "plain", Fraction(0), False), Fraction(1), "place", "track"))
      changeTimeline(self.project, name, lambda cut: edits.setKeyframe(cut, number + 1, None, "opacity", 0,
        Fraction(1, 2), "linear", None))
    self.assertEqual((self.render(previewWidth=96, name=name)["frames"]), 3)

  def testAPreviewTooSmallToCarryItsBurnInIsRefusedWithTheSmallestWidthThatCarriesIt(self):
    # At 64 by 36 the fonts are at their smallest, 16 and 10: "f108 0:03.600" is 13 characters of 5.5 pixels.
    for width in (64, 82):
      with self.assertRaises(ProjectError) as raised:
        self.render(previewWidth=width)
      height = {64: 36, 82: 46}[width]
      self.assertEqual(str(raised.exception), f"a preview {width} wide is too small for what is burned into it: the "
        f"shot number \"1\" and the line \"f108 0:03.600\" reach 84 pixels across and 44 down a frame of {width} by "
        f"{height}; the smallest width that carries them is 84")
    self.assertEqual(os.path.exists(os.path.join(self.project, "renders")), False)
    # At 84 by 48 the clock's box ends on the frame's last column, and both boxes lie whole inside the frame.
    preview = self.render(previewWidth=84)
    self.assertEqual(((preview["width"], preview["height"]), self.boxes(preview["file"], 108, (84, 48))),
      ((84, 48), [(4, 4, 20, 21), (4, 28, 83, 42)]))
    # A stretch whose last frame has a shorter number needs less across, and the two lines still need 44 down:
    # 76 by 42 is too low, 78 by 44 carries them.
    with self.assertRaises(ProjectError) as raised:
      self.render(0, 10, previewWidth=76)
    self.assertEqual(str(raised.exception), "a preview 76 wide is too small for what is burned into it: the shot "
      "number \"1\" and the line \"f9 0:00.300\" reach 73 pixels across and 44 down a frame of 76 by 42; the smallest "
      "width that carries them is 78")
    self.assertEqual(self.render(0, 10, previewWidth=78)["width"], 78)


if __name__ == "__main__":
  unittest.main()
