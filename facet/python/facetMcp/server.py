"""The facet MCP server: runs commands on the home lab's hosts as Claude's account."""
import atexit
import dataclasses
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import paramiko
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from facetClient import hostHealth, linuxEnrollment, linuxFiles, windowsEnrollment, windowsFiles
from facetClient.comwareJobs import ComwareConnection, ComwareJobs
from facetClient.dailyLog import configureLogging
from facetClient.hostHealth import HealthError
from facetClient import labSettings
from facetClient.inventory import InventoryError, loadInventory
from facetClient.linuxEnrollment import EnrollmentError
from facetClient.linuxFiles import FileTransferError
from facetClient.legacySSH import LegacySSHError
from facetClient.linuxJobs import EntriesRejected, JobError, LinuxJobs
from facetClient.secretStore import SecretStoreError, checkedOwnerPath, deleteSecret, hasSecret, readLogin
from facetClient.sshConnection import ConnectionFailure, SSHConnection
from facetClient.windowsEnrollment import WindowsEnrollmentError
from facetClient.windowsJobs import WindowsJobs
from facetClient.winrmConnection import WindowsCommandError, WinRMConnection
from facetMcp import arrTools, episodeTools, grafanaTools, plexTools, qbittorrentTools, sonicwallTools, webTools, zabbixTools

maximumWaitSeconds = 1500
defaultOutputLimit = 16384
outputLimitRange = (256, 1048576)
maximumParallelHosts = 16
hostFailures = (JobError, FileTransferError, EnrollmentError, WindowsEnrollmentError, HealthError, ConnectionFailure,
  SecretStoreError, WindowsCommandError, LegacySSHError, paramiko.SSHException, OSError, EOFError)


def requiredSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SystemExit(f"the facet MCP server needs the {name} environment variable")
  return value


try:
  inventoryPath = labSettings.inventoryPath()
  labSettings.services()
except labSettings.LabSettingsError as error:
  raise SystemExit(f"the facet MCP server cannot read the lab's details: {error}") from error
configureLogging(os.path.join(requiredSetting("LOCALAPPDATA"), "facet", "logs"))
log = logging.getLogger("facetMcp")
connections = {}
connectionsLock = threading.Lock()

server = MCPServer(name="facet", instructions=(
  "Runs commands on the home lab's hosts as Claude's own account, choosing the transport and login from the "
  f"inventory at {inventoryPath}; the caller names a host and never deals with connections or credentials. "
  "listHosts shows the inventory. run starts a job of shell entries and waits for it; a job still running when "
  "the wait ends keeps going on the host and is followed with getJob. getFile and putFile move files between this "
  "workstation and a host. checkHealth reports a host's CPU, memory, disks, and the services the inventory lists "
  "for it. enrollHost gives Claude its account on a new host. Linux hosts run bash or sh over "
  "SSH; Windows hosts run PowerShell 5.1 over WinRM; HPE 1920 switches take Comware command lines over SSH. A host "
  "missing from the inventory may be a Proxmox guest: check Proxmox before asking the owner. "
  f"{sonicwallTools.instructions} {zabbixTools.instructions} {grafanaTools.instructions} "
  f"{webTools.instructions} {qbittorrentTools.instructions} {arrTools.instructions} {plexTools.instructions} "
  f"{episodeTools.instructions}"))


def inventory():
  try:
    return loadInventory(inventoryPath)
  except (InventoryError, OSError) as error:
    raise ToolError(f"the inventory {inventoryPath} cannot be used: {error}") from error


def resolveHost(name):
  hosts = inventory()
  if name not in hosts:
    raise ToolError(f"{name} is not in the inventory ({inventoryPath}); known hosts: {sorted(hosts)}")
  return hosts[name]


def reachedTheSameWay(first, second):
  """Hosts that differ only in what is said about them (purpose, services) share a connection."""
  return dataclasses.replace(first, purpose=None, services=()) == dataclasses.replace(second, purpose=None, services=())


