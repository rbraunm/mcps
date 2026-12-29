"""What has to hold for a drawing and its history to be trusted, on drawings of a lamp and a face made for it."""
import json
import os
import subprocess
import tempfile
import unittest

import numpy

from artwork import handingOver, movies, pictures, studio
from artwork.curves import DrawingError
from artwork.edits import Change
from artwork.exposure import FrameState, shiningOf
from artwork.models import Light
from artwork.painting import Window, painted
from pydantic import TypeAdapter

changesOf = TypeAdapter(list[Change]).validate_python
square = {"paths": {"outline": {"knots": ["0,0!", "10,0!", "10,10!", "0,10!"], "closed": True}},
  "marks": [{"id": "area", "kind": "fill", "within": ["outline"], "style": "red"}]}
styles = [{"do": "put", "at": f"styles.{name}", "value": {"colour": colour}} for name, colour in (("red", "#c00000"),
  ("blue", "#0000c0"), ("ink", "#000000"))]


class DrawingTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    self.addCleanup(self.folder.cleanup)
    studio.createProject(os.path.join(self.folder.name, "project"))
    self.project = studio.openProject(os.path.join(self.folder.name, "project"))
    self.addCleanup(self.project.history.close)
    self.edit(*styles, {"do": "put", "at": "square", "value": square})

  def edit(self, *changes, reason="a test"):
    return self.project.edit(reason, changesOf(list(changes)))[0]

  def pixels(self, name, window, **settings):
    with self.project.library() as library:
      return painted(library.shapes(name, [], settings, 0.05 / window.scale), library, window)

  def knots(self, name, path):
    with self.project.library() as library:
      return library.part(name).paths[path].knots

  def testAnAreaCoversEachPixelByItsShare(self):
    picture = self.pixels("square", Window(-2.5, -2, 15, 14, 1))
    self.assertAlmostEqual(float(picture[..., 3].sum()), 100, places=3)
    self.assertAlmostEqual(float(picture[5, 2, 3]), 0.5, places=3)
    self.assertEqual(float(picture[5, 6, 3]), 1)
    self.assertAlmostEqual(float(picture[5, 6, 0]), 0xc0 / 255, places=5)

  def testAreasThatShareAnEdgeLetNothingThrough(self):
    halves = {"paths": {"left": {"knots": ["0,0!", "5.3,0!", "7.7,10!", "0,10!"], "closed": True}, "right": {"knots":
      ["5.3,0!", "10,0!", "10,10!", "7.7,10!"], "closed": True}}, "marks": [{"id": name, "kind": "fill", "within": [name],
      "style": "red"} for name in ("left", "right")]}
    self.edit({"do": "put", "at": "halves", "value": halves})
    picture = self.pixels("halves", Window(0, 0, 10, 10, 3))
    self.assertEqual(float(picture[1:-1, 1:-1, 3].min()), 1)

  def testAControlStandsAtItsKeysAndPassesEvenlyBetween(self):
    self.edit({"do": "put", "at": "square.controls.open", "value": {"rest": 0, "least": 0, "most": 1, "keys": {"1":
      {"paths.outline.knots": ["0,0", "10,0", "10,30", "0,30"]}}}})
    areas = [float(self.pixels("square", Window(-1, -1, 12, 33, 1), open=value)[..., 3].sum()) for value in (0, 0.5, 1)]
    for area, expected in zip(areas, (100, 200, 300)):
      self.assertAlmostEqual(area, expected, places=2)

  def testAColourOnItsWayStandsBetweenTheTwo(self):
    self.edit({"do": "set", "at": "square.marks.area.toward", "to": "blue"}, {"do": "set", "at": "square.marks.area.passed",
      "to": 0.25})
    pixel = self.pixels("square", Window(0, 0, 10, 10, 1))[5, 5]
    self.assertEqual([round(float(value) * 255) for value in pixel[:3]], [144, 0, 48])

  def testAnEditIsMadeWholeOrNotAtAll(self):
    before = self.knots("square", "outline")
    with self.assertRaisesRegex(DrawingError, "there is no style green"):
      self.edit({"do": "set", "at": "square.paths.outline.knots.2", "to": "20,20!"}, {"do": "set", "at":
        "square.marks.area.style", "to": "green"})
    self.assertEqual(self.knots("square", "outline"), before)
    self.assertEqual(self.project.history.entries(1)[0].edit, 2)

  def testWhatIsStillUsedCannotBeRemoved(self):
    self.edit({"do": "put", "at": "lamp", "value": {"marks": [{"id": "glass", "kind": "part", "part": "square"}]}})
    with self.assertRaisesRegex(DrawingError, "square"):
      self.edit({"do": "remove", "at": "square"})
    with self.project.library() as library:
      self.assertEqual(len(library.shapes("lamp", [], {}, 0.1)), 1)

  def testAColumnsPaletteComesOverAPartsOwnAsTheLightItStandsIn(self):
    self.edit({"do": "put", "at": "palettes.pale", "value": {"red": "#ffffff"}}, {"do": "put", "at": "palettes.dusk", "value": {"blue": "#000040"}},
      {"do": "put", "at": "palettes.candle", "value": {"red": "#ff8000"}}, {"do": "put", "at": "palettes.night", "value": {"light": "#806040", "shade": "#201810"}},
      {"do": "put", "at": "lamp", "value": {"marks": [{"id": "glass", "kind": "part", "part": "square", "palette": "pale"}]}})
    with self.project.library() as library:
      shape = library.shapes("lamp", [], {}, 0.05)[0]
      colours = [library.looks(shape.lit(palette)).colour for palette in (None, "dusk", "candle", "night")]
    self.assertEqual(colours, ["#ffffff", "#ffffff", "#ff8000", "#806040"])

  def armOfSquares(self):
    blue = {"paths": square["paths"], "marks": [{"id": "area", "kind": "fill", "within": ["outline"], "style": "blue"}]}
    self.edit({"do": "put", "at": "blueSquare", "value": blue},
      {"do": "put", "at": "forearm", "value": {"marks": [{"id": "hand", "kind": "part", "part": "square", "at": "20,0"}]}},
      {"do": "put", "at": "arm", "value": {"marks": [{"id": "elbow", "kind": "part", "part": "square"}, {"id": "forearm",
        "kind": "part", "part": "forearm"}]}})

  def testADrawingSwappedInForAPartPlacedDeeperShowsThereAndNowhereElse(self):
    self.armOfSquares()
    self.edit({"do": "put", "at": "poses.armBlueHand", "value": {"part": "arm", "swap": {"forearm.hand": "blueSquare"}}})
    window = Window(0, 0, 30, 10, 1)
    with self.project.library() as library:
      picture = painted(library.shapes("arm", ["armBlueHand"], {}, 0.05), library, window)
    reds = [round(float(picture[5, x, 0]) * 255) for x in (5, 15, 25)]
    blues = [round(float(picture[5, x, 2]) * 255) for x in (5, 15, 25)]
    self.assertEqual((reds, blues), ([0xc0, 0, 0], [0, 0, 0xc0]))

  def testASwapIsRefusedWhereItsPathEndsAndWhereItReachesIntoWhatIsSwappedAway(self):
    self.armOfSquares()
    with self.assertRaisesRegex(DrawingError, "forearm places no part as wrist to swap; it places hand"):
      self.edit({"do": "put", "at": "poses.armWrist", "value": {"part": "arm", "swap": {"forearm.wrist": "blueSquare"}}})
    with self.project.library() as library:
      with self.assertRaisesRegex(DrawingError, "arm's mark forearm is swapped for square, and hand is swapped within forearm"):
        library.shapes("arm", [], {}, 0.05, {"forearm": "square", "forearm.hand": "blueSquare"})

  def testAnEditTakenBackLeavesLaterOnesStanding(self):
    first = self.edit({"do": "set", "at": "square.marks.area.style", "to": "blue"})["edit"]
    self.edit({"do": "set", "at": "square.paths.outline.knots.0", "to": "-5,0!"})
    self.project.history.undo([first], "red after all")
    with self.project.library() as library:
      part = library.part("square")
    self.assertEqual((part.marks[0].style, part.paths["outline"].knots[0]), ("red", "-5,0!"))

  def testAFileBrokenByHandIsToldAndNothingElseIsLost(self):
    path = os.path.join(self.project.folder, "parts", "square.json")
    with open(path, encoding="utf-8") as file:
      held = json.load(file)
    held["marks"][0]["within"] = ["nowhere"]
    with open(path, "w", encoding="utf-8") as file:
      json.dump(held, file)
    self.edit({"do": "copy", "at": "styles.red", "to": "styles.green"})
    with self.assertRaisesRegex(DrawingError, "nowhere"):
      self.pixels("square", Window(0, 0, 10, 10, 1))

  def testDrawnLayersLieWhereTheyWereReadInThePicture(self):
    self.edit({"do": "draw", "at": "face", "seen": [100, 50, 4], "layers": [{"id": "cheek", "fill": "red", "knots":
      f"40,{pictures.labelRows + 80}! 80,{pictures.labelRows + 80}! 80,{pictures.labelRows + 120}! 40,"
      f"{pictures.labelRows + 120}!"}]})
    self.assertEqual(self.knots("face", "cheek"), ["110,70!", "120,70!", "120,80!", "110,80!"])
    rows = pictures.labelRows
    self.edit({"do": "draw", "at": "face", "seen": {"near": [100, 50, 4], "far": [0, 0, 2]}, "layers": [{"id": "brow", "fill": "red", "knots":
      f"@near 40,{rows + 80}! 80,{rows + 80}! @far 240,{rows + 160}! 220,{rows + 160}!"}]})
    self.assertEqual(self.knots("face", "brow"), ["110,70!", "120,70!", "120,80!", "110,80!"])
    for knots, refusal in ((f"40,{rows + 80} @far 240,{rows + 160}", "says before its first knot in which window"), (f"@side 40,{rows + 80} 80,{rows + 80}", "names the window side; seen has near, far")):
      with self.assertRaisesRegex(DrawingError, refusal):
        self.edit({"do": "draw", "at": "face", "seen": {"near": [100, 50, 4], "far": [0, 0, 2]}, "layers": [{"id": "brow", "fill": "red", "knots": knots}]})
    with self.assertRaisesRegex(DrawingError, "seen holds no windows by name"):
      self.edit({"do": "draw", "at": "face", "seen": [100, 50, 4], "layers": [{"id": "brow", "fill": "red", "knots": f"@near 40,{rows + 80} 80,{rows + 80}"}]})

  def testAnArmBendsAtItsJointAndIsCarriedIntoThatDrawingOnArcs(self):
    bar = lambda knots: {"paths": {"bar": {"knots": knots, "closed": True}}, "marks": [{"id": "area", "kind": "fill", "within": ["bar"], "style": "red"}]}
    self.edit({"do": "put", "at": "arm", "value": bar(["0,0!", "10,0!", "20,0!", "20,2!", "10,2!", "0,2!"])}, {"do": "copy", "at": "arm", "to": "armDown"},
      {"do": "bend", "at": "armDown", "across": [[10, -5], [10, 5]], "toward": [20, 0], "by": 90})
    self.assertEqual(self.knots("armDown", "bar"), ["0,0!", "10,0!", "10,10!", "8,10!", "10,2!", "0,2!"])
    self.edit({"do": "carry", "at": "arm", "to": "armDown", "control": "falls", "about": [10, 0]})
    with self.project.library() as library:
      half = library.part("arm").controls["falls"].keys["0.5"]["paths.bar.knots"]
    self.assertEqual(half[2:4], ["17.07,7.07!", "15.66,8.49!"])
    window = Window(-2, -2, 26, 16, 4)
    numpy.testing.assert_allclose(self.pixels("arm", window, falls=1), self.pixels("armDown", window), atol=1e-6)
    self.edit({"do": "put", "at": "short", "value": bar(["0,0!", "10,0!", "10,2!", "0,2!"])})
    for change, refusal in (({"do": "carry", "at": "arm", "to": "short", "control": "shrinks"}, "the path bar has 6 knots in arm and 4 in short"),
        ({"do": "carry", "at": "arm", "to": "arm", "control": "stays"}, "are the same drawing"),
        ({"do": "bend", "at": "arm", "across": [[10, -5], [10, 5]], "toward": [10, 9], "by": 30}, "toward lies on the line")):
      with self.assertRaisesRegex(DrawingError, refusal):
        self.edit(change)

  def testAFillTornAlongATurnHasTonguesThatWayAndIsAlikeEachTime(self):
    self.edit({"do": "draw", "at": "cloud", "layers": [{"id": "body", "fill": "red", "edge": {"rule": "torn", "size": 8, "turn": 0}, "knots": "0,0! 400,0! 400,200! 0,200!"}]})
    def edge():
      with self.project.library() as library:
        return library.shapes("cloud", [], {}, 0.05)[0].rings[0]
    first = edge()
    beyond = max(float(-first[:, 0].min()), float(first[:, 0].max()) - 400)
    above = max(float(-first[:, 1].min()), float(first[:, 1].max()) - 200)
    self.assertGreater(beyond, 6)
    self.assertLess(above, 4.5)
    numpy.testing.assert_array_equal(first, edge())

  def testALockArcsToItsTipOverItsDarkAndGoesWithTheWind(self):
    self.edit({"do": "locks", "at": "mane", "dark": "ink", "wind": {"wind": [40, 0]}, "locks": [{"id": "lock", "root": [0, 0], "tip": [0, -100], "bend": 20, "width": 30, "style": "red"}]})
    window = Window(-60, -110, 120, 130, 1)
    rest, blown = self.pixels("mane", window), self.pixels("mane", window, wind=1)
    colourAt = lambda picture, row, column: tuple(int(round(float(value) * 255)) for value in picture[row, column])
    self.assertEqual([colourAt(rest, 60, 40), colourAt(rest, 122, 55), colourAt(rest, 30, 80), colourAt(blown, 30, 80)], [(192, 0, 0, 255), (0, 0, 0, 255), (0, 0, 0, 0), (192, 0, 0, 255)])

  def testALockClippedToAShapeLiesWithinItAndNowhereElse(self):
    self.edit({"do": "draw", "at": "sleeve", "layers": [{"id": "cloth", "knots": "0,0! 40,0! 40,100! 0,100!", "fill": "red"}]},
      {"do": "locks", "at": "sleeve", "under": [0, 0], "clip": ["cloth"], "locks": [{"id": "fold", "root": [20, 10], "tip": [20, 160], "width": 60}]})
    picture = self.pixels("sleeve", Window(-40, -20, 120, 200, 1))
    colourAt = lambda row, column: tuple(int(round(float(value) * 255)) for value in picture[row, column])
    self.assertEqual([colourAt(60, 60), colourAt(60, 30), colourAt(60, 90), colourAt(150, 60)], [(0, 0, 0, 255), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0)])

  def testAShotShowsEachDrawingFromItsFrameAndMovesOnTwos(self):
    self.edit({"do": "put", "at": "shots.walk", "value": {"frame": [0, 0, 40, 20], "length": 6, "columns": [{"id": "it", "on": 2,
      "drawings": [{"frame": 1, "part": "square"}, {"frame": 5, "part": None}], "moves": {"x": [{"frame": 1, "value": 0,
      "way": "even"}, {"frame": 5, "value": 8}]}}]}})
    with self.project.library() as library:
      shot, lefts = library.shot("walk"), []
      for frame in range(shot.length):
        shapes = FrameState(library, shot, frame).shapes(0.1)
        lefts.append(round(float(shapes[0].rings[0][:, 0].min()), 6) if shapes else None)
      self.assertEqual(lefts, [None, 0, 0, 4, 4, None])
      self.assertEqual([stays for _, stays in movies.changesOf(movies.framesOf(library, shot))], [1, 2, 2, 1])

  def testAShotHandedOverLaysTogetherAgainWhileItsCameraMovesThroughThePlace(self):
    area = lambda name, colour, left, top, right, bottom: {"id": name, "kind": "area", "colour": colour, "outlines":
      [f"{left},{top} {right},{top} {right},{bottom} {left},{bottom}"]}
    place = {"frame": [0, 0, 160, 90], "palette": {"night": "#203060", "hill": "#406020", "fence": "#a08040", "ember": "#ff8000"}, "parts": [
      {"id": "sky", "depth": 400, "marks": [area("air", "night", -60, -60, 220, 150)]},
      {"id": "haze", "depth": 9, "marks": [{**area("glow", "ember", 100, 40, 140, 60), "light": True, "soft": 6, "opacity": 0.5}]},
      {"id": "fire", "depth": 9, "marks": [{"id": "blaze", "kind": "drawn", "layers": [{"colour": "ember", "outlines": ["12,30! 26,30! 26,48! 12,48!"]}],
        "halo": {"colour": "ember", "reach": 9}}]},
      {"id": "hill", "depth": 8, "marks": [area("slope", "hill", -60, 55, 220, 150)]}, {"id": "near", "depth": 2, "marks": [area("bar", "fence", -60, 74, 220, 80)]}]}
    key = lambda *values: [{"frame": frame, "value": value, "way": "even"} for frame, value in values]
    column = lambda name, x, **more: {"id": name, "drawings": [{"frame": 0, "part": "square"}], "moves": {"x": key((0, x)), "y": key((0, 50)),
      "scale": key((0, 2))}, **more}
    self.edit({"do": "put", "at": "landscapes.field", "value": place}, {"do": "put", "at": "shots.push", "value": {"frame": [0, 0, 160, 90], "length": 3,
      "landscape": {"of": "field", "front": ["near"]}, "camera": {"forward": key((0, 0), (2, 0.5)), "aside": key((0, 0), (2, 12)), "zoom": key((0, 1), (2, 1.2))},
      "columns": [column("far", 60, depth=8), column("he", 80, depth=3), column("lamp", 110, depth=3, isLight=True)]}})
    folder, ffmpeg = os.path.join(self.folder.name, "handed"), os.path.join(os.environ["ffmpegFolder"], "ffmpeg.exe")
    with self.project.library() as library:
      shot = library.shot("push")
      states = movies.framesOf(library, shot)
      layers = handingOver.handOver(library, "push", folder, 320, ffmpeg)
      whole = [pictures.framePicture(library, shot, state, Window(0, 0, 160, 90, 2), None) for state in states]
    self.assertEqual([(layer["name"], layer.get("isLight", False)) for layer in layers], [("placeBehind", False), ("haze", False), ("fire", True), ("placeBehind2", False),
      ("far", False), ("he", False), ("lamp", True), ("placeBefore", False)])

    def film(layer):
      content = subprocess.run([ffmpeg, "-v", "error", "-i", os.path.join(folder, layer["file"]), "-vf", "scale=in_color_matrix=bt709:in_range=tv", "-f",
        "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
      return numpy.frombuffer(content, numpy.uint8).reshape(-1, 180, 320, 4) / 255
    films = {layer["name"]: film(layer) for layer in layers}
    centres = lambda name: [float((picture[..., 3].sum(0) * numpy.arange(320)).sum() / picture[..., 3].sum()) for picture in films[name]]
    self.assertGreater(abs((centres("he")[2] - centres("he")[0]) - (centres("far")[2] - centres("far")[0])), 5)
    for frame in range(3):
      laid = numpy.zeros((180, 320, 3))
      for layer in layers:
        shown = films[layer["name"]]
        picture = shown[min(frame, len(shown) - 1)]
        laid = laid + picture[..., :3] if layer.get("blend") == "add" else laid * (1 - picture[..., 3:]) + picture[..., :3] * picture[..., 3:]
      # At the left the shot shows the halo, which is left to the editor.
      self.assertLess(float(abs(laid - whole[frame][..., :3])[:, 130:].mean()), 0.006)
    self.assertEqual(float(films["fire"][0][:, 130:, 3].max()), 0)
    self.assertLess(float((films["fire"][0][..., 3] > 0.01).sum()), 1.3 * 14 * 18 * 4)
    listing = os.path.join(folder, "layers.json")
    with open(listing, encoding="utf-8") as held:
      stated = json.load(held)
    stated["layers"][4]["opacity"], stated["operations"] = "1/2", [{"op": "addTrack", "name": "over"}]
    with open(listing, "w", encoding="utf-8") as held:
      json.dump(stated, held)
    self.edit({"do": "remove", "at": "shots.push.columns.far"})
    with self.project.library() as library:
      handingOver.handOver(library, "push", folder, 320, ffmpeg)
    with open(listing, encoding="utf-8") as held:
      again = json.load(held)
    self.assertEqual(again, {"layers": [layer for layer in stated["layers"] if layer["name"] != "far"], "operations": stated["operations"]})
    self.assertEqual(sorted(os.listdir(folder)), sorted(["layers.json", *(layer["file"] for layer in again["layers"])]))

  def testAFloorIsCutWhereItPassesTheCamera(self):
    self.edit({"do": "put", "at": "landscapes.room", "value": {"frame": [0, 0, 100, 100], "paper": 0, "eye": {"at": [50, 40], "height": 60},
      "palette": {"red": "#c00000"}, "parts": [{"id": "floor", "depth": 10, "marks": [{"kind": "built", "id": "floor", "colour": "red",
        "faces": ["-900,0,1 900,0,1 900,0,60 -900,0,60"]}]}]}}, {"do": "put", "at": "shots.push", "value": {"frame": [0, 0, 100, 100],
      "length": 1, "landscape": {"of": "room"}, "camera": {"forward": [{"frame": 0, "value": 5}]}}})
    with self.project.library() as library:
      shot = library.shot("push")
      picture = pictures.framePicture(library, shot, FrameState(library, shot, 0), Window(0, 0, 100, 100, 1), None)
    # Its far edge, 60 away, is now 55 away: 60 / 55 under the horizon at 40.
    covered = picture[:, 50, 3]
    self.assertAlmostEqual(float(covered[41]), 1 - 5 / 55, places=2)
    self.assertEqual([float(covered[40]), float(covered[42:].min())], [0, 1])

  def testAThingOfAPlaceGivesWayToWhatWaitedForItsFrame(self):
    part = lambda name, colour, **more: {"id": name, "depth": 2, "marks": [{"id": "all", "kind": "area", "colour": colour, "outlines":
      ["-20,-20 60,-20 60,60 -20,60"]}], **more}
    self.edit({"do": "put", "at": "landscapes.yard", "value": {"frame": [0, 0, 40, 40], "paper": 0, "palette": {"grey": "#808080", "red": "#c00000"},
      "parts": [part("wall", "grey"), part("rubble", "red", waits=True)]}}, {"do": "put", "at": "shots.blow", "value": {"frame": [0, 0, 40, 40],
      "length": 3, "landscape": {"of": "yard", "during": {"wall": [0, 2], "rubble": [2, None]}}}})
    with self.project.library() as library:
      shot, alone = library.shot("blow"), pictures.drawnPicture(pictures.Panel(of="landscapes.yard"), library, Window(0, 0, 40, 40, 1))
      shown = [pictures.framePicture(library, shot, FrameState(library, shot, frame), Window(0, 0, 40, 40, 1), None) for frame in (1, 2)]
    self.assertEqual([[round(float(value) * 255) for value in picture[20, 20, :3]] for picture in (alone, *shown)],
      [[128, 128, 128], [128, 128, 128], [192, 0, 0]])

  def testALightWithKeysOfColourGoesFromOneToTheNextAndHoldsTheLast(self):
    light = Light(colour=[{"frame": 0, "value": "#ff0000", "way": "even"}, {"frame": 10, "value": "#0000ff"}], amount=[{"frame": 0, "value": 0.5}])
    self.assertEqual([shiningOf(light, frame, 24).colour.round(3).tolist() for frame in (0, 5, 10, 14)], [[0.5, 0, 0], [0.25, 0, 0.25], [0, 0, 0.5], [0, 0, 0.5]])

  def testAPartOfAPlaceWheelsAboutItsPivotFlatAsItIsSeen(self):
    self.edit({"do": "put", "at": "landscapes.sky", "value": {"frame": [0, 0, 80, 80], "paper": 0, "palette": {"grey": "#808080", "red": "#c00000"}, "parts": [
      {"id": "air", "depth": 9, "marks": [{"id": "all", "kind": "area", "colour": "grey", "outlines": ["-20,-20 100,-20 100,100 -20,100"]}]},
      {"id": "cloud", "depth": 5, "pivot": [40, 40], "wheel": 90, "flat": 0.5, "on": 1, "marks": [{"id": "body", "kind": "area", "colour": "red", "outlines": ["64,36 72,36 72,44 64,44"]}]}]}},
      {"do": "put", "at": "shots.storm", "value": {"frame": [0, 0, 80, 80], "length": 25, "landscape": {"of": "sky"}}})
    with self.project.library() as library:
      shot = library.shot("storm")
      still, turned = (pictures.framePicture(library, shot, FrameState(library, shot, frame), Window(0, 0, 80, 80, 1), None) for frame in (0, 24))
    red = lambda picture, x, y: [round(float(value) * 255) for value in picture[y, x, :3]] == [192, 0, 0]
    self.assertEqual([red(still, 68, 40), red(still, 40, 54), red(turned, 68, 40), red(turned, 40, 54), red(turned, 40, 68)], [True, False, False, True, False])

  def testADrawingOnAPlainGroundComesInWithoutItAsAPartAndOneOnNoPlainGroundIsRefused(self):
    import cv2
    drawing = numpy.full((20, 40, 3), (40, 230, 30), numpy.uint8)
    drawing[5:15, 20:30] = (0, 0, 200)
    path = os.path.join(self.folder.name, "drawing.png")
    cv2.imwrite(path, drawing)
    self.project.importReference("pose", path, None, (0, 0), 1, "a pose", "a drawing made elsewhere", True, "posed")
    picture = self.pixels("posed", Window(0, 0, 40, 20, 1))
    self.assertEqual([[round(float(value) * 255) for value in picture[10, x]] for x in (5, 25)], [[0, 0, 0, 0], [200, 0, 0, 255]])
    drawing[:, :20] = (0, 0, 200)
    cv2.imwrite(path, drawing)
    with self.assertRaisesRegex(DrawingError, "the picture stands on no plain ground"):
      self.project.importReference("halved", path, None, (0, 0), 1, "", "half and half", True, "halvedPart")

  def testNoNameOfTheModelsIsGivenTwice(self):
    import ast
    from artwork import models
    with open(models.__file__, encoding="utf-8") as file:
      tree = ast.parse(file.read())
    given = [name for node in tree.body for name in ([node.name] if isinstance(node, (ast.ClassDef, ast.FunctionDef)) else
      [target.id for target in node.targets if isinstance(target, ast.Name)] if isinstance(node, ast.Assign) else [])]
    self.assertEqual(sorted(name for name in set(given) if given.count(name) > 1), [])

  def litYard(self, edge=None, shadow=None, **light):
    key = lambda value: [{"frame": 0, "value": value}]
    lamp = {"id": "lamp", "of": ["far"], "colour": "#ffffff", "amount": [{"frame": 0, "value": 1}, {"frame": 1, "value": 0}], **light}
    pair = {"do": "put", "at": "pair", "value": {"marks": [{"id": "shaded", "kind": "part", "part": "square", "at": "-14,0"}, {"id": "lit", "kind": "part", "part": "square"}]}}
    area = lambda id, outline: {"id": id, "depth": 9, "marks": [{"id": "all", "kind": "area", "colour": "grey", "outlines": [outline]}]}
    self.edit(pair, {"do": "put", "at": "landscapes.yard", "value": {"frame": [0, 0, 40, 40], "paper": 0, "palette": {"grey": "#808080"}, "parts": [
      area("air", "-20,-20 60,-20 60,60 -20,60"), area("far", "-19,-19 -18,-19 -18,-18")]}},
      {"do": "put", "at": "shots.lit", "value": {"frame": [0, 0, 40, 40], "length": 2, "landscape": {"of": "yard", "lights": [{"id": "day", "of": ["air"], "amount": key(1)}, lamp]},
        "columns": [{"id": "box", "drawings": [{"frame": 0, "part": "pair" if edge else "square"}], "pivot": [0, 10], "moves": {"x": key(10), "y": key(20)},
          **({"edges": [edge]} if edge else {}), **({"shadows": [shadow]} if shadow else {})}]}})

  def testALightOfThePlacePutsAnEdgeOnAColumnWhereItEndsTowardTheLightAndNothingOfItStandsInTheWay(self):
    key = lambda value: [{"frame": 0, "value": value}]
    self.litYard(edge={"light": "lamp", "width": 2}, x=key(60), y=key(15), reach=key(4000), soft=0.1)
    with self.project.library() as library:
      shot = library.shot("lit")
      shining, out = (pictures.framePicture(library, shot, FrameState(library, shot, frame), Window(0, 0, 40, 40, 1), None) for frame in (0, 1))
    colour = lambda picture, x: [round(float(value) * 255) for value in picture[15, x, :3]]
    self.assertEqual([colour(shining, x) for x in (5, 10, 17, 18, 19)] + [colour(out, 19)], [[192, 0, 0], [192, 0, 0], [192, 0, 0], [255, 255, 255], [255, 255, 255],
      [192, 0, 0]])

  def testAColumnThrowsItsShadowOnTheGroundAwayFromALightAndNoneWhenTheLightIsOut(self):
    key = lambda value: [{"frame": 0, "value": value}]
    self.litYard(shadow={"light": "lamp", "long": 1, "down": 1, "dark": 1, "soft": 0}, x=key(60), y=key(15), reach=key(4000), soft=0.1)
    with self.project.library() as library:
      shot = library.shot("lit")
      shining, out = (pictures.framePicture(library, shot, FrameState(library, shot, frame), Window(0, 0, 40, 40, 1), None) for frame in (0, 1))
    colour = lambda picture, x: [round(float(value) * 255) for value in picture[25, x, :3]]
    self.assertEqual([colour(shining, 12), colour(shining, 30), colour(out, 12)], [[0, 0, 0], [128, 128, 128], [128, 128, 128]])

  def testAnEdgeIsRefusedOfALightThatIsNotThereOrThatSaysNotWhereItComesFrom(self):
    with self.assertRaisesRegex(DrawingError, "has an edge of the light sun; the lights of its landscape that have a name are day, lamp"):
      self.litYard(edge={"light": "sun"})
    with self.assertRaisesRegex(DrawingError, "the light lamp has no place, so its edge says toward where it comes from"):
      self.litYard(edge={"light": "lamp"})

  def testAPanelStandsOnTheGroundItNames(self):
    with self.project.library() as library:
      dark, plain = (pictures.drawnPicture(pictures.Panel(of="square", ground=ground), library, Window(0, 0, 20, 10, 1)) for ground in
        ("#102030", None))
    self.assertEqual([[round(float(value) * 255) for value in picture[5, column]] for picture, column in ((dark, 5), (dark, 15), (plain, 15))],
      [[192, 0, 0], [16, 32, 48], [255, 255, 255]])

  def testAShotRefusesAnotherVersionOfItsCast(self):
    self.edit({"do": "put", "at": "characters.smith", "value": {"versions": {"young": {"never": ["scar"]}, "old": {}}}},
      {"do": "set", "at": "square.version", "to": "smith.old"})
    shot = {"frame": [0, 0, 20, 20], "length": 1, "cast": {"smith": "young"}, "columns": [{"id": "he", "drawings": [{"frame": 0,
      "part": "square"}]}]}
    with self.assertRaisesRegex(DrawingError, "smith in old"):
      self.edit({"do": "put", "at": "shots.portrait", "value": shot})
    shot["cast"]["smith"] = "old"
    self.edit({"do": "put", "at": "shots.portrait", "value": shot})


if __name__ == "__main__":
  unittest.main()
