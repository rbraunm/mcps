"""SSH connections to Linux hosts, logged in with Claude's credential from Credential Manager."""
import io
import logging
import os
import socket
import threading
import time

import paramiko

from facetClient.credentials import CredentialError, readGenericCredential

knownHostsPath = os.path.join(os.path.expanduser("~"), ".ssh", "known_hosts")
privateKeyPrefix = "-----BEGIN OPENSSH PRIVATE KEY-----"
connectTimeoutSeconds = 15
connectAttempts = 3
keepaliveSeconds = 30
outputChunkBytes = 1048576
pollSeconds = 0.01
sftpTimeoutSeconds = 120
log = logging.getLogger(__name__)


class ConnectionFailure(Exception):
  pass


class RecordNewHostKey(paramiko.MissingHostKeyPolicy):
  """Trusts a host key never seen before and appends it to known_hosts; a changed key is still refused."""

  def missing_host_key(self, client, hostname, key):
    with open(knownHostsPath, "rb") as knownHosts:
      content = knownHosts.read()
    with open(knownHostsPath, "ab") as knownHosts:
      if content and not content.endswith(b"\n"):
        knownHosts.write(b"\n")
      knownHosts.write(f"{hostname} {key.get_name()} {key.get_base64()}\n".encode("ascii"))
    log.warning("recorded the new host key of %s (%s) in %s", hostname, key.get_name(), knownHostsPath)


class SSHConnection:
  def __init__(self, host, login=None, acceptNewHostKey=False):
    """login is (userName, secret) to use instead of Claude's credential for the host."""
    self.host = host
    self.login = login
    self.acceptNewHostKey = acceptNewHostKey
    self.client = None
    self.lock = threading.Lock()

  def credentials(self):
    if self.login is not None:
      return self.login
    try:
      return readGenericCredential(self.host.credentialTarget)
    except CredentialError as error:
      raise ConnectionFailure(f"{self.host.name} is not enrolled: {error}") from error

  def openClient(self):
    userName, secret = self.credentials()
    credentialArguments = {"password": secret}
    if secret.startswith(privateKeyPrefix):
      credentialArguments = {"pkey": paramiko.Ed25519Key.from_private_key(io.StringIO(secret))}
    for attempt in range(1, connectAttempts + 1):
      client = paramiko.SSHClient()
      client.load_system_host_keys(knownHostsPath)
      client.set_missing_host_key_policy(RecordNewHostKey() if self.acceptNewHostKey else paramiko.RejectPolicy())
      try:
        client.connect(self.host.address, username=userName, look_for_keys=False, allow_agent=False,
          timeout=connectTimeoutSeconds, banner_timeout=connectTimeoutSeconds, auth_timeout=connectTimeoutSeconds,
          **credentialArguments)
      except (socket.timeout, ConnectionRefusedError, paramiko.ssh_exception.NoValidConnectionsError) as error:
        client.close()
        if attempt == connectAttempts:
          raise ConnectionFailure(f"cannot reach {self.host.name} ({self.host.address}) over SSH after "
            f"{connectAttempts} attempts: {error}") from error
        log.warning("SSH connect to %s failed (attempt %d of %d): %s", self.host.name, attempt, connectAttempts, error)
        time.sleep(attempt)
      except paramiko.AuthenticationException as error:
        client.close()
        whose = f"the login for {userName}" if self.login is not None else f"Claude's login ({self.host.credentialTarget})"
        raise ConnectionFailure(f"{self.host.name} rejected {whose}") from error
      except (paramiko.SSHException, EOFError) as error:
        client.close()
        raise ConnectionFailure(f"SSH to {self.host.name} ({self.host.address}) failed: {error!r}") from error
      else:
        client.get_transport().set_keepalive(keepaliveSeconds)
        log.info("connected to %s over SSH", self.host.name)
        return client

  def activeClient(self):
    with self.lock:
      transport = self.client.get_transport() if self.client else None
      if transport is None or not transport.is_active():
        self.client = self.openClient()
      return self.client

  def streamCommand(self, command, writeOutput, standardInput=b"", timeoutSeconds=60):
    """Runs command with no terminal, stdout to writeOutput as it arrives; returns (exitCode, stderrBytes)."""
    channel = self.activeClient().get_transport().open_session()
    try:
      channel.settimeout(timeoutSeconds)
      channel.exec_command(command)
      if standardInput:
        channel.sendall(standardInput)
      channel.shutdown_write()
      errorChunks = []
      lastActivity = time.monotonic()
      while True:
        isActive = False
        while channel.recv_ready():
          writeOutput(channel.recv(outputChunkBytes))
          isActive = True
        while channel.recv_stderr_ready():
          errorChunks.append(channel.recv_stderr(outputChunkBytes))
          isActive = True
        if channel.exit_status_ready() and channel.eof_received and not (channel.recv_ready()
            or channel.recv_stderr_ready()):
          return channel.recv_exit_status(), b"".join(errorChunks)
        if isActive:
          lastActivity = time.monotonic()
        elif time.monotonic() - lastActivity > timeoutSeconds:
          raise ConnectionFailure(f"a command on {self.host.name} produced nothing for {timeoutSeconds}s")
        else:
          time.sleep(pollSeconds)
    except socket.timeout as error:
      raise ConnectionFailure(f"{self.host.name} stopped accepting input for {timeoutSeconds}s") from error
    finally:
      channel.close()

  def execute(self, command, standardInput=b"", timeoutSeconds=60):
    """Runs command (no terminal); returns (exitCode, stdoutBytes, stderrBytes)."""
    outputChunks = []
    exitCode, errors = self.streamCommand(command, outputChunks.append, standardInput, timeoutSeconds)
    return exitCode, b"".join(outputChunks), errors

  def sftp(self):
    sftp = self.activeClient().open_sftp()
    sftp.get_channel().settimeout(sftpTimeoutSeconds)
    return sftp

  def close(self):
    with self.lock:
      if self.client:
        self.client.close()
        self.client = None
