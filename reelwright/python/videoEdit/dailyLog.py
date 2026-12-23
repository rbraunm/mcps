"""The server's log: one file per day that every server process appends to. Windows cannot rename a file another
process holds open, so rotating by rename fails as soon as two Claude sessions run the server; a new day only opens
a new file."""
import contextlib
import datetime
import logging
import os
import re

retentionDays = 90
dailyName = re.compile(r"\A(.+)-([0-9]{4}-[0-9]{2}-[0-9]{2})\.log\Z")


class DailyFileHandler(logging.FileHandler):
  def __init__(self, directory, name):
    self.directory = directory
    self.logName = name
    self.day = datetime.date.today()
    super().__init__(self.pathFor(self.day), encoding="utf-8", delay=True)
    self.removeExpired()

  def pathFor(self, day):
    return os.path.join(self.directory, f"{self.logName}-{day.isoformat()}.log")

  def emit(self, record):
    day = datetime.date.fromtimestamp(record.created)
    if day != self.day:
      if self.stream is not None:
        self.stream.close()
        self.stream = None
      self.day = day
      self.baseFilename = self.pathFor(day)
      self.removeExpired()
    super().emit(record)

  def removeExpired(self):
    oldestKept = self.day - datetime.timedelta(days=retentionDays)
    for fileName in os.listdir(self.directory):
      match = dailyName.match(fileName)
      if match and match.group(1) == self.logName and datetime.date.fromisoformat(match.group(2)) < oldestKept:
        # Another server of this machine may be removing the same file, or still hold it open: it goes then, or
        # on the next day's first record. A log's housekeeping never stands in for the outcome of the call logged.
        with contextlib.suppress(FileNotFoundError, PermissionError):
          os.remove(os.path.join(self.directory, fileName))


def configureLogging(logDirectory, name):
  os.makedirs(logDirectory, exist_ok=True)
  handler = DailyFileHandler(logDirectory, name)
  handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
  rootLogger = logging.getLogger()
  rootLogger.addHandler(handler)
  rootLogger.setLevel(logging.INFO)
  logging.getLogger("numba").setLevel(logging.WARNING)
