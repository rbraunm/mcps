"""The cut as it is rendered: which source frame each frame shows, what an edit makes again, what is refused, a render
stopped halfway, and one frame in every parting of the cut."""
import os
import random
import shutil
import subprocess
import sys
import time
import unittest
from fractions import Fraction

import numpy

from layerCut import keyed, plain
from standardCut import black, build, expected, sources
from syntheticMedia import identitiesOfVideo, loggedProject, roots, standardSources, tools
from videoEdit import cutReview, mediaCache, sourceLibrary
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer, renderSize
from videoEdit.engine import Scene, builtEngine
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import changeTimeline, loadTimeline


def edit(project, operation, name="main"):
  changeTimeline(project, name, operation)


def cached(project, kind="pieces"):
  """{folder of the cache: its files} for the folders of pieces, or of sound, that hold any."""
  root = os.path.join(project, "cache", kind)
  return {name: sorted(os.listdir(os.path.join(root, name))) for name in sorted(os.listdir(root))} \
    if os.path.isdir(root) else {}


def halfMade(project):
  """The files under a project's derived folders that still carry the name they were being made under."""
  return sorted(os.path.join(folder, fileName) for name in ("review", "renders", "cache")
    for folder, _, fileNames in os.walk(os.path.join(project, name)) for fileName in fileNames if ".partial." in fileName)


def rendersIn(project):
  """The process numbers of every ffmpeg that is working in a project's folder."""
  listed = ("Get-CimInstance Win32_Process -Filter \"Name='ffmpeg.exe'\" | Where-Object { $_.CommandLine -like '*"
    + os.path.basename(project) + "*' } | ForEach-Object { $_.ProcessId }")
  return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", listed], capture_output=True,
    text=True).stdout.split()


def isWholeVideo(path):
  """Whether a file is a video ffprobe can read to its end, as one that ffmpeg finished writing is."""
  try:
    tools.runFFprobe(["-show_entries", "format=duration", path])
  except MediaError:
    return False
  return True


class CutTestCase(unittest.TestCase):
  def setUp(self):
    self.holder, self.context = loggedProject(roots, **sources)
    self.project = self.holder.name
    build(self.project)

  def tearDown(self):
    self.holder.cleanup()

  def fresh(self):
    self.context = ProjectContext(tools, roots, self.project)
    return self.context

  def render(self, first=None, end=None, previewWidth=None, name="main"):
    return cutReview.renderCut(self.fresh(), name, first, end, previewWidth)

  def flip(self, path):
    """Changes the last byte of a file behind an unchanged size and modified time."""
    moment = os.stat(path).st_mtime_ns
    with open(path, "r+b") as held:
      held.seek(-1, os.SEEK_END)
      byte = held.read(1)[0]
      held.seek(-1, os.SEEK_END)
      held.write(bytes([byte ^ 255]))
    os.utime(path, ns=(moment, moment))


