"""One scene as levels and one mix as samples: layers, colour and a title where the timeline puts them, and every sound on
its sample at its level."""
import json
import math
import os
import struct
import unittest
import wave
from fractions import Fraction

import numpy

import editSurface
from editSurface.editing import run
from layerCut import LevelTestCase, build, composite, keyed, merged
from syntheticMedia import layerProject, layerSide, roots, runFFmpeg, tools
from videoEdit import cutSound, songMap, sourceLibrary
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer
from videoEdit.projectContext import ProjectContext
from videoEdit.timelineModel import SoundFilter, TitleFont, changeTimeline, createTimeline, loadTimeline

consolas = TitleFont(family="Consolas", bold=False, italic=False, file=None)
ramp = lambda count: [(k % 20000) - 10000 for k in range(count)]


def writeSound(path, rate, samples):
  with wave.open(path, "wb") as track:
    track.setparams((1, 2, rate, 0, "NONE", ""))
    track.writeframes(struct.pack(f"<{len(samples)}h", *samples))
  return path


class SceneTests(LevelTestCase):
  def testLayersColourAndATitleAreTheLevelsTheirRulesGive(self):
    holder, context = layerProject(roots, ramp="ramp.png", white="white.png", blue="blue.png")
    self.addCleanup(holder.cleanup)
    build(holder.name, [("V1", 0, 3, "ramp"), ("V2", 0, 3, "white"), ("V3", 0, 3, "blue")])
    edit = lambda operation: changeTimeline(holder.name, "main", operation)
    edit(lambda cut: edits.setColour(cut, 1, None, {"exposure": Fraction(-1)}, {}, None, False))
    keyed(holder.name, "main", "opacity", [(0, "0", "linear"), (2, "1/2", "linear")], shot=2)
    edit(lambda cut: edits.setMask(cut, 3, None, edits.newMask("rectangle", "add", False, "frame", Fraction(0),
      [Fraction(56), Fraction(8)], [Fraction(16), Fraction(16)], None, None, None, None, None)))
    edit(lambda cut: edits.addTrack(cut, "T1"))
    edit(lambda cut: edits.placeTitle(cut, "T1", 0, 3, edits.titleWith(cut, "M", consolas, {"size": Fraction(20),
      "colour": "#FFFFFF", "outline": Fraction(0), "shadowOpacity": Fraction(0), "boxOpacity": Fraction(1), "boxPadding": Fraction(2),
      "boxColour": "#204060", "align": "left", "verticalAlign": "top", "x": Fraction(10), "y": Fraction(34)}), 0, 0))
    down, across = numpy.mgrid[0:layerSide, 0:layerSide]
    picture = numpy.stack([4 * across, 4 * down, 0 * across]) * 2 ** (-1 / 2.2)
    found = composite(ProjectContext(tools, roots, holder.name), "main")
    box = (slice(None), slice(32, 60), slice(8, 23))
    for frame, opacity in ((0, 0), (1, 0.25), (2, 0.5)):
      wanted = merged(picture, 255, opacity)
      wanted[:, 0:16, 48:64] = numpy.array([0, 0, 255])[:, None, None]
      seen = found[frame].astype(numpy.float64)
      self.assertEqual(tuple(seen[:, 32, 8]), (0x20, 0x40, 0x60))
      self.assertEqual(int(seen[box].min(axis=0).max()), 255)
      seen[box] = wanted[box]
      self.assertLevels(seen, wanted, frame)


