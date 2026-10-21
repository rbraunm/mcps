"""Jobs on HPE 1920 switches (Comware 5): each job opens its own SSH session with Claude's local user, unlocks the full
command line, runs its entries one CLI line at a time, and keeps its result in memory. Jobs on one switch run one at a
time; the switch has no exit codes, so an entry fails when its output holds a Comware error line (% Unrecognized, Incomplete, Ambiguous,
Wrong or Too many, or Error:)."""
import base64
import logging
import os
import re
import threading
import time

from facetClient import legacySSH
from facetClient.jobOutput import boundedText
from facetClient.linuxJobs import JobError, newJobName, validateJobName
from facetClient.secretStore import hostSecretPath, readLogin

knownHostsPath = os.path.join(os.path.expanduser("~"), ".ssh", "known_hosts")
connectTimeoutSeconds = 15
promptSeconds = 60
cancelWaitSeconds = 10
keptJobs = 50
viewPrompt = r"(<[^<>\r\n]+>|\[[^\[\]\r\n]+\])"
answerPrompt = r"(\[Y/N\]:?|press the enter key\):)"
passwordPrompt = r"Please input password:"
promptPattern = re.compile(rf"({viewPrompt}|{answerPrompt})$")
unlockPromptPattern = re.compile(rf"({answerPrompt}|{passwordPrompt}|{viewPrompt})$")
errorPattern = re.compile(r"^\s*(% (Unrecognized|Incomplete|Ambiguous|Wrong|Too many)|Error:)", re.MULTILINE)
escapePattern = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
log = logging.getLogger(__name__)
jobs = {}
jobsLock = threading.Lock()
hostLocks = {}


class Job:
  def __init__(self, hostName, jobName, entries):
    self.hostName = hostName
    self.jobName = jobName
    self.entries = entries
    self.steps = []
    self.state = "running"
    self.started = None
    self.finished = None
    self.error = None
    self.cancelled = False
    self.session = None
    self.done = threading.Event()


def timestamp():
  return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def hostKeyCheck(address):
  """The check that trusts a host key never seen before and records it in known_hosts; a changed key is refused."""

  def check(hostKeyBlob):
    encoded = base64.b64encode(hostKeyBlob).decode("ascii")
    with open(knownHostsPath, "rb") as knownHosts:
      content = knownHosts.read().decode("utf-8")
    for line in content.splitlines():
      fields = line.split()
      if len(fields) >= 3 and fields[1] == legacySSH.hostKeyAlgorithm and address in fields[0].split(","):
        if fields[2] != encoded:
          raise JobError(f"the host key of {address} changed; it does not match {knownHostsPath}")
        return
    with open(knownHostsPath, "ab") as knownHosts:
      if content and not content.endswith("\n"):
        knownHosts.write(b"\n")
      knownHosts.write(f"{address} {legacySSH.hostKeyAlgorithm} {encoded}\n".encode("ascii"))
    log.warning("recorded the new host key of %s in %s", address, knownHostsPath)

  return check


def clean(text):
  return escapePattern.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


class SwitchSession:
  def __init__(self, host):
    self.host = host
    userName, password = readLogin(host.credentialPath)
    self.shell = legacySSH.connect(host.address, userName, password, hostKeyCheck(host.address),
      timeout=connectTimeoutSeconds)
    try:
      self.readUntil(promptPattern)
      self.unlock()
      output, failed = self.execute("screen-length disable")
      if failed:
        raise JobError(f"{host.name} refused screen-length disable: {output}")
    except BaseException:
      self.shell.close()
      raise

  def readUntil(self, pattern, seconds=promptSeconds):
    """The text received until it ends with pattern; None when seconds pass first."""
    text = ""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
      data = self.shell.receive()
      if data is None:
        continue
      text += data.decode("ascii", errors="replace")
      if pattern.search(clean(text).rstrip()):
        return clean(text)
    return None

  def unlock(self):
    """Turns on the all-command mode; without it the 1920's command line has no configuration commands."""
    unlockPassword = readLogin(hostSecretPath(self.host.name, "developerMode"))[1]
    self.shell.send("_cmdline-mode on\r")
    if self.readUntil(unlockPromptPattern) is None:
      raise JobError(f"{self.host.name} did not ask to confirm the all-command mode")
    self.shell.send("Y\r")
    if self.readUntil(unlockPromptPattern) is None:
      raise JobError(f"{self.host.name} did not ask for the all-command mode password")
    self.shell.send(unlockPassword + "\r")
    answer = self.readUntil(promptPattern)
    if answer is None or "all-command mode" not in answer:
      raise JobError(f"{self.host.name} did not enter the all-command mode (is hosts/{self.host.name}/developerMode right?)")

  def execute(self, line):
    """(output, failed) for one CLI line: the text between its echo and the next prompt."""
    self.shell.send(line + "\r")
    received = self.readUntil(promptPattern)
    if received is None:
      return f"no prompt within {promptSeconds} seconds; the switch may be waiting for an answer", True
    lines = received.rstrip().split("\n")
    if lines and lines[0].strip() == line.strip():
      lines = lines[1:]
    if lines and promptPattern.search(lines[-1].rstrip()):
      lines = lines[:-1]
    output = "\n".join(lines)
    return output, bool(errorPattern.search(output))

  def close(self):
    self.shell.close()


