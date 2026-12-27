"""A video project is a folder that holds a marker file; its files are JSON, each written as a new file moved over the old
one, so a reader sees the old content or the new and never part of either. This process keeps what it read of them and
reads a file again only when the disk shows it changed. Every change is an edit (changeProject): of as many files as it
takes, kept together as one entry of the project's history or not at all.

What is made from those files (pictures, renders, the render cache) is made under a name of its own that becomes
the real one when the result is proven. A process stopped halfway leaves such a file behind; the lock every maker
of derived files shares tells when nobody is making any, and then what is left half made is removed."""
import contextlib
import contextvars
import ctypes
import dataclasses
import json
import msvcrt
import os
import re
import tempfile
import threading
import time
import uuid
from ctypes import wintypes

from pydantic import ValidationError, field_validator

from projectHistory import HistoryError
from projectHistory.history import versionOf
from videoEdit import projectHistories
from videoEdit.strictModel import StrictModel, hold

markerFileName = "reelwright.json"
# The shape of every file of a project. Whoever changes what a project file holds raises it: a project of any
# other format is refused, never read in an older shape or brought up to this one.
projectFormat = 10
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


class ProjectMarker(StrictModel):
  """What the marker file holds: the format of the project's files, and the space blur, glow and resampling work in
  wherever no track and no shot states another."""
  format: int
  light: str

  @classmethod
  def read(cls, text, before):
    """The marker of a text, whose format is looked at before anything else: every format has that one field."""
    stated = json.loads(text)
    if isinstance(stated, dict) and isinstance(stated.get("format"), int) and stated["format"] != projectFormat:
      raise ProjectError(f"this is a reelwright project of format {stated['format']}, and this server reads and writes format "
        f"{projectFormat} alone: no other format is read or converted; the project is left as it is, to be built again in "
        "this format or opened by the reelwright that wrote it")
    return cls.model_validate_json(text)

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


@dataclasses.dataclass
class Held:
  """A file as this process last read or wrote it: the time and size the disk gave it then, and what it holds."""
  seen: tuple
  content: object


heldFiles = {}
heldFolders = {}
running = contextvars.ContextVar("running", default=None)


def look(path):
  """The time and size of a file, or None when it is not there."""
  try:
    found = os.stat(path)
  except FileNotFoundError:
    return None
  return found.st_mtime_ns, found.st_size


class ProjectEdit:
  """What one edit of a project has changed so far and what it went by; nothing of it is on the disk before it ends.
  deferred, for an edit of several steps: the timelines whose check as a whole waits for the last."""

  def __init__(self, folder):
    self.folder, self.staged, self.read, self.number, self.deferred, self.folders = folder, {}, {}, None, None, {}

  def nameOf(self, path):
    return os.path.relpath(path, self.folder).replace(os.sep, "/")

  def seen(self, path, isFolder=False):
    """What the disk showed of a file or a folder when the edit first asked: a project may lie on a slow disk, and an edit goes by
    what it found, which is held against the disk once more when it ends (isCurrent)."""
    looked = self.folders if isFolder else self.read
    if path not in looked:
      looked[path] = look(path)
    return looked[path]

  def isCurrent(self):
    return all(look(path) == seen for path, seen in self.read.items())


def stagedFor(path):
  """(whether a running edit has changed a file, what it made of it)."""
  edit = running.get()
  if edit is None or not path.startswith(edit.folder) or (name := edit.nameOf(path)) not in edit.staged:
    return False, None
  return True, edit.staged[name]


def isFile(path):
  isStaged, content = stagedFor(path)
  if isStaged:
    return content is not None
  edit = running.get()
  return (look(path) if edit is None else edit.seen(path)) is not None


def namesIn(projectFolder, folderName):
  """The names, without their ending, of the JSON files in a folder of a project, as they are spelled."""
  folder = os.path.join(projectFolder, folderName)
  edit = running.get()
  seen = look(folder) if edit is None else edit.seen(folder, True)
  held = heldFolders.get(folder)
  if held is None or held.seen != seen:
    held = heldFolders[folder] = Held(seen, frozenset() if seen is None else frozenset(fileName[:-len(".json")]
      for fileName in os.listdir(folder) if fileName.endswith(".json")))
  names = held.content
  if edit is not None and edit.folder == projectFolder:
    changed = {name[len(folderName) + 1:-len(".json")]: content for name, content in edit.staged.items()
      if name.startswith(f"{folderName}/")}
    names = (names | {name for name, content in changed.items() if content is not None}) - {
      name for name, content in changed.items() if content is None}
  return sorted(names)


def parsed(model, text, before):
  return model.read(text, before) if hasattr(model, "read") else model.model_validate_json(text)


def readModel(path, model):
  """What a project's file holds, as a running edit has it or as the disk does: read again only when the file is
  another than this process last saw."""
  isStaged, content = stagedFor(path)
  if isStaged:
    if content is None:
      raise ProjectError(f"{path} does not exist")
    return content
  held, edit = heldFiles.get(path), running.get()
  seen = look(path) if edit is None else edit.seen(path)
  if held is not None and held.seen == seen and isinstance(held.content, model):
    return held.content
  try:
    content = parsed(model, readText(path), held.content if held is not None and isinstance(held.content, model) else None)
  except FileNotFoundError as error:
    raise ProjectError(f"{path} does not exist") from error
  except UnicodeDecodeError as error:
    raise ProjectError(f"{path} is not valid: it is not text in UTF-8 ({error})") from error
  except ValidationError as error:
    raise ProjectError(f"{path} is not valid: {problemsOf(error)}") from error
  except json.JSONDecodeError as error:
    raise ProjectError(f"{path} is not valid: it is not JSON ({error})") from error
  heldFiles[path] = Held(seen, hold(content))
  return content


