"""Jobs on Linux hosts: commands run detached from the SSH session, in a job folder under Claude's home that
records each entry's output and exit code, so a job outlives the tool call and the MCP server."""
import base64
import logging
import re
import secrets
import time

from facetClient.jobOutput import boundedText

jobsFolder = ".facet/jobs"
jobNamePattern = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
entryFilePattern = re.compile(r"^(\d+)\.sh$")
retentionDays = 7
pollSeconds = 0.25
cancelGraceSeconds = 10
syntaxExitCode = 3
log = logging.getLogger(__name__)


class JobError(Exception):
  pass


def newJobName():
  return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)


def validateJobName(jobName):
  if not jobNamePattern.match(jobName):
    raise JobError(f"{jobName!r} is not a facet job name")


def runnerScript(entryCount):
  """The POSIX shell script that sources each entry in one shell, stopping after the first that fails."""
  lines = [
    'facetJobDirectory="$1"',
    'facetRecord() { printf "%s\\n" "$2" > "$facetJobDirectory/$1.part" && mv "$facetJobDirectory/$1.part" "$facetJobDirectory/$1"; }',
    'facetEntry=0',
    'facetFinish() {',
    '  facetStatus=$?',
    '  if [ "$facetEntry" -gt 0 ] && [ ! -e "$facetJobDirectory/$facetEntry.exit" ]; then',
    '    facetRecord "$facetEntry.exit" "$facetStatus"',
    '  fi',
    '  facetRecord finished "$(date -u +%Y-%m-%dT%H:%M:%SZ)"',
    '}',
    'trap facetFinish EXIT',
    'trap "exit 143" TERM',
    'facetRecord started "$(date -u +%Y-%m-%dT%H:%M:%SZ)"',
    'facetRecord pid "$$"',
    'cd "$HOME"',
  ]
  for entry in range(1, entryCount + 1):
    lines += [
      f'facetEntry={entry}',
      f'. "$facetJobDirectory/{entry}.sh" > "$facetJobDirectory/{entry}.stdout" 2> "$facetJobDirectory/{entry}.stderr" < /dev/null',
      'facetStatus=$?',
      f'facetRecord {entry}.exit "$facetStatus"',
      '[ "$facetStatus" -eq 0 ] || exit "$facetStatus"',
    ]
  return "\n".join(lines) + "\n"


def encodedFileLine(fileName, text):
  return f"printf '%s' '{base64.b64encode(text.encode('utf-8')).decode('ascii')}' | base64 -d > {fileName}"


def launcherScript(jobName, shell, entries):
  """Writes the job folder, checks every entry parses, prunes old finished jobs, and starts the runner in its own
  session. Exits with syntaxExitCode, printing each entry that does not parse, before anything runs."""
  entryNumbers = " ".join(str(entry) for entry in range(1, len(entries) + 1))
  lines = [
    'set -e',
    'umask 077',
    f'facetJobs="$HOME/{jobsFolder}"',
    f'jobDirectory="$facetJobs/{jobName}"',
    'mkdir -p "$jobDirectory"',
    'cd "$jobDirectory"',
  ]
  lines += [encodedFileLine(f"{entry}.sh", text) for entry, text in enumerate(entries, 1)]
  lines += [
    encodedFileLine("runner.sh", runnerScript(len(entries))),
    'syntaxFailed=0',
    f'for entry in {entryNumbers}; do',
    f'  if ! {shell} -n "$entry.sh" 2> "$entry.syntax"; then',
    '    syntaxFailed=1',
    '    printf "entry %s: %s\\n" "$entry" "$(cat "$entry.syntax")"',
    '  fi',
    'done',
    'if [ "$syntaxFailed" -eq 1 ]; then',
    '  cd "$facetJobs"',
    '  rm -rf "$jobDirectory"',
    f'  exit {syntaxExitCode}',
    'fi',
    'for oldJob in "$facetJobs"/*/; do',
    '  if [ -e "$oldJob/finished" ] && [ -n "$(find "$oldJob/finished" -mtime +' + str(retentionDays) + ')" ]; then',
    '    rm -rf "$oldJob"',
    '  fi',
    'done',
    f'setsid {shell} runner.sh "$jobDirectory" < /dev/null > runner.log 2>&1 &',
    'waited=0',
    'while [ ! -e pid ]; do',
    '  waited=$((waited + 1))',
    '  if [ "$waited" -gt 200 ]; then',
    '    echo "the job runner did not start:" >&2',
    '    cat runner.log >&2',
    '    exit 4',
    '  fi',
    '  sleep 0.05',
    'done',
  ]
  return "\n".join(lines) + "\n"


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

  def isRunnerAlive(self, pid, jobName):
    try:
      with self.sftp.open(f"/proc/{pid}/cmdline", "rb") as commandLine:
        return jobName.encode("ascii") in commandLine.read()
    except FileNotFoundError:
      return False


def jobState(files, directory, jobName, names):
  if "cancelled" in names:
    return "cancelled"
  if "finished" in names:
    return None
  if "pid" not in names:
    raise JobError(f"job {jobName} has no runner pid; it never started")
  return "running" if files.isRunnerAlive(files.readText(f"{directory}/pid"), jobName) else "lost"


