"""File transfer between the workstation and Linux hosts: SFTP as Claude's account, or through sudo for files that
account cannot read or write."""
import logging
import os
import secrets
import shlex
import stat

log = logging.getLogger(__name__)
uploadsFolder = ".facet/uploads"
sudoTimeoutSeconds = 300


class FileTransferError(Exception):
  pass


def remoteAbsolutePath(remotePath, homeDirectory):
  """remotePath as an absolute path: absolute as given, or relative to Claude's home (with or without ~/)."""
  if not remotePath or remotePath == "~":
    raise FileTransferError("remotePath must name a file")
  if remotePath.startswith("~/"):
    return f"{homeDirectory}/{remotePath[2:]}"
  if remotePath.startswith("~"):
    raise FileTransferError(f"{remotePath}: only ~/ (Claude's home) is understood, not another user's ~")
  if remotePath.startswith("/"):
    return remotePath
  return f"{homeDirectory}/{remotePath}"


def checkedLocalPath(localPath):
  if not os.path.isabs(localPath):
    raise FileTransferError(f"localPath must be absolute, got {localPath!r}")
  return os.path.normpath(localPath)


def writeLocalFile(localPath, overwrite, writeTo):
  """Calls writeTo(openFile) on a temporary file beside localPath, then moves it into place; nothing is left behind
  when writeTo raises. Creates missing parent folders. Returns the bytes written."""
  if os.path.isdir(localPath):
    raise FileTransferError(f"{localPath} is a folder")
  if os.path.exists(localPath) and not overwrite:
    raise FileTransferError(f"{localPath} exists; pass overwrite to replace it")
  os.makedirs(os.path.dirname(localPath), exist_ok=True)
  partialPath = f"{localPath}.facet-{secrets.token_hex(4)}.part"
  try:
    with open(partialPath, "wb") as partialFile:
      writeTo(partialFile)
    size = os.path.getsize(partialPath)
    os.replace(partialPath, localPath)
    return size
  finally:
    if os.path.exists(partialPath):
      os.remove(partialPath)


def remoteKind(sftp, path):
  """'file', 'folder', 'other', or None when nothing is there (as Claude's account sees it)."""
  try:
    mode = sftp.stat(path).st_mode
  except FileNotFoundError:
    return None
  if stat.S_ISDIR(mode):
    return "folder"
  return "file" if stat.S_ISREG(mode) else "other"


def decoded(errors):
  return errors.decode("utf-8", errors="replace").strip()


def getFile(connection, remotePath, localPath, overwrite, useSudo):
  localPath = checkedLocalPath(localPath)
  hostName = connection.host.name
  with connection.sftp() as sftp:
    remotePath = remoteAbsolutePath(remotePath, sftp.normalize("."))
    if useSudo:
      size = writeLocalFile(localPath, overwrite, lambda localFile: readThroughSudo(connection, remotePath, localFile))
    else:
      kind = remoteKind(sftp, remotePath)
      if kind is None:
        raise FileTransferError(f"{remotePath} on {hostName} is missing, or in a folder Claude's account cannot "
          "search (sudo reads it as root)")
      if kind != "file":
        raise FileTransferError(f"{remotePath} on {hostName} is a {kind}, not a file")
      expectedSize = sftp.stat(remotePath).st_size
      try:
        size = writeLocalFile(localPath, overwrite, lambda localFile: sftp.getfo(remotePath, localFile))
      except PermissionError as error:
        raise FileTransferError(f"Claude's account cannot read {remotePath} on {hostName} (sudo reads it as "
          "root)") from error
      if size != expectedSize:
        raise FileTransferError(f"{remotePath} was {expectedSize} bytes but {size} arrived; it may have changed "
          "during the transfer")
  log.info("got %d bytes from %s", size, hostName)
  return {"host": hostName, "remotePath": remotePath, "localPath": localPath, "bytes": size}


