"""A person in poses: what he is made of holds, what is asked is done or refused, and what is seen follows."""
import itertools
import unittest

import cv2
import numpy

from artwork.curves import DrawingError
from people.between import between
from people.dressing import dressed
from people.model import BodyPose, Eye, Person
from people.seeing import Seen
from people.solving import Body, Unreachable
from people.trying import SheetView, factsOf, solved, tried

smith = Person()
lunge = BodyPose.model_validate({"id": "lunge", "facing": "left", "hips": -20, "twist": -40, "lean": [15, 0],
  "feet": {"right": {"at": [1.8, -0.2]}, "left": {"at": [-2, 0.2], "heel": 30}}, "pelvis": {"forward": 0.4, "sink": 0.2},
  "hands": {"left": {"toward": [1, 0, 0]}, "right": {"at": "hip+0.2,0.4,0.6", "elbow": "back"}}})
raised = BodyPose.model_validate({"id": "raised", "like": "lunge", "hips": 40, "twist": 20, "arch": 20,
  "feet": {"left": {"heel": 0}}, "hands": {"left": {"toward": [0, 1, 0.1]}}})


def lengths(body):
  joints = body.joints
  pairs = [("pelvis", "loin"), ("loin", "neck"), ("neck", "skull"), *((side + first, side + second) for side in ("left", "right") for
    first, second in (("Hip", "Knee"), ("Knee", "Ankle"), ("Shoulder", "Elbow"), ("Elbow", "Wrist")))]
  return numpy.array([numpy.linalg.norm(joints[first] - joints[second]) for first, second in pairs])