connectionClasses = {"windows": WinRMConnection, "comware": ComwareConnection}
jobClasses = {"windows": WindowsJobs, "comware": ComwareJobs}


def connectionTo(host):
  if host.operatingSystem == "sonicos":
    raise ToolError(f"{host.name} is the firewall; use the sonicwall tools")
  if host.operatingSystem == "appliance":
    raise ToolError(f"{host.name} is an appliance; facet has no access to it")
  with connectionsLock:
    existing = connections.get(host.name)
    if existing is not None and reachedTheSameWay(existing.host, host):
      return existing
    connection = connectionClasses.get(host.operatingSystem, SSHConnection)(host)
    connections[host.name] = connection
  if existing is not None:
    existing.close()
  return connection


def forgetConnection(name):
  with connectionsLock:
    existing = connections.pop(name, None)
  if existing is not None:
    existing.close()


@atexit.register
def closeConnections():
  for name in list(connections):
    forgetConnection(name)


def jobsOn(host):
  connection = connectionTo(host)
  return jobClasses.get(host.operatingSystem, LinuxJobs)(connection)


def parseJobID(jobID):
  hostName, separator, jobName = jobID.partition("/")
  if not separator:
    raise ToolError(f"{jobID!r} is not a job ID (host/jobName)")
  return jobsOn(resolveHost(hostName)), jobName


def validateWait(wait):
  if not 0 <= wait <= maximumWaitSeconds:
    raise ToolError(f"wait must be 0 to {maximumWaitSeconds} seconds (Claude Code aborts a silent call at 30 "
      f"minutes), got {wait}")


def validateOutputLimit(outputLimit):
  if not outputLimitRange[0] <= outputLimit <= outputLimitRange[1]:
    raise ToolError(f"outputLimit must be {outputLimitRange[0]} to {outputLimitRange[1]} bytes, got {outputLimit}")


@server.tool()
def listHosts() -> list[dict]:
  """The inventory: each host's address, os, shell, domain, purpose, services (label to what checkHealth checks),
  how facet reaches it, the OpenBao path holding Claude's login, and whether that secret exists
  (credentialStored). A domain member shares the domain entry, so its credentialStored says nothing about whether
  that host itself was enrolled."""
  return [{"name": host.name, "address": host.address, "os": host.operatingSystem, "shell": host.shell,
    "domain": host.domain, "purpose": host.purpose,
    "services": {label: list(identifiers) for label, identifiers in host.services}, "transport": host.transport,
    "credential": host.credentialPath,
    "credentialStored": host.credentialPath is not None and hasSecret(host.credentialPath)}
    for host in inventory().values()]


