"""A bare git repository written without git: blobs, trees, commits and refs are files of a stated form, and starting
git for each of them would take longer than the edit. Git itself reads, checks and packs what is written here."""
import hashlib
import os
import shutil
import subprocess
import time
import zlib

from projectHistory.folderLock import HistoryError

tipRef = "refs/heads/history"
pointsFolder = "refs/tags"
heldOpenSeconds = 10
pollSeconds = 0.02
configuration = "[core]\n\trepositoryformatversion = 0\n\tfilemode = false\n\tbare = true\n[gc]\n\tauto = 0\n"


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
  with open(partial, "wb") as file:
    file.write(content)
  whileHeldOpen(lambda: os.replace(partial, path), path)


def objectID(kind, content):
  return hashlib.sha1(f"{kind} {len(content)}\0".encode() + content).hexdigest()


class GitStore:
  def __init__(self, folder, author):
    self.folder, self.author = folder, author
    self.program = shutil.which("git")
    if self.program is None:
      raise HistoryError("git is not on the PATH; a project's history is read with it")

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

  def loosePath(self, name):
    return self.path("objects", name[:2], name[2:])

  def keep(self, kind, content):
    name = objectID(kind, content)
    path = self.loosePath(name)
    if not os.path.exists(path):
      os.makedirs(os.path.dirname(path), exist_ok=True)
      replaceFile(path, zlib.compress(f"{kind} {len(content)}\0".encode() + content, 1))
    return name

  def read(self, kind, name):
    """An object where it lies: a file of its own, or in a pack, which only git reads and which takes a git start."""
    try:
      with open(self.loosePath(name), "rb") as file:
        head, content = zlib.decompress(file.read()).split(b"\0", 1)
    except FileNotFoundError:
      return self.git("cat-file", kind, name)
    if head != f"{kind} {len(content)}".encode() or objectID(kind, content) != name:
      raise HistoryError(f"object {name} of the history is not the {kind} its name says")
    return content

  def keepTree(self, blobs):
    """The tree of files given as {path: blob}, with a tree for each folder of the paths."""
    entries, folders = [], {}
    for path, blob in blobs.items():
      folder, separator, rest = path.partition("/")
      if separator:
        folders.setdefault(folder, {})[rest] = blob
      else:
        entries.append((path, path, "100644", blob))
    for folder, inside in folders.items():
      # Git orders a folder among the files as if its name ended in a slash.
      entries.append((folder + "/", folder, "40000", self.keepTree(inside)))
    entries.sort(key=lambda entry: entry[0].encode())
    return self.keep("tree", b"".join(f"{mode} {name}".encode() + b"\0" + bytes.fromhex(blob)
      for _, name, mode, blob in entries))

  def blobsOfTree(self, tree, prefix=""):
    content, blobs = self.read("tree", tree), {}
    while content:
      head, content = content.split(b"\0", 1)
      name, content = content[:20].hex(), content[20:]
      mode, path = head.decode().split(" ", 1)
      if mode == "40000":
        blobs.update(self.blobsOfTree(name, f"{prefix}{path}/"))
      else:
        blobs[prefix + path] = name
    return blobs

  def keepCommit(self, tree, parent, message):
    who = f"{self.author} <{self.author}@localhost> {int(time.time())} +0000"
    parentLine = f"parent {parent}\n" if parent else ""
    return self.keep("commit", f"tree {tree}\n{parentLine}author {who}\ncommitter {who}\n\n{message}\n".encode())

  def commit(self, commit):
    head, message = self.read("commit", commit).decode().split("\n\n", 1)
    return {"tree": head.split("\n", 1)[0].removeprefix("tree "), "message": message}

  def tip(self):
    try:
      with open(self.path(tipRef), encoding="ascii") as file:
        return file.read().strip()
    except FileNotFoundError:
      return None

  def moveTip(self, commit, expected):
    if self.tip() != expected:
      raise HistoryError(f"the history moved from {expected} to {self.tip()} while the project was locked: something "
        "other than these tools wrote to it")
    replaceFile(self.path(tipRef), f"{commit}\n".encode())

  def point(self, name, commit):
    with open(self.path(pointsFolder, name), "x", newline="\n", encoding="ascii") as file:
      file.write(f"{commit}\n")

  def points(self):
    """The commit of each named point."""
    points = {}
    for name in sorted(os.listdir(self.path(pointsFolder))):
      with open(self.path(pointsFolder, name), encoding="ascii") as file:
        points[name] = file.read().strip()
    return points

  def git(self, *arguments, given=None, lowPriority=False):
    quiet = {**{name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")},
      "GIT_DIR": self.folder, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0"}
    flags = subprocess.CREATE_NO_WINDOW | (subprocess.BELOW_NORMAL_PRIORITY_CLASS if lowPriority else 0)
    result = subprocess.run([self.program, *arguments], input=given, stdin=subprocess.DEVNULL if given is None else None,
      capture_output=True, env=quiet, creationflags=flags)
    if result.returncode:
      raise HistoryError(f"git {arguments[0]} failed on the project's history: "
        f"{result.stderr.decode(errors='replace').strip()}")
    return result.stdout

  def filesOf(self, commit, only=None):
    """The content of a commit's files, as {path: bytes}; only narrows it to one path, which may not be there."""
    listed = self.git("ls-tree", "-r", "-z", "--full-tree", commit, *(["--", only] if only else []))
    blobs = {}
    for line in filter(None, listed.decode().split("\0")):
      head, path = line.split("\t", 1)
      blobs[path] = head.split(" ")[2]
    if not blobs:
      return {}
    answer, files = self.git("cat-file", "--batch", given="".join(f"{blob}\n" for blob in blobs.values()).encode()), {}
    for path in blobs:
      head, answer = answer.split(b"\n", 1)
      size = int(head.split(b" ")[2])
      files[path], answer = answer[:size], answer[size + 1:]
    return files

  def looseCount(self):
    return sum(len(os.listdir(self.path("objects", folder))) for folder in os.listdir(self.path("objects"))
      if len(folder) == 2)

  def pack(self):
    self.git("repack", "-a", "-d", "-q", lowPriority=True)
