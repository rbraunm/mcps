import logging
import os
import uuid
from pathlib import Path

log = logging.getLogger(__name__)


def temporaryPathFor(path):
  return path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex}")


def writeAtomically(path, data):
  temporaryPath = temporaryPathFor(path)
  try:
    temporaryPath.write_bytes(data)
    os.replace(temporaryPath, path)
  finally:
    temporaryPath.unlink(missing_ok=True)


def requireSourceFile(text, role):
  path = Path(text)
  if not path.is_absolute():
    raise ValueError(f"{role} path {str(text)!r} must be absolute")
  if path.is_dir():
    raise ValueError(f"{role} {path} is a folder, not a file")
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


def writeDestinations(paths, data, overwrite):
  """Every file is written beside its destination before any is renamed into place, so a failed write changes none."""
  existing = {path for path in paths if path.exists()}
  temporaryPaths = [temporaryPathFor(path) for path in paths]
  try:
    for temporaryPath in temporaryPaths:
      temporaryPath.write_bytes(data)
    for temporaryPath, path in zip(temporaryPaths, paths):
      if overwrite:
        os.replace(temporaryPath, path)
      else:
        try:
          # On Windows os.rename refuses an existing file, so one that appeared since checkDestination is kept.
          os.rename(temporaryPath, path)
        except FileExistsError:
          raise ValueError(f"destination {path} exists; pass overwrite=true to replace it") from None
      if path in existing:
        log.warning("replaced %s (%s bytes)", path, len(data))
      else:
        log.info("wrote %s (%s bytes)", path, len(data))
  finally:
    for temporaryPath in temporaryPaths:
      temporaryPath.unlink(missing_ok=True)