@server.tool()
def run(hosts: list[str], commands: list[str], wait: int = 60, outputLimit: int = defaultOutputLimit) -> list[dict]:
  """Runs commands on each named host (in parallel across hosts) as Claude's account, stdin closed.

  commands is an ordered list of entries run in one shell, starting in Claude's home, so the working folder,
  variables, functions, and shell options carry from entry to entry. An entry is one line or a whole multi-line
  script, sent to the host exactly as written: no quoting layer. Every entry must parse on its own (a block and its
  end belong in one entry); if one does not, nothing runs. The job stops after the first entry that fails.

  Linux: the host's bash or sh, no positional parameters; use sudo, which needs no password, for root. Bash
  entries are parse-checked with extglob on. An entry fails when its last command does (use && or set -e for
  earlier stops; set -e carries into later entries). Entries may set traps or exec; the bookkeeping is outside
  their shell.

  Windows: PowerShell 5.1 as an administrator, stdin closed. An entry fails (exit 1) when an error escapes it: a
  throw, or any error under $ErrorActionPreference = 'Stop'. Other PowerShell errors are reported on stderr without
  failing it, as in PowerShell. Otherwise its exit code is the last native program's $LASTEXITCODE. A native
  program's stderr goes to stderr and never fails the entry, even under 'Stop'. Objects are formatted as text;
  warnings go to stderr; break or continue at an entry's top level ends that entry. exit N ends the entry with N, so
  only a non-zero N stops the job. Output written to the console directly (Out-Host, $Host.UI, [Console]::WriteLine)
  is not captured: return objects or use Write-Output or Write-Host.

  Comware switch (HPE 1920): each entry is one CLI line, or several lines separated by newlines, typed into one
  session so views carry from entry to entry (system-view, then interface ..., then the settings). Every job starts
  in the user view with paging off. The switch has no exit codes: an entry fails (exitCode 1) when its output holds
  a line starting with Error: or with % Unrecognized, Incomplete, Ambiguous, Wrong or Too many, and the job stops there. Changes are in the running configuration only; run
  save (and answer its prompts as further entries) to keep them. Jobs on a switch run one at a time and are kept in
  memory, so a facet restart loses them.

  Waits up to wait seconds (0 to 1500). A job still running then comes back with state running and keeps going on
  the host; follow it with getJob. Each entry's stdout and stderr come back as at most outputLimit bytes: the whole
  stream, or its start and end around a "[facet: N bytes omitted]" marker with the stream's full size and path on
  the host under stdoutTruncated or stderrTruncated. Output that is not valid UTF-8 is shown with replacement
  characters and flagged stdoutInvalidUTF8 or stderrInvalidUTF8.

  Returns one result per host: host, jobID, state (completed, failed, running, cancelled, or lost when the job's
  supervisor died without recording a finish), started, finished, entries, skipped (entries never run), and steps (exitCode, stdout,
  stderr per entry run; exitCode is null while an entry runs). A host that cannot be reached, or whose job cannot
  start, returns error instead, with jobID when the job had started."""
  if not hosts or len(set(hosts)) != len(hosts):
    raise ToolError("hosts must name at least one host, each once")
  if not commands:
    raise ToolError("commands must hold at least one entry")
  validateWait(wait)
  validateOutputLimit(outputLimit)
  targets = [jobsOn(resolveHost(name)) for name in hosts]

  def runOn(jobs):
    jobName = None
    try:
      jobName = jobs.start(commands)
      return jobs.read(jobName, wait, outputLimit)
    except EntriesRejected as error:
      log.warning("run on %s refused: entries do not parse", jobs.host.name)
      return {"host": jobs.host.name, "error": str(error)}
    except hostFailures as error:
      log.warning("run on %s failed: %s", jobs.host.name, error)
      result = {"host": jobs.host.name, "error": str(error)}
      if jobName:
        result["jobID"] = jobs.jobID(jobName)
      return result

  with ThreadPoolExecutor(max_workers=min(len(targets), maximumParallelHosts)) as pool:
    return list(pool.map(runOn, targets))


@server.tool()
def getJob(jobID: str, wait: int = 0, outputLimit: int = defaultOutputLimit) -> dict:
  """A job's state and output, in run's result shape, after waiting up to wait seconds (0 to 1500) for it to
  finish."""
  validateWait(wait)
  validateOutputLimit(outputLimit)
  jobs, jobName = parseJobID(jobID)
  try:
    return jobs.read(jobName, wait, outputLimit)
  except hostFailures as error:
    raise ToolError(str(error)) from error


@server.tool()
def listJobs(host: str) -> list[dict]:
  """Jobs kept on a host: jobID, state, started, finished, entries. Starting a job on a host removes its jobs that
  finished more than 7 days ago, and lost jobs whose folders are that old."""
  jobs = jobsOn(resolveHost(host))
  try:
    return jobs.list()
  except hostFailures as error:
    raise ToolError(str(error)) from error


@server.tool()
def cancelJob(jobID: str) -> dict:
  """Stops a running job and returns its state and exit codes. Linux: SIGTERM to its process group, then SIGKILL
  after 10 seconds if any of the group remains; the stopped entry shows 143, or null when it had to be killed. A
  command run through sudo is in its own group; sudo passes SIGTERM on to it, but SIGKILL cannot be passed on.
  Windows: the entries' process tree is stopped at once (Windows has no polite stop for it); the stopped entry
  shows -1."""
  jobs, jobName = parseJobID(jobID)
  try:
    return jobs.cancel(jobName)
  except hostFailures as error:
    raise ToolError(str(error)) from error


