"""A video project is a folder that holds a marker file; its files are JSON that git tracks, read and written whole
and checked on every read. Every change to one is a read, a change and a write under that file's lock, which holds
across threads and across server processes, and a write is a new file moved over the old one, so a reader sees the
old content or the new and never part of either.

What is made from those files (pictures, renders, the render cache) is made under a name of its own that becomes
the real one when the result is proven. A process stopped halfway leaves such a file behind; the lock every maker
of derived files shares tells when nobody is making any, and then what is left half made is removed."""
import contextlib
import ctypes
import json
import msvcrt
import os
import re
import tempfile
import threading
import time
import uuid
from ctypes import wintypes

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from videoEdit.strictModel import StrictModel

markerFileName = "reelwright.json"
# The shape of every file of a project. Whoever changes what a project file holds raises it: a project of any
# other format is refused, never read in an older shape or brought up to this one.
projectFormat = 9
# The spaces what light does to a picture is worked out in: on amounts of light, or on the levels as they are shown.
lights = ("linear", "display")
reviewFolderName = "review"
rendersFolderName = "renders"
cacheFolderName = "cache"
locksFolderName = "locks"
derivedLockName = "derived.lock"
partialMark = ".partial."
failImmediately, exclusiveLock = 1, 2
plainName = re.compile(r"\A[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9_-])?\Z")
plainNameRule = ("letters, digits, dots, hyphens and underscores, at most 100 of them, starting with a letter or "
  "digit, not ending with a dot, and not a device name of Windows such as NUL")
# A name is the name of a file, with an ending, and of its lock: Windows takes 255 characters for a file's name.
longestName = 100
# Windows opens the device, not a file, for these names, with or without an extension.
deviceNames = frozenset(["CON", "PRN", "AUX", "NUL", *(f"{port}{number}" for port in ("COM", "LPT")
  for number in range(1, 10))])
lockWaitSeconds = 60
heldOpenSeconds = 10
pollSeconds = 0.02
threadLocks = {}
threadLocksGuard = threading.Lock()


class ProjectError(Exception):
  pass


class FormatStated(BaseModel):
  """The one field of a marker that every format has."""
  model_config = ConfigDict(extra="ignore", strict=True)
  format: int


class ProjectMarker(StrictModel):
  """What the marker file holds: the format of the project's files, and the space blur, glow and resampling work in
  wherever no track and no shot states another."""
  format: int
  light: str

  @field_validator("light")
  @classmethod
  def isASpace(cls, light):
    if light not in lights:
      raise ValueError(f"a project's light is one of {list(lights)}, got {light!r}")
    return light


class Overlapped(ctypes.Structure):
  _fields_ = [("internal", ctypes.c_void_p), ("internalHigh", ctypes.c_void_p), ("offset", wintypes.DWORD),
    ("offsetHigh", wintypes.DWORD), ("event", wintypes.HANDLE)]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.LockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
  ctypes.POINTER(Overlapped)]
kernel.UnlockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
  ctypes.POINTER(Overlapped)]
lockViolation = 33


def problemsOf(validationError):
  """A pydantic validation error as one line naming each field and what is wrong with it."""
  return "; ".join(f"{'.'.join(str(part) for part in problem['loc']) or 'value'}: {problem['msg']}"
    for problem in validationError.errors())


def isPlainName(name):
  """Whether a name can be a file's and a folder's name on Windows without meaning another one: Windows drops a
  trailing dot, so take1. and take1 would be one folder."""
  return bool(plainName.match(name)) and len(name) <= longestName and name.split(".")[0].upper() not in deviceNames


def requirePlainName(name, what):
  if not isPlainName(name):
    raise ProjectError(f"{what} is {plainNameRule}, got {name!r}")


def whileHeldOpen(action, path):
  """Runs an action on a file again for as long as Windows refuses it, up to heldOpenSeconds. Windows refuses to
  replace a file another program has open, and to open one that is being replaced at that moment; both pass."""
  deadline = time.monotonic() + heldOpenSeconds
  while True:
    try:
      return action()
    except PermissionError as error:
      if time.monotonic() >= deadline:
        raise ProjectError(f"{path} stayed out of reach for {heldOpenSeconds} seconds, as a file is that another "
          f"program holds open: {error}") from error
      time.sleep(pollSeconds)


