import unittest
from fractions import Fraction

from pydantic import ValidationError

from videoEdit import keyframes
from videoEdit.keyframes import Keyframe, valueAt
from videoEdit.projectFiles import ProjectError, problemsOf
from videoEdit.strictModel import StrictModel


def key(frame, value, interpolation="linear", bezier=None):
  return Keyframe(frame=frame, value=Fraction(value), interpolation=interpolation,
    bezier=None if bezier is None else [Fraction(number) for number in bezier])


class Holder(StrictModel):
  value: keyframes.Animated


class ValueTests(unittest.TestCase):
  def testANumberOrOneKeyframeIsThatValueOnEveryFrame(self):
    for value in (Fraction(3, 7), [key(5, "3/7")]):
      self.assertEqual([valueAt(value, frame) for frame in (-100, 4, 5, 6, 1000)], [Fraction(3, 7)] * 5)

  def testBeforeTheFirstKeyframeAndFromTheLastOnTheValueIsTheirs(self):
    curve = [key(10, 2), key(20, 6)]
    self.assertEqual([valueAt(curve, frame) for frame in (-3, 9, 10, 20, 21, 500)], [2, 2, 2, 6, 6, 6])

  def testLinearGoesFromOneKeyframeToTheNextInEqualSteps(self):
    curve = [key(10, 2), key(14, 3)]
    self.assertEqual([valueAt(curve, frame) for frame in range(10, 15)],
      [Fraction(2), Fraction(9, 4), Fraction(5, 2), Fraction(11, 4), Fraction(3)])

  def testHoldKeepsAKeyframesValueUntilTheNextKeyframesFrame(self):
    curve = [key(0, 5, "hold"), key(3, 9, "linear"), key(5, 1)]
    self.assertEqual([valueAt(curve, frame) for frame in range(6)], [5, 5, 5, 9, 5, 1])

  def testTheEasedKindsFollowTheirStatedCurves(self):
    shares = [Fraction(step, 8) for step in range(9)]
    curves = {"easeIn": lambda x: x * x, "easeOut": lambda x: 1 - (1 - x) * (1 - x),
      "easeInOut": lambda x: x * x * (3 - 2 * x)}
    for name, curve in curves.items():
      with self.subTest(interpolation=name):
        self.assertEqual([valueAt([key(0, 10, name), key(8, 26)], frame) for frame in range(9)],
          [10 + 16 * curve(share) for share in shares])
    # Each starts at 0 and ends at 1; in the middle ease in is a quarter of the way, ease out three quarters and
    # ease in-out a half.
    self.assertEqual([valueAt([key(0, 0, name), key(2, 1)], 1) for name in curves],
      [Fraction(1, 4), Fraction(3, 4), Fraction(1, 2)])

  def testAnInterpolationBelongsToTheKeyframeItLeaves(self):
    curve = [key(0, 0, "easeIn"), key(4, 16, "hold"), key(8, 0)]
    self.assertEqual([valueAt(curve, frame) for frame in range(9)], [0, 1, 4, 9, 16, 16, 16, 16, 0])

  def testABezierThroughTheDiagonalIsLinear(self):
    curve = [key(0, 0, "bezier", ("1/3", "1/3", "2/3", "2/3")), key(8, 8)]
    for frame in range(9):
      self.assertLess(abs(valueAt(curve, frame) - frame), Fraction(1, 2 ** 28))

  def testABezierIsTheCurvesHeightWhereItsParameterReachesTheShare(self):
    # x(t) and y(t) of the curve through (0.25, 0.75) and (0.5, 1), worked out here: at t = 1/2 the curve is at
    # x = 13/32 and y = 25/32, so a share of 13/32 of the way gives 25/32 of the change.
    control = ("1/4", "3/4", "1/2", "1")
    self.assertEqual(valueAt([key(0, 0, "bezier", control), key(32, 32)], 13), 25)
    # The parameter is a multiple of 2 ** -32, the largest at which x has not passed the share.
    x = lambda t: 3 * (1 - t) ** 2 * t * Fraction(1, 4) + 3 * (1 - t) * t ** 2 * Fraction(1, 2) + t ** 3
    y = lambda t: 3 * (1 - t) ** 2 * t * Fraction(3, 4) + 3 * (1 - t) * t ** 2 * 1 + t ** 3
    share = Fraction(5, 32)
    parameter = max(Fraction(step, 2 ** 12) for step in range(2 ** 12) if x(Fraction(step, 2 ** 12)) <= share)
    found = valueAt([key(0, 0, "bezier", control), key(32, 1)], 5)
    self.assertTrue(y(parameter) <= found < y(parameter + Fraction(1, 2 ** 12)))
    self.assertEqual((found * 2 ** 98).denominator, 1)

  def testAValueNeverLeavesTheRangeBetweenTwoKeyframes(self):
    for interpolation, bezier in (("easeIn", None), ("easeOut", None), ("easeInOut", None),
        ("bezier", ("1", "0", "0", "1")), ("bezier", ("0", "1", "1", "0"))):
      values = [valueAt([key(0, 3, interpolation, bezier), key(40, 7)], frame) for frame in range(41)]
      self.assertEqual((values[0], values[-1], all(3 <= value <= 7 for value in values),
        all(later >= earlier for earlier, later in zip(values, values[1:]))), (3, 7, True, True))

  def testValuesOverAStretchAreTheValueOnEachOfItsFrames(self):
    curve = [key(2, 0), key(6, 8, "hold"), key(9, 1)]
    self.assertEqual(keyframes.valuesOver(curve, -1, 12), [valueAt(curve, frame) for frame in range(-1, 12)])
    self.assertEqual(keyframes.valuesOver(curve, 9, 12), [1, 1, 1])
    self.assertEqual((keyframes.valuesOver([key(4, 5)], 0, 3), keyframes.valuesOver(Fraction(2), 0, 3)),
      ([5, 5, 5], [2, 2, 2]))

  def testTheLevelsOfAValueAreItsNumberOrItsKeyframesValues(self):
    self.assertEqual((keyframes.levelsOf(Fraction(3)), keyframes.levelsOf([key(0, 1), key(9, 4)])), ([3], [1, 4]))