@server.tool()
def getFile(host: str, remotePath: str, localPath: str, overwrite: bool = False, sudo: bool = False) -> dict:
  """Copies a file from a host to this workstation. remotePath is absolute (a drive path on Windows), or relative to
  Claude's home (~/ works); localPath must be absolute, and missing local folders are created. The copy lands under
  a temporary name and is moved into place whole. An existing localPath is replaced only with overwrite. On Linux,
  sudo reads the file as root, for files Claude's account cannot read; on Windows Claude is already an
  administrator and sudo is refused. Folders are refused; archive one with run first. Returns host, remotePath,
  localPath, bytes."""
  target = resolveHost(host)
  refuseOnSwitch(target, "copying files")
  connection = connectionTo(target)
  try:
    if target.operatingSystem == "windows":
      refuseSudoOnWindows(target, sudo)
      return windowsFiles.getFile(connection, remotePath, localPath, overwrite)
    return linuxFiles.getFile(connection, remotePath, localPath, overwrite, sudo)
  except hostFailures as error:
    raise ToolError(str(error)) from error


@server.tool()
def putFile(host: str, localPath: str, remotePath: str, overwrite: bool = False, sudo: bool = False) -> dict:
  """Copies a file from this workstation to a host. localPath must be absolute; remotePath is absolute, or relative
  to Claude's home (~/ works), and its folder must already exist. An existing remotePath is replaced only with
  overwrite. The file is written beside the target under a temporary name and renamed into place, so a failed
  transfer leaves the old file; a symlink is followed to the file it names. Without sudo the file is written as
  Claude's account and an existing file keeps its mode. With sudo it is written as root: an existing file keeps its
  owner and mode, a new one is root:root with mode 644 (change either with run). On Windows an existing file is
  replaced in one step (File.Replace keeps its ACL and attributes), a symbolic link is followed, and sudo is refused. Returns
  host, remotePath, localPath, bytes."""
  target = resolveHost(host)
  refuseOnSwitch(target, "copying files")
  connection = connectionTo(target)
  try:
    if target.operatingSystem == "windows":
      refuseSudoOnWindows(target, sudo)
      return windowsFiles.putFile(connection, localPath, remotePath, overwrite)
    return linuxFiles.putFile(connection, localPath, remotePath, overwrite, sudo)
  except hostFailures as error:
    raise ToolError(str(error)) from error


@server.tool()
def checkHealth(host: str) -> dict:
  """A host's health, measured on the host in a few seconds: CPU busy over 2 seconds (and load on Linux outside a
  container), memory and swap, every local disk, and each service the inventory lists for the host. A service is
  checked by what the inventory names: a Docker container (running, and healthy if it has a healthcheck), a systemd
  unit (active), a Windows service (Running), an http(s) URL fetched on the host (any answer below 400; certificates
  are not checked), or tcp/N or udp/N (something listens on the local port). A name that matches nothing, or both a
  container and a unit, is critical.

  Limits: CPU 90% is a warning; memory 90% warning, 97% critical; swap 80% warning; disks 85% warning, 95% critical.

  Returns host, status (ok, warning, or critical: the worst item), checked, uptime, cpu (busyPercent, cores, load),
  memory (usedPercent, totalGiB, availableGiB, swapTotalGiB, swapUsedPercent), disks (mount, fileSystem,
  usedPercent, totalGiB, availableGiB), services (label, status, checks with identifier, kind, state, health,
  detail), failedUnits (Linux systemd units in the failed state, for information; they do not change the status),
  and problems (every item that is not ok, in words). Every item carries its own status."""
  target = resolveHost(host)
  refuseOnSwitch(target, "a health check")
  connection = connectionTo(target)
  try:
    return hostHealth.checkHost(target, connection)
  except hostFailures as error:
    raise ToolError(str(error)) from error