class People(unittest.TestCase):
  def testBonesKeepTheirLengthInEveryPoseAndOnTheWay(self):
    bones = smith.bones
    stated = [bones.loin, bones.chest, bones.neck, *(2 * [bones.thigh, bones.shin, bones.upperArm, bones.forearm])]
    first, second = (body for _, body in solved(smith, [lunge, raised]))
    for body in (first, second, *(between(first, second, share) for share in (0.2, 0.5, 0.8))):
      numpy.testing.assert_allclose(lengths(body), stated, atol=1e-6)

  def testAPoseLikeAnotherKeepsWhatItDoesNotSay(self):
    (_, first), (_, second) = solved(smith, [lunge, raised])
    numpy.testing.assert_allclose(first.joints["rightAnkle"], second.joints["rightAnkle"], atol=1e-9)
    self.assertEqual((second.pose.feet["left"].at, second.pose.feet["left"].heel), ((-2, 0.2), 0))
    self.assertEqual(second.pose.hands["right"].at, "hip+0.2,0.4,0.6")

  def testAViewOfASheetStandsAsLargeAsTheBodyWithItsFeetOnOneLine(self):
    def painted(window, scale):
      # A black block from the ground to a height of seven heads, two heads broad, on white.
      left, top, width, height = window
      picture = numpy.full((round(height * scale), round(width * scale), 3), 255, numpy.uint8)
      picture[round((-7 - top) * scale):round(-top * scale), round((-1 - left) * scale):round((1 - left) * scale)] = 0
      return picture
    sheet = SheetView("block", (-2, -9, 4, 9.5), painted)
    picture, _, _ = tried(smith, [BodyPose(id="stand")], [Eye(distance=300)], 0, 750, 6, [sheet])
    cell, body = picture[-950:, :400], picture[-950:, 400:]
    block = numpy.nonzero((cell == 0).all(2).any(1))[0]
    self.assertEqual((block[0], block[-1] + 1), (200, 900))
    drawn = numpy.nonzero((body < 60).all(2).any(1))[0]
    red = numpy.nonzero(((cell[..., 0] > 200) & (cell[..., 1] < 80)).any(1))[0]
    numpy.testing.assert_allclose((drawn[0], drawn[-1]), (red[0], red[-1]), atol=5)
    self.assertLess(abs(drawn[-1] - 900), 20)
    with self.assertRaisesRegex(DrawingError, "block is not in head lengths"):
      SheetView("block", (0, 0, 400, 720), painted)

  def testAHandLiesAtThePlaceItIsGiven(self):
    body = Body(smith, BodyPose.model_validate({"id": "holds", "facing": "right", "hands": {"right": {"at": [1.6, 5.2, 0.1]}}}))
    numpy.testing.assert_allclose(body.middleOf("right"), [1.6, -5.2, 0.1], atol=0.03)

  def testWhatIsOutOfReachIsRefusedWithWhatIsMissing(self):
    with self.assertRaisesRegex(Unreachable, "right arm is 1.[0-9]+ heads short"):
      Body(smith, BodyPose.model_validate({"id": "far", "hands": {"right": {"at": [4.2, 6, -0.8]}}}))
    with self.assertRaisesRegex(Unreachable, "0.[0-9]+ heads too far from the hip"):
      Body(smith, BodyPose.model_validate({"id": "split", "feet": {"left": {"at": [3.2, 0]}, "right": {"at": [-4.6, 0]}}}))

  def testAnArmTowardsTheViewerIsForeshortenedAndLiesBeforeTheBody(self):
    body = Body(smith, BodyPose.model_validate({"id": "points", "hands": {"left": {"toward": [1, 0.1, -0.2]}}}))
    shown = {turn: numpy.linalg.norm(numpy.subtract(*(Seen(body, Eye(turn=turn)).seen(body.joints[name])[:2] for name in ("leftShoulder", "leftWrist"))))
      for turn in (0, 90)}
    self.assertLess(shown[0], 0.5 * shown[90])
    self.assertRegex(factsOf(body, Eye())["leftArm"], "before it$")
    self.assertRegex(factsOf(body, Eye(turn=180))["leftArm"], "behind it$")

  def testAtLeastHalfOfTheClothIsBlackAndItsShapesHaveFewKnots(self):
    dressedSmith = Person.model_validate({"skin": {"style": "skin", "dark": "shade"}, "drawn": [{"part": "smithHead", "shows": "head"}, {"part": "smithFist", "shows": "fist"}],
      "clothes": {"coat": {"style": "wool", "beltStyle": "leather"}, "trousers": {"style": "linen"}, "boots": {"style": "hide"}}})
    (_, body), (_, other) = solved(dressedSmith, [lunge, raised])
    for drawing in (dressed(body, Eye(), (-0.7, -0.5, -0.4), None), dressed(other, Eye(turn=40), (0.6, -0.6, -0.5), None)):
      masks = {True: numpy.zeros((1200, 1200), numpy.uint8), False: numpy.zeros((1200, 1200), numpy.uint8)}
      for mark in drawing["marks"]:
        if mark["kind"] == "fill" and mark["style"] in ("ink", "wool", "linen", "hide"):
          knots = numpy.array([[float(value) for value in knot.rstrip("!").split(",")] for knot in drawing["paths"][mark["id"]]["knots"]])
          self.assertLess(len(knots), 50)
          cv2.fillPoly(masks[mark["style"] == "ink"], [(knots + (600, 1100)).astype(numpy.int32)], 1)
          if mark["style"] == "ink":
            masks[False][cv2.fillPoly(numpy.zeros((1200, 1200), numpy.uint8), [(knots + (600, 1100)).astype(numpy.int32)], 1) > 0] = 0
      self.assertLess(masks[False].sum(), 0.5 * masks[True].sum())
      self.assertGreater(masks[False].sum(), 0.15 * masks[True].sum())

  def testLeftAndRightMirrorOneAnother(self):
    sides = {"left": "right", "right": "left"}
    stance = {"feet": {"left": {"at": [0.8, 0.5]}, "right": {"at": [-0.8, -0.4]}}, "hands": {"left": {"at": "head+0.2,0.1,0.8", "elbow": "out"}}}
    mirrored = {"feet": {sides[side]: {"at": [foot["at"][0], -foot["at"][1]]} for side, foot in stance["feet"].items()},
      "hands": {"right": stance["hands"]["left"]}}
    first = Body(smith, BodyPose.model_validate({"id": "one", "hips": 20, "twist": 15, "lean": [5, 8], **stance}))
    second = Body(smith, BodyPose.model_validate({"id": "two", "hips": -20, "twist": -15, "lean": [5, -8], **mirrored}))
    for side, name in itertools.product(sides, ("Knee", "Elbow", "Wrist", "Shoulder")):
      numpy.testing.assert_allclose(first.joints[side + name], second.joints[sides[side] + name] * (-1, 1, 1), atol=0.12)
