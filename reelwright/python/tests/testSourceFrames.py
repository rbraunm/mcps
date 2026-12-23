import dataclasses
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from syntheticMedia import (frameHeight, frameWidth, h264, identityIn, identityOfPicture, identityThroughFFmpeg,
  makeVideo, pixelAt, projectWith, readPicture, roots, runFFmpeg, standardSources, tools, watchedTools)
from videoEdit import mediaCache, sourceFrames, sourceLibrary
from videoEdit.mediaTools import MediaError, decoderComplaints
from videoEdit.projectFiles import ProjectError, reviewFolder

clips = {"plain": ("plain.mp4", 1, 90), "ntsc": ("ntsc.mp4", 2, 90), "late": ("late.mkv", 3, 90),
  "jitter": ("jitter.mp4", 4, 60), "wide": ("wide.mp4", 6, 30), "still": ("still.png", 7, 1),
  "turned": ("turned.mp4", 1, 90), "tone": ("tone.wav", None, None), "trimmed": ("trimmed.mp4", 1, 45),
  "openStream": ("openGroups.ts", 13, 150), "openFile": ("openGroups.mp4", 14, 150), "midGroup": ("midGroup.ts", 12, 30)}
# A keyframe on every fifteenth frame and nowhere else.
shortGroups = [*h264, "-g", "15", "-keyint_min", "15", "-sc_threshold", "0"]
containers = {"mp4": shortGroups, "mov": shortGroups, "mkv": shortGroups,
  "webm": ["-c:v", "libvpx", "-b:v", "300k", "-g", "15", "-keyint_min", "15"], "flv": shortGroups, "ts": shortGroups,
  "m2ts": shortGroups, "avi": [*shortGroups, "-bf", "0"]}
lineHeight = sourceFrames.labelLineHeight


def setUpModule():
  global holder
  holder = projectWith(*(fileName for fileName, _, _ in clips.values()))
  for name, (fileName, _, _) in clips.items():
    sourceLibrary.logSource(tools, roots, holder.name, os.path.join(holder.name, "media", fileName), name, False)


def tearDownModule():
  holder.cleanup()


def optional(time):
  return None if time is None else Fraction(time)


class FrameTestCase(unittest.TestCase):
  def setUp(self):
    self.project = holder.name

  def grab(self, name, time=None, frame=None, width=None):
    return sourceFrames.grabSourceFrame(tools, roots, self.project, name, optional(time), frame, width)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def framesShown(self, result, clipNumbers):
    """The frame number each tile of a sheet shows, each read from its own cell and checked to be of its clip."""
    picture = readPicture(result["file"])
    shown = []
    for tile, clipNumber in zip(result["tiles"], clipNumbers):
      labelLines = 2 if len(set(clipNumbers)) > 1 else 1
      clip, frame = identityIn(picture, tile["column"] * result["tileWidth"], tile["row"] * result["tileHeight"],
        result["tileWidth"], result["tileHeight"] - labelLines * lineHeight)
      self.assertEqual(clip, clipNumber)
      shown.append(frame)
    return shown


