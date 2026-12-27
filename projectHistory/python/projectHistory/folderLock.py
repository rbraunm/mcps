"""A lock that one holder has at a time: a thread of this process, or a process. Its file is kept open, and the
operating system lets go of it when the process ends."""
import contextlib
import msvcrt
import os
import threading
import time

pollSeconds = 0.0005


class HistoryError(Exception):
  pass


class FolderLock:
  def __init__(self, path):
    self.path, self.thread, self.file = path, threading.Lock(), None

  @contextlib.contextmanager
  def held(self, waitSeconds):
    refusal = HistoryError(f"the project stayed locked by another call for {waitSeconds} seconds ({self.path})")
    deadline = time.monotonic() + waitSeconds
    if not self.thread.acquire(timeout=waitSeconds):
      raise refusal
    try:
      if self.file is None:
        self.file = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_BINARY)
      while True:
        try:
          os.lseek(self.file, 0, os.SEEK_SET)
          msvcrt.locking(self.file, msvcrt.LK_NBLCK, 1)
          break
        except PermissionError:
          if time.monotonic() >= deadline:
            raise refusal from None
          time.sleep(pollSeconds)
      try:
        yield
      finally:
        os.lseek(self.file, 0, os.SEEK_SET)
        msvcrt.locking(self.file, msvcrt.LK_UNLCK, 1)
    finally:
      self.thread.release()

  def close(self):
    with self.thread:
      if self.file is not None:
        os.close(self.file)
        self.file = None
