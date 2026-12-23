"""Titles as pixels: where a title's lines and its box lie, the colours its parts are laid on one another with, the
characters it takes, its fades, a title that changes over its frames, lyric lines placed from the song, and the
picture of a title across its life. The font is Consolas, whose every character is 1126/2048 of the size wide (a
line of n characters is n times that, to the nearest pixel: 22 for one at the size 40) and whose line is 47 pixels
tall at that size, so a title's box is known to the pixel."""
import json
import os
import unittest
from fractions import Fraction

import numpy

from layerCut import composite, composites, keyed, timelineOf
from syntheticMedia import layerProject, makeClickTrack, roots, tools
from testServer import ServerTestCase
from videoEdit import cutReview, shotTitles, songMap, timelineChecks
from videoEdit import timelineEdits as edits
from videoEdit.cutRender import CutRenderer, Profile
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import TitleFont, changeTimeline, createTimeline, loadTimeline

frame = (192, 108)
consolas = TitleFont(family="Consolas", bold=False, italic=False, file=None)
boxed = {"size": Fraction(40), "outline": Fraction(0), "shadowOpacity": Fraction(0), "boxOpacity": Fraction(1),
  "boxPadding": Fraction(4), "boxColour": "#204060", "align": "left", "verticalAlign": "top"}


def setUpModule():
  global holder
  holder, _ = layerProject(roots, blue="blue.png")


def tearDownModule():
  holder.cleanup()


def boxOf(levels):
  """(left, top, right, bottom) of the pixels of a frame [channel, row, column] that are not black, the right and
  bottom being the first column and row beyond them."""
  lit = levels.max(axis=0) > 0
  rows, columns = numpy.flatnonzero(lit.any(axis=1)), numpy.flatnonzero(lit.any(axis=0))
  return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


class TitleTestCase(unittest.TestCase):
  project = property(lambda self: holder.name)

  def context(self):
    return ProjectContext(tools, roots, self.project)

  def timeline(self, suffix=""):
    name = timelineOf(self, suffix)
    createTimeline(self.project, name, Fraction(30), *frame, 0)
    changeTimeline(self.project, name, lambda cut: edits.addTrack(cut, "T1"))
    return name

  def place(self, name, text, start=0, length=4, fadeIn=0, fadeOut=0, font=consolas, **given):
    self.context().editTimeline(name, lambda cut: edits.placeTitle(cut, "T1", start, length,
      edits.titleWith(cut, text, font, {**boxed, **given}), fadeIn, fadeOut))

  def refusal(self, action):
    with self.assertRaises(ProjectError) as raised:
      action()
    return str(raised.exception)


class PlacementTests(TitleTestCase):
  def testABoxIsItsLinesGrownByItsPaddingAndStandsWhereAlignAndVerticalAlignPutIt(self):
    # Two lines of two and one character: 44 pixels wide and 94 tall, 52 by 102 with the padding of 4.
    for align, vertical, x, y, box in (("left", "top", 20, 6, (16, 2, 68, 104)), ("right", "top", 100, 6, (52, 2, 104, 104)),
        ("centre", "middle", 96, 54, (70, 3, 122, 105)), ("left", "bottom", 20, 100, (16, 2, 68, 104))):
      name = self.timeline(f"{align}{vertical}")
      self.place(name, "MM\nM", x=Fraction(x), y=Fraction(y), align=align, verticalAlign=vertical)
      levels = composite(self.context(), name)[0]
      self.assertEqual(boxOf(levels), box, (align, vertical))
      # A corner of the box, where no letter lies, has the box's colour; a letter's stem its own, white.
      self.assertEqual((tuple(int(level) for level in levels[:, box[1], box[0]]), int(levels.min(axis=0).max())),
        ((0x20, 0x40, 0x60), 255))

  def testTheLinesOfATitleAreInLineByItsAlign(self):
    # The second line's one letter lies under the first line's left letter, its middle or its right letter.
    found = {}
    for align in ("left", "centre", "right"):
      name = self.timeline(align)
      self.place(name, "MMM\nM", x=Fraction(96), y=Fraction(6), align=align, boxOpacity=Fraction(0))
      levels = composite(self.context(), name)[0]
      left = {"left": 96, "centre": 63, "right": 30}[align]
      second = numpy.flatnonzero(levels[0, 53:100].any(axis=0))
      found[align] = (int(second[0]) - left, int(second[-1]) - left)
    self.assertEqual(found, {"left": (0, 21), "centre": (22, 43), "right": (44, 65)})

  def testADraftShowsATitleWhereTheFinalRenderHasIt(self):
    name = self.timeline()
    self.place(name, "MM\nM", x=Fraction(20), y=Fraction(6))
    half = composites(self.context(), name, profile=Profile(96, False, "draft", False))[1][0][0]
    self.assertEqual(boxOf(half), (8, 1, 34, 52))


