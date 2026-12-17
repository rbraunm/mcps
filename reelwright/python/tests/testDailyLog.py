import datetime
import logging
import os
import tempfile
import unittest

from videoEdit.dailyLog import DailyFileHandler


def record(message, day):
  created = datetime.datetime.combine(day, datetime.time(12, 0)).timestamp()
  return logging.makeLogRecord({"msg": message, "created": created, "levelname": "INFO", "levelno": logging.INFO})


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

  def opened(self, name="editor"):
    handler = DailyFileHandler(self.directory, name)
    handler.setFormatter(logging.Formatter("%(message)s"))
    self.handlers.append(handler)
    return handler

  def testEachDayHasItsOwnFileNamedForTheServer(self):
    handler = self.opened()
    handler.handle(record("first", datetime.date(2026, 10, 27)))
    handler.handle(record("second", datetime.date(2026, 10, 28)))
    self.assertEqual(contentOf(os.path.join(self.directory, "editor-2026-10-27.log")), "first\n")
    self.assertEqual(contentOf(os.path.join(self.directory, "editor-2026-10-28.log")), "second\n")

  def testTwoProcessesShareADayAndMoveOnWhileTheOtherHoldsIt(self):
    first, second = self.opened(), self.opened()
    first.handle(record("from first", datetime.date(2026, 10, 27)))
    second.handle(record("from second", datetime.date(2026, 10, 27)))
    first.handle(record("next day", datetime.date(2026, 10, 28)))
    self.assertEqual(contentOf(os.path.join(self.directory, "editor-2026-10-27.log")), "from first\nfrom second\n")
    self.assertEqual(contentOf(os.path.join(self.directory, "editor-2026-10-28.log")), "next day\n")

  def testOnlyThisServersFilesOlderThanNinetyDaysAreRemoved(self):
    today = datetime.date.today()
    expired, kept, others = (f"{name}-{(today - datetime.timedelta(days=age)).isoformat()}.log"
      for name, age in (("editor", 91), ("editor", 90), ("other", 91)))
    for fileName in (expired, kept, others, "notes.txt"):
      with open(os.path.join(self.directory, fileName), "w", encoding="utf-8") as existing:
        existing.write("x")
    self.opened()
    self.assertEqual(sorted(os.listdir(self.directory)), sorted([kept, others, "notes.txt"]))


if __name__ == "__main__":
  unittest.main()
