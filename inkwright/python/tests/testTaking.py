"""What is taken from a reference: areas with their tones, leaks refused, ink with a gap."""
import os
import tempfile
import unittest

import cv2
import numpy

from artwork import studio
from artwork.curves import DrawingError
from artwork.edits import Take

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
    self.project.importReference("concept", path, None, (0, 0), 2, "", "", "a concept") if False else \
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

  def testInkIsOneStrokeAcrossItsGap(self):
    asked = {"window": (90, 20, 65, 20), "tones": [{"id": "line", "like": ["#141414"]}], "ink": True}
    self.assertEqual(len(self.take(**asked)[0].marks), 2)
    part = self.take(**asked, bridge=5)[0]
    self.assertEqual([mark.id for mark in part.marks], ["line"])
    widths = [width for share, width in part.marks[0].widths if 0.1 < share < 0.9]
    self.assertTrue(all(abs(width - 2.6) < 0.6 for width in widths), widths)


if __name__ == "__main__":
  unittest.main()
