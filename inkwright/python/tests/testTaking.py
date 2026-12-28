"""What is taken from a reference: areas with their tones, leaks refused, ink with a gap."""
import os
import tempfile
import unittest

import cv2
import numpy

from artwork import pictures, studio
from artwork.curves import DrawingError
from artwork.edits import Put, Take
from artwork.painting import Window

ground, light, dark, ink = (200, 200, 90), (60, 160, 220), (30, 90, 140), (20, 20, 20)


class Taking(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    self.addCleanup(self.folder.cleanup)
    picture = numpy.full((240, 320, 3), ground, numpy.uint8)
    cv2.circle(picture, (100, 120), 60, light, -1, cv2.LINE_AA)
    cv2.rectangle(picture, (70, 120), (130, 150), dark, -1)
    cv2.line(picture, (190, 60), (236, 60), ink, 5)
    cv2.line(picture, (248, 60), (300, 60), ink, 5)
    path = os.path.join(self.folder.name, "concept.png")
    cv2.imwrite(path, picture)
    project = os.path.join(self.folder.name, "project")
    studio.createProject(project)
    self.project = studio.openProject(project)
    self.project.importReference("concept", path, None, (0, 0), 2, "", "a concept")

  def take(self, **given):
    self.project.edit("taken", [Take(do="take", at="thing", reference="concept", **given)])
    with self.project.library() as library:
      return library.part("thing"), library.shapes("thing", [], {}, 0.05)

  def testTonesLieOnOneAnotherAtTheirPlaceAndSize(self):
    part, shapes = self.take(window=(10, 20, 80, 80), leaveOut=["#5ac8c8"], tones=[{"id": "light", "like": ["50,45"]},
      {"id": "dark", "like": ["50,68"]}])
    self.assertEqual([mark.id for mark in part.marks], ["light", "dark"])
    areas = [abs(cv2.contourArea(shape.rings[0].reshape(-1, 2).astype(numpy.float32))) for shape in shapes]
    self.assertAlmostEqual(areas[0], numpy.pi * 30.25 ** 2, delta=25)
    self.assertAlmostEqual(areas[1], 30.5 * 15.5, delta=12)
    self.assertLessEqual(len(part.paths["light"].knots), 12)
    self.assertEqual(sum(knot.endswith("!") for knot in part.paths["dark"].knots), 4)

  def testAThingThatRunsOutOfItsWindowIsRefusedUntilTheSideIsNamed(self):
    asked = {"window": (10, 20, 40, 80), "leaveOut": ["#5ac8c8"], "tones": [{"id": "light", "like": ["40,45", "40,68"]}]}
    with self.assertRaisesRegex(DrawingError, "runs out of the window at the right"):
      self.take(**asked)
    self.assertEqual(len(self.take(**asked, open=["right"])[0].marks), 1)

  def testWhatALandscapeTookLiesBesideItsRecipeAndIsPaintedFromThere(self):
    put = Put(do="put", at="landscapes.shore", value={"frame": [0, 0, 160, 120], "paper": 0, "palette": {"grey": "#808080"}, "parts": [{"id": "far",
      "depth": 9, "marks": [{"id": "ground", "kind": "area", "colour": "grey", "outlines": ["-9,-9 170,-9 170,130 -9,130"]}]}]})
    self.project.edit("taken", [put, Take(do="take", at="landscapes.shore.parts.far.marks.sun", reference="concept", window=(10, 20, 80, 80),
      leaveOut=["#5ac8c8"], tones=[{"id": "light", "like": ["50,45"]}, {"id": "dark", "like": ["50,68"]}])])
    with self.project.library() as library:
      layers = library.landscape("shore").parts[0].marks[1].layers
      picture = pictures.drawnPicture(pictures.Panel(of="landscapes.shore"), library, Window(0, 0, 160, 120, 1))
    self.assertEqual([layer.outlines for layer in layers], [None, None])
    # The colours of the concept are written as blue, green and red.
    for place, colour in (((50, 45), light), ((50, 68), dark), ((120, 100), (128, 128, 128))):
      self.assertLess(max(abs(round(float(value) * 255) - tone) for value, tone in zip(picture[place[1], place[0]], colour[::-1])), 3)

  def testWhatIsSmallerThanAHandDrawsGoesToTheToneRoundItAndEdgesRunFromCornerToCorner(self):
    picture = numpy.full((240, 320, 3), light, numpy.uint8)
    cv2.rectangle(picture, (100, 60), (220, 180), dark, -1)
    for spot in ((40, 40), (60, 200), (160, 120), (250, 90)):
      cv2.circle(picture, spot, 3, dark if spot[0] != 160 else light, -1, cv2.LINE_AA)
    path = os.path.join(self.folder.name, "specks.png")
    cv2.imwrite(path, picture)
    self.project.importReference("specks", path, None, (0, 0), 2, "", "a slab among specks")
    asked = {"do": "take", "at": "slab", "reference": "specks", "window": (0, 0, 160, 120), "open": ["left", "right", "top", "bottom"],
      "tones": [{"id": "light", "like": ["10,10"]}, {"id": "dark", "like": ["60,40"]}]}
    counts = []
    for given in ({}, {"hand": 6, "straight": True}):
      self.project.edit("taken", [Take(**asked, **given)])
      with self.project.library() as library:
        part = library.part("slab")
      counts.append(len(part.marks))
    self.assertEqual(counts, [5, 2])
    corners = numpy.array([[float(value) for value in knot.rstrip("!").split(",")] for knot in part.paths["dark"].knots])
    self.assertEqual(len(corners), 4)
    self.assertLess(numpy.abs(corners[numpy.lexsort(corners.T.round())] - [[50, 30], [110.5, 30], [50, 90.5], [110.5, 90.5]]).max(), 2)

  def testInkIsOneStrokeAcrossItsGap(self):
    asked = {"window": (90, 20, 65, 20), "tones": [{"id": "line", "like": ["#141414"]}], "ink": True}
    self.assertEqual(len(self.take(**asked)[0].marks), 2)
    part = self.take(**asked, bridge=5)[0]
    self.assertEqual([mark.id for mark in part.marks], ["line"])
    widths = [width for share, width in part.marks[0].widths if 0.1 < share < 0.9]
    self.assertTrue(all(abs(width - 2.6) < 0.6 for width in widths), widths)


if __name__ == "__main__":
  unittest.main()
