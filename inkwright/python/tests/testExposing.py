"""A staged slot made a drawn shot, drawn heads hung in a stage and its light, the look that keeps the best, and what a project says of itself in short."""
import json
import os
import tempfile
import unittest

import cv2
import numpy

from pydantic import TypeAdapter

from artwork import pictures, reading, studio
from artwork.curves import DrawingError
from artwork.edits import Change
from stage.playing import Shot, remarks

place = {"colours": {"wall": "#202020"}, "parts": {"wall": {"faces": {"wall": ["-90,-90,5 90,-90,5 90,90,5 -90,90,5"]}}}}
red, green = "#ff0000", "#00ff00"
# A square head of 100 units, joined in the middle of its lower edge.
square = lambda style: {"paths": {"edge": {"knots": ["-50,-100!", "50,-100!", "50,0!", "-50,0!"], "closed": True}}, "marks": [{"id": "face", "kind": "fill", "within": ["edge"], "style": style}]}
sheet = [{"part": "calmHead", "shows": "head", "faces": 0, "unitsPerHead": 100, "says": {"calm": "smithCalm", "rage": "smithRage"}}]


class Exposed(unittest.TestCase):
  def setUp(self):
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    self.addCleanup(folder.cleanup)
    self.folder = folder.name
    for name, value in {"places/room": place, "people/smith": {"look": {}}, "people/jones": {"look": {}}, "people/everyone": {"poses": [{"id": "stand"}]}}.items():
      self.write(name, value)
    self.write("stages/one", {"place": "room", "length": 48, "people": [{"who": "smith", "faces": "viewer", "does": [{"at": 0, "face": "calm"}, {"at": 24, "face": "rage", "way": "sudden"}]}],
      "eye": [{"at": 0, "on": "smith", "shows": "bust", "side": "front", "height": "eye", "way": "cut"}, {"at": 40, "shows": "face"}], "light": {"from": [0, 0, -1], "dark": 0}})
    studio.createProject(self.folder)
    self.project = studio.openProject(self.folder)
    self.addCleanup(self.project.history.close)
    self.edit({"do": "put", "at": "styles.red", "value": {"colour": red}}, {"do": "put", "at": "styles.green", "value": {"colour": green}},
      {"do": "put", "at": "calmHead", "value": square("green")}, {"do": "put", "at": "rageHead", "value": square("red")},
      {"do": "put", "at": "poses.smithCalm", "value": {"part": "calmHead"}}, {"do": "put", "at": "poses.smithRage", "value": {"part": "rageHead"}},
      {"do": "set", "at": "people.smith.drawn", "to": sheet})

  def write(self, name, value):
    os.makedirs(os.path.dirname(os.path.join(self.folder, name)), exist_ok=True)
    with open(os.path.join(self.folder, f"{name}.json"), "w", encoding="utf-8") as file:
      json.dump(value, file)

  def edit(self, *changes):
    return self.project.edit("a test", TypeAdapter(list[Change]).validate_python(list(changes)))[0]

  def expose(self, **more):
    return self.edit({"do": "expose", "at": "one", "stage": "one", "places": os.path.join(self.folder, "places"), **more})

  def shot(self):
    with self.project.library() as library:
      return library.shot("one")

  def pixel(self, frame, x, y):
    path, _ = pictures.makePicture(self.project, [pictures.Panel(of="shots.one", frame=frame)], 1, 1920, None)
    return "#%02x%02x%02x" % tuple(int(value) for value in cv2.imdecode(numpy.fromfile(path, numpy.uint8), cv2.IMREAD_COLOR)[pictures.labelRows + int(y), int(x), ::-1])

  def testHisDrawnHeadLiesOnHisNeckAsLargeAsTheStageSeesHim(self):
    self.expose()
    staged = Shot(self.folder, os.path.join(self.folder, "places"), "one", None)
    column = self.shot().columns[0]
    for frame in (0, 47):
      _, spots, eye = staged.seen(frame)
      (x, y, far), = eye.seen(spots["smith.neck"], 1920, 1080)
      perHead = eye.focal(1080) / far * staged.played.people["smith"].look.face.size
      keys = {move: {key.frame: key.value for key in column.moves[move]} for move in ("x", "y", "scale")}
      self.assertAlmostEqual(keys["x"][frame], x, delta=0.01)
      self.assertAlmostEqual(keys["y"][frame], y, delta=0.01)
      self.assertAlmostEqual(keys["scale"][frame], perHead / 100, delta=0.0001)
      self.assertEqual(self.pixel(frame, x, y - perHead / 2), green if frame == 0 else red)
      self.assertEqual(self.pixel(frame, x, y + perHead / 2), "#ffffff")

  def testAFaceStandsFromHalfWayIntoTheTimeHeTakesToComeToIt(self):
    self.expose()
    self.assertEqual([(drawing.frame, drawing.part, drawing.poses) for drawing in self.shot().columns[0].drawings], [(0, "calmHead", ["smithCalm"]), (22, "rageHead", ["smithRage"])])

  def testAWordWithoutAPoseIsRefusedUntilAStandInIsSaid(self):
    self.edit({"do": "set", "at": "stages.one.people.smith.does.@24.face", "to": "grief"})
    with self.assertRaisesRegex(DrawingError, "smith's head calmHead has no pose for grief; its sheet says calm, rage"):
      self.expose()
    self.edit({"do": "set", "at": "people.smith.drawn", "to": [{**sheet[0], "standIns": {"grief": "rage"}}]})
    told = self.expose()
    self.assertIn("smith: grief from frame 22 is shown as rage", told["fits"])
    self.assertIn("smith: grief from frame 22 is shown as rage.", self.shot().about)

  def testAStageChangedInTheSameEditIsRefusedAndAMoveOfAControlIsNamedByItsAddress(self):
    with self.assertRaisesRegex(DrawingError, "expose reads the stage and its people as they are written: change stages.one in an edit before this one"):
      self.edit({"do": "set", "at": "stages.one.length", "to": 40}, {"do": "expose", "at": "one", "stage": "one", "places": os.path.join(self.folder, "places")})
    self.edit({"do": "put", "at": "calmHead.controls.wind", "value": {"rest": 0, "least": -1, "most": 1, "keys": {}}})
    self.expose()
    self.edit({"do": "put", "at": "shots.one.columns.smith.moves.set.wind", "value": [{"frame": 0, "value": -1}, {"frame": 6, "value": 1}]})
    self.assertEqual([(key.frame, key.value) for key in self.shot().columns[0].moves["set.wind"]], [(0, -1), (6, 1)])

  def testWhoBecomesAnotherKeepsHisOwnSheet(self):
    from people.model import Person
    from stage.becoming import become
    smith, jones = (Person.model_validate({"look": {"hair": {"colour": colour}}, "drawn": drawn}) for colour, drawn in (("#000000", sheet), ("#ffffff", [])))
    self.assertEqual([part.part for part in become(smith, jones, 0.7).drawn], ["calmHead"])
    self.assertEqual(become(jones, smith, 0.7).drawn, [])

  def testWhoHasNoDrawnHeadIsToldAndIsNotInTheShot(self):
    self.edit({"do": "put", "at": "stages.one.people.jones", "value": {"stands": [2, 0]}})
    told = self.expose()
    self.assertEqual([column.id for column in self.shot().columns], ["smith"])
    self.assertIn("jones has no drawn head (people.jones.drawn) and is not in the shot", told["fits"])
    self.assertIn("the owner has not yet spoken of smith's head calmHead", told["fits"])

  def staged(self):
    return Shot(self.folder, os.path.join(self.folder, "places"), "one", None)

  def headPixel(self, staged, frame):
    _, spots, eye = staged.seen(frame)
    (x, y, far), = eye.seen(spots["smith.neck"], 160, 90)
    perHead = eye.focal(90) / far * staged.played.people["smith"].look.face.size
    return "#%02x%02x%02x" % tuple(int(value) for value in staged.picture(frame, 160)[int(y - perHead / 2), int(x)])

  def testTheHeadOfHisSheetHangsInTheStageInThePoseOfHisFace(self):
    staged = self.staged()
    self.assertEqual([self.headPixel(staged, frame) for frame in (0, 30)], [green, red])
    self.assertEqual(staged.headsSeen()["smith"]["head"], "calmHead")

  def testWhoIsSeenFromAnotherSideThanHisSheetIsDrawnFromKeepsHisHeadInSpaceAndItIsTold(self):
    self.edit({"do": "set", "at": "stages.one.eye", "to": [{"at": 0, "on": "smith", "shows": "bust", "side": "right 80", "height": "eye", "way": "cut"}]})
    staged = self.staged()
    self.assertEqual(staged.sheeted(), {})
    self.assertRegex(" ".join(remarks(staged)), "smith is seen up to [0-9]+ degrees off the side his nearest drawn head calmHead is drawn from")
    self.assertNotIn(self.headPixel(staged, 0), (green, red))

  def testWhoWearsWhatAFigureDrawsIsDrawnAsOneAndWhoDoesNotIsToldAPlainFigure(self):
    self.edit({"do": "put", "at": "hand", "value": square("red")}, {"do": "set", "at": "people.everyone.drawn", "to": [{"part": "hand", "shows": shape, "unitsPerHead": 400}
      for shape in ("fist", "open", "loose", "holds", "points")]}, {"do": "put", "at": "stages.one.people.jones", "value": {"stands": [3, 0]}},
      {"do": "set", "at": "people.jones.look", "to": {"shawl": "#101010"}}, {"do": "set", "at": "people.smith.look", "to": {"cloak": {"colour": "#402010"}}})
    staged = self.staged()
    self.assertEqual(staged.plain, {"jones": "wears a shawl, which a figure does not draw yet"})
    self.assertIn("jones wears a shawl, which a figure does not draw yet; he is a plain figure here", remarks(staged))
    _, spots, eye = staged.seen(0)
    toward, colour, dark, shade = staged.lightAt(0)
    figured = staged.figuresAt(0, eye, (toward, colour, shade * (1 - dark)), 160, 90, ["smith"])
    (x, y, far), = eye.seen(spots["smith.chest"], 160, 90)
    picture, away = figured["smith"]
    # Beside the line down the front of his coat.
    self.assertEqual((picture[int(y), int(x) - 6] * 255).round().tolist(), [0x6b, 0x5a, 0x48, 255])
    self.assertAlmostEqual(away, far, delta=0.5)

  def testAPaletteWithALightAndAShadePutsEveryStyleItDoesNotNameInThatLight(self):
    self.edit({"do": "put", "at": "styles.deep", "value": {"colour": "#400000"}}, {"do": "put", "at": "palettes.night", "value": {"light": "#808080", "shade": "#202020", "green": "#001000"}})
    with self.project.library() as library:
      self.assertEqual([library.style(name, "night").colour for name in ("red", "deep", "green")], ["#800000", "#180000", "#001000"])
    self.edit({"do": "put", "at": "palettes.half", "value": {"light": "#808080"}})
    with self.project.library() as library, self.assertRaisesRegex(DrawingError, "the palette half has one of light and shade"):
      library.style("red", "half")
    self.edit({"do": "set", "at": "stages.one.light", "to": {"from": [0, 0, -1], "palette": "night"}})
    self.assertEqual(self.headPixel(self.staged(), 0), "#001000")

  def testAColumnPassesTowardAStyleByItsMoveAndIsRefusedWithoutOne(self):
    column = {"id": "head", "drawings": [{"frame": 0, "part": "calmHead"}], "on": 1, "toward": "red", "moves": {"passed": [{"frame": 0, "value": 0, "way": "even"}, {"frame": 20, "value": 1}]}}
    shot = {"frame": [-100, -150, 200, 200], "length": 21, "rate": 24, "columns": [column]}
    self.edit({"do": "put", "at": "shots.one", "value": shot})
    self.assertEqual([self.pixel(frame, 960, 960) for frame in (0, 5, 20)], [green, "#40bf00", red])
    with self.assertRaisesRegex(DrawingError, "moves passed, and names no style"):
      self.edit({"do": "put", "at": "shots.one", "value": {**shot, "columns": [{key: value for key, value in column.items() if key != "toward"}]}})
    with self.assertRaisesRegex(DrawingError, "has passed 1.5 of the way to red"):
      self.edit({"do": "put", "at": "shots.one", "value": {**shot, "columns": [{**column, "moves": {"passed": [{"frame": 0, "value": 1.5}]}}]}})

  def testBesideShowsADrawingAsItIsAndAsItWasKept(self):
    self.assertEqual(pictures.besideOf(self.project, "calmHead", None, [], 200)[1], None)
    self.assertEqual(self.project.history.keep("calmHead"), "kept-calmHead-1")
    self.edit({"do": "set", "at": "calmHead.marks.face.style", "to": "red"})
    made, kept = pictures.besideOf(self.project, "calmHead", None, [], 200)
    self.assertEqual(kept, "kept-calmHead-1")
    middle = lambda path: "#%02x%02x%02x" % tuple(int(value) for value in cv2.imdecode(numpy.fromfile(path, numpy.uint8), cv2.IMREAD_COLOR)[pictures.labelRows + 100, 100, ::-1])
    self.assertEqual([middle(path) for path in made], [red, green])
    self.assertEqual(self.project.history.keep("calmHead"), "kept-calmHead-2")
    self.assertEqual(pictures.besideOf(self.project, "calmHead", None, [], 200)[1], "kept-calmHead-2")

  def testAProjectOfManyPartsCountsThemAndListsThoseOfAName(self):
    self.edit(*({"do": "put", "at": f"stone{number}", "value": square("red")} for number in range(reading.fewThings)))
    with self.project.library() as library:
      whole, some = reading.overview(library, self.project.history.last, None), reading.overview(library, self.project.history.last, "head")
    self.assertEqual(whole["counts"]["parts"], reading.fewThings + 2)
    self.assertNotIn("parts", whole)
    self.assertEqual(list(whole["poses"]), ["smithCalm", "smithRage"])
    self.assertEqual(list(some["parts"]), ["calmHead", "rageHead"])

  def testAPaletteIsBroughtByItsName(self):
    other = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    self.addCleanup(other.cleanup)
    studio.createProject(other.name)
    there = studio.openProject(other.name)
    self.addCleanup(there.history.close)
    there.edit("a test", TypeAdapter(list[Change]).validate_python([{"do": "put", "at": "styles.red", "value": {"colour": red}}, {"do": "put", "at": "palettes.night", "value": {"red": "#100000"}}]))
    self.edit({"do": "bring", "origin": other.name, "things": ["palettes.night"]})
    with self.project.library() as library:
      self.assertEqual(library.model("styles.json").palettes, {"night": {"red": "#100000"}})
    with self.assertRaisesRegex(DrawingError, "palettes.day: of styles, pens and palettes one is brought by its name, as palettes.dusk; there it has night"):
      self.edit({"do": "bring", "origin": other.name, "things": ["palettes.day"]})


if __name__ == "__main__":
  unittest.main()
