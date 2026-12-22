import hashlib
import json
import os
import shutil
import tempfile
import unittest
from fractions import Fraction

from pydantic import ValidationError

from syntheticMedia import (frameBytes, h264, makeClickTrack, newRoots, pixelAt, readPicture, runFFmpeg,
  standardSources, tools, watchedTools)
from videoEdit import mediaCache, songMap, songPictures
from videoEdit.mediaTools import MediaError
from videoEdit.projectFiles import ProjectError, problemsOf


def setUpModule():
  global media, roots, steady, steadyBeats, waltz, waltzBeats, shift, shiftFirst, shiftSecond, shiftAccents
  media = tempfile.TemporaryDirectory()
  roots = newRoots(songs=media.name, standard=standardSources())
  # Clicks every half second from 0.5 s: 39 beats at 120 a minute, with a thump under beats 2, 6, 10, ...
  steadyBeats = [Fraction(1, 2) + Fraction(beat, 2) for beat in range(39)]
  steady = makeClickTrack(os.path.join(media.name, "steady.wav"), 48000, 20, steadyBeats, set(range(2, 39, 4)))
  # Clicks every 0.6 s from 0.9 s at another sample rate: 100 a minute, a thump under every third from beat 1.
  waltzBeats = [Fraction(9, 10) + Fraction(3 * beat, 5) for beat in range(38)]
  waltz = makeClickTrack(os.path.join(media.name, "waltz.wav"), 44100, 24, waltzBeats, set(range(1, 38, 3)))
  # 120 a minute in fours up to 14.5 s, then 80 a minute in threes from 15 s.
  shiftFirst = [Fraction(1, 2) + Fraction(beat, 2) for beat in range(29)]
  shiftSecond = [Fraction(15) + Fraction(3 * beat, 4) for beat in range(20)]
  shiftAccents = set(range(0, 29, 4)) | {29 + beat for beat in range(0, 20, 3)}
  shift = makeClickTrack(os.path.join(media.name, "shift.wav"), 48000, 30.5, shiftFirst + shiftSecond, shiftAccents)


def tearDownModule():
  media.cleanup()


def stretches(found):
  return [tuple(getattr(stretch, field) for field in type(stretch).model_fields) for stretch in found]


class SongTestCase(unittest.TestCase):
  def setUp(self):
    self.holder = tempfile.TemporaryDirectory()
    self.project = self.holder.name

  def tearDown(self):
    self.holder.cleanup()

  def songFile(self):
    with open(os.path.join(self.project, "song.json"), encoding="utf-8") as song:
      return json.load(song)

  def mapped(self, file, beatsPerBar, tempo=None):
    return songMap.mapSong(tools, roots, self.project, file, beatsPerBar, None if tempo is None else Fraction(tempo))

  def tracked(self, start, end, beatsPerBar, tempo):
    return songMap.trackSongRange(tools, roots, self.project, Fraction(start), None if end is None else Fraction(end),
      beatsPerBar, None if tempo is None else Fraction(tempo))[0]


