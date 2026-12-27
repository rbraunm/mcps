"""The mix as samples: where a sound starts, its gain, fades and crossfades, a picture shot's own sound, the song
ducking, loudness, what the checks find, and the picture of the mix. The sources are 16-bit sound whose every
sample is known: ramps, whose sample k is (k mod 20000) - 10000 of 32768, and steady levels."""
import json
import os
import struct
import unittest
import wave
from fractions import Fraction

import numpy

from layerCut import timelineOf
from syntheticMedia import layerProject, makeSoundVideo, pixelAt, readPicture, roots, runFFmpeg, soundOf, tools
from testServer import ServerTestCase
from videoEdit import cutReview, cutSound, songMap, sourceLibrary, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, createTimeline, loadTimeline

ramp = lambda count: [(k % 20000) - 10000 for k in range(count)]


def writeSound(path, rate, *sides):
  """A 16-bit WAV of whole sample values, one list a channel."""
  with wave.open(path, "wb") as track:
    track.setnchannels(len(sides))
    track.setsampwidth(2)
    track.setframerate(rate)
    track.writeframes(struct.pack(f"<{len(sides) * len(sides[0])}h", *(value for together in zip(*sides) for value in together)))
  return path


def setUpModule():
  global holder
  holder, _ = layerProject(roots, plain="plain.mp4", mute="coarse.mov")
  media = os.path.join(holder.name, "media")
  made = {"ramp": writeSound(os.path.join(media, "ramp.wav"), 48000, ramp(96000)),
    "ramp44": writeSound(os.path.join(media, "ramp44.wav"), 44100, ramp(132300)),
    "half": writeSound(os.path.join(media, "half.wav"), 48000, [16384] * 96000),
    "quarter": writeSound(os.path.join(media, "quarter.wav"), 48000, [8192] * 96000),
    "loud": writeSound(os.path.join(media, "loud.wav"), 48000, [24576] * 96000),
    "zero": writeSound(os.path.join(media, "zero.wav"), 48000, [0] * 48000),
    "sides": writeSound(os.path.join(media, "sides.wav"), 48000, [8192] * 48000, [16384] * 48000),
    "sine": writeSound(os.path.join(media, "sine.wav"), 48000,
      [round(3276.8 * numpy.sin(2 * numpy.pi * 1000 * k / 48000)) for k in range(480000)]),
    "sung": makeSoundVideo(os.path.join(media, "sung.mkv"), 26, 60, "30", [value / 32767 for value in ramp(96000)])}
  made["six"] = os.path.join(media, "six.wav")
  runFFmpeg(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=5.1", "-t", "1", made["six"]])
  for name, path in made.items():
    sourceLibrary.logSource(tools, roots, holder.name, path, name, False)
  writeSound(os.path.join(holder.name, "quiet44.wav"), 44100, [0] * (44100 * 12))
  writeSound(os.path.join(holder.name, "steady.wav"), 48000, [16384] * (48000 * 4))


def tearDownModule():
  holder.cleanup()


class SoundTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)
  frameRate = "30"

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def timeline(self, songStart=0):
    self.name = timelineOf(self)
    createTimeline(self.project, self.name, Fraction(self.frameRate), 192, 108, songStart)
    self.edit(lambda cut: edits.addTrack(edits.addTrack(edits.addTrack(cut, "V1"), "A1", "sound"), "A2", "sound"))

  def edit(self, operation):
    return self.context().editTimeline(self.name, operation)

  def place(self, track, start, length, source, sourceIn="0"):
    self.edit(lambda cut: edits.placeShot(cut, track, start, length, edits.newTake("a", source, Fraction(sourceIn), False),
      Fraction(1), "place", "track"))

  def mixed(self, first=None, end=None):
    cut = loadTimeline(self.project, self.name)
    renderer = CutRenderer(self.context(), cut)
    song = renderer.checkedSong(False)
    first, end = cut.stretch(first, end)
    return renderer.mix.mixed(first, end, None if song is None else song[1])

  def refusal(self, action):
    with self.assertRaises(Exception) as raised:
      action()
    return str(raised.exception)

  def assertLevels(self, found, wanted):
    """Levels of sound, alike to the last digits single precision holds."""
    numpy.testing.assert_allclose(numpy.asarray(found, dtype=numpy.float64), numpy.asarray(wanted, dtype=numpy.float64),
      rtol=2e-7, atol=1e-9)


