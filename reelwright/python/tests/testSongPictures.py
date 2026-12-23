import os
import shutil
import tempfile
import unittest
from fractions import Fraction

from syntheticMedia import makeClickTrack, newRoots, pixelAt, readPicture, tools
from videoEdit import songMap, songPictures
from videoEdit.exactTime import timeInName
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError

background = (0, 0, 0)
beatGrey = (128, 128, 128)
barWhite = (255, 255, 255)
sectionYellow = (255, 208, 0)
waveformBlue = (64, 192, 255)
labels, waveform, ticks = songPictures.labelLaneHeight, songPictures.waveformHeight, songPictures.markerLaneHeight
rowHeight = labels + waveform + ticks


def setUpModule():
  global media, roots, mapped, beats
  media = tempfile.TemporaryDirectory()
  roots = newRoots(songs=media.name)
  # Clicks every half second from 0.5 s to 19.5 s, a thump under beats 2, 6, 10, ...: bars start at 1.5 s.
  beats = [Fraction(1, 2) + Fraction(beat, 2) for beat in range(39)]
  clicks = makeClickTrack(os.path.join(media.name, "steady.wav"), 48000, 20, beats, set(range(2, 39, 4)))
  mapped = tempfile.TemporaryDirectory()
  songMap.setSong(tools, roots, mapped.name, clicks, False)
  songMap.mapSong(tools, roots, mapped.name, 4, None, "", False)
  songMap.changeSong(mapped.name, sections=[{"name": "intro", "start": "0", "end": "6"},
    {"name": "verse: it's 100% 'fine'", "start": "6", "end": "13.5"}])


def tearDownModule():
  mapped.cleanup()
  media.cleanup()