def refuseOnSwitch(host, what):
  if host.operatingSystem == "comware":
    raise ToolError(f"{host.name} is a switch; {what} does not apply to it (run takes Comware command lines)")


def refuseSudoOnWindows(host, sudo):
  if sudo:
    raise ToolError(f"{host.name} runs Windows, where Claude's account is already an administrator; leave sudo off")


def ownerLogin(host, ownerCredential):
  if not ownerCredential:
    raise ToolError(f"enrolling {host.name} needs ownerCredential, the OpenBao path of the owner's login for it (hosts/<host>/owner)")
  return readLogin(checkedOwnerPath(host, ownerCredential))


def enrollOnHost(host, ownerCredential):
  if host.operatingSystem == "linux" and not host.domain:
    return linuxEnrollment.enrollLinuxHost(host, ownerLogin(host, ownerCredential), ownerCredential)
  if host.operatingSystem == "linux":
    return linuxEnrollment.enrollDomainLinux(host, ownerLogin(host, ownerCredential), ownerCredential)
  if host.operatingSystem == "windows" and not host.domain:
    return windowsEnrollment.enrollStandalone(host, ownerLogin(host, ownerCredential), ownerCredential)
  if host.operatingSystem == "windows" and ownerCredential:
    result = windowsEnrollment.enrollDomain(host, ownerLogin(host, ownerCredential), ownerCredential)
    deleteSecret(ownerCredential)
    result["deletedOwnerCredential"] = ownerCredential
    return result
  if host.operatingSystem == "windows" and hasSecret(host.credentialPath):
    return windowsEnrollment.verifyDomainMember(host)
  if host.operatingSystem == "windows":
    raise ToolError(f"{host.credentialPath} does not exist yet; enroll the domain on its controller with the "
      "owner's domain admin login as ownerCredential")
  raise ToolError(f"{host.name} ({host.operatingSystem}) cannot be enrolled")


@server.tool()
def enrollHost(host: str, ownerCredential: str = "") -> dict:
  """Gives Claude its own account on a host. ownerCredential is the OpenBao path of the owner's login for
  the host (hosts/<host>/owner: a Linux or Windows administrator, or on Proxmox the root@pam login that is the Linux
  root); it is used once, and kept unless noted below. Returns host, account, credential, createdAccount,
  and what else changed.

  Linux outside a domain: as root (directly or through sudo with the owner's password) installs sudo with apt-get
  when missing, creates the local claude account with a new ed25519 key as its only authorized key and passwordless
  sudo, confirms it, and saves the key at hosts/<host>/claude. A never-seen host key is trusted and recorded; a
  changed one is refused.

  Windows domain controller, given the owner's domain admin login: creates the domain account claude, or resets its
  password (to rotate or repair it), in the one OU named Service Accounts (password never expires), in Domain Admins
  and Server Admins; confirms it, saves it at hosts/<domain>/claude, and deletes the owner's secret. Windows domain member
  without ownerCredential: confirms the domain account is an administrator there.

  Linux domain member: through the owner's login as root, gives the domain account passwordless sudo, then confirms
  it logs in with the domain account's secret at hosts/<domain>/claude. Windows outside a domain: through the owner's administrator login, creates (or
  resets) a local claude administrator, sets LocalAccountTokenFilterPolicy so it is elevated over WinRM, confirms it,
  and saves it at hosts/<host>/claude. Running enrollment again replaces Claude's key or password."""
  target = resolveHost(host)
  if target.credentialPath is None:
    raise ToolError(f"{target.name} ({target.operatingSystem}) has no Claude account to enroll")
  try:
    result = enrollOnHost(target, ownerCredential)
  except hostFailures as error:
    raise ToolError(str(error)) from error
  forgetConnection(target.name)
  return result


sonicwallTools.register(server)
zabbixTools.register(server)
grafanaTools.register(server, lambda name: connectionTo(resolveHost(name)), hostFailures)
webTools.register(server)
qbittorrentTools.register(server)
arrTools.register(server)
plexTools.register(server)
episodeTools.register(server, lambda name: connectionTo(resolveHost(name)), hostFailures)
