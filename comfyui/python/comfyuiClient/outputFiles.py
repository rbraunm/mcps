import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


def writeAtomically(path, data):
  temporaryPath = path.with_name(f"{path.name}.tmp-{os.getpid()}")
  temporaryPath.write_bytes(data)
  os.replace(temporaryPath, path)


def requireSourceFile(text, role):
  path = Path(text)
  if not path.is_absolute():
    raise ValueError(f"{role} path {str(text)!r} must be absolute")
  if not path.is_file():
    raise ValueError(f"{role} {path} does not exist")
  return path


def checkDestination(text, suffixes, overwrite):
  """An absolute destination with one of suffixes in an existing folder; an existing file only with overwrite."""
  path = Path(text)
  if not path.is_absolute():
    raise ValueError(f"destination path {str(text)!r} must be absolute")
  if path.suffix.lower() not in suffixes:
    raise ValueError(f"destination {path} must end in {', '.join(suffixes)}")
  if not path.parent.is_dir():
    raise ValueError(f"destination folder {path.parent} does not exist; folders are never created")
  if path.is_dir():
    raise ValueError(f"destination {path} is a folder")
  if path.exists() and not overwrite:
    raise ValueError(f"destination {path} exists; pass overwrite=true to replace it")
  return path


def requireDistinct(paths):
  keys = [os.path.normcase(os.path.abspath(path)) for path in paths]
  if len(set(keys)) != len(keys):
    raise ValueError(f"destinations {[str(path) for path in paths]} name the same file more than once")


def writeDestination(path, data):
  if path.exists():
    log.warning("replacing %s", path)
  writeAtomically(path, data)
  log.info("wrote %s (%s bytes)", path, len(data))