class GrabByFrameTests(FrameTestCase):
  def framesGrabbed(self, name, frames):
    """What each grabbed picture shows; the grabs after the first run side by side, each its own ffmpeg."""
    frames = list(frames)
    first = identityOfPicture(self.grab(name, frame=frames[0])["file"])
    with ThreadPoolExecutor(max_workers=8) as pool:
      return [first, *pool.map(lambda frame: identityOfPicture(self.grab(name, frame=frame)["file"]), frames[1:])]

  def testEveryFrameOfAClipWithReorderedFramesIsTheFrameAskedFor(self):
    self.assertEqual(self.framesGrabbed("plain", range(90)), [(1, frame) for frame in range(90)])

  def testEveryFrameOfAVariableRateClipIsTheFrameAskedFor(self):
    self.assertEqual(self.framesGrabbed("jitter", range(60)), [(4, frame) for frame in range(60)])

  def testFramesOfAnNTSCRateClipAreTheFramesAskedFor(self):
    frames = [0, 1, 29, 30, 31, 59, 60, 88, 89]
    self.assertEqual(self.framesGrabbed("ntsc", frames), [(2, frame) for frame in frames])

  def testFramesOfAClipThatStartsLateInItsContainerAreTheFramesAskedFor(self):
    frames = [0, 1, 2, 23, 24, 47, 48, 49, 88, 89]
    self.assertEqual(self.framesGrabbed("late", frames), [(3, frame) for frame in frames])

  def testEveryFrameOfAClipTrimmedByStreamCopyCountsFromTheFirstFrameItShows(self):
    self.assertEqual(self.framesGrabbed("trimmed", range(45)), [(1, 45 + frame) for frame in range(45)])
    first = self.grab("trimmed", time="0")
    self.assertEqual((first["frame"], first["time"], identityOfPicture(first["file"])), (0, "0", (1, 45)))

  def testEveryFrameOfAClipInEachContainerIsTheFrameAskedFor(self):
    # 90 frames with a keyframe every 15: the frames from 45 on are reached by a seek, to three different places.
    with projectWith() as project:
      for extension, encoding in containers.items():
        with self.subTest(extension):
          clip = makeVideo(os.path.join(project, "media", f"clip.{extension}"), 9, 90, "30", encoding)
          entry = sourceLibrary.logSource(tools, roots, project, clip, extension, False)
          frameTimes = sourceLibrary.verifiedSource(tools, roots, project, extension)[2]
          self.assertEqual((entry.measured.video.frameCount, entry.measured.video.duration,
            [frameTimes.seekPoint(frame) is None for frame in (0, 44, 45, 89)],
            len({frameTimes.seekPoint(frame) for frame in range(45, 90)})), (90, 3, [True, True, False, False], 3))
          with ThreadPoolExecutor(max_workers=12) as pool:
            shown = list(pool.map(lambda frame: identityThroughFFmpeg(sourceFrames.grabSourceFrame(tools, roots,
              project, extension, None, frame, None)["file"]), range(90)))
          self.assertEqual(shown, [(9, frame) for frame in range(90)])

  def testFramesReachedByASeekOntoAnOpenKeyframeAreTheFramesAskedForThoughTheDecoderComplains(self):
    # Every thirtieth frame is a keyframe that leaves its group open. A seek that lands on one makes the decoder
    # complain about the pictures stored after it and shown before it, which nobody asked for; each frame that
    # was asked for is proven by the checksum it was logged with.
    for name, clipNumber in (("openStream", 13), ("openFile", 14)):
      reports = []
      watched = watchedTools([], reports=reports)
      frames = list(range(26, 150, 3))
      with ThreadPoolExecutor(max_workers=8) as pool:
        shown = list(pool.map(lambda frame: identityThroughFFmpeg(sourceFrames.grabSourceFrame(watched, roots,
          self.project, name, None, frame, None)["file"]), frames))
      self.assertEqual(shown, [(clipNumber, frame) for frame in frames], name)
      self.assertGreater(sum(decoderComplaints(report) != "" for report in reports), 0, name)

  def testAStreamThatStartsBetweenKeyframesShowsItsFramesFromItsFirstKeyframe(self):
    # midGroup.ts is whole.ts without its first ten packets; its first keyframe is frame 30 of that stream.
    self.assertEqual(self.framesGrabbed("midGroup", [0, 1, 14, 28, 29]), [(12, 30 + frame) for frame in (0, 1, 14, 28, 29)])

  def testTheResultNamesThePictureItsFrameAndItsExactTime(self):
    result = self.grab("ntsc", frame=31)
    self.assertEqual(result, {"file": os.path.join(self.project, "review", "sources", "ntsc", "frame000031.png"),
      "frame": 31, "time": "31031/30000", "width": 192, "height": 108, "overCheckerboard": []})

  def testAFrameOutsideTheClipIsRefused(self):
    for frame in (-1, 90):
      self.assertEqual(self.refusal(lambda: self.grab("plain", frame=frame)),
        f"frame {frame} is outside plain, which has frames 0 to 89")


