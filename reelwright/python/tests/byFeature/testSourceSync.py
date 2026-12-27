import os
import shutil
import tempfile
import unittest
from fractions import Fraction

import numpy
from pydantic import ValidationError
from scipy import signal

from syntheticMedia import (identitiesOfVideo, loggedProject, makeClickTrack, makeSoundVideo, noise, roots, soundOf, tools,
  writeWave)
from videoEdit import cutReview, songMap, sourceLibrary, sourceSync
from videoEdit import projectFiles
from videoEdit import timelineEdits as edits
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import createTimeline, loadTimeline

rate = 48000
time = r"-?[0-9]+(\.[0-9]+|/[0-9]+)?"
# name: (clip number, frames, frame rate, first sample of the song its sound starts on, seconds of sound).
takes = {"onFrame": (21, 90, "30", 252000, 3), "offFrame": (20, 96, "24", 252001, 4), "lateSound": (22, 60, "24", 384000, 2)}


def setUpModule():
  """A project whose song is 14 s of clicks every half second over quiet noise that repeats nowhere, and takes whose
  sound is a known stretch of it: onFrame from 5.25 s, offFrame one sample later, lateSound from 8 s with its sound
  starting half a second after its picture, early with a second of other noise before the song's first three
  seconds, other with unrelated noise, and quiet with silence."""
  global template, song
  template, _ = loggedProject(roots, plain="plain.mp4", late="late.mkv", tone="tone.wav")
  media = os.path.join(template.name, "media")
  clicks = makeClickTrack(os.path.join(media, "clicks.wav"), rate, 14, [0.5 + 0.5 * beat for beat in range(27)], set())
  song = numpy.array(soundOf(clicks), dtype=numpy.float64) / 32768 * 0.6 + numpy.array(noise(7, 14 * rate)) * 0.03
  songMap.setSong(tools, roots, template.name, writeWave(os.path.join(template.name, "song.wav"), rate, song.tolist()),
    False)
  made = {name: makeSoundVideo(os.path.join(media, f"{name}.mkv"), clip, frames, frameRate,
    song[first:first + seconds * rate].tolist(), soundDelay="0.5" if name == "lateSound" else None)
    for name, (clip, frames, frameRate, first, seconds) in takes.items()}
  made["early"] = makeSoundVideo(os.path.join(media, "early.mkv"), 23, 96, "24",
    [sample * 0.2 for sample in noise(3, rate)] + song[:3 * rate].tolist())
  made["other"] = makeSoundVideo(os.path.join(media, "other.mkv"), 24, 72, "24", [sample * 0.4 for sample in noise(99, 3 * rate)])
  made["quiet"] = makeSoundVideo(os.path.join(media, "quiet.mkv"), 25, 48, "24", [0.0] * (2 * rate))
  for name, path in made.items():
    sourceLibrary.logSource(tools, roots, template.name, path, name, False)
  for name in (*takes, "early"):
    sourceSync.measureSourceSync(tools, roots, template.name, name, Fraction("0.2"), Fraction("0.05"))


def tearDownModule():
  template.cleanup()


def projectCopy():
  holder = tempfile.TemporaryDirectory()
  shutil.copytree(template.name, holder.name, dirs_exist_ok=True)
  return holder


