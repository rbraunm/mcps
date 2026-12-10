import unittest

from facetClient.jobOutput import boundedText


def bounded(data, limit, complete=True):
  return boundedText(lambda offset, length: data[offset:offset + length], len(data), limit, complete)


class BoundedTextTests(unittest.TestCase):
  def testStreamWithinLimitComesBackWhole(self):
    self.assertEqual(bounded(b"line one\nline two\n", 64), ("line one\nline two\n", False, True))

  def testStreamOverLimitKeepsStartAndEndAroundMarker(self):
    data = b"a" * 10 + b"b" * 80 + b"c" * 10
    self.assertEqual(bounded(data, 20), ("a" * 10 + "\n[facet: 80 bytes omitted]\n" + "c" * 10, True, True))

  def testCharacterSplitAtTheCutsIsDroppedNotFlagged(self):
    data = "x\u00e9".encode("utf-8") + b"-" * 50 + "\u00e9y".encode("utf-8")
    text, isTruncated, isValid = bounded(data, 4)
    self.assertEqual((text, isTruncated, isValid), ("x\n[facet: 54 bytes omitted]\ny", True, True))

  def testRunningStreamTruncatedMidCharacterAtItsEndIsNotFlagged(self):
    data = b"a" * 20 + "\u00e9".encode("utf-8")[:1]
    self.assertEqual(bounded(data, 8, complete=False), ("aaaa\n[facet: 14 bytes omitted]\naaa", True, True))

  def testInvalidBytesAreReplacedAndFlagged(self):
    self.assertEqual(bounded(b"ok \xff\xfe bad\n", 64), ("ok \ufffd\ufffd bad\n", False, False))

  def testRunningStreamEndingMidCharacterIsNotFlagged(self):
    self.assertEqual(bounded("caf\u00e9".encode("utf-8")[:-1], 64, complete=False), ("caf", False, True))

  def testFinishedStreamEndingMidCharacterIsFlagged(self):
    self.assertEqual(bounded("caf\u00e9".encode("utf-8")[:-1], 64, complete=True), ("caf\ufffd", False, False))


if __name__ == "__main__":
  unittest.main()