class PlacementTests(SoundTestCase):
  """The song is silence at 44.1 kHz, so the mix runs at that rate, and the cut at 24 frames a second: 1837.5
  samples a frame."""
  frameRate = "24"

  @classmethod
  def setUpClass(cls):
    songMap.setSong(tools, roots, holder.name, os.path.join(holder.name, "quiet44.wav"), True)

  def testASoundStartsOnTheSampleItsShotsFirstFrameStartsOn(self):
    self.timeline()
    self.place("A1", 31, 20, "ramp44", "0.1")
    whole = self.mixed()
    # Frame 31 starts 56962.5 samples into the song, on sample 56962; the source's time 0.1 is its sample 4410.
    self.assertEqual((whole.rate, whole.start, len(whole.total), float(numpy.abs(whole.total[:56962]).max())),
      (44100, 0, 51 * 3675 // 2, 0.0))
    played = whole.total[56962:]
    self.assertLevels(played[:, 0], [value / 32768 for value in ramp(132300)[4410:4410 + len(played)]])
    self.assertEqual(numpy.array_equal(played[:, 0], played[:, 1]), True)

  def testASongStartThatFallsBetweenSamplesMovesEverySoundWithTheSong(self):
    self.timeline(songStart=7)
    self.place("A1", 31, 20, "ramp44")
    whole = self.mixed()
    # Frame 0 starts on sample -12863 of the song, frame 31 on sample 44100: 56963 samples into the cut.
    self.assertEqual((whole.start, float(numpy.abs(whole.total[:56963]).max())), (-12863, 0.0))
    self.assertLevels(whole.total[56963:56963 + 1000, 0], [value / 32768 for value in ramp(1000)])

  def testAStretchMixedAloneHoldsTheSamplesTheWholeMixHoldsThere(self):
    self.timeline()
    self.place("A1", 31, 20, "ramp44", "0.1")
    self.edit(lambda cut: edits.setSound(cut, 1, None, None, Fraction(-6), 3, 5))
    whole, part = self.mixed(), self.mixed(35, 48)
    self.assertEqual((part.start, len(part.total)), (64312, 88200 - 64312))
    self.assertEqual(numpy.array_equal(part.total, whole.total[64312:88200]), True)

  def testSoundOfAnotherRateIsBroughtToTheMixsAndOfTwoChannelsKeepsItsSides(self):
    self.timeline()
    self.place("A1", 0, 12, "half")
    self.place("A2", 24, 12, "sides")
    whole = self.mixed()
    # 48 kHz sound in a mix at 44.1 kHz: a steady level stays that level away from its ends.
    self.assertLess(float(numpy.abs(whole.total[2000:20000] - 0.5).max()), 1e-4)
    self.assertLess(float(numpy.abs(whole.total[46100:64000] - [0.25, 0.5]).max()), 1e-4)

  def testSoundOfMoreThanTwoChannelsAndASourceWithoutSoundAreRefusedOnASoundTrack(self):
    self.timeline()
    self.assertEqual(self.refusal(lambda: self.place("A1", 0, 12, "six")), "the sound of six has 6 channels (5.1); the mix "
      "takes sound of one channel, which it lays on both sides, or of two")
    self.assertEqual(self.refusal(lambda: self.place("A1", 0, 12, "mute")), "take a of shot 1 uses mute, which has no "
      "sound")
    self.assertEqual(self.refusal(lambda: self.place("A1", 0, 80, "ramp44", "0.5")), "take a of shot 1 needs the sound of "
      "ramp44 from 0.5 to 23/6, and it runs from 0 to 3")


class LevelTests(SoundTestCase):
  """Without a song the mix runs at 48 kHz; at 30 frames a second a frame is 1600 samples."""

  @classmethod
  def setUpClass(cls):
    if os.path.exists(songMap.songPath(holder.name)):
      os.remove(songMap.songPath(holder.name))

  def testAGainIsDecibelsAndAShotsAndItsTracksAddUp(self):
    self.timeline()
    self.place("A1", 0, 10, "half")
    self.edit(lambda cut: edits.setSound(edits.setSound(cut, 1, None, None, Fraction(-20), None, None), None, "A1", None,
      Fraction(-20), None, None))
    whole = self.mixed()
    self.assertEqual((whole.rate, len(whole.total)), (48000, 16000))
    self.assertLevels(whole.total[[0, 8000, 15999], 0], [0.005] * 3)

  def testAKeyframedGainGoesEvenlyInDecibelsBetweenTheSamplesItsFramesStartOn(self):
    self.timeline()
    self.place("A1", 0, 10, "half")
    for frame, level in ((0, 0), (2, -20)):
      self.edit(lambda cut: edits.setKeyframe(cut, 1, None, "gain", frame, Fraction(level), "linear", None))
    whole = self.mixed()
    self.assertLevels(whole.total[[0, 800, 1600, 3200, 9000], 0],
      [0.5 * 10 ** (decibels / 20) for decibels in (0, -5, -10, -20, -20)])

  def testFadesRiseFromSilenceAtTheFirstSampleAndFallToItAtTheEnd(self):
    self.timeline()
    self.place("A1", 5, 10, "half")
    self.edit(lambda cut: edits.setSound(cut, 1, None, None, None, 2, 1))
    played = self.mixed().total[8000:, 0]
    self.assertLevels(played[[0, 1, 1600, 3200, 10000, 14400, 15200, 15999]],
      [0, 0.5 / 3200, 0.25, 0.5, 0.5, 0.5, 0.25, 0.5 / 1600])
    self.assertIn("shot 1 is 10 frames long, and its sound fades in over 6 and out over 5; the two fades lie inside the "
      "shot, one after the other", self.refusal(lambda: self.edit(lambda cut: edits.setSound(cut, 1, None, None, None, 6, 5))))

  def testACrossfadeHoldsThePowerOfTheTwoSounds(self):
    self.timeline()
    self.place("A1", 0, 10, "half")
    self.place("A1", 10, 10, "quarter", "0.5")
    self.edit(lambda cut: edits.setTransition(cut, 2, "crossfade", 4, "centred", "linear", None, None, None, None))
    whole = self.mixed()
    rows = {voice.entry.shot: (voice.first, voice.end) for voice in whole.voices}
    # The transition lies on frames 8 to 11, samples 12800 to 19199; each sound goes on over all of it.
    self.assertEqual(rows, {1: (0, 19200), 2: (12800, 32000)})
    self.assertLevels(whole.total[[0, 12799, 16000, 19200, 31999], 0],
      [0.5, 0.5, 0.75 * 0.5 ** 0.5, 0.25, 0.25])
    share = numpy.arange(6400) / 6400
    self.assertLevels(whole.total[12800:19200, 0], 0.5 * numpy.sqrt(1 - share) + 0.25 * numpy.sqrt(share))

  def testTheSoundsKeyChangesWithWhatIsHeardAndNotWithThePicture(self):
    self.timeline()
    self.place("V1", 0, 20, "sung", "1/3")
    self.place("A1", 0, 10, "half")
    key = lambda: CutRenderer(self.context(), loadTimeline(self.project, self.name)).soundKey(0, 20)
    first = key()
    self.edit(lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 30)))
    slipped = key()
    self.edit(lambda cut: edits.setSound(cut, 2, None, None, Fraction(-1), None, None))
    quieter = key()
    self.edit(lambda cut: edits.setSound(cut, 1, None, True, None, None, None))
    withOwn = key()
    self.edit(lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 30)))
    self.assertEqual((first == slipped, slipped == quieter, quieter == withOwn, withOwn == key()), (True, False, False, False))

  def testAPictureShotsOwnSoundIsOffUntilTurnedOnAndThenFollowsItsPicture(self):
    self.timeline()
    self.place("V1", 5, 20, "sung", "1/3")
    self.assertEqual(float(numpy.abs(self.mixed().total).max()), 0.0)
    self.edit(lambda cut: edits.setSound(cut, 1, None, True, None, None, None))
    whole = self.mixed()
    # The shot's first frame shows the source's time 1/3, sample 16000 of its sound, and starts on sample 8000.
    self.assertLevels(whole.total[8000:40000, 0], [value / 32768 for value in ramp(96000)[16000:48000]])
    self.assertEqual((float(numpy.abs(whole.total[:8000]).max()), [voice.row for voice in whole.voices]),
      (0.0, ["V1 (own sound)"]))
    # A trim of the head moves the picture's place in its source and the sound's with it.
    self.edit(lambda cut: edits.trimShot(cut, 1, "start", 3, "trim", "track"))
    self.assertLevels(self.mixed().total[12800:14000, 0], [value / 32768 for value in ramp(96000)[20800:22000]])

  def testSoundIsRefusedForAShotThatDoesNotPlayAtSpeedOne(self):
    self.timeline()
    self.place("V1", 0, 20, "sung")
    self.edit(lambda cut: edits.setSound(cut, 1, None, True, None, None, None))
    refused = self.refusal(lambda: self.edit(lambda cut: edits.setShotSpeed(cut, 1, Fraction(1, 2), None)))
    self.assertIn("shot 1 has its sound on and does not simply play at speed 1: sound follows its picture sample for "
      "sample, and at another speed it would change its pitch or have to be stretched, backwards it would play "
      "backwards, and a held picture has none; turn the sound off (setSound), or place the clip's sound as a shot of "
      "its own on a sound track", refused)
    # A freeze leaves the held frames silent and the sound going on after them.
    self.edit(lambda cut: edits.freezeFrame(cut, 1, 10, 5, "track"))
    whole = self.mixed()
    self.assertEqual(([entry.sound is not None for entry in loadTimeline(self.project, self.name).tracks[0].entries],
      float(numpy.abs(whole.total[16000:24000]).max())), ([True, False, True], 0.0))
    self.assertLevels(whole.total[24000:25000, 0], [value / 32768 for value in ramp(96000)[16000:17000]])


