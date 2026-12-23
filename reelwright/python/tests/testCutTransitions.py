import math
import os
import unittest
from fractions import Fraction

import numpy

from layerCut import build, composite, keyed, timelineOf
from standardCut import build as buildClips
from syntheticMedia import (frameHeight, frameWidth, identityIn, layerProject, makeFaultyClip, makeStill, roots, runFFmpeg,
  tools)
from videoEdit import cutRender, cutReview, sourceAnalysis, sourceFrames, sourceLibrary, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.cutRender import Profile
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.sourceLibrary import AnalysisSettings
from videoEdit.timelineModel import loadTimeline

merged = lambda below, above, level: (2 * (below * (255 - level) + above * level) + 255) // 510
rounded = lambda value: math.floor(value + Fraction(1, 2))
ramp = numpy.array([[4 * x for x in range(64)]] * 64)
easings = {"linear": lambda x: x, "easeIn": lambda x: x * x, "easeOut": lambda x: 1 - (1 - x) * (1 - x),
  "easeInOut": lambda x: x * x * (3 - 2 * x)}
# The pattern of the luma wipes: the grey level 2 * (x + y), darkest at the top left.
patternLevel = lambda x, y: 2 * (x + y)


def setUpModule():
  global holder
  holder, _ = layerProject(roots, blue="blue.png", white="white.png", ramp="ramp.png", window="window.png",
    narrow="narrow.png", plain="plain.mp4", late="late.mkv", jitter="jitter.mp4", still="still.png")
  media = os.path.join(holder.name, "media")
  sourceLibrary.logSource(tools, roots, holder.name, makeStill(os.path.join(media, "pattern.png"), 64, 64,
    lambda x, y: (patternLevel(x, y),) * 3), "pattern", False)
  sourceLibrary.logSource(tools, roots, holder.name, makeFaultyClip(os.path.join(media, "faulty.mkv")), "faulty", False)
  sourceAnalysis.analyseSource(tools, roots, holder.name, "faulty", AnalysisSettings(blackLevel=32, blackShare=Fraction(98),
    frozenDifference=Fraction(1, 10), minimumFrozenFrames=3, spikeRatio=Fraction(4), spikeFloor=Fraction(2),
    shotChangeScore=Fraction(10)))


def tearDownModule():
  holder.cleanup()


def progress(frames, easing="linear"):
  """The progress of each frame of a transition of a number of frames, by the rule: frame j lies at (j + 1) /
  (frames + 1) of the way, eased."""
  return [easings[easing](Fraction(j + 1, frames + 1)) for j in range(frames)]


def wipeLevels(kind, softness, share, size=(64, 64)):
  """The incoming shot's level on every pixel of a frame of a wipe, by the rule and in whole numbers: the progress
  in 65536ths, the softness in 1024ths, a pixel's place in the order g, and 255 * (p * (1 + s) - g) / s held between
  0 and 255 and rounded, or with no softness 255 where g is below p."""
  width, height = size
  p, s = rounded(share * 65536), rounded(softness * 1024)
  levels = numpy.zeros((height, width), dtype=numpy.int64)
  for y in range(height):
    for x in range(width):
      g = {"wipeRight": Fraction(2 * x + 1, 2 * width), "wipeLeft": 1 - Fraction(2 * x + 1, 2 * width),
        "wipeDown": Fraction(2 * y + 1, 2 * height), "wipeUp": 1 - Fraction(2 * y + 1, 2 * height),
        "lumaWipe": Fraction(patternLevel(x, y), 255)}[kind]
      if s == 0:
        levels[y, x] = 255 if g < Fraction(p, 65536) else 0
      else:
        level = 255 * (Fraction(p, 65536) * (1 + Fraction(s, 1024)) - g) / Fraction(s, 1024)
        levels[y, x] = rounded(max(Fraction(0), min(Fraction(255), level)))
  return levels


class TransitionTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def name(self, suffix=""):
    return timelineOf(self, suffix)

  def edit(self, name, operation):
    return self.context().editTimeline(name, operation)

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)

  def stills(self, placed, suffix="", **settings):
    build(self.project, placed, self.name(suffix), **settings)
    return self.name(suffix)

  def clips(self, placed, suffix="", frameRate="30"):
    buildClips(self.project, placed, frameRate, name=self.name(suffix))
    return self.name(suffix)

  def join(self, name, shot, kind, frames, place="centred", **more):
    return self.edit(name, lambda cut: edits.setTransition(cut, shot, kind, frames, place, more.get("easing", "linear"),
      more.get("softness"), more.get("pattern"), more.get("outgoingHandle"), more.get("incomingHandle")))

  def pieces(self, name):
    cut = loadTimeline(self.project, name)
    return [(piece.first, piece.end, piece.names) for piece in Layers(self.context(), cut).pieces(0, cut.length)]

  def halves(self, name, first=None, end=None):
    """What the top eight rows and the bottom eight rows of every frame of a stretch show, as (clip, frame)."""
    frames = [(frameWidth, frameHeight, bytes(frame.transpose(1, 2, 0).astype(numpy.uint8).tobytes()))
      for frame in composite(self.context(), name, first, end)]
    return [(identityIn(frame, 0, 0, frameWidth, 8), identityIn(frame, 0, frameHeight - 8, frameWidth, 8)) for frame in frames]


class MixTests(TransitionTestCase):
  def testACrossfadeMixesInTheIncomingShotAtTheLevelOfEachFramesProgressAndNeitherEndIsFull(self):
    # The ramp gives way to white over six frames about the cut at frame 10: frames 7 to 12, at sevenths of the way.
    name = self.stills([("V1", 0, 10, "ramp"), ("V1", 10, 10, "white")])
    self.join(name, 2, "crossfade", 6)
    self.assertEqual(self.pieces(name), [(0, 7, ["1"]), (7, 13, ["1>2"]), (13, 20, ["2"])])
    found = composite(self.context(), name)
    levels = [rounded(255 * share) for share in progress(6)]
    self.assertEqual(levels, [36, 73, 109, 146, 182, 219])
    for frame in range(20):
      level = 0 if frame < 7 else 255 if frame > 12 else levels[frame - 7]
      self.assertTrue((found[frame, 0] == merged(ramp, 255, level)).all() and (found[frame, 1] == merged(ramp.T, 255, level)).all()
        and (found[frame, 2] == level).all(), frame)

  def testATransitionLiesBeforeAboutOrAfterItsCutAndOfAnOddNumberTheOneMoreFrameLiesAfterIt(self):
    for place, frames, first in (("centred", 5, 8), ("endsAtCut", 4, 6), ("startsAtCut", 4, 10), ("centred", 1, 10)):
      name = self.stills([("V1", 0, 10, "blue"), ("V1", 10, 10, "white")], suffix=f"{place}{frames}")
      self.join(name, 2, "crossfade", frames, place)
      levels = [rounded(255 * share) for share in progress(frames)]
      self.assertEqual([int(frame[0, 3, 3]) for frame in composite(self.context(), name)],
        [0] * first + levels + [255] * (20 - first - frames), (place, frames))
    self.assertEqual([rounded(255 * share) for share in progress(1)], [128])

  def testAnEasedTransitionGoesByItsEasing(self):
    for easing, levels in (("easeIn", [5, 21, 47, 83, 130, 187]), ("easeOut", [68, 125, 172, 208, 234, 250]),
        ("easeInOut", [14, 51, 100, 155, 204, 241])):
      name = self.stills([("V1", 0, 10, "blue"), ("V1", 10, 10, "white")], suffix=easing)
      self.join(name, 2, "crossfade", 6, easing=easing)
      self.assertEqual(levels, [rounded(255 * share) for share in progress(6, easing)])
      self.assertEqual([int(frame[0, 3, 3]) for frame in composite(self.context(), name, 7, 13)], levels, easing)

  def testADipGoesToTheColourOverTheFirstHalfOfTheWayAndFromItOverTheSecond(self):
    for kind, colour in (("dipToBlack", 0), ("dipToWhite", 255)):
      name = self.stills([("V1", 0, 10, "ramp"), ("V1", 10, 10, "blue")], suffix=kind)
      self.join(name, 2, kind, 7, easing="linear")
      found = composite(self.context(), name, 7, 14)
      # At eighths of the way: to the colour at levels 64, 128 and 191, all colour on the middle frame, and from
      # it at 64, 128 and 191.
      down = [rounded(255 * min(1, 2 * share)) for share in progress(7)]
      up = [rounded(255 * max(0, 2 * share - 1)) for share in progress(7)]
      self.assertEqual((down, up), ([64, 128, 191, 255, 255, 255, 255], [0, 0, 0, 0, 64, 128, 191]))
      for frame in range(7):
        dipped = [merged(plane, colour, down[frame]) for plane in (ramp, ramp.T, numpy.zeros((64, 64), dtype=numpy.int64))]
        wanted = [merged(plane, level, up[frame]) for plane, level in zip(dipped, (0, 0, 255))]
        self.assertTrue(all((found[frame, channel] == wanted[channel]).all() for channel in range(3)), (kind, frame))
      self.assertTrue((found[3] == colour).all())

  def testAWipeSwitchesEveryPixelAtItsPlaceInTheOrderHardOrSoft(self):
    # Blue gives way to white, so the red of a pixel is the incoming shot's level there.
    cases = [(kind, softness) for kind in ("wipeRight", "wipeLeft", "wipeDown", "wipeUp") for softness in ("0", "1/4", "1")]
    cases += [("lumaWipe", "0"), ("lumaWipe", "1/3"), ("wipeRight", "0.001")]
    for kind, softness in cases:
      with self.subTest(kind=kind, softness=softness):
        name = self.stills([("V1", 0, 10, "blue"), ("V1", 10, 10, "white")], suffix=f"{kind}{softness.replace('/', 'over')}")
        self.join(name, 2, kind, 9, softness=Fraction(softness), pattern="pattern" if kind == "lumaWipe" else None)
        found = composite(self.context(), name, 5, 16)
        self.assertTrue((found[0, 0] == 0).all() and (found[10, 0] == 255).all())
        for frame, share in enumerate(progress(9), 1):
          wanted = wipeLevels(kind, Fraction(softness), share)
          self.assertTrue((found[frame, 0] == wanted).all() and (found[frame, 1] == wanted).all()
            and (found[frame, 2] == 255).all(), frame)
    # A hard wipe to the right goes a tenth of the way, 6.4 columns, a frame: a column is uncovered once the edge
    # has passed its centre.
    self.assertEqual([int((wipeLevels("wipeRight", Fraction(0), share)[0] == 255).sum()) for share in progress(9)],
      [6, 13, 19, 26, 32, 38, 45, 51, 58])
    # A soft edge a quarter of the way wide: on the middle frame the levels fall from 255 to 0 over 16 columns.
    self.assertEqual(wipeLevels("wipeRight", Fraction(1, 4), Fraction(1, 2))[0, 22:42].tolist(),
      [255, 255, 247, 231, 215, 199, 183, 167, 151, 135, 120, 104, 88, 72, 56, 40, 24, 8, 0, 0])

  def testAWipeInADraftOfAnotherSizeLiesWhereTheFullSizeHasIt(self):
    name = self.stills([("V1", 0, 10, "blue"), ("V1", 10, 10, "white")], size=(128, 128))
    self.join(name, 2, "wipeDown", 7, softness=Fraction(1, 8))
    draft = composite(self.context(), name, 7, 14, profile=Profile(64, False, "draft", False))
    for frame, share in enumerate(progress(7)):
      self.assertTrue((draft[frame, 0] == wipeLevels("wipeDown", Fraction(1, 8), share)).all(), frame)


