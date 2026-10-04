"""Jobs on Linux hosts: entries run detached under a supervisor that records them in a job folder."""
import base64
import logging
import re
import secrets
import time

from facetClient.jobOutput import boundedText

jobsFolder = ".facet/jobs"
jobNamePattern = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
entryFilePattern = re.compile(r"^(\d+)\.(sh|ps1)$")
retentionMinutes = 7 * 24 * 60
pollSeconds = 0.25
livenessCheckSeconds = 2
cancelGraceSeconds = 10
syntaxExitCode = 3
startFailedExitCode = 4
folderFailedExitCode = 5
timestampCommand = "date -u +%Y-%m-%dT%H:%M:%SZ"
recordFunction = ('facetRecord() { printf "%s\\n" "$2" > "$facetJobDirectory/$1.part" '
  '&& mv -f "$facetJobDirectory/$1.part" "$facetJobDirectory/$1"; }')
log = logging.getLogger(__name__)


class JobError(Exception):
  pass


class EntriesRejected(JobError):
  """Entries that do not parse; the message quotes them, so it stays out of the log."""


def newJobName():
  return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)


def validateJobName(jobName):
  if not jobNamePattern.match(jobName):
    raise JobError(f"{jobName!r} is not a facet job name")


def runnerIsJobCheck(pidVariable, jobName):
  """Shell test that the process pidVariable names is still this job's supervisor, not a reused pid."""
  return (f'{{ [ -n "${pidVariable}" ] && tr "\\000" " " < "/proc/${pidVariable}/cmdline" 2>/dev/null '
    f'| grep -qF "{jobName}"; }}')


def entriesScript(entryCount):
  """The shell that sources each entry in turn, stopping after the first that exits non-zero."""
  lines = ['facetJobDirectory="$1"', 'set --', recordFunction, 'cd "$HOME"']
  for entry in range(1, entryCount + 1):
    lines += [
      f'. "$facetJobDirectory/{entry}.sh" > "$facetJobDirectory/{entry}.stdout" '
      f'2> "$facetJobDirectory/{entry}.stderr" < /dev/null',
      'facetStatus=$?',
      f'facetRecord {entry}.exit "$facetStatus"',
      '[ "$facetStatus" -eq 0 ] || exit "$facetStatus"',
    ]
  return "\n".join(lines) + "\n"


def runnerScript(shell, entryCount):
  """The supervisor: runs the entries shell with the caller's umask, then records whatever that shell left undone."""
  entryNumbers = " ".join(str(entry) for entry in range(1, entryCount + 1))
  lines = [
    'facetJobDirectory="$1"',
    recordFunction,
    'facetRecord pid "$$"',
    f'facetRecord started "$({timestampCommand})"',
    'trap : TERM',
    'umask "$2"',
    f'{shell} "$facetJobDirectory/entries.sh" "$facetJobDirectory" < /dev/null',
    'facetStatus=$?',
    'facetLast=0',
    f'for facetEntry in {entryNumbers}; do',
    '  if [ -e "$facetJobDirectory/$facetEntry.stdout" ]; then facetLast=$facetEntry; fi',
    'done',
    'if [ "$facetLast" -gt 0 ] && [ ! -e "$facetJobDirectory/$facetLast.exit" ]; then',
    '  facetRecord "$facetLast.exit" "$facetStatus"',
    'fi',
    f'facetRecord finished "$({timestampCommand})"',
  ]
  return "\n".join(lines) + "\n"


def encodedFileLine(fileName, text):
  return f"facetWrite {fileName} '{base64.b64encode(text.encode('utf-8')).decode('ascii')}'"