class ShapeTests(unittest.TestCase):
  def refused(self, value):
    with self.assertRaises(ValidationError) as raised:
      Holder.model_validate({"value": value})
    return problemsOf(raised.exception)

  def testAValueIsANumberAsTextOrKeyframes(self):
    self.assertEqual((Holder.model_validate({"value": "2.5"}).value, Holder(value=Fraction(1, 3)).model_dump(mode="json")),
      (Fraction(5, 2), {"value": "1/3"}))
    for wrong in (2.5, 1, None):
      self.assertEqual(self.refused(wrong), "value.number: Value error, a time is text holding seconds as a decimal or "
        f"a fraction, such as \"12.5\" or \"1001/30000\", got {wrong!r}")

  def testAKeyframedValueNeedsAKeyframeAndItsKeyframesInOrderOneAFrame(self):
    plain = lambda frame: {"frame": frame, "value": "1", "interpolation": "linear", "bezier": None}
    self.assertEqual(self.refused([]), "value: Value error, a keyframed value has at least one keyframe")
    for frames in ([3, 3], [5, 2]):
      self.assertEqual(self.refused([plain(frame) for frame in frames]), "value: Value error, a value's keyframes "
        f"are in order of their frames, one a frame, got frames {frames}")
    self.assertEqual([keyframe.frame for keyframe in Holder.model_validate({"value": [plain(-4), plain(9)]}).value],
      [-4, 9])

  def testAnUnknownInterpolationOrAMisplacedOrWrongBezierIsRefused(self):
    self.assertEqual(self.refused([{"frame": 0, "value": "1", "interpolation": "smooth", "bezier": None}]),
      "value.keyframes.0: Value error, a keyframe's interpolation is one of ['hold', 'linear', 'easeIn', 'easeOut', "
      "'easeInOut', 'bezier'], got 'smooth'")
    for interpolation, bezier in (("bezier", None), ("linear", ["0", "0", "1", "1"])):
      self.assertEqual(self.refused([{"frame": 0, "value": "1", "interpolation": interpolation, "bezier": bezier}]),
        "value.keyframes.0: Value error, a keyframe has the four numbers x1, y1, x2, y2 of a Bezier curve when its "
        "interpolation is bezier, and only then")
    for bezier in (["0", "0", "1"], ["0", "0", "1", "1.5"], ["-0.1", "0", "1", "1"]):
      self.assertEqual(self.refused([{"frame": 0, "value": "1", "interpolation": "bezier", "bezier": bezier}]),
        f"value.keyframes.0: Value error, a Bezier curve is four numbers x1, y1, x2, y2, each from 0 to 1, got {bezier}")

  def testAKeyframeIsWrittenWithItsExactValue(self):
    held = Holder(value=[key(0, "1/3", "bezier", ("0.25", "0", "0.5", "1"))])
    self.assertEqual(held.model_dump(mode="json"), {"value": [{"frame": 0, "value": "1/3", "interpolation": "bezier",
      "bezier": ["0.25", "0", "0.5", "1"]}]})


