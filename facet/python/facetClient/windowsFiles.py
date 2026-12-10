"""File transfer with Windows hosts over WinRM, in base64 chunks passed as script parameters."""
import base64
import json
import logging
import os
import re
import secrets

from facetClient.linuxFiles import FileTransferError, checkedLocalPath, checkReceived, writeLocalFile
from facetClient.sshConnection import ConnectionFailure
from facetClient.winrmConnection import WindowsCommandError

chunkBytes = 262144
drivePathPattern = re.compile(r"^[A-Za-z]:[\\/]")
log = logging.getLogger(__name__)

# Sizes and offsets travel as strings: pypsrp tags every Python int as a 32-bit integer, which fails past 2 GiB.
describeScript = r"""param([string]$path)
$ErrorActionPreference = 'Stop'
$full = if ([System.IO.Path]::IsPathRooted($path)) { $path } else { Join-Path $HOME $path }
if (-not (Test-Path -LiteralPath $full)) {
  $folder = Split-Path -Parent $full
  return (ConvertTo-Json -Compress @{ path = $full; kind = 'missing'; folderExists = (Test-Path -LiteralPath $folder -PathType Container) })
}
$item = Get-Item -LiteralPath $full -Force
for ($hops = 0; $item.LinkType -eq 'SymbolicLink'; $hops++) {
  if ($hops -ge 8) { throw "${path}: more than 8 symbolic links" }
  $target = @($item.Target)[0]
  if (-not [System.IO.Path]::IsPathRooted($target)) { $target = Join-Path (Split-Path -Parent $item.FullName) $target }
  $item = Get-Item -LiteralPath $target -Force
}
$kind = if ($item.PSIsContainer) { 'folder' } else { 'file' }
ConvertTo-Json -Compress @{ path = $item.FullName; kind = $kind; size = $(if ($kind -eq 'file') { [string]$item.Length } else { '0' });
  lastWrite = $item.LastWriteTimeUtc.Ticks.ToString(); folderExists = $true }
"""

readChunkScript = r"""param([string]$path, [string]$offset, [string]$length)
$ErrorActionPreference = 'Stop'
$stream = [System.IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
try {
  $buffer = New-Object byte[] ([int]$length)
  $stream.Seek([long]$offset, 'Begin') | Out-Null
  $read = $stream.Read($buffer, 0, [int]$length)
  [System.Convert]::ToBase64String($buffer, 0, $read)
} finally {
  $stream.Close()
}
"""

createScript = r"""param([string]$path)
$ErrorActionPreference = 'Stop'
[System.IO.File]::WriteAllBytes($path, [byte[]]@())
"""

appendChunkScript = r"""param([string]$path, [string]$data)
$ErrorActionPreference = 'Stop'
$bytes = [System.Convert]::FromBase64String($data)
$stream = [System.IO.File]::Open($path, 'Append', 'Write', 'None')
try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Close() }
"""

placeScript = r"""param([string]$temporary, [string]$target, [string]$size, [string]$overwrite)
$ErrorActionPreference = 'Stop'
$written = (Get-Item -LiteralPath $temporary).Length
if ($written -ne [long]$size) { throw "the copy of $target is $written bytes, not $size" }
if (Test-Path -LiteralPath $target) {
  if ($overwrite -ne 'overwrite') { throw "$target exists; pass overwrite to replace it" }
  [System.IO.File]::Replace($temporary, $target, [System.Management.Automation.Language.NullString]::Value)
} else {
  Move-Item -LiteralPath $temporary -Destination $target
}
"""

removeScript = r"""param([string]$path)
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $path) { Remove-Item -Force -LiteralPath $path }
"""


