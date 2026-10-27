"""facet's log: one file per day that every facet process appends to. Windows cannot rename a file another process
holds open, so rotating by rename fails as soon as two Claude sessions run facet; a new day only opens a new file."""
import datetime
import logging
import os
import re

retentionDays = 90
dailyName = re.compile(r"^facet-(\d{4}-\d{2}-\d{2})\.log$")


def pathFor(directory, day):
  return os.path.join(directory, f"facet-{day.isoformat()}.log")


class DailyFileHandler(logging.FileHandler):
  def __init__(self, directory):
    self.directory = directory
    self.day = datetime.date.today()
    super().__init__(pathFor(directory, self.day), encoding="utf-8", delay=True)
    self.removeExpired()

  def emit(self, record):
    day = datetime.date.fromtimestamp(record.created)
    if day != self.day:
      if self.stream is not None:
        self.stream.close()
        self.stream = None
      self.day = day
      self.baseFilename = pathFor(self.directory, day)
      self.removeExpired()
    super().emit(record)

  def removeExpired(self):
    oldestKept = self.day - datetime.timedelta(days=retentionDays)
    for name in os.listdir(self.directory):
      match = dailyName.match(name)
      if match and datetime.date.fromisoformat(match.group(1)) < oldestKept:
        os.remove(os.path.join(self.directory, name))


def configureLogging(logDirectory):
  os.makedirs(logDirectory, exist_ok=True)
  handler = DailyFileHandler(logDirectory)
  handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
  rootLogger = logging.getLogger()
  rootLogger.addHandler(handler)
  rootLogger.setLevel(logging.INFO)
  for noisyLogger in ("paramiko", "pypsrp", "spnego", "urllib3"):
    logging.getLogger(noisyLogger).setLevel(logging.WARNING)