def readThroughSudo(connection, remotePath, localFile):
  script = 'if [ -d "$1" ]; then echo "$1 is a folder" >&2; exit 21; fi; exec cat -- "$1"'
  command = f"sudo -n sh -c {shlex.quote(script)} facet {shlex.quote(remotePath)}"
  exitCode, errors = connection.streamCommand(command, localFile.write, timeoutSeconds=sudoTimeoutSeconds)
  if exitCode != 0:
    raise FileTransferError(f"reading {remotePath} on {connection.host.name} as root failed (exit {exitCode}): "
      + decoded(errors))


def putFile(connection, localPath, remotePath, overwrite, useSudo):
  localPath = checkedLocalPath(localPath)
  if not os.path.isfile(localPath):
    raise FileTransferError(f"{localPath} is not a file")
  size = os.path.getsize(localPath)
  hostName = connection.host.name
  with connection.sftp() as sftp:
    homeDirectory = sftp.normalize(".")
    remotePath = remoteAbsolutePath(remotePath, homeDirectory)
    if useSudo:
      putThroughSudo(connection, sftp, homeDirectory, localPath, remotePath, overwrite, size)
    else:
      kind = remoteKind(sftp, remotePath)
      if kind is not None and kind != "file":
        raise FileTransferError(f"{remotePath} on {hostName} is a {kind}")
      if kind == "file" and not overwrite:
        raise FileTransferError(f"{remotePath} exists on {hostName}; pass overwrite to replace it")
      try:
        sftp.put(localPath, remotePath, confirm=True)
      except FileNotFoundError as error:
        raise FileTransferError(f"the folder {os.path.dirname(remotePath)} does not exist on {hostName}") from error
      except PermissionError as error:
        raise FileTransferError(f"Claude's account cannot write {remotePath} on {hostName} (sudo writes it as "
          "root)") from error
  log.info("put %d bytes on %s", size, hostName)
  return {"host": hostName, "remotePath": remotePath, "localPath": localPath, "bytes": size}


def putThroughSudo(connection, sftp, homeDirectory, localPath, remotePath, overwrite, size):
  """Uploads to Claude's uploads folder, then copies into place as root: an existing file keeps its owner and mode,
  a new one is root's with the default mode."""
  uploadsDirectory = f"{homeDirectory}/{uploadsFolder}"
  exitCode, _, errors = connection.execute(f"mkdir -p -m 700 {shlex.quote(uploadsDirectory)}")
  if exitCode != 0:
    raise FileTransferError(f"cannot create {uploadsDirectory} on {connection.host.name}: {decoded(errors)}")
  stagedPath = f"{uploadsDirectory}/{secrets.token_hex(8)}"
  try:
    sftp.put(localPath, stagedPath, confirm=True)
    script = ('if [ -d "$2" ]; then echo "$2 is a folder" >&2; exit 21; fi; '
      'if [ -e "$2" ] && [ "$3" != overwrite ]; then echo "$2 exists; pass overwrite to replace it" >&2; exit 20; fi; '
      'cp -- "$1" "$2" && stat -c %s -- "$2"')
    command = (f"sudo -n sh -c {shlex.quote(script)} facet {shlex.quote(stagedPath)} {shlex.quote(remotePath)} "
      + ("overwrite" if overwrite else "keep"))
    exitCode, output, errors = connection.execute(command, timeoutSeconds=sudoTimeoutSeconds)
    if exitCode != 0:
      raise FileTransferError(f"writing {remotePath} on {connection.host.name} as root failed (exit {exitCode}): "
        + decoded(errors))
    writtenSize = int(output.decode("ascii").strip())
    if writtenSize != size:
      raise FileTransferError(f"{remotePath} on {connection.host.name} is {writtenSize} bytes after the copy, not "
        f"{size}")
  finally:
    if remoteKind(sftp, stagedPath):
      sftp.remove(stagedPath)
