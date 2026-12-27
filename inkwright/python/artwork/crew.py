"""Processes that paint the pictures of a shot at the same time. Working a figure out is Python's own work, of which one process
does one thing at a time; the frames of a shot do not hang on one another. They stay ready for the next shot and leave when
nothing has been asked of them for a while, or when the process that called them is gone."""
import concurrent.futures
import copy
import dataclasses
import hashlib
import os
import pickle
import queue
import struct
import subprocess
import sys
import threading

import numpy

from artwork import raster
from artwork.curves import DrawingError
from artwork.exposure import FrameState
from artwork.layering import pictureOf as layerPicture
from artwork.painting import asBytes
from artwork.pictures import framePicture, onPaper
from landscapes import paintRaster
from landscapes.painter import painterOf, painters

most, threadsEach = max(2, min(12, (os.cpu_count() or 2) // 2)), 2
patience = 300
header = struct.Struct("<Q")
hidden = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 0


class Shots:
  """The shots of a sealed library, with the painters of the landscapes they lie in: what a landscape comes to takes long to work
  out, and is worked out once for all processes."""

  def __init__(self, library, places):
    self.library, self.painters = library, [painterOf(library, place) for place in places]

  def __setstate__(self, held):
    self.__dict__.update(held)
    painters[:] = self.painters

  def picture(self, job):
    return pictureOf(self.library, job)


@dataclasses.dataclass(frozen=True)
class Job:
  """A frame of a shot in a window: all of it, on paper or clear, or one of the layers it is handed over in."""
  shot: str
  frame: int
  window: object
  clear: bool = False
  layer: object = None


def send(stream, value):
  content = pickle.dumps(value, pickle.HIGHEST_PROTOCOL)
  stream.write(header.pack(len(content)))
  stream.write(content)
  stream.flush()


def receive(stream):
  head = stream.read(header.size)
  return pickle.loads(stream.read(header.unpack(head)[0])) if len(head) == header.size else None


class Hand:
  """One of the processes, and what it holds."""

  def __init__(self):
    self.process = subprocess.Popen([sys.executable, "-m", "artwork.crew"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
      creationflags=hidden, env={**os.environ, "PYTHONPATH": os.pathsep.join(path for path in sys.path if path)})
    self.holds = None

  def greeted(self):
    if receive(self.process.stdout) is None:
      raise RuntimeError(f"a painting process could not begin and ended with {self.process.wait()}")
    return self

  def paint(self, key, content, job):
    if self.holds != key:
      send(self.process.stdin, content)
      self.holds = key
    send(self.process.stdin, job)
    answer = receive(self.process.stdout)
    if answer is None:
      raise RuntimeError(f"a painting process ended with {self.process.wait()}")
    if isinstance(answer, str):
      raise DrawingError(answer)
    return whole(*answer) if len(answer) > 1 else answer[0]

  def leave(self):
    self.process.stdin.close()
    self.process.wait()
    self.process.stdout.close()


def cut(picture):
  """The rows and columns of a picture that hold something, and where they lie in it; all of one that is not clear."""
  if picture.shape[2] == 3:
    return picture.shape, 0, 0, picture
  rows, columns = (numpy.flatnonzero(picture[..., 3].any(axis)) for axis in (1, 0))
  if not len(rows):
    return picture.shape, 0, 0, None
  return picture.shape, int(rows[0]), int(columns[0]), picture[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1].copy()


def whole(shape, top, left, held):
  picture = numpy.zeros(shape, numpy.uint8)
  if held is not None:
    picture[top:top + held.shape[0], left:left + held.shape[1]] = held
  return picture


class Crew:
  def __init__(self):
    self.free, self.lock, self.leaving, self.called = queue.LifoQueue(), threading.Lock(), None, False
    self.busy = 0
    self.pool = concurrent.futures.ThreadPoolExecutor(most, "painting")

  def gather(self):
    """Begins to call the processes together, which takes some seconds, while a project is still being read."""
    with self.lock:
      if self.called:
        return
      self.called = True
    for _ in range(most):
      self.pool.submit(self.call)

  def call(self):
    try:
      hand = Hand().greeted()
    except (OSError, RuntimeError) as error:
      hand = error
    self.free.put(hand)

  def painted(self, library, jobs):
    """The pictures of the jobs in their order, in eight bits a channel."""
    jobs = list(jobs)
    if library.view is not None:
      library = copy.copy(library).sealed(sorted({f"shots.{job.shot}" for job in jobs}), [])
    places = {library.shot(job.shot).landscape.of for job in jobs if library.shot(job.shot).landscape}
    return self.done(Shots(library, sorted(places)), jobs)

  def done(self, holder, jobs):
    """What the picture method of the holder, which every process gets, makes of each job, in their order, each as soon as it and those before it are done."""
    content = pickle.dumps(holder, pickle.HIGHEST_PROTOCOL)
    key, waiting = hashlib.sha256(content).digest(), []

    def work(job):
      hand = self.free.get()
      if isinstance(hand, Exception):
        self.free.put(hand)
        raise RuntimeError("a process to paint with is missing") from hand
      try:
        picture = hand.paint(key, content, job)
      except DrawingError:
        self.free.put(hand)
        raise
      except BaseException:
        hand.process.kill()
        self.call()
        raise
      self.free.put(hand)
      return picture
    self.stay(1)
    self.gather()
    try:
      for job in jobs:
        waiting.append(self.pool.submit(work, job))
        # What is done and not yet taken is held in memory, so no more is begun than will soon be asked for.
        if len(waiting) >= 2 * most:
          yield waiting.pop(0).result()
      while waiting:
        yield waiting.pop(0).result()
    finally:
      for future in waiting:
        future.cancel()
      self.stay(-1)

  def stay(self, more):
    """One more shot is being painted, or one less; after the last they leave when nothing comes for a while."""
    with self.lock:
      self.busy += more
      if self.leaving is not None:
        self.leaving.cancel()
        self.leaving = None
      if not self.busy:
        self.leaving = threading.Timer(patience, self.dismiss)
        self.leaving.daemon = True
        self.leaving.start()

  def dismiss(self):
    with self.lock:
      if self.busy or not self.called:
        return
      self.called = False
      hands = [self.free.get() for _ in range(most)]
    for hand in hands:
      if isinstance(hand, Hand):
        hand.leave()


crew = Crew()


def pictureOf(library, job):
  shot = library.shot(job.shot)
  state = FrameState(library, shot, job.frame)
  if job.layer is not None:
    return asBytes(layerPicture(library, shot, state, job.layer, job.window))
  picture = framePicture(library, shot, state, job.window, None if job.clear else shot.ground)
  return asBytes(picture) if job.clear else (onPaper(picture) * 255 + 0.5).clip(0, 255).astype(numpy.uint8)


def attend(asked, answers):
  """What each of the processes does until its caller is gone: take a holder, pickled, or a job for the one it holds."""
  send(answers, "here")
  raster.threads, paintRaster.pool = threadsEach, concurrent.futures.ThreadPoolExecutor(threadsEach)
  holder = None
  while (given := receive(asked)) is not None:
    if isinstance(given, bytes):
      holder = pickle.loads(given)
      continue
    try:
      made = holder.picture(given)
      send(answers, cut(made) if isinstance(made, numpy.ndarray) else (made,))
    except DrawingError as error:
      send(answers, str(error))


if __name__ == "__main__":
  # Under this name the module is a second copy of itself; what is sent is of the first.
  from artwork import crew as own
  own.attend(sys.stdin.buffer, sys.stdout.buffer)