class GrabByTimeTests(FrameTestCase):
  def frameShownAt(self, name, time):
    result = self.grab(name, time=time)
    return result["frame"], identityOfPicture(result["file"])[1], result["time"]

  def testAFrameIsOnScreenFromItsTimeUntilTheNextFramesTime(self):
    self.assertEqual([self.frameShownAt("plain", time) for time in ("0", "0.0333", "1/30", "0.0666", "2.999")],
      [(0, 0, "0"), (0, 0, "0"), (1, 1, "1/30"), (1, 1, "1/30"), (89, 89, "89/30")])

  def testAnNTSCFrameStartsAtItsExactFraction(self):
    self.assertEqual([self.frameShownAt("ntsc", time) for time in ("1001/30000", "0.0333", "3.002")],
      [(1, 1, "1001/30000"), (0, 0, "0"), (89, 89, "89089/30000")])

  def testTimeCountsFromTheFirstFrameWhateverTheContainersStartAndRounding(self):
    self.assertEqual([self.frameShownAt("late", time) for time in ("0", "1/24", "1")],
      [(0, 0, "0"), (1, 1, "1/24"), (24, 24, "1")])

  def testAHeldFrameOfAVariableRateClipStaysOnScreenUntilTheNextOne(self):
    self.assertEqual([self.frameShownAt("jitter", time) for time in ("0.3", "0.34", "11/30", "0.4")],
      [(9, 9, "0.3"), (9, 9, "0.3"), (10, 10, "11/30"), (11, 11, "0.4")])

  def testATimeOutsideTheClipIsRefused(self):
    for time in ("3", "-0.01"):
      self.assertEqual(self.refusal(lambda: self.grab("plain", time=time)),
        f"the time {time} is outside plain, which runs from 0 to 3")

  def testTimeAndFrameTogetherOrNeitherAreRefused(self):
    self.assertEqual(self.refusal(lambda: self.grab("plain", time="1", frame=30)), "give exactly one of time and frame")
    self.assertEqual(self.refusal(lambda: self.grab("plain")), "give exactly one of time and frame")


class PictureShapeTests(FrameTestCase):
  def testAWidthScalesThePictureAndKeepsItsShape(self):
    result = self.grab("plain", frame=42, width=96)
    picture = readPicture(result["file"])
    self.assertEqual((os.path.basename(result["file"]), result["width"], result["height"], picture[0], picture[1]),
      ("frame000042w96.png", 96, 54, 96, 54))
    self.assertEqual(identityIn(picture, 0, 0, 96, 54), (1, 42))

  def testNonSquarePixelsAreShownAtTheirDisplayShape(self):
    result = self.grab("wide", frame=12)
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1], identityIn(picture, 0, 0, 192, 108)), (192, 108, (6, 12)))

  def testARotatedClipIsShownTurnedWithItsLeftEdgeAtTheBottom(self):
    result = self.grab("turned", frame=5)
    picture = readPicture(result["file"])
    self.assertEqual((result["width"], result["height"], picture[0], picture[1]), (108, 192, 108, 192))
    self.assertEqual(identityIn(picture, 0, 0, 108, 192, vertical=True, reverse=True), (1, 5))

  def testAStillIsItsOneFrame(self):
    self.assertEqual(identityOfPicture(self.grab("still", time="0")["file"]), (7, 0))

  def testAWidthOutOfRangeIsRefused(self):
    self.assertEqual(self.refusal(lambda: self.grab("plain", frame=0, width=8)),
      "a picture's width is 16 to 8192 pixels, got 8")

  def testAnAudioSourceHasNoFrames(self):
    self.assertEqual(self.refusal(lambda: self.grab("tone", frame=0)), "tone is an audio source; it has no frames")


