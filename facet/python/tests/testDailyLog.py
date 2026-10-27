import datetime
import logging
import os
import tempfile
import unittest

from facetClient.dailyLog import DailyFileHandler


def record(message, day):
  created = datetime.datetime.combine(day, datetime.time(12, 0)).timestamp()
  return logging.makeLogRecord({"msg": message, "created": created, "levelname": "INFO", "levelno": logging.INFO})


def handlerIn(directory):
  handler = DailyFileHandler(directory)
  handler.setFormatter(logging.Formatter("%(message)s"))
  return handler


def contentOf(path):
  with open(path, encoding="utf-8") as logFile:
    return logFile.read()


class DailyLogTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory()
    self.directory = self.folder.name
    self.handlers = []

  def tearDown(self):
    for handler in self.handlers:
      handler.close()
    self.folder.cleanup()

  def opened(self):
    handler = handlerIn(self.directory)
    self.handlers.append(handler)
    return handler

  def testEachDayHasItsOwnFile(self):
    handler = self.opened()
    handler.handle(record("first", datetime.date(2026, 10, 27)))
    handler.handle(record("second", datetime.date(2026, 10, 28)))
    self.assertEqual(contentOf(os.path.join(self.directory, "facet-2026-10-27.log")), "first\n")
    self.assertEqual(contentOf(os.path.join(self.directory, "facet-2026-10-28.log")), "second\n")

  def testTwoProcessesShareADayAndMoveOnWhileTheOtherHoldsIt(self):
    first, second = self.opened(), self.opened()
    first.handle(record("from first", datetime.date(2026, 10, 27)))
    second.handle(record("from second", datetime.date(2026, 10, 27)))
    first.handle(record("next day", datetime.date(2026, 10, 28)))
    self.assertEqual(contentOf(os.path.join(self.directory, "facet-2026-10-27.log")), "from first\nfrom second\n")
    self.assertEqual(contentOf(os.path.join(self.directory, "facet-2026-10-28.log")), "next day\n")

  def testFilesOlderThanNinetyDaysAreRemovedOnANewDay(self):
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    expired, kept = (f"facet-{(tomorrow - datetime.timedelta(days=age)).isoformat()}.log" for age in (91, 90))
    for name in (expired, kept, "notes.txt"):
      open(os.path.join(self.directory, name), "w").close()
    handler = self.opened()
    self.assertIn(expired, os.listdir(self.directory))
    handler.handle(record("tomorrow", tomorrow))
    self.assertEqual(sorted(os.listdir(self.directory)), sorted([kept, f"facet-{tomorrow.isoformat()}.log", "notes.txt"]))


if __name__ == "__main__":
  unittest.main()
