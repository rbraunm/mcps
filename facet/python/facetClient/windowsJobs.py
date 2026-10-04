"""Jobs on Windows hosts: entries run in a detached PowerShell under a supervisor that records them in a job folder."""
import base64
import json
import logging

from facetClient.linuxJobs import JobError, EntriesRejected, newJobName, readJob, retentionMinutes, validateJobName

cancelGraceSeconds = 10
log = logging.getLogger(__name__)

recordFunction = r"""
$facetEncoding = New-Object System.Text.UTF8Encoding($false)
function Write-FacetRecord([string]$name, [string]$value) {
  $part = Join-Path $facetJobDirectory "$name.part"
  [System.IO.File]::WriteAllText($part, "$value`n", $facetEncoding)
  Move-Item -Force -LiteralPath $part -Destination (Join-Path $facetJobDirectory $name)
}
"""

entriesScript = r"""param([string]$facetJobDirectory, [string]$facetHome, [int]$facetEntryCount)
""" + recordFunction + r"""
Set-Location -LiteralPath $facetHome
for ($facetEntry = 1; $facetEntry -le $facetEntryCount; $facetEntry++) {
  $facetOut = New-Object System.IO.StreamWriter((Join-Path $facetJobDirectory "$facetEntry.stdout"), $false, $facetEncoding)
  $facetErr = New-Object System.IO.StreamWriter((Join-Path $facetJobDirectory "$facetEntry.stderr"), $false, $facetEncoding)
  $facetOut.AutoFlush = $true
  $facetErr.AutoFlush = $true
  $global:LASTEXITCODE = 0
  $facetFailed = $false
  try {
    . (Join-Path $facetJobDirectory "$facetEntry.ps1") *>&1 | ForEach-Object {
      if ($_ -is [System.Management.Automation.ErrorRecord]) {
        if ($_.FullyQualifiedErrorId -like 'NativeCommandError*') {
          $facetErr.WriteLine($_.ToString())
        } else {
          $facetFailed = $true
          $facetErr.WriteLine(($_ | Out-String -Width 4096).TrimEnd())
        }
      } elseif ($_ -is [System.Management.Automation.WarningRecord]) {
        $facetErr.WriteLine('WARNING: ' + $_.Message)
      } elseif ($_ -is [System.Management.Automation.VerboseRecord] -or $_ -is [System.Management.Automation.DebugRecord]) {
        $facetErr.WriteLine($_.Message)
      } elseif ($_ -is [System.Management.Automation.InformationRecord]) {
        $facetOut.WriteLine($_.ToString())
      } else {
        $_
      }
    } | Out-String -Stream -Width 4096 | ForEach-Object { $facetOut.WriteLine($_) }
  } catch {
    $facetFailed = $true
    $facetErr.WriteLine(($_ | Out-String -Width 4096).TrimEnd())
  } finally {
    $facetOut.Close()
    $facetErr.Close()
  }
  if ($facetFailed) { $facetStatus = 1 } elseif ($LASTEXITCODE) { $facetStatus = $LASTEXITCODE } else { $facetStatus = 0 }
  Write-FacetRecord "$facetEntry.exit" $facetStatus
  if ($facetStatus -ne 0) { exit $facetStatus }
}
exit 0
"""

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
$startInfo.UseShellExecute = $false
$startInfo.CreateNoWindow = $true
$entries = [System.Diagnostics.Process]::Start($startInfo)
Write-FacetRecord 'entriesPid' $entries.Id
$entries.WaitForExit()
$status = $entries.ExitCode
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


def isJobProcessFunction():
  """PowerShell test that a pid is still a process whose command line names the job, not a reused pid."""
  return r"""
function Test-FacetJobProcess([string]$processID, [string]$jobName) {
  if (-not $processID) { return $false }
  $process = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$processID)"
  return [bool]($process -and $process.CommandLine -and $process.CommandLine.Contains($jobName))
}
"""


