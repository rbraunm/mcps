"""WinRM (PowerShell remoting) connections to Windows hosts, logged in with Claude's credential."""
import logging
import threading
import time

import requests
from pypsrp.complex_objects import PSInvocationState, RunspacePoolState
from pypsrp.exceptions import AuthenticationError, WinRMError, WinRMTransportError
from pypsrp.powershell import PowerShell, RunspacePool
from pypsrp.wsman import WSMan

from facetClient.secretStore import SecretNotFoundError, readLogin
from facetClient.sshConnection import ConnectionFailure

connectTimeoutSeconds = 15
idleCheckSeconds = 60
localMachinePrefix = ".\\"
transportFailures = (WinRMTransportError, WinRMError, requests.RequestException)
log = logging.getLogger(__name__)


class WindowsCommandError(Exception):
  pass


def qualifiedUserName(userName):
  """A bare local account name is qualified with the local machine (dot, backslash, name): in a logon session
  without credentials (an S4U scheduled task) Windows' NTLM provider rejects it unqualified, while a domain or
  host qualified name is accepted."""
  if "\\" in userName or "@" in userName:
    return userName
  return localMachinePrefix + userName


class WinRMConnection:
  def __init__(self, host, login=None):
    """login is (userName, password) to use instead of Claude's credential for the host."""
    self.host = host
    self.login = login
    self.pool = None
    self.lastUsed = 0.0
    self.lock = threading.Lock()

  def credentials(self):
    if self.login is not None:
      return self.login
    try:
      return readLogin(self.host.credentialPath)
    except SecretNotFoundError as error:
      raise ConnectionFailure(f"{self.host.name} is not enrolled: {error}") from error

  def openPool(self):
    userName, password = self.credentials()
    wsman = WSMan(self.host.address, username=qualifiedUserName(userName), password=password, ssl=False, auth="ntlm",
      encryption="always", connection_timeout=connectTimeoutSeconds)
    pool = RunspacePool(wsman)
    try:
      pool.open()
    except AuthenticationError as error:
      raise ConnectionFailure(f"{self.host.name} rejected the login for {userName}") from error
    except transportFailures as error:
      raise ConnectionFailure(f"WinRM to {self.host.name} ({self.host.address}) failed: {error}") from error
    log.info("connected to %s over WinRM", self.host.name)
    return pool

  def discardPool(self):
    """Closes the pool's shell on the host; a pool whose shell is already gone is only dropped."""
    pool, self.pool = self.pool, None
    if pool is None:
      return
    try:
      pool.close()
    except transportFailures as error:
      log.warning("could not close the WinRM shell on %s (it may already be gone): %s", self.host.name, error)

  def activePool(self):
    """The cached pool, checked with the host after idling and replaced when gone. The check waits less than the
    ~120 seconds after which Windows drops an idle connection: the encrypted session dies with it, and a command sent
    over the dead connection fails with HTTP 400 (and may have run), where a probe that fails just opens a new pool."""
    if self.pool is not None and self.pool.state == RunspacePoolState.OPENED and (
        time.monotonic() - self.lastUsed > idleCheckSeconds):
      try:
        isAlive = self.pool.is_alive(timeout=connectTimeoutSeconds)
      except transportFailures:
        isAlive = False
      if not isAlive:
        log.info("the WinRM shell on %s expired; opening a new one", self.host.name)
        self.discardPool()
    if self.pool is None or self.pool.state != RunspacePoolState.OPENED:
      self.discardPool()
      self.pool = self.openPool()
    return self.pool

  def runScript(self, script, parameters=None):
    """Runs a PowerShell script with named parameters; returns its output as text. Raises WindowsCommandError if it
    wrote errors. Parameters travel as data, never as script text; a script that may have run is never resent.
    The scripts run in a local scope: the pool's runspace is reused, and without it a script's variables, typed
    parameters included, persist into every later script (a [string]$size left by one script made another's size
    comparisons compare text)."""
    with self.lock:
      pipeline = PowerShell(self.activePool())
      pipeline.add_script(script, use_local_scope=True)
      for name, value in (parameters or {}).items():
        pipeline.add_parameter(name, value)
      try:
        output = pipeline.invoke()
      except transportFailures as error:
        self.discardPool()
        raise ConnectionFailure(f"WinRM to {self.host.name} failed during a command (it may have run): {error}") from error
      finally:
        self.lastUsed = time.monotonic()
      if pipeline.state in (PSInvocationState.COMPLETED, PSInvocationState.STOPPED, PSInvocationState.FAILED):
        try:
          pipeline.close()
        except transportFailures as error:
          log.warning("could not release a finished pipeline on %s: %s", self.host.name, error)
    if pipeline.had_errors:
      raise WindowsCommandError(f"a command on {self.host.name} failed: "
        + "\n".join(str(record) for record in pipeline.streams.error))
    return "\n".join(str(item) for item in output)

  def close(self):
    with self.lock:
      self.discardPool()
