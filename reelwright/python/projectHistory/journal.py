"""The edits that count and are not in git yet, one line each: a check of the line, then what the edit made of every
file it touched. New lines go to one file; the worker sets that file aside whole and a new one begins."""
import ctypes
import dataclasses
import json
import msvcrt
import os
import zlib
from ctypes import wintypes

from projectHistory.folderLock import HistoryError
from projectHistory.gitStore import whileHeldOpen

nowhere = 0, 0
appendAlone, shareAll, openAlways, plainFile = 0x100084, 7, 4, 0x80
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
  wintypes.DWORD, wintypes.HANDLE]
kernel.CreateFileW.restype = wintypes.HANDLE


def openToAppend(path):
  """A file kept open between edits that a worker of any process can still rename and remove, which Python's own open
  does not allow."""
  handle = kernel.CreateFileW(path, appendAlone, shareAll, None, openAlways, plainFile, None)
  if handle == wintypes.HANDLE(-1).value:
    raise ctypes.WinError(ctypes.get_last_error())
  return msvcrt.open_osfhandle(handle, os.O_APPEND | os.O_BINARY)


@dataclasses.dataclass(frozen=True)
class Record:
  edit: int
  time: int
  reason: str
  files: dict

  def line(self):
    texts = {name: None if content is None else content.decode("utf-8", "surrogateescape")
      for name, content in self.files.items()}
    text = json.dumps([self.edit, self.time, self.reason, texts]).encode()
    return b"%08x %s\n" % (zlib.crc32(text), text)


def recordOf(line):
  """The record of a line, or None when the line was never written whole."""
  if not line.endswith(b"\n") or line[:8] != b"%08x" % zlib.crc32(line[9:-1]):
    return None
  edit, time, reason, texts = json.loads(line[9:-1])
  return Record(edit, time, reason, {name: None if text is None else text.encode("utf-8", "surrogateescape")
    for name, text in texts.items()})


def standingOf(found):
  return found.st_ino, found.st_size


class Journal:
  def __init__(self, folder):
    self.path, self.batchPath = os.path.join(folder, "journal"), os.path.join(folder, "journal.batch")
    self.file = self.fileID = None

  def append(self, record, standing):
    """Adds a record to the journal, which stands as given, and says how it stands then."""
    line = record.line()
    if self.file is None or self.fileID != standing[0]:
      self.close()
      self.file = openToAppend(self.path)
      self.fileID = os.fstat(self.file).st_ino
    if os.write(self.file, line) != len(line):
      raise HistoryError(f"the disk took only a part of an edit's record in {self.path}")
    return self.fileID, standing[1] + len(line)

  def close(self):
    if self.file is not None:
      os.close(self.file)
      self.file = None

  def standing(self, path):
    """What tells whether anyone wrote since: which file it is, whatever its name, and its length."""
    try:
      return standingOf(os.stat(path))
    except FileNotFoundError:
      return nowhere

  def records(self, path, start=0):
    """The records from a place on, and where the last line begins if a stop cut it off."""
    try:
      with open(path, "rb") as file:
        file.seek(start)
        lines = file.read().splitlines(keepends=True)
    except FileNotFoundError:
      return [], None
    records = [recordOf(line) for line in lines]
    if None in records[:-1]:
      raise HistoryError(f"line {records.index(None) + 1} of {path} is damaged: the edits after it cannot be trusted")
    if records and records[-1] is None:
      return records[:-1], start + sum(len(line) for line in lines[:-1])
    return records, None

  def dropFrom(self, place):
    """Takes off a last line that was never written whole: its edit never happened."""
    with open(self.path, "r+b") as file:
      file.truncate(place)

  def takeBatch(self):
    """Sets the lines so far aside for the worker; whoever calls holds the project."""
    self.close()
    whileHeldOpen(lambda: os.rename(self.path, self.batchPath), self.path)

  def dropBatch(self):
    whileHeldOpen(lambda: os.remove(self.batchPath), self.batchPath)