def launcherScript(jobName, entries):
  """Writes the job folder, refuses entries that do not parse, prunes old jobs, and starts the supervisor."""
  entryFiles = ";".join(f"'{index}' = '{encoded(text)}'" for index, text in enumerate(entries, 1))
  return r"""$ErrorActionPreference = 'Stop'
""" + isJobProcessFunction() + f"""
$jobName = '{jobName}'
$entryCount = {len(entries)}
$entrySources = @{{ {entryFiles} }}
$entriesSource = '{encoded(entriesScript)}'
$runnerSource = '{encoded(runnerScript)}'
$retentionMinutes = {retentionMinutes}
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
  return (@{ rejected = $rejected } | ConvertTo-Json -Compress)
}
foreach ($old in Get-ChildItem -LiteralPath $jobs -Directory) {
  if ($old.Name -eq $jobName) { continue }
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
  if ($waited -ge 100) { throw 'the job supervisor did not start within 10 seconds' }
  Start-Sleep -Milliseconds 100
}
return (@{ directory = $directory } | ConvertTo-Json -Compress)
"""


def snapshotScript(jobName, outputLimit, waitSeconds):
  """Waits for the job to finish (up to waitSeconds, stopping early if its supervisor is gone), then returns everything
  readJob needs in one JSON object; stream ranges match boundedText's reads for outputLimit."""
  limit = -1 if outputLimit is None else outputLimit
  return r"""$ErrorActionPreference = 'Stop'
""" + isJobProcessFunction() + f"""
$jobName = '{jobName}'
$limit = {limit}
$waitSeconds = {waitSeconds}
""" + r"""
$directory = Join-Path (Join-Path $env:LOCALAPPDATA 'facet\jobs') $jobName
if (-not (Test-Path -LiteralPath $directory)) { return (@{ missing = $true } | ConvertTo-Json -Compress) }
function Read-FacetText([string]$name) {
  $path = Join-Path $directory $name
  if (Test-Path -LiteralPath $path) { return (Get-Content -LiteralPath $path -Raw).Trim() }
  return $null
}
$deadline = (Get-Date).AddSeconds($waitSeconds)
$nextCheck = (Get-Date).AddSeconds(2)
while (-not (Test-Path -LiteralPath (Join-Path $directory 'finished')) -and (Get-Date) -lt $deadline) {
  Start-Sleep -Milliseconds 500
  if ((Get-Date) -ge $nextCheck) {
    if (-not (Test-FacetJobProcess (Read-FacetText 'pid') $jobName)) { break }
    $nextCheck = (Get-Date).AddSeconds(2)
  }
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
return (@{ directory = $directory; alive = $alive; names = $names; texts = $texts; sizes = $sizes; chunks = $chunks } |
  ConvertTo-Json -Compress -Depth 4)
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
  return r"""$ErrorActionPreference = 'Stop'
""" + isJobProcessFunction() + f"""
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
$stamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
[System.IO.File]::WriteAllText((Join-Path $directory 'cancelled'), "$stamp`n")
$entriesPidPath = Join-Path $directory 'entriesPid'
if (Test-Path -LiteralPath $entriesPidPath) {
  $entriesPid = (Get-Content -LiteralPath $entriesPidPath -Raw).Trim()
  if (Test-FacetJobProcess $entriesPid $jobName) { & taskkill.exe /T /F /PID $entriesPid | Out-Null }
}
for ($waited = 0; $waited -lt ($graceSeconds * 10) -and -not (Test-Path -LiteralPath (Join-Path $directory 'finished')); $waited++) {
  Start-Sleep -Milliseconds 100
}
if (-not (Test-Path -LiteralPath (Join-Path $directory 'finished'))) {
  if (Test-FacetJobProcess $supervisorPid $jobName) { & taskkill.exe /T /F /PID $supervisorPid | Out-Null }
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

  def snapshot(self, jobName, wait, outputLimit):
    validateJobName(jobName)
    snapshot = json.loads(self.connection.runScript(snapshotScript(jobName, outputLimit, wait)))
    if snapshot.get("missing"):
      raise JobError(f"no job {self.jobID(jobName)}")
    return snapshot

  def read(self, jobName, wait, outputLimit):
    snapshot = self.snapshot(jobName, wait, outputLimit)
    files = SnapshotFiles(snapshot)
    result = {"host": self.host.name, "jobID": self.jobID(jobName)}
    result.update(readJob(files, snapshot["directory"], jobName, outputLimit))
    log.info("job %s is %s", self.jobID(jobName), result["state"])
    return result

  def list(self):
    names = json.loads(self.connection.runScript(r"""
$jobs = Join-Path $env:LOCALAPPDATA 'facet\jobs'
if (-not (Test-Path -LiteralPath $jobs)) { return '[]' }
ConvertTo-Json -Compress @(Get-ChildItem -LiteralPath $jobs -Directory | ForEach-Object { $_.Name })"""))
    jobs = []
    for jobName in sorted(name for name in names if name):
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