@contextlib.contextmanager
def lockedFile(lockPath, what, waitSeconds=lockWaitSeconds):
  """Holds a lock for one read-change-write. The first byte of the lock file is locked through the operating system,
  which keeps other processes out and lets go when the process that holds it ends; a lock of this process keeps its
  other threads out without polling. A lock that stays taken for waitSeconds is a failure, not a wait without end."""
  os.makedirs(os.path.dirname(lockPath), exist_ok=True)
  with threadLocksGuard:
    threadLock = threadLocks.setdefault(os.path.normcase(os.path.abspath(lockPath)), threading.Lock())
  deadline = time.monotonic() + waitSeconds
  refusal = ProjectError(f"{what} stayed locked by another reelwright call for {waitSeconds} seconds")
  if not threadLock.acquire(timeout=waitSeconds):
    raise refusal
  try:
    with open(lockPath, "a+b") as lockFile:
      while True:
        lockFile.seek(0)
        try:
          msvcrt.locking(lockFile.fileno(), msvcrt.LK_NBLCK, 1)
          break
        except PermissionError:
          if time.monotonic() >= deadline:
            raise refusal
          time.sleep(pollSeconds)
      try:
        yield
      finally:
        lockFile.seek(0)
        msvcrt.locking(lockFile.fileno(), msvcrt.LK_UNLCK, 1)
  finally:
    threadLock.release()


def projectLock(projectFolder, path):
  """The lock of one file of a project. Lock files live in a folder of their own that keeps itself out of git."""
  relative = os.path.relpath(path, projectFolder)
  return lockedFile(os.path.join(derivedFolder(projectFolder, locksFolderName), f"{relative}.lock"), path)


def readText(path):
  def read():
    with open(path, encoding="utf-8") as projectFile:
      return projectFile.read()
  return whileHeldOpen(read, path)


def writeText(path, text):
  """Writes a file whole, as a new file of a name no other write has, moved over the old one. The caller holds the
  file's lock, so a partial file of this file that is already there was left by a write that was stopped halfway,
  and is removed. No partial file is left behind by a write that ends, well or not."""
  folder, fileName = os.path.split(path)
  os.makedirs(folder, exist_ok=True)
  for other in os.listdir(folder):
    if other.startswith(f"{fileName}.") and other.endswith(".partial"):
      with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(folder, other))
  handle, partial = tempfile.mkstemp(dir=folder, prefix=f"{fileName}.", suffix=".partial")
  try:
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as projectFile:
      projectFile.write(text)
      projectFile.flush()
      os.fsync(projectFile.fileno())
    whileHeldOpen(lambda: os.replace(partial, path), path)
  finally:
    with contextlib.suppress(FileNotFoundError):
      os.remove(partial)


def readModel(path, model):
  try:
    return model.model_validate_json(readText(path))
  except FileNotFoundError as error:
    raise ProjectError(f"{path} does not exist") from error
  except UnicodeDecodeError as error:
    raise ProjectError(f"{path} is not valid: it is not text in UTF-8 ({error})") from error
  except ValidationError as error:
    raise ProjectError(f"{path} is not valid: {problemsOf(error)}") from error