class RenderTests(CutTestCase):
  def testEveryFrameIsTheSourceFrameTheTimelineNamesInTheWholeAndInAStretch(self):
    whole, stretch = self.render(), self.render(40, 60)
    self.assertEqual((identitiesOfVideo(whole["file"]), identitiesOfVideo(stretch["file"])), (expected, expected[40:60]))
    self.assertEqual((whole["pieces"], whole["framesWithoutAShot"], whole["shots"]), (11, 5, [1, 9, 2, 3, 4, 5, 6, 7, 8]))

  def testAnEditMakesAgainWhatItTouchedAndNothingFromBeforeItIsShown(self):
    self.assertEqual((self.render()["piecesRendered"], self.render()["piecesRendered"]), (11, 0))
    edit(self.project, lambda cut: edits.trimShot(cut, 4, "end", -2, "trim", "track"))
    edit(self.project, lambda cut: edits.slipShot(cut, 1, None, Fraction(-1, 10)))
    changed = self.render()
    wanted = [(1, 7 + k) for k in range(5)] + expected[5:11] + [(1, 18 + k) for k in range(4)] + expected[15:65] + [black] * 2 + expected[67:]
    self.assertEqual((changed["piecesRendered"], identitiesOfVideo(changed["file"])), (4, wanted))
    clip = os.path.join(self.project, "media", "plain.mp4")
    shutil.copyfile(os.path.join(standardSources(), "ntsc.mp4"), clip)
    sourceLibrary.logSource(tools, roots, self.project, clip, "plain", True)
    self.assertEqual([name for name, _ in identitiesOfVideo(self.render()["file"])[:5]], [2] * 5)

  def testDamagedMediaIsRefusedAndADamagedCacheIsMadeAgain(self):
    self.render()
    folder = os.path.join(self.project, "cache", "pieces", "whole-full-plain-final")
    pieces = [os.path.join(folder, name) for name in cached(self.project)["whole-full-plain-final"]]
    self.flip(pieces[5])
    with open(pieces[3], "r+b") as piece:
      piece.truncate(os.path.getsize(pieces[3]) // 2)
    again = self.render()
    self.assertEqual((again["cacheFilesThatFailedTheirProof"], identitiesOfVideo(again["file"])), (2, expected))
    clip = os.path.join(self.project, "media", "plain.mp4")
    logged = sourceLibrary.loadSource(self.project, "plain").measured.identity
    self.flip(clip)
    with self.assertRaises(ProjectError) as raised:
      self.render()
    self.assertEqual(str(raised.exception), f"{clip} does not hold what was logged as plain: that had the SHA-256 "
      f"{logged.sha256}, and the file read whole for this render has {mediaCache.hashOf(clip)}; log it again with "
      "replace")

  def testAFrameIsTheSameToTheLastBitHoweverTheCutIsParted(self):
    renderer = CutRenderer(self.context, loadTimeline(self.project, self.everything()))
    length, order = renderer.timeline.length, random.Random(5)
    whole = self.deep(renderer, 0, length)
    cuts = sorted(order.sample(range(1, length), 11))
    stretches = list(zip([0, *cuts], [*cuts, length]))
    order.shuffle(stretches)
    for first, end in stretches:
      for frame, found in zip(range(first, end), self.deep(renderer, first, end)):
        self.assertTrue((found == whole[frame]).all(), (first, end, frame, int(abs(found.astype(int) - whole[frame]).max())))

  def everything(self):
    """A timeline whose shots do all a layer can do, much of it changing on every frame."""
    name = "everything"
    build(self.project, [("V1", 0, 40, "plain", "0", "1"), ("V1", 40, 30, "late", "1", "1"), ("V2", 5, 50, "wide", "0", "1/2"),
      ("V3", 10, 50, "ntsc", "0", "1")], name=name)
    edit(self.project, lambda cut: edits.setTransition(cut, 2, "crossfade", 10, "centred", "easeInOut", None, None, None, None), name)
    edit(self.project, lambda cut: edits.setLook(cut, 3, None, "blur", {"amount": Fraction(1)}, False), name)
    keyed(self.project, name, "blur", [(0, 0, "linear"), (20, 0, "linear"), (40, "13.7", "linear")], shot=3)
    edit(self.project, lambda cut: edits.setLook(cut, None, "V1", "glow", {"amount": Fraction(1), "radius": Fraction(2)}, False), name)
    keyed(self.project, name, "glow.radius", [(0, 2, "linear"), (69, 21, "linear")], track="V1")
    edit(self.project, lambda cut: edits.setLook(cut, None, "V1", "grain", {"amount": Fraction(5)}, False), name)
    edit(self.project, lambda cut: edits.setLook(cut, 4, None, "sharpen", {"amount": Fraction(2)}, False), name)
    for value, keys in (("scale", [(0, 1, "linear"), (49, "3.3", "easeIn")]), ("rotation", [(0, 0, "linear"), (49, 35, "linear")]),
        ("positionX", [(0, 0, "linear"), (49, "22.3", "easeOut")]), ("opacity", [(0, 0, "linear"), (30, 1, "linear")])):
      keyed(self.project, name, value, keys, shot=4)
    edit(self.project, lambda cut: edits.setMask(cut, 4, None, edits.newMask("ellipse", "add", False, "picture", Fraction(9),
      [Fraction(96), Fraction(54)], [Fraction(80), Fraction(70)], None, None, None, None, None)), name)
    keyed(self.project, name, "mask1.centreX", [(0, 80, "linear"), (49, "110.5", "linear")], shot=4)
    edit(self.project, lambda cut: edits.setColour(cut, 1, None, {"exposure": Fraction(1, 2)}, {}, None, False), name)
    keyed(self.project, name, "saturation", [(0, "0.4", "linear"), (39, "1.7", "linear")], shot=1)
    return name

  def deep(self, renderer, first, end):
    """The frames of a stretch, piece by piece, as the engine hands them to the encoder, at 16 bits a channel."""
    size, found = renderSize(renderer.timeline, plain), []
    for piece in renderer.stretchPieces(first, end):
      scene = Scene(builtEngine(), piece.frames)
      image = renderer.compositor.picture(scene, piece, size)
      found += list(numpy.frombuffer(scene.carriedOut(tools, scene.pack(image, 0)), dtype=numpy.uint16).reshape(piece.frames, -1))
    return found


class KilledRenderTests(CutTestCase):
  """A render of forty-eight shots at 1920 by 1080, long enough to be stopped halfway."""
  shotCount = 48

  def setUp(self):
    super().setUp()
    # Every shot starts on another frame of its clip, so no two pieces are one file.
    build(self.project, [("V1", 45 * number, 45, ("plain", "ntsc")[number % 2], f"{number}/40", "1")
      for number in range(self.shotCount)], name="big", size=(1920, 1080))
    self.wanted = [((1, 2)[number % 2], int((Fraction(number, 40) + Fraction(k, 30))
      * (Fraction(30), Fraction(30000, 1001))[number % 2])) for number in range(self.shotCount) for k in range(45)]

  def testARenderStoppedHalfwayTakesItsFFmpegsWithItAndLeavesHalfMadeFilesThatTheNextRenderRemoves(self):
    child = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
      "renderInAnotherProcess.py"), self.project, "big"], stdout=subprocess.PIPE, text=True,
      cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
      env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    try:
      self.assertEqual(child.stdout.readline(), "rendering\n")
      beingMade = lambda: [path for path in halfMade(self.project) if os.path.getsize(path) > 0]
      deadline = time.monotonic() + 120
      while not beingMade():
        self.assertIsNone(child.poll(), "the render ended before a piece of it was seen half made")
        self.assertLess(time.monotonic(), deadline)
        time.sleep(0.05)
      # Another render of the project can be made meanwhile, and the first goes on.
      self.assertEqual(identitiesOfVideo(self.render(0, 30, previewWidth=96)["file"], scaled=True), expected[:30])
      stillRendering, working = child.poll() is None, len(rendersIn(self.project))
    finally:
      # The rendering process alone is stopped, as a server is whose session closes: nothing here stops the
      # ffmpegs it started, which belong to its job and end with it.
      child.kill()
      child.wait()
      child.stdout.close()
    deadline = time.monotonic() + 30
    while rendersIn(self.project) and time.monotonic() < deadline:
      time.sleep(0.1)
    left = halfMade(self.project)
    finished = cached(self.project)["whole-full-plain-final"]
    self.assertEqual((stillRendering, working > 0, rendersIn(self.project), len(left) > 0, [name for name in os.listdir(
      os.path.join(self.project, "renders", "big")) if ".partial." not in name]), (True, True, [], True, []))
    # An ffmpeg that had outlived the render would have written its piece to the end, and by the time no ffmpeg
    # is left every piece left half made would be a whole video. (One may be whole all the same: a piece whose
    # ffmpeg had just finished when the render was stopped, before the piece was given its name.) The ffmpegs that
    # ended with the render left theirs cut off in the middle, which nothing reads as a video.
    self.assertTrue([path for path in left if path.endswith(".mp4") and not isWholeVideo(path)], left)
    result = self.render(name="big")
    self.assertEqual((halfMade(self.project), result["pieces"], result["piecesFromCache"],
      result["cacheFilesThatFailedTheirProof"]), ([], self.shotCount, len([name for name in finished
      if ".partial." not in name]), 0))
    self.assertEqual(identitiesOfVideo(result["file"], scaled=True), self.wanted)


if __name__ == "__main__":
  unittest.main()
