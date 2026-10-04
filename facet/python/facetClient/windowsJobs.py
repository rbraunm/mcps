"""Jobs on Windows hosts: entries run in a detached PowerShell under a supervisor that records them in a job folder."""
import base64
import json
import logging
import time

from facetClient.linuxJobs import (EntriesRejected, JobError, jobNamePattern, newJobName, readJob, retentionMinutes,
  validateJobName)

pollSeconds = 1
cancelGraceSeconds = 10
supervisorStartSeconds = 60
log = logging.getLogger(__name__)

recordFunction = r"""
$facetEncoding = New-Object System.Text.UTF8Encoding($false)
function Write-FacetRecord([string]$name, [string]$value) {
  $part = Join-Path $facetJobDirectory "$name.part"
  [System.IO.File]::WriteAllText($part, "$value`n", $facetEncoding)
  Move-Item -Force -LiteralPath $part -Destination (Join-Path $facetJobDirectory $name)
}
"""

# Native programs write stderr straight to the entry's file through the process's standard error handle. Merging
# PowerShell's error stream instead would turn each native stderr line into an error record, and under
# $ErrorActionPreference = 'Stop' the first one would kill the program.
entriesScript = r"""param([string]$facetJobDirectory, [string]$facetHome, [int]$facetEntryCount)
""" + recordFunction + r"""
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class FacetStandardHandle {
  [DllImport("kernel32.dll", SetLastError = true)] public static extern bool SetStdHandle(int which, IntPtr handle);
  [DllImport("kernel32.dll")] public static extern IntPtr GetStdHandle(int which);
  [DllImport("kernel32.dll", SetLastError = true)] public static extern bool SetHandleInformation(IntPtr handle, int mask, int flags);
}
"@
[Console]::OutputEncoding = $facetEncoding
$facetStandardError = [FacetStandardHandle]::GetStdHandle(-12)
function Invoke-FacetEntry([string]$facetEntryPath) {
  do { . $facetEntryPath } while ($false)
}
Set-Location -LiteralPath $facetHome
for ($facetEntry = 1; $facetEntry -le $facetEntryCount; $facetEntry++) {
  $facetOut = New-Object System.IO.StreamWriter((Join-Path $facetJobDirectory "$facetEntry.stdout"), $false, $facetEncoding)
  $facetOut.AutoFlush = $true
  $facetErrorFile = [System.IO.File]::Open((Join-Path $facetJobDirectory "$facetEntry.stderr"), 'Create', 'Write', 'ReadWrite')
  $facetErrorHandle = $facetErrorFile.SafeFileHandle.DangerousGetHandle()
  if (-not [FacetStandardHandle]::SetHandleInformation($facetErrorHandle, 1, 1)) { throw 'SetHandleInformation failed' }
  if (-not [FacetStandardHandle]::SetStdHandle(-12, $facetErrorHandle)) { throw 'SetStdHandle failed' }
  $facetErr = New-Object System.IO.StreamWriter($facetErrorFile, $facetEncoding)
  $facetErr.AutoFlush = $true
  $global:LASTEXITCODE = 0
  $facetThrown = $false
  try {
    . Invoke-FacetEntry (Join-Path $facetJobDirectory "$facetEntry.ps1") 3>&1 4>&1 5>&1 6>&1 | ForEach-Object {
      if ($_ -is [System.Management.Automation.WarningRecord]) {
        $facetErr.WriteLine('WARNING: ' + $_.Message)
      } elseif ($_ -is [System.Management.Automation.VerboseRecord] -or $_ -is [System.Management.Automation.DebugRecord]) {
        $facetErr.WriteLine($_.Message)
      } elseif ($_ -is [System.Management.Automation.InformationRecord]) {
        if ($_.MessageData -is [System.Management.Automation.HostInformationMessage] -and $_.MessageData.NoNewLine) {
          $facetOut.Write($_.ToString())
        } else {
          $facetOut.WriteLine($_.ToString())
        }
      } else {
        $_
      }
    } | Out-String -Stream -Width 4096 | ForEach-Object { $facetOut.WriteLine($_) }
  } catch {
    $facetThrown = $true
    $facetErr.WriteLine(($_ | Out-String -Width 4096).TrimEnd())
  } finally {
    [void][FacetStandardHandle]::SetStdHandle(-12, $facetStandardError)
    $facetOut.Close()
    $facetErr.Close()
  }
  if ($facetThrown) { $facetStatus = 1 } elseif ($LASTEXITCODE) { $facetStatus = $LASTEXITCODE } else { $facetStatus = 0 }
  Write-FacetRecord "$facetEntry.exit" $facetStatus
  if ($facetStatus -ne 0) { exit $facetStatus }
}
exit 0
"""