class FrameProofTests(FrameTestCase):
  def testAFrameOtherThanTheOneAskedForStopsThePicture(self):
    clip = sourceFrames.clipOf(tools, roots, self.project, "plain")
    asked = sourceFrames.Tile(clip, 12, (192, 108), ())
    picture = os.path.join(reviewFolder(self.project), "proof.png")
    sourceFrames.writePicture(tools, [asked], [(0, 0)], picture)
    _, report = tools.runFFmpeg(["-copyts", "-i", clip.path, "-vf",
      f"select='eq(pts,{clip.frameTimes.timestamps[13]})',showinfo", "-frames:v", "1", "-f", "null", "-"])
    with self.assertRaises(MediaError) as raised:
      sourceFrames.checkShownFrames(report, [asked])
    self.assertEqual(str(raised.exception), "ffmpeg returned the frame of plain at 13/30 where frame 12 at 0.4 was "
      "asked for")

  def testAPictureFromAFileFFmpegReportsErrorsInIsRefusedAndNotWritten(self):
    intact = sourceFrames.clipOf(tools, roots, self.project, "plain")
    damaged = dataclasses.replace(intact, path=os.path.join(standardSources(), "damaged.mp4"))
    folder = os.path.join(self.project, "review", "damaged")
    os.makedirs(folder)
    with self.assertRaises(MediaError) as raised:
      sourceFrames.writePicture(tools, [sourceFrames.Tile(damaged, 59, (192, 108), ())], [(0, 0)],
        os.path.join(folder, "frame.png"))
    self.assertRegex(str(raised.exception), r"\Affmpeg\.exe reported [0-9]+ errors, so what it read cannot be trusted")
    self.assertEqual(os.listdir(folder), [])

  def testAPictureWhoseProofFailsIsNotLeftUnderItsName(self):
    clip = sourceFrames.clipOf(tools, roots, self.project, "plain")
    other = dataclasses.replace(clip, frameTimes=sourceFrames.clipOf(tools, roots, self.project, "late").frameTimes)
    folder = os.path.join(self.project, "review", "unproven")
    os.makedirs(folder)
    with self.assertRaises(MediaError) as raised:
      sourceFrames.writePicture(tools, [sourceFrames.Tile(other, 1, (192, 108), ())], [(0, 0)], os.path.join(folder, "frame.png"))
    self.assertEqual((str(raised.exception), os.listdir(folder)), ("ffmpeg returned 0 frames where 1 were asked for", []))

  def testAFrameThatDecodesToOtherPixelsThanItWasLoggedWithStopsThePicture(self):
    # The file is swapped for one with the same frames at the same times and other pictures, and this machine is
    # told it has read it: only the frames' own checksums can tell now.
    with projectWith("plain.mp4") as project:
      clip = os.path.join(project, "media", "plain.mp4")
      logged = sourceLibrary.logSource(tools, roots, project, clip, "plain", False).measured.identity
      was = sourceLibrary.verifiedSource(tools, roots, project, "plain")[2].checksums[12]
      makeVideo(clip, 9, 90, "30", [*h264, "-c:a", "aac"], audioSeconds=3)
      tools.cache.remember(clip, mediaCache.stampOf(clip), logged.sha256)
      _, report = tools.runFFmpeg(["-i", clip, "-map", "0:v", "-vf", "select='eq(n,12)',showinfo", "-f", "null", "-"])
      now = [checksum for _, _, _, checksum in sourceFrames.shownFrames(report)]
      with self.assertRaises(MediaError) as raised:
        sourceFrames.grabSourceFrame(tools, roots, project, "plain", None, 12, None)
      self.assertEqual((len(now), now[0] != was, str(raised.exception), os.listdir(os.path.join(project, "review",
        "sources", "plain"))), (1, True, "frame 12 of plain decodes to another picture than when the clip was logged "
        f"(its pixels' checksum is {now[0]:08X}, and {was:08X} was measured then), so it is not shown", []))

  def testOneFrameStandsInEveryTileThatAsksForIt(self):
    clip = sourceFrames.clipOf(tools, roots, self.project, "plain")
    tiles = [sourceFrames.labelledTile(clip, frame, 192, False) for frame in (40, 41, 40, 7, 41, 40)]
    picture = os.path.join(reviewFolder(self.project), "repeated.png")
    sourceFrames.writePicture(tools, tiles, sourceFrames.inRows(6, 3), picture)
    image = readPicture(picture)
    self.assertEqual([identityIn(image, column * 192, row * (108 + lineHeight), 192, 108)
      for column, row in sourceFrames.inRows(6, 3)], [(1, frame) for frame in (40, 41, 40, 7, 41, 40)])

  def testFewerFramesThanAskedForStopsThePicture(self):
    clip = sourceFrames.clipOf(tools, roots, self.project, "plain")
    with self.assertRaises(MediaError) as raised:
      sourceFrames.checkShownFrames("", [sourceFrames.Tile(clip, 12, (192, 108), ())])
    self.assertEqual(str(raised.exception), "ffmpeg returned 0 frames where 1 were asked for")