class SongTests(SoundTestCase):
  """The song is a steady level of a half at 48 kHz."""

  @classmethod
  def setUpClass(cls):
    songMap.setSong(tools, roots, holder.name, os.path.join(holder.name, "steady.wav"), True)

  def testTheSongDucksUnderTheShotsOfTheTracksNamedByTheStatedRule(self):
    self.timeline()
    self.place("V1", 0, 60, "plain")
    self.place("A1", 20, 10, "quarter")
    self.place("A2", 40, 5, "quarter")
    self.edit(lambda cut: edits.setMix(cut, Fraction(-6), ["A1"], Fraction(12), 2, 4, None, None))
    whole = self.mixed()
    level = lambda decibels: 10 ** ((-6 - decibels) / 20)
    # Down by 12 decibels from the shot's first sample to its last; falling over the two frames before, rising over
    # the four after; and not under the shot of the other track.
    self.assertLevels(whole.songLevel[[0, 28800, 30400, 32000, 47999, 48000, 51200, 54400, 64000, 70000]],
      [level(0), level(0), level(6), level(12), level(12), level(12), level(6), level(0), level(0), level(0)])
    self.assertLevels(whole.total[[0, 32000, 64000], 0], [0.5 * level(0), 0.5 * level(12) + 0.25, 0.5 * level(0) + 0.25])
    self.assertIn("the song ducks under the tracks ['A9'], and the timeline's tracks are ['V1', 'A1', 'A2']",
      self.refusal(lambda: self.edit(lambda cut: edits.setMix(cut, None, ["A9"], None, None, None, None, None))))

  def testTheSongsGainIsAKeyframedValueOfTheTimeline(self):
    self.timeline()
    self.place("V1", 0, 30, "plain")
    for frame, level in ((10, 0), (20, -20)):
      self.edit(lambda cut: edits.setKeyframe(cut, None, None, "songGain", frame, Fraction(level), "linear", None))
    self.assertLevels(self.mixed().total[[0, 16000, 24000, 32000, 47999], 0],
      [0.5, 0.5, 0.5 * 10 ** -0.5, 0.05, 0.05])


  def testAPictureShotsSoundThatStartsLateOrEndsEarlyIsToldByTheFramesItHoldsNothingFor(self):
    # The clip shows 60 frames; its sound starts a quarter of a second in and lasts half a second: frames 7.5 to 22.5.
    path = makeSoundVideo(os.path.join(self.project, "media", "short.mkv"), 26, 60, "30",
      [value / 32767 for value in ramp(24000)], soundDelay="0.25")
    sourceLibrary.logSource(tools, roots, self.project, path, "short", True)
    self.timeline()
    self.place("V1", 5, 40, "short")
    self.edit(lambda cut: edits.setSound(cut, 1, None, True, None, None, None))
    voice, = self.mixed().voices
    self.assertEqual((voice.framesWithoutSound, voice.silent), ([[5, 11], [28, 44]], None))


