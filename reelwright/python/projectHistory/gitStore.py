"""A private bare git repository that nobody works in: the worker writes many edits to it in one go, and git reads,
checks and packs it."""
import contextlib
import os
import shutil
import subprocess
import time

from projectHistory.folderLock import HistoryError

tipRef = "refs/heads/history"
pointsFolder = "refs/tags"
heldOpenSeconds = 10
pollSeconds = 0.002
packsWorthJoining = 24
# Every gathering is one pack of its own, held by the device before the journal lets go of what is in it.
configuration = ("[core]\n\trepositoryformatversion = 0\n\tfilemode = false\n\tbare = true\n\tfsync = all\n"
  "[gc]\n\tauto = 0\n[fastimport]\n\tunpackLimit = 1\n")


def whileHeldOpen(action, path):
  """Windows refuses to replace a file that a virus scanner or an editor has open; that passes."""
  deadline = time.monotonic() + heldOpenSeconds
  while True:
    try:
      return action()
    except PermissionError as error:
      if time.monotonic() >= deadline:
        raise HistoryError(f"{path} stayed held open by another program for {heldOpenSeconds} seconds: "
          f"{error}") from error
      time.sleep(pollSeconds)


def replaceFile(path, content):
  partial = path + ".partial"
  with open(partial, "wb", buffering=0) as file:
    file.write(content)
  whileHeldOpen(lambda: os.replace(partial, path), path)


class GitStore:
  def __init__(self, folder, author):
    self.folder, self.author = folder, author
    self.program = shutil.which("git")
    if self.program is None:
      raise HistoryError("git is not on the PATH; a project's history is kept with it")

  def exists(self):
    return os.path.isfile(self.path("HEAD"))

  def path(self, *parts):
    return os.path.join(self.folder, *parts)

  def create(self):
    for name in ("objects", "refs/heads", pointsFolder):
      os.makedirs(self.path(name), exist_ok=True)
    replaceFile(self.path(".gitignore"), b"*\n")
    replaceFile(self.path("config"), configuration.encode())
    # A repository is one once it has its HEAD, so a creation stopped before this line is simply begun again.
    replaceFile(self.path("HEAD"), f"ref: {tipRef}\n".encode())

  def line(self, name):
    """The one line of a small file of the repository, or None when it is not there."""
    def read():
      with open(self.path(name), encoding="ascii") as file:
        return file.read().strip()
    try:
      return whileHeldOpen(read, name)
    except FileNotFoundError:
      return None

  def tip(self):
    return self.line(tipRef)

  def point(self, name, commit):
    with open(self.path(pointsFolder, name), "x", newline="\n", encoding="ascii") as file:
      file.write(f"{commit}\n")

  def points(self):
    """The commit of each named point."""
    return {name: self.line(f"{pointsFolder}/{name}") for name in sorted(os.listdir(self.path(pointsFolder)))}

  def environment(self):
    return {**{name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")},
      "GIT_DIR": self.folder, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0"}

  def git(self, *arguments, given=None):
    # Below normal, not idle: on a busy machine an idle process never gets a turn.
    result = subprocess.run([self.program, *arguments], input=given, stdin=subprocess.DEVNULL if given is None else None,
      capture_output=True, env=self.environment(), creationflags=subprocess.CREATE_NO_WINDOW
      | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    if result.returncode:
      raise HistoryError(f"git {arguments[0]} failed on the project's history: "
        f"{result.stderr.decode(errors='replace').strip()}")
    return result.stdout

  def importRecords(self, records, parent):
    """Adds a commit for each record after the parent and then moves the tip, all in one git process. Git refuses to
    move a tip that is not the parent's any more."""
    pieces = []
    for record in records:
      message = f"{record.reason}\n\nedit {record.edit}\n".encode()
      pieces.append(f"commit {tipRef}\ncommitter {self.author} <{self.author}@localhost> {record.time} +0000\ndata "
        f"{len(message)}\n".encode() + message + b"\n")
      if parent is not None:
        pieces.append(f"from {parent}\n".encode())
        parent = None
      for name, content in record.files.items():
        pieces.append(f"D {name}\n".encode() if content is None else f"M 100644 inline {name}\ndata {len(content)}\n"
          .encode() + content + b"\n")
    self.git("fast-import", "--quiet", "--done", given=b"".join([*pieces, b"done\n"]))
    return self.tip()

  @contextlib.contextmanager
  def reader(self):
    """Reads any number of objects by name through one git process: gives (object ID, content), or None."""
    process = subprocess.Popen([self.program, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
      stderr=subprocess.DEVNULL, env=self.environment(), creationflags=subprocess.CREATE_NO_WINDOW)

    def read(name):
      process.stdin.write(f"{name}\n".encode())
      process.stdin.flush()
      head = process.stdout.readline().split()
      if head[-1:] == [b"missing"]:
        return None
      if len(head) != 3:
        raise HistoryError(f"git could not read {name} from the project's history")
      content = process.stdout.read(int(head[2]))
      process.stdout.read(1)
      return head[0].decode(), content
    try:
      yield read
    finally:
      process.stdin.close()
      process.stdout.close()
      process.wait()

  def blobsOf(self, commit):
    listed = self.git("ls-tree", "-r", "-z", "--full-tree", commit).decode()
    return {line.split("\t", 1)[1]: line.split("\t", 1)[0].split(" ")[2] for line in listed.split("\0") if line}

  def blobsChanged(self, before, after):
    """The blob each file that differs between two commits has in the later one; None where it is gone."""
    fields = self.git("diff-tree", "-r", "-z", "--no-renames", before, after).decode().split("\0")
    return {name: None if head.split(" ")[4] == "D" else head.split(" ")[3]
      for head, name in zip(fields[::2], fields[1::2])}

  def packCount(self):
    folder = self.path("objects", "pack")
    return sum(name.endswith(".pack") for name in os.listdir(folder)) if os.path.isdir(folder) else 0

  def joinPacks(self):
    self.git("repack", "-a", "-d", "-q")