def launcherScript(jobName, shell, entries):
  """Writes the job folder, refuses entries that do not parse, prunes old jobs, and starts the supervisor."""
  entryNumbers = " ".join(str(entry) for entry in range(1, len(entries) + 1))
  parseCommand = "bash -O extglob -n" if shell == "bash" else "sh -n"
  removeJob = 'cd "$facetJobs" && rm -rf "$jobDirectory"'
  lines = [
    'facetUmask=$(umask)',
    'umask 077',
    f'facetJobs="$HOME/{jobsFolder}"',
    f'jobDirectory="$facetJobs/{jobName}"',
    f'mkdir -p "$jobDirectory" || exit {folderFailedExitCode}',
    f'cd "$jobDirectory" || exit {folderFailedExitCode}',
    f'facetWrite() {{ printf "%s" "$2" | base64 -d > "$1" || exit {folderFailedExitCode}; }}',
  ]
  lines += [encodedFileLine(f"{entry}.sh", text) for entry, text in enumerate(entries, 1)]
  lines += [
    encodedFileLine("entries.sh", entriesScript(len(entries))),
    encodedFileLine("runner.sh", runnerScript(shell, len(entries))),
    'syntaxFailed=0',
    f'for entry in {entryNumbers}; do',
    f'  if ! {parseCommand} "$entry.sh" 2> "$entry.syntax"; then',
    '    syntaxFailed=1',
    '    printf "entry %s: %s\\n" "$entry" "$(cat "$entry.syntax")"',
    '  fi',
    'done',
    f'if [ "$syntaxFailed" -eq 1 ]; then {removeJob}; exit {syntaxExitCode}; fi',
    'for oldJob in "$facetJobs"/*/; do',
    '  [ -d "$oldJob" ] || continue',
    '  oldName=$(basename "$oldJob")',
    f'  [ "$oldName" = "{jobName}" ] && continue',
    '  if [ -e "$oldJob/finished" ]; then',
    '    marker="$oldJob/finished"',
    '  else',
    '    oldPid=$(cat "$oldJob/pid" 2>/dev/null)',
    '    if ' + runnerIsJobCheck("oldPid", "$oldName") + '; then continue; fi',
    '    marker="$oldJob"',
    '  fi',
    f'  if [ -n "$(find "$marker" -maxdepth 0 -mmin +{retentionMinutes})" ]; then rm -rf "$oldJob"; fi',
    'done',
    f'if ! setsid -f {shell} runner.sh "$jobDirectory" "$facetUmask" < /dev/null > runner.log 2>&1; then',
    f'  cat runner.log >&2; {removeJob}; exit {startFailedExitCode}',
    'fi',
    'waited=0',
    'while [ ! -e pid ]; do',
    '  waited=$((waited + 1))',
    '  if [ "$waited" -gt 200 ]; then',
    f'    echo "the job runner did not start:" >&2; cat runner.log >&2; {removeJob}; exit {startFailedExitCode}',
    '  fi',
    '  sleep 0.05',
    'done',
  ]
  return "\n".join(lines) + "\n"


def cancelScript(jobName):
  """Stops the job's process group if its supervisor is still running, escalating to SIGKILL after a grace period."""
  return "\n".join([
    f'cd "$HOME/{jobsFolder}/{jobName}" || exit 10',
    '[ -e finished ] && exit 11',
    'command -v pgrep > /dev/null || { echo "pgrep is not installed" >&2; exit 14; }',
    'facetPid=$(cat pid 2>/dev/null)',
    'if ! ' + runnerIsJobCheck("facetPid", jobName) + '; then [ -e finished ] && exit 11; exit 12; fi',
    'sudo -n kill -TERM -- "-$facetPid" || exit 13',
    f'{timestampCommand} > cancelled',
    'waited=0',
    f'while pgrep -g "$facetPid" > /dev/null && [ "$waited" -lt {cancelGraceSeconds * 10} ]; do',
    '  waited=$((waited + 1)); sleep 0.1',
    'done',
    'if pgrep -g "$facetPid" > /dev/null; then sudo -n kill -KILL -- "-$facetPid"; echo killed; fi',
    f'[ -e finished ] || {timestampCommand} > finished',
  ]) + "\n"


class SFTPFiles:
  """A job folder's files over SFTP."""

  def __init__(self, sftp):
    self.sftp = sftp

  def names(self, directory):
    return set(self.sftp.listdir(directory))

  def size(self, path):
    return self.sftp.stat(path).st_size

  def readRange(self, path, offset, length):
    with self.sftp.open(path, "rb") as remoteFile:
      remoteFile.seek(offset)
      return remoteFile.read(length)

  def readText(self, path):
    with self.sftp.open(path, "rb") as remoteFile:
      return remoteFile.read().decode("utf-8").strip()

  def readTextIfPresent(self, path):
    try:
      return self.readText(path)
    except FileNotFoundError:
      return None

  def isRunnerAlive(self, pid, jobName):
    try:
      with self.sftp.open(f"/proc/{pid}/cmdline", "rb") as commandLine:
        return jobName.encode("ascii") in commandLine.read()
    except FileNotFoundError:
      return False


def runnerAlive(files, directory, jobName):
  pid = files.readTextIfPresent(f"{directory}/pid")
  return pid is not None and files.isRunnerAlive(pid, jobName)


def readJob(files, directory, jobName, outputLimit):
  """State, timestamps, and each started entry's exit code and output (none when outputLimit is None)."""
  isAlive = runnerAlive(files, directory, jobName)
  names = files.names(directory)
  entryCount = sum(1 for name in names if entryFilePattern.match(name))
  steps = []
  for entry in range(1, entryCount + 1):
    if f"{entry}.stdout" not in names:
      break
    exitCode = int(files.readText(f"{directory}/{entry}.exit")) if f"{entry}.exit" in names else None
    step = {"exitCode": exitCode}
    steps.append(step)
    if outputLimit is None:
      continue
    for stream in ("stdout", "stderr"):
      path = f"{directory}/{entry}.{stream}"
      if f"{entry}.{stream}" not in names:
        step[stream] = ""
        continue
      size = files.size(path)
      text, isTruncated, isValid = boundedText(lambda offset, length: files.readRange(path, offset, length), size,
        outputLimit, exitCode is not None)
      step[stream] = text
      if isTruncated:
        step[f"{stream}Truncated"] = {"totalBytes": size, "path": path}
      if not isValid:
        step[f"{stream}InvalidUTF8"] = True
  if "cancelled" in names:
    state = "cancelled"
  elif "finished" in names:
    state = "completed" if all(step["exitCode"] == 0 for step in steps) else "failed"
  else:
    state = "running" if isAlive else "lost"
  result = {"state": state, "started": files.readTextIfPresent(f"{directory}/started"), "entries": entryCount}
  if "finished" in names:
    result["finished"] = files.readText(f"{directory}/finished")
  if state != "running" and len(steps) < entryCount:
    result["skipped"] = entryCount - len(steps)
  result["steps"] = steps
  return result


