import json
import os
import shutil
import tempfile
import unittest
from fractions import Fraction

from pydantic import ValidationError

from syntheticMedia import makeClickTrack, runFFmpeg, standardSources, tools
from videoEdit import songMap
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, problemsOf


class SongTestCase(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.media = tempfile.TemporaryDirectory()
    # Clicks every half second from 0.5 s: 39 beats at 120 a minute, with a thump under beats 2, 6, 10, ...
    cls.steadyBeats = [Fraction(1, 2) + Fraction(beat, 2) for beat in range(39)]
    cls.steady = makeClickTrack(os.path.join(cls.media.name, "steady.wav"), 48000, 20, cls.steadyBeats,
      set(range(2, 39, 4)))
    # Clicks every 0.6 s from 0.9 s at another sample rate: 100 a minute, a thump under every third from beat 1.
    cls.waltzBeats = [Fraction(9, 10) + Fraction(3 * beat, 5) for beat in range(38)]
    cls.waltz = makeClickTrack(os.path.join(cls.media.name, "waltz.wav"), 44100, 24, cls.waltzBeats,
      set(range(1, 38, 3)))

  @classmethod
  def tearDownClass(cls):
    cls.media.cleanup()

  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.project = self.holder.name

  def tearDown(self):
    self.holder.cleanup()

  def songFile(self):
    with open(os.path.join(self.project, "song.json"), encoding="utf-8") as song:
      return json.load(song)

  def mapped(self, file, beatsPerBar, tempo=None):
    return songMap.mapSong(tools, self.project, file, beatsPerBar, None if tempo is None else Fraction(tempo))


class MapSongTests(SongTestCase):
  def testEveryClickIsABeatAtItsExactTime(self):
    song, _, _ = self.mapped(self.steady, 4)
    self.assertEqual(song.beats, self.steadyBeats)
    self.assertEqual(song.tempo, Fraction(120))

  def testTheBarStartsOnTheBeatsWithTheLowAccent(self):
    song, _, accents = self.mapped(self.steady, 4)
    self.assertEqual(song.firstDownbeat, 2)
    self.assertEqual(song.downbeats, self.steadyBeats[2::4])
    self.assertEqual(accents.index(max(accents)), 2)
    self.assertGreater(accents[2], 10 * max(accents[0], accents[1], accents[3]))

  def testASongAtAnotherSampleRateAndMetreIsMeasuredOnTheSameGrid(self):
    song, _, _ = self.mapped(self.waltz, 3)
    self.assertEqual(song.beats, self.waltzBeats)
    self.assertEqual((song.tempo, song.firstDownbeat, song.measured.audio.sampleRate), (Fraction(100), 1, 44100))

  def testTheClicksOwnTempoIsTheStrongestCandidate(self):
    _, candidates, _ = self.mapped(self.steady, 4)
    self.assertEqual(candidates[0]["beatsPerMinute"], 120.0)

  def testAGivenTempoIsTrackedAndRecorded(self):
    song, _, _ = self.mapped(self.steady, 4, tempo="60")
    self.assertEqual(song.tempo, Fraction(60))
    self.assertEqual([later - earlier for earlier, later in zip(song.beats, song.beats[1:])],
      [Fraction(1)] * (len(song.beats) - 1))
    self.assertTrue(set(song.beats) <= set(self.steadyBeats))

  def testTheMapIsWrittenAsExactTextWithTheSongsFacts(self):
    self.mapped(self.steady, 4)
    written = self.songFile()
    self.assertEqual(list(written), ["file", "measured", "tempo", "beatsPerBar", "firstDownbeat", "beats", "sections",
      "lyrics"])
    self.assertEqual((written["file"], written["tempo"], written["beatsPerBar"], written["firstDownbeat"],
      written["beats"][:4], written["beats"][-1], written["sections"], written["lyrics"]),
      (self.steady.replace("\\", "/"), "120", 4, 2, ["0.5", "1", "1.5", "2"], "19.5", [], []))
    self.assertEqual(written["measured"]["audio"], {"codec": "pcm_s16le", "sampleRate": 48000, "channels": 1,
      "channelLayout": "unknown", "startTime": "0", "duration": "20"})

  def testMappingTheSameSongAgainKeepsItsSectionsAndLyrics(self):
    self.mapped(self.steady, 4)
    songMap.changeSong(self.project, sections=[{"name": "intro", "start": "0", "end": "4.5"}],
      lyrics=[{"start": "5", "end": "7.25", "text": "one flame in the dark"}])
    self.mapped(self.steady, 2, tempo="60")
    written = self.songFile()
    self.assertEqual((written["beatsPerBar"], written["tempo"], written["sections"], written["lyrics"]),
      (2, "60", [{"name": "intro", "start": "0", "end": "4.5"}],
      [{"start": "5", "end": "7.25", "text": "one flame in the dark"}]))

  def testASecondSongIsRefused(self):
    self.mapped(self.steady, 4)
    with self.assertRaises(ProjectError) as raised:
      self.mapped(self.waltz, 3)
    self.assertEqual(str(raised.exception), f"{os.path.join(self.project, 'song.json')} maps a different file "
      f"({self.steady.replace(chr(92), '/')}); a project has one song, so remove that map before mapping another")

  def testAFileWithoutSoundIsRefused(self):
    path = os.path.join(standardSources(), "ntsc.mp4")
    with self.assertRaises(MediaError) as raised:
      self.mapped(path, 4)
    self.assertEqual(str(raised.exception), f"{path} has no audio")

  def testSilenceHasNoBeatsAndIsRefused(self):
    path = os.path.join(self.media.name, "silence.wav")
    runFFmpeg(["-f", "lavfi", "-i", "anullsrc=sample_rate=48000:channel_layout=mono", "-t", "6", path])
    with self.assertRaises(MediaError) as raised:
      self.mapped(path, 4)
    self.assertEqual(str(raised.exception), f"0 beats were found in {path}, fewer than one bar of 4")
    self.assertFalse(os.path.exists(os.path.join(self.project, "song.json")))

  def testATempoOrBarOutOfRangeIsRefused(self):
    for beatsPerBar, tempo, reason in ((0, None, "beatsPerBar is at least 1, got 0"),
        (4, "20", "a tempo is 40 to 240 beats per minute, got 20"),
        (4, "480.5", "a tempo is 40 to 240 beats per minute, got 480.5")):
      with self.assertRaises(ProjectError) as raised:
        self.mapped(self.steady, beatsPerBar, tempo)
      self.assertEqual(str(raised.exception), reason)


class ChangeSongTests(SongTestCase):
  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    cls.mappedProject = tempfile.TemporaryDirectory()
    songMap.mapSong(tools, cls.mappedProject.name, cls.steady, 4, None)

  @classmethod
  def tearDownClass(cls):
    cls.mappedProject.cleanup()
    super().tearDownClass()

  def setUp(self):
    super().setUp()
    shutil.copyfile(os.path.join(self.mappedProject.name, "song.json"), os.path.join(self.project, "song.json"))

  def refusal(self, **changes):
    before = self.songFile()
    with self.assertRaises(ValidationError) as raised:
      songMap.changeSong(self.project, **changes)
    self.assertEqual(self.songFile(), before)
    return problemsOf(raised.exception)

  def testBarsCanBeMovedWithoutTouchingTheBeats(self):
    before = self.songFile()
    song = songMap.changeSong(self.project, beatsPerBar=3, firstDownbeat=1)
    self.assertEqual(song.downbeats, self.steadyBeats[1::3])
    self.assertEqual(self.songFile(), {**before, "beatsPerBar": 3, "firstDownbeat": 1})

  def testAFirstDownbeatBeyondTheFirstBarIsRefused(self):
    self.assertEqual(self.refusal(firstDownbeat=4), "value: Value error, firstDownbeat is the number of the first beat "
      "that starts a bar, 0 to 3, got 4")

  def testSectionsMustBeOrderedApartAndInsideTheSong(self):
    for sections, bad in (
        ([{"name": "a", "start": "0", "end": "5"}, {"name": "b", "start": "4.5", "end": "9"}], "4.5 to 9"),
        ([{"name": "a", "start": "5", "end": "5"}], "5 to 5"),
        ([{"name": "a", "start": "12", "end": "20.01"}], "12 to 20.01")):
      self.assertEqual(self.refusal(sections=sections), f"value: Value error, the section from {bad} must start before "
        "it ends, follow the one before it without overlap, and lie inside the song, which runs from 0 to 20")

  def testATimeGivenAsANumberIsRefused(self):
    self.assertEqual(self.refusal(lyrics=[{"start": 5, "end": "6", "text": "x"}]), "lyrics.0.start: Value error, a time "
      "is text holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got 5")

  def testAnUnknownFieldIsRefused(self):
    self.assertEqual(self.refusal(sections=[{"name": "a", "start": "0", "end": "5", "colour": "red"}]),
      "sections.0.colour: Extra inputs are not permitted")

  def testAMapEditedSoItsBeatsFallIsRefusedWhenRead(self):
    path = os.path.join(self.project, "song.json")
    edited = self.songFile()
    edited["beats"][3] = "1.25"
    with open(path, "w", encoding="utf-8") as song:
      json.dump(edited, song)
    with self.assertRaises(ProjectError) as raised:
      songMap.loadSong(self.project)
    self.assertEqual(str(raised.exception), f"{path} is not valid: value: Value error, beats must rise; 1.25 follows 1.5")


if __name__ == "__main__":
  unittest.main()