# The entries process starts with stderr redirected: only then does PowerShell's host write error records to the
# standard error handle, which the entries script points at each entry's file. Anything written outside an entry
# lands in entries.log.
runnerScript = r"""param([string]$facetJobDirectory, [string]$facetHome, [int]$facetEntryCount)
""" + recordFunction + r"""
function Get-FacetTimestamp { (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }
Write-FacetRecord 'pid' $PID
Write-FacetRecord 'started' (Get-FacetTimestamp)
$entriesPath = Join-Path $facetJobDirectory 'entries.ps1'
$startInfo = New-Object System.Diagnostics.ProcessStartInfo
$startInfo.FileName = 'powershell.exe'
$startInfo.Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$entriesPath`" " +
  "`"$facetJobDirectory`" `"$facetHome`" $facetEntryCount"
$startInfo.WorkingDirectory = $facetHome
$startInfo.UseShellExecute = $false
$startInfo.CreateNoWindow = $true
$startInfo.RedirectStandardInput = $true
$startInfo.RedirectStandardError = $true
$entries = [System.Diagnostics.Process]::Start($startInfo)
$entries.StandardInput.Close()
$unattributed = $entries.StandardError.ReadToEndAsync()
Write-FacetRecord 'entriesPid' $entries.Id
$entries.WaitForExit()
$status = $entries.ExitCode
[System.IO.File]::WriteAllText((Join-Path $facetJobDirectory 'entries.log'), $unattributed.Result, $facetEncoding)
$last = 0
for ($entry = 1; $entry -le $facetEntryCount; $entry++) {
  if (Test-Path -LiteralPath (Join-Path $facetJobDirectory "$entry.stdout")) { $last = $entry }
}
if ($last -gt 0 -and -not (Test-Path -LiteralPath (Join-Path $facetJobDirectory "$last.exit"))) {
  Write-FacetRecord "$last.exit" $status
}
Write-FacetRecord 'finished' (Get-FacetTimestamp)
"""


def encoded(text):
  return base64.b64encode(text.encode("utf-8")).decode("ascii")


processFunctions = r"""
function Test-FacetJobProcess([string]$processID, [string]$jobName) {
  if (-not $processID) { return $false }
  $process = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$processID)"
  return [bool]($process -and $process.CommandLine -and $process.CommandLine.Contains($jobName))
}
function Stop-FacetProcessTree([int]$rootID) {
  $children = @{}
  foreach ($process in Get-CimInstance Win32_Process) {
    $children[[int]$process.ParentProcessId] = @($children[[int]$process.ParentProcessId]) + [int]$process.ProcessId
  }
  $order = New-Object System.Collections.ArrayList
  $pending = New-Object System.Collections.Queue
  $pending.Enqueue($rootID)
  while ($pending.Count -gt 0) {
    $current = $pending.Dequeue()
    [void]$order.Add($current)
    foreach ($child in @($children[$current])) { if ($child) { $pending.Enqueue($child) } }
  }
  $order.Reverse()
  foreach ($id in $order) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
  $deadline = (Get-Date).AddSeconds(10)
  foreach ($id in $order) {
    while (Get-Process -Id $id -ErrorAction SilentlyContinue) {
      if ((Get-Date) -gt $deadline) { throw "process $id survived Stop-Process for 10 seconds" }
      Start-Sleep -Milliseconds 100
    }
  }
}
"""


