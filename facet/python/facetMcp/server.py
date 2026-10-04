"""The facet MCP server: runs commands on the home lab's hosts as Claude's account."""
import logging
import logging.handlers
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import paramiko
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from facetClient import linuxEnrollment, linuxFiles
from facetClient.credentials import CredentialError, hasGenericCredential, readGenericCredential
from facetClient.inventory import InventoryError, loadInventory
from facetClient.linuxEnrollment import EnrollmentError
from facetClient.linuxFiles import FileTransferError
from facetClient.linuxJobs import EntriesRejected, JobError, LinuxJobs
from facetClient.sshConnection import ConnectionFailure, SSHConnection

maximumWaitSeconds = 1500
defaultOutputLimit = 16384
outputLimitRange = (256, 1048576)
maximumParallelHosts = 16
hostFailures = (JobError, FileTransferError, EnrollmentError, ConnectionFailure, CredentialError,
  paramiko.SSHException, OSError, EOFError)


def requiredSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SystemExit(f"the facet MCP server needs the {name} environment variable")
  return value


def configureLogging(logDirectory):
  os.makedirs(logDirectory, exist_ok=True)
  handler = logging.handlers.TimedRotatingFileHandler(os.path.join(logDirectory, "facet.log"), when="midnight",
    backupCount=90, encoding="utf-8")
  handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
  rootLogger = logging.getLogger()
  rootLogger.addHandler(handler)
  rootLogger.setLevel(logging.INFO)
  logging.getLogger("paramiko").setLevel(logging.WARNING)


inventoryPath = requiredSetting("facetInventory")
configureLogging(os.path.join(requiredSetting("LOCALAPPDATA"), "facet", "logs"))
log = logging.getLogger("facetMcp")
connections = {}
connectionsLock = threading.Lock()

server = MCPServer(name="facet", instructions=(
  "Runs commands on the home lab's hosts as Claude's own account, choosing the transport and login from the "
  f"inventory at {inventoryPath}; the caller names a host and never deals with connections or credentials. "
  "listHosts shows the inventory. run starts a job of shell entries and waits for it; a job still running when "
  "the wait ends keeps going on the host and is followed with getJob. getFile and putFile move files between this "
  "workstation and a host. enrollHost gives Claude its account on a new host. Linux hosts only so far; the "
  "firewall goes through the sonicwall MCP. A host missing from the inventory may be a Proxmox guest: check "
  "Proxmox before asking the owner."))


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


def connectionTo(host):
  if host.operatingSystem == "sonicos":
    raise ToolError(f"{host.name} is the firewall; use the sonicwall MCP")
  if host.operatingSystem == "appliance":
    raise ToolError(f"{host.name} is an appliance; facet has no access to it")
  if host.operatingSystem == "windows":
    raise ToolError(f"{host.name} runs Windows, which facet does not reach yet")
  with connectionsLock:
    existing = connections.get(host.name)
    if existing is None or existing.host != host:
      if existing is not None:
        existing.close()
      connections[host.name] = SSHConnection(host)
    return connections[host.name]


def jobsOn(host):
  return LinuxJobs(connectionTo(host))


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
  """The inventory: each host's address, os, shell, domain, purpose, how facet reaches it, the Credential Manager
  entry holding Claude's login, and whether that entry exists (enrolled)."""
  return [{"name": host.name, "address": host.address, "os": host.operatingSystem, "shell": host.shell,
    "domain": host.domain, "purpose": host.purpose, "transport": host.transport, "credential": host.credentialTarget,
    "enrolled": host.credentialTarget is not None and hasGenericCredential(host.credentialTarget)}
    for host in inventory().values()]


@server.tool()
def run(hosts: list[str], commands: list[str], wait: int = 60, outputLimit: int = defaultOutputLimit) -> list[dict]:
  """Runs commands on each named host (in parallel across hosts) as Claude's account, stdin closed; use sudo,
  which needs no password, for root.

  commands is an ordered list of entries run in one shell (the host's bash or sh), starting in Claude's home with
  no positional parameters, so cd, variables, functions, and shell options such as set -e carry from entry to
  entry. An entry is one line or a whole multi-line script, sent to the
  host exactly as written: no quoting layer, heredocs work. Every entry must parse on its own (an if and its fi
  belong in one entry; bash entries are checked with extglob on); if one does not, nothing runs. Entries may set
  traps or exec; the job's bookkeeping happens outside their shell. An entry's exit code is its last command's, so use && or
  set -e inside an entry to stop at an earlier failure. The job stops after the first entry that exits non-zero.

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
  """Stops a running job: SIGTERM to its process group, then SIGKILL after 10 seconds if any of the group remains.
  A command run through sudo is in its own group; sudo passes SIGTERM on to it, but SIGKILL cannot be passed on.
  Returns the job's state and exit codes; the stopped entry shows 143, or null when it had to be killed."""
  jobs, jobName = parseJobID(jobID)
  try:
    return jobs.cancel(jobName)
  except hostFailures as error:
    raise ToolError(str(error)) from error


@server.tool()
def getFile(host: str, remotePath: str, localPath: str, overwrite: bool = False, sudo: bool = False) -> dict:
  """Copies a file from a host to this workstation. remotePath is absolute, or relative to Claude's home (~/ works);
  localPath must be absolute, and missing local folders are created. The copy lands under a temporary name and is
  moved into place whole. An existing localPath is replaced only with overwrite. sudo reads the file as root, for
  files Claude's account cannot read. Folders are refused; archive one with run first. Returns host, remotePath,
  localPath, bytes."""
  connection = connectionTo(resolveHost(host))
  try:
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
  owner and mode, a new one is root:root with mode 644 (change either with run). Returns host, remotePath,
  localPath, bytes."""
  connection = connectionTo(resolveHost(host))
  try:
    return linuxFiles.putFile(connection, localPath, remotePath, overwrite, sudo)
  except hostFailures as error:
    raise ToolError(str(error)) from error


@server.tool()
def enrollHost(host: str, ownerCredential: str) -> dict:
  """Gives Claude its own account on a Linux host that is not in a domain. Logs in once with ownerCredential, the
  name of the owner's Credential Manager entry for the host (ssh/<address>, or proxmoxProvision/<address>, whose
  root@pam is the Linux root), as root or through sudo with that password. Installs sudo with apt-get when it is
  missing, creates the local claude account (or keeps it) with a new ed25519 key as its only authorized key and
  passwordless sudo, logs in as claude to confirm sudo works, and saves the key as claude/<address>. Running it
  again replaces the key. A host key never seen before is trusted and added to known_hosts; a changed one is
  refused. The owner's entry is left in place. Returns host, account, credential, createdAccount, installedSudo,
  recordedHostKey."""
  target = resolveHost(host)
  try:
    result = linuxEnrollment.enrollLinuxHost(target, readGenericCredential(ownerCredential), ownerCredential)
  except hostFailures as error:
    raise ToolError(str(error)) from error
  with connectionsLock:
    existing = connections.pop(target.name, None)
  if existing is not None:
    existing.close()
  return result