class HandedOverTests(LevelTestCase):
  def testAFolderOfLayersFallsIntoItsSlotWithALightThatShinesAndOperationsThatStay(self):
    editSurface.load()
    holder, _ = layerProject(roots, ramp="ramp.png")
    self.addCleanup(holder.cleanup)
    build(holder.name, [("V1", 0, 3, "ramp")])
    folder = os.path.join(holder.name, "handed", "1.1")
    os.makedirs(folder)

    def draw(name, colour, box):
      runFFmpeg(["-y", "-f", "lavfi", "-i", f"color=black@0:s={layerSide}x{layerSide},format=rgba,drawbox={box}:color={colour}:t=fill:replace=1",
        "-frames:v", "1", os.path.join(folder, name)])
    draw("ground.png", "0x202020", "0:0:64:64")
    draw("lamp.png", "0xFF8000", "24:24:16:16")
    draw("figure.png", "0x404040", "48:0:16:64")
    with open(os.path.join(folder, "layers.json"), "w", encoding="utf-8") as stated:
      json.dump({"layers": [{"file": "ground.png"}, {"file": "lamp.png", "isLight": True}, {"file": "figure.png"}], "operations": [
        {"op": "setValue", "shot": {"ref": "figure.shot"}, "value": "opacity", "to": "1/2"}]}, stated)

    def brought(*first):
      told = run(ProjectContext(tools, roots, holder.name), "main", [*first, {"op": "bringDrawn", "moving": os.path.dirname(folder)}])
      return told["made"][-1]["brought"], composite(ProjectContext(tools, roots, holder.name), "main")[0]
    plan = os.path.join(holder.name, "plan.md")
    with open(plan, "w", encoding="utf-8") as stated:
      stated.write("| # | In | Out | Picture and action |\n|---|---|---|---|\n| 1.1 | 0:00 | 0:00.1 | A lamp. |\n| 1.2 | 0:00.1 | 0:01.10 | It goes out (0:00.6). Dark. |\n")
    name, picture = brought({"op": "readPlan", "track": "V1", "plan": plan})
    second = [entry for entry in loadTimeline(holder.name, "main").tracks[0].entries if entry.plan and entry.plan.name == "1.2"][0]
    self.assertEqual((second.start, second.length, second.active, [(point.frame, point.says) for point in second.plan.points]), (3, 30, "card", [(15, "It goes out (0:00.6).")]))
    self.assertEqual(name, {"1.1": "moving-1"})
    self.assertEqual([track.name for track in loadTimeline(holder.name, "moving-1.1-1").tracks], ["ground", "lampGlow", "lamp", "figure"])
    self.assertEqual([round(float(level)) for level in picture[:, 32, 32]], [255, 128, 0])
    self.assertGreater(float(picture[0, 32, 22]), 0x20 + 25)
    self.assertLess(float(abs(picture[:, 2, 60] - 0x30).max()), 1.6)
    draw("figure.png", "0x808080", "48:0:16:64")
    shown = lambda: composite(ProjectContext(tools, roots, holder.name), "main")[0]
    told = run(ProjectContext(tools, roots, holder.name), "main", [{"op": "bringDrawn", "moving": os.path.dirname(folder)}])["made"][-1]
    self.assertEqual((told.get("brought"), told["waits"]), (None, {"1.1": "moving-2 beside moving-1, which stands"}))
    self.assertLess(float(abs(shown()[:, 2, 60] - 0x30).max()), 1.6)
    kept = run(ProjectContext(tools, roots, holder.name), "main", [{"op": "keepTake", "words": "the lighter figure reads"}])["made"][-1]
    self.assertEqual(kept["kept"], {"1.1": "moving-2"})
    first = [entry for entry in loadTimeline(holder.name, "main").tracks[0].entries if entry.plan and entry.plan.name == "1.1"][0]
    self.assertEqual((first.active, first.activeTake.verdict), ("moving-2", "the lighter figure reads"))
    self.assertLess(float(abs(shown()[:, 2, 60] - 0x50).max()), 1.6)