def readJob(files, directory, jobName, outputLimit):
  """The job's state, timestamps, and each started entry's exit code, with its output bounded to outputLimit bytes
  per stream, or without output when outputLimit is None."""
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
      size = files.size(path)
      text, isTruncated, isValid = boundedText(lambda offset, length: files.readRange(path, offset, length), size,
        outputLimit, exitCode is not None)
      step[stream] = text
      if isTruncated:
        step[f"{stream}Truncated"] = {"totalBytes": size, "path": path}
      if not isValid:
        step[f"{stream}InvalidUTF8"] = True
  state = jobState(files, directory, jobName, names)
  if state is None:
    state = "completed" if all(step["exitCode"] == 0 for step in steps) else "failed"
  result = {"state": state, "started": files.readText(f"{directory}/started") if "started" in names else None}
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

  def homeDirectory(self, sftp):
    return sftp.normalize(".")

  def start(self, entries):
    """Starts entries as a job; returns its name. Raises JobError, before anything runs, if an entry does not parse."""
    for entry, text in enumerate(entries, 1):
      if not text.strip():
        raise JobError(f"entry {entry} is empty")
      if "\r" in text:
        raise JobError(f"entry {entry} contains a carriage return; Linux shells read it as part of the command")
    jobName = newJobName()
    script = launcherScript(jobName, self.host.shell, entries).encode("utf-8")
    exitCode, output, errors = self.connection.execute(f"{self.host.shell} -s", script)
    if exitCode == syntaxExitCode:
      raise JobError("nothing ran; these entries do not parse:\n" + output.decode("utf-8", errors="replace").strip())
    if exitCode != 0:
      raise JobError(f"starting a job on {self.host.name} failed (exit {exitCode}): "
        + errors.decode("utf-8", errors="replace").strip())
    log.info("started job %s with %d entries", self.jobID(jobName), len(entries))
    return jobName

  def read(self, jobName, wait, outputLimit):
    validateJobName(jobName)
    with self.connection.sftp() as sftp:
      directory = f"{self.homeDirectory(sftp)}/{jobsFolder}/{jobName}"
      files = SFTPFiles(sftp)
      try:
        names = files.names(directory)
      except FileNotFoundError:
        raise JobError(f"no job {self.jobID(jobName)}") from None
      deadline = time.monotonic() + wait
      while "finished" not in names and time.monotonic() < deadline:
        time.sleep(pollSeconds)
        names = files.names(directory)
      result = {"host": self.host.name, "jobID": self.jobID(jobName)}
      result.update(readJob(files, directory, jobName, outputLimit))
    log.info("job %s is %s", self.jobID(jobName), result["state"])
    return result

  def list(self):
    with self.connection.sftp() as sftp:
      jobsDirectory = f"{self.homeDirectory(sftp)}/{jobsFolder}"
      files = SFTPFiles(sftp)
      try:
        jobNames = sorted(name for name in files.names(jobsDirectory) if jobNamePattern.match(name))
      except FileNotFoundError:
        return []
      jobs = []
      for jobName in jobNames:
        summary = readJob(files, f"{jobsDirectory}/{jobName}", jobName, None)
        jobs.append({"jobID": self.jobID(jobName), "state": summary["state"], "started": summary["started"],
          "finished": summary.get("finished"), "entries": len(summary["steps"]) + summary.get("skipped", 0)})
      return jobs

  def cancel(self, jobName):
    validateJobName(jobName)
    directory = f"$HOME/{jobsFolder}/{jobName}"
    script = (f'cd "{directory}" || exit 10\n'
      '[ -e finished ] && exit 11\n'
      'if ! sudo -n kill -TERM -- "-$(cat pid)"; then\n'
      '  [ -e finished ] && exit 11\n'
      '  exit 12\n'
      'fi\n'
      'date -u +%Y-%m-%dT%H:%M:%SZ > cancelled\n'
      'waited=0\n'
      f'while kill -0 "$(cat pid)" 2>/dev/null && [ "$waited" -lt {cancelGraceSeconds * 10} ]; do\n'
      '  waited=$((waited + 1)); sleep 0.1\n'
      'done\n'
      'if kill -0 "$(cat pid)" 2>/dev/null; then sudo -n kill -KILL -- "-$(cat pid)"; echo killed; fi\n'
      '[ -e finished ] || date -u +%Y-%m-%dT%H:%M:%SZ > finished\n')
    exitCode, output, errors = self.connection.execute(f"{self.host.shell} -s", script.encode("utf-8"),
      timeoutSeconds=cancelGraceSeconds + 30)
    if exitCode == 10:
      raise JobError(f"no job {self.jobID(jobName)}")
    if exitCode == 11:
      raise JobError(f"job {self.jobID(jobName)} already finished")
    if exitCode == 12:
      raise JobError(f"job {self.jobID(jobName)} has no running process to stop (its runner died without "
        "recording a finish): " + errors.decode("utf-8", errors="replace").strip())
    if exitCode != 0:
      raise JobError(f"cancelling {self.jobID(jobName)} failed (exit {exitCode}): "
        + errors.decode("utf-8", errors="replace").strip())
    if output.strip() == b"killed":
      log.warning("job %s ignored SIGTERM for %ds and was killed", self.jobID(jobName), cancelGraceSeconds)
    log.info("cancelled job %s", self.jobID(jobName))
    return self.read(jobName, 0, None)