class MeasureTests(SoundTestCase):
  @classmethod
  def setUpClass(cls):
    if os.path.exists(songMap.songPath(holder.name)):
      os.remove(songMap.songPath(holder.name))

  def check(self):
    return timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, self.name))["sound"]

  def testASoundThatDecodesShorterThanItWasLoggedIsRefusedOnAPictureTrackToo(self):
    path = makeSoundVideo(os.path.join(self.project, "media", "cutOff.mkv"), 26, 60, "30",
      [value / 32767 for value in ramp(24000)])
    sourceLibrary.logSource(tools, roots, self.project, path, "cutOff", True)
    self.timeline()
    self.place("V1", 0, 30, "cutOff")
    self.edit(lambda cut: edits.setSound(cut, 1, None, True, None, None, None))
    context = self.context()
    # An entry that says the stream is longer than it decodes to.
    context.source("cutOff").measured.audio.duration += 1
    with self.assertRaises(MediaError) as raised:
      cutSound.Mix(context, loadTimeline(self.project, self.name)).mixed(0, 30, None)
    self.assertEqual(str(raised.exception), "the sound of cutOff gave 24000 samples from its sample 0 on where shot 1 "
      "needs 48000 of those it was logged with")

  def testTheCheckNamesWhereTheMixGoesBeyondFullScaleAndWhichShotsAreSilent(self):
    self.timeline()
    self.place("V1", 0, 40, "mute")
    self.place("A1", 0, 20, "loud")
    self.place("A2", 10, 5, "loud")
    self.place("A2", 30, 5, "zero")
    self.edit(lambda cut: edits.setSound(cut, 1, None, True, None, None, None))
    self.assertEqual(self.check(), {"hasSound": True, "sampleRate": 48000, "problems": [], "peak": 3.52,
      "framesOverFullScale": [[10, 14]], "shots": [
        {"shot": 1, "track": "V1", "ownSound": True, "source": "mute", "peak": None,
          "silent": "its source has no sound stream", "framesWithoutSound": [[0, 39]]},
        {"shot": 2, "track": "A1", "ownSound": False, "source": "loud", "peak": -2.5},
        {"shot": 3, "track": "A2", "ownSound": False, "source": "loud", "peak": -2.5},
        {"shot": 4, "track": "A2", "ownSound": False, "source": "zero", "peak": None,
          "silent": "every sample of it is zero"}]})

  def testASoundShotThatRunsPastItsSourceIsNamedByTheCheckAndStopsARender(self):
    self.timeline()
    self.place("V1", 0, 80, "plain")
    self.place("A1", 0, 20, "zero")
    # Written past the edit's own refusal, as a source logged again from a shorter file leaves it.
    changeTimeline(self.project, self.name, lambda cut: edits.trimShot(cut, 2, "end", 30, "trim", "track"))
    problem = "take a of shot 2 needs the sound of zero from 0 to 5/3, and it runs from 0 to 1"
    self.assertEqual(self.check()["problems"], [{"shot": 2, "take": "a", "isActive": True, "problem": problem}])
    self.assertEqual(self.refusal(lambda: cutReview.renderCut(self.context(), self.name, None, None, 96)), problem)

  def testTheMixIsBroughtToItsLoudnessTargetByOneGainThatTheTruePeakLimitHoldsBack(self):
    # A sine of a tenth of full scale on both sides is 20 decibels under full scale in loudness and in peak.
    self.timeline()
    self.place("V1", 0, 90, "plain")
    self.place("A1", 0, 90, "sine")
    found = {}
    for target, limit in ((-14, -1), (-5, -10)):
      self.edit(lambda cut: edits.setMix(cut, None, None, None, None, None, Fraction(target), Fraction(limit)))
      renderer = CutRenderer(self.context(), loadTimeline(self.project, self.name))
      measured = renderer.measuredMix(None, False, renderer.timeline.loudness)
      found[target] = measured["normalising"]
      self.assertEqual((round(measured["integratedLoudness"], 1), round(measured["truePeak"], 1)), (-20.0, -20.0))
    self.assertEqual(([round(found[target]["gain"], 1) for target in (-14, -5)],
      [found[target]["heldBackByTruePeak"] for target in (-14, -5)],
      [round(found[target]["integratedLoudness"], 1) for target in (-14, -5)]), ([6.0, 10.0], [False, True], [-14.0, -10.0]))
    rendered = cutReview.renderCut(self.context(), self.name, None, None, 96)
    heard = numpy.array(soundOf(rendered["file"]), dtype=numpy.float64) / 32768
    self.assertEqual((rendered["hasSound"], len(heard), round(float(numpy.abs(heard[48000:96000]).max()), 2)),
      (True, 144000, 0.32))
    self.assertEqual(rendered["encoding"]["normalising"], found[-5])

  def testASplitThroughASoundsFadeIsRefusedAndOneOutsideLeavesEachHalfItsOwnFade(self):
    self.timeline()
    self.place("A1", 0, 60, "sine")
    self.edit(lambda cut: edits.setSound(cut, 1, None, None, None, 12, 20))
    for frame in (8, 45):
      with self.assertRaisesRegex(ProjectError, f"a split at frame {frame} would cut through a fade"):
        self.edit(lambda cut: edits.splitShot(cut, 1, frame))
    self.edit(lambda cut: edits.splitShot(cut, 1, 30))
    cut = loadTimeline(self.project, self.name)
    self.assertEqual([(entry.length, entry.sound.fadeIn, entry.sound.fadeOut) for entry in cut.soundTracks[0].entries],
      [(30, 12, 0), (30, 0, 20)])

  def testThePictureOfTheMixHasARowForEveryTrackTheSongAndTheMix(self):
    songMap.setSong(tools, roots, holder.name, os.path.join(holder.name, "steady.wav"), True)
    self.addCleanup(os.remove, songMap.songPath(holder.name))
    self.timeline()
    self.place("V1", 0, 60, "sung")
    self.place("A1", 30, 15, "half")
    self.edit(lambda cut: edits.setSound(edits.setSound(cut, 1, None, True, None, None, None), 2, None, None, Fraction(-6), 3, 0))
    self.edit(lambda cut: edits.setMix(cut, None, ["A1"], None, None, None, None, None))
    shown = cutReview.mixPicture(self.context(), self.name, None, None, 600)
    self.assertEqual(([(row["row"], row["kind"], row["top"]) for row in shown["rows"]], shown["height"], shown["samples"],
      shown["levelLineTop"], shown["song"]["lowestLevel"], shown["song"]["ducksUnderShots"]),
      ([("V1 (own sound)", "ownSound", 54), ("A1", "soundTrack", 184), ("song", "song", 314), ("mix", "mix", 444)], 540,
      96000, 0.0, -12.0, [2]))
    self.assertEqual(shown["rows"][1]["shots"], [{"shot": 2, "source": "half", "firstFrame": 30, "lastFrame": 44,
      "x": [300, 449], "gain": -6.0, "fadeIn": 3, "fadeOut": 0, "peak": -12.02}])
    picture = readPicture(shown["file"])
    # In the row of A1: nothing before its shot, a white line where it starts, and its sound about the row's middle.
    self.assertEqual([pixelAt(picture, column, 184 + 48) for column in (299, 300, 400, 451)],
      [(0, 0, 0), (255, 255, 255), (64, 192, 255), (0, 0, 0)])
    # The yellow line is the song's level: at the row's top where it plays as it is, a quarter up while it ducks.
    self.assertEqual([pixelAt(picture, column, row) for column, row in ((100, 314), (400, 314 + 95 - 24))],
      [(255, 220, 0), (255, 220, 0)])