class DrawingTests(TitleTestCase):
  def testThePartsOfATitleAreLaidOnOneAnotherByTheStatedRule(self):
    # One pixel each: letters whole; outline alone; half-covered letters on their outline; a shadow of half
    # coverage at half opacity; the box at half opacity; nothing.
    planes = numpy.zeros((4, 1, 6), dtype=numpy.uint8)
    planes[0, 0] = [255, 0, 128, 0, 0, 0]
    planes[1, 0] = [255, 255, 255, 0, 0, 0]
    planes[2, 0] = [0, 0, 0, 128, 0, 0]
    planes[3, 0] = [0, 0, 0, 0, 255, 0]

    class Colours:
      colour, outlineColour, shadowColour, boxColour = "#FFFFFF", "#102030", "#400000", "#0000FF"
    numbers = (Fraction(40), Fraction(2), Fraction(0), Fraction(0), Fraction(0), Fraction(1, 2), Fraction(4), Fraction(1, 2))
    picture = shotTitles.composed(planes, Colours, numbers)
    mixed = tuple(int(0x10 * (1 - 128 / 255) + 255 * 128 / 255 + 0.5) if place == 0 else
      int(level * (1 - 128 / 255) + 255 * 128 / 255 + 0.5) for place, level in enumerate((0x10, 0x20, 0x30)))
    self.assertEqual([tuple(int(level) for level in pixel) for pixel in picture[0]], [(255, 255, 255, 255),
      (0x10, 0x20, 0x30, 255), (*mixed, 255), (0x40, 0, 0, 64), (0, 0, 255, 128), (0, 0, 0, 0)])

  def testNoCharacterOfATextIsSyntaxAndEachIsDrawn(self):
    # Eleven characters that are syntax somewhere: a percent sign with braces, a colon, quotes, a backslash, a
    # comma, a semicolon and brackets. The box is eleven characters wide.
    name = self.timeline()
    text = "%{n}:'\\\",;[]"
    self.place(name, text, x=Fraction(10), y=Fraction(6), size=Fraction(20), boxPadding=Fraction(0))
    self.assertEqual((loadTimeline(self.project, name).entries[0].title.text, boxOf(composite(self.context(), name)[0])[::2]),
      (text, (10, 10 + len(text) * 11)))

  def testLettersBeyondASCIIAreDrawnAndALetterTheFontLacksIsRefused(self):
    name = self.timeline()
    self.place(name, "caf\u00e9 \u00d1\u2019\u0416x", x=Fraction(10), y=Fraction(6), size=Fraction(20), boxPadding=Fraction(0))
    self.assertEqual(boxOf(composite(self.context(), name)[0])[::2], (10, 10 + 9 * 11))
    self.assertEqual(self.refusal(lambda: self.place(name, "a\u6f22b", start=10)), "the font Consolas Regular "
      "(consola.ttf) has no glyph for '\u6f22' (U+6F22); it would draw an empty box there, so the title is refused: "
      "choose a font that holds them")

  def testAFamilyThisMachineLacksIsRefusedWithTheFamiliesItHas(self):
    name = self.timeline()
    refused = self.refusal(lambda: self.place(name, "a", font=TitleFont(family="No Such Sans", bold=False, italic=False,
      file=None)))
    self.assertEqual((refused[:refused.index("The families here: ")], "Arial, Arial Black, " in refused, "Consolas" in refused),
      ("this machine has no font family named 'No Such Sans'; a font is one of its families by name, or a font file "
       "given by its path (fontFile), which works on every machine. ", True, True))
    self.assertEqual(self.refusal(lambda: self.place(name, "a", font=TitleFont(family="Impact", bold=True, italic=False,
      file=None))), "this machine's Impact has the faces ['regular'] and no bold one")

  def testATextWithATabOrNoLetterIsRefusedByTheFile(self):
    name = self.timeline()
    for text in ("a\tb", "  ", "a\r\nb"):
      with self.assertRaises(Exception) as raised:
        self.place(name, text)
      self.assertIn("a title's text is 1 to 2000 characters in at most 40 lines", str(raised.exception))


