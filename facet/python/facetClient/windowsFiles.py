"""File transfer with Windows hosts over WinRM, in base64 chunks passed as script parameters."""
import base64
import json
import logging
import os
import re
import secrets

from facetClient.linuxFiles import FileTransferError, checkedLocalPath, checkReceived, writeLocalFile

chunkBytes = 262144
drivePathPattern = re.compile(r"^[A-Za-z]:[\\/]")
log = logging.getLogger(__name__)

describeScript = r"""param([string]$path)
$ErrorActionPreference = 'Stop'
if (-not $path) { throw 'no path' }
$full = if ([System.IO.Path]::IsPathRooted($path)) { $path } else { Join-Path $HOME $path }
$item = Get-Item -LiteralPath $full -Force -ErrorAction SilentlyContinue
$kind = if (-not $item) { 'missing' } elseif ($item.PSIsContainer) { 'folder' } else { 'file' }
$size = if ($kind -eq 'file') { $item.Length } else { 0 }
$folder = Split-Path -Parent $full
@{ path = $full; kind = $kind; size = $size; folderExists = (Test-Path -LiteralPath $folder -PathType Container) } |
  ConvertTo-Json -Compress
"""

readChunkScript = r"""param([string]$path, [long]$offset, [int]$length)
$ErrorActionPreference = 'Stop'
$stream = [System.IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
try {
  $buffer = New-Object byte[] $length
  $stream.Seek($offset, 'Begin') | Out-Null
  $read = $stream.Read($buffer, 0, $length)
  [System.Convert]::ToBase64String($buffer, 0, $read)
} finally {
  $stream.Close()
}
"""

appendChunkScript = r"""param([string]$path, [string]$data)
$ErrorActionPreference = 'Stop'
$bytes = [System.Convert]::FromBase64String($data)
$stream = [System.IO.File]::Open($path, 'Append', 'Write', 'None')
try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Close() }
"""

placeScript = r"""param([string]$temporary, [string]$target, [long]$size, [string]$overwrite)
$ErrorActionPreference = 'Stop'
$written = (Get-Item -LiteralPath $temporary).Length
if ($written -ne $size) { throw "the copy of $target is $written bytes, not $size" }
if (Test-Path -LiteralPath $target) {
  if ($overwrite -ne 'overwrite') { throw "$target exists; pass overwrite to replace it" }
  Get-Acl -LiteralPath $target | Set-Acl -LiteralPath $temporary
}
Move-Item -Force -LiteralPath $temporary -Destination $target
"""

createScript = r"""param([string]$path)
$ErrorActionPreference = 'Stop'
[System.IO.File]::WriteAllBytes($path, [byte[]]@())
"""

removeScript = r"""param([string]$path)
if (Test-Path -LiteralPath $path) { Remove-Item -Force -LiteralPath $path }
"""


def checkedRemotePath(remotePath):
  """A drive path, or one relative to Claude's profile folder (~\\ or ~/ allowed); UNC paths cannot work over WinRM."""
  if not remotePath or remotePath in ("~", "~\\", "~/"):
    raise FileTransferError("remotePath must name a file")
  if remotePath.startswith("\\\\") or remotePath.startswith("//"):
    raise FileTransferError(f"{remotePath}: a WinRM session cannot reach another machine's share (no second hop)")
  if remotePath.startswith("~\\") or remotePath.startswith("~/"):
    return remotePath[2:]
  if remotePath.startswith("~"):
    raise FileTransferError(f"{remotePath}: only ~\\ (Claude's profile folder) is understood, not another user's ~")
  if remotePath.startswith(("\\", "/")) or (":" in remotePath and not drivePathPattern.match(remotePath)):
    raise FileTransferError(f"{remotePath}: give a drive path such as C:\\path, or one relative to Claude's profile")
  return remotePath


def describe(connection, remotePath):
  return json.loads(connection.runScript(describeScript, {"path": checkedRemotePath(remotePath)}))


def getFile(connection, remotePath, localPath, overwrite):
  localPath = checkedLocalPath(localPath)
  hostName = connection.host.name
  remote = describe(connection, remotePath)
  if remote["kind"] != "file":
    raise FileTransferError(f"{remote['path']} on {hostName} is " + ("missing" if remote["kind"] == "missing"
      else f"a {remote['kind']}, not a file"))

  def download(localFile):
    for offset in range(0, remote["size"], chunkBytes):
      length = min(chunkBytes, remote["size"] - offset)
      localFile.write(base64.b64decode(connection.runScript(readChunkScript,
        {"path": remote["path"], "offset": offset, "length": length})))
    checkReceived(localFile.tell(), remote["size"], remote["path"])

  size = writeLocalFile(localPath, overwrite, download)
  log.info("got %d bytes from %s", size, hostName)
  return {"host": hostName, "remotePath": remote["path"], "localPath": localPath, "bytes": size}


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
    connection.runScript(placeScript, {"temporary": temporaryPath, "target": remote["path"], "size": size,
      "overwrite": "overwrite" if overwrite else "keep"})
  finally:
    connection.runScript(removeScript, {"path": temporaryPath})
  log.info("put %d bytes on %s", size, hostName)
  return {"host": hostName, "remotePath": remote["path"], "localPath": localPath, "bytes": size}
