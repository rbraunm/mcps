"""A staged shot in its place: who is nearer covers the other, what goes is gone, and what nobody understands is refused."""
import json
import os
import tempfile
import unittest

import cv2
import numpy

from pydantic import TypeAdapter

from artwork import studio
from artwork.curves import DrawingError
from artwork.edits import Change
from stage import scenery
from stage.hanging import HeadDrawing, aboveJaw
from stage.playing import Shot, raisedHeads, seen
from stage.shots import Sung
from stage.things import alongAt

# A red wall five heads away from where people stand, and a white slab that hangs before them.
place = {"colours": {"wall": "#ff0000", "slab": "#ffffff"}, "parts": {
  "wall": {"faces": {"wall": ["-90,-90,5 90,-90,5 90,90,5 -90,90,5"]}},
  "slab": {"only": ["slab"], "faces": {"slab": ["-90,-90,-3 90,-90,-3 90,90,-3 -90,90,-3"]}}}}
people = {"smith": {"look": {"coat": {"colour": "#0000ff"}}}, "everyone": {"poses": [{"id": "stand"}]}}


class Placed(unittest.TestCase):
  def setUp(self):
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    self.addCleanup(folder.cleanup)
    self.folder = folder.name
    for name, value in {"places/room": place, "people/smith": people["smith"], "people/everyone": people["everyone"]}.items():
      self.write(name, value)

  def write(self, name, value):
    os.makedirs(os.path.dirname(os.path.join(self.folder, name)), exist_ok=True)
    with open(os.path.join(self.folder, f"{name}.json"), "w", encoding="utf-8") as file:
      json.dump(value, file)

  def shot(self, sung=None, **stage):
    self.write("stages/one", {"place": "room", "length": 48, "people": [{"who": "smith", "faces": "viewer"}], "eye": [{"on": "smith.chest", "shows": 6, "side": "front", "height": 6}],
      "light": {"from": [0, 0, -1], "dark": 0}, **stage})
    return Shot(self.folder, os.path.join(self.folder, "places"), "one", sung)

  def middle(self, shot, frame):
    return shot.picture(frame, 160)[45, 80].astype(int).tolist()

  def corner(self, shot, frame):
    return shot.picture(frame, 160)[4, 4].astype(int).tolist()

  def assertWall(self, pixel):
    """The red wall, as light or dark as the brush leaves it there."""
    self.assertEqual(list(pixel[1:]), [0, 0])
    self.assertGreaterEqual(pixel[0], int(255 * (1 - scenery.grain)) - 1)

  def testWhatIsNearerCoversWhoIsFartherOff(self):
    shot = self.shot()
    self.assertEqual(self.middle(shot, 0), [0, 0, 255])
    self.assertWall(self.corner(shot, 0))
    self.assertEqual(self.middle(self.shot(states=[{"at": 0, "are": []}, {"at": 10, "are": ["slab"]}]), 12), [255, 255, 255])

  def testWhatGoesAtAWordOfTheSongIsThereBeforeAndGoneAfterwards(self):
    shot = self.shot(Sung(length=48, words=[("Now,", 10), ("now!", 20)]), goes=[{"what": "smith", "at": "now 2", "over": 4, "how": "fades"}])
    self.assertEqual(self.middle(shot, 18), [0, 0, 255])
    self.assertWall(self.middle(shot, 26))

  def testBlackRunsOverFromTheLeft(self):
    picture = self.shot(goes=[{"what": "wall", "at": 0, "over": 20, "how": "black from left"}]).picture(8, 160)
    self.assertEqual(picture[4, 4].tolist(), [0, 0, 0])
    self.assertWall(picture[4, 155].tolist())

  def testThePlaceIsPaintedInPatchesAndSinksIntoShadeBeyondTheReachOfItsLamp(self):
    row = self.shot().picture(0, 160)[2, :, 0].astype(int)
    self.assertGreater(len(set(row.tolist())), 3)
    self.assertGreaterEqual(int(row.min()), int(255 * (1 - scenery.grain)) - 1)
    shot = self.shot(light={"from": [0, 0, -1], "dark": 0.8, "reach": 3, "lamp": [-4, 6, 5]})
    lit = shot.picture(0, 160)[45, :, 0].astype(int)
    (lamp, _, _), = shot.seen(0)[2].seen([-4, 6, 5], 160, 90)
    self.assertGreaterEqual(int(lit[round(lamp)]), int(255 * (1 - scenery.grain)) - 1)
    self.assertLessEqual(int(lit[140]), int(255 * 0.2 * (1 + scenery.grain)) + 1)

  def testAnUnknownFieldAThingOrANameIsRefusedWithThoseThereAre(self):
    for said, told in (({"floods": [{"at": 2, "smells": 1}]}, "floods.0.smells is no field; there are at, over, colour, much"),
        ({"things": [{"what": "cloud", "at": [0, 0, 0]}]}, "there is no thing cloud"), ({"goes": [{"what": "roof"}]}, "there is no roof; there are everything, wall, slab, smith")):
      with self.assertRaises(DrawingError) as refused:
        self.shot(**said)
      self.assertIn(told, str(refused.exception))

  def testADrawnHeadHangsOnHisNeckIsCoveredByWhatIsNearerAndRefusedFromAnotherSide(self):
    picture = numpy.zeros((100, 60, 4), numpy.uint8)
    picture[10:90, 10:50] = (0, 255, 0, 255)
    os.makedirs(os.path.join(self.folder, "heads"))
    cv2.imencode(".png", picture)[1].tofile(os.path.join(self.folder, "heads", "calm.png"))
    self.write("heads/calm", {"who": "smith", "picture": "calm.png", "neck": [30, 85], "perHead": 80, "side": 0})
    hung = lambda **more: self.shot(heads={"smith": [{"at": 10, "drawing": "calm"}]}, eye=[{"on": "smith", "shows": "bust", "side": "front", "height": "eye"}], **more)
    shot = hung(states=[{"at": 0, "are": []}, {"at": 20, "are": ["slab"]}])
    (x, y, _), = shot.seen(12)[2].seen(shot.seen(12)[1]["smith.head"], 160, 90)
    self.assertEqual([shot.picture(frame, 160)[int(y), int(x)].tolist() == [0, 255, 0] for frame in (0, 12, 22)], [False, True, False])
    self.assertEqual(shot.picture(22, 160)[int(y), int(x)].tolist(), [255, 255, 255])
    with self.assertRaisesRegex(DrawingError, "smith is seen .* degrees off the side the head calm"):
      hung(people=[{"who": "smith", "faces": "right"}]).picture(12, 160)

  def testAFireBurnsUpwardFromWhereItStandsAndIsGoneWhenItGoes(self):
    fire = {"what": "fire", "at": [0, 5, 0], "size": 3, "thick": 1.4, "colours": ["#00ff00", "#00ff00"]}
    shot = self.shot(people=[], eye=[{"on": [0, 6, 0], "shows": 8, "side": "front", "height": 6}], things=[fire], goes=[{"what": "fire", "at": 20, "over": 2, "how": "fades"}])
    green = lambda frame: (lambda picture: (picture[..., 1] > 200) & (picture[..., 0] < 90))(shot.picture(frame, 160))
    rows, foot = numpy.nonzero(numpy.any([green(frame) for frame in range(0, 18, 2)], axis=(0, 2)))[0], 45 + 90 / 8
    self.assertTrue(rows.max() < foot + 6 and rows.min() < foot - 9, (rows.min(), rows.max()))
    self.assertFalse((green(4) == green(8)).all())
    self.assertFalse(green(24).any())

  def testAPlaceDrawnInPartsShiftsWithTheEyeStepsBackBehindPeopleAndLosesWhatGoes(self):
    studio.createProject(self.folder)
    square = lambda low, high, style: {"paths": {"edge": {"knots": [f"{low}!", f"{high.split(',')[0]},{low.split(',')[1]}!", f"{high}!", f"{low.split(',')[0]},{high.split(',')[1]}!"], "closed": True}},
      "marks": [{"id": "whole", "kind": "fill", "within": ["edge"], "style": style}]}
    studio.openProject(self.folder).edit("a wall and a post", TypeAdapter(list[Change]).validate_python([{"do": "put", "at": f"styles.{name}", "value": {"colour": colour}} for name, colour in (("pale", "#ffff00"), ("green", "#00ff00"))]
      + [{"do": "put", "at": "wall", "value": square("0,0", "200,100", "pale")}, {"do": "put", "at": "post", "value": square("99,0", "101,100", "green")}]))
    painted = {"at": [0, 6, -10], "focal": 100, "middle": [100, 50], "layers": [{"name": "wall", "part": "wall", "away": 40, "beyond": "pale"}, {"name": "post", "part": "post", "away": 15}]}
    self.write("places/room", {"colours": {}, "parts": {}, "painted": [painted]})
    seen = {}
    for aside in (0, 2):
      shot = self.shot(people=[], eye=[{"on": [aside, 6, 0], "shows": 6, "side": "front", "height": 6}], goes=[{"what": "post", "at": 20, "over": 2, "how": "fades"}])
      seen[aside] = shot.picture(0, 160)
    where = {aside: numpy.nonzero(picture[45, :, 0] < 60)[0].mean() for aside, picture in seen.items()}
    eye = shot.seen(0)[2]
    away = eye.focal(90) * 2 / (5 - eye.position[2])
    self.assertAlmostEqual(where[0] - where[2], away, delta=1)
    self.assertFalse((shot.picture(30, 160)[45, :, 0] < 60).any())
    coat = {back: self.shot(back=back).picture(0, 160) for back in (0, 1)}
    self.assertEqual(coat[0][45, 80].tolist(), coat[1][45, 80].tolist())
    self.assertLess(int(coat[1][4, 4].max()), int(coat[0][4, 4].max()) // 2)
    painted["layers"][1]["part"] = "pillar"
    self.write("places/room", {"colours": {}, "parts": {}, "painted": [painted]})
    with self.assertRaisesRegex(DrawingError, "names the part pillar"):
      self.shot()

  def testNoClothOfHisOwnComesAboveTheJawOfADrawnHead(self):
    told = HeadDrawing(who="smith", picture="x.png", neck=[100, 200], perHead=200, side=40)
    mouth, throat, ear = (145, 200), (100, 262), (70, 170)
    self.assertEqual([bool(aboveJaw(told, x, y)) for x, y in (mouth, throat, ear)], [True, False, True])
    self.assertEqual([bool(aboveJaw(told.model_copy(update={"rise": rise}), 60, 200)) for rise in (0, -18)], [False, True])

  def testTheSkyPassesFromColourToColourAndAWallRightBeforeTheEyeIsTold(self):
    colours = {"low": "#ff0000", "high": "#0000ff", "slab": "#ffffff"}
    self.write("places/room", {"colours": colours, "parts": {"sky": {"gradient": [[0, "low"], [20, "high"]]}, "post": {"only": ["post"], "faces": {"slab": ["-9,0,-8 9,0,-8 9,20,-8 -9,20,-8"]}}}})
    eye = [{"on": [0, 6, 0], "shows": 6, "side": "front", "height": 6, "lens": "wide"}]
    shot = self.shot(people=[], eye=eye)
    picture = shot.picture(0, 160)
    red, blue = picture[43, 80, 0], picture[20, 80, 2]
    self.assertGreater(int(red), 230)
    self.assertTrue(int(picture[43, 80, 2]) < int(blue) < 255, blue)
    self.assertEqual(shot.tooNear(), [])
    near = self.shot(people=[], states=["post"], eye=[{**eye[0], "on": [0, 6, -6]}])
    self.assertRegex(near.tooNear()[0], "post of the place stands right before the eye at frame 0 and fills 100%")

  def testAStageIsChangedByItsNamesAndOnlyWhereItIsTold(self):
    written = {"place": "room", "length": 48, "line": ["smith", "old"], "people": [{"who": "smith", "faces": "old", "does": [{"at": 0, "face": "calm"}, {"at": 30, "looks": "old.eyes"}]},
      {"who": "smith", "id": "old", "stands": [2, 0]}], "things": [{"what": "ball", "at": "smith.rightHand", "color": "#ff0000", "during": [2, 9]}], "eye": [{"at": 0, "shows": "waist"}]}
    self.write("stages/6.4", written)
    studio.createProject(self.folder)
    project = studio.openProject(self.folder)
    self.addCleanup(project.history.close)
    edit = lambda *changes: project.edit("a test", TypeAdapter(list[Change]).validate_python(list(changes)))[0]

    def held():
      with open(os.path.join(self.folder, "stages", "6.4.json"), encoding="utf-8") as file:
        return json.load(file)

    put = lambda at, value: {"do": "put", "at": f"stages.6.4.{at}", "value": value}
    told = edit(put("people.smith.does.@12", {"face": "rage"}), put("goes.0", {"what": "ball", "at": 9}),
      {"do": "set", "at": "stages.6.4.eye.@0.lens", "to": "long"}, {"do": "set", "at": "stages.6.4.people.old.stands", "to": [3, 0]})
    written["people"][0]["does"].insert(1, {"at": 12, "face": "rage"})
    written["people"][1]["stands"], written["eye"][0]["lens"], written["goes"] = [3, 0], "long", [{"what": "ball", "at": 9}]
    self.assertEqual(held(), written)
    self.assertIn("eye.@0.lens made", told["changes"]["stages.6.4"])
    for change, reason in ((put("people.smith.does.@12.pose", "dances"), "smith knows no pose dances; there are stand"), (put("people.smith.does.@12.hat", 1), "hat is no field"),
        (put("people.smith.does.@30.looks", "old.eye"), "of old there are head, eyes"), ({"do": "set", "at": "stages.6.4.people.jones.faces", "to": "left"}, "there is no jones; there are smith, old"),
        ({"do": "remove", "at": "people.smith"}, "there is no person smith")):
      with self.assertRaisesRegex(DrawingError, reason):
        edit(change)
    self.assertEqual(held(), written)

  def testAPlaceIsLookedAtAsAPlaceAndAHeadThatGoesFarUpIsTold(self):
    spot = [0, 9, -6]
    looking = lambda looks: self.shot(people=[{"who": "smith", "faces": "viewer", "still": True, "does": [{"looks": looks}]}])
    named = looking(None)
    eyes = named.played.posed(0)[1]["smith.head"]
    gaze = lambda looks: looking(looks).played.posed(0)[0]["smith"][3]
    numpy.testing.assert_allclose(gaze({"place": spot}), (spot - eyes) / numpy.linalg.norm(spot - eyes), atol=1e-6)
    numpy.testing.assert_allclose(gaze(spot), numpy.array(spot) / numpy.linalg.norm(spot), atol=1e-6)
    self.assertEqual(raisedHeads(looking({"place": spot})), [])
    line, = raisedHeads(looking(spot))
    self.assertRegex(line, r"the head of smith goes 5[0-9] degrees up at frame 0, more than 25 from 0 to 46: he looks \[0.0, 9.0, -6.0\], and that is a direction")

  def testWhatIsMissingFromAStageFolderIsNamed(self):
    self.shot()
    places = os.path.join(self.folder, "places")
    show = lambda name="one", places=places: seen(self.folder, places, name, [0], 160)
    for missing, reason in (("people/everyone", "no people/everyone.json; it has to hold the poses anybody knows"), ("people/smith", "there is no smith in .*; there are everyone"),
        ("places/room", "there is no place room; there are none yet"), ("stages/one", "there is no stage one; there are none yet")):
      path = os.path.join(self.folder, f"{missing}.json")
      os.rename(path, path + ".away")
      with self.assertRaisesRegex(DrawingError, reason):
        show()
      os.rename(path + ".away", path)
    with self.assertRaisesRegex(DrawingError, "there is no folder .* with the places"):
      show(places=places + "s")

  def testANameThatIsAPartOfThePlaceAndAThingIsRefusedUntilTheThingHasAnID(self):
    self.write("places/room", {**place, "parts": {**place["parts"], "sword": place["parts"]["slab"]}})
    sword, goes = {"what": "sword", "at": "smith.rightHand"}, [{"what": "sword"}]
    with self.assertRaisesRegex(DrawingError, "sword is a part of the place and a thing on the stage"):
      self.shot(things=[sword], goes=goes)
    self.assertEqual(self.shot(things=[{**sword, "id": "his"}], goes=goes).steps[0].names, ("sword",))

  def testASwordTurnsTheShortestWayFromOneFrameToTheNext(self):
    turns = [{"at": 10, "along": [1, 0, 0]}, {"at": 20, "along": [0, 1, 0]}]
    shot = self.shot(things=[{"what": "sword", "at": "smith.rightHand", "along": turns}])
    way = lambda frame: alongAt(shot.round.things[0], shot.played, shot.seen(frame)[1], frame)
    numpy.testing.assert_allclose([way(frame) for frame in (0, 15, 30)], [[1, 0, 0], [0.5 ** 0.5, 0.5 ** 0.5, 0], [0, 1, 0]], atol=1e-6)


if __name__ == "__main__":
  unittest.main()
