"""WinRM (PowerShell remoting) connections to Windows hosts, logged in with Claude's credential."""
import logging
import threading

import requests
from pypsrp.complex_objects import RunspacePoolState
from pypsrp.exceptions import AuthenticationError, WinRMError, WinRMTransportError
from pypsrp.powershell import PowerShell, RunspacePool
from pypsrp.wsman import WSMan

from facetClient.credentials import CredentialError, readGenericCredential
from facetClient.sshConnection import ConnectionFailure

connectTimeoutSeconds = 15
log = logging.getLogger(__name__)


class WindowsCommandError(Exception):
  pass


class WinRMConnection:
  def __init__(self, host, login=None):
    """login is (userName, password) to use instead of Claude's credential for the host."""
    self.host = host
    self.login = login
    self.pool = None
    self.lock = threading.Lock()

  def credentials(self):
    if self.login is not None:
      return self.login
    try:
      return readGenericCredential(self.host.credentialTarget)
    except CredentialError as error:
      raise ConnectionFailure(f"{self.host.name} is not enrolled: {error}") from error

  def openPool(self):
    userName, password = self.credentials()
    wsman = WSMan(self.host.address, username=userName, password=password, ssl=False, auth="ntlm",
      encryption="always", connection_timeout=connectTimeoutSeconds)
    pool = RunspacePool(wsman)
    try:
      pool.open()
    except AuthenticationError as error:
      raise ConnectionFailure(f"{self.host.name} rejected the login for {userName}") from error
    except (WinRMTransportError, WinRMError, requests.RequestException) as error:
      raise ConnectionFailure(f"WinRM to {self.host.name} ({self.host.address}) failed: {error}") from error
    log.info("connected to %s over WinRM", self.host.name)
    return pool

  def activePool(self):
    if self.pool is None or self.pool.state != RunspacePoolState.OPENED:
      self.pool = self.openPool()
    return self.pool

  def runScript(self, script, parameters=None):
    """Runs a PowerShell script with named parameters; returns its output as text. Raises WindowsCommandError if it
    wrote errors. Parameters travel as data, never as script text."""
    with self.lock:
      pipeline = PowerShell(self.activePool())
      pipeline.add_script(script)
      for name, value in (parameters or {}).items():
        pipeline.add_parameter(name, value)
      try:
        output = pipeline.invoke()
      except (WinRMTransportError, WinRMError, requests.RequestException) as error:
        self.pool = None
        raise ConnectionFailure(f"WinRM to {self.host.name} failed during a command: {error}") from error
    if pipeline.had_errors:
      raise WindowsCommandError(f"a command on {self.host.name} failed: "
        + "\n".join(str(record) for record in pipeline.streams.error))
    return "\n".join(str(item) for item in output)

  def close(self):
    with self.lock:
      if self.pool is not None and self.pool.state == RunspacePoolState.OPENED:
        self.pool.close()
      self.pool = None