class LayerTests(TitleTestCase):
  def testATitleComesInAndGoesOutByItsShotsOpacityAndIsALayerOverWhatIsBelow(self):
    name = self.timeline()
    changeTimeline(self.project, name, lambda cut: edits.moveTrack(edits.addTrack(cut, "V1"), "V1", 0))
    changeTimeline(self.project, name, lambda cut: edits.placeShot(cut, "V1", 0, 8, edits.newTake("a", "blue",
      Fraction(0), False), Fraction(1), "place", "track"))
    self.place(name, "MM", length=8, fadeIn=3, fadeOut=1, x=Fraction(74), y=Fraction(30), boxColour="#FFFFFF")
    entry = loadTimeline(self.project, name).located(2)[1]
    self.assertEqual(edits.described(loadTimeline(self.project, name).tracks[1], entry)["opacity"],
      [{"frame": 0, "value": "0.25", "interpolation": "linear"}, {"frame": 3, "value": "1", "interpolation": "linear"},
       {"frame": 6, "value": "1", "interpolation": "linear"}, {"frame": 7, "value": "0.5", "interpolation": "linear"}])
    levels = composite(self.context(), name)
    # The blue still is 64 pixels square in the middle of the frame; the white box over it leaves 255 less its
    # alpha of red and all of blue.
    self.assertEqual([int(levels[shown, 0, 28, 72]) for shown in range(8)], [64, 128, 191, 255, 255, 255, 255, 128])
    self.assertEqual({int(levels[shown, 2, 28, 72]) for shown in range(8)}, {255})

  def testATitleWhoseSizeIsKeyframedIsDrawnAnewOnEveryFrame(self):
    name = self.timeline()
    self.place(name, "MM", length=3, x=Fraction(10), y=Fraction(6), boxPadding=Fraction(0))
    keyed(self.project, name, "title.size", [(0, "20", "linear"), (2, "40", "linear")], shot=1)
    levels = composite(self.context(), name)
    # Two characters at the sizes 20, 30 and 40: twice 1126/2048 of the size, to the nearest pixel.
    self.assertEqual([boxOf(shown)[2] - 10 for shown in levels], [22, 33, 44])

  def testATitleScaledUpByItsShotIsDrawnFromLettersOfThatSize(self):
    # At twice the size the title is drawn on a picture twice the frame's, at the font size 40: one character is
    # 22 by 47 there, at 180, 88, which the shot's scale about the frame's middle puts at 84, 34 of the frame.
    name = self.timeline()
    self.place(name, "M", x=Fraction(90), y=Fraction(44), size=Fraction(20), boxPadding=Fraction(0), boxColour="#FFFFFF")
    self.context().editTimeline(name, lambda cut: edits.clearKeyframes(cut, 1, None, "scale", Fraction(2)))
    self.assertEqual(boxOf(composite(self.context(), name)[0]), (84, 34, 106, 81))

  def testOneTitleGivesWayToTheNextByATransition(self):
    name = self.timeline()
    self.place(name, "M", length=4, x=Fraction(10), y=Fraction(6), boxColour="#FFFFFF", boxPadding=Fraction(0))
    self.place(name, "M", start=4, length=4, x=Fraction(100), y=Fraction(6), boxColour="#FFFFFF", boxPadding=Fraction(0))
    self.context().editTimeline(name, lambda cut: edits.setTransition(cut, 2, "crossfade", 1, "startsAtCut", "linear",
      None, None, None, None))
    levels = composite(self.context(), name)
    self.assertEqual([(int(shown[0, 8, 12]), int(shown[0, 8, 102])) for shown in levels[3:6]],
      [(255, 0), (127, 128), (0, 255)])


class CheckTests(TitleTestCase):
  def testTheCheckNamesATitleThatReachesTheFramesEdge(self):
    name = self.timeline()
    self.place(name, "MM", x=Fraction(20), y=Fraction(6))
    self.place(name, "MMMMMMMMMM", start=10, x=Fraction(20), y=Fraction(6))
    found = timelineChecks.checkTimeline(self.context(), loadTimeline(self.project, name))["titles"]
    self.assertEqual(found, [{"shot": 1, "text": "MM", "ink": [16, 2, 68, 57], "reachesFrameEdge": False},
      {"shot": 2, "text": "MMMMMMMMMM", "ink": [16, 2, 192, 57], "reachesFrameEdge": True}])