class MeasureTests(unittest.TestCase):
  def sync(self, name):
    return sourceLibrary.loadSource(template.name, name).sync

  def testATakeWhoseSoundIsAStretchOfTheSongIsPlacedToTheSample(self):
    songHash = songMap.loadSong(template.name).measured.identity.sha256
    for name, offset in (("onFrame", Fraction(21, 4)), ("offFrame", Fraction(252001, 48000))):
      sync = self.sync(name)
      self.assertEqual((sync.song, sync.songStream, sync.songOffset, sync.measured.strength), (songHash, 0, offset, 1),
        name)
      # Half a second on, the clicks are the same and the noise is not: measured at 48 kHz as the best place is,
      # where the noise has six times the power it has at 8 kHz, the two agree about 0.7.
      self.assertAlmostEqual(float(sync.measured.runnerUp), 0.7, delta=0.05, msg=name)

  def testATakeWhoseSoundStartsAfterItsPictureIsPlacedByItsFirstFrame(self):
    # The sound's first sample lies 8 s into the song and half a second into the clip.
    entry = sourceLibrary.loadSource(template.name, "lateSound")
    self.assertEqual((entry.measured.audio.startTime - entry.measured.video.startTime, entry.sync.songOffset,
      entry.sync.measured.strength), (Fraction(1, 2), Fraction(15, 2), 1))

  def testATakeThatStartsBeforeTheSongHasANegativeOffset(self):
    sync = self.sync("early")
    self.assertEqual((sync.songOffset, sync.measured.strength), (Fraction(-1), 1))

  def testATakeWithUnrelatedSoundIsRefusedWithItsNumbersAndNothingIsRecorded(self):
    with self.assertRaises(ProjectError) as raised:
      sourceSync.measureSourceSync(tools, roots, template.name, "other", Fraction("0.2"), Fraction("0.05"))
    self.assertRegex(str(raised.exception), r"\Athe sound of other does not match the song clearly enough to trust: the "
      rf"best place, with the clip's first frame at {time} of the song, agrees 0\.0[0-9]{{2}} \(1 is the same sound\) "
      rf"and the best other place, with the clip's first frame at {time} of the song, agrees 0\.0[0-9]{{2}}, under the "
      r"0\.2 asked for\Z")
    self.assertIsNone(self.sync("other"))

  def testTheStrengthAskedForDecidesWhatIsRecorded(self):
    with self.assertRaises(ProjectError) as raised:
      sourceSync.measureSourceSync(tools, roots, template.name, "plain", Fraction("0.9"), Fraction("0.05"))
    self.assertRegex(str(raised.exception), rf"agrees 0\.[0-9]{{3}} \(1 is the same sound\) and the best other place, "
      rf"with the clip's first frame at {time} of the song, agrees 0\.[0-9]{{3}}, under the 0\.9 asked for\Z")
    self.assertIsNone(self.sync("plain"))

  def testAPlaceThatDoesNotLeadTheNextBestByWhatIsAskedForIsRefused(self):
    # The clicks repeat every half second, so a stretch whole half seconds away agrees about 0.7 where the true
    # one agrees 1.
    with projectCopy() as project:
      with self.assertRaises(ProjectError) as raised:
        sourceSync.measureSourceSync(tools, roots, project, "onFrame", Fraction("0.2"), Fraction("0.35"))
      self.assertRegex(str(raised.exception), r"\Athe sound of onFrame matches two stretches of the song nearly alike, "
        r"so its place cannot be told from sound: the best place, with the clip's first frame at 5\.25 of the song, "
        r"agrees 1\.000 \(1 is the same sound\) and the best other place, with the clip's first frame at "
        r"[0-9]+\.(25|75) of the song, agrees 0\.[67][0-9]{2}, a lead under the 0\.35 asked for; setSourceSync records "
        r"the offset when a look or a listen tells which place it is\Z")
      self.assertEqual(sourceLibrary.loadSource(project, "onFrame").sync, self.sync("onFrame"))

  def testASilentTakeHasNothingToMatch(self):
    with self.assertRaises(ProjectError) as raised:
      sourceSync.measureSourceSync(tools, roots, template.name, "quiet", Fraction("0.2"), Fraction("0.05"))
    self.assertEqual(str(raised.exception), "the take's sound or the song's is silent, so there is nothing to match")

  def testASourceWithoutPictureOrWithoutSoundIsRefused(self):
    for name, problem in (("tone", "tone is audio; a take is placed against the song by its own sound, so it needs a "
        "picture and sound"), ("late", "late is video without sound; a take is placed against the song by its own "
        "sound, so it needs a picture and sound")):
      with self.assertRaises(ProjectError) as raised:
        sourceSync.measureSourceSync(tools, roots, template.name, name, Fraction("0.2"), Fraction("0.05"))
      self.assertEqual(str(raised.exception), problem)

  def testHowAlikeIsOneForTheSameSoundAtAnyLoudnessAndTheShareSaysHowMuchOfItLiesOnTheOther(self):
    stretch = song[40000:44000]
    lags, alike, share = sourceSync.alikeness(song[:96000], stretch * 0.25, rate)
    best = int(numpy.argmax(numpy.where(share >= 0.5, alike, -numpy.inf)))
    self.assertEqual((int(lags[best]), round(float(alike[best]), 9), float(share[best])), (40000, 1.0, 1.0))
    # The take's last sample on the song's first is an overlap of one sample, which agrees with anything: its share
    # says what it is worth. Half of the take's 4000 samples lie on the song 1999 places on.
    self.assertEqual((int(lags[0]), abs(round(float(alike[0]), 9)), float(share[0]), float(share[1998]),
      float(share[1999])), (-3999, 1.0, 1 / 4000, 1999 / 4000, 0.5))

  def testSilenceInASoundDoesNotCountAsSound(self):
    # A second of sound, a second of silence, a second 40 dB down and half a second 20 dB down, at 1000 samples a
    # second: what has sound is the first second and the last half.
    samples = numpy.concatenate([numpy.sin(numpy.arange(1000)), numpy.zeros(1000), 0.01 * numpy.sin(numpy.arange(1000)),
      0.1 * numpy.sin(numpy.arange(500))])
    before = sourceSync.soundingBefore(samples, 1000)
    self.assertEqual([int(before[count]) for count in (0, 500, 1000, 2000, 3000, 3250, 3500)],
      [0, 500, 1000, 1000, 1000, 1250, 1500])