class MapSongTests(SongTestCase):
  def testEveryClickIsABeatAtItsExactTime(self):
    song, _, _ = self.mapped(steady, 4)
    self.assertEqual(song.beats, steadyBeats)
    self.assertEqual(stretches(song.tempos), [(Fraction(0), Fraction(120))])

  def testBarsStartOnTheBeatsWithTheLowAccent(self):
    song, _, accents = self.mapped(steady, 4)
    self.assertEqual(stretches(song.bars), [(Fraction(3, 2), 4)])
    self.assertEqual(song.downbeats, steadyBeats[2::4])
    self.assertEqual(accents.index(max(accents)), 2)
    self.assertGreater(accents[2], 10 * max(accents[0], accents[1], accents[3]))

  def testASongAtAnotherSampleRateAndMetreIsMeasuredOnTheSameGrid(self):
    song, _, _ = self.mapped(waltz, 3)
    self.assertEqual(song.beats, waltzBeats)
    self.assertEqual((stretches(song.tempos), stretches(song.bars), song.measured.audio.sampleRate),
      ([(Fraction(0), Fraction(100))], [(Fraction(3, 2), 3)], 44100))

  def testABeatOnTheSongsFirstSampleAndOneJustBeforeItsEndAreFound(self):
    edgeBeats = [Fraction(beat, 2) for beat in range(41)]
    edges = makeClickTrack(os.path.join(media.name, "edges.wav"), 48000, 20.05, edgeBeats, set(range(0, 41, 4)))
    song, _, _ = self.mapped(edges, 4, tempo="120")
    self.assertEqual((song.beats[0], song.beats[-1], song.beats), (Fraction(0), Fraction(20), edgeBeats))

  def testTheClicksOwnTempoIsTheStrongestCandidate(self):
    _, candidates, _ = self.mapped(steady, 4)
    self.assertEqual(candidates[0]["beatsPerMinute"], 120.0)

  def testAGivenTempoIsTrackedAndRecorded(self):
    song, _, _ = self.mapped(steady, 4, tempo="60")
    self.assertEqual(stretches(song.tempos), [(Fraction(0), Fraction(60))])
    self.assertEqual([later - earlier for earlier, later in zip(song.beats, song.beats[1:])],
      [Fraction(1)] * (len(song.beats) - 1))
    self.assertTrue(set(song.beats) <= set(steadyBeats))

  def testTheMapIsWrittenAsExactTextWithTheSongNamedByRootAndPath(self):
    self.mapped(steady, 4)
    written = self.songFile()
    self.assertEqual(list(written), ["file", "measured", "tempos", "beats", "bars", "sections", "lyrics"])
    self.assertEqual((written["file"], written["tempos"], written["bars"], written["beats"][:4], written["beats"][-1],
      written["sections"], written["lyrics"]),
      ({"root": "songs", "path": "steady.wav"}, [{"start": "0", "beatsPerMinute": "120"}],
      [{"start": "1.5", "beatsPerBar": 4}], ["0.5", "1", "1.5", "2"], "19.5", [], []))
    self.assertEqual(written["measured"]["audio"], {"stream": 0, "codec": "pcm_s16le", "sampleRate": 48000,
      "channels": 1, "channelLayout": "unknown", "startTime": "0", "duration": "20"})
    with open(steady, "rb") as song:
      content = song.read()
    self.assertEqual((written["measured"]["identity"], written["measured"]["video"]),
      ({"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}, None))

  def testMappingTheSameSongAgainKeepsItsSectionsAndLyrics(self):
    self.mapped(steady, 4)
    songMap.changeSong(self.project, sections=[{"name": "intro", "start": "0", "end": "4.5"}],
      lyrics=[{"start": "5", "end": "7.25", "text": "one flame in the dark"}])
    self.mapped(steady, 2, tempo="60")
    written = self.songFile()
    self.assertEqual((written["bars"][0]["beatsPerBar"], written["tempos"], written["sections"], written["lyrics"]),
      (2, [{"start": "0", "beatsPerMinute": "60"}], [{"name": "intro", "start": "0", "end": "4.5"}],
      [{"start": "5", "end": "7.25", "text": "one flame in the dark"}]))

  def testASecondSongIsRefused(self):
    self.mapped(steady, 4)
    with self.assertRaises(ProjectError) as raised:
      self.mapped(waltz, 3)
    self.assertEqual(str(raised.exception), f"{os.path.join(self.project, 'song.json')} maps a file with other "
      "content (songs: steady.wav); a project has one song, so remove that map before mapping another")

  def testAFileWithoutSoundIsRefused(self):
    path = os.path.join(standardSources(), "ntsc.mp4")
    with self.assertRaises(MediaError) as raised:
      self.mapped(path, 4)
    self.assertEqual(str(raised.exception), f"{path} has no audio")
    self.assertFalse(os.path.exists(os.path.join(self.project, "song.json")))

  def testSilenceHasNoBeatsAndIsRefused(self):
    path = os.path.join(media.name, "silence.wav")
    runFFmpeg(["-f", "lavfi", "-i", "anullsrc=sample_rate=48000:channel_layout=mono", "-t", "6", path])
    with self.assertRaises(MediaError) as raised:
      self.mapped(path, 4)
    self.assertEqual(str(raised.exception), f"0 beats were found in {path} from 0, fewer than one bar of 4")
    self.assertFalse(os.path.exists(os.path.join(self.project, "song.json")))

  def testATempoOrBarOutOfRangeIsRefused(self):
    for beatsPerBar, tempo, reason in ((0, None, "beatsPerBar is at least 1, got 0"),
        (4, "20", "a tempo is 40 to 240 beats per minute, got 20"),
        (4, "480.5", "a tempo is 40 to 240 beats per minute, got 480.5")):
      with self.assertRaises(ProjectError) as raised:
        self.mapped(steady, beatsPerBar, tempo)
      self.assertEqual(str(raised.exception), reason)


class TempoChangeTests(SongTestCase):
  """The song of two tempos: tracked whole at the first, its second part is wrong until tracked on its own."""

  def setUp(self):
    super().setUp()
    self.whole, _, _ = self.mapped(shift, 4, tempo="120")

  def testTrackedWholeAtTheFirstTempoTheSecondPartIsNotItsClicks(self):
    self.assertEqual([beat for beat in self.whole.beats if beat < 15], shiftFirst)
    self.assertNotEqual([beat for beat in self.whole.beats if beat >= 15], shiftSecond)

  def testAStretchTrackedAtItsOwnTempoHasItsClicksAndLeavesTheRestAlone(self):
    song = self.tracked("14.75", None, 3, "80")
    self.assertEqual(song.beats, shiftFirst + shiftSecond)
    self.assertEqual(stretches(song.tempos), [(Fraction(0), Fraction(120)), (Fraction(59, 4), Fraction(80))])
    self.assertEqual(stretches(song.bars), [(Fraction(1, 2), 4), (Fraction(15), 3)])
    self.assertEqual(song.downbeats, shiftFirst[0::4] + shiftSecond[0::3])

  def testAStretchInTheMiddleLeavesTheBeatsAndBarLinesEitherSideOfItAsTheyWere(self):
    song = self.tracked("4.25", "10.25", 2, "120")
    outside = lambda times: [time for time in times if time < Fraction(17, 4) or Fraction(41, 4) <= time < 15]
    self.assertEqual(outside(song.beats), outside(shiftFirst))
    self.assertEqual(outside(song.downbeats), outside(self.whole.downbeats))
    self.assertEqual(stretches(song.tempos), [(Fraction(0), Fraction(120))])
    self.assertEqual(stretches(song.bars), [(Fraction(1, 2), 4), (Fraction(9, 2), 2), (Fraction(21, 2), 4)])

  def inside(self, song, start, end):
    return [beat for beat in song.beats if Fraction(start) <= beat < Fraction(end)]

  def testAStretchWithTheSameTempoEitherSideHasEveryBeatFromItsFirstToItsLast(self):
    song = self.tracked("4.25", "10.25", 2, "120")
    self.assertEqual(self.inside(song, "4.25", "10.25"), [Fraction(9, 2) + Fraction(beat, 2) for beat in range(12)])
    self.assertEqual(song.beats, shiftFirst + [beat for beat in self.whole.beats if beat >= 15])

  def testAStretchFromABeatToABeatHoldsTheFirstAndNotTheLast(self):
    song = self.tracked("4.5", "10", 2, "120")
    self.assertEqual(self.inside(song, "4.5", "10"), [Fraction(9, 2) + Fraction(beat, 2) for beat in range(11)])
    self.assertEqual(self.inside(song, "10", "10.25"), [Fraction(10)])

  def testAStretchThatStartsOnTheFirstBeatOfAnotherTempoHasThatBeat(self):
    song = self.tracked("15", None, 3, "80")
    self.assertEqual(song.beats, shiftFirst + shiftSecond)
    self.assertEqual((song.beats[29], song.beats[-1]), (Fraction(15), Fraction(117, 4)))

  def testAStretchThatEndsWhereAnotherTempoStartsHasItsLastBeat(self):
    song = self.tracked("10", "14.75", 4, "120")
    self.assertEqual(self.inside(song, "10", "14.75"), [Fraction(10) + Fraction(beat, 2) for beat in range(10)])

  def testATempoLeftOutIsEstimatedFromTheStretchAlone(self):
    song = self.tracked("14.75", None, 3, None)
    self.assertEqual(song.beats, shiftFirst + shiftSecond)
    self.assertEqual(stretches(song.tempos), [(Fraction(0), Fraction(120)), (Fraction(59, 4), Fraction(80))])

  def testAStretchOfASongAtAnotherSampleRateIsCutOnTheSongsOwnClock(self):
    for rate in (44100, 32000, 96000):
      song = makeClickTrack(os.path.join(media.name, f"shift{rate}.wav"), rate, 30.5, shiftFirst + shiftSecond,
        shiftAccents)
      with tempfile.TemporaryDirectory() as project:
        songMap.mapSong(tools, roots, project, song, 4, Fraction(120))
        tracked = songMap.trackSongRange(tools, roots, project, Fraction(59, 4), None, 3, Fraction(80))[0]
        self.assertEqual((tracked.measured.audio.sampleRate, tracked.beats), (rate, shiftFirst + shiftSecond))

  def testWhatAnotherCallRecordedWhileAStretchWasTrackedIsKept(self):
    sections = [{"name": "bridge", "start": "15", "end": "30"}]
    def meanwhile(program, arguments):
      if "-af" in arguments and "atrim" in arguments[arguments.index("-af") + 1]:
        songMap.changeSong(self.project, sections=sections)
    song = songMap.trackSongRange(watchedTools([], meanwhile), roots, self.project, Fraction(59, 4), None, 3,
      Fraction(80))[0]
    self.assertEqual((song.beats, self.songFile()["sections"]), (shiftFirst + shiftSecond, sections))

  def testTheChangedMapIsWrittenWithBothTempos(self):
    self.tracked("14.75", None, 3, "80")
    written = self.songFile()
    self.assertEqual((written["tempos"], written["bars"]), ([{"start": "0", "beatsPerMinute": "120"},
      {"start": "14.75", "beatsPerMinute": "80"}], [{"start": "0.5", "beatsPerBar": 4}, {"start": "15", "beatsPerBar": 3}]))

  def testAStretchOffTheGridOrOutsideTheSongIsRefused(self):
    for start, end, reason in (("14.755", None, "the start of a tracked stretch must fall on the 10 ms grid the beats "
        "are measured on, got 14.755"), ("14.75", "20.001", "the end of a tracked stretch must fall on the 10 ms grid "
        "the beats are measured on, got 20.001"), ("20", "10", "the stretch 20 to 10 is not inside the song, which runs "
        "from 0 to 30.5"), ("14.75", "31", "the stretch 14.75 to 31 is not inside the song, which runs from 0 to 30.5")):
      with self.assertRaises(ProjectError) as raised:
        self.tracked(start, end, 3, "80")
      self.assertEqual(str(raised.exception), reason)

  def testASongFileWithANewModifiedTimeAndTheSameContentIsStillTheSong(self):
    copy = os.path.join(media.name, "shiftTouched.wav")
    shutil.copyfile(shift, copy)
    with tempfile.TemporaryDirectory() as project:
      songMap.mapSong(tools, roots, project, copy, 4, Fraction(120))
      songMap.changeSong(project, bars=[{"start": "1", "beatsPerBar": 3}, {"start": "7", "beatsPerBar": 4}])
      before = mediaCache.stampOf(copy)
      with open(copy, "rb") as song:
        content = song.read()
      while mediaCache.stampOf(copy) == before:
        with open(copy, "wb") as song:
          song.write(content)
      strip = songPictures.songStrip(tools, roots, project, None, Fraction(10), 1000, 1)
      tracked = songMap.trackSongRange(tools, roots, project, Fraction(59, 4), None, 3, Fraction(80))[0]
    self.assertEqual([marker["time"] for marker in strip["rows"][0]["markers"] if marker["kind"] == "bar"],
      ["1", "2.5", "4", "5.5", "7", "9"])
    self.assertEqual(stretches(tracked.bars), [(Fraction(1), 3), (Fraction(7), 4), (Fraction(15), 3)])

  def testASongFileWithOtherContentIsRefusedWithBothHashes(self):
    copy = os.path.join(media.name, "shiftChanged.wav")
    shutil.copyfile(shift, copy)
    with tempfile.TemporaryDirectory() as project:
      mapped = songMap.mapSong(tools, roots, project, copy, 4, Fraction(120))[0].measured.identity
      shutil.copyfile(steady, copy)
      with open(steady, "rb") as song:
        other = song.read()
      with self.assertRaises(ProjectError) as raised:
        songMap.trackSongRange(tools, roots, project, Fraction(59, 4), None, 3, Fraction(80))
    self.assertEqual(str(raised.exception), f"{copy} does not hold what was logged as the song: that had the SHA-256 "
      f"{mapped.sha256} and {mapped.size} bytes, and this has {hashlib.sha256(other).hexdigest()} and {len(other)} "
      "bytes; put the mapped file back, or remove song.json and map this one")


class SongInAVideoFileTests(SongTestCase):
  """Clicks every half second from 0.5 s of the sound, in a file whose picture starts half a second before the
  sound does, and beside a second sound with clicks from 0.25 s."""

  @classmethod
  def setUpClass(cls):
    cls.beats = [Fraction(1, 2) + Fraction(beat, 2) for beat in range(19)]
    cls.otherBeats = [Fraction(1, 4) + Fraction(beat, 2) for beat in range(19)]
    clicks = makeClickTrack(os.path.join(media.name, "videoClicks.wav"), 48000, 10, cls.beats, set(range(0, 19, 4)))
    others = makeClickTrack(os.path.join(media.name, "otherClicks.wav"), 48000, 10, cls.otherBeats, set(range(0, 19, 4)))
    frames = b"".join(frameBytes(5, frameNumber) for frameNumber in range(60))
    picture = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "192x108", "-r", "30", "-i", "-"]
    cls.late = os.path.join(media.name, "musicVideo.mkv")
    runFFmpeg([*picture, "-itsoffset", "0.5", "-i", clicks, *h264, "-c:a", "pcm_s16le", cls.late], frames)
    cls.two = os.path.join(media.name, "twoSounds.mkv")
    runFFmpeg([*picture, "-i", clicks, "-i", others, "-map", "0:v", "-map", "1:a", "-map", "2:a", *h264, "-c:a",
      "pcm_s16le", "-metadata:s:a:0", "title=band", "-metadata:s:a:1", "title=room", cls.two], frames)

  def testOnlyTheSoundIsMeasuredAndSongTimeCountsFromItsFirstSample(self):
    song, _, _ = self.mapped(self.late, 4, tempo="120")
    self.assertEqual((song.measured.video, song.measured.audio.stream, song.measured.audio.startTime,
      song.measured.audio.duration, song.beats), (None, 1, Fraction(1, 2), Fraction(10), self.beats))

  def testAStretchIsTrackedAtItsPlaceInTheSoundWhateverTheSoundsStartInTheFile(self):
    self.mapped(self.late, 4, tempo="120")
    song = self.tracked("4.25", "8.25", 4, "120")
    self.assertEqual(song.beats, self.beats)

  def testTheStripDrawsEachClickAtItsSongTime(self):
    self.mapped(self.late, 4, tempo="120")
    result = songPictures.songStrip(tools, roots, self.project, Fraction(0), Fraction(10), 1000, 1)
    picture = readPicture(result["file"])
    lane = range(songPictures.labelLaneHeight, songPictures.labelLaneHeight + songPictures.waveformHeight)
    drawn = lambda x: sum(pixelAt(picture, x, y) != (0, 0, 0) for y in lane)
    self.assertEqual([marker["x"] for marker in result["rows"][0]["markers"]], [50 + 50 * beat for beat in range(19)])
    self.assertEqual([drawn(x) > 40 for x in (50, 100, 500, 950)], [True] * 4)
    self.assertEqual([drawn(x) for x in (25, 49, 99, 975)], [0] * 4)

  def testAFileWithTwoSoundsIsRefusedUntilOneIsNamed(self):
    with self.assertRaises(MediaError) as raised:
      self.mapped(self.two, 4, tempo="120")
    self.assertEqual(str(raised.exception), f"{self.two} has 2 audio streams (stream 1 pcm_s16le \"band\", stream 2 "
      "pcm_s16le \"room\"); name the one to use as audioStream")

  def testTheNamedSoundIsTheSong(self):
    song = songMap.mapSong(tools, roots, self.project, self.two, 4, Fraction(120), 2)[0]
    self.assertEqual((song.measured.audio.stream, song.beats), (2, self.otherBeats))
    with self.assertRaises(MediaError) as raised:
      songMap.mapSong(tools, roots, self.project, self.two, 4, Fraction(120), 0)
    self.assertEqual(str(raised.exception), f"{self.two} has no audio stream 0; its audio streams are: stream 1 "
      "pcm_s16le \"band\", stream 2 pcm_s16le \"room\"")


class ChangeSongTests(SongTestCase):
  @classmethod
  def setUpClass(cls):
    cls.mappedProject = tempfile.TemporaryDirectory()
    songMap.mapSong(tools, roots, cls.mappedProject.name, steady, 4, None)

  @classmethod
  def tearDownClass(cls):
    cls.mappedProject.cleanup()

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
    song = songMap.changeSong(self.project, bars=[{"start": "1", "beatsPerBar": 3}])
    self.assertEqual(song.downbeats, steadyBeats[1::3])
    self.assertEqual(self.songFile(), {**before, "bars": [{"start": "1", "beatsPerBar": 3}]})

  def testABarOfAnotherLengthIsAStretchOfItsOwn(self):
    song = songMap.changeSong(self.project, bars=[{"start": "0.5", "beatsPerBar": 4}, {"start": "4.5", "beatsPerBar": 2},
      {"start": "5.5", "beatsPerBar": 4}])
    self.assertEqual(song.downbeats[:6], [Fraction(1, 2), Fraction(5, 2), Fraction(9, 2), Fraction(11, 2),
      Fraction(15, 2), Fraction(19, 2)])

  def testBeatsBeforeTheFirstBarStretchStartNoBar(self):
    song = songMap.changeSong(self.project, bars=[{"start": "3", "beatsPerBar": 4}])
    self.assertEqual(song.downbeats[0], Fraction(3))

  def testABarStretchMustStartOnABeat(self):
    self.assertEqual(self.refusal(bars=[{"start": "1.25", "beatsPerBar": 4}]), "value: Value error, a bar stretch "
      "starts on a beat; there is no beat at 1.25")

  def testBarStretchesMustRiseAndHaveAtLeastOneBeat(self):
    self.assertEqual(self.refusal(bars=[{"start": "4", "beatsPerBar": 4}, {"start": "2", "beatsPerBar": 3}]),
      "value: Value error, bar stretches must rise; 2 follows 4")
    self.assertEqual(self.refusal(bars=[{"start": "4", "beatsPerBar": 0}]),
      "value: Value error, beatsPerBar is at least 1, got 0")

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

  def testAMapInTheShapeWithOneTempoAndOneBarLengthIsRefusedWhenRead(self):
    path = os.path.join(self.project, "song.json")
    edited = self.songFile()
    del edited["tempos"], edited["bars"]
    edited.update(tempo="120", beatsPerBar=4, firstDownbeat=2)
    with open(path, "w", encoding="utf-8") as song:
      json.dump(edited, song)
    with self.assertRaises(ProjectError) as raised:
      songMap.loadSong(self.project)
    self.assertEqual(str(raised.exception), f"{path} is not valid: tempo: Extra inputs are not permitted; "
      "beatsPerBar: Extra inputs are not permitted; firstDownbeat: Extra inputs are not permitted; tempos: Field "
      "required; bars: Field required")


if __name__ == "__main__":
  unittest.main()
