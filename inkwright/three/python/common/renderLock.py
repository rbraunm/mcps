"""One render at a time on this machine: a lock file every render holds, for as short as one frame."""
import contextlib
import msvcrt
import os
import random
import time

from common.workFolders import workRoot

heldVariable = "inkwrightThreeRenderHeld"


@contextlib.contextmanager
def rendering():
  if os.environ.get(heldVariable) == "1":
    yield
    return
  with open(workRoot() / "render.lock", "a+b") as lockFile:
    announced = False
    while True:
      try:
        lockFile.seek(0)
        msvcrt.locking(lockFile.fileno(), msvcrt.LK_NBLCK, 1)
        break
      except OSError:
        if not announced:
          print("waiting for another render to finish", flush=True)
          announced = True
        time.sleep(random.uniform(0.03, 0.12))
    os.environ[heldVariable] = "1"
    try:
      yield
    finally:
      del os.environ[heldVariable]
      lockFile.seek(0)
      msvcrt.locking(lockFile.fileno(), msvcrt.LK_UNLCK, 1)
  # The pause is longer than the waiters' polling, so a long run lets others in between its frames.
  time.sleep(0.2)