def checkedRemotePath(remotePath):
  """A drive path, or one relative to Claude's profile folder (~\\ or ~/ allowed); UNC paths cannot work over WinRM."""
  if remotePath.startswith("~\\") or remotePath.startswith("~/"):
    relative = remotePath[2:]
    if not relative or relative.startswith(("\\", "/")) or ":" in relative:
      raise FileTransferError(f"{remotePath}: after ~\\ give a path inside Claude's profile folder")
    return relative
  if not remotePath or remotePath == "~":
    raise FileTransferError("remotePath must name a file")
  if remotePath.startswith("\\\\") or remotePath.startswith("//"):
    raise FileTransferError(f"{remotePath}: a WinRM session cannot reach another machine's share (no second hop)")
  if remotePath.startswith("~"):
    raise FileTransferError(f"{remotePath}: only ~\\ (Claude's profile folder) is understood, not another user's ~")
  if remotePath.startswith(("\\", "/")) or (":" in remotePath and not drivePathPattern.match(remotePath)):
    raise FileTransferError(f"{remotePath}: give a drive path such as C:\\path, or one relative to Claude's profile")
  return remotePath


def describe(connection, remotePath):
  """The file remotePath names, following symbolic links: path, kind, size, and lastWrite."""
  return json.loads(connection.runScript(describeScript, {"path": checkedRemotePath(remotePath)}))


def getFile(connection, remotePath, localPath, overwrite):
  localPath = checkedLocalPath(localPath)
  hostName = connection.host.name
  remote = describe(connection, remotePath)
  if remote["kind"] != "file":
    raise FileTransferError(f"{remote['path']} on {hostName} is " + ("missing" if remote["kind"] == "missing"
      else f"a {remote['kind']}, not a file"))
  size = int(remote["size"])

  def download(localFile):
    for offset in range(0, size, chunkBytes):
      length = min(chunkBytes, size - offset)
      localFile.write(base64.b64decode(connection.runScript(readChunkScript,
        {"path": remote["path"], "offset": str(offset), "length": str(length)})))
    checkReceived(localFile.tell(), size, remote["path"])
    after = describe(connection, remote["path"])
    if after["size"] != remote["size"] or after["lastWrite"] != remote["lastWrite"]:
      raise FileTransferError(f"{remote['path']} on {hostName} changed during the transfer")

  received = writeLocalFile(localPath, overwrite, download)
  log.info("got %d bytes from %s", received, hostName)
  return {"host": hostName, "remotePath": remote["path"], "localPath": localPath, "bytes": received}


def putFile(connection, localPath, remotePath, overwrite):
  localPath = checkedLocalPath(localPath)
  if not os.path.isfile(localPath):
    raise FileTransferError(f"{localPath} is not a file")
  hostName = connection.host.name
  remote = describe(connection, remotePath)
  if remote["kind"] == "folder":
    raise FileTransferError(f"{remote['path']} on {hostName} is a folder")
  if remote["kind"] == "file" and not overwrite:
    raise FileTransferError(f"{remote['path']} exists on {hostName}; pass overwrite to replace it")
  if not remote["folderExists"]:
    raise FileTransferError(f"the folder holding {remote['path']} does not exist on {hostName}")
  size = os.path.getsize(localPath)
  temporaryPath = f"{remote['path']}.facet-{secrets.token_hex(4)}"
  try:
    connection.runScript(createScript, {"path": temporaryPath})
    with open(localPath, "rb") as localFile:
      while chunk := localFile.read(chunkBytes):
        connection.runScript(appendChunkScript, {"path": temporaryPath, "data": base64.b64encode(chunk).decode("ascii")})
    connection.runScript(placeScript, {"temporary": temporaryPath, "target": remote["path"], "size": str(size),
      "overwrite": "overwrite" if overwrite else "keep"})
  finally:
    try:
      connection.runScript(removeScript, {"path": temporaryPath})
    except (ConnectionFailure, WindowsCommandError) as error:
      log.warning("could not remove the temporary upload %s on %s: %s", temporaryPath, hostName, error)
  log.info("put %d bytes on %s", size, hostName)
  return {"host": hostName, "remotePath": remote["path"], "localPath": localPath, "bytes": size}
