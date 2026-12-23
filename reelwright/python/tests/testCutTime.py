import math
import os
import shutil
import unittest
from fractions import Fraction

import numpy

from layerCut import composites, timelineOf
from standardCut import build
from syntheticMedia import (frameHeight, frameWidth, h264, identityIn, layerSources, loggedProject, makeFaultyClip, roots,
  runFFmpeg, standardSources, tools)
from videoEdit import cutRender, cutReview, sourceLibrary, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import Profile
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import loadTimeline

sources = {"plain": "plain.mp4", "ntsc": "ntsc.mp4", "late": "late.mkv", "jitter": "jitter.mp4", "avi": "coarse.avi",
  "aviNTSC": "coarseNTSC.avi", "openFile": "openGroups.mp4", "openStream": "openGroups.ts", "still": "still.png"}
# (clip number, the source frame on screen at a time) of each source, as its file was made.
jitterTimes = [Fraction(frame + frame // 10, 30) for frame in range(60)]
shownAt = {"plain": (1, lambda time: math.floor(time * 30)), "ntsc": (2, lambda time: math.floor(time * 30000 / 1001)),
  "late": (3, lambda time: math.floor(time * 24)),
  "jitter": (4, lambda time: max(frame for frame, starts in enumerate(jitterTimes) if starts <= time)),
  "avi": (15, lambda time: math.floor(time * 25)), "aviNTSC": (16, lambda time: math.floor(time * 30000 / 1001)),
  "openFile": (14, lambda time: math.floor(time * 30)), "openStream": (13, lambda time: math.floor(time * 30)),
  "big": (1, lambda time: math.floor(time * 30))}


def setUpModule():
  global holder
  holder, context = loggedProject(roots, **sources)
  media = os.path.join(holder.name, "media")
  # The plain clip at 1920 by 1080, each of its pixels ten by ten: a frame large enough for a backwards shot of it
  # to be cut into pieces.
  runFFmpeg(["-i", os.path.join(standardSources(), "plain.mp4"), "-vf", "scale=1920:1080:flags=neighbor", *h264, "-an",
    os.path.join(media, "big.mp4")])
  sourceLibrary.logSource(tools, roots, holder.name, os.path.join(media, "big.mp4"), "big", False)
  shutil.copyfile(os.path.join(layerSources(), "alpha.mov"), os.path.join(media, "alpha.mov"))
  sourceLibrary.logSource(tools, roots, holder.name, os.path.join(media, "alpha.mov"), "alpha", False)
  # A white square that moves four pixels a frame over stripes, kept without loss: on frame n its 16 columns start
  # at column 4n, up to frame 19.
  sourceLibrary.logSource(tools, roots, holder.name, makeFaultyClip(os.path.join(media, "moving.mkv")), "moving", False)


def tearDownModule():
  holder.cleanup()


def keyed(*keys):
  """A keyframed speed from (frame, value, interpolation)."""
  return lambda cut, shot: [edits.setKeyframe(cut, shot, None, "speed", frame, Fraction(value), interpolation, None)
    for frame, value, interpolation in keys][-1]


class TimeTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def name(self, suffix=""):
    return timelineOf(self, suffix)

  def built(self, placed, suffix="", frameRate="30", change=None):
    """A timeline of the given shots, (track, first frame, length, source, sourceIn, speed), after a change."""
    build(self.project, placed, frameRate, name=self.name(suffix))
    if change is not None:
      self.edit(self.name(suffix), change)
    return self.name(suffix)

  def edit(self, name, operation):
    return self.context().editTimeline(name, operation)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def shown(self, name, first=None, end=None, top=0, height=frameHeight):
    """(the pieces of a stretch as (first frame, frame after the last), what every frame of it shows as (clip
    number, frame number)), read from the composite of each piece, every frame of which the compiler has proven."""
    pieces, pictures = composites(self.context(), name, first, end)
    frames = [(frameWidth, frameHeight, bytes(frame.transpose(1, 2, 0).astype(numpy.uint8).tobytes()))
      for picture in pictures for frame in picture]
    return [(piece.first, piece.end) for piece in pieces], [identityIn(frame, 0, top, frameWidth, height)
      for frame in frames]

  def ruled(self, name, shot):
    """What a shot shows on each of its frames by the rule, worked out here from the shot as the file holds it: the
    frame of its source on screen at its in plus the sum of the speeds of the frames before, over the frame rate."""
    cut = loadTimeline(self.project, name)
    _, entry = cut.located(shot)
    time, found = entry.activeTake.sourceIn, []
    clip, frameAt = shownAt[entry.activeTake.source]
    for frame in range(entry.length):
      found.append((clip, frameAt(time)))
      speed = entry.speed
      if isinstance(speed, list):
        before = [key for key in speed if key.frame <= frame]
        after = [key for key in speed if key.frame > frame]
        if not before:
          speed = after[0].value
        elif not after or before[-1].interpolation == "hold":
          speed = before[-1].value
        else:
          speed = before[-1].value + (after[0].value - before[-1].value) * Fraction(frame - before[-1].frame,
            after[0].frame - before[-1].frame)
      time += speed / cut.frameRate
    return found


class ReverseTests(TimeTestCase):
  def testABackwardsShotShowsEachFrameTheRuleNamesInOnePiece(self):
    name = self.built([("V1", 0, 20, "plain", "2", "-1"), ("V1", 20, 12, "plain", "1", "-2"), ("V1", 32, 12, "plain", "2", "-1/2")])
    pieces, found = self.shown(name)
    self.assertEqual(pieces, [(0, 20), (20, 32), (32, 44)])
    self.assertEqual(found, [(1, 60 - k) for k in range(20)] + [(1, 30 - 2 * k) for k in range(12)]
      + [(1, 60 - (k + 1) // 2) for k in range(12)])
    self.assertEqual(found, [frame for shot in (1, 2, 3) for frame in self.ruled(name, shot)])

  def testBackwardsShotsOfEveryKindOfSourceShowTheFramesTheRuleNames(self):
    # Other rates, a rate that varies, time counted in whole frames, a start late in its container, and groups of
    # pictures left open, reached by a seek: on a timeline of 30 a second, backwards at one and a half times speed.
    cases = (("ntsc", "2"), ("late", "3"), ("jitter", "2"), ("avi", "2.5"), ("aviNTSC", "1.5"), ("openFile", "4"),
      ("openStream", "4.5"))
    name = self.built([("V1", 14 * place, 14, source, sourceIn, "-3/2") for place, (source, sourceIn) in enumerate(cases)])
    pieces, found = self.shown(name)
    self.assertEqual(pieces, [(14 * place, 14 * place + 14) for place in range(len(cases))])
    for place, (source, sourceIn) in enumerate(cases):
      clip, frameAt = shownAt[source]
      with self.subTest(source=source):
        self.assertEqual(found[14 * place:14 * place + 14],
          [(clip, frameAt(Fraction(sourceIn) - k * Fraction(3, 2) / 30)) for k in range(14)])

  def testABackwardsShotOnATimelineOfAnotherRateThanItsSource(self):
    for rate, source, sourceIn in (("24", "plain", "2"), ("60", "avi", "2"), ("30000/1001", "late", "3")):
      name = self.built([("V1", 0, 16, source, sourceIn, "-1")], suffix=source, frameRate=rate)
      clip, frameAt = shownAt[source]
      with self.subTest(source=source):
        self.assertEqual(self.shown(name)[1], [(clip, frameAt(Fraction(sourceIn) - k / Fraction(rate))) for k in range(16)])

  def testALongBackwardsShotOfALargeFrameIsCutIntoPiecesThatHoldItsFramesInMemory(self):
    # 2 ** 29 bytes hold 64 frames of 1920 by 1080 at four bytes a pixel.
    name = self.built([("V1", 5, 80, "big", "2.8", "-1")])
    cut = loadTimeline(self.project, name)
    self.assertEqual(Layers(self.context(), cut).mostReversed(cut.located(1)[1]), 64)
    pieces, found = self.shown(name)
    self.assertEqual((pieces, found), ([(0, 5), (5, 69), (69, 85)], [(0, 0)] * 5 + [(1, 84 - k) for k in range(80)]))

  def testAShotTurnedRoundShowsItsFramesInTheOppositeOrder(self):
    name = self.built([("V1", 0, 12, "late", "1", "5/4")])
    forwards = self.shown(name)[1]
    self.edit(name, lambda cut: edits.reverseShot(cut, 1))
    self.assertEqual((forwards, self.shown(name)[1]), ([(3, 24 + k) for k in range(12)], [(3, 35 - k) for k in range(12)]))


class RampTests(TimeTestCase):
  def testASpeedRampShowsOnEveryFrameTheSourceFrameAtTheSumOfTheSpeedsBefore(self):
    # From half speed to three times the speed over twenty frames, eased, then held there.
    name = self.built([("V1", 4, 30, "plain", "0.5", "1")], change=lambda cut: keyed((0, "0.5", "easeInOut"),
      (20, "3", "linear"))(cut, 1))
    cut = loadTimeline(self.project, name)
    speeds = [Fraction(1, 2) + Fraction(5, 2) * Fraction(k, 20) ** 2 * (3 - 2 * Fraction(k, 20)) if k < 20 else 3
      for k in range(30)]
    wanted = [(1, math.floor((Fraction(1, 2) + sum(speeds[:k]) / 30) * 30)) for k in range(30)]
    pieces, found = self.shown(name)
    self.assertEqual((pieces, found[4:]), ([(0, 4), (4, 34)], wanted))
    self.assertEqual((wanted[:4], wanted[18:22], wanted[-1], cut.located(1)[1].length), ([(1, 15), (1, 15), (1, 16), (1, 16)],
      [(1, 42), (1, 45), (1, 48), (1, 51)], (1, 75), 30))

  def testARampThatTurnsRoundIsCutWhereItTurnsAndShowsTheRulesFramesForEveryKindOfSource(self):
    # The speed falls from 2 to -2 over twenty frames and stays there: the shot goes forwards, slows, stands on the
    # frames where two times fall into one source frame, and runs back past where it started.
    cases = (("plain", "1"), ("ntsc", "1"), ("late", "1"), ("jitter", "0.5"), ("avi", "1"), ("aviNTSC", "0.5"),
      ("openFile", "3.1"), ("openStream", "2.9"))
    name = self.built([("V1", 24 * place, 24, source, sourceIn, "1") for place, (source, sourceIn) in enumerate(cases)])
    for shot in range(1, len(cases) + 1):
      self.edit(name, lambda cut: keyed((0, 2, "linear"), (20, -2, "linear"))(cut, shot))
    pieces, found = self.shown(name)
    # The time rises up to the shot's frame 10, stands from there to frame 11, and falls from then on.
    self.assertEqual(pieces, [bounds for place in range(len(cases)) for bounds in ((24 * place, 24 * place + 12),
      (24 * place + 12, 24 * place + 24))])
    for place, (source, sourceIn) in enumerate(cases):
      with self.subTest(source=source):
        self.assertEqual(found[24 * place:24 * place + 24], self.ruled(name, place + 1))
    self.assertEqual(self.ruled(name, 1), [(1, frame) for frame in (30, 32, 33, 35, 36, 38, 39, 39, 40, 40, 41, 41, 40, 40,
      39, 39, 38, 36, 35, 33, 32, 30, 28, 26)])

  def testASpeedOfZeroHoldsOnePictureAndAStretchAtZeroHoldsWithinAShot(self):
    name = self.built([("V1", 0, 8, "late", "1.5", "0"), ("V1", 8, 16, "plain", "1", "1")],
      change=lambda cut: keyed((0, 1, "hold"), (4, 0, "hold"), (9, 1, "hold"))(cut, 2))
    pieces, found = self.shown(name)
    self.assertEqual((pieces, found), ([(0, 8), (8, 24)], [(3, 36)] * 8 + [(1, frame) for frame in (30, 31, 32, 33, 34, 34,
      34, 34, 34, 34, 35, 36, 37, 38, 39, 40)]))

  def testAFreezePutIntoAShotHoldsThatFrameAndTheShotGoesOn(self):
    name = self.built([("V1", 0, 12, "jitter", "0.2", "1")])
    before = self.shown(name)[1]
    result = self.edit(name, lambda cut: edits.freezeFrame(cut, 1, 5, 4, "track"))
    self.assertEqual([(entry.shot, entry.start, entry.length) for entry in result[1].track("V1").entries],
      [(1, 0, 5), (2, 5, 4), (3, 9, 7)])
    self.assertEqual(self.shown(name)[1], before[:5] + [before[5]] * 4 + before[5:])

  def testATimeOutsideTheClipOnAnyFrameIsRefusedAtTheEdit(self):
    name = self.built([("V1", 0, 30, "plain", "1", "1")])
    # With a speed that rises from 1 to 3 over twenty frames and stays there, the shot's last frame would show
    # 1 + (39 + 9 * 3) / 30 = 3.2 s, and the clip ends at 3.
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: keyed((0, 1, "linear"), (20, 3, "linear"))(cut, 1))),
      "take a of shot 1 needs plain from 1 to 3.2, and the clip runs from 0 to 3")
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.setShotSpeed(cut, 1, Fraction(-2), None))),
      "take a of shot 1 needs plain from -14/15 to 1, and the clip runs from 0 to 3")
    self.assertEqual(loadTimeline(self.project, name).located(1)[1].speed, 1)

  def testAStillTakesNoSpeedAndNoPicturesBetweenFrames(self):
    name = self.built([("V1", 0, 10, "still", "0", "1")])
    refused = ("take a of shot 1 uses still, which is a still: it has one frame, so it is not synced to the song, its "
      "shot plays at speed 1 and nothing lies between its frames")
    for change in (lambda cut: edits.setShotSpeed(cut, 1, Fraction(0), None), lambda cut: keyed((0, 1, "linear"),
        (5, 2, "linear"))(cut, 1), lambda cut: edits.setInBetweens(cut, 1, "blend")):
      self.assertEqual(self.refusal(lambda: self.edit(name, change)), refused)


