"""The history of a project that is a folder of small text files: one line of entries, one for every edit. An edit counts
once its record is in the journal; a worker gathers the records into git, many at a time, and no edit waits for it."""
import concurrent.futures
import contextlib
import ctypes
import dataclasses
import fnmatch
import hashlib
import json
import os
import re
import threading
import time

from projectHistory.folderLock import FolderLock, HistoryError
from projectHistory.gitStore import GitStore, packsWorthJoining, replaceFile, tipRef, whileHeldOpen
from projectHistory.journal import Journal, Record, nowhere
from projectHistory.jsonChanges import Overlap, carried, differences, missing
from projectHistory.worker import Worker

repositoryName = "history.git"
lockWaitSeconds = 60
gatherWaitSeconds = 600
longWaitSeconds = 1
hurriedReaders, givingReaders, filesAtOnce = 16, 2, 20
restSeconds, longestRestSeconds = 0.3, 10
foundReason = "the project as it was found"
pointName = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
messageForm = re.compile(r"\A(.*)\n\nedit ([0-9]+)\n*\Z", re.DOTALL)
fieldMark, entryMark = "\x1f", "\x1e"


class Depended(Exception):
  """Raised by a project's own check for a state in which something is missing that other things need. The things are
  the paths of the files that need it."""

  def __init__(self, message, things):
    super().__init__(message)
    self.things = things


@dataclasses.dataclass(frozen=True)
class Entry:
  edit: int
  reason: str
  time: str
  touched: dict
  points: list


@dataclasses.dataclass(frozen=True)
class Project:
  """What a project is: which files are its own, how its JSON is written, which fields name the members of its lists,
  and the check an edit must pass. The check takes the edit's changes, {path: bytes or None}, and the project as it
  stands before them (a Standing), and raises with the reason."""
  folder: str
  patterns: tuple
  author: str
  writeJSON: object
  identityFields: tuple
  check: object


@dataclasses.dataclass
class Known:
  """A file as the history has it: its version (git's name for its content), and the time, size and ID the disk gave
  it when it was last seen to hold that; None when that is still to be looked at."""
  version: str
  seen: tuple | None


ticks = ctypes.WinDLL("kernel32").GetTickCount64
ticks.restype = ctypes.c_ulonglong


def bootedAt():
  return time.time() - ticks() / 1000


def versionOf(content):
  return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


class Standing:
  """The project's files as they stand while it is held. What something else did to a file is made an edit of its own
  when the file is asked for."""

  def __init__(self, history):
    self.history = history

  @property
  def edit(self):
    return self.history.last

  def names(self):
    return self.history.known.keys()

  def version(self, path):
    self.history.examine([path])
    known = self.history.known.get(path)
    return known and known.version

  def read(self, path):
    return self.history.readFile(path) if self.version(path) else None

  def changedSince(self, mark):
    """The files that changed since a mark given before, or None when all of them are to be looked at anew, and the
    mark of now. This is how a server keeps what it made of the files without reading them all again."""
    opening, moves = self.history.opening, self.history.moves
    now = opening, len(moves)
    if mark is None or mark[0] != opening:
      return None, now
    return {name for names in moves[mark[1]:] for name in names}, now

  def apply(self, changes, reason):
    return self.history.keepEdit(changes, reason, self)


def keptName(thing):
  return "kept-" + "".join(letter if letter.isalnum() else "-" for letter in thing)


class Past:
  """The project's files as they were at a commit, each read when it is asked for."""

  def __init__(self, store, commit, read):
    self.store, self.commit, self.readObject, self.blobs, self.found = store, commit, read, None, {}

  def names(self):
    if self.blobs is None:
      self.blobs = self.store.blobsOf(self.commit)
    return self.blobs.keys()

  def object(self, path):
    if path not in self.found:
      self.found[path] = self.readObject(f"{self.commit}:{path}") or (None, None)
    return self.found[path]

  def version(self, path):
    return self.object(path)[0]

  def read(self, path):
    return self.object(path)[1]


