import logging
import threading
import time

from projectHistory.folderLock import HistoryError

quietSeconds, latestSeconds, mostRecords, idleSeconds = 2, 20, 500, 60
log = logging.getLogger("projectHistory")


class Worker:
  """Gathers a project's journal into git once no edit has come for a moment, and at the latest after a stated time or
  number of edits; tidies once none has come for longer. What goes wrong is told, and tried again after the next
  edit."""

  def __init__(self, history):
    self.history, self.change, self.thread, self.stopped = history, threading.Condition(), None, False
    self.newest = self.oldest = None
    self.waiting, self.untidy = 0, False

  def edited(self):
    with self.change:
      self.newest = time.monotonic()
      if not self.waiting:
        self.oldest = self.newest
      self.waiting += 1
      if self.thread is None:
        self.thread = threading.Thread(target=self.run, name="projectHistory", daemon=True)
        self.thread.start()
      elif self.waiting in (1, mostRecords):
        self.change.notify()

  def stop(self):
    with self.change:
      self.stopped = True
      self.change.notify()
    if self.thread is not None:
      self.thread.join()

  def due(self):
    if self.waiting >= mostRecords:
      return self.newest
    if self.waiting:
      return min(self.newest + quietSeconds, self.oldest + latestSeconds)
    return self.newest + idleSeconds if self.untidy else None

  def run(self):
    while True:
      with self.change:
        while not self.stopped and ((due := self.due()) is None or due > time.monotonic()):
          self.change.wait(None if due is None else due - time.monotonic())
        if self.stopped:
          return
        gathers, self.waiting = self.waiting > 0, 0
        self.untidy = gathers
      try:
        self.history.gather(gives=True) if gathers else self.history.tidy()
      except (HistoryError, OSError) as error:
        log.error("the history of a project could not be %s: %s", "gathered" if gathers else "tidied", error)
        self.history.notes.append(f"the last edits are safe in the history's journal and not in git yet: {error}")
