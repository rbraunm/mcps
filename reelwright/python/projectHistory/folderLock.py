"""One lock for one project: held across threads by a lock of this process, and across processes by the first byte of
a file, which the operating system lets go of when the process that holds it ends."""
import contextlib
import msvcrt
import os
import threading
import time

pollSeconds = 0.01
threadLocks = {}
threadLocksGuard = threading.Lock()


class HistoryError(Exception):
  pass


@contextlib.contextmanager
def locked(lockPath, waitSeconds):
  with threadLocksGuard:
    threadLock = threadLocks.setdefault(os.path.normcase(os.path.abspath(lockPath)), threading.Lock())
  refusal = HistoryError(f"the project stayed locked by another call for {waitSeconds} seconds ({lockPath})")
  deadline = time.monotonic() + waitSeconds
  if not threadLock.acquire(timeout=waitSeconds):
    raise refusal
  try:
    with open(lockPath, "a+b") as lockFile:
      while True:
        try:
          lockFile.seek(0)
          msvcrt.locking(lockFile.fileno(), msvcrt.LK_NBLCK, 1)
          break
        except PermissionError:
          if time.monotonic() >= deadline:
            raise refusal from None
          time.sleep(pollSeconds)
      try:
        yield
      finally:
        lockFile.seek(0)
        msvcrt.locking(lockFile.fileno(), msvcrt.LK_UNLCK, 1)
  finally:
    threadLock.release()