class MixTests(unittest.TestCase):
  def testEverySoundLiesOnItsSampleAtItsLevelInTheWholeAndInAStretchAlone(self):
    holder, _ = layerProject(roots, plain="plain.mp4")
    self.addCleanup(holder.cleanup)
    media = os.path.join(holder.name, "media")
    for name, samples in (("ramp", ramp(96000)), ("half", [16384] * 96000), ("quarter", [8192] * 96000),
        ("tone", [int((4000 if k // 9600 % 2 else 20000) * math.sin(k / 7)) for k in range(96000)])):
      sourceLibrary.logSource(tools, roots, holder.name, writeSound(os.path.join(media, f"{name}.wav"), 48000, samples), name, False)
    song = os.path.join(holder.name, "song.wav")
    writeSound(song, 48000, [3277] * (48000 * 4))
    songMap.setSong(tools, roots, holder.name, song, False)
    createTimeline(holder.name, "main", Fraction(30), 192, 108, 0)
    edit = lambda operation: changeTimeline(holder.name, "main", operation)
    for name in ("A1", "A2"):
      edit(lambda cut: edits.addTrack(cut, name, "sound"))
    for track, start, length, source, sourceIn in (("A1", 5, 20, "ramp", "0.5"), ("A2", 40, 20, "half", "0.5"), ("A2", 60, 20, "quarter", "0.5")):
      edit(lambda cut: edits.placeShot(cut, track, start, length, edits.newTake("a", source, Fraction(sourceIn), False), Fraction(1), "place",
        "track"))
    edit(lambda cut: edits.setTransition(cut, 3, "crossfade", 10, "centred", "linear", None, None, None, None))
    edit(lambda cut: edits.setSound(cut, 2, None, None, None, 4, None))
    keyed(holder.name, "main", "gain", [(0, "0", "linear"), (2, "-20", "linear")], shot=1)
    edit(lambda cut: edits.setMix(cut, None, ["A2"], Fraction(20), 6, 6, None, None))
    mix = cutSound.Mix(ProjectContext(tools, roots, holder.name), loadTimeline(holder.name, "main"))
    mix.checkedSources()
    whole = mix.mixed(0, 90, song).total
    quiet, frame = 3277 / 32768, 1600
    known = lambda place: ((24000 + place) % 20000 - 10000) / 32768
    wanted = {5 * frame - 1: quiet, 5 * frame: quiet + known(0), 6 * frame: quiet + known(frame) * 10 ** (-10 / 20),
      7 * frame + 5: quiet + known(2 * frame + 5) / 10, 25 * frame: quiet, 37 * frame: quiet * 10 ** (-10 / 20), 40 * frame: quiet / 10,
      42 * frame: quiet / 10 + 0.25, 50 * frame: quiet / 10 + 0.5, 60 * frame: quiet / 10 + 0.5 ** 0.5 * 0.75, 70 * frame: quiet / 10 + 0.25,
      83 * frame: quiet * 10 ** (-10 / 20)}
    for sample, level in wanted.items():
      self.assertAlmostEqual(whole[sample, 0], level, 6, sample)
    self.assertTrue((mix.mixed(13, 71, song).total == whole[13 * frame:71 * frame]).all())
    # A filter remembers, a stretched sound is laid together grain by grain, and a limiter looks ahead: a stretch of all that is
    # still the same stretch of the whole.
    filters = lambda *kinds: [SoundFilter(kind=kind) for kind in kinds]

    def worked(cut):
      cut.located(1)[1].sound.filters = filters("echo", "deEsser")
      cut.track("A2").filters = filters("lowPass", "compressor")
      cut.mixFilters = filters("highPass", "gate")
      edits.placeShot(cut, "A1", 30, 50, edits.newTake("a", "tone", Fraction(0), False), Fraction(1), "place", "track")
      return edits.setMix(edits.setShotSpeed(cut, 1, Fraction(3, 4), None), None, None, None, None, None, Fraction(-9), Fraction(-6))
    edit(worked)
    made = CutRenderer(ProjectContext(tools, roots, holder.name), loadTimeline(holder.name, "main"))
    together = made.finalSound(0, 80, song, False).read()
    cutSound.worked.held.clear()
    self.assertTrue((made.finalSound(13, 71, song, False).read() == together[13 * frame:71 * frame]).all())
    told = made.measuredMix(song, False, made.timeline.loudness)["normalising"]
    self.assertAlmostEqual(told["integratedLoudness"], -9, delta=0.15)
    self.assertLessEqual(told["truePeak"], -6)


if __name__ == "__main__":
  unittest.main()