class UnclearPlaceTests(unittest.TestCase):
  """A song of noise, 14 s, that holds one stretch of three seconds twice, from its start and from 9 s."""

  @classmethod
  def setUpClass(cls):
    cls.holder, _ = loggedProject(roots)
    cls.project = cls.holder.name
    random = numpy.random.default_rng(5)
    hiss = lambda seconds, level=0.2: random.uniform(-1, 1, int(seconds * rate)) * level
    low = lambda samples, hertz: signal.sosfiltfilt(signal.butter(8, hertz, "low", fs=rate, output="sos"), samples)
    cls.twice = hiss(3)
    cls.song = numpy.concatenate([cls.twice, hiss(6), cls.twice, hiss(2)])
    songMap.setSong(tools, roots, cls.project, writeWave(os.path.join(cls.project, "song.wav"), rate,
      cls.song.tolist()), False)
    # The repeated stretch as it is; with rumble under 2 kHz ten times as strong as what the stretch has under
    # 4 kHz; after four seconds of near silence; and after four seconds of room noise a quarter as loud.
    rumble = low(random.uniform(-1, 1, len(cls.twice)), 2000)
    rumble *= numpy.sqrt(10 * numpy.sum(low(cls.twice, 4000) ** 2) / numpy.sum(rumble ** 2))
    rumbled = cls.twice + rumble
    sounds = {"twice": cls.twice, "rumbled": rumbled * 0.9 / numpy.abs(rumbled).max(),
      "afterSilence": numpy.concatenate([hiss(4, 0.002), cls.twice]),
      "afterRoom": numpy.concatenate([hiss(4, 0.05), cls.twice])}
    for number, (name, samples) in enumerate(sounds.items()):
      clip = makeSoundVideo(os.path.join(cls.project, "media", f"{name}.mkv"), 26 + number, len(samples) * 24 // rate,
        "24", samples.tolist())
      sourceLibrary.logSource(tools, roots, cls.project, clip, name, False)

  @classmethod
  def tearDownClass(cls):
    cls.holder.cleanup()

  def refusal(self, name):
    with self.assertRaises(ProjectError) as raised:
      sourceSync.measureSourceSync(tools, roots, self.project, name, Fraction("0.2"), Fraction("0.05"))
    self.assertIsNone(sourceLibrary.loadSource(self.project, name).sync)
    return str(raised.exception)

  def testAStretchTheSongHoldsTwiceIsRefusedWithBothPlaces(self):
    self.assertEqual(self.refusal("twice"), "the sound of twice matches two stretches of the song nearly alike, so its "
      "place cannot be told from sound: the best place, with the clip's first frame at 0 of the song, agrees 1.000 (1 "
      "is the same sound) and the best other place, with the clip's first frame at 9 of the song, agrees 1.000, a lead "
      "under the 0.05 asked for; setSourceSync records the offset when a look or a listen tells which place it is")

  def testTheSameStretchUnderRumbleIsRefusedTooBecauseBothPlacesAreMeasuredTheSameWay(self):
    # The search at 8 kHz hears mostly the rumble and the settling at 48 kHz mostly the take: a best place settled
    # at one and a next best left at the other differ by more than any lead asked for, though the two places are
    # as alike as before.
    self.assertRegex(self.refusal("rumbled"), r"\Athe sound of rumbled matches two stretches of the song nearly alike, "
      r"so its place cannot be told from sound: the best place, with the clip's first frame at (0|9) of the song, "
      r"agrees (0\.[0-9]{3}) \(1 is the same sound\) and the best other place, with the clip's first frame at (9|0) of "
      r"the song, agrees \2, a lead under the 0\.05 asked for; ")

  def testSilenceBeforeTheTakesSoundDoesNotKeepItsTruePlaceFromBeingTheAnswer(self):
    # The sound starts four seconds into the clip, so the clip starts four seconds before the song: there only
    # three of its seven seconds lie on the song, and all of what it has of sound.
    sync = sourceSync.measureSourceSync(tools, roots, self.project, "afterSilence", Fraction("0.2"), Fraction("0.05")).sync
    self.assertEqual((sync.songOffset, sync.measured.strength), (Fraction(-4), Fraction(1)))
    # The other place the stretch lies, with the clip's first frame at 5 s, has the silence on other sound.
    # Three seconds agree of the seven that lie on each other: 3 over the root of 21.
    self.assertAlmostEqual(float(sync.measured.runnerUp), 0.655, delta=0.02)

  def testAPlaceThatCannotBeTheAnswerAndIsMoreAlikeThanTheAnswerIsNamedAndTheOffsetCanBeStated(self):
    # Room noise before the sound is sound: at the true place, four seconds before the song, less than half of the
    # take lies on the song, so the place where all of it does is the only answer, and it agrees less than the true
    # place does.
    self.assertRegex(self.refusal("afterRoom"), r"\Athe sound of afterRoom is as much like the song at a place where "
      r"less than half of either lies on the other, which cannot be measured as its place, so its place cannot be "
      r"told from sound: the best place, with the clip's first frame at 5 of the song, agrees 0\.6[0-9]{2} \(1 is the "
      r"same sound\) and the best other place, with the clip's first frame at -4 of the song, agrees 1\.000, a lead "
      r"under the 0\.05 asked for; setSourceSync records the offset when a look or a listen tells which place it "
      r"is\Z")
    song = songMap.loadSong(self.project)
    stated = sourceSync.setSourceSync(self.project, "afterRoom", Fraction(-4)).sync
    self.assertEqual(stated.model_dump(mode="json"), {"song": song.measured.identity.sha256, "songStream": 0,
      "songOffset": "-4", "measured": None})
    # Frame 0 plays the song's first sample; frame 12 of a timeline at 24 a second is half a second into the song
    # and 4.5 s into the clip.
    createTimeline(self.project, "main", Fraction(24), 192, 108, 0)
    context = ProjectContext(tools, roots, self.project)
    context.editTimeline("main", lambda cut: edits.placeShot(edits.addTrack(cut, "V1"), "V1", 12, 12,
      edits.newTake("a", "afterRoom", None, True), Fraction(1), "place", "track"))
    self.assertEqual(identitiesOfVideo(cutReview.renderCut(ProjectContext(tools, roots, self.project), "main", 12, 24,
      None)["file"]), [(29, 108 + k) for k in range(12)])

  def testAStatedOffsetNeedsASongAndAClipWithAPicture(self):
    with loggedProject(roots, plain="plain.mp4", tone="tone.wav")[0] as project:
      for name, problem in (("plain", "the project has no song; setSong names its file"),
          ("tone", "tone is audio; only a clip with a picture is placed against the song")):
        with self.assertRaises(ProjectError) as raised:
          sourceSync.setSourceSync(project, name, Fraction(1))
        self.assertEqual(str(raised.exception), problem)


