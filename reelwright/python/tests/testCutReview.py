import os
import unittest
from fractions import Fraction

from standardCut import black, build, expected, shotOnFrame, sources
from syntheticMedia import (frameHeight, frameWidth, identityIn, identityOfPicture, loggedProject, pixelAt, readPicture,
  roots, runFFmpeg, tools)
from videoEdit import cutReview, sourceFrames
from videoEdit import timelineEdits as edits
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

lineHeight = sourceFrames.labelLineHeight
cellHeight = frameHeight + 2 * lineHeight
# The stretches of the standard cut over which one shot shows, as (first frame, frame after the last, shot).
pieces = [(0, 5, 1), (5, 11, 9), (11, 15, 1), (15, 45, 2), (45, 57, 3), (57, 67, 4), (67, 79, 5), (79, 84, None),
  (84, 94, 6), (94, 106, 7), (106, 109, 8)]


def setUpModule():
  global holder, project
  holder, _ = loggedProject(roots, **sources)
  project = holder.name
  build(project)
  createTimeline(project, "empty", Fraction(30), frameWidth, frameHeight, 0)


def tearDownModule():
  holder.cleanup()


def context():
  return ProjectContext(tools, roots, project)


def seconds(frame):
  """The text of a frame's time at 30 a second, as a result gives it."""
  time = Fraction(frame, 30)
  return str(time.numerator) if time.denominator == 1 else str(float(time)) if time.denominator in (2, 5, 10) else str(time)


def tile(row, column, frame):
  return {"row": row, "column": column, "frame": frame, "time": seconds(frame), "shots": shotOnFrame[frame]}