class CacheTests(TimeTestCase):
  def keys(self, name):
    cut = loadTimeline(self.project, name)
    renderer = cutRender.CutRenderer(self.context(), cut)
    return [renderer.pieceKey(piece, Profile(None, False, "final", True)) for piece in renderer.stretchPieces(0, cut.length)]

  def testAPiecesNameCoversTheSourceTimeOfEveryFrame(self):
    placed = [("V1", 0, 12, "plain", "1", "1"), ("V1", 12, 12, "late", "1", "1")]
    changes = {"reversed": lambda cut: edits.reverseShot(cut, 1), "held": lambda cut: edits.setShotSpeed(cut, 1, Fraction(0), None),
      "ramped": lambda cut: keyed((0, 1, "linear"), (11, 2, "linear"))(cut, 1),
      "rampedOtherwise": lambda cut: keyed((0, 1, "linear"), (11, 2, "easeIn"), (6, "1.5", "linear"))(cut, 1),
      "blended": lambda cut: edits.setInBetweens(cut, 1, "blend"), "motion": lambda cut: edits.setInBetweens(cut, 1, "motion")}
    first, second = self.keys(self.built(placed))
    found = {"asBuilt": first}
    for what, change in changes.items():
      changed = self.keys(self.built(placed, suffix=what, change=change))
      self.assertEqual(changed[1], second, what)
      found[what] = changed[0]
    self.assertEqual(len(set(found.values())), len(found))

  def testAPieceOfGeneratedPicturesIsNamedByTheSpeedTheGeneratorReadsOnTheShotsLastFrame(self):
    # The speed on a shot's last frame moves no frame's source time, and decides where the generator is handed the
    # source frames after it.
    placed = [("V1", 0, 10, "plain", "0", "1/2")]
    ending = lambda speed: lambda cut: [edits.setInBetweens(cut, 1, "blend"), keyed((0, "1/2", "hold"), (9, speed, "hold"))(cut, 1)][-1]
    half, quarter = (self.built(placed, suffix=suffix, change=ending(speed)) for suffix, speed in (("half", "1/2"),
      ("quarter", "1/4")))
    times = lambda name: self.context().sourceTimes(loadTimeline(self.project, name),
      loadTimeline(self.project, name).located(1)[1], loadTimeline(self.project, name).located(1)[1].activeTake, 0, 10)
    self.assertEqual(times(half), times(quarter))
    self.assertNotEqual(self.keys(half), self.keys(quarter))

  def testTheSameTimesWrittenAnotherWayAndAMovedShotAreTheSamePiece(self):
    placed = [("V1", 0, 12, "plain", "1", "1/2")]
    key, = self.keys(self.built(placed))
    same = self.built(placed, suffix="keyed", change=lambda cut: keyed((3, "0.5", "easeIn"), (30, "0.5", "hold"))(cut, 1))
    moved = self.built([("V1", 7, 12, "plain", "1", "1/2")], suffix="moved")
    self.assertEqual((self.keys(same), self.keys(moved)[1]), ([key], key))