def launcherScript(jobName, entries):
  """Writes the job folder, refuses entries that do not parse, prunes old jobs, and starts the supervisor hidden."""
  entryFiles = ";".join(f"'{index}' = '{encoded(text)}'" for index, text in enumerate(entries, 1))
  return r"""$ErrorActionPreference = 'Stop'
""" + processFunctions + f"""
$jobName = '{jobName}'
$entryCount = {len(entries)}
$entrySources = @{{ {entryFiles} }}
$entriesSource = '{encoded(entriesScript)}'
$runnerSource = '{encoded(runnerScript)}'
$retentionMinutes = {retentionMinutes}
$startSeconds = {supervisorStartSeconds}
""" + r"""
$jobs = Join-Path $env:LOCALAPPDATA 'facet\jobs'
$directory = Join-Path $jobs $jobName
New-Item -ItemType Directory -Force -Path $directory | Out-Null
$withMark = New-Object System.Text.UTF8Encoding($true)
function Get-Decoded([string]$text) { [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($text)) }
foreach ($index in $entrySources.Keys) {
  [System.IO.File]::WriteAllText((Join-Path $directory "$index.ps1"), (Get-Decoded $entrySources[$index]), $withMark)
}
[System.IO.File]::WriteAllText((Join-Path $directory 'entries.ps1'), (Get-Decoded $entriesSource), $withMark)
[System.IO.File]::WriteAllText((Join-Path $directory 'runner.ps1'), (Get-Decoded $runnerSource), $withMark)
$rejected = @()
for ($index = 1; $index -le $entryCount; $index++) {
  $tokens = $null
  $errors = $null
  [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $directory "$index.ps1"), [ref]$tokens, [ref]$errors) | Out-Null
  foreach ($parseError in $errors) {
    $rejected += "entry ${index}: line $($parseError.Extent.StartLineNumber): $($parseError.Message)"
  }
}
if ($rejected.Count -gt 0) {
  Remove-Item -Recurse -Force -LiteralPath $directory
  return (ConvertTo-Json -Compress @{ rejected = $rejected })
}
foreach ($old in Get-ChildItem -LiteralPath $jobs -Directory) {
  if ($old.Name -eq $jobName -or $old.Name -notmatch '^\d{8}T\d{6}Z-[0-9a-f]{6}$') { continue }
  $finished = Join-Path $old.FullName 'finished'
  if (Test-Path -LiteralPath $finished) {
    $marker = Get-Item -LiteralPath $finished
  } else {
    $pidPath = Join-Path $old.FullName 'pid'
    $oldPid = if (Test-Path -LiteralPath $pidPath) { (Get-Content -LiteralPath $pidPath -Raw).Trim() } else { '' }
    if (Test-FacetJobProcess $oldPid $old.Name) { continue }
    $marker = $old
  }
  if ($marker.LastWriteTimeUtc -lt (Get-Date).ToUniversalTime().AddMinutes(-$retentionMinutes)) {
    Remove-Item -Recurse -Force -LiteralPath $old.FullName
  }
}
$runner = Join-Path $directory 'runner.ps1'
$commandLine = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$runner`" `"$directory`" `"$HOME`" $entryCount"
$startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
$created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $commandLine;
  CurrentDirectory = $directory; ProcessStartupInformation = $startup }
if ($created.ReturnValue -ne 0) {
  Remove-Item -Recurse -Force -LiteralPath $directory
  throw "Win32_Process.Create failed with $($created.ReturnValue)"
}
for ($waited = 0; -not (Test-Path -LiteralPath (Join-Path $directory 'pid')); $waited++) {
  if ($waited -ge ($startSeconds * 10)) {
    Stop-FacetProcessTree ([int]$created.ProcessId)
    Remove-Item -Recurse -Force -LiteralPath $directory
    throw "the job supervisor did not start within $startSeconds seconds; it was stopped and nothing ran"
  }
  Start-Sleep -Milliseconds 100
}
return (ConvertTo-Json -Compress @{ directory = $directory })
"""