class SyncedShotTests(unittest.TestCase):
  """A timeline at 24 a second whose frame 12 plays the song's first sample."""

  def setUp(self):
    self.holder = projectCopy()
    self.project = self.holder.name
    createTimeline(self.project, "main", Fraction(24), 192, 108, 12)
    self.edit(lambda cut: edits.addTrack(cut, "V1"))
    self.path = os.path.join(self.project, "timelines", "main.json")

  def tearDown(self):
    self.holder.cleanup()

  def edit(self, operation):
    return ProjectContext(tools, roots, self.project).editTimeline("main", operation)

  def place(self, source, start, length):
    return self.edit(lambda cut: edits.placeShot(cut, "V1", start, length, edits.newTake("a", source, None, True),
      Fraction(1), "place", "track"))

  def shown(self):
    result = cutReview.renderCut(ProjectContext(tools, roots, self.project), "main", None, None, None)
    return [identity for identity in identitiesOfVideo(result["file"]) if identity != (0, 0)]

  def stored(self):
    with open(self.path, "rb") as timelineFile:
      return timelineFile.read()

  def refusal(self, action):
    before = self.stored()
    with self.assertRaises(ProjectError) as raised:
      action()
    self.assertEqual(self.stored(), before)
    return str(raised.exception)

  def testASyncedShotShowsTheFramesItsOffsetImpliesBeforeAndAfterItIsMoved(self):
    # Frame f shows onFrame, a clip at 30 a second, at source time (f - 12) / 24 - 5.25: half a second at frame 150.
    self.place("onFrame", 150, 24)
    self.assertEqual(self.shown(), [(21, 15 + 5 * k // 4) for k in range(24)])
    self.edit(lambda cut: edits.moveShot(cut, 1, 160, None))
    # Ten frames later the source time is 11/12 s, 27.5 frames of the clip.
    self.assertEqual(self.shown(), [(21, (110 + 5 * k) // 4) for k in range(24)])

  def testMovingTheSongAgainstTheTimelineMovesWhatASyncedShotShows(self):
    self.place("onFrame", 150, 24)
    self.edit(lambda cut: edits.setSongStart(cut, 0))
    # 150 / 24 - 5.25 is one second: frame 30 of the clip.
    self.assertEqual(self.shown(), [(21, 30 + 5 * k // 4) for k in range(24)])

  def testAnOffsetOneSampleOffAFrameShowsTheFrameStillOnScreen(self):
    # offFrame's first frame plays 1/48000 s later than onFrame's: at frame 150 its source time is that much short
    # of half a second, where frame 11 is still on screen.
    self.place("offFrame", 150, 24)
    self.assertEqual(self.shown(), [(20, 11 + k) for k in range(24)])

  def testATakeWithLateSoundAndATakeStartingBeforeTheSongShowTheirOwnFrames(self):
    # lateSound's first frame plays 7.5 s into the song, which is timeline frame 192; early's one second before
    # the song, which is frame -12.
    self.place("lateSound", 200, 10)
    self.place("early", 0, 12)
    self.assertEqual(self.shown(), [(23, 12 + k) for k in range(12)] + [(22, 8 + k) for k in range(10)])

  def testSwappingToASyncedAlternateMovesNothingAndShowsItsFrames(self):
    self.edit(lambda cut: edits.placeShot(cut, "V1", 150, 24, edits.newTake("a", "plain", Fraction(1), False),
      Fraction(1), "place", "track"))
    self.edit(lambda cut: edits.addTake(cut, 1, edits.newTake("b", "onFrame", None, True)))
    self.assertEqual(self.shown(), [(1, 30 + 5 * k // 4) for k in range(24)])
    before, after = self.edit(lambda cut: edits.setActiveTake(cut, 1, "b"))
    self.assertEqual(edits.changesBetween(before, after), {"added": [], "removed": [], "changed": [{"shot": 1,
      "active": {"before": "a", "after": "b"}, "source": {"before": "plain", "after": "onFrame"}}]})
    self.assertEqual(self.shown(), [(21, 15 + 5 * k // 4) for k in range(24)])

  def testASyncedShotWhereItsClipHasNoFramesIsRefusedAndTheFileStays(self):
    self.assertEqual(self.refusal(lambda: self.place("onFrame", 100, 24)), "take a of shot 1 needs onFrame from "
      "-19/12 to -0.625, and the clip runs from 0 to 3")
    self.place("onFrame", 150, 24)
    self.assertEqual(self.refusal(lambda: self.edit(lambda cut: edits.moveShot(cut, 1, 190, None))), "take a of shot 1 "
      "needs onFrame from 13/6 to 3.125, and the clip runs from 0 to 3")
    self.assertEqual(self.refusal(lambda: self.edit(lambda cut: edits.setSongStart(cut, -60))), "take a of shot 1 needs "
      "onFrame from 3.5 to 107/24, and the clip runs from 0 to 3")
    self.assertEqual(self.refusal(lambda: self.edit(lambda cut: edits.trimShot(cut, 1, "end", 40, "trim", "track"))),
      "take a of shot 1 needs onFrame from 0.5 to 3.125, and the clip runs from 0 to 3")

  def testASyncedTakeNeedsAnOffsetThatHoldsForThisSong(self):
    self.assertEqual(self.refusal(lambda: self.place("other", 150, 24)), "take a of shot 1 is synced, and its source "
      "other has no sync offset; measure it with measureSourceSync")
    self.place("onFrame", 150, 24)
    broken = lambda: ProjectContext(tools, roots, self.project).brokenTakes(loadTimeline(self.project, "main"), [1])
    self.assertEqual(broken(), {})
    os.remove(os.path.join(self.project, "song.json"))
    self.assertEqual(broken(), {(1, "a"): "take a of shot 1 is synced, and the project has no song"})
    self.assertEqual(self.refusal(lambda: self.place("onFrame", 200, 24)), "take a of shot 2 is synced, and the "
      "project has no song")
    clicks = makeClickTrack(os.path.join(self.project, "second.wav"), rate, 14, [0.5 + 0.5 * beat for beat in range(27)],
      set())
    songMap.setSong(tools, roots, self.project, clicks, False)
    self.assertEqual(broken(), {(1, "a"): "the sync offset of onFrame holds for another song than the project now "
      "has; measure it again"})
    self.assertEqual(self.refusal(lambda: self.place("onFrame", 200, 24)), "the sync offset of onFrame holds for "
      "another song than the project now has; measure it again")

  def testASyncedShotPlaysAtSpeedOneAndCannotSlip(self):
    self.place("onFrame", 150, 24)
    before = self.stored()
    with self.assertRaises(ValidationError) as raised:
      self.edit(lambda cut: edits.setShotSpeed(cut, 1, Fraction(2), None))
    self.assertEqual((projectFiles.problemsOf(raised.exception), self.stored() == before), ("tracks.0.entries.0: "
      "Value error, shot 1 has a synced take, which plays at speed 1, and speed 2", True))
    self.assertEqual(self.refusal(lambda: self.edit(lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 2)))),
      "take a of shot 1 is synced: its place follows the song and cannot slip")


if __name__ == "__main__":
  unittest.main()