class GeneratedTests(TimeTestCase):
  def generated(self, source, sourceIn, speed, frames, kind, frameRate="30", suffix=""):
    return self.built([("V1", 0, frames, source, sourceIn, speed)], suffix=suffix, frameRate=frameRate,
      change=lambda cut: edits.setInBetweens(cut, 1, kind))

  def planes(self, name, first=None, end=None):
    return numpy.concatenate(composites(self.context(), name, first, end)[1])

  def testTheFramesWhoseTimeIsASourceFramesAreThatFrameAndTheOthersAreMadeFromTheTwoAround(self):
    # At two fifths of the speed every fifth frame of the shot lies on a source frame: frames 0, 5, 10 show the
    # clip's frames 30, 32, 34, and every frame of the shot shows frame 30 + 2k/5 when nothing is generated.
    plain = self.planes(self.built([("V1", 0, 21, "plain", "1", "2/5")], suffix="held"))
    name = self.generated("plain", "1", "2/5", 21, "blend", suffix="blend")
    found = self.planes(name)
    self.assertEqual([k for k in range(21) if (found[k] == plain[k]).all()], [0, 5, 10, 15, 20])
    renderer = cutRender.CutRenderer(self.context(), loadTimeline(self.project, name))
    proofs = renderer.compiled(renderer.stretchPieces(0, 21)[0], Profile(None, False, "final", False)).graph.proofs
    # The generator is handed the frames it needs and two more either side, each proven; of what it puts out
    # the source frames are proven.
    self.assertEqual([(proof.role, proof.wanted) for proof in proofs], [("handed", list(range(28, 41))),
      ("shown", [30 + 2 * k // 5 if k % 5 == 0 else None for k in range(21)])])
    # A blended frame is the two source frames around its time mixed by how far between them the time lies, to
    # within what mixing the clip's own YUV numbers and turning the result into R'G'B' rounds: frame k shows the
    # source time of frame 30 + 2k/5.
    blended = self.planes(self.name("blend"))
    showing = lambda frame: plain[next(k for k in range(21) if 30 + 2 * k // 5 == frame)]
    for k in (1, 2, 6, 13):
      before, after, share = showing(30 + 2 * k // 5), showing(31 + 2 * k // 5), Fraction(2 * k, 5) % 1
      self.assertLessEqual(abs(blended[k] - (before + (after - before) * float(share))).max(), 4, k)
      self.assertGreater(abs(blended[k] - before).max(), 30, k)

  def testAPictureMadeByMotionShowsWhatMovesWhereItIsAtThatTime(self):
    # The square's 16 columns start at column 4n on frame n. From frame 2 at two fifths of the speed, frame k of
    # the shot shows time 2 + 2k/5: every fifth is a source frame, and on the others the square lies between where
    # the frames either side have it.
    held = self.planes(self.built([("V1", 0, 16, "moving", "1/15", "2/5")], suffix="held"))
    found = self.planes(self.generated("moving", "1/15", "2/5", 16, "motion"))
    self.assertEqual([k for k in range(16) if (found[k] == held[k]).all()], [0, 5, 10, 15])
    middle = lambda frame: float(numpy.argwhere(frame[0, 46:62] > 200)[:, 1].mean())
    self.assertEqual([middle(found[k]) for k in (0, 5, 10, 15)], [4 * frame + 7.5 for frame in (2, 4, 6, 8)])
    for k in (1, 2, 3, 4, 6, 7, 8, 9, 11, 12, 13, 14):
      self.assertLess(abs(middle(found[k]) - (4 * (2 + 2 * k / 5) + 7.5)), 1.5, k)

  def testAGeneratedPictureIsTheSameWhicheverPieceItIsRenderedIn(self):
    for kind, source, sourceIn in (("blend", "plain", "1"), ("motion", "moving", "1/15")):
      name = self.generated(source, sourceIn, "2/5", 24, kind, suffix=kind)
      whole = self.planes(name)
      parts = numpy.concatenate([self.planes(name, first, end) for first, end in ((0, 7), (7, 8), (8, 19), (19, 24))])
      self.assertTrue((whole == parts).all(), kind)

  def testGeneratedPicturesForEveryKindOfSourceAndBackwards(self):
    # (source, in, speed, timeline rate): the frames of the shot whose time is a source frame's show that frame.
    cases = (("late", "1", "1", "30"), ("ntsc", "1001/1000", "1/2", "30000/1001"), ("jitter", "0.2", "1/2", "30"),
      ("avi", "1", "1/2", "25"), ("aviNTSC", "1001/2000", "1/4", "30000/1001"), ("openFile", "3.1", "1/3", "30"),
      ("openStream", "3", "-1/2", "30"), ("plain", "2", "-1/4", "30"))
    for source, sourceIn, speed, rate in cases:
      with self.subTest(source=source):
        name = self.generated(source, sourceIn, speed, 13, "motion", frameRate=rate, suffix=source)
        times = [Fraction(sourceIn) + k * Fraction(speed) / Fraction(rate) for k in range(13)]
        context = self.context()
        own = [k for k, time in enumerate(times) if context.startsFrame(source, time)]
        self.assertGreaterEqual(len(own), 3)
        found = self.shown(name)[1]
        clip, frameAt = shownAt[source]
        self.assertEqual([found[k] for k in own], [(clip, frameAt(times[k])) for k in own])
        self.assertEqual(cutReview.shotTimes(context, name, 1, None, None)["isSourceFrame"], [k in own for k in range(13)])

  def testAShotThatRunsToItsClipsLastFrameIsGeneratedToTheEnd(self):
    # The clip has 90 frames; the shot shows the times of 88, 88.5, 89 and 89.5, the last of which is the last
    # frame still, with nothing after it to go towards.
    for kind in ("blend", "motion"):
      name = self.generated("plain", "88/30", "1/2", 4, kind, suffix=kind)
      found = self.shown(name)[1]
      self.assertEqual((found[0], found[2:]), ((1, 88), [(1, 89)] * 2), kind)
      # And backwards from there: the last frame until its own time is reached, then 88.5 and 88.
      back = self.shown(self.generated("plain", "179/60", "-1/2", 4, kind, suffix=f"{kind}back"))[1]
      self.assertEqual((back[:2], back[3]), ([(1, 89)] * 2, (1, 88)), kind)

  def testGeneratingNeedsOneDirectionAndPixelsTheGeneratorTakesAsTheyAre(self):
    name = self.built([("V1", 0, 12, "plain", "1", "1"), ("V1", 12, 12, "alpha", "0", "1")])
    self.edit(name, lambda cut: keyed((0, 1, "linear"), (10, -1, "linear"))(cut, 1))
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.setInBetweens(cut, 1, "motion"))),
      "shot 1 shows generated pictures between its source frames (inBetweens motion), which needs a speed above 0 on "
      "every frame it is shown on, or below 0 on every one; it has speeds from -1 to 1")
    self.assertEqual(self.refusal(lambda: self.edit(name, lambda cut: edits.setInBetweens(cut, 2, "blend"))),
      "take a of shot 2 uses alpha, whose pixels are stored as rgba; pictures between frames are generated for "
      "['yuv420p', 'yuv422p', 'yuv444p', 'yuv410p', 'yuv411p', 'yuv440p', 'yuvj420p', 'yuvj422p', 'yuvj444p', "
      "'yuvj411p', 'yuvj440p', 'yuva420p', 'yuva422p', 'yuva444p', 'gray']")


class TimeCheckTests(TimeTestCase):
  def check(self, name):
    return timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))

  def testShotsThatRunBackwardsHoldOrGenerateAreListedWithTheFramesOnWhichTheyDo(self):
    name = self.built([("V1", 0, 12, "plain", "1", "1"), ("V1", 12, 12, "plain", "2", "-1"), ("V1", 24, 10, "late", "1", "0"),
      ("V1", 34, 24, "plain", "1", "1"), ("V1", 58, 11, "plain", "1", "2/5")])
    self.edit(name, lambda cut: keyed((0, 2, "linear"), (20, -2, "linear"))(cut, 4))
    self.edit(name, lambda cut: edits.setInBetweens(cut, 5, "motion"))
    ramp = [{"frame": 0, "value": "2", "interpolation": "linear"}, {"frame": 20, "value": "-2", "interpolation": "linear"}]
    self.assertEqual(self.check(name)["retimed"], [
      {"shot": 2, "speed": "-1", "inBetweens": "none", "backwards": [[13, 23]], "held": []},
      {"shot": 3, "speed": "0", "inBetweens": "none", "backwards": [], "held": [[25, 33]]},
      {"shot": 4, "speed": ramp, "inBetweens": "none", "backwards": [[46, 57]], "held": [[45, 45]]},
      {"shot": 5, "speed": "0.4", "inBetweens": "motion", "backwards": [], "held": [], "sourceFrames": 3,
        "generatedFrames": 8}])

  def testReuseCountsTheFramesShownWhicheverWayAShotGoesThroughThem(self):
    # Shot 1 shows frames 30 to 41 forwards, shot 2 frames 45 down to 34 backwards, shot 3 holds frame 40.
    name = self.built([("V1", 0, 12, "plain", "1", "1"), ("V1", 12, 12, "plain", "1.5", "-1"), ("V1", 24, 6, "plain", "4/3", "0")])
    self.assertEqual(self.check(name)["reuse"], [{"source": "plain", "shots": [1, 2, 3], "showingTheSameFrames": [
      {"shots": [1, 2], "frames": 8}, {"shots": [1, 3], "frames": 1}, {"shots": [2, 3], "frames": 1}]}])


class TimeReviewTests(TimeTestCase):
  def testAShotsTimeIsReadAsNumbersOnEveryFrame(self):
    name = self.built([("V1", 6, 12, "late", "1", "1")], change=lambda cut: keyed((0, 2, "hold"), (4, "-1", "hold"))(cut, 1))
    self.assertEqual(cutReview.shotTimes(self.context(), name, 1, 2, 8), {"shot": 1, "take": "a", "source": "late",
      "inBetweens": "none", "countsFrom": "the shot's first frame", "firstFrame": 2, "lastFrame": 7,
      "speeds": ["2", "2", "-1", "-1", "-1", "-1"], "sourceTimes": ["17/15", "1.2", "19/15", "37/30", "1.2", "7/6"],
      "sourceFrames": [27, 28, 30, 29, 28, 28]})
    self.assertEqual(self.refusal(lambda: cutReview.shotTimes(self.context(), name, 1, 4, 13)),
      "a shot's time is read over 1 to 2000 of its frames, which are 0 to 11, got 4 to 12")

  def testATimeStripShowsTheShotsSourceFramesWithWhatEachIs(self):
    name = self.built([("V1", 6, 9, "plain", "1", "1/2")], change=lambda cut: edits.setInBetweens(cut, 1, "blend"))
    result = cutReview.shotTimeStrip(self.context(), name, 1, 3, 192)
    self.assertEqual({key: value for key, value in result.items() if key not in ("file", "height", "tileHeight")},
      {"shot": 1, "source": "plain", "width": 576, "tileWidth": 192, "tiles": [
        {"column": 0, "frame": 6, "time": "0.2", "speed": "0.5", "sourceTime": "1", "sourceFrame": 30, "isSourceFrame": True},
        {"column": 1, "frame": 10, "time": "1/3", "speed": "0.5", "sourceTime": "16/15", "sourceFrame": 32, "isSourceFrame": True},
        {"column": 2, "frame": 14, "time": "7/15", "speed": "0.5", "sourceTime": "17/15", "sourceFrame": 34,
          "isSourceFrame": True}]})
    raw = runFFmpeg(["-i", result["file"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    picture = (result["width"], result["height"], raw)
    self.assertEqual([identityIn(picture, column * 192, 0, 192, 108) for column in range(3)], [(1, 30), (1, 32), (1, 34)])
    self.assertEqual(os.path.basename(result["file"]), "time0001-3w192.png")


class TrapTests(unittest.TestCase):
  """What the compiler's handling of time leans on in ffmpeg, held here so that another ffmpeg cannot change it
  unseen."""

  def shownBy(self, filters, frames):
    """What each showinfo of a chain reports, as (timestamp, checksum) a frame; the chain is fed the first frames
    of the clip of the moving square, no two of which are alike, with the frame's number as its timestamp."""
    _, report = tools.runFFmpeg(["-i", os.path.join(holder.name, "media", "moving.mkv"), "-vf",
      f"trim=end_frame=20,settb=1/30,setpts=N,{filters}", "-frames:v", str(frames), "-f", "null", "-"])
    found = {}
    for number, _, timestamp, checksum in cutRender.sourceProbe.shownFrames(report):
      found.setdefault(number, []).append((timestamp, checksum))
    return [found[number] for number in sorted(found)]

  def testReverseTurnsThePicturesRoundAndHandsTheirTimestampsOnInRisingOrder(self):
    before, after = self.shownBy("select='between(n,4,9)',showinfo,reverse,showinfo", 6)
    self.assertEqual(([stamp for stamp, _ in after], [checksum for _, checksum in after]),
      ([stamp for stamp, _ in before], [checksum for _, checksum in before][::-1]))
    self.assertEqual(len({checksum for _, checksum in before}), 6)

  def testTrimEndsAStreamOnTheFirstFrameAtOrAfterItsEndAndSelectKeepsTimestamps(self):
    read, kept = self.shownBy("showinfo,trim=end_pts=7,select='if(lt(pts,3),0,1)',showinfo", 10)
    self.assertEqual(([stamp for stamp, _ in read], [stamp for stamp, _ in kept]), (list(range(8)), [3, 4, 5, 6]))

  def testSetptsCountsItsFramesFromZeroAndTpadsCopiesComeAfterTheLastFrame(self):
    stamped, = self.shownBy("select='lt(n,3)',tpad=stop=2:stop_mode=clone,setpts='100*N+PTS',showinfo", 5)
    self.assertEqual(([stamp // 100 for stamp, _ in stamped], [stamp % 100 > 2 for stamp, _ in stamped][3:],
      len({checksum for _, checksum in stamped[2:]})), ([0, 1, 2, 3, 4], [True, True], 1))

  def testTheGeneratorCopiesAFrameThatLiesOnAWholeSecondAndMakesTheOthers(self):
    # Frames 3 to 8 are put two and a half seconds apart, a second being a frame of the piece: the pictures on
    # seconds 0, 5 and 10 are the frames 3, 5 and 7 themselves.
    for kind, generator in cutRender.generators.items():
      fed, made = self.shownBy("select='between(n,3,8)',showinfo,settb=1/1000,setpts='N*2500',"
        f"minterpolate=fps=1:{generator},select='between(pts,0,10)',showinfo", 11)
      copies = {checksum: place for place, (_, checksum) in enumerate(fed)}
      self.assertEqual([copies.get(checksum) for _, checksum in made], [0, None, None, None, None, 2, None, None, None,
        None, 4], kind)

  def testTheGeneratorTakesEveryFormatItIsHandedWithoutConvertingIt(self):
    from videoEdit.projectContext import generatedFormats
    for pixelFormat in generatedFormats:
      _, report = tools.runFFmpeg(["-f", "lavfi", "-i", "testsrc2=s=64x48:r=25:d=1", "-vf",
        f"format={pixelFormat},showinfo,minterpolate=fps=50:mi_mode=blend,showinfo", "-frames:v", "3", "-f", "null", "-"])
      formats = [line.split("fmt:")[1].split()[0] for line in report.splitlines() if "fmt:" in line and "showinfo" in line]
      self.assertEqual(set(formats), {pixelFormat}, pixelFormat)
      shown = cutRender.sourceProbe.shownFrames(report)
      first = {number: checksum for number, count, _, checksum in shown if count == 0}
      self.assertEqual(len(set(first.values())), 1, pixelFormat)


if __name__ == "__main__":
  unittest.main()