class TitleToolTests(ServerTestCase):
  def setUp(self):
    super().setUp()
    self.holder, _ = layerProject(roots, blue="blue.png")
    self.project = self.holder.name
    song = makeClickTrack(os.path.join(self.project, "song.wav"), 48000, 12, [1.0, 2.0], set())
    songMap.setSong(tools, roots, self.project, song, False)

  def tearDown(self):
    self.holder.cleanup()
    super().tearDown()

  def testLyricLinesArePlacedOverTheirTimesAndPlacedAgainInPlaceOfThemselves(self):
    async def work(session):
      async def call(tool, **arguments):
        result = await session.call_tool(tool, {"projectFolder": self.project, **arguments})
        if result.is_error:
          return result.content[0].text
        return result.structured_content["result"] if result.structured_content else json.loads(result.content[0].text)
      await call("createTimeline", frameRate="24", width=192, height=108, songStart=-12)
      await call("addTrack", name="words")
      await call("setSongLyrics", lyrics=[{"start": "0.1", "end": "0.2", "text": "before the cut"},
        {"start": "1", "end": "2.5", "text": "It's the first line,"}, {"start": "2.5", "end": "2.75", "text": "short"},
        {"start": "4", "end": "6", "text": "caf\u00e9: \"two\"\nlines"}])
      own = await call("setTitle", track="words", start=150, length=10, text="A TITLE", font="Consolas", size="20",
        fadeIn=2, fadeOut=2)
      first = await call("placeLyrics", track="words", style={"font": "Consolas", "size": "8"}, hold=6)
      again = await call("placeLyrics", track="words", lead=2, fadeIn=0, fadeOut=0)
      listed = await call("listShots")
      strip = await call("titleStrip", shot=again["placedLines"][0]["shot"], frames=3, tileWidth=96)
      wrong = await call("placeLyrics", track="words", style={"colour": "red"})
      unknown = await call("placeLyrics", track="words", style={"weight": "900"})
      return own, first, again, listed, strip, wrong, unknown
    own, first, again, listed, strip, wrong, unknown = self.withServer(work)
    # The song starts 12 frames before the cut: a time t of it is frame 24 t - 12. Line 1 ends before frame 0.
    self.assertEqual((own["shot"], first["placedLines"], first["skippedLines"]), (1, [
      {"line": 2, "shot": 2, "firstFrame": 12, "frames": 36}, {"line": 3, "shot": 3, "firstFrame": 48, "frames": 12},
      {"line": 4, "shot": 4, "firstFrame": 84, "frames": 54}], [1]))
    self.assertEqual(sorted(again), ["brokenTakes", "changed", "frames", "placedLines", "replacedShots", "skippedLines",
      "timeline"])
    self.assertEqual((again["placedLines"], again["replacedShots"], again["skippedLines"]), ([
      {"line": 2, "shot": 5, "firstFrame": 10, "frames": 36}, {"line": 3, "shot": 6, "firstFrame": 46, "frames": 8},
      {"line": 4, "shot": 7, "firstFrame": 82, "frames": 50}], [2, 3, 4], [1]))
    titles = {found["shot"]: found["title"] for found in listed["shots"]}
    self.assertEqual((sorted(titles), titles[1]["text"], "lyricLine" in titles[1], titles[7]["text"], titles[7]["lyricLine"],
      titles[7]["font"], titles[7]["size"], titles[7]["y"], titles[7]["verticalAlign"]), ([1, 5, 6, 7], "A TITLE", False,
      "caf\u00e9: \"two\"\nlines", 4, {"family": "Arial", "bold": True, "italic": False}, "6", "97.2", "bottom"))
    self.assertEqual(([tile["where"] for tile in strip["tiles"]], [found["frame"] for found in strip["title"]],
      os.path.isfile(strip["file"])), (["before", "inside", "inside", "inside", "after"], [10, 27, 45], True))
    self.assertEqual((wrong, unknown[:80], unknown[-16:]), ("Error executing tool placeLyrics: value: Value error, a "
      "title's colour is #RRGGBB, got 'red'", "Error executing tool placeLyrics: a title's style is given by ['size', "
      "'outline'", ", got ['weight']"))

if __name__ == "__main__":
  unittest.main()
