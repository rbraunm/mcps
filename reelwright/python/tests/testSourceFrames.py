import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

from syntheticMedia import (frameHeight, frameWidth, identityIn, identityOfPicture, pixelAt, projectWith, readPicture,
  runFFmpeg, tools)
from videoEdit import sourceFrames, sourceLibrary
from videoEdit.projectFiles import ProjectError

clips = {"plain": ("plain.mp4", 1, 90), "ntsc": ("ntsc.mp4", 2, 90), "late": ("late.mkv", 3, 90),
  "jitter": ("jitter.mp4", 4, 60), "wide": ("wide.mp4", 6, 30), "still": ("still.png", 7, 1),
  "turned": ("turned.mp4", 1, 90), "tone": ("tone.wav", None, None)}


def setUpModule():
  global holder
  holder = projectWith(*(fileName for fileName, _, _ in clips.values()))
  for name, (fileName, _, _) in clips.items():
    sourceLibrary.logSource(tools, holder.name, os.path.join(holder.name, "media", fileName), name, False)


def tearDownModule():
  holder.cleanup()


class FrameTestCase(unittest.TestCase):
  def setUp(self):
    self.project = holder.name

  def grab(self, name, time=None, frame=None, width=None):
    return sourceFrames.grabSourceFrame(tools, self.project, name, None if time is None else Fraction(time), frame, width)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)


class GrabByFrameTests(FrameTestCase):
  def framesShown(self, name, frames):
    """What each grabbed picture shows; the grabs after the first run side by side, each its own ffmpeg."""
    frames = list(frames)
    first = identityOfPicture(self.grab(name, frame=frames[0])["file"])
    with ThreadPoolExecutor(max_workers=8) as pool:
      return [first, *pool.map(lambda frame: identityOfPicture(self.grab(name, frame=frame)["file"]), frames[1:])]

  def testEveryFrameOfAClipWithReorderedFramesIsTheFrameAskedFor(self):
    self.assertEqual(self.framesShown("plain", range(90)), [(1, frame) for frame in range(90)])

  def testEveryFrameOfAVariableRateClipIsTheFrameAskedFor(self):
    self.assertEqual(self.framesShown("jitter", range(60)), [(4, frame) for frame in range(60)])

  def testFramesOfAnNTSCRateClipAreTheFramesAskedFor(self):
    frames = [0, 1, 29, 30, 31, 59, 60, 88, 89]
    self.assertEqual(self.framesShown("ntsc", frames), [(2, frame) for frame in frames])

  def testFramesOfAClipThatStartsLateInItsContainerAreTheFramesAskedFor(self):
    frames = [0, 1, 2, 23, 24, 47, 48, 49, 88, 89]
    self.assertEqual(self.framesShown("late", frames), [(3, frame) for frame in frames])

  def testTheResultNamesThePictureItsFrameAndItsExactTime(self):
    result = self.grab("ntsc", frame=31)
    self.assertEqual(result, {"file": os.path.join(self.project, "review", "sources", "ntsc", "frame000031.png"),
      "frame": 31, "time": "31031/30000", "width": 192, "height": 108})

  def testAFrameOutsideTheClipIsRefused(self):
    for frame in (-1, 90):
      self.assertEqual(self.refusal(lambda: self.grab("plain", frame=frame)),
        f"frame {frame} is outside the clip, which has frames 0 to 89")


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
        f"the time {time} is outside the clip, which runs from 0 to 3")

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


