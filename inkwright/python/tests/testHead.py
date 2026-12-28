"""A head drawn from a picture: its features off the skin, its faces, its light, and what a stage gets of it."""
import json
import os
import tempfile
import unittest

import cv2
import numpy

from artwork import heads, studio
from artwork.curves import DrawingError
from artwork.edits import Change
from pydantic import TypeAdapter
from stage.hanging import readDrawing

hair, skin, shade, white, iris, ink, ground = "#c02020", "#e0b090", "#905040", "#f4f4f4", "#3060c0", "#101010", "#406080"
scarf = "#20a040"


def concept():
  """An invented head of circles, looking at us, lit from the left."""
  picture = numpy.zeros((400, 320, 3), numpy.uint8)
  bgr = lambda text: tuple(int(text[place:place + 2], 16) for place in (5, 3, 1))
  picture[:] = bgr(ground)
  cv2.ellipse(picture, (160, 180), (112, 132), 0, 0, 360, bgr(ink), -1)
  cv2.ellipse(picture, (160, 180), (108, 128), 0, 0, 360, bgr(hair), -1)
  cv2.ellipse(picture, (160, 210), (80, 100), 0, 0, 360, bgr(skin), -1)
  half = picture.copy()
  cv2.ellipse(half, (160, 210), (80, 100), 0, 0, 360, bgr(shade), -1)
  picture[:, 200:] = half[:, 200:]
  for x in (125, 195):
    cv2.ellipse(picture, (x, 200), (24, 13), 0, 0, 360, bgr(ink), -1)
    cv2.ellipse(picture, (x, 201), (21, 10), 0, 0, 360, bgr(white), -1)
    cv2.circle(picture, (x, 200), 9, bgr(iris), -1)
  cv2.rectangle(picture, (120, 304), (200, 380), bgr(scarf), -1)
  cv2.line(picture, (140, 266), (180, 266), bgr(ink), 5)
  return picture


def eye(x):
  return {"off": f"{x - 30},182! {x + 30},182! {x + 30},220! {x - 30},220!", "upper": f"{x - 22},200 {x - 10},190 {x + 10},190 {x + 22},200",
    "lower": f"{x - 22},201 {x - 10},212 {x + 10},212 {x + 22},201", "iris": f"{x},200", "size": 18}


class Heads(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    self.addCleanup(self.folder.cleanup)
    path = os.path.join(self.folder.name, "concept.png")
    cv2.imwrite(path, concept())
    project = os.path.join(self.folder.name, "project")
    studio.createProject(project)
    self.project = studio.openProject(project)
    self.project.importReference("concept", path, None, (0, 0), 1, "", "a concept")
    self.change = {"do": "head", "at": "smith", "reference": "concept", "window": (0, 0, 320, 400), "keep": "2,2! 318,2! 318,398! 2,398!", "ground": [ground], "ink": [ink],
      "collar": {"scarf": "collar"}, "tones": [{"id": "scarf", "like": [scarf]}, {"id": "hair", "like": [hair]}, {"id": "skin", "like": [skin]}, {"id": "shade", "like": [shade]},
        {"id": "white", "like": [white], "within": ["leftEye", "rightEye"]}, {"id": "iris", "like": [iris], "within": ["leftEye", "rightEye"]}],
      "middle": "160,200", "mouth": "160,266", "side": 0, "eyes": {"leftEye": eye(125), "rightEye": eye(195)}, "loose": {"mouth": ["132,256! 188,256! 188,276! 132,276!"]},
      "shadows": {"right": {"within": ["60,80! 120,80! 120,330! 60,330!"]}}}

  def draw(self, **given):
    self.project.edit("a head", [TypeAdapter(Change).validate_python(self.change | given)])

  def testAFaceIsAPoseOfTheHeadAndAStageCanHangIt(self):
    self.draw()
    held = os.path.join(self.folder.name, "heads")
    with self.project.library() as library:
      for name, settings in (("looks", {"lookX": 1}), ("shut", {"lids": 1}), ("litRight", {"light": 2})):
        heads.handedOver(library, "smith", [], settings, "smith", held, 330, name)
    drawn = {name: readDrawing(self.folder.name, name) for name in ("looks", "shut", "litRight")}
    told, layers = drawn["looks"]
    at = lambda name, x, y: drawn[name][1][round(told.neck[1] + (y - 200) * told.perHead / long - 0.4 * told.perHead), round(told.neck[0] + (x - 160) * told.perHead / long)]
    long = 66 / heads.eyesToMouth
    colour = lambda text: [int(text[place:place + 2], 16) / 255 for place in (1, 3, 5)]
    for name, x, y, expected in (("looks", 109, 200, white), ("looks", 134, 205, iris), ("shut", 125, 196, skin), ("looks", 160, 70, hair), ("shut", 160, 266, ink)):
      numpy.testing.assert_allclose(at(name, x, y)[:4], [*colour(expected), 1], atol=0.06, err_msg=f"{name} at {x},{y}")
    self.assertEqual([round(float(at(name, x, 240)[4])) for name in ("shut", "litRight") for x in (100, 220)], [0, 1, 1, 0])
    self.assertEqual(at("shut", 10, 10)[3], 0)
    self.assertEqual(list(told.collar.values()), ["collar"])
    numpy.testing.assert_allclose(at("shut", 160, 350)[:3], colour(next(iter(told.collar))), atol=0.02)

  def testBetweenTwoHeadsTheSecondComesDownFromTheCrown(self):
    points = {"crown": "160,48", "chin": "160,310", "left": "80,210", "right": "240,210", "leftEye": "125,200", "rightEye": "195,200", "leftMouth": "140,266", "rightMouth": "180,266"}
    self.draw(points=points)
    put = lambda at, value: TypeAdapter(Change).validate_python({"do": "put", "at": at, "value": value})
    self.project.edit("another", [TypeAdapter(Change).validate_python(self.change | {"at": "jones", "points": points}), put("styles.jonesHair", {"colour": "#208020"}),
      put("poses.young", {"part": "smith"}), put("poses.old", {"part": "jones", "set": {"lids": 1}})])
    held = os.path.join(self.folder.name, "heads")
    with self.project.library() as library:
      heads.handedOverBetween(library, "young", "old", 3, "smith", held, 200, "ages")
    long = 66 / heads.eyesToMouth
    for number, lids in ((1, white), (3, skin)):
      told, layers = readDrawing(self.folder.name, f"ages{number}")
      at = lambda x, y: layers[round(told.neck[1] + (y - 200) * 200 / long - 0.4 * 200), round(told.neck[0] + (x - 160) * 200 / long), :3]
      share = number / 4
      numpy.testing.assert_allclose(at(160, 70), [(int(hair[place:place + 2], 16) * (1 - share) + int("#208020"[place:place + 2], 16) * share) / 255 for place in (1, 3, 5)], atol=0.05)
      numpy.testing.assert_allclose(at(109, 200), [int(lids[place:place + 2], 16) / 255 for place in (1, 3, 5)], atol=0.06)

  def testWhatIsNotDrawnIsRefused(self):
    self.draw()
    with self.project.library() as library, self.assertRaisesRegex(DrawingError, "no shadow for a light from below; there are own, right"):
      heads.handedOver(library, "smith", [], {"light": 3}, "smith", self.folder.name, 330, "litBelow")
    with self.assertRaisesRegex(DrawingError, "from up to 50 degrees"):
      self.draw(rise=70)


if __name__ == "__main__":
  unittest.main()