def runJob(host, job):
  with jobsLock:
    hostLock = hostLocks.setdefault(host.name, threading.Lock())
  with hostLock:
    if job.cancelled:
      job.state = "cancelled"
      job.finished = timestamp()
      job.done.set()
      return
    job.started = timestamp()
    try:
      session = SwitchSession(host)
      job.session = session
      try:
        for entry in job.entries:
          output = ""
          failed = False
          for line in entry.split("\n"):
            lineOutput, failed = session.execute(line)
            output += lineOutput + "\n"
            if failed:
              break
          job.steps.append({"exitCode": 1 if failed else 0, "stdout": output.rstrip("\n"), "stderr": ""})
          if failed:
            break
      finally:
        session.close()
      job.state = "failed" if any(step["exitCode"] for step in job.steps) else "completed"
    except (legacySSH.LegacySSHError, JobError, OSError) as error:
      if not job.cancelled:
        job.error = str(error)
        job.state = "failed"
    if job.cancelled:
      job.state = "cancelled"
    job.finished = timestamp()
    log.info("job %s/%s is %s", host.name, job.jobName, job.state)
    job.done.set()


class ComwareConnection:
  def __init__(self, host):
    self.host = host

  def close(self):
    """Nothing stays open between jobs."""


class ComwareJobs:
  def __init__(self, connection):
    self.connection = connection
    self.host = connection.host

  def jobID(self, jobName):
    return f"{self.host.name}/{jobName}"

  def start(self, entries):
    for number, entry in enumerate(entries, 1):
      if not entry.strip() or any(not line.strip() for line in entry.split("\n")):
        raise JobError(f"entry {number} is empty or has an empty line")
    job = Job(self.host.name, newJobName(), entries)
    with jobsLock:
      jobs[job.jobName] = job
      for old in [name for name, other in jobs.items() if other.done.is_set()][:-keptJobs]:
        del jobs[old]
    threading.Thread(target=runJob, args=(self.host, job), daemon=True).start()
    log.info("started job %s with %d entries", self.jobID(job.jobName), len(entries))
    return job.jobName

  def find(self, jobName):
    validateJobName(jobName)
    job = jobs.get(jobName)
    if job is None or job.hostName != self.host.name:
      raise JobError(f"no job {self.jobID(jobName)} (switch jobs are kept in memory and are lost when facet restarts)")
    return job

  def read(self, jobName, wait, outputLimit):
    job = self.find(jobName)
    job.done.wait(wait)
    result = {"host": self.host.name, "jobID": self.jobID(jobName), "state": job.state, "started": job.started,
      "entries": len(job.entries)}
    if job.finished:
      result["finished"] = job.finished
    if job.done.is_set() and len(job.steps) < len(job.entries):
      result["skipped"] = len(job.entries) - len(job.steps)
    if job.error:
      result["error"] = job.error
    steps = []
    for step in job.steps:
      shown = {"exitCode": step["exitCode"]}
      if outputLimit is not None:
        data = step["stdout"].encode("utf-8")
        text, isTruncated, _ = boundedText(lambda offset, length: data[offset:offset + length], len(data), outputLimit, True)
        shown["stdout"] = text
        shown["stderr"] = ""
        if isTruncated:
          shown["stdoutTruncated"] = {"totalBytes": len(data), "path": "in memory only"}
      steps.append(shown)
    result["steps"] = steps
    return result

  def list(self):
    with jobsLock:
      mine = [job for job in jobs.values() if job.hostName == self.host.name]
    return [{"jobID": self.jobID(job.jobName), "state": job.state, "started": job.started, "finished": job.finished,
      "entries": len(job.entries)} for job in mine]

  def cancel(self, jobName):
    job = self.find(jobName)
    if job.done.is_set():
      raise JobError(f"job {self.jobID(jobName)} already finished")
    job.cancelled = True
    if job.session is not None:
      job.session.close()
    job.done.wait(cancelWaitSeconds)
    log.info("cancelled job %s", self.jobID(jobName))
    return self.read(jobName, 0, None)