def textOf(content):
  return content.written() if hasattr(content, "written") else json.dumps(content.model_dump(mode="json"), indent=2,
    ensure_ascii=False) + "\n"


def isSame(content, other):
  """Whether two contents of a file would be written alike."""
  return content is other or (content is not None and other is not None and textOf(content) == textOf(other))


def changeModel(projectFolder, path, model, change):
  """Changes one file of a project within the running edit, or as an edit of its own. change is given the file's content
  (None when there is no file) and returns the new content, a new one and never the given one changed, or None to remove
  the file. Returns (before, after); a change that raises leaves everything as it was."""
  def changed(edit):
    before = readModel(path, model) if isFile(path) else None
    after = change(before)
    if isSame(before, after):
      return before, before
    if after is not None and not getattr(after, "held", False):
      after = hold(after if hasattr(after, "written") else model.model_validate_json(textOf(after)))
    edit.staged[edit.nameOf(path)] = after
    return before, after
  return changeProject(projectFolder, changed)[0]


def changeProject(projectFolder, work, reason=None, expected=None, isKept=lambda edit: True):
  """Runs work(edit), which changes files of a project by changeModel, as one edit: all of it is kept, as one entry of
  the project's history, or nothing. The work is done without holding the project; if another session changed what it
  went by meanwhile it is done once more, this time holding it. expected: the edit the project must still be at. Within
  a running edit the work is a part of that one. Returns (what the work returned, the edit)."""
  outer = running.get()
  if outer is not None:
    return work(outer), outer

  def attempt():
    edit = ProjectEdit(projectFolder)
    token = running.set(edit)
    try:
      return work(edit), edit
    finally:
      running.reset(token)

  def keep(standing, edit):
    changes = {name: None if content is None else textOf(content).encode("utf-8") for name, content in edit.staged.items()}
    changes = {name: content for name, content in changes.items() if standing.version(name) != (None if content is None else versionOf(content))}
    if changes:
      with projectHistories.proven():
        edit.number = standing.apply(changes, (reason(edit) if callable(reason) else reason) or because.get() or f"changed {', '.join(sorted(edit.staged))}")
      for name in changes:
        path = os.path.normpath(os.path.join(projectFolder, name))
        if edit.staged[name] is None:
          heldFiles.pop(path, None)
        else:
          heldFiles[path] = Held(look(path), edit.staged[name])
  result, edit = attempt()
  if not edit.staged or not isKept(edit):
    return result, edit
  try:
    with projectHistories.historyOf(projectFolder).editing(expected) as standing:
      # Asking for a file's version makes what a hand did to it an entry of its own, so that no edit is laid over it.
      for name in edit.staged:
        standing.version(name)
      if expected not in (None, standing.edit):
        raise ProjectError(f"the project was at edit {expected} and is at {standing.edit}: {'; '.join(notesOf(projectFolder))}")
      if not edit.isCurrent():
        result, edit = attempt()
        if not isKept(edit):
          return result, edit
      keep(standing, edit)
  except HistoryError as error:
    raise ProjectError(str(error)) from error
  return result, edit


def notesOf(projectFolder):
  """What the project's history found and settled since this was last asked, a line for each thing."""
  return projectHistories.historyOf(projectFolder).takeNotes()


because = contextvars.ContextVar("because", default=None)


def createProject(folder):
  """Makes a folder a project by writing its marker file; the folder itself is made when only it is missing."""
  if not os.path.isabs(folder):
    raise ProjectError(f"a project folder is given by its full path, got {folder!r}")
  folder = os.path.normpath(folder)
  if not os.path.isdir(os.path.dirname(folder)):
    raise ProjectError(f"{os.path.dirname(folder)}, which would hold the project folder, is not an existing folder")
  if not os.path.isdir(folder):
    os.mkdir(folder)

  if os.path.exists(os.path.join(folder, markerFileName)):
    raise ProjectError(f"{folder} is already a reelwright project")
  changeModel(folder, os.path.join(folder, markerFileName), ProjectMarker,
    lambda before: ProjectMarker(format=projectFormat, light="linear"))
  return folder


def checkedProjectFolder(folder):
  if not os.path.isabs(folder) or not os.path.isdir(folder):
    raise ProjectError(f"the project folder must be an existing folder given by its full path, got {folder!r}")
  folder = os.path.normpath(folder)
  markerPath = os.path.join(folder, markerFileName)
  if not os.path.isfile(markerPath):
    raise ProjectError(f"{folder} is not a reelwright project: it holds no {markerFileName}; createProject makes a "
      "folder a project")
  readModel(markerPath, ProjectMarker)
  return folder


def projectLight(folder):
  return readModel(os.path.join(folder, markerFileName), ProjectMarker).light


def setProjectLight(folder, light):
  """Sets the space blur, glow and resampling work in throughout a project; returns (before, after)."""
  before, after = changeModel(folder, os.path.join(folder, markerFileName), ProjectMarker,
    lambda marker: ProjectMarker(format=marker.format, light=light))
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