def snapshotScript(jobName, outputLimit):
  """Everything readJob needs from the job folder in one JSON object; stream ranges match boundedText's reads."""
  limit = -1 if outputLimit is None else outputLimit
  return r"""$ErrorActionPreference = 'Stop'
""" + processFunctions + f"""
$jobName = '{jobName}'
$limit = {limit}
""" + r"""
$directory = Join-Path (Join-Path $env:LOCALAPPDATA 'facet\jobs') $jobName
if (-not (Test-Path -LiteralPath $directory)) { return (ConvertTo-Json -Compress @{ missing = $true }) }
function Read-FacetText([string]$name) {
  $path = Join-Path $directory $name
  if (Test-Path -LiteralPath $path) { return (Get-Content -LiteralPath $path -Raw).Trim() }
  return $null
}
$alive = Test-FacetJobProcess (Read-FacetText 'pid') $jobName
$names = @(Get-ChildItem -LiteralPath $directory -File | ForEach-Object { $_.Name })
$texts = @{}
foreach ($name in $names) {
  if ($name -match '^(pid|started|finished|cancelled|\d+\.exit)$') { $texts[$name] = Read-FacetText $name }
}
$sizes = @{}
$chunks = @{}
function Add-FacetChunk([string]$name, [long]$offset, [long]$length) {
  $stream = [System.IO.File]::Open((Join-Path $directory $name), 'Open', 'Read', 'ReadWrite')
  try {
    $buffer = New-Object byte[] $length
    $stream.Seek($offset, 'Begin') | Out-Null
    $read = $stream.Read($buffer, 0, $length)
    $chunks["${name}:${offset}:${length}"] = [System.Convert]::ToBase64String($buffer, 0, $read)
  } finally {
    $stream.Close()
  }
}
foreach ($name in $names) {
  if ($name -notmatch '^\d+\.(stdout|stderr)$') { continue }
  $size = (Get-Item -LiteralPath (Join-Path $directory $name)).Length
  $sizes[$name] = $size
  if ($limit -lt 0) { continue }
  if ($size -le $limit) {
    Add-FacetChunk $name 0 $size
  } else {
    $half = [math]::Floor($limit / 2)
    Add-FacetChunk $name 0 $half
    Add-FacetChunk $name ($size - $half) $half
  }
}
return (ConvertTo-Json -Compress -Depth 4 @{ directory = $directory; alive = $alive; names = $names; texts = $texts;
  sizes = $sizes; chunks = $chunks })
"""


class SnapshotFiles:
  """A job folder as one snapshot taken on the host, served to readJob."""

  def __init__(self, snapshot):
    self.snapshot = snapshot
    self.directory = snapshot["directory"]

  def nameOf(self, path):
    return path[len(self.directory) + 1:]

  def names(self, directory):
    return set(self.snapshot["names"])

  def size(self, path):
    return self.snapshot["sizes"][self.nameOf(path)]

  def readRange(self, path, offset, length):
    key = f"{self.nameOf(path)}:{offset}:{length}"
    if key not in self.snapshot["chunks"]:
      raise JobError(f"the job snapshot holds no bytes {offset}..{offset + length} of {path}")
    return base64.b64decode(self.snapshot["chunks"][key])

  def readText(self, path):
    return self.snapshot["texts"][self.nameOf(path)]

  def readTextIfPresent(self, path):
    return self.snapshot["texts"].get(self.nameOf(path))

  def isRunnerAlive(self, pid, jobName):
    return self.snapshot["alive"]


def cancelScript(jobName):
  """Kills the entries' process tree if the supervisor is still this job's, then lets the supervisor record it."""
  return r"""$ErrorActionPreference = 'Stop'
""" + processFunctions + f"""
$jobName = '{jobName}'
$graceSeconds = {cancelGraceSeconds}
""" + r"""
$directory = Join-Path (Join-Path $env:LOCALAPPDATA 'facet\jobs') $jobName
if (-not (Test-Path -LiteralPath $directory)) { return 'missing' }
if (Test-Path -LiteralPath (Join-Path $directory 'finished')) { return 'finished' }
$supervisorPid = (Get-Content -LiteralPath (Join-Path $directory 'pid') -Raw).Trim()
if (-not (Test-FacetJobProcess $supervisorPid $jobName)) {
  if (Test-Path -LiteralPath (Join-Path $directory 'finished')) { return 'finished' }
  return 'lost'
}
$entriesPidPath = Join-Path $directory 'entriesPid'
if (Test-Path -LiteralPath $entriesPidPath) {
  $entriesPid = (Get-Content -LiteralPath $entriesPidPath -Raw).Trim()
  if (Test-FacetJobProcess $entriesPid $jobName) { Stop-FacetProcessTree ([int]$entriesPid) }
}
$stamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
[System.IO.File]::WriteAllText((Join-Path $directory 'cancelled'), "$stamp`n")
for ($waited = 0; $waited -lt ($graceSeconds * 10) -and -not (Test-Path -LiteralPath (Join-Path $directory 'finished')); $waited++) {
  Start-Sleep -Milliseconds 100
}
if (-not (Test-Path -LiteralPath (Join-Path $directory 'finished'))) {
  if (Test-FacetJobProcess $supervisorPid $jobName) { Stop-FacetProcessTree ([int]$supervisorPid) }
  [System.IO.File]::WriteAllText((Join-Path $directory 'finished'), "$stamp`n")
  return 'killed'
}
return 'cancelled'
"""