class SongStripTests(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.project = self.holder.name
    shutil.copyfile(os.path.join(mapped.name, "song.json"), os.path.join(self.project, "song.json"))

  def tearDown(self):
    self.holder.cleanup()

  def strip(self, start=None, end=None, width=1000, rows=1):
    return songPictures.songStrip(tools, roots, self.project, None if start is None else Fraction(start),
      None if end is None else Fraction(end), width, rows)

  def column(self, picture, x, top, bottom):
    return [pixelAt(picture, x, y) for y in range(top, bottom)]

  def testAStripOfMoreBeatsThanFitACommandLineIsDrawn(self):
    # A beat every 10 ms: 1950 ticks, whose filter graph is several times the 32,767 characters of a command line.
    songMap.changeBeatMap(self.project, beats=[f"{beat}/100" for beat in range(50, 2000)], bars=[])
    songMap.changeSong(self.project, sections=[])
    result = self.strip(width=4000)
    markers = result["rows"][0]["markers"]
    self.assertEqual((len(markers), markers[0], markers[-1]), (1950, {"kind": "beat", "time": "0.5", "x": 100},
      {"kind": "beat", "time": "19.99", "x": 3998}))
    picture = readPicture(result["file"])
    self.assertEqual([pixelAt(picture, x, rowHeight - 2) for x in (98, 99, 100, 101, 102, 3998)],
      [background, background, beatGrey, background, beatGrey, beatGrey])

  def testTheFirstRowSaysWhoseBeatsItsTicksAre(self):
    songMap.changeBeatMap(self.project, note="counted by the editor")
    result = self.strip("0", "10", rows=2)
    standing = {"tempos": [{"start": "0", "beatsPerMinute": "120"}], "bars": [{"start": "1.5", "beatsPerBar": 4}],
      "note": "counted by the editor", "confirmed": False}
    self.assertEqual((result["beatMap"], songPictures.standingLine(songMap.loadSong(self.project).beatMap, Fraction(0))),
      (standing, "120 beats a minute, bars of 4: counted by the editor; not confirmed"))
    picture = readPicture(result["file"])
    self.assertEqual((result["height"], picture[1]), (2 * rowHeight + 20, 2 * rowHeight + 20))
    written = sum(pixelAt(picture, x, y) == (192, 192, 192) for x in range(4, 560) for y in range(2 * rowHeight,
      2 * rowHeight + 20))
    self.assertGreater(written, 100)
    songMap.changeSong(self.project, beatMap=None)
    bare = self.strip("0", "10", rows=2)
    self.assertEqual((bare["beatMap"], bare["height"]), (None, 2 * rowHeight))

  def testEveryBeatAndBarInTheStretchIsMarkedAtItsOwnColumn(self):
    result = self.strip("0", "10")
    self.assertEqual(result["rows"][0]["markers"][:5], [
      {"kind": "beat", "time": "0.5", "x": 50}, {"kind": "beat", "time": "1", "x": 100},
      {"kind": "bar", "time": "1.5", "x": 150}, {"kind": "beat", "time": "2", "x": 200},
      {"kind": "beat", "time": "2.5", "x": 250}])
    self.assertEqual([(marker["kind"], marker["x"]) for marker in result["rows"][0]["markers"]],
      [("bar" if beat % 4 == 2 else "beat", 50 + 50 * beat) for beat in range(19)] + [("section", 0), ("section", 600)])

  def testABeatIsAShortGreyTickAndABarATallerWhiteOne(self):
    picture = readPicture(self.strip("0", "10")["file"])
    tickLane = (labels + waveform, rowHeight)
    short = rowHeight - songPictures.beatTickHeight
    self.assertEqual(self.column(picture, 100, *tickLane), [background] * (short - tickLane[0]) + [beatGrey] * 8)
    self.assertEqual(self.column(picture, 150, *tickLane), [barWhite] * ticks)
    self.assertEqual(self.column(picture, 125, *tickLane), [background] * ticks)

  def testTheWaveformStandsAtEachClicksColumnAndIsFlatBeforeIt(self):
    picture = readPicture(self.strip("0", "10")["file"])
    drawn = lambda x: [colour for colour in self.column(picture, x, labels, labels + waveform) if colour != background]
    # A click peaks at half of full scale, so it stands half the lane high; the thump under a bar's click adds to it.
    self.assertEqual([len(drawn(click)) for click in (50, 100, 200, 500, 900)], [47] * 5)
    self.assertEqual(len(drawn(150)), 59)
    self.assertEqual(set(drawn(50) + drawn(150)), {waveformBlue})
    self.assertEqual([len(drawn(before)) for before in (25, 49, 99, 149, 499, 975)], [0] * 6)

  def testASectionStartIsAYellowLineThroughTheWholeRow(self):
    picture = readPicture(self.strip("0", "10")["file"])
    self.assertEqual(self.column(picture, 600, 0, rowHeight), [sectionYellow] * rowHeight)
    self.assertEqual(self.column(picture, 0, labels, rowHeight), [sectionYellow] * (waveform + ticks))
    self.assertNotIn(sectionYellow, self.column(picture, 300, 0, rowHeight))

  def testRowsCutTheStretchIntoEqualPartsStackedDownThePicture(self):
    result = self.strip("0", "20", rows=4)
    picture = readPicture(result["file"])
    self.assertEqual((picture[0], picture[1], result["height"], result["rowHeight"]),
      (1000, 4 * rowHeight + 20, 4 * rowHeight + 20, rowHeight))
    self.assertEqual([(row["start"], row["end"]) for row in result["rows"]],
      [("0", "5"), ("5", "10"), ("10", "15"), ("15", "20")])
    self.assertEqual([marker for marker in result["rows"][2]["markers"] if marker["kind"] != "beat"],
      [{"kind": "bar", "time": "11.5", "x": 300}, {"kind": "bar", "time": "13.5", "x": 700}])
    thirdRowTicks = 2 * rowHeight + labels + waveform
    self.assertEqual(self.column(picture, 300, thirdRowTicks, 3 * rowHeight), [barWhite] * ticks)
    self.assertEqual(self.column(picture, 200, 2 * rowHeight + labels, 2 * rowHeight + labels + 1), [background])
    secondRow = [row for row in result["rows"] if row["row"] == 1][0]
    self.assertEqual([marker for marker in secondRow["markers"] if marker["kind"] == "section"],
      [{"kind": "section", "time": "6", "x": 200}])
    self.assertEqual(self.column(picture, 200, rowHeight, 2 * rowHeight), [sectionYellow] * rowHeight)

  def testTheWholeSongIsDrawnWhenNoStretchIsGiven(self):
    result = self.strip()
    self.assertEqual((os.path.basename(result["file"]), result["rows"][0]["start"], result["rows"][0]["end"],
      sum(marker["kind"] != "section" for marker in result["rows"][0]["markers"])),
      ("strip-0-20-1rowsw1000.png", "0", "20", 39))

  def testAStretchGivenWithHundredsOfDigitsIsDrawnIntoAFileNamedByItsHash(self):
    tiny = Fraction("0." + "0" * 400 + "1")
    result = self.strip(start=tiny, end=Fraction(10))
    self.assertEqual((os.path.basename(result["file"]), os.path.isfile(result["file"]), result["rows"][0]["start"]),
      (f"strip-{timeInName(tiny)}-10-1rowsw1000.png", True, "0." + "0" * 400 + "1"))
    self.assertEqual(len(timeInName(tiny)), 20)

  def testTheSoundDrawnIsCheckedToBeTheSamplesOfTheStretch(self):
    with self.assertRaises(MediaError) as raised:
      songPictures.checkShownSamples("[Parsed_ashowinfo_1 @ 0000] [info] n:0 pts:48000 pts_time:1 fmt:s16 channels:1 "
        "chlayout:mono rate:48000 nb_samples:4096 checksum:0 \n", [(48000, 96000)])
    self.assertEqual(str(raised.exception), "ffmpeg drew the samples [(48000, 4096)] (first sample, count) where "
      "[(48000, 48000)] were asked for")

  def testAStretchOutsideTheSongOrAPictureOutOfRangeIsRefused(self):
    for arguments, reason in ((("5", "25"), "the stretch 5 to 25 is not inside the song, which runs from 0 to 20"),
        (("5", "5"), "the stretch 5 to 5 is not inside the song, which runs from 0 to 20"),
        (("0", "10", 100), "a song strip is 200 to 8192 pixels wide and has 1 to 40 rows, got 100 and 1"),
        (("0", "10", 1000, 0), "a song strip is 200 to 8192 pixels wide and has 1 to 40 rows, got 1000 and 0")):
      with self.assertRaises(ProjectError) as raised:
        self.strip(*arguments)
      self.assertEqual(str(raised.exception), reason)


if __name__ == "__main__":
  unittest.main()