class ContactSheetTests(FrameTestCase):
  tileHeight = frameHeight + lineHeight

  def sheet(self, name, columns, rows, start=None, end=None, tileWidth=frameWidth):
    return sourceFrames.sourceContactSheet(tools, roots, self.project, name, columns, rows, optional(start),
      optional(end), tileWidth)

  def testTilesAreTheMiddleFramesOfEqualPartsOfTheClipInReadingOrder(self):
    result = self.sheet("plain", 4, 3)
    frames = [3, 11, 18, 26, 33, 41, 48, 56, 63, 71, 78, 86]
    self.assertEqual(result["tiles"], [{"row": tile // 4, "column": tile % 4, "source": "plain", "frame": frame,
      "time": time} for tile, (frame, time) in enumerate(zip(frames, ["0.1", "11/30", "0.6", "13/15", "1.1", "41/30",
      "1.6", "28/15", "2.1", "71/30", "2.6", "43/15"]))])
    self.assertEqual(self.framesShown(result, [1] * 12), frames)
    picture = readPicture(result["file"])
    self.assertEqual((result["file"], result["width"], result["height"], picture[0], picture[1]),
      (os.path.join(self.project, "review", "sources", "plain", "sheet000000-000089-4x3w192.png"), 768,
      3 * self.tileHeight, 768, 3 * self.tileHeight))

  def testASheetOpensTheClipOnce(self):
    runs = []
    result = sourceFrames.sourceContactSheet(watchedTools(runs), roots, self.project, "plain", 4, 3, None, None,
      frameWidth)
    self.assertEqual(([(program, arguments.count("-i")) for program, arguments in runs], len(result["tiles"])),
      ([("ffmpeg.exe", 1)], 12))

  def testARangeLimitsTheSheetToFramesOnScreenBeforeItsEnd(self):
    result = self.sheet("plain", 4, 3, start="1", end="2")
    self.assertEqual(os.path.basename(result["file"]), "sheet000030-000059-4x3w192.png")
    self.assertEqual(self.framesShown(result, [1] * 12), [31, 33, 36, 38, 41, 43, 46, 48, 51, 53, 56, 58])

  def testARangeEndingInsideAFrameIncludesThatFrame(self):
    result = self.sheet("plain", 2, 2, start="0.05", end="0.11")
    self.assertEqual([tile["frame"] for tile in result["tiles"]], [1, 2, 3])
    self.assertEqual(self.framesShown(result, [1] * 3), [1, 2, 3])

  def testFewerFramesThanTilesShowsEveryFrameAndLeavesTheRestBlack(self):
    result = self.sheet("wide", 3, 2, end="0.2")
    self.assertEqual(self.framesShown(result, [6] * 5), [0, 1, 2, 3, 4])
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1]), (576, 2 * self.tileHeight))
    self.assertEqual(pixelAt(picture, 2 * frameWidth + frameWidth // 2, self.tileHeight + frameHeight // 2), (0, 0, 0))

  def testASheetOfAStillIsItsOneTile(self):
    result = self.sheet("still", 2, 2)
    picture = readPicture(result["file"])
    self.assertEqual((result["tiles"], picture[0], picture[1]),
      ([{"row": 0, "column": 0, "source": "still", "frame": 0, "time": "0"}], frameWidth, self.tileHeight))
    self.assertEqual(identityIn(picture, 0, 0, frameWidth, frameHeight), (7, 0))

  def testTilesOfAVariableRateClipAndOfALateStartingClipAreTheFramesNamed(self):
    jitter = self.sheet("jitter", 3, 1, tileWidth=96)
    self.assertEqual((jitter["tileWidth"], jitter["tileHeight"], jitter["width"], jitter["height"]),
      (96, 54 + lineHeight, 288, 54 + lineHeight))
    self.assertEqual(self.framesShown(jitter, [4] * 3), [10, 30, 50])
    self.assertEqual(self.framesShown(self.sheet("late", 3, 2), [3] * 6), [7, 22, 37, 52, 67, 82])

  def testEachTileIsLabelledWithItsFrameNumberAndTimeInSeconds(self):
    result = self.sheet("plain", 4, 3)
    picture = readPicture(result["file"])
    self.assertEqual([sourceFrames.frameLabel(tile["frame"], Fraction(tile["time"])) for tile in result["tiles"][:4]],
      ["f3 0.100s", "f11 0.366s", "f18 0.600s", "f26 0.866s"])
    for tile, text in ((0, "f3 0.100s"), (3, "f26 0.866s"), (11, "f86 2.866s")):
      expected = runFFmpeg(["-f", "lavfi", "-i", f"color=black:s={frameWidth}x{self.tileHeight}", "-vf",
        "format=rgb24," + sourceFrames.labelFilters(tools, (frameWidth, frameHeight), (text,))[0] + f",crop={frameWidth}:"
        f"{lineHeight}:0:{frameHeight}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
      left, top = (tile % 4) * frameWidth, (tile // 4) * self.tileHeight + frameHeight
      drawn = b"".join(picture[2][((top + row) * picture[0] + left) * 3:((top + row) * picture[0] + left + frameWidth) * 3]
        for row in range(lineHeight))
      self.assertEqual(drawn, expected, text)
    self.assertNotEqual(expected, bytes(len(expected)))

  def testASheetOfAHundredTilesIsOnePictureWithEveryTileTheFrameItNames(self):
    # A hundred tiles: a filter graph longer than Windows allows a command line, and a hundred frames to pick, more
    # than ffmpeg takes as one sum written in a row.
    with projectWith() as project:
      clip = makeVideo(os.path.join(project, "media", "hundred.mp4"), 13, 100, "25", h264)
      sourceLibrary.logSource(tools, roots, project, clip, "hundred", False)
      result = sourceFrames.sourceContactSheet(tools, roots, project, "hundred", 10, 10, None, None, 96)
      pixels = runFFmpeg(["-i", result["file"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
      self.assertEqual((result["width"], result["height"], len(pixels)), (960, 10 * (54 + lineHeight),
        960 * 10 * (54 + lineHeight) * 3))
      self.assertEqual([identityIn((960, result["height"], pixels), tile["column"] * 96, tile["row"] * (54 + lineHeight),
        96, 54) for tile in result["tiles"]], [(13, frame) for frame in range(100)])

  def testARangeOutsideTheClipIsRefused(self):
    for start, end in (("2", "1"), ("0", "3.01"), ("1", "1")):
      self.assertEqual(self.refusal(lambda: self.sheet("plain", 2, 2, start=start, end=end)),
        f"the range {start} to {end} is not inside plain, which runs from 0 to 3")

  def testASheetWithNoTilesOrTooManyIsRefused(self):
    self.assertEqual(self.refusal(lambda: self.sheet("plain", 0, 4)),
      "a contact sheet has at least one column and one row, got 0 by 4")
    self.assertEqual(self.refusal(lambda: self.sheet("plain", 11, 10)),
      "a picture has 1 to 100 tiles, got 11 columns by 10 rows")


class FrameStripTests(FrameTestCase):
  def strip(self, name, time=None, frame=None, before=4, after=4, tileWidth=96):
    return sourceFrames.sourceFrameStrip(tools, roots, self.project, name, optional(time), frame, before, after,
      tileWidth)

  def testAStripIsTheFrameWithItsNeighboursInOneRow(self):
    result = self.strip("plain", frame=30, before=3, after=2)
    self.assertEqual([(tile["row"], tile["column"], tile["frame"]) for tile in result["tiles"]],
      [(0, column, 27 + column) for column in range(6)])
    self.assertEqual(self.framesShown(result, [1] * 6), [27, 28, 29, 30, 31, 32])
    picture = readPicture(result["file"])
    self.assertEqual((os.path.basename(result["file"]), picture[0], picture[1]),
      ("strip000027-000032w96.png", 6 * 96, 54 + lineHeight))

  def testAStripCanBeCentredByTime(self):
    result = self.strip("jitter", time="0.34", before=1, after=1)
    self.assertEqual(self.framesShown(result, [4] * 3), [8, 9, 10])
    self.assertEqual([tile["time"] for tile in result["tiles"]], ["4/15", "0.3", "11/30"])

  def testAStripAtTheStartOrEndOfAClipShowsTheFramesThereAre(self):
    self.assertEqual(self.framesShown(self.strip("plain", frame=1, before=4, after=1), [1] * 3), [0, 1, 2])
    self.assertEqual(self.framesShown(self.strip("plain", frame=89, before=2, after=4), [1] * 3), [87, 88, 89])

  def testAStripWithoutNeighboursIsTheOneFrame(self):
    self.assertEqual(self.framesShown(self.strip("ntsc", frame=45, before=0, after=0), [2]), [45])

  def testACentreOutsideTheClipOrANegativeCountIsRefused(self):
    self.assertEqual(self.refusal(lambda: self.strip("plain", frame=90)),
      "frame 90 is outside plain, which has frames 0 to 89")
    self.assertEqual(self.refusal(lambda: self.strip("plain", frame=10, before=-1)),
      "a strip shows 0 or more frames before and after, got -1 and 4")
    self.assertEqual(self.refusal(lambda: self.strip("plain", frame=10, before=60, after=60)),
      "a picture has 1 to 100 tiles, got 60 before and 60 after one frame")


class CompareTests(FrameTestCase):
  def compare(self, names, time=None, frame=None, columns=4, tileWidth=frameWidth):
    return sourceFrames.compareSourceFrames(tools, roots, self.project, names, optional(time), frame, columns,
      tileWidth)

  def testTheSameFrameNumberOfEachClipStandsSideBySideInTheOrderGiven(self):
    result = self.compare(["ntsc", "plain", "late"], frame=40)
    self.assertEqual(result["tiles"], [
      {"row": 0, "column": 0, "source": "ntsc", "frame": 40, "time": "1001/750"},
      {"row": 0, "column": 1, "source": "plain", "frame": 40, "time": "4/3"},
      {"row": 0, "column": 2, "source": "late", "frame": 40, "time": "5/3"}])
    self.assertEqual(self.framesShown(result, [2, 1, 3]), [40, 40, 40])
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1], result["tileHeight"]),
      (3 * frameWidth, frameHeight + 2 * lineHeight, frameHeight + 2 * lineHeight))

  def testTheSameTimeIsEachClipsOwnFrameAtThatTime(self):
    result = self.compare(["plain", "late", "jitter"], time="1")
    self.assertEqual([(tile["source"], tile["frame"], tile["time"]) for tile in result["tiles"]],
      [("plain", 30, "1"), ("late", 24, "1"), ("jitter", 28, "1")])
    self.assertEqual(self.framesShown(result, [1, 3, 4]), [30, 24, 28])

  def testColumnsWrapTheTilesIntoRows(self):
    result = self.compare(["plain", "ntsc", "late"], frame=7, columns=2)
    self.assertEqual([(tile["row"], tile["column"]) for tile in result["tiles"]], [(0, 0), (0, 1), (1, 0)])
    self.assertEqual(self.framesShown(result, [1, 2, 3]), [7, 7, 7])
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1]), (2 * frameWidth, 2 * (frameHeight + 2 * lineHeight)))

  def testClipsOfDifferentShapesShareACellSizeAndKeepTheirOwnShape(self):
    result = self.compare(["turned", "plain"], frame=5, tileWidth=96)
    picture = readPicture(result["file"])
    self.assertEqual((result["tileWidth"], result["tileHeight"], picture[0], picture[1]),
      (96, 171 + 2 * lineHeight, 192, 171 + 2 * lineHeight))
    self.assertEqual(identityIn(picture, 0, 0, 96, 171, vertical=True, reverse=True), (1, 5))
    self.assertEqual(identityIn(picture, 96, 0, 96, 54), (1, 5))
    self.assertEqual(pixelAt(picture, 96 + 48, 54 + 2 * lineHeight + 40), (0, 0, 0))

  def testEachTileIsLabelledWithItsClipsNameAboveItsFrameAndTime(self):
    result = self.compare(["plain", "ntsc"], frame=40)
    picture = readPicture(result["file"])
    cellHeight = frameHeight + 2 * lineHeight
    for column, lines in ((0, ("plain", "f40 1.333s")), (1, ("ntsc", "f40 1.334s"))):
      expected = runFFmpeg(["-f", "lavfi", "-i", f"color=black:s={frameWidth}x{cellHeight}", "-vf",
        "format=rgb24," + ",".join(sourceFrames.labelFilters(tools, (frameWidth, frameHeight), lines))
        + f",crop={frameWidth}:{2 * lineHeight}:0:{frameHeight}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt",
        "rgb24", "-"])
      left = column * frameWidth
      drawn = b"".join(picture[2][((frameHeight + row) * picture[0] + left) * 3:
        ((frameHeight + row) * picture[0] + left + frameWidth) * 3] for row in range(2 * lineHeight))
      self.assertEqual(drawn, expected, lines)

  def testAClipTooShortForTheMomentIsRefusedByName(self):
    self.assertEqual(self.refusal(lambda: self.compare(["plain", "wide"], time="2")),
      "the time 2 is outside wide, which runs from 0 to 1.2")
    self.assertEqual(self.refusal(lambda: self.compare(["plain", "wide"], frame=30)),
      "frame 30 is outside wide, which has frames 0 to 29")

  def testOneClipOrAClipNamedTwiceIsRefused(self):
    for names in (["plain"], ["plain", "ntsc", "plain"]):
      self.assertEqual(self.refusal(lambda: self.compare(names, frame=0)),
        f"a comparison is of two or more different sources, got {names}")


if __name__ == "__main__":
  unittest.main()