class HandleTests(TransitionTestCase):
  # A hard wipe downwards uncovers the incoming shot from the top: for the eight frames of these transitions the top
  # eight rows show the incoming shot and the bottom eight the outgoing one.
  def joined(self, suffix, outgoing=("plain", "1", "1"), incoming=("late", "1", "1"), place="centred", **handles):
    name = self.clips([("V1", 0, 20, *outgoing), ("V1", 20, 20, *incoming)], suffix=suffix)
    self.join(name, 2, "wipeDown", 8, place, softness=Fraction(0), **handles)
    return name

  def testEachShotGoesOnBeyondItsOwnFramesByItsSource(self):
    name = self.joined("")
    self.assertEqual(self.pieces(name), [(0, 16, ["1"]), (16, 24, ["1>2"]), (24, 40, ["2"])])
    # plain runs from its frame 30: frames 46 to 53 under the transition, though the shot's own last is 49. late
    # starts on its frame 24 on the cut's frame 20: four frames earlier it shows the frame at 1 - 4/30 s.
    self.assertEqual(self.halves(name, 14, 26), [((1, 44), (1, 44)), ((1, 45), (1, 45))]
      + [((3, math.floor((1 + Fraction(frame - 20, 30)) * 24)), (1, 30 + frame)) for frame in range(16, 24)]
      + [((3, 27), (3, 27)), ((3, 28), (3, 28))])

  def testAHeldHandleShowsTheEdgeFrame(self):
    name = self.joined("held", outgoingHandle="hold", incomingHandle="hold")
    self.assertEqual(self.halves(name, 16, 24), [((3, 24), (1, 46 + k)) for k in range(4)]
      + [((3, 24 + 4 * k // 5), (1, 49)) for k in range(4)])

  def testAHandleFollowsItsShotsSpeedBackwardsOrHeld(self):
    # The outgoing shot runs backwards from its frame 60 and goes on backwards; the incoming one is a held frame.
    name = self.joined("backwards", outgoing=("plain", "2", "-1"), incoming=("jitter", "0.5", "0"))
    self.assertEqual(self.halves(name, 16, 24), [((4, 14), (1, 60 - frame)) for frame in range(16, 24)])

  def testAHandleThatTheClipDoesNotHoldIsRefusedAndHeldInsteadWhenAskedFor(self):
    # plain has 90 frames; the outgoing shot shows its last twenty, and the incoming one starts at its clip's start.
    name = self.clips([("V1", 0, 20, "plain", "7/3", "1"), ("V1", 20, 20, "late", "0", "1")])
    self.assertEqual(self.refusal(lambda: self.join(name, 2, "crossfade", 8)), "take a of shot 1 needs plain from 7/3 to "
      "3.1, with the frames its transitions show of it beyond its own, and the clip runs from 0 to 3")
    self.assertEqual(self.refusal(lambda: self.join(name, 2, "crossfade", 8, outgoingHandle="hold")), "take a of shot 2 "
      "needs late from -2/15 to 19/30, with the frames its transitions show of it beyond its own, and the clip runs "
      "from 0 to 3.75")
    self.assertIsNone(loadTimeline(self.project, name).located(2)[1].transition)
    self.join(name, 2, "wipeDown", 8, softness=Fraction(0), outgoingHandle="hold", incomingHandle="hold")
    self.assertEqual(self.halves(name, 16, 24), [((3, 0), (1, 86 + k)) for k in range(4)]
      + [((3, 4 * k // 5), (1, 89)) for k in range(4)])
    # At the cut's edges nothing beyond a shot is needed.
    for place in ("endsAtCut", "startsAtCut"):
      other = self.clips([("V1", 0, 20, "plain", "7/3", "1"), ("V1", 20, 20, "late", "0", "1")], suffix=place)
      wrong, right = (("incomingHandle", "outgoingHandle") if place == "endsAtCut" else ("outgoingHandle", "incomingHandle"))
      self.join(other, 2, "wipeDown", 6, place, softness=Fraction(0), **{wrong: "hold"})
      first = 14 if place == "endsAtCut" else 20
      self.assertEqual(self.halves(other, first, first + 6), [((3, 0), (1, 84 + k)) for k in range(6)] if place == "endsAtCut"
        else [((3, 4 * k // 5), (1, 89)) for k in range(6)])
      self.assertEqual(loadTimeline(self.project, other).located(2)[1].transition.model_dump()[right], None)

  def testAStillAndAShotWithPicturesMadeBetweenItsFramesTakePartInATransition(self):
    name = self.clips([("V1", 0, 20, "still", "0", "1"), ("V1", 20, 20, "plain", "1", "1/2")])
    self.edit(name, lambda cut: edits.setInBetweens(cut, 2, "blend"))
    self.assertEqual(self.refusal(lambda: self.join(name, 2, "wipeDown", 8, softness=Fraction(0), incomingHandle="hold")),
      "shot 2 shows generated pictures between its source frames (inBetweens blend), and a transition holds its edge "
      "frame; with generated pictures a transition takes the source as it goes on (the handle source)")
    self.join(name, 2, "wipeDown", 8, softness=Fraction(0))
    found = self.halves(name, 16, 24)
    # The incoming shot shows the time of frame 30 + (frame - 20) / 2: a source frame on every second frame.
    self.assertEqual(([bottom for _, bottom in found], [top for top, _ in found][::2]), ([(7, 0)] * 8,
      [(1, 28), (1, 29), (1, 30), (1, 31)]))


class StackTests(TransitionTestCase):
  def testWhatIsMixedIsTheFrameWithEachShotOnItSoShotsKeepTheirAlphaBlendAndPlaceAndUpperLayersLieOnTheResult(self):
    # Over blue, the narrow orange picture, screened, gives way to the window with its alpha, moved four pixels to
    # the right, under white at an opacity of a fifth.
    name = self.stills([("V1", 0, 12, "blue"), ("V2", 0, 6, "narrow"), ("V2", 6, 6, "window"), ("V3", 0, 12, "white")])
    self.edit(name, lambda cut: edits.setBlend(cut, 2, None, "screen"))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 3, None, "positionX", Fraction(4)))
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 4, None, "opacity", Fraction(1, 5)))
    self.join(name, 3, "crossfade", 4)
    self.assertEqual(self.pieces(name), [(0, 4, ["1", "2", "4"]), (4, 8, ["1", "2>3", "4"]), (8, 12, ["1", "3", "4"])])
    found = composite(self.context(), name)
    for channel in range(3):
      outgoing, incoming = self.screened(channel), self.windowed(channel)
      for frame, level in ((2, 0), (4, 51), (5, 102), (6, 153), (7, 204), (9, 255)):
        self.assertTrue((found[frame, channel] == merged(merged(outgoing, incoming, level), 255, 51)).all(), (frame, channel))
    self.assertTrue((self.screened(0) != self.windowed(0)).any())

  def screened(self, channel):
    """Blue with the orange picture, 32 columns wide in the middle of the frame, screened onto it."""
    blue, orange = (0, 0, 255)[channel], (255, 128, 0)[channel]
    picture = numpy.full((64, 64), blue, dtype=numpy.int64)
    picture[:, 16:48] = 255 - (255 - blue) * (255 - orange) // 255
    return picture

  def windowed(self, channel):
    """Blue with the window laid on it four pixels to the right of where it lay: the ramp, opaque in its left half
    and with the alpha 4 * y in its right."""
    column, row = numpy.meshgrid(numpy.arange(64) - 4, numpy.arange(64))
    alpha = numpy.where(column < 0, 0, numpy.where(column < 32, 255, 4 * row))
    return merged((0, 0, 255)[channel], (4 * numpy.maximum(column, 0), 4 * row, 0 * row)[channel], alpha)

  def testATransitionBetweenTwoShotsThatBothCoverTheFrameHidesWhatIsBelowIt(self):
    name = self.stills([("V1", 0, 12, "blue"), ("V2", 0, 6, "ramp"), ("V2", 6, 6, "white"), ("V1", 12, 12, "blue"),
      ("V2", 12, 6, "narrow"), ("V2", 18, 6, "white")])
    self.join(name, 3, "dipToBlack", 4)
    self.join(name, 6, "crossfade", 4)
    self.assertEqual(self.pieces(name), [(0, 4, ["2"]), (4, 8, ["2>3"]), (8, 12, ["3"]), (12, 16, ["4", "5"]),
      (16, 20, ["4", "5>6"]), (20, 24, ["6"])])
    found = composite(self.context(), name, 16, 20)
    # narrow leaves the blue below it showing at its sides, and the crossfade to white goes from that.
    self.assertEqual([found[k, :, 5, 5].tolist() for k in range(4)], [[merged(0, 255, level), merged(0, 255, level), 255]
      for level in (51, 102, 153, 204)])

  def testATransitionIsAPieceOfItsOwnWhoseNameCoversBothShotsAndTheRamp(self):
    placed = [("V1", 0, 12, "plain", "1", "1"), ("V1", 12, 12, "late", "1", "1"), ("V1", 24, 12, "jitter", "0.2", "1")]
    name = self.clips(placed)
    render = lambda: cutReview.renderCut(self.context(), name, None, None, None)
    self.assertEqual((render()["piecesRendered"], render()["piecesRendered"]), (3, 0))
    self.join(name, 2, "crossfade", 6)
    # The two shots are now seen alone on fewer frames, and the transition is a third piece; shot 3 is as it was.
    self.assertEqual((self.pieces(name), render()["piecesRendered"], render()["piecesRendered"]),
      ([(0, 9, ["1"]), (9, 15, ["1>2"]), (15, 24, ["2"]), (24, 36, ["3"])], 3, 0))
    def key():
      renderer = cutRender.CutRenderer(self.context(), loadTimeline(self.project, name))
      return [renderer.pieceKey(piece, Profile(None, False, "final", True)) for piece in renderer.stretchPieces(0, 36)]
    keys = {"crossfade": key()}
    changes = {"eased": lambda: self.join(name, 2, "crossfade", 6, easing="easeIn"),
      "dip": lambda: self.join(name, 2, "dipToBlack", 6), "wipe": lambda: self.join(name, 2, "wipeLeft", 6),
      "soft": lambda: self.join(name, 2, "wipeLeft", 6, softness=Fraction(1, 2)),
      "luma": lambda: self.join(name, 2, "lumaWipe", 6, softness=Fraction(1, 2), pattern="pattern"),
      "otherPattern": lambda: self.join(name, 2, "lumaWipe", 6, softness=Fraction(1, 2), pattern="still"),
      "heldOut": lambda: self.join(name, 2, "lumaWipe", 6, softness=Fraction(1, 2), pattern="still", outgoingHandle="hold"),
      "heldIn": lambda: self.join(name, 2, "lumaWipe", 6, softness=Fraction(1, 2), pattern="still", outgoingHandle="hold",
        incomingHandle="hold"),
      "slipped": lambda: self.edit(name, lambda cut: edits.slipShot(cut, 1, None, Fraction(1, 30)))}
    for what, change in changes.items():
      change()
      keys[what] = key()
      self.assertEqual(keys[what][3], keys["crossfade"][3], what)
    self.assertEqual(len({found[1] for found in keys.values()}), len(keys))
    # Only the slip of the outgoing shot changed a piece beside the transition's own.
    self.assertEqual([what for what in keys if (keys[what][0], keys[what][2]) != (keys["crossfade"][0], keys["crossfade"][2])],
      ["slipped"])
    self.assertEqual(keys["slipped"][2], keys["crossfade"][2])
    self.assertEqual(render()["piecesRendered"], 2)

  def testAWipesPatternIsProvenAndASourceThatIsNoStillOrNotLoggedIsRefused(self):
    name = self.stills([("V1", 0, 10, "blue"), ("V1", 10, 10, "white")])
    self.assertEqual(self.refusal(lambda: self.join(name, 2, "lumaWipe", 6, pattern="plain")),
      "shot 2 comes in by a wipe whose pattern, plain, is no still; a pattern is one grey picture")
    # A shot of one colour has no source of its own to check, and its wipe's pattern is checked all the same.
    self.edit(name, lambda cut: edits.placeShot(cut, "V1", 20, 10, edits.newTake("a", None, Fraction(0), False,
      fill="#FF0000"), Fraction(1), "place", "track"))
    self.assertEqual(self.refusal(lambda: self.join(name, 3, "lumaWipe", 6, pattern="plain")),
      "shot 3 comes in by a wipe whose pattern, plain, is no still; a pattern is one grey picture")
    self.assertEqual(self.refusal(lambda: self.join(name, 2, "lumaWipe", 6, pattern="clouds")),
      f"no source named clouds is logged in {self.project}")
    self.join(name, 2, "lumaWipe", 6, pattern="pattern")
    renderer = cutRender.CutRenderer(self.context(), loadTimeline(self.project, name))
    proofs = renderer.compiled(renderer.stretchPieces(7, 13)[0], Profile(None, False, "final", False)).graph.proofs
    self.assertEqual([(proof.role, proof.entry.shot, proof.wanted) for proof in proofs],
      [("shown", 1, [0]), ("shown", 2, [0]), ("pattern", 2, [0])])


class TransitionCheckTests(TransitionTestCase):
  def check(self, name):
    return timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))

  def testATransitionIsReportedWithItsHandlesAndTheCutItLiesAbout(self):
    name = self.clips([("V1", 0, 20, "plain", "1", "1"), ("V1", 20, 20, "late", "1", "1"), ("V1", 40, 6, "jitter", "0.5", "1")])
    self.join(name, 2, "wipeUp", 8, softness=Fraction(1, 4), incomingHandle="hold")
    self.join(name, 3, "dipToWhite", 10, "endsAtCut")
    found = self.check(name)
    self.assertEqual(found["transitions"], [
      {"shot": 2, "fromShot": 1, "kind": "wipeUp", "frames": 8, "place": "centred", "easing": "linear", "softness": "0.25",
        "pattern": None, "cutFrame": 20, "firstFrame": 16, "lastFrame": 23, "shorterShots": [], "flaggedInHandles": [],
        "outgoingHandle": {"kind": "source", "frames": 4, "sourceFrames": [50, 53]},
        "incomingHandle": {"kind": "hold", "frames": 4, "sourceFrames": [24, 24]}},
      {"shot": 3, "fromShot": 2, "kind": "dipToWhite", "frames": 10, "place": "endsAtCut", "easing": "linear",
        "softness": None, "pattern": None, "cutFrame": 40, "firstFrame": 30, "lastFrame": 39, "shorterShots": [3],
        "flaggedInHandles": [], "outgoingHandle": {"kind": None, "frames": 0},
        "incomingHandle": {"kind": "source", "frames": 10, "sourceFrames": [5, 13]}}])
    self.assertEqual([(cut["frame"], cut["from"], cut["to"], cut.get("transitions")) for cut in found["cuts"]],
      [(20, [1], [2], [{"shot": 2, "kind": "wipeUp", "firstFrame": 16, "lastFrame": 23}]),
      (40, [2], [3], [{"shot": 3, "kind": "dipToWhite", "firstFrame": 30, "lastFrame": 39}])])
    self.assertEqual((found["layered"], found["gaps"], found["sourceProblems"]), ([], [], []))

  def testATransitionOfAShotWithItselfAndAHandleThatReachesFlaggedFramesAreDoubtful(self):
    # The faulty clip is black from its frame 20: a shot of its frames 4 to 19, split at its frame 12, and then a
    # shot of the plain clip. The transition at the split mixes each frame with itself; the one into the plain
    # clip shows the faulty clip's black frames 20 to 22.
    name = self.clips([("V1", 0, 16, "faulty", "2/15", "1"), ("V1", 16, 12, "plain", "1", "1")])
    self.edit(name, lambda cut: edits.splitShot(cut, 1, 8))
    self.join(name, 3, "crossfade", 4)
    self.join(name, 2, "crossfade", 6)
    found = self.check(name)
    self.assertEqual([(across["shot"], across.get("framesShowingOneSourceFrameOnBothSides"), across.get("sourceFramesOnBothSides"),
      across["flaggedInHandles"]) for across in found["transitions"]], [(3, 4, 4, []), (2, None, None, [
      {"shot": 3, "source": "faulty", "kind": "black", "sourceFrames": [20, 22], "cutFrames": [16, 18]},
      {"shot": 3, "source": "faulty", "kind": "frozen", "sourceFrames": [20, 22], "cutFrames": [16, 18]}])])
    # Among everything the shot shows, the change to black is seen too, on the first frame of the handle.
    self.assertEqual([flag for flag in found["flaggedFrames"] if flag["shot"] == 3], [
      {"shot": 3, "source": "faulty", "kind": "shotChange", "sourceFrames": [20, 20], "cutFrames": [16, 16]},
      {"shot": 3, "source": "faulty", "kind": "black", "sourceFrames": [20, 22], "cutFrames": [16, 18]},
      {"shot": 3, "source": "faulty", "kind": "frozen", "sourceFrames": [20, 22], "cutFrames": [16, 18]}])
    # Reuse counts the frames a handle shows: shots 1 and 3 share the frames either side of the split.
    self.assertEqual(found["reuse"], [{"source": "faulty", "shots": [1, 3], "showingTheSameFrames": [
      {"shots": [1, 3], "frames": 4}]}])


class TransitionReviewTests(TransitionTestCase):
  def pixels(self, result):
    raw = runFFmpeg(["-i", result["file"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return numpy.frombuffer(raw, dtype=numpy.uint8).reshape(result["height"], result["width"], 3).astype(numpy.int64)

  def testATransitionStripShowsEveryFrameOfItWithWhatItMixesBy(self):
    name = self.stills([("V1", 0, 10, "blue"), ("V1", 10, 10, "white")])
    self.join(name, 2, "crossfade", 6)
    result = cutReview.transitionStrip(self.context(), name, 2, 4, 64, None)
    self.assertEqual({key: value for key, value in result.items() if key not in ("file", "tiles")}, {"width": 256,
      "height": 2 * (64 + 3 * sourceFrames.labelLineHeight), "tileWidth": 64, "tileHeight": 64 + 3 * sourceFrames.labelLineHeight,
      "shot": 2, "fromShot": 1, "kind": "crossfade", "cutFrame": 10, "firstFrame": 7, "lastFrame": 12, "framesFollowing": 0,
      "nextFirstFrame": None})
    self.assertEqual([(tile["row"], tile["column"], tile["frame"], tile["shots"], tile["inTransition"], tile["progress"],
      tile["weight"]) for tile in result["tiles"]], [(0, 0, 6, [1], False, None, None), (0, 1, 7, [1, 2], True, "1/7", 36),
      (0, 2, 8, [1, 2], True, "2/7", 73), (0, 3, 9, [1, 2], True, "3/7", 109), (1, 0, 10, [1, 2], True, "4/7", 146),
      (1, 1, 11, [1, 2], True, "5/7", 182), (1, 2, 12, [1, 2], True, "6/7", 219), (1, 3, 13, [2], False, None, None)])
    picture = self.pixels(result)
    # The red of each tile's picture is near the level it was mixed at: the draft is encoded.
    tall = 64 + 3 * sourceFrames.labelLineHeight
    reds = [int(picture[row * tall + 30, column * 64 + 30, 0]) for row in (0, 1) for column in range(4)]
    self.assertTrue(all(abs(red - level) <= 6 for red, level in zip(reds, (0, 36, 73, 109, 146, 182, 219, 255))), reds)
    self.assertEqual(cutReview.transitionStrip(self.context(), name, 2, 4, 64, 11)["tiles"][0]["frame"], 11)
    self.assertEqual([self.refusal(lambda: cutReview.transitionStrip(self.context(), name, *arguments)) for arguments in
      ((1, 4, 64, None), (2, 4, 64, 3))], ["shot 1 comes in by a cut; it has no transition to show",
      "the transition into shot 2 is shown from frame 6 to 13, got 3"])

  def testTheNotesOfAStripSayWhatADipAndAWipeMixBy(self):
    self.assertEqual([cutReview.weightNote(kind, weight) for kind, weight in (("crossfade", 36), ("dipToBlack", (128, 0)),
      ("dipToWhite", (255, 64)), ("wipeLeft", 16384), ("lumaWipe", 65536))], ["in 36/255", "dip 128/255", "in 64/255",
      "wipe 0.250", "wipe 1.000"])

  def testAMatchCutPictureLaysTheLastFrameBeforeACutOverTheFirstAfterIt(self):
    # The ramp moved eight pixels to the right is cut to the ramp where it lies; the outgoing shot fades out, and
    # is shown at full opacity all the same.
    name = self.stills([("V1", 0, 10, "ramp"), ("V1", 10, 10, "ramp"), ("V2", 30, 5, "blue")])
    self.edit(name, lambda cut: edits.clearKeyframes(cut, 1, None, "positionX", Fraction(8)))
    keyed(self.project, name, "opacity", [(0, 1, "linear"), (9, 0, "linear")], shot=1)
    result = cutReview.matchCutPicture(self.context(), name, 2, None, 64)
    tall = 64 + 2 * sourceFrames.labelLineHeight
    self.assertEqual({key: value for key, value in result.items() if key != "file"}, {"width": 256, "height": tall,
      "tileWidth": 64, "tileHeight": tall, "outgoing": {"shot": 1, "frame": 9, "source": "ramp", "sourceFrame": 0},
      "incoming": {"shot": 2, "frame": 10, "source": "ramp", "sourceFrame": 0},
      "columns": ["outgoing", "incoming", "halfAndHalf", "difference"]})
    self.assertEqual(os.path.basename(result["file"]), "match0001to0002w64.png")
    picture = self.pixels(result)
    moved = numpy.array([[4 * (x - 8) if x >= 8 else 0 for x in range(64)]] * 64)
    tiles = [picture[:64, column * 64:column * 64 + 64, 0] for column in range(4)]
    self.assertTrue((tiles[0] == moved).all() and (tiles[1] == ramp).all() and (tiles[2] == merged(moved, ramp, 128)).all()
      and (tiles[3] == abs(moved - ramp)).all())
    across = cutReview.matchCutPicture(self.context(), name, 3, 1, 64)
    self.assertEqual((across["outgoing"]["shot"], across["incoming"], os.path.basename(across["file"])),
      (1, {"shot": 3, "frame": 30, "source": "blue", "sourceFrame": 0}, "match0001to0003w64.png"))
    self.assertEqual(self.refusal(lambda: cutReview.matchCutPicture(self.context(), name, 3, None, 64)),
      "no shot of track V2 ends where shot 3 starts, at frame 30; name the shot whose last frame it is to be laid over "
      "as fromShot")

  def testALayerSheetOfAFrameInATransitionShowsBothShots(self):
    name = self.stills([("V1", 0, 10, "blue"), ("V1", 10, 10, "narrow")])
    self.join(name, 2, "dipToBlack", 6)
    result = cutReview.cutLayerSheet(self.context(), name, None, 9, 64)
    self.assertEqual((result["layers"], result["resultColumn"], result["hidden"]), ([
      {"column": 0, "shot": 1, "track": "V1", "blend": "normal", "opacityLevel": 255, "isTransformed": False,
        "transition": "dipToBlack"},
      {"column": 1, "shot": 2, "track": "V1", "blend": "normal", "opacityLevel": 255, "isTransformed": False,
        "transition": "dipToBlack"}], 2, []))

  def testAPreviewNamesATransitionByBothItsShots(self):
    name = self.clips([("V1", 0, 12, "plain", "1", "1"), ("V1", 12, 12, "late", "1", "1")])
    self.join(name, 2, "crossfade", 4)
    cut = loadTimeline(self.project, name)
    self.assertEqual([cutRender.shotText(piece.names) for piece in Layers(self.context(), cut).pieces(0, 24)], ["1", "1>2", "2"])
    result = cutReview.renderCut(self.context(), name, None, None, 192)
    self.assertEqual((result["pieces"], result["shots"], result["frames"]), (3, [1, 2], 24))


if __name__ == "__main__":
  unittest.main()
