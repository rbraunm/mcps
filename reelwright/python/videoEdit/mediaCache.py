"""What this machine has found out about media files, kept outside every project: which content (SHA-256) the file
at a path held when it had a given size and modified time, and the frame times measured from a content. A project's
files hold only what is true on every machine; a file's place and its modified time are true on one. Every row can be
measured again, so the file may be deleted at any time. Each use opens its own connection, and SQLite's own locking
keeps several threads and several server processes from writing over each other."""
import contextlib
import hashlib
import json
import os
import sqlite3
import zlib

from videoEdit.mediaTools import MediaError

busySeconds = 60
tables = (
  "CREATE TABLE IF NOT EXISTS verifiedFiles (path TEXT PRIMARY KEY, size INTEGER NOT NULL, "
  "modifiedNanoseconds INTEGER NOT NULL, sha256 TEXT NOT NULL)",
  "CREATE TABLE IF NOT EXISTS frameTimes (sha256 TEXT NOT NULL, stream INTEGER NOT NULL, measuredBy TEXT NOT NULL, "
  "frames BLOB NOT NULL, PRIMARY KEY (sha256, stream, measuredBy))")


def stampOf(path):
  """(size, modified time in nanoseconds) of a file."""
  status = os.stat(path)
  return status.st_size, status.st_mtime_ns


def hashOf(path):
  digest = hashlib.sha256()
  with open(path, "rb") as mediaFile:
    while block := mediaFile.read(1 << 20):
      digest.update(block)
  return digest.hexdigest()


class MediaCache:
  def __init__(self, path):
    self.path = path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for table in tables:
      self.run(table, ())

  def run(self, statement, values):
    try:
      with contextlib.closing(sqlite3.connect(self.path, timeout=busySeconds, isolation_level=None)) as connection:
        return connection.execute(statement, values).fetchall()
    except sqlite3.Error as error:
      raise MediaError(f"this machine's media cache {self.path} cannot be used: {error}") from error

  def remember(self, path, stamp, sha256):
    """Records that the file at a path, with this size and modified time, was read whole and has this hash."""
    self.run("INSERT OR REPLACE INTO verifiedFiles VALUES (?, ?, ?, ?)",
      (os.path.normcase(os.path.abspath(path)), stamp[0], stamp[1], sha256))

  def contentOf(self, path):
    """(SHA-256, size) of a file. A file with the size and modified time it had when this machine last read it whole
    is not read again; any other is hashed now, and the answer remembered."""
    stamp = stampOf(path)
    known = self.run("SELECT sha256 FROM verifiedFiles WHERE path = ? AND size = ? AND modifiedNanoseconds = ?",
      (os.path.normcase(os.path.abspath(path)), *stamp))
    if known:
      return known[0][0], stamp[0]
    sha256 = hashOf(path)
    if stampOf(path) != stamp:
      raise MediaError(f"{path} changed while it was being read")
    self.remember(path, stamp, sha256)
    return sha256, stamp[0]

  def frameTimes(self, sha256, stream, measuredBy):
    """What storeFrameTimes kept for a stream of a content, or None."""
    kept = self.run("SELECT frames FROM frameTimes WHERE sha256 = ? AND stream = ? AND measuredBy = ?",
      (sha256, stream, measuredBy))
    if not kept:
      return None
    try:
      return json.loads(zlib.decompress(kept[0][0]))
    except (zlib.error, ValueError) as error:
      raise MediaError(f"this machine's media cache {self.path} holds frame times that cannot be read ({error}); "
        "delete the file, and everything in it is measured again") from error

  def storeFrameTimes(self, sha256, stream, measuredBy, frames):
    self.run("INSERT OR REPLACE INTO frameTimes VALUES (?, ?, ?, ?)",
      (sha256, stream, measuredBy, zlib.compress(json.dumps(frames).encode("ascii"))))