def writeModel(path, content):
  writeText(path, json.dumps(content.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n")


def changeModel(projectFolder, path, model, change, accept=None):
  """One read-change-write of a project file under its lock. change is given the file's content (None when there is
  no file) and returns the new content, which is checked whole and written whole; accept(before, after), where
  given, sees the checked content before it is written and raises to refuse it. Returns (before, after); a change
  that raises leaves the file as it was."""
  with projectLock(projectFolder, path):
    before = readModel(path, model) if os.path.exists(path) else None
    after = model.model_validate(change(None if before is None else before.model_copy(deep=True)).model_dump(mode="json"))
    if accept is not None:
      accept(before, after)
    writeModel(path, after)
  return before, after


def createProject(folder):
  """Makes a folder a project by writing its marker file; the folder itself is made when only it is missing."""
  if not os.path.isabs(folder):
    raise ProjectError(f"a project folder is given by its full path, got {folder!r}")
  folder = os.path.normpath(folder)
  if not os.path.isdir(os.path.dirname(folder)):
    raise ProjectError(f"{os.path.dirname(folder)}, which would hold the project folder, is not an existing folder")
  if not os.path.isdir(folder):
    os.mkdir(folder)

  def marked(before):
    if before is not None:
      raise ProjectError(f"{folder} is already a reelwright project")
    return ProjectMarker(format=projectFormat, light="linear")
  changeModel(folder, os.path.join(folder, markerFileName), ProjectMarker, marked)
  return folder


def checkedProjectFolder(folder):
  if not os.path.isabs(folder) or not os.path.isdir(folder):
    raise ProjectError(f"the project folder must be an existing folder given by its full path, got {folder!r}")
  folder = os.path.normpath(folder)
  markerPath = os.path.join(folder, markerFileName)
  if not os.path.isfile(markerPath):
    raise ProjectError(f"{folder} is not a reelwright project: it holds no {markerFileName}; createProject makes a "
      "folder a project")
  marker = readModel(markerPath, FormatStated)
  if marker.format != projectFormat:
    raise ProjectError(f"{folder} is a reelwright project of format {marker.format}, and this server reads and writes "
      f"format {projectFormat} alone: no other format is read or converted; the project is left as it is, to be built "
      "again in this format or opened by the reelwright that wrote it")
  readModel(markerPath, ProjectMarker)
  return folder


def projectLight(folder):
  return readModel(os.path.join(folder, markerFileName), ProjectMarker).light


def setProjectLight(folder, light):
  """Sets the space blur, glow and resampling work in throughout a project; returns (before, after)."""
  before, after = changeModel(folder, os.path.join(folder, markerFileName), ProjectMarker,
    lambda marker: marker.model_copy(update={"light": light}))
  return before.light, after.light


@contextlib.contextmanager
def unfinished(target):
  """A file of a name no other call has, in which a derived file (a picture, a render) is made; it becomes the
  target when the block ends well and is removed when it does not, so nothing half made ever carries the name."""
  folder, fileName = os.path.split(target)
  partial = os.path.join(folder, f"{uuid.uuid4().hex}{partialMark}{fileName}")
  try:
    yield partial
    whileHeldOpen(lambda: os.replace(partial, target), target)
  finally:
    with contextlib.suppress(FileNotFoundError):
      os.remove(partial)


def lockedWhole(lockFile, exclusive):
  """Whether a lock on a lock file's first byte was taken now: shared with every other shared holder, or alone.
  The lock belongs to this open of the file, so two calls of one process stand to each other as two processes
  do."""
  flags = failImmediately | (exclusiveLock if exclusive else 0)
  if kernel.LockFileEx(msvcrt.get_osfhandle(lockFile.fileno()), flags, 0, 1, 0, ctypes.byref(Overlapped())):
    return True
  if ctypes.get_last_error() != lockViolation:
    raise ctypes.WinError(ctypes.get_last_error())
  return False


def unlockWhole(lockFile):
  if not kernel.UnlockFileEx(msvcrt.get_osfhandle(lockFile.fileno()), 0, 1, 0, ctypes.byref(Overlapped())):
    raise ctypes.WinError(ctypes.get_last_error())


def removeHalfMade(projectFolder):
  """Removes every file of the derived folders that still carries the name it was being made under. The caller
  holds the derived lock alone, so no call is making one."""
  removed = []

  def unread(error):
    # A folder that is not there holds nothing half made; one that cannot be listed might.
    if not isinstance(error, FileNotFoundError):
      raise error
  for name in (reviewFolderName, rendersFolderName, cacheFolderName):
    for folder, _, fileNames in os.walk(os.path.join(projectFolder, name), onerror=unread):
      for fileName in fileNames:
        if partialMark in fileName:
          path = os.path.join(folder, fileName)
          # A process stopped a moment ago may not have let go of its file yet.
          whileHeldOpen(lambda: os.remove(path), path)
          removed.append(path)
  return removed


def derivedLockFile(projectFolder):
  return open(os.path.join(derivedFolder(projectFolder, locksFolderName), derivedLockName), "a+b")


@contextlib.contextmanager
def makingDerived(projectFolder, waitSeconds=lockWaitSeconds):
  """Held by every call while it makes pictures, renders or pieces of the cache; any number hold it at once. A
  call that finds nobody else holding it first removes what a stopped process left half made."""
  with derivedLockFile(projectFolder) as lockFile:
    if lockedWhole(lockFile, True):
      try:
        removeHalfMade(projectFolder)
      finally:
        unlockWhole(lockFile)
    deadline = time.monotonic() + waitSeconds
    while not lockedWhole(lockFile, False):
      if time.monotonic() >= deadline:
        raise ProjectError(f"the derived files of {projectFolder} stayed held alone by another reelwright call for "
          f"{waitSeconds} seconds")
      time.sleep(pollSeconds)
    try:
      yield
    finally:
      unlockWhole(lockFile)


@contextlib.contextmanager
def derivedAlone(projectFolder, what):
  """Held alone by a call that removes derived files (pruning the cache); refused at once while any call is making
  pictures or renders, which may be about to use them."""
  with derivedLockFile(projectFolder) as lockFile:
    if not lockedWhole(lockFile, True):
      raise ProjectError(f"another reelwright call is making pictures or renders of {projectFolder}; {what} when it "
        "has finished")
    try:
      yield
    finally:
      unlockWhole(lockFile)


def reviewFolder(projectFolder, *parts):
  """A folder for pictures made for review."""
  return derivedFolder(projectFolder, reviewFolderName, *parts)


def derivedFolder(projectFolder, name, *parts):
  """A folder of the project for what is made from its files (pictures, renders, the render cache, locks); it keeps
  itself out of git."""
  root = os.path.join(projectFolder, name)
  os.makedirs(root, exist_ok=True)
  ignoreFile = os.path.join(root, ".gitignore")
  if not os.path.exists(ignoreFile):
    with open(ignoreFile, "w", encoding="ascii", newline="\n") as ignore:
      ignore.write("*\n")
  folder = os.path.join(root, *parts)
  os.makedirs(folder, exist_ok=True)
  return folder
