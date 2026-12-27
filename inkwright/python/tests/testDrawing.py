"""What has to hold for a drawing and its history to be trusted, on drawings of a lamp and a face made for it."""
import json
import os
import tempfile
import unittest

import numpy

from artwork import movies, pictures, studio
from artwork.curves import DrawingError
from artwork.edits import Change
from artwork.exposure import FrameState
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

  def testAWarpBringsItsSpotsExactlyToTheirPlaces(self):
    self.edit({"do": "warp", "at": "square", "spots": {"0,0": [1, 2], "10,0": [14, -1], "10,10": [12, 13], "0,10": [0, 9]}})
    places = [[float(value) for value in knot.rstrip("!").split(",")] for knot in self.knots("square", "outline")]
    numpy.testing.assert_allclose(places, [[1, 2], [14, -1], [12, 13], [0, 9]], atol=0.02)

  def testADrawingBetweenTwoLiesAtItsShare(self):
    narrow, wide = json.loads(json.dumps(square)), json.loads(json.dumps(square))
    narrow["paths"]["outline"]["knots"] = ["a=0,0!", "b=10,0!", "c=10,10!", "d=0,10!"]
    wide["paths"]["outline"]["knots"] = ["a=0,0!", "b=30,0!", "c=30,10!", "d=0,10!"]
    self.edit({"do": "put", "at": "narrow", "value": narrow}, {"do": "put", "at": "wide", "value": wide}, {"do": "between",
      "first": "narrow", "second": "wide", "share": 0.25, "to": "between"})
    self.assertAlmostEqual(float(self.pixels("between", Window(-1, -1, 33, 12, 1))[..., 3].sum()), 150, places=2)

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