class ContactSheetTests(FrameTestCase):
  tileHeight = frameHeight + sourceFrames.labelBarHeight

  def sheet(self, name, columns, rows, start=None, end=None, tileWidth=frameWidth):
    return sourceFrames.sourceContactSheet(tools, self.project, name, columns, rows,
      None if start is None else Fraction(start), None if end is None else Fraction(end), tileWidth)

  def framesShown(self, result, clipNumber):
    picture = readPicture(result["file"])
    shown = []
    for tile in result["tiles"]:
      clip, frame = identityIn(picture, tile["column"] * result["tileWidth"], tile["row"] * result["tileHeight"],
        result["tileWidth"], result["tileHeight"] - sourceFrames.labelBarHeight)
      self.assertEqual(clip, clipNumber)
      shown.append(frame)
    return shown

  def testTilesAreTheMiddleFramesOfEqualPartsOfTheClipInReadingOrder(self):
    result = self.sheet("plain", 4, 3)
    frames = [3, 11, 18, 26, 33, 41, 48, 56, 63, 71, 78, 86]
    self.assertEqual(result["tiles"], [{"row": tile // 4, "column": tile % 4, "frame": frame,
      "time": time} for tile, (frame, time) in enumerate(zip(frames, ["0.1", "11/30", "0.6", "13/15", "1.1", "41/30",
      "1.6", "28/15", "2.1", "71/30", "2.6", "43/15"]))])
    self.assertEqual(self.framesShown(result, 1), frames)
    picture = readPicture(result["file"])
    self.assertEqual((result["file"], result["width"], result["height"], picture[0], picture[1]),
      (os.path.join(self.project, "review", "sources", "plain", "sheet000000-000089-4x3w192.png"), 768,
      3 * self.tileHeight, 768, 3 * self.tileHeight))

  def testARangeLimitsTheSheetToFramesOnScreenBeforeItsEnd(self):
    result = self.sheet("plain", 4, 3, start="1", end="2")
    self.assertEqual(os.path.basename(result["file"]), "sheet000030-000059-4x3w192.png")
    self.assertEqual(self.framesShown(result, 1), [31, 33, 36, 38, 41, 43, 46, 48, 51, 53, 56, 58])

  def testARangeEndingInsideAFrameIncludesThatFrame(self):
    result = self.sheet("plain", 2, 2, start="0.05", end="0.11")
    self.assertEqual([tile["frame"] for tile in result["tiles"]], [1, 2, 3])
    self.assertEqual(self.framesShown(result, 1), [1, 2, 3])

  def testFewerFramesThanTilesShowsEveryFrameAndLeavesTheRestBlack(self):
    result = self.sheet("wide", 3, 2, end="0.2")
    self.assertEqual(self.framesShown(result, 6), [0, 1, 2, 3, 4])
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1]), (576, 2 * self.tileHeight))
    self.assertEqual(pixelAt(picture, 2 * frameWidth + frameWidth // 2, self.tileHeight + frameHeight // 2), (0, 0, 0))

  def testASheetOfAStillIsItsOneTile(self):
    result = self.sheet("still", 2, 2)
    picture = readPicture(result["file"])
    self.assertEqual((result["tiles"], picture[0], picture[1]),
      ([{"row": 0, "column": 0, "frame": 0, "time": "0"}], frameWidth, self.tileHeight))
    self.assertEqual(identityIn(picture, 0, 0, frameWidth, frameHeight), (7, 0))

  def testTheTileWidthScalesTheTiles(self):
    result = self.sheet("jitter", 3, 1, tileWidth=96)
    self.assertEqual((result["tileWidth"], result["tileHeight"], result["width"], result["height"]),
      (96, 54 + sourceFrames.labelBarHeight, 288, 54 + sourceFrames.labelBarHeight))
    self.assertEqual(self.framesShown(result, 4), [10, 30, 50])

  def testEachTileIsLabelledWithItsFrameNumberAndTimeInSeconds(self):
    result = self.sheet("plain", 4, 3)
    picture = readPicture(result["file"])
    self.assertEqual([sourceFrames.tileLabel(tile["frame"], Fraction(tile["time"])) for tile in result["tiles"][:4]],
      ["f3 0.100s", "f11 0.366s", "f18 0.600s", "f26 0.866s"])
    for tile, text in ((0, "f3 0.100s"), (3, "f26 0.866s"), (11, "f86 2.866s")):
      expected = runFFmpeg(["-f", "lavfi", "-i", f"color=black:s={frameWidth}x{self.tileHeight}", "-vf",
        "format=rgb24," + sourceFrames.labelFilters(tools, (frameWidth, frameHeight), text)[1] + f",crop={frameWidth}:"
        f"{sourceFrames.labelBarHeight}:0:{frameHeight}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
      left, top = (tile % 4) * frameWidth, (tile // 4) * self.tileHeight + frameHeight
      drawn = b"".join(picture[2][((top + row) * picture[0] + left) * 3:((top + row) * picture[0] + left + frameWidth) * 3]
        for row in range(sourceFrames.labelBarHeight))
      self.assertEqual(drawn, expected, text)
    self.assertNotEqual(expected, bytes(len(expected)))

  def testARangeOutsideTheClipIsRefused(self):
    for start, end in (("2", "1"), ("0", "3.01"), ("1", "1")):
      self.assertEqual(self.refusal(lambda: self.sheet("plain", 2, 2, start=start, end=end)),
        f"the range {start} to {end} is not inside the clip, which runs from 0 to 3")

  def testASheetWithNoTilesOrTooManyIsRefused(self):
    for columns, rows in ((0, 4), (4, 0), (11, 10)):
      self.assertEqual(self.refusal(lambda: self.sheet("plain", columns, rows)),
        f"a contact sheet has 1 to 100 tiles, got {columns} columns by {rows} rows")


if __name__ == "__main__":
  unittest.main()