class History:
  """One opened project. An edit looks at the files it touches alone, and at the end of the journal for what another
  process did; the worker looks at all the rest, once after opening and again when nobody asks for anything. A project
  whose history begins with this opening gets its first entry from the worker too: files an edit touches before are put
  into it first."""

  def __init__(self, project):
    if not os.path.isdir(project.folder):
      raise HistoryError(f"{project.folder} is not a folder")
    self.project, self.notes = project, []
    self.store = GitStore(os.path.join(project.folder, repositoryName), project.author)
    if not self.store.exists():
      self.store.create()
    self.journal = Journal(self.store.folder)
    self.lock, self.gathering = FolderLock(self.store.path("project.lock")), FolderLock(self.store.path("gather.lock"))
    self.known, self.last, self.tip, self.standing, self.batch = None, 0, None, nowhere, nowhere
    self.halfway, self.opening, self.moves = False, 0, []
    self.beginning, self.unlooked = False, set()
    self.looking = threading.Lock()
    self.worker = Worker(self)

  def close(self):
    """Lets go of the project. The journal keeps what is not gathered while files are still to be looked at."""
    self.worker.stop()
    if self.known is not None and not self.unlooked:
      self.gather()
    self.journal.close()
    self.lock.close()
    self.gathering.close()

  def takeNotes(self):
    """What was found and settled since this was last asked, one line for each thing."""
    notes, self.notes = self.notes, []
    return notes

  def pathOf(self, name):
    return os.path.join(self.project.folder, *name.split("/"))

  def isOwn(self, name):
    return any(name.count("/") == pattern.count("/") and fnmatch.fnmatchcase(name, pattern)
      for pattern in self.project.patterns)

  def readFile(self, name):
    path = self.pathOf(name)

    def read():
      with open(path, "rb") as file:
        return file.read()
    return whileHeldOpen(read, path)

  def look(self, name):
    """What tells one state of a file from the next, or None when it is not there. Two edits may come within one tick of
    the clock and be of one size; but each puts a new file in the old one's place."""
    try:
      found = os.stat(self.pathOf(name))
    except FileNotFoundError:
      return None
    return found.st_mtime_ns, found.st_size, found.st_ino

  def lookAtAll(self):
    """The time and size of every file, as their folders list them."""
    seen = {}
    for folder in sorted({pattern.rpartition("/")[0] for pattern in self.project.patterns}):
      path = self.pathOf(folder) if folder else self.project.folder
      if os.path.isdir(path):
        with os.scandir(path) as entries:
          for entry in entries:
            name = f"{folder}/{entry.name}" if folder else entry.name
            if self.isOwn(name) and entry.is_file():
              found = entry.stat()
              seen[name] = found.st_mtime_ns, found.st_size
    return seen

  @contextlib.contextmanager
  def tellingLongWaits(self, what):
    begun = time.monotonic()
    yield
    took = time.monotonic() - begun
    if took > longWaitSeconds:
      self.notes.append(f"this call waited {took:.0f} s {what}")

  @contextlib.contextmanager
  def held(self):
    """The project under its lock and up to date with what other processes did."""
    begun = time.monotonic()
    with self.lock.held(lockWaitSeconds):
      waited = time.monotonic() - begun
      if waited > longWaitSeconds:
        self.notes.append(f"this call waited {waited:.0f} s for another to let go of the project")
      try:
        with self.tellingLongWaits("for the project to be opened"):
          self.load() if self.known is None else self.catchUp()
      except BaseException:
        self.known = None
        raise
      try:
        yield Standing(self)
      finally:
        if self.halfway:
          # An edit counted and did not reach all its files: opening the project anew finishes it.
          self.known, self.halfway = None, False

  def settle(self):
    with self.held():
      pass

  def load(self):
    self.opening, self.moves = self.opening + 1, []
    self.tip, index = self.store.tip(), self.readIndex()
    if self.tip is None:
      self.known, self.last = {}, 0
    elif index and index["tip"] == self.tip:
      self.known, self.last = index["files"], index["edit"]
    else:
      self.last, self.known = self.numberOf(self.tip), index["files"] if index else {}
      self.setVersions(self.store.blobsChanged(index["tip"], self.tip) if index else self.store.blobsOf(self.tip))
      if bootedAt() > os.path.getmtime(self.store.path(tipRef)):
        with self.tellingLongWaits("for files to be looked at after the machine was started again"):
          self.restoreLost(index["tip"] if index else self.commitAt(1, self.tip, self.last))
    batch, _ = self.journal.records(self.journal.batchPath)
    new, torn = self.journal.records(self.journal.path)
    if torn is not None:
      self.journal.dropFrom(torn)
      self.notes.append("an edit was stopped before it was kept: the project is as it was before it")
    self.standing, self.batch = self.journal.standing(self.journal.path), self.journal.standing(self.journal.batchPath)
    seen = self.lookAtAll()
    self.beginning = self.tip is None and not batch and bool(seen or new)
    self.follow([*batch, *new])
    self.last = max(self.last, 1) if self.beginning else self.last
    self.unlooked = self.differing(seen)
    if batch or new or self.unlooked:
      self.worker.edited()

  def restoreLost(self, since):
    """After a power cut the disk may hold an older state of a file that git has, or nothing: that is not a change."""
    lost, older = [], {}
    for line in self.store.git("log", "--format=", "--raw", "--no-abbrev", "--no-renames", f"{since}..{self.tip}"
        ).decode().splitlines():
      head, name = line.split("\t", 1)
      older.setdefault(name, set()).update(head.split(" ")[2:4])
    with self.store.reader() as read:
      for name in self.store.blobsChanged(since, self.tip):
        known, content = self.known.get(name), self.readFile(name) if self.look(name) else None
        version = None if content is None else versionOf(content)
        if version == (known and known.version):
          continue
        if content is None or not content.strip(b"\0") or version in older[name]:
          self.writeFile(name, known and read(known.version)[1])
          lost.append(name)
    if lost:
      self.notes.append(f"a power cut lost the last state of {', '.join(sorted(lost))}: the history had it, and it is "
        "back")

  def setVersions(self, blobs):
    self.moves.append(tuple(blobs))
    for name, blob in blobs.items():
      if blob is None:
        self.known.pop(name, None)
      else:
        self.known[name] = Known(blob, None)

  def catchUp(self):
    """Takes in what other processes wrote since: usually nothing, which one look at the journal tells."""
    standing = self.journal.standing(self.journal.path)
    if standing == self.standing and standing != nowhere:
      return
    gathered = ()
    if standing[0] == self.standing[0] and standing != nowhere:
      records, _ = self.journal.records(self.journal.path, self.standing[1])
    else:
      # The journal is gone or a new one: a worker of this process or another took the old one.
      records, gathered = self.recordsUnknown(standing)
    self.standing = standing
    self.follow(records)
    # Only now: the journal may hold later states of what was gathered.
    self.examine(gathered)

  def recordsUnknown(self, standing):
    records = self.journal.records(self.journal.path)[0] if standing != nowhere else []
    batch = self.journal.standing(self.journal.batchPath)
    known, self.batch = batch != nowhere and batch in (self.batch, self.standing), batch
    self.beginning = self.beginning and batch == nowhere and self.store.tip() is None
    if known:
      return records, ()
    if batch != nowhere:
      records = self.journal.records(self.journal.batchPath)[0] + records
    tip, changed = self.store.tip(), ()
    if tip != self.tip:
      number = self.numberOf(tip)
      if number > self.last:
        changed = self.store.blobsChanged(self.commitAt(self.last, tip, number), tip)
        self.setVersions(changed)
        self.last = number
      self.tip = tip
    return records, changed

  def follow(self, records):
    """Takes in edits that another process made or a stopped one left: the last may not have reached its files."""
    before = {}
    for record in records:
      isFirst = record.edit == 1 and record.reason == foundReason and self.tip is None
      if record.edit <= self.last and not isFirst:
        continue
      if record.edit > self.last + 1 and not self.beginning:
        raise HistoryError(f"the history goes from edit {self.last} to {record.edit}: the records between are gone")
      self.last = max(self.last, record.edit)
      self.moves.append(tuple(record.files))
      for name, content in record.files.items():
        before[name] = self.known[name].version if name in self.known else None, record
        if content is None:
          self.known.pop(name, None)
        else:
          self.known[name] = Known(versionOf(content), None)
    finished = {}
    for name, (old, record) in before.items():
      known, now = self.known.get(name), versionOf(self.readFile(name)) if self.look(name) else None
      if now == old != (known and known.version):
        self.writeFile(name, record.files[name])
        finished[record.edit] = record.reason
    for _, reason in sorted(finished.items()):
      self.notes.append(f"an edit was stopped halfway and is now finished ({reason}): the project is as it is after it")
    self.examine(before)

  def differing(self, seen):
    """The files that are not known to stand on the disk as the history has them."""
    return {name for name in {*seen, *self.known} if name not in self.known or self.known[name].seen is None
      or self.known[name].seen[:2] != seen.get(name)}

  def examine(self, names, contents=None):
    """Makes what anything else did to these files an edit of its own, and returns which it found. contents holds what
    was read of some already, by the time and size they had."""
    first, found = {}, {}
    for name in names:
      isFirst = self.beginning and name in self.unlooked
      self.unlooked.discard(name)
      known, now = self.known.get(name), self.look(name)
      if (known and known.seen) == now and (known is None) == (now is None):
        continue
      seen, content = (contents or {}).get(name, (None, None))
      if seen != now or now is None:
        content = self.readFile(name) if now else None
      version = None if content is None else versionOf(content)
      if version != (known and known.version):
        (first if isFirst else found)[name] = content
      if version is None:
        self.known.pop(name, None)
      else:
        self.known[name] = Known(version, now)
    if first:
      self.write(1, foundReason, first)
    found = dict(sorted(found.items()))
    if found:
      reason = f"changed outside the tools: {', '.join(found)}"
      self.record(reason, found)
      self.notes.append(f"edit {self.last}: {reason}")
    return list(found)

  def lookAtRest(self, gives):
    """Looks at every file nobody looked at since the project was opened, reading them while nothing is held: only what
    came of it takes the project, a few files at a time. The worker gives way to edits; a caller who waits does not."""
    readers = givingReaders if gives else hurriedReaders
    with self.looking, concurrent.futures.ThreadPoolExecutor(readers) as pool:
      while True:
        begun = time.monotonic()
        while gives and time.monotonic() < min(self.worker.newest + restSeconds, begun + longestRestSeconds):
          time.sleep(restSeconds / 4)
        with self.held():
          names, beginning = sorted(self.unlooked)[:filesAtOnce * readers], self.beginning
          if not names:
            return
          versions = {name: known.version for name in names if (known := self.known.get(name))}
        read, changed = {}, []
        for name, seen, content in pool.map(self.lookAndRead, names):
          read[name] = seen, content
        for start in range(0, len(names), filesAtOnce):
          few = names[start:start + filesAtOnce]
          with self.held():
            for name in few:
              seen, content = read[name]
              if not beginning and content is not None and versionOf(content) == versions.get(name):
                if name in self.unlooked and self.known[name].version == versions[name]:
                  self.known[name].seen = seen
                  self.unlooked.discard(name)
              else:
                changed.append(name)
            if beginning:
              self.examine(few, read)
        if not beginning and changed:
          with self.held():
            self.examine([name for name in changed if name in self.unlooked], read)

  def lookAndRead(self, name):
    seen = self.look(name)
    return name, seen, self.readFile(name) if seen else None

  def record(self, reason, files):
    self.last += 1
    self.write(self.last, reason, files)

  def write(self, number, reason, files):
    self.standing = self.journal.append(Record(number, int(time.time()), reason, files), self.standing)
    self.moves.append(tuple(files))
    self.worker.edited()

  @contextlib.contextmanager
  def editing(self, expected=None):
    """Holds the project for one edit. Expected is the number of the edit the caller last read the project at."""
    with self.held() as standing:
      if expected is None or expected == self.last:
        yield standing
        return
      number = self.last
    since = self.tell(entry for entry in reversed(self.entries()) if entry.edit > expected)
    raise HistoryError(f"the project is at edit {number} and no longer at {expected}: {since}")

  def keepEdit(self, changes, reason, standing):
    reason = " ".join(reason.split())
    if not reason:
      raise HistoryError("an edit needs its reason in one line")
    for name in changes:
      if not self.isOwn(name):
        raise HistoryError(f"{name} is not one of the project's files ({', '.join(self.project.patterns)})")
    outside = self.examine(changes)
    if outside:
      raise HistoryError(f"{', '.join(outside)} was changed by something else in the meantime. That is kept as edit "
        f"{self.last}; read it and make the edit again")
    versions = {name: None if content is None else versionOf(content) for name, content in changes.items()}
    changes = {name: content for name, content in changes.items()
      if versions[name] != (self.known[name].version if name in self.known else None)}
    if not changes:
      raise HistoryError("the edit changes nothing")
    self.project.check(changes, standing)
    with self.tellingLongWaits("for the disk to take the edit"):
      self.record(reason, changes)
      self.halfway = True
      for name, content in changes.items():
        if content is None:
          self.known.pop(name)
        else:
          self.known[name] = Known(versions[name], None)
        self.writeFile(name, content)
      self.halfway = False
    return self.last

  def writeFile(self, name, content):
    path = self.pathOf(name)
    if content is None:
      whileHeldOpen(lambda: os.remove(path), path)
      return
    try:
      replaceFile(path, content)
    except FileNotFoundError:
      os.makedirs(os.path.dirname(path))
      replaceFile(path, content)
    self.known[name].seen = self.look(name)

  def gather(self, gives=False):
    """Brings every record of the journal into git. The project is held only to set the journal aside, not while git
    works."""
    with self.gathering.held(gatherWaitSeconds):
      while True:
        if self.journal.standing(self.journal.batchPath) == nowhere:
          self.lookAtRest(gives)
          with self.held():
            if self.standing == nowhere:
              return
            if self.beginning:
              self.beginning = False
              self.notes.insert(0, f"edit 1: {foundReason}")
            self.journal.takeBatch()
            self.batch, self.standing = self.standing, nowhere
        self.gatherBatch()

  def gatherBatch(self):
    records, torn = self.journal.records(self.journal.batchPath)
    if torn is not None:
      raise HistoryError(f"the last line of {self.journal.batchPath} is damaged")
    parent = self.store.tip()
    done = self.numberOf(parent) if parent else 0
    if done == 0:
      first = [record for record in records if record.edit == 1] or [dataclasses.replace(records[0], edit=1,
        reason=foundReason, files={})]
      records = [dataclasses.replace(first[0], files={name: content for record in first for name, content in
        sorted(record.files.items())}), *(record for record in records if record.edit > 1)]
    records = [record for record in records if record.edit > done]
    if records:
      tip = self.store.importRecords(records, parent)
      replaceFile(self.store.path("tip"), f"{tip} {records[-1].edit}\n".encode())
    self.journal.dropBatch()

  def readIndex(self):
    try:
      with open(self.store.path("index.json"), encoding="utf-8") as file:
        index = json.load(file)
    except FileNotFoundError:
      return None
    return {**index, "files": {name: Known(version, seen and tuple(seen)) for name, (version, seen) in
      index["files"].items()}}

  def tidy(self):
    """What the worker does once no edit has come for a while, giving way when one does: looks for what something else
    did, has the device hold every file, and writes down how the disk was seen, so that opening reads only what differs
    since."""
    seen = self.lookAtAll()
    with self.held():
      self.unlooked |= self.differing(seen)
    self.gather(gives=True)
    index, tip = self.readIndex(), self.store.tip()
    since = index["tip"] if index else self.commitOf(1)
    for name in self.store.blobsChanged(since, tip):
      if self.worker.waiting:
        return
      with contextlib.suppress(FileNotFoundError):
        with whileHeldOpen(lambda name=name: open(self.pathOf(name), "r+b"), name) as file:
          os.fsync(file.fileno())
    with self.held():
      if self.standing != nowhere or self.journal.standing(self.journal.batchPath) != nowhere or self.tip != tip:
        return
      index = {"tip": self.tip, "edit": self.last, "files": {name: (known.version, known.seen) for name, known in
        self.known.items()}}
    replaceFile(self.store.path("index.json"), json.dumps(index).encode())
    if self.store.packCount() > packsWorthJoining:
      with self.gathering.held(gatherWaitSeconds):
        self.store.joinPacks()

  def numberOf(self, commit):
    """An edit's number from its commit; the worker leaves the tip's beside it, which saves a start of git."""
    tip, _, number = (self.store.line("tip") or "").partition(" ")
    if tip == commit:
      return int(number)
    return int(messageForm.match(self.store.git("log", "-1", "--format=%B", commit).decode()).group(2))

  def commitAt(self, edit, tip, number):
    return self.store.git("rev-parse", f"{tip}~{number - edit}").decode().strip()

  def gatherAll(self):
    self.settle()
    with self.tellingLongWaits("for the history to be gathered" + (f" and {len(self.unlooked)} files to be looked at"
        if self.unlooked else "")):
      self.gather()

  def entries(self, limit=None, thing=None):
    """The edits, newest first."""
    self.gatherAll()
    return self.logged("refs/heads/history", limit, thing)

  def logged(self, span, limit=None, thing=None):
    points = {}
    for name, commit in self.store.points().items():
      points.setdefault(commit, []).append(name)
    form = f"--format={entryMark}%H{fieldMark}%cI{fieldMark}%B{fieldMark}"
    listed = self.store.git("log", "--name-status", "--no-renames", form, *([f"-{limit}"] if limit else []),
      span, *(["--", thing] if thing else [])).decode()
    kinds, entries = {"A": "made", "M": "changed", "D": "removed"}, []
    for text in listed.split(entryMark)[1:]:
      commit, moment, message, names = text.split(fieldMark)
      reason, number = messageForm.match(message).groups()
      touched = {line.split("\t", 1)[1]: kinds[line[0]] for line in names.strip().splitlines()}
      entries.append(Entry(int(number), reason, moment, touched, points.get(commit, [])))
    return entries

  def commitOf(self, where):
    """The commit of an edit's number or a named point, once the journal is gathered."""
    if isinstance(where, str):
      points = self.store.points()
      if where not in points:
        raise HistoryError(f"no point is named {where!r}; the points are {', '.join(points) or 'none yet'}")
      return points[where]
    tip = self.store.tip()
    newest = self.numberOf(tip)
    if not 1 <= where <= newest:
      raise HistoryError(f"edit {where} is not in the history, which runs from 1 to {newest}")
    return self.commitAt(where, tip, newest)

  @contextlib.contextmanager
  def past(self, where):
    """The project's files as they were at an edit or a named point."""
    self.gatherAll()
    with self.store.reader() as read:
      yield Past(self.store, self.commitOf(where), read)

  def difference(self, before, after, thing=None):
    """What differs between two states, as {path: [(place, before, after)]}."""
    self.gatherAll()
    return self.changesBetween(self.commitOf(before), self.commitOf(after), thing)

  def changesBetween(self, before, after, thing=None):
    names = [name for name in self.store.blobsChanged(before, after) if thing in (None, name)]
    with self.store.reader() as read:
      return {name: differences(*(self.valueOf(name, (read(f"{commit}:{name}") or (None, None))[1]) for commit in
        (before, after)), self.project.identityFields) for name in sorted(names)}

  def valueOf(self, name, content):
    """A JSON file as its value, and any other file as one single value, its text."""
    if content is None:
      return missing
    return json.loads(content) if name.endswith(".json") else content.decode()

  @contextlib.contextmanager
  def gathered(self):
    """The project held for an edit while all of its history is in git."""
    for _ in range(50):
      self.gatherAll()
      with self.held() as standing:
        if self.standing == nowhere == self.journal.standing(self.journal.batchPath):
          yield standing
          return
    raise HistoryError("other calls kept editing the project; ask again")

  def takeBack(self, where, thing=None, reason=None):
    """Brings the whole project, or one file of it, back to how it was at an edit or a named point."""
    with self.gathered() as standing, self.store.reader() as read:
      commit = self.commitOf(where)
      if thing is not None and thing not in standing.names() and read(f"{commit}:{thing}") is None:
        raise HistoryError(f"{thing} is neither in the project now nor at {where}")
      changes = {name: blob and read(blob)[1] for name, blob in self.store.blobsChanged(self.tip, commit).items()
        if thing in (None, name)}
      point = where if isinstance(where, str) else f"edit {where}"
      return self.applyBack(standing, changes, reason or f"take back {thing or 'the project'} to {point}", commit)

  def applyBack(self, standing, changes, reason, after):
    try:
      return standing.apply(changes, reason)
    except Depended as error:
      later = self.tell(entry for entry in self.laterThan(after) if set(entry.touched) & set(error.things))
      raise HistoryError(f"{error}; {', '.join(error.things)} need it, {later or 'unchanged since'}. Change those "
        "first, or take back the later edits with it") from error

  def undo(self, edits, reason=None):
    """Takes back single edits and leaves the later ones standing. Where a later edit changed the same place, both
    are named and nothing is done."""
    if not edits or len(set(edits)) != len(edits):
      raise HistoryError(f"undo takes the numbers of one or more different edits, got {edits}")
    if 1 in edits:
      raise HistoryError("edit 1 is how the project began and cannot be taken back")
    with self.gathered() as standing, self.store.reader() as read:
      changes, reasons = {}, []
      for edit in sorted(edits, reverse=True):
        commit = self.commitOf(edit)
        entry = self.logged(commit, 1)[0]
        reasons.insert(0, f"take back edit {edit} ({entry.reason})")
        for name in entry.touched:
          now = changes[name] if name in changes else standing.read(name)
          changes[name] = self.carriedBack(edit, commit, name, now, read)
      return self.applyBack(standing, changes, reason or "; ".join(reasons), commit)

  def carriedBack(self, edit, commit, name, now, read):
    after, before = (self.valueOf(name, (read(f"{where}:{name}") or (None, None))[1]) for where in (commit,
      f"{commit}~1"))
    try:
      result = carried(after, before, self.valueOf(name, now), self.project.identityFields)
    except Overlap as overlap:
      later = [entry for entry in self.laterThan(commit) if name in entry.touched and self.crosses(self.changesBetween(
        self.commitOf(entry.edit - 1), self.commitOf(entry.edit), name)[name], overlap.places)]
      raise HistoryError(f"edit {edit} changed {name} at {overlap}, which later edits changed too: {self.tell(later)}. "
        f"Undo them together ({[edit, *(entry.edit for entry in later)]}), or set those places by a new "
        "edit") from overlap
    if result is missing:
      return None
    return self.project.writeJSON(result) if name.endswith(".json") else result.encode()

  def crosses(self, found, places):
    return any(f"{place}.".startswith(f"{changed}.") or f"{changed}.".startswith(f"{place}.") or "" in (place, changed)
      for changed, _, _ in found for place in places)

  def laterThan(self, commit):
    return self.logged(f"{commit}..refs/heads/history")[::-1]

  def tell(self, entries):
    return "; ".join(f"edit {entry.edit}, {entry.reason}" for entry in entries)

  def kept(self, thing):
    """The newest point a thing was kept at, or None."""
    held = [name for name in self.store.points() if name.rpartition("-")[0] == keptName(thing)]
    return max(held, key=lambda name: int(name.rpartition("-")[2]), default=None)

  def keep(self, thing):
    """Names the state as it is now the one a thing is kept at, after those it was kept at before."""
    before = self.kept(thing)
    name = f"{keptName(thing)}-{int(before.rpartition('-')[2]) + 1 if before else 1}"
    self.namePoint(name)
    return name

  def namePoint(self, name, where=None):
    if not pointName.match(name):
      raise HistoryError(f"a point's name is letters, digits, hyphens and underscores, at most 64, got {name!r}")
    self.gatherAll()
    if name in self.store.points():
      raise HistoryError(f"a point is already named {name}, at edit {self.numberOf(self.commitOf(name))}")
    commit = self.store.tip() if where is None else self.commitOf(where)
    self.store.point(name, commit)
    return self.numberOf(commit)
