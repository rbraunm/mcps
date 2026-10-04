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
log = logging.getLogger(__name__)


class ConnectionFailure(Exception):
  pass


class SSHConnection:
  def __init__(self, host):
    self.host = host
    self.client = None
    self.lock = threading.Lock()

  def openClient(self):
    try:
      userName, secret = readGenericCredential(self.host.credentialTarget)
    except CredentialError as error:
      raise ConnectionFailure(f"{self.host.name} is not enrolled: {error}") from error
    credentialArguments = {"password": secret}
    if secret.startswith(privateKeyPrefix):
      credentialArguments = {"pkey": paramiko.Ed25519Key.from_private_key(io.StringIO(secret))}
    for attempt in range(1, connectAttempts + 1):
      client = paramiko.SSHClient()
      client.load_system_host_keys(knownHostsPath)
      client.set_missing_host_key_policy(paramiko.RejectPolicy())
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
        raise ConnectionFailure(f"{self.host.name} rejected Claude's login ({self.host.credentialTarget})") from error
      except paramiko.SSHException as error:
        client.close()
        raise ConnectionFailure(f"SSH to {self.host.name} ({self.host.address}) failed: {error}") from error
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
    """Runs command (no terminal), passing its stdout to writeOutput as it arrives; returns (exitCode, stderrBytes).
    Fails when either stream is silent for timeoutSeconds."""
    channel = self.activeClient().get_transport().open_session()
    try:
      channel.settimeout(timeoutSeconds)
      channel.exec_command(command)
      errorChunks = []
      readerFailures = []

      def readStandardError():
        try:
          errorChunks.append(channel.makefile_stderr("rb").read())
        except Exception as error:
          readerFailures.append(error)

      errorReader = threading.Thread(target=readStandardError)
      errorReader.start()
      if standardInput:
        channel.sendall(standardInput)
      channel.shutdown_write()
      while chunk := channel.recv(outputChunkBytes):
        writeOutput(chunk)
      errorReader.join(timeoutSeconds)
      if errorReader.is_alive():
        raise ConnectionFailure(f"stderr of a command on {self.host.name} did not close within {timeoutSeconds}s")
      if readerFailures:
        raise readerFailures[0]
      return channel.recv_exit_status(), errorChunks[0]
    except socket.timeout as error:
      raise ConnectionFailure(f"a command on {self.host.name} was silent for {timeoutSeconds}s") from error
    finally:
      channel.close()

  def execute(self, command, standardInput=b"", timeoutSeconds=60):
    """Runs command (no terminal); returns (exitCode, stdoutBytes, stderrBytes)."""
    outputChunks = []
    exitCode, errors = self.streamCommand(command, outputChunks.append, standardInput, timeoutSeconds)
    return exitCode, b"".join(outputChunks), errors

  def sftp(self):
    return self.activeClient().open_sftp()

  def close(self):
    with self.lock:
      if self.client:
        self.client.close()
        self.client = None