class WindowsJobs:
  def __init__(self, connection):
    self.connection = connection
    self.host = connection.host

  def jobID(self, jobName):
    return f"{self.host.name}/{jobName}"

  def start(self, entries):
    for entry, text in enumerate(entries, 1):
      if not text.strip():
        raise JobError(f"entry {entry} is empty")
    jobName = newJobName()
    result = json.loads(self.connection.runScript(launcherScript(jobName, entries)))
    if "rejected" in result:
      raise EntriesRejected("nothing ran; these entries do not parse:\n" + "\n".join(result["rejected"]))
    log.info("started job %s with %d entries", self.jobID(jobName), len(entries))
    return jobName

  def snapshot(self, jobName, outputLimit):
    snapshot = json.loads(self.connection.runScript(snapshotScript(jobName, outputLimit)))
    if snapshot.get("missing"):
      raise JobError(f"no job {self.jobID(jobName)}")
    return snapshot

  def read(self, jobName, wait, outputLimit):
    """Polls with short calls, so other calls to the host (a cancel, a file) are not held up by the wait."""
    validateJobName(jobName)
    deadline = time.monotonic() + wait
    snapshot = self.snapshot(jobName, None)
    while "finished" not in snapshot["names"] and snapshot["alive"] and time.monotonic() < deadline:
      time.sleep(pollSeconds)
      snapshot = self.snapshot(jobName, None)
    snapshot = self.snapshot(jobName, outputLimit)
    result = {"host": self.host.name, "jobID": self.jobID(jobName)}
    result.update(readJob(SnapshotFiles(snapshot), snapshot["directory"], jobName, outputLimit))
    log.info("job %s is %s", self.jobID(jobName), result["state"])
    return result

  def list(self):
    names = json.loads(self.connection.runScript(r"""$ErrorActionPreference = 'Stop'
$jobs = Join-Path $env:LOCALAPPDATA 'facet\jobs'
if (-not (Test-Path -LiteralPath $jobs)) { return '[]' }
ConvertTo-Json -Compress @(Get-ChildItem -LiteralPath $jobs -Directory | ForEach-Object { $_.Name })"""))
    jobs = []
    for jobName in sorted(name for name in names if name and jobNamePattern.match(name)):
      summary = self.read(jobName, 0, None)
      jobs.append({"jobID": summary["jobID"], "state": summary["state"], "started": summary["started"],
        "finished": summary.get("finished"), "entries": summary["entries"]})
    return jobs

  def cancel(self, jobName):
    validateJobName(jobName)
    outcome = self.connection.runScript(cancelScript(jobName)).strip()
    failures = {
      "missing": f"no job {self.jobID(jobName)}",
      "finished": f"job {self.jobID(jobName)} already finished",
      "lost": f"job {self.jobID(jobName)} has no running supervisor to stop (it died without recording a finish)",
    }
    if outcome in failures:
      raise JobError(failures[outcome])
    if outcome == "killed":
      log.warning("job %s's supervisor did not record a finish within %ds and was killed", self.jobID(jobName),
        cancelGraceSeconds)
    log.info("cancelled job %s", self.jobID(jobName))
    return self.read(jobName, 0, None)