class EditTests(unittest.TestCase):
  def testAKeyframeIsSetInPlaceOfTheOneOnItsFrameOrAsOneMoreOrAsTheFirstOfWhatWasANumber(self):
    self.assertEqual(keyframes.withKeyframe(Fraction(7), key(12, 3, "easeIn")), [key(12, 3, "easeIn")])
    curve = [key(0, 1), key(10, 2)]
    self.assertEqual(keyframes.withKeyframe(curve, key(5, 9, "hold")), [key(0, 1), key(5, 9, "hold"), key(10, 2)])
    self.assertEqual(keyframes.withKeyframe(curve, key(10, 7)), [key(0, 1), key(10, 7)])
    self.assertEqual(keyframes.withKeyframe(curve, key(-3, 4)), [key(-3, 4), key(0, 1), key(10, 2)])

  def testAKeyframeIsRemovedByItsFrameAndTheLastOneStays(self):
    curve = [key(0, 1), key(10, 2)]
    self.assertEqual(keyframes.withoutKeyframe(curve, 0, "the scale of shot 4"), [key(10, 2)])
    for frame, kept, problem in ((3, curve, "the scale of shot 4 has no keyframe on frame 3; it has them on [0, 10]"),
        (3, Fraction(1), "the scale of shot 4 has no keyframe on frame 3; it has them on []"),
        (10, [key(10, 2)], "the scale of shot 4 has one keyframe; setKeyframe without a frame makes it a number "
        "that never changes")):
      with self.assertRaises(ProjectError) as raised:
        keyframes.withoutKeyframe(kept, frame, "the scale of shot 4")
      self.assertEqual(str(raised.exception), problem)

  def testShiftedKeyframesGiveTheSameValuesThatManyFramesAway(self):
    curve = [key(2, 0, "easeIn"), key(8, 5)]
    moved = keyframes.shifted(curve, -4)
    self.assertEqual(([keyframe.frame for keyframe in moved], [valueAt(moved, frame - 4) for frame in range(12)],
      keyframes.shifted(Fraction(5), -4)), ([-2, 4], [valueAt(curve, frame) for frame in range(12)], 5))

  def testAValueIsDescribedAsItsNumberOrItsKeyframes(self):
    self.assertEqual(keyframes.described(Fraction(3, 4)), "0.75")
    self.assertEqual(keyframes.described([key(0, 1, "hold"), key(4, "1/3", "bezier", ("0", "0", "1", "1"))]),
      [{"frame": 0, "value": "1", "interpolation": "hold"},
      {"frame": 4, "value": "1/3", "interpolation": "bezier", "bezier": ["0", "0", "1", "1"]}])


if __name__ == "__main__":
  unittest.main()
