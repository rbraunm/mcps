import unittest
from fractions import Fraction

import hashlib

from videoEdit.exactTime import TimeError, formatMilliseconds, formatTime, parseTime, timeInName


class ParseTimeTests(unittest.TestCase):
  def testADecimalIsReadExactly(self):
    self.assertEqual(parseTime("12.5"), Fraction(25, 2))
    self.assertEqual(parseTime("0.1"), Fraction(1, 10))

  def testAFractionIsReadExactly(self):
    self.assertEqual(parseTime("1001/30000"), Fraction(1001, 30000))

  def testAWholeNumberOfSecondsIsRead(self):
    self.assertEqual(parseTime("169"), Fraction(169))

  def testANumberThatIsNotTextIsRefused(self):
    for value in (12.5, 12, None):
      with self.assertRaises(TimeError) as raised:
        parseTime(value)
      self.assertEqual(str(raised.exception), "a time is text holding seconds as a decimal or a fraction, such as "
        f"\"12.5\" or \"1001/30000\", got {value!r}")

  def testOtherTextIsRefused(self):
    for text in ("", "1:30", "1e3", "1/0", "1.5/2", " 2", "2s", ".5", "5."):
      with self.assertRaises(TimeError, msg=text):
        parseTime(text)

  def testATrailingLineEndOrDigitsThatAreNotASCIIAreRefused(self):
    for text in ("12.5\n", "12\n", "1/2\n", "\u0661\u0662", "\uff11/\uff12", "1.\u0665"):
      with self.assertRaises(TimeError) as raised:
        parseTime(text)
      self.assertEqual(str(raised.exception), "a time is text holding seconds as a decimal or a fraction, such as "
        f"\"12.5\" or \"1001/30000\", got {text!r}")


class FormatTimeTests(unittest.TestCase):
  def testATimeWithAnExactDecimalIsWrittenAsOne(self):
    self.assertEqual(formatTime(Fraction(25, 2)), "12.5")
    self.assertEqual(formatTime(Fraction(1, 8)), "0.125")
    self.assertEqual(formatTime(Fraction(3003, 1000)), "3.003")
    self.assertEqual(formatTime(Fraction(1, 80)), "0.0125")

  def testAWholeNumberHasNoDecimalPoint(self):
    self.assertEqual(formatTime(Fraction(169)), "169")
    self.assertEqual(formatTime(Fraction(0)), "0")

  def testATimeWithoutAnExactDecimalIsWrittenAsAFraction(self):
    self.assertEqual(formatTime(Fraction(1001, 30000)), "1001/30000")
    self.assertEqual(formatTime(Fraction(89, 24)), "89/24")

  def testANegativeTimeKeepsItsSign(self):
    self.assertEqual(formatTime(Fraction(-1, 4)), "-0.25")
    self.assertEqual(formatTime(Fraction(-1, 3)), "-1/3")

  def testWhatIsWrittenReadsBackAsTheSameTime(self):
    for time in (Fraction(1, 3), Fraction(7, 40), Fraction(123456789, 1000), Fraction(30000, 1001), Fraction(-5, 16)):
      self.assertEqual(parseTime(formatTime(time)), time)


class FormatMillisecondsTests(unittest.TestCase):
  def testATimeInAFilesNameIsItsTextAndOfATimeOfVeryManyDigitsTheStartOfItsHash(self):
    self.assertEqual([timeInName(Fraction(text)) for text in ("12.5", "1001/30000", "-3")], ["12.5", "1001over30000", "-3"])
    long = "0." + "0" * 400 + "1"
    self.assertEqual((timeInName(Fraction("0." + "0" * 37 + "1")), timeInName(Fraction(long))),
      ("0." + "0" * 37 + "1", "hash" + hashlib.sha256(long.encode("ascii")).hexdigest()[:16]))

  def testATimeIsCutToTheMillisecond(self):
    self.assertEqual(formatMilliseconds(Fraction(13, 15)), "0.866")
    self.assertEqual(formatMilliseconds(Fraction(61)), "61.000")
    self.assertEqual(formatMilliseconds(Fraction(1, 30)), "0.033")


if __name__ == "__main__":
  unittest.main()