class SoundToolTests(ServerTestCase):
  def setUp(self):
    super().setUp()
    self.holder, _ = layerProject(roots, plain="plain.mp4")
    self.project = self.holder.name
    for name in ("half", "quarter"):
      path = writeSound(os.path.join(self.project, "media", f"{name}.wav"), 48000, [{"half": 16384, "quarter": 8192}[name]] * 96000)
      sourceLibrary.logSource(tools, roots, self.project, path, name, False)

  def tearDown(self):
    self.holder.cleanup()
    super().tearDown()

  def testTheSoundToolsWorkThroughTheProtocol(self):
    async def work(session):
      async def call(tool, **arguments):
        result = await session.call_tool(tool, {"projectFolder": self.project, **arguments})
        if result.is_error:
          return result.content[0].text
        return result.structured_content["result"] if result.structured_content else json.loads(result.content[0].text)
      await call("createTimeline", frameRate="30", width=192, height=108)
      await call("addTrack", name="V1")
      added = await call("addTrack", name="voice", kind="sound")
      await call("placeShot", track="V1", source="plain", start=0, length=60, sourceIn="0")
      first = await call("placeShot", track="voice", source="half", start=10, length=20, sourceIn="0.5")
      second = await call("placeShot", track="voice", source="quarter", start=30, length=20, sourceIn="0.5")
      fade = await call("setSound", shot=first["shot"], gain="-6", fadeIn=3)
      across = await call("setTransition", shot=second["shot"], kind="crossfade", frames=6)
      wipe = await call("setTransition", shot=second["shot"], kind="wipeLeft", frames=6)
      masked = await call("setMask", shot=first["shot"], shape="ellipse", centre=["50", "50"], size=["20", "20"])
      mix = await call("setMix", songGain="-3", loudness="-16")
      keyed = await call("setKeyframe", value="gain", track="voice", frame=40, level="-3")
      curve = await call("readValueCurve", value="gain", shot=first["shot"], firstFrame=0, lastFrame=1)
      listed = await call("listShots")
      shown = await call("mixPicture", width=400)
      preview = await call("previewCut", width=96)
      off = await call("setSound", shot=first["shot"], on=False)
      whole = [await call("placeShot", track="voice", source="quarter", start=100),
        await call("placeShot", track="V1", source="plain", start=100, sourceIn="2"),
        await call("placeShot", track="V1", source="plain", start=200, synced=True)]
      return added, fade, across, wipe, masked, mix, keyed, curve, listed, shown, preview, off, whole
    added, fade, across, wipe, masked, mix, keyed, curve, listed, shown, preview, off, whole = self.withServer(work)
    # A shot given no length runs to its source's end: two seconds of sound from its start, the last second of a clip.
    self.assertEqual(([(found["added"][0]["length"], found["added"][0]["takes"][0]["sourceIn"]) for found in whole[:2]],
      whole[2]), ([(60, "0"), (30, "2")], "Error executing tool placeShot: length may be left out for a logged clip or "
      "sound, which then runs to its source's end; a shot with a sourceOut, a synced take, a timeline, a colour or an "
      "adjustment needs its length in frames, or untilSongTime"))
    plainTrack = {"name": "voice", "opacity": "1", "blend": "normal"}
    self.assertEqual((added["soundTracks"], fade["changed"], across["changed"][0]["transition"]["after"]["kind"]),
      ({"before": [], "after": [plainTrack]}, [{"shot": 2, "sound": {"before": {"gain": "0", "fadeIn": 0, "fadeOut": 0},
        "after": {"gain": "-6", "fadeIn": 3, "fadeOut": 0}}}], "crossfade"))
    self.assertIn("shot 3 lies on the sound track voice: it comes in from the shot before it by a cut or a crossfade",
      wipe)
    self.assertIn("shot 2 lies on the sound track voice: it plays the sound of a logged source and shows nothing", masked)
    self.assertEqual((mix["mix"], keyed["soundTracks"]["after"], curve["values"], listed["mix"],
      [(found["shot"], found["track"], found["shows"]) for found in listed["shots"]]),
      ({"before": {"songGain": "0", "ducking": None, "loudness": None}, "after": {"songGain": "-3", "ducking": None,
        "loudness": {"target": "-16", "truePeak": "-1"}}},
      [{**plainTrack, "gain": [{"frame": 40, "value": "-3", "interpolation": "linear"}]}], ["-6", "-6"],
      {"songGain": "-3", "ducking": None, "loudness": {"target": "-16", "truePeak": "-1"}},
      [(1, "V1", {"sourceIn": "0", "sourceFrames": [0, 59]}), (2, "voice", {"sound": True, "sourceIn": "0.5"}),
       (3, "voice", {"sound": True, "sourceIn": "0.5"})]))
    self.assertEqual(([row["row"] for row in shown["rows"]], shown["mix"]["normalising"]["heldBackByTruePeak"],
      preview["hasSound"], off), (["voice", "mix"], True, True, "Error executing tool setSound: shot 2 lies on a sound "
      "track and is nothing but its sound; removeShot takes it away"))


if __name__ == "__main__":
  unittest.main()