class LinuxJobs:
  def __init__(self, connection):
    self.connection = connection
    self.host = connection.host

  def jobID(self, jobName):
    return f"{self.host.name}/{jobName}"

  def start(self, entries):
    """Starts entries as a job and returns its name; raises EntriesRejected, before anything runs, if one does not parse."""
    for entry, text in enumerate(entries, 1):
      if not text.strip():
        raise JobError(f"entry {entry} is empty")
      if "\r" in text:
        raise JobError(f"entry {entry} contains a carriage return; Linux shells read it as part of the command")
    jobName = newJobName()
    script = launcherScript(jobName, self.host.shell, entries).encode("utf-8")
    exitCode, output, errors = self.connection.execute(f"{self.host.shell} -s", script)
    if exitCode == syntaxExitCode:
      raise EntriesRejected("nothing ran; these entries do not parse:\n" + output.decode("utf-8", errors="replace").strip())
    if exitCode != 0:
      reason = {startFailedExitCode: "the job runner did not start", folderFailedExitCode: "the job folder could not be written"}
      raise JobError(f"starting a job on {self.host.name} failed (exit {exitCode}"
        + (f", {reason[exitCode]}" if exitCode in reason else "") + "): "
        + errors.decode("utf-8", errors="replace").strip())
    log.info("started job %s with %d entries", self.jobID(jobName), len(entries))
    return jobName

  def read(self, jobName, wait, outputLimit):
    validateJobName(jobName)
    with self.connection.sftp() as sftp:
      directory = f"{sftp.normalize('.')}/{jobsFolder}/{jobName}"
      files = SFTPFiles(sftp)
      try:
        names = files.names(directory)
      except FileNotFoundError:
        raise JobError(f"no job {self.jobID(jobName)}") from None
      deadline = time.monotonic() + wait
      nextLivenessCheck = time.monotonic() + livenessCheckSeconds
      while "finished" not in names and time.monotonic() < deadline:
        time.sleep(pollSeconds)
        names = files.names(directory)
        if "finished" not in names and time.monotonic() >= nextLivenessCheck:
          if not runnerAlive(files, directory, jobName):
            break
          nextLivenessCheck = time.monotonic() + livenessCheckSeconds
      result = {"host": self.host.name, "jobID": self.jobID(jobName)}
      result.update(readJob(files, directory, jobName, outputLimit))
    log.info("job %s is %s", self.jobID(jobName), result["state"])
    return result

  def list(self):
    with self.connection.sftp() as sftp:
      jobsDirectory = f"{sftp.normalize('.')}/{jobsFolder}"
      files = SFTPFiles(sftp)
      try:
        jobNames = sorted(name for name in files.names(jobsDirectory) if jobNamePattern.match(name))
      except FileNotFoundError:
        return []
      jobs = []
      for jobName in jobNames:
        summary = readJob(files, f"{jobsDirectory}/{jobName}", jobName, None)
        jobs.append({"jobID": self.jobID(jobName), "state": summary["state"], "started": summary["started"],
          "finished": summary.get("finished"), "entries": summary["entries"]})
      return jobs

  def cancel(self, jobName):
    validateJobName(jobName)
    exitCode, output, errors = self.connection.execute(f"{self.host.shell} -s", cancelScript(jobName).encode("utf-8"),
      timeoutSeconds=cancelGraceSeconds + 30)
    errorText = errors.decode("utf-8", errors="replace").strip()
    failures = {
      10: f"no job {self.jobID(jobName)}",
      11: f"job {self.jobID(jobName)} already finished",
      12: f"job {self.jobID(jobName)} has no running supervisor to stop (it died without recording a finish)",
      13: f"sudo refused to signal job {self.jobID(jobName)}: {errorText}",
      14: f"cannot cancel on {self.host.name}: {errorText}",
    }
    if exitCode in failures:
      raise JobError(failures[exitCode])
    if exitCode != 0:
      raise JobError(f"cancelling {self.jobID(jobName)} failed (exit {exitCode}): {errorText}")
    if output.strip() == b"killed":
      log.warning("job %s ignored SIGTERM for %ds and was killed", self.jobID(jobName), cancelGraceSeconds)
    log.info("cancelled job %s", self.jobID(jobName))
    return self.read(jobName, 0, None)
