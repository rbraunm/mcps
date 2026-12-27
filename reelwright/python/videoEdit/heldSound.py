"""Sounds held to be worked on piece by piece: a short one in memory, a longer one in a file of this machine's temporary folder
that goes away with it. So a cut of hours takes no more memory than one of minutes, but room on the disk: about 1.4 GB an hour
for every sound held whole. Samples are [sample, side] in single precision, two sides, counted from 0."""
import collections
import hashlib
import json
import math
import os
import tempfile
import threading

import numpy

channels = 2
sampleBytes = 4 * channels
# Work goes in pieces of this many samples, always counted from a sound's first one: 11 seconds at 48000 a second.
pieceSize = 1 << 19
longestInMemory = 1 << 21


class Store:
  def __init__(self, count):
    self.array = numpy.zeros((count, channels), dtype=numpy.float32) if count <= longestInMemory else None
    self.file = None if self.array is not None else tempfile.TemporaryFile(prefix="reelwrightSound", buffering=0)
    self.guard = threading.Lock()

  def read(self, first, end):
    if self.array is not None:
      return self.array[first:end]
    found = numpy.empty((end - first, channels), dtype=numpy.float32)
    view, had = memoryview(found).cast("B"), 0
    with self.guard:
      self.file.seek(first * sampleBytes)
      while had < len(view):
        got = self.file.readinto(view[had:])
        if not got:
          # What was never written is silence.
          view[had:] = bytes(len(view) - had)
          break
        had += got
    return found

  def write(self, first, samples):
    if self.array is not None:
      self.array[first:first + len(samples)] = samples
      return
    view, done = memoryview(numpy.ascontiguousarray(samples, dtype=numpy.float32)).cast("B"), 0
    with self.guard:
      self.file.seek(first * sampleBytes)
      while done < len(view):
        done += self.file.write(view[done:])


class HeldSound:
  """A sound of a number of samples, silent until written, or a part of another."""

  def __init__(self, count, store=None, origin=0):
    self.count, self.origin, self.store = count, origin, Store(count) if store is None else store

  def __len__(self):
    return self.count

  @property
  def nbytes(self):
    return self.count * sampleBytes

  @property
  def isOnDisk(self):
    return self.store.file is not None

  def part(self, first, end):
    if not 0 <= first <= end <= self.count:
      raise ValueError(f"a sound of {self.count} samples has none from {first} to {end}")
    return HeldSound(end - first, self.store, self.origin + first)

  def read(self, first=0, end=None):
    """Samples first to end - 1, silence where they lie before the sound's first or after its last."""
    end = self.count if end is None else end
    low, high = min(max(first, 0), self.count), max(min(end, self.count), 0)
    if low == first and high == end:
      return self.store.read(self.origin + first, self.origin + end)
    found = numpy.zeros((end - first, channels), dtype=numpy.float32)
    if low < high:
      found[low - first:high - first] = self.store.read(self.origin + low, self.origin + high)
    return found

  def write(self, first, samples):
    self.store.write(self.origin + first, samples)

  def bounds(self):
    return boundsOf(self.count)

  def pieces(self):
    return (self.read(first, end) for first, end in self.bounds())

  def writeTo(self, path):
    with open(path, "wb") as raw:
      for piece in self.pieces():
        raw.write(memoryview(numpy.ascontiguousarray(piece)).cast("B"))


def boundsOf(count, origin=0):
  """(first sample, sample after the last) of each piece of a sound that begins on the sample origin."""
  return [(origin + first, origin + min(count, first + pieceSize)) for first in range(0, count, pieceSize)]


def peaksIn(sound, columns):
  """The greatest of a sound's samples under each of a number of columns that part it evenly, 0 where a column holds none."""
  count, peaks = len(sound), numpy.zeros(columns)
  for first, end in sound.bounds():
    loudest, low, high = numpy.abs(sound.read(first, end)).max(axis=1), first * columns // count, (end - 1) * columns // count
    under = numpy.arange(low, high + 1)
    starts = numpy.maximum(-(-under * count // columns), first)
    held = starts < numpy.append(starts[1:], end)
    peaks[under[held]] = numpy.maximum(peaks[under[held]], numpy.maximum.reduceat(loudest, starts[held] - first))
  return peaks


def rawPieces(file):
  """The pieces of an open file of samples as ffmpeg writes them (f32le, two channels)."""
  while found := file.read(pieceSize * sampleBytes):
    yield numpy.frombuffer(found, dtype=numpy.float32).reshape(-1, channels)


def ofPieces(count, pieces):
  """A sound put together from its pieces in order."""
  sound, at = HeldSound(count), 0
  for piece in pieces:
    sound.write(at, piece)
    at += len(piece)
  if at != count:
    raise ValueError(f"a sound of {count} samples was put together from {at}")
  return sound


def ofSamples(samples):
  return ofPieces(len(samples), [samples])


class WorkedSounds:
  """What was made of sounds, kept by what decided it, the longest unused going first once those in memory or those on the disk are
  too many."""

  def __init__(self, mostInMemory, mostOnDisk):
    self.most, self.held, self.guard = {False: mostInMemory, True: mostOnDisk}, collections.OrderedDict(), threading.Lock()

  def of(self, described, make):
    key = hashlib.sha256(json.dumps(described, sort_keys=True).encode("utf-8")).digest()
    with self.guard:
      if key in self.held:
        self.held.move_to_end(key)
        return self.held[key]
    found = make()
    with self.guard:
      self.held[key] = found
      for isOnDisk, most in self.most.items():
        alike = [(key, held[0].nbytes) for key, held in self.held.items() if held[0].isOnDisk == isOnDisk]
        total = sum(size for _, size in alike)
        for old, size in alike[:-1]:
          if total <= most:
            break
          del self.held[old]
          total -= size
    return found


worked = WorkedSounds(1 << 30, 1 << 34)


def decibels(level):
  """A level of amplitude in decibels, None for none at all."""
  return None if level <= 0 else round(20 * math.log10(level), 2)
