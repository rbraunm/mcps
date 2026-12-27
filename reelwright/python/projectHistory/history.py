"""The history of a project that is a folder of small text files: one line of entries, one for every edit, kept as git
commits in a private bare repository inside the folder that no other git ever sees."""
import contextlib
import dataclasses
import fnmatch
import json
import os
import re
import threading

from projectHistory.folderLock import HistoryError, locked
from projectHistory.gitStore import GitStore, objectID, replaceFile, whileHeldOpen
from projectHistory.jsonChanges import Overlap, carried, differences, missing

repositoryName = "history.git"
lockName = "project.lock"
pendingName = "pendingEdit.json"
lockWaitSeconds = 60
looseWorthPacking = 2000
idleSeconds = 60
pointName = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
messageForm = re.compile(r"\A(.*)\n\nedit ([0-9]+)\n?\Z", re.DOTALL)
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
  and the check a state must pass. The check takes {path: bytes} and raises with the reason."""
  folder: str
  patterns: tuple
  author: str
  writeJSON: object
  identityFields: tuple
  check: object


class Editing:
  """The project held for one edit: its files as they are, and the one way to change them."""

  def __init__(self, history, files, blobs):
    self.history, self.files, self.blobs = history, files, blobs

  def apply(self, changes, reason):
    return self.history.keepEdit(self, changes, reason)


class History:
  def __init__(self, project):
    if not os.path.isdir(project.folder):
      raise HistoryError(f"{project.folder} is not a folder")
    self.project, self.notes = project, []
    self.store = GitStore(os.path.join(project.folder, repositoryName), project.author)

  def pathOf(self, name):
    return os.path.join(self.project.folder, *name.split("/"))

  def workingFiles(self):
    files = {}
    for folder in sorted({pattern.rpartition("/")[0] for pattern in self.project.patterns}):
      path = self.pathOf(folder) if folder else self.project.folder
      if os.path.isdir(path):
        for name in os.listdir(path):
          whole = f"{folder}/{name}" if folder else name
          if self.isOwn(whole) and os.path.isfile(self.pathOf(whole)):
            files[whole] = whileHeldOpen(lambda whole=whole: self.readFile(whole), whole)
    return files

  def readFile(self, name):
    with open(self.pathOf(name), "rb") as file:
      return file.read()

  def isOwn(self, name):
    return any(name.count("/") == pattern.count("/") and fnmatch.fnmatchcase(name, pattern)
      for pattern in self.project.patterns)

  @contextlib.contextmanager
  def held(self):
    """The project under its lock, settled: an edit that was stopped is finished or gone, and changes made to the
    files by anything else are an entry of their own."""
    if not self.store.exists():
      self.store.create()
    with locked(self.store.path(lockName), lockWaitSeconds):
      self.settlePending()
      files = self.workingFiles()
      blobs = {name: objectID("blob", content) for name, content in files.items()}
      tip = self.store.tip()
      known = self.store.blobsOfTree(self.store.commit(tip)["tree"]) if tip else {}
      if tip is None or blobs != known:
        altered = sorted(name for name in {*blobs, *known} if blobs.get(name) != known.get(name))
        reason = "the project as it was found" if tip is None else f"changed outside the tools: {', '.join(altered)}"
        for name in altered:
          if name in files:
            self.store.keep("blob", files[name])
        self.notes.append(f"edit {self.addEntry(self.store.keepTree(blobs), tip, reason)}: {reason}")
      yield Editing(self, files, blobs)

  def settle(self):
    with self.held():
      pass

  def takeNotes(self):
    """What was found and settled since this was last asked, one line for each thing."""
    notes, self.notes = self.notes, []
    return notes

  def settlePending(self):
    path = self.store.path(pendingName)
    try:
      with open(path, encoding="utf-8") as file:
        pending = json.load(file)
    except FileNotFoundError:
      return
    if pending["to"] is None:
      note = f"an edit was stopped before anything of it was kept ({pending['reason']}): the project is as it was before"
    else:
      old = self.store.blobsOfTree(self.store.commit(pending["from"])["tree"])
      new = self.store.blobsOfTree(self.store.commit(pending["to"])["tree"])
      for name in sorted({*old, *new}):
        if old.get(name) != new.get(name):
          now = objectID("blob", self.readFile(name)) if os.path.isfile(self.pathOf(name)) else None
          # A file holding neither state was changed by someone since: that stays, and becomes an entry of its own.
          if now == old.get(name):
            self.writeFile(name, None if name not in new else self.store.read("blob", new[name]))
      if self.store.tip() != pending["to"]:
        self.store.moveTip(pending["to"], pending["from"])
      note = f"an edit was stopped halfway and is now finished ({pending['reason']}): the project is as it is after it"
    whileHeldOpen(lambda: os.remove(path), path)
    self.notes.append(note)

  def writeFile(self, name, content):
    path = self.pathOf(name)
    if content is None:
      whileHeldOpen(lambda: os.remove(path), path)
    else:
      os.makedirs(os.path.dirname(path), exist_ok=True)
      replaceFile(path, content)

  def addEntry(self, tree, tip, reason):
    number = self.numberOf(tip) + 1 if tip else 1
    self.store.moveTip(self.store.keepCommit(tree, tip, f"{reason}\n\nedit {number}"), tip)
    return number

  def numberOf(self, commit):
    return int(messageForm.match(self.store.commit(commit)["message"]).group(2))

  @contextlib.contextmanager
  def editing(self, expected=None):
    """Holds the project for one edit. Expected is the number of the edit the caller last read the project at."""
    with self.held() as held:
      number = self.numberOf(self.store.tip())
      if expected is not None and expected != number:
        raise HistoryError(f"the project is at edit {number} and no longer at {expected}: "
          f"{self.tell(self.laterThan(expected))}")
      yield held

  def keepEdit(self, held, changes, reason):
    reason = " ".join(reason.split())
    if not reason:
      raise HistoryError("an edit needs its reason in one line")
    changes = {name: content for name, content in changes.items() if held.files.get(name) != content}
    if not changes:
      raise HistoryError("the edit changes nothing")
    for name in changes:
      if not self.isOwn(name):
        raise HistoryError(f"{name} is not one of the project's files ({', '.join(self.project.patterns)})")
    files = {name: content for name, content in {**held.files, **changes}.items() if content is not None}
    self.project.check(files)
    tip, pendingPath = self.store.tip(), self.store.path(pendingName)
    pending = {"from": tip, "to": None, "reason": reason}
    replaceFile(pendingPath, json.dumps(pending).encode())
    blobs = {name: blob for name, blob in held.blobs.items() if name in files}
    for name, content in changes.items():
      if content is not None:
        blobs[name] = self.store.keep("blob", content)
    number = self.numberOf(tip) + 1
    commit = self.store.keepCommit(self.store.keepTree(blobs), tip, f"{reason}\n\nedit {number}")
    replaceFile(pendingPath, json.dumps({**pending, "to": commit}).encode())
    for name, content in changes.items():
      self.writeFile(name, content)
    self.store.moveTip(commit, tip)
    whileHeldOpen(lambda: os.remove(pendingPath), pendingPath)
    held.files, held.blobs = files, blobs
    return number

  def entries(self, limit=None, thing=None):
    """The edits, newest first."""
    self.settle()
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
      commit, time, message, names = text.split(fieldMark)
      reason, number = messageForm.match(message).groups()
      touched = {line.split("\t", 1)[1]: kinds[line[0]] for line in names.strip().splitlines()}
      entries.append(Entry(int(number), reason, time, touched, points.get(commit, [])))
    return entries

  def commitOf(self, where):
    """The commit of an edit's number or a named point."""
    if isinstance(where, str):
      points = self.store.points()
      if where not in points:
        raise HistoryError(f"no point is named {where!r}; the points are {', '.join(points) or 'none yet'}")
      return points[where]
    tip = self.store.tip()
    newest = self.numberOf(tip)
    if not 1 <= where <= newest:
      raise HistoryError(f"edit {where} is not in the history, which runs from 1 to {newest}")
    return self.store.git("rev-parse", f"{tip}~{newest - where}").decode().strip()

  def filesAt(self, where, thing=None):
    self.settle()
    return self.store.filesOf(self.commitOf(where), thing)

  def difference(self, before, after, thing=None):
    """What differs between two states, as {path: [(place, before, after)]}."""
    self.settle()
    return self.changesBetween(before, after, thing)

  def changesBetween(self, before, after, thing):
    old, new = (self.store.filesOf(self.commitOf(where), thing) for where in (before, after))
    return {name: differences(self.valueOf(name, old), self.valueOf(name, new), self.project.identityFields)
      for name in sorted({*old, *new}) if old.get(name) != new.get(name)}

  def valueOf(self, name, files):
    """A JSON file as its value, and any other file as one single value, its text."""
    if name not in files:
      return missing
    return json.loads(files[name]) if name.endswith(".json") else files[name].decode()

  def takeBack(self, where, thing=None, reason=None):
    """Brings the whole project, or one file of it, back to how it was at an edit or a named point."""
    with self.editing() as held:
      old = self.store.filesOf(self.commitOf(where), thing)
      if thing is not None and thing not in old and thing not in held.files:
        raise HistoryError(f"{thing} is neither in the project now nor at {where}")
      changes = {name: old.get(name) for name in ({thing} if thing else {*old, *held.files})}
      point = where if isinstance(where, str) else f"edit {where}"
      return self.applyBack(held, changes, reason or f"take back {thing or 'the project'} to {point}",
        self.numberOf(self.commitOf(where)))

  def applyBack(self, held, changes, reason, after):
    try:
      return held.apply(changes, reason)
    except Depended as error:
      later = self.tell(entry for entry in self.laterThan(after) if set(entry.touched) & set(error.things))
      raise HistoryError(f"{error}; {', '.join(error.things)} need it, {later or 'unchanged since'}. Change those "
        "first, or take back the later edits with it") from error

  def undo(self, edits, reason=None):
    """Takes back single edits and leaves the later ones standing. Where a later edit changed the same place, both
    are named and nothing is done."""
    if not edits or len(set(edits)) != len(edits):
      raise HistoryError(f"undo takes the numbers of one or more different edits, got {edits}")
    with self.editing() as held:
      files, reasons = dict(held.files), []
      for edit in sorted(edits, reverse=True):
        if edit == 1:
          raise HistoryError("edit 1 is how the project began and cannot be taken back")
        entry = self.logged(self.commitOf(edit), 1)[0]
        reasons.insert(0, f"take back edit {edit} ({entry.reason})")
        before, after = self.store.filesOf(self.commitOf(edit - 1)), self.store.filesOf(self.commitOf(edit))
        for name in entry.touched:
          files = self.carriedBack(edit, name, before, after, files)
      changes = {name: files.get(name) for name in {*files, *held.files}}
      return self.applyBack(held, changes, reason or "; ".join(reasons), min(edits))

  def carriedBack(self, edit, name, before, after, now):
    old, new, current = (self.valueOf(name, files) for files in (after, before, now))
    try:
      result = carried(old, new, current, self.project.identityFields)
    except Overlap as overlap:
      later = [entry for entry in self.laterThan(edit) if name in entry.touched
        and self.crosses(self.changesBetween(entry.edit - 1, entry.edit, name)[name], overlap.places)]
      raise HistoryError(f"edit {edit} changed {name} at {overlap}, which later edits changed too: {self.tell(later)}. "
        f"Undo them together ({[edit, *(entry.edit for entry in later)]}), or set those places by a new "
        "edit") from overlap
    if result is missing:
      return {path: content for path, content in now.items() if path != name}
    return {**now, name: self.project.writeJSON(result) if name.endswith(".json") else result.encode()}

  def crosses(self, found, places):
    return any(f"{place}.".startswith(f"{changed}.") or f"{changed}.".startswith(f"{place}.") or "" in (place, changed)
      for changed, _, _ in found for place in places)

  def laterThan(self, edit):
    return self.logged(f"{self.commitOf(edit)}..refs/heads/history")[::-1]

  def tell(self, entries):
    return "; ".join(f"edit {entry.edit}, {entry.reason}" for entry in entries)

  def namePoint(self, name, where=None):
    if not pointName.match(name):
      raise HistoryError(f"a point's name is letters, digits, hyphens and underscores, at most 64, got {name!r}")
    with self.held():
      if name in self.store.points():
        raise HistoryError(f"a point is already named {name}, at edit {self.numberOf(self.commitOf(name))}")
      commit = self.store.tip() if where is None else self.commitOf(where)
      self.store.point(name, commit)
      return self.numberOf(commit)


class IdlePacker:
  """Packs the histories that were edited once no call has come for a while. The log is told; no call waits."""

  def __init__(self, log):
    self.log, self.guard, self.timer, self.histories = log, threading.Lock(), None, {}

  def edited(self, history):
    with self.guard:
      self.histories[history.store.folder] = history
      if self.timer is not None:
        self.timer.cancel()
      self.timer = threading.Timer(idleSeconds, self.pack)
      self.timer.daemon = True
      self.timer.start()

  def pack(self):
    with self.guard:
      histories, self.histories = self.histories, {}
    for history in histories.values():
      try:
        count = history.store.looseCount()
        if count >= looseWorthPacking:
          history.store.pack()
          self.log.info("packed %d loose objects of one history", count)
      except (HistoryError, OSError) as error:
        self.log.warning("a history stays unpacked and works as before: %s", error)
