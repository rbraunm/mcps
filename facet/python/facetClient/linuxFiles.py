"""File transfer with Linux hosts: SFTP as Claude's account, or through sudo as root."""
import logging
import os
import secrets
import shlex
import stat

log = logging.getLogger(__name__)
uploadsFolder = ".facet/uploads"
sudoTimeoutSeconds = 300
sudoPutScript = """
target=$(readlink -f -- "$2") || { echo "the folder holding $2 does not exist" >&2; exit 22; }
if [ -d "$target" ]; then echo "$2 is a folder" >&2; exit 21; fi
if [ -e "$target" ] && [ "$3" != overwrite ]; then echo "$2 exists; pass overwrite to replace it" >&2; exit 20; fi
temporary=$(mktemp "$target.facet-XXXXXX") || exit 24
if [ -e "$target" ]; then
  chown --reference="$target" -- "$temporary" && chmod --reference="$target" -- "$temporary"
else
  chmod 644 -- "$temporary"
fi && cat -- "$1" > "$temporary" || { rm -f -- "$temporary"; exit 25; }
written=$(stat -c %s -- "$temporary")
if [ "$written" != "$4" ]; then
  echo "the copy of $2 is $written bytes, not $4" >&2; rm -f -- "$temporary"; exit 26
fi
mv -f -- "$temporary" "$target" || { rm -f -- "$temporary"; exit 25; }
"""


class FileTransferError(Exception):
  pass


def remoteAbsolutePath(remotePath, homeDirectory):
  """remotePath made absolute: kept when absolute, otherwise relative to Claude's home (~/ allowed)."""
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
  """Runs writeTo(openFile) on a temporary file beside localPath and moves it into place; returns its size."""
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
  """'file', 'folder', 'other', or None when nothing is there, as Claude's account sees it (links followed)."""
  try:
    mode = sftp.stat(path).st_mode
  except FileNotFoundError:
    return None
  if stat.S_ISDIR(mode):
    return "folder"
  return "file" if stat.S_ISREG(mode) else "other"


def decoded(errors):
  return errors.decode("utf-8", errors="replace").strip()


def checkReceived(received, expectedSize, remotePath):
  if received != expectedSize:
    raise FileTransferError(f"{remotePath} was {expectedSize} bytes but {received} arrived; it may have changed "
      "during the transfer")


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

      def download(localFile):
        try:
          sftp.getfo(remotePath, localFile)
        except PermissionError as error:
          raise FileTransferError(f"Claude's account cannot read {remotePath} on {hostName} (sudo reads it as "
            "root)") from error
        checkReceived(localFile.tell(), expectedSize, remotePath)

      size = writeLocalFile(localPath, overwrite, download)
  log.info("got %d bytes from %s", size, hostName)
  return {"host": hostName, "remotePath": remotePath, "localPath": localPath, "bytes": size}


def readThroughSudo(connection, remotePath, localFile):
  hostName = connection.host.name
  quotedPath = shlex.quote(remotePath)
  exitCode, output, errors = connection.execute(f"sudo -n stat -L -c '%F|%s' -- {quotedPath}")
  if exitCode != 0:
    raise FileTransferError(f"{remotePath} on {hostName} cannot be read as root: {decoded(errors)}")
  kind, sizeText = output.decode("utf-8").strip().rsplit("|", 1)
  if kind not in ("regular file", "regular empty file"):
    raise FileTransferError(f"{remotePath} on {hostName} is a {kind}, not a file")
  exitCode, errors = connection.streamCommand(f"sudo -n cat -- {quotedPath}", localFile.write,
    timeoutSeconds=sudoTimeoutSeconds)
  if exitCode != 0:
    raise FileTransferError(f"reading {remotePath} on {hostName} as root failed (exit {exitCode}): {decoded(errors)}")
  checkReceived(localFile.tell(), int(sizeText), remotePath)


def putFile(connection, localPath, remotePath, overwrite, useSudo):
  localPath = checkedLocalPath(localPath)
  if not os.path.isfile(localPath):
    raise FileTransferError(f"{localPath} is not a file")
  if not os.access(localPath, os.R_OK):
    raise FileTransferError(f"{localPath} cannot be read on this workstation")
  size = os.path.getsize(localPath)
  hostName = connection.host.name
  with connection.sftp() as sftp:
    homeDirectory = sftp.normalize(".")
    remotePath = remoteAbsolutePath(remotePath, homeDirectory)
    if useSudo:
      putThroughSudo(connection, sftp, homeDirectory, localPath, remotePath, overwrite, size)
    else:
      putAsClaude(sftp, hostName, localPath, remotePath, overwrite)
  log.info("put %d bytes on %s", size, hostName)
  return {"host": hostName, "remotePath": remotePath, "localPath": localPath, "bytes": size}


def putAsClaude(sftp, hostName, localPath, remotePath, overwrite):
  """Uploads beside the target and renames it into place, keeping an existing file's mode."""
  kind = remoteKind(sftp, remotePath)
  if kind is not None and kind != "file":
    raise FileTransferError(f"{remotePath} on {hostName} is a {kind}")
  if kind == "file" and not overwrite:
    raise FileTransferError(f"{remotePath} exists on {hostName}; pass overwrite to replace it")
  targetPath = sftp.normalize(remotePath) if kind == "file" else remotePath
  temporaryPath = f"{targetPath}.facet-{secrets.token_hex(4)}"
  try:
    sftp.put(localPath, temporaryPath, confirm=True)
    if kind == "file":
      sftp.chmod(temporaryPath, stat.S_IMODE(sftp.stat(targetPath).st_mode))
    sftp.posix_rename(temporaryPath, targetPath)
  except FileNotFoundError as error:
    raise FileTransferError(f"the folder {os.path.dirname(targetPath)} does not exist on {hostName}") from error
  except PermissionError as error:
    raise FileTransferError(f"Claude's account cannot write {remotePath} on {hostName} (sudo writes it as "
      "root)") from error
  finally:
    if remoteKind(sftp, temporaryPath):
      sftp.remove(temporaryPath)


def putThroughSudo(connection, sftp, homeDirectory, localPath, remotePath, overwrite, size):
  """Uploads to Claude's uploads folder, then root moves a copy into place beside the target."""
  uploadsDirectory = f"{homeDirectory}/{uploadsFolder}"
  exitCode, _, errors = connection.execute(f"mkdir -p -m 700 {shlex.quote(uploadsDirectory)}")
  if exitCode != 0:
    raise FileTransferError(f"cannot create {uploadsDirectory} on {connection.host.name}: {decoded(errors)}")
  stagedPath = f"{uploadsDirectory}/{secrets.token_hex(8)}"
  try:
    sftp.put(localPath, stagedPath, confirm=True)
    command = (f"sudo -n sh -c {shlex.quote(sudoPutScript)} facet {shlex.quote(stagedPath)} {shlex.quote(remotePath)} "
      + ("overwrite" if overwrite else "keep") + f" {size}")
    exitCode, _, errors = connection.execute(command, timeoutSeconds=sudoTimeoutSeconds)
    if exitCode != 0:
      raise FileTransferError(f"writing {remotePath} on {connection.host.name} as root failed (exit {exitCode}): "
        + decoded(errors))
  finally:
    if remoteKind(sftp, stagedPath):
      sftp.remove(stagedPath)