class PictureTestCase(unittest.TestCase):
  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def pixels(self, result):
    """(width, height, RGB bytes) of a result's picture, read by ffmpeg, which is quick for a picture of many tiles."""
    return (result["width"], result["height"], runFFmpeg(["-i", result["file"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]))

  def shown(self, result):
    """What each tile of a picture shows, read from its own cell."""
    picture = self.pixels(result)
    self.assertEqual(len(picture[2]), result["width"] * result["height"] * 3)
    return [identityIn(picture, found["column"] * result["tileWidth"], found["row"] * result["tileHeight"],
      result["tileWidth"], result["tileHeight"] - 2 * lineHeight) for found in result["tiles"]]

  def assertLabelled(self, result, number, lines):
    """The label area of a tile holds exactly the given lines, drawn here from their literal texts."""
    drawn = runFFmpeg(["-f", "lavfi", "-i", f"color=black:s={frameWidth}x{cellHeight}", "-vf", "format=rgb24,"
      + ",".join(sourceFrames.labelFilters(tools, (frameWidth, frameHeight), lines)) + f",crop={frameWidth}:"
      f"{2 * lineHeight}:0:{frameHeight}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    picture = self.pixels(result)
    found = result["tiles"][number]
    left, top = found["column"] * frameWidth, found["row"] * cellHeight + frameHeight
    area = b"".join(picture[2][((top + row) * picture[0] + left) * 3:((top + row) * picture[0] + left + frameWidth) * 3]
      for row in range(2 * lineHeight))
    self.assertEqual(area, drawn, lines)
    self.assertGreater(sum(drawn), 10000)


class GrabTests(PictureTestCase):
  def testAGrabOfTheCutIsThatFrameOfTheFinalRender(self):
    grabbed = cutReview.grabCutFrame(context(), "main", None, 47, None)
    self.assertEqual(grabbed, {"file": os.path.join(project, "review", "cut", "main", "frame000047.png"), "frame": 47,
      "time": "47/30", "shots": [3], "width": 192, "height": 108})
    picture = readPicture(grabbed["file"])
    self.assertEqual((picture[0], picture[1], identityIn(picture, 0, 0, 192, 108)), (192, 108, expected[47]))

  def testAGrabByTimeIsTheFrameOnScreenThen(self):
    for time, frame in (("0.52", 15), ("0.5", 15), ("0.499", 14), ("0", 0), ("3.6", 108)):
      grabbed = cutReview.grabCutFrame(context(), "main", Fraction(time), None, None)
      self.assertEqual((grabbed["frame"], identityOfPicture(grabbed["file"])), (frame, expected[frame]), time)

  def testAGrabOfAFrameNoShotCoversIsBlackAndNamesNoShot(self):
    grabbed = cutReview.grabCutFrame(context(), "main", None, 81, None)
    self.assertEqual((grabbed["shots"], identityOfPicture(grabbed["file"])), ([], black))
    self.assertEqual(pixelAt(readPicture(grabbed["file"]), 96, 54), (0, 0, 0))

  def testAGrabWithAWidthIsADraftOfThatSize(self):
    grabbed = cutReview.grabCutFrame(context(), "main", None, 60, 96)
    picture = readPicture(grabbed["file"])
    self.assertEqual((os.path.basename(grabbed["file"]), grabbed["width"], grabbed["height"], picture[0], picture[1],
      identityIn(picture, 0, 0, 96, 54)), ("frame000060w96.png", 96, 54, 96, 54, expected[60]))

  def litPixels(self, path, row=None, column=None):
    """The columns of a row, or the rows of a column, of a picture on which a pixel is not black."""
    width, height, _ = picture = readPicture(path)
    along = range(width) if column is None else range(height)
    return [place for place in along if pixelAt(picture, place if column is None else column,
      row if column is None else place) != (0, 0, 0)]

  def testAGridLiesOnTheTimelinesPixelsWhateverThePicturesWidth(self):
    # Frame 81 is black. At half the width the lines for 64 and 128 across lie on columns 32 and 64, the line for
    # 64 down on row 32; the labels lie right of and under their lines' starts, away from row 50 and column 90.
    grabbed = cutReview.grabCutFrame(context(), "main", None, 81, 96, 64)
    self.assertEqual((os.path.basename(grabbed["file"]), grabbed["grid"]), ("frame000081w96grid64.png",
      {"step": 64, "of": [192, 108], "unit": "pixels of the timeline's frame"}))
    self.assertEqual((self.litPixels(grabbed["file"], row=50), self.litPixels(grabbed["file"], column=90)),
      ([32, 64], [32]))
    self.assertEqual(self.refusal(lambda: cutReview.grabCutFrame(context(), "main", None, 81, 96, 63)),
      "a grid's step is 64 to 192 here: its lines lie at least 32 pixels of the picture apart, and the picture shows "
      "192 by 108 at 96 by 54; got 63")

  def testAGridOnASourceGrabLiesOnTheSourcesPixels(self):
    ruled = sourceFrames.grabSourceFrame(tools, roots, project, "plain", None, 0, None, 48)
    self.assertEqual(ruled["grid"], {"step": 48, "of": [192, 108], "unit": "pixels of the source's picture"})
    bare = readPicture(sourceFrames.grabSourceFrame(tools, roots, project, "plain", None, 0, None)["file"])
    lined = readPicture(ruled["file"])
    changed = lambda row: [x for x in range(192) if pixelAt(lined, x, row) != pixelAt(bare, x, row)]
    # Row 80 crosses the three lines that run down; row 96 is a line that runs across.
    self.assertEqual((changed(80), changed(96)), ([48, 96, 144], list(range(192))))

  def testAFrameOutsideTheCutOrNamedTwiceOrNotAtAllIsRefused(self):
    for frame in (109, -1):
      self.assertEqual(self.refusal(lambda: cutReview.grabCutFrame(context(), "main", None, frame, None)),
        f"frame {frame} is outside the cut, which has frames 0 to 108")
    self.assertEqual(self.refusal(lambda: cutReview.grabCutFrame(context(), "main", Fraction("3.64"), None, None)),
      "frame 109 is outside the cut, which has frames 0 to 108")
    for time, frame in ((None, None), (Fraction(1), 30)):
      self.assertEqual(self.refusal(lambda: cutReview.grabCutFrame(context(), "main", time, frame, None)),
        "give exactly one of time and frame")

  def testATimelineWithoutShotsHasNoPictures(self):
    for look in (lambda: cutReview.grabCutFrame(context(), "empty", None, 0, None),
        lambda: cutReview.cutFrameStrip(context(), "empty", None, 0, 1, 1, 192),
        lambda: cutReview.cutContactSheet(context(), "empty", 4, 3, None, None, 192),
        lambda: cutReview.cutPointSheet(context(), "empty", None, None, 2, 4, 192)):
      self.assertEqual(self.refusal(look), "the timeline holds no shots, so there is no cut to look at")
    self.assertEqual(self.refusal(lambda: cutReview.cutPointStrip(context(), "empty", 1, 2, 192)),
      "the timeline has no shot 1")


class StripTests(PictureTestCase):
  def strip(self, time=None, frame=None, before=4, after=4, tileWidth=192, **more):
    return cutReview.cutFrameStrip(context(), "main", None if time is None else Fraction(time), frame, before, after,
      tileWidth, **more)

  def testAStripWithAStepShowsEveryStepthFrameInRowsOfColumnsUnderTheGridAskedFor(self):
    result = self.strip(frame=45, before=2, after=2, step=10, columns=2)
    self.assertEqual(result, {"file": os.path.join(project, "review", "cut", "main", "strip000025-000065w192step10in2.png"),
      "width": 2 * 192, "height": 3 * cellHeight, "tileWidth": 192, "tileHeight": cellHeight,
      "tiles": [tile(number // 2, number % 2, 25 + 10 * number) for number in range(5)]})
    self.assertEqual(self.shown(result), expected[25:66:10])
    lined = self.strip(frame=45, before=2, after=2, step=10, columns=2, grid=64)
    self.assertEqual((os.path.basename(lined["file"]), lined["grid"], lined["tiles"]),
      ("strip000025-000065w192step10in2grid64.png", {"step": 64, "of": [192, 108], "unit": "pixels of the timeline's frame"},
      result["tiles"]))
    plain, drawn = readPicture(result["file"]), readPicture(lined["file"])
    # A line runs down pixel 64 of every tile, and none a pixel before it.
    self.assertEqual([pixelAt(plain, x, 100) == pixelAt(drawn, x, 100) for x in (63, 64, 192 + 63, 192 + 64)],
      [True, False, True, False])
    self.assertEqual(self.refusal(lambda: self.strip(frame=45, step=0)), "a strip's step is 1 to 20736000 frames from "
      "tile to tile, got 0")

  def testARegionShowsThatPartOfTheFrameAloneOnEveryTileWithTheGridsLabelsAtItsEdges(self):
    whole = self.strip(frame=45, before=1, after=1, tileWidth=192)
    close = self.strip(frame=45, before=1, after=1, tileWidth=96, region=[96, 54, 96, 54], grid=64)
    self.assertEqual((os.path.basename(close["file"]), close["region"], close["tileWidth"], close["tileHeight"],
      close["tiles"]), ("strip000044-000046at96_54_96_54w96grid64.png", [96, 54, 96, 54], 96, 54 + 2 * lineHeight,
      whole["tiles"]))
    full, part = readPicture(whole["file"]), readPicture(close["file"])
    # Off the grid's lines and labels, a tile's pixel (x, y) is the frame's pixel (96 + x, 54 + y); the line of
    # unit 128 runs down the tile's pixel 32.
    self.assertEqual([pixelAt(part, tileLeft + x, y) == pixelAt(full, 2 * tileLeft + 96 + x, 54 + y)
      for tileLeft in (0, 96, 192) for x, y in ((50, 40), (90, 50), (32, 40))], [True, True, False] * 3)
    for region, reason in (([96, 54, 97, 54], "a region lies inside the timeline's frame of 192 by 108 and is at least "
        "16 pixels each way, got [96, 54, 97, 54]"), ([0, 0, 96], "a region is [left, top, width, height] in pixels of "
        "the timeline's frame, got [0, 0, 96]")):
      self.assertEqual(self.refusal(lambda: self.strip(frame=45, tileWidth=96, region=region)), reason)
    self.assertEqual(self.refusal(lambda: self.strip(frame=45, tileWidth=192, region=[96, 54, 96, 54])),
      "a region 96 pixels wide is shown 16 to 96 pixels wide (it is not enlarged), got 192")

  def testAStripThroughAShotRunsFromItsFirstFrameToItsLastAtTheStepOrAtTheStepThatGivesTwelveTiles(self):
    # Shot 2 lies on frames 15 to 44.
    result = cutReview.cutFrameStrip(context(), "main", None, None, None, None, 192, step=10, shot=2)
    self.assertEqual((os.path.basename(result["file"]), [found["frame"] for found in result["tiles"]], self.shown(result)),
      ("shot0002000015-000044w192step10.png", [15, 25, 35, 44], [expected[frame] for frame in (15, 25, 35, 44)]))
    usual = cutReview.cutFrameStrip(context(), "main", None, None, None, None, 96, shot=2)
    self.assertEqual([found["frame"] for found in usual["tiles"]], [*range(15, 45, 3), 44])
    self.assertEqual(self.refusal(lambda: cutReview.cutFrameStrip(context(), "main", None, 20, None, None, 96, shot=2)),
      "a strip through a shot runs from the shot's first frame to its last: shot goes with step and without time, "
      "frame, before and after")

  def testAStripIsAFrameWithItsNeighboursInARowEachShowingTheFrameItNames(self):
    result = self.strip(frame=45, before=3, after=2)
    self.assertEqual(result, {"file": os.path.join(project, "review", "cut", "main", "strip000042-000047w192.png"),
      "width": 6 * 192, "height": cellHeight, "tileWidth": 192, "tileHeight": cellHeight,
      "tiles": [tile(0, column, 42 + column) for column in range(6)]})
    self.assertEqual([found["shots"] for found in result["tiles"]], [[2], [2], [2], [3], [3], [3]])
    self.assertEqual(self.shown(result), expected[42:48])
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1]), (6 * 192, cellHeight))

  def testEachTileIsLabelledWithItsShotItsFrameAndItsTime(self):
    result = self.strip(frame=45, before=3, after=2)
    for number, lines in ((0, ("shot 2", "f42 1.400s")), (2, ("shot 2", "f44 1.466s")), (3, ("shot 3", "f45 1.500s"))):
      self.assertLabelled(result, number, lines)
    gap = self.strip(frame=79, before=1, after=1)
    self.assertEqual([found["shots"] for found in gap["tiles"]], [[5], [], []])
    self.assertLabelled(gap, 0, ("shot 5", "f78 2.600s"))
    self.assertLabelled(gap, 1, ("no shot", "f79 2.633s"))

  def testEveryFrameOfTheCutShowsInAStripAsTheRenderHasIt(self):
    first, second = self.strip(frame=27, before=27, after=27, tileWidth=96), self.strip(frame=82, before=27, after=26, tileWidth=96)
    self.assertEqual(([found["frame"] for found in first["tiles"] + second["tiles"]], self.shown(first) + self.shown(second)),
      (list(range(109)), expected))

  def testAStripCanBeCentredByTimeAndShowsTheFramesThereAreNearAnEnd(self):
    self.assertEqual([found["frame"] for found in self.strip(time="1.5", before=1, after=1)["tiles"]], [44, 45, 46])
    start, end = self.strip(frame=1, before=4, after=1), self.strip(frame=107, before=1, after=4)
    self.assertEqual(([found["frame"] for found in start["tiles"]], [found["frame"] for found in end["tiles"]]),
      ([0, 1, 2], [106, 107, 108]))
    self.assertEqual((self.shown(start), self.shown(end)), (expected[0:3], expected[106:109]))

  def testANegativeCountOrMoreTilesThanAPictureHoldsIsRefused(self):
    self.assertEqual(self.refusal(lambda: self.strip(frame=10, before=-1)),
      "a strip shows 0 or more frames before and after, got -1 and 4")
    self.assertEqual(self.refusal(lambda: self.strip(frame=50, before=60, after=60)),
      "a picture has 1 to 100 tiles, got 60 before and 60 after one frame")


class ContactSheetTests(PictureTestCase):
  middles = [(first + end - 1) // 2 for first, end, number in pieces if number is not None]

  def sheet(self, columns=4, rows=3, first=None, end=None, tileWidth=192, grid=None):
    return cutReview.cutContactSheet(context(), "main", columns, rows, first, end, tileWidth, grid)

  def testASheetOfATrackHasOneTileForEachOfItsShotsWhateverLiesOverThem(self):
    cut = loadTimeline(project, "main")
    name = cut.tracks[0].name
    middles = [(entry.start + entry.end - 1) // 2 for entry in sorted(cut.tracks[0].entries, key=lambda entry: entry.start)]
    result = cutReview.cutContactSheet(context(), "main", 4, 3, None, None, 192, None, name)
    self.assertEqual((os.path.basename(result["file"]), [found["frame"] for found in result["tiles"]],
      result["shotsFollowing"]), (f"sheet000000-{cut.tracks[0].entries[-1].end - 1:06d}-4x3w192of{name}.png", middles, 0))
    self.assertNotEqual(middles, self.middles)
    self.assertEqual(self.shown(result), [expected[frame] for frame in middles])

  def testASheetWithAGridHasItsLinesOnEveryTile(self):
    plain, lined = self.sheet(), self.sheet(grid=64)
    self.assertEqual((os.path.basename(lined["file"]), lined["grid"], lined["tiles"]), ("sheet000000-000108-4x3w192grid64.png",
      {"step": 64, "of": [192, 108], "unit": "pixels of the timeline's frame"}, plain["tiles"]))
    bare, drawn = readPicture(plain["file"]), readPicture(lined["file"])
    self.assertEqual([pixelAt(bare, x, y) == pixelAt(drawn, x, y) for x, y in ((63, 100), (64, 100),
      (192 + 64, cellHeight + 100), (192 + 65, cellHeight + 100))], [True, False, False, True])

  def testASheetShowsTheMiddleFrameOfEachStretchOfAShotInCutOrder(self):
    result = self.sheet()
    self.assertEqual(self.middles, [2, 7, 12, 29, 50, 61, 72, 88, 99, 107])
    self.assertEqual(result, {"file": os.path.join(project, "review", "cut", "main", "sheet000000-000108-4x3w192.png"),
      "width": 4 * 192, "height": 3 * cellHeight, "tileWidth": 192, "tileHeight": cellHeight,
      "tiles": [tile(number // 4, number % 4, frame) for number, frame in enumerate(self.middles)], "shotsFollowing": 0,
      "nextFirstFrame": None})
    self.assertEqual([found["shots"] for found in result["tiles"]], [[shot] for shot in (1, 9, 1, 2, 3, 4, 5, 6, 7, 8)])
    self.assertEqual(self.shown(result), [expected[frame] for frame in self.middles])
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1]), (4 * 192, 3 * cellHeight))
    # The sheet has room for twelve tiles and holds ten: the last two cells are black.
    self.assertEqual(pixelAt(picture, 2 * 192 + 96, 2 * cellHeight + 54), (0, 0, 0))

  def testEachTileOfASheetIsLabelledWithItsShotItsFrameAndItsTime(self):
    result = self.sheet()
    for number, lines in ((0, ("shot 1", "f2 0.066s")), (1, ("shot 9", "f7 0.233s")), (9, ("shot 8", "f107 3.566s"))):
      self.assertLabelled(result, number, lines)

  def testACutWithMoreShotsThanTheSheetHoldsIsShownSheetBySheet(self):
    first = self.sheet(columns=3, rows=2)
    self.assertEqual((os.path.basename(first["file"]), [found["frame"] for found in first["tiles"]],
      first["shotsFollowing"], first["nextFirstFrame"]), ("sheet000000-000066-3x2w192.png", self.middles[:6], 4, 67))
    second = self.sheet(columns=3, rows=2, first=first["nextFirstFrame"])
    self.assertEqual((os.path.basename(second["file"]), [found["frame"] for found in second["tiles"]],
      second["shotsFollowing"], second["nextFirstFrame"]), ("sheet000067-000108-3x2w192.png", self.middles[6:], 0, None))
    self.assertEqual(self.shown(first) + self.shown(second), [expected[frame] for frame in self.middles])

  def testASheetOfAStretchShowsTheMiddleOfWhatIsSeenOfEachShotThere(self):
    result = self.sheet(first=20, end=60)
    self.assertEqual(([(found["frame"], found["shots"]) for found in result["tiles"]], self.shown(result),
      os.path.basename(result["file"])), ([(32, [2]), (50, [3]), (58, [4])], [expected[32], expected[50], expected[58]],
      "sheet000020-000059-4x3w192.png"))

  def testASheetNeedsATileAShotToShowAndAStretchOfTheCut(self):
    self.assertEqual(self.refusal(lambda: self.sheet(columns=0)),
      "a contact sheet has at least one column and one row, got 0 by 3")
    self.assertEqual(self.refusal(lambda: self.sheet(columns=11, rows=10)),
      "a picture has 1 to 100 tiles, got 11 columns by 10 rows")
    self.assertEqual(self.refusal(lambda: self.sheet(first=79, end=84)), "no shot shows in frames 79 to 83 of the cut")
    self.assertEqual(self.refusal(lambda: self.sheet(first=100, end=110)),
      "frames 100 to 109 are not a stretch of the cut, which has frames 0 to 108")

  def testASheetOfAHundredShotsIsOnePictureWithEveryTileTheFrameItNames(self):
    # A hundred tiles make a filter graph several times longer than Windows allows a command line.
    def hundred(cut):
      edits.addTrack(cut, "V1")
      for number in range(100):
        edits.placeShot(cut, "V1", 2 * number, 2, edits.newTake("a", "plain", Fraction(number % 60, 30), False),
          Fraction(1), "place", "track")
      return cut
    createTimeline(project, "hundred", Fraction(30), frameWidth, frameHeight, 0)
    changeTimeline(project, "hundred", hundred)
    result = cutReview.cutContactSheet(context(), "hundred", 10, 10, None, None, 96)
    self.assertEqual(([(found["frame"], found["shots"]) for found in result["tiles"]], result["width"], result["height"]),
      ([(2 * number, [number + 1]) for number in range(100)], 960, 10 * (54 + 2 * lineHeight)))
    self.assertEqual(self.shown(result), [(1, number % 60) for number in range(100)])


class CutPointTests(PictureTestCase):
  cuts = [(5, [1], [9]), (11, [9], [1]), (15, [1], [2]), (45, [2], [3]), (57, [3], [4]), (67, [4], [5]), (79, [5], []),
    (84, [], [6]), (94, [6], [7]), (106, [7], [8])]

  def sheet(self, first=None, end=None, frames=2, rows=4, tileWidth=192):
    return cutReview.cutPointSheet(context(), "main", first, end, frames, rows, tileWidth)

  def testACutPointStripShowsTheFramesBeforeAShotAndItsFirstFrames(self):
    result = cutReview.cutPointStrip(context(), "main", 3, 2, 192)
    self.assertEqual(result, {"cutFrame": 45, "file": os.path.join(project, "review", "cut", "main",
      "cutAtShot0003-2w192.png"), "width": 4 * 192, "height": cellHeight, "tileWidth": 192, "tileHeight": cellHeight,
      "tiles": [tile(0, column, 43 + column) for column in range(4)]})
    self.assertEqual(self.shown(result), expected[43:47])
    self.assertLabelled(result, 1, ("shot 2", "f44 1.466s"))
    self.assertLabelled(result, 2, ("shot 3", "f45 1.500s"))

  def testTheStripOfAShotAtTheCutsStartOrEndShowsTheFramesThereAre(self):
    first = cutReview.cutPointStrip(context(), "main", 1, 3, 192)
    last = cutReview.cutPointStrip(context(), "main", 8, 5, 192)
    self.assertEqual(([found["frame"] for found in first["tiles"]], [found["frame"] for found in last["tiles"]]),
      ([0, 1, 2], [101, 102, 103, 104, 105, 106, 107, 108]))
    self.assertEqual((self.shown(first), self.shown(last)), (expected[0:3], expected[101:109]))

  def testAnUnknownShotOrNoFramesEitherSideIsRefused(self):
    self.assertEqual(self.refusal(lambda: cutReview.cutPointStrip(context(), "main", 99, 2, 192)),
      "the timeline has no shot 99")
    self.assertEqual(self.refusal(lambda: cutReview.cutPointStrip(context(), "main", 3, 0, 192)),
      "a cut is shown with at least one frame either side, got 0")
    self.assertEqual(self.refusal(lambda: cutReview.cutPointStrip(context(), "main", 3, 51, 192)),
      "a picture has 1 to 100 tiles, got 51 frames either side of the cut")

  def testACutPointSheetHasARowPerCutWithTheCutDownTheMiddle(self):
    result = self.sheet()
    self.assertEqual((os.path.basename(result["file"]), result["width"], result["height"], result["tileWidth"],
      result["tileHeight"]), ("cuts000005-000045-2w192.png", 4 * 192, 4 * cellHeight, 192, cellHeight))
    self.assertEqual(result["tiles"], [tile(row, column, cut - 2 + column) for row, (cut, _, _) in enumerate(self.cuts[:4])
      for column in range(4)])
    self.assertEqual((result["cuts"], result["cutsFollowing"], result["nextFirstFrame"]), ([{"row": row, "frame": cut,
      "from": before, "to": after} for row, (cut, before, after) in enumerate(self.cuts[:4])], 6, 57))
    self.assertEqual(self.shown(result), [expected[cut - 2 + column] for cut, _, _ in self.cuts[:4] for column in range(4)])
    self.assertLabelled(result, 1, ("shot 1", "f4 0.133s"))
    self.assertLabelled(result, 2, ("shot 9", "f5 0.166s"))

  def testTheNextSheetContinuesWhereTheFirstStopped(self):
    result = self.sheet(first=57, rows=10)
    self.assertEqual((result["cuts"], result["cutsFollowing"], result["nextFirstFrame"]), ([{"row": row, "frame": cut,
      "from": before, "to": after} for row, (cut, before, after) in enumerate(self.cuts[4:])], 0, None))
    self.assertEqual(self.shown(result), [expected[cut - 2 + column] for cut, _, _ in self.cuts[4:] for column in range(4)])
    # Row 2 is the cut to black at frame 79: shot 5's last frames, then frames no shot covers.
    self.assertLabelled(result, 9, ("shot 5", "f78 2.600s"))
    self.assertLabelled(result, 10, ("no shot", "f79 2.633s"))

  def testACutNearTheStartKeepsItsPlaceInTheRowAndLeavesTheMissingFramesBlack(self):
    result = self.sheet(first=0, end=6, frames=6, rows=1)
    self.assertEqual(([(found["column"], found["frame"]) for found in result["tiles"]], result["width"]),
      ([(1 + frame, frame) for frame in range(11)], 12 * 192))
    self.assertEqual(self.shown(result), expected[0:11])
    picture = self.pixels(result)
    self.assertEqual((len(picture[2]), pixelAt(picture, 96, 54)), (12 * 192 * cellHeight * 3, (0, 0, 0)))

  def testCutsCloserThanTheFramesShownShareFramesBetweenTheirRows(self):
    # The cuts at frames 5 and 11 with four frames either side: frames 7 and 8 stand in both rows.
    result = self.sheet(first=0, end=12, frames=4, rows=2)
    self.assertEqual([(found["row"], found["column"], found["frame"]) for found in result["tiles"]],
      [(0, column, 1 + column) for column in range(8)] + [(1, column, 7 + column) for column in range(8)])
    self.assertEqual(self.shown(result), expected[1:9] + expected[7:15])

  def testAGapOfOneFrameAndShotsShorterThanTheSheetsReachShowWithEveryRowWhole(self):
    # What the sheet is for: at 24 a second, shots of plain cut one frame apart, a shot of two frames, and shots of
    # a third of a second seen six frames either side. A frame of the cut then stands in two rows, or in three.
    # Each timeline is (the shots as (first frame, length), frames either side, the frame of each cut).
    for name, (placed, frames, cuts) in {"gap": ([(0, 10), (11, 19)], 2, [10, 11]),
        "flash": ([(0, 10), (10, 2), (12, 18)], 2, [10, 12]),
        "fast": ([(0, 10), (10, 8), (18, 8), (26, 10)], 6, [10, 18, 26])}.items():
      with self.subTest(name):
        build(project, [("V1", start, length, "plain", f"{start}/30", "1") for start, length in placed], frameRate="24",
          name=name)
        result = cutReview.cutPointSheet(context(), name, None, None, frames, 6, 192)
        # Frame f of a shot that starts on frame s shows plain at s / 30 + (f - s) / 24 seconds: its frame
        # s + 5 (f - s) // 4. The frame between the two shots of the gap is black.
        showing = {frame: (1, start + 5 * (frame - start) // 4) for start, length in placed
          for frame in range(start, start + length)}
        self.assertEqual(([cut["frame"] for cut in result["cuts"]], [(found["row"], found["column"], found["frame"])
          for found in result["tiles"]], self.shown(result)), (cuts, [(row, column, cut - frames + column)
          for row, cut in enumerate(cuts) for column in range(2 * frames)], [showing.get(cut - frames + column, black)
          for cut in cuts for column in range(2 * frames)]))
    self.assertEqual(sum(found["frame"] in (20, 21, 22, 23) for found in result["tiles"]), 8)

  def testACutOnTheStretchsFirstFrameBelongsToItAndOneOnItsEndDoesNot(self):
    self.assertEqual([cut["frame"] for cut in self.sheet(first=45, end=57)["cuts"]], [45])

  def testASheetNeedsACutInItsStretchAndRoomForItsTiles(self):
    self.assertEqual(self.refusal(lambda: self.sheet(first=20, end=40)), "frames 20 to 39 of the cut hold no cut")
    self.assertEqual(self.refusal(lambda: self.sheet(frames=0)), "a cut is shown with at least one frame either side, got 0")
    self.assertEqual(self.refusal(lambda: self.sheet(rows=0)), "a sheet has at least one row, got 0")
    self.assertEqual(self.refusal(lambda: self.sheet(frames=6, rows=9)),
      "a picture has 1 to 100 tiles, got 9 rows of 6 frames either side of a cut")


if __name__ == "__main__":
  unittest.main()
