"""A staged shot in its place: who is nearer covers the other, what goes is gone, and what nobody understands is refused."""
import json
import os
import tempfile
import unittest

from artwork.curves import DrawingError
from stage.playing import Shot
from stage.shots import Sung

# A red wall five heads away from where people stand, and a white slab that hangs before them.
place = {"colours": {"wall": "#ff0000", "slab": "#ffffff"}, "parts": {
  "wall": {"faces": {"wall": ["-90,-90,5 90,-90,5 90,90,5 -90,90,5"]}},
  "slab": {"only": ["slab"], "faces": {"slab": ["-90,-90,-3 90,-90,-3 90,90,-3 -90,90,-3"]}}}}
people = {"smith": {"look": {"coat": {"colour": "#0000ff"}}}, "everyone": {"poses": [{"id": "stand"}]}}


class Placed(unittest.TestCase):
  def setUp(self):
    folder = tempfile.TemporaryDirectory()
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

  def testWhatIsNearerCoversWhoIsFartherOff(self):
    shot = self.shot()
    self.assertEqual((self.middle(shot, 0), self.corner(shot, 0)), ([0, 0, 255], [255, 0, 0]))
    self.assertEqual(self.middle(self.shot(states=[{"at": 0, "are": []}, {"at": 10, "are": ["slab"]}]), 12), [255, 255, 255])

  def testWhatGoesAtAWordOfTheSongIsThereBeforeAndGoneAfterwards(self):
    shot = self.shot(Sung(length=48, words=[("Now,", 10), ("now!", 20)]), goes=[{"what": "smith", "at": "now 2", "over": 4, "how": "fades"}])
    self.assertEqual([self.middle(shot, frame) for frame in (18, 26)], [[0, 0, 255], [255, 0, 0]])

  def testBlackRunsOverFromTheLeft(self):
    picture = self.shot(goes=[{"what": "wall", "at": 0, "over": 20, "how": "black from left"}]).picture(8, 160)
    self.assertEqual((picture[4, 4].tolist(), picture[4, 155].tolist()), ([0, 0, 0], [255, 0, 0]))

  def testAnUnknownFieldAThingOrANameIsRefusedWithThoseThereAre(self):
    for said, told in (({"floods": [{"at": 2, "smells": 1}]}, "floods.0.smells is no field; there are at, over, colour, much"),
        ({"things": [{"what": "cloud", "at": [0, 0, 0]}]}, "there is no thing cloud"), ({"goes": [{"what": "roof"}]}, "there is no roof; there are everything, wall, slab, smith")):
      with self.assertRaises(DrawingError) as refused:
        self.shot(**said)
      self.assertIn(told, str(refused.exception))


if __name__ == "__main__":
  unittest.main()
