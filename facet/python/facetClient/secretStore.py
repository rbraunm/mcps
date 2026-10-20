"""Claude's secret store: an OpenBao KV v2 client authenticated with this workstation's AppRole.

The standard library verifies TLS against the operating system's trust store, which holds the lab CAs; requests would
use its bundled list instead."""
import json
import logging
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from facetClient.credentials import CredentialError, readGenericCredential

log = logging.getLogger(__name__)

addressSetting = "facetOpenBaoAddress"
workstationSetting = "facetWorkstation"
requestTimeoutSeconds = 15
transientAttempts = 3
transientBackoffSeconds = 1.0
maximumTokenMarginSeconds = 30.0
tokenMarginShare = 0.1
validPath = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
unsafeCharacters = re.compile(r"[^A-Za-z0-9._/-]")


class SecretStoreError(Exception):
  pass


class SecretNotFoundError(SecretStoreError):
  pass


class SecretDeniedError(SecretStoreError):
  pass


class SecretStoreSealedError(SecretStoreError):
  pass


class SecretStoreUnreachableError(SecretStoreError):
  pass


def servicePath(credentialName):
  """The OpenBao path for a service login or token known by its old Credential Manager target name."""
  return "services/" + unsafeCharacters.sub("_", credentialName)


def hostSecretPath(hostName, secretName):
  return f"hosts/{hostName}/{secretName}"


def checkedPath(path):
  if not isinstance(path, str) or not validPath.fullmatch(path) or ".." in path.split("/"):
    raise SecretStoreError(f"{path!r} is not a valid secret path (letters, digits, . _ - separated by /)")
  return path


def checkedOwnerPath(host, ownerCredential):
  """ownerCredential must be the host's owner login in OpenBao, never a leftover Credential Manager target."""
  if ownerCredential != hostSecretPath(host.name, "owner"):
    raise SecretStoreError(f"ownerCredential for {host.name} is the OpenBao path {hostSecretPath(host.name, 'owner')}, "
      f"got {ownerCredential!r}")
  return ownerCredential


class SecretStore:
  def __init__(self, address, workstation, sslContext=None, readAppRole=readGenericCredential, clock=time.monotonic,
      sleep=time.sleep):
    if not address.startswith("https://"):
      raise SecretStoreError(f"{addressSetting} must be an https:// address, got {address!r}")
    if not workstation:
      raise SecretStoreError(f"{workstationSetting} must name this workstation's AppRole")
    self.address = address.rstrip("/")
    self.appRoleTarget = f"openbao/approle/{workstation}"
    self.readAppRole = readAppRole
    self.clock = clock
    self.sleep = sleep
    self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=sslContext or ssl.create_default_context()))
    self.lock = threading.Lock()
    self.token = None
    self.tokenExpiry = 0.0

  def send(self, method, apiPath, token=None, body=None):
    """Returns the parsed JSON answer, or {} for an empty one; retries only transient failures."""
    headers = {"Content-Type": "application/json"}
    if token:
      headers["X-Vault-Token"] = token
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    for attempt in range(1, transientAttempts + 1):
      request = urllib.request.Request(f"{self.address}/v1/{apiPath}", data=payload, headers=headers, method=method)
      try:
        with self.opener.open(request, timeout=requestTimeoutSeconds) as response:
          return self.parse(method, apiPath, response.status, response.read())
      except urllib.error.HTTPError as error:
        with error:
          if error.code not in (500, 502, 504) or attempt == transientAttempts:
            self.raiseFailure(method, apiPath, error.code, error.read())
        log.warning("OpenBao %s %s answered %d (attempt %d of %d)", method, apiPath, error.code, attempt,
          transientAttempts)
      except urllib.error.URLError as error:
        if isinstance(error.reason, ssl.SSLError):
          raise SecretStoreUnreachableError(f"{self.address} failed TLS verification: {error.reason}") from error
        self.retryOrRaise(method, apiPath, attempt, error.reason)
      except (TimeoutError, ConnectionError) as error:
        self.retryOrRaise(method, apiPath, attempt, error)
      self.sleep(transientBackoffSeconds * attempt)

  def retryOrRaise(self, method, apiPath, attempt, reason):
    if attempt == transientAttempts:
      raise SecretStoreUnreachableError(f"{self.address} is unreachable after {attempt} attempts: "
        f"{type(reason).__name__}") from None
    log.warning("OpenBao %s %s failed (attempt %d of %d): %s", method, apiPath, attempt, transientAttempts,
      type(reason).__name__)

  def raiseFailure(self, method, apiPath, status, content):
    if status == 503:
      raise SecretStoreSealedError(f"{self.address} is sealed or not ready (503); unseal it")
    if status == 404:
      raise SecretNotFoundError(f"no secret at {apiPath}")
    if status in (401, 403):
      raise SecretDeniedError(f"permission denied for {method} {apiPath} ({status}){self.describe(content)}")
    raise SecretStoreError(f"{method} {apiPath} answered {status}{self.describe(content)}")

  @staticmethod
  def parse(method, apiPath, status, content):
    if not content:
      return {}
    try:
      answer = json.loads(content)
    except ValueError:
      raise SecretStoreError(f"{method} {apiPath} answered {status} without JSON") from None
    if not isinstance(answer, dict):
      raise SecretStoreError(f"{method} {apiPath} answered {status} with a JSON value that is not an object")
    return answer

  @staticmethod
  def describe(content):
    try:
      reasons = json.loads(content).get("errors")
    except (ValueError, AttributeError):
      return ""
    if isinstance(reasons, list) and reasons and all(isinstance(reason, str) for reason in reasons):
      return ": " + "; ".join(reasons)
    return ""

  def login(self):
    try:
      roleID, secretID = self.readAppRole(self.appRoleTarget)
    except CredentialError as error:
      raise SecretStoreError(f"this workstation's AppRole credential is not usable: {error}") from error
    try:
      answer = self.send("POST", "auth/approle/login", body={"role_id": roleID, "secret_id": secretID})
    except SecretDeniedError as error:
      raise SecretDeniedError(f"OpenBao denied the AppRole login {self.appRoleTarget}: {error}") from error
    except SecretNotFoundError as error:
      raise SecretStoreError(f"OpenBao has no AppRole login endpoint at {self.address}") from error
    auth = answer.get("auth")
    if not isinstance(auth, dict) or not isinstance(auth.get("client_token"), str) or not auth["client_token"]:
      raise SecretStoreError("the AppRole login answer carries no client token")
    lease = auth.get("lease_duration")
    if not isinstance(lease, (int, float)) or isinstance(lease, bool) or lease <= 0:
      raise SecretStoreError("the AppRole login answer carries no positive token lease")
    margin = min(maximumTokenMarginSeconds, lease * tokenMarginShare)
    self.token = auth["client_token"]
    self.tokenExpiry = self.clock() + lease - margin
    log.info("logged in to OpenBao as %s; token valid for %d seconds", self.appRoleTarget, lease)

  def currentToken(self):
    with self.lock:
      if self.token is None or self.clock() >= self.tokenExpiry:
        self.login()
      return self.token

  def authorized(self, method, apiPath, body=None):
    return self.send(method, apiPath, token=self.currentToken(), body=body)

  def read(self, path):
    answer = self.authorized("GET", f"secret/data/{quote(checkedPath(path), safe='/')}")
    data = answer.get("data")
    fields = data.get("data") if isinstance(data, dict) else None
    if not isinstance(fields, dict):
      raise SecretStoreError(f"the secret at {path} came back malformed")
    return fields

  def list(self, path):
    answer = self.authorized("LIST", f"secret/metadata/{quote(checkedPath(path), safe='/')}")
    data = answer.get("data")
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, list):
      raise SecretStoreError(f"the listing of {path} came back malformed")
    return keys

  def write(self, path, fields):
    self.authorized("POST", f"secret/data/{quote(checkedPath(path), safe='/')}", body={"data": fields})

  def delete(self, path):
    self.authorized("DELETE", f"secret/metadata/{quote(checkedPath(path), safe='/')}")

  def has(self, path):
    try:
      self.read(path)
    except SecretNotFoundError:
      return False
    return True

  def readLogin(self, path):
    fields = self.read(path)
    missing = [name for name in ("username", "password") if not isinstance(fields.get(name), str) or not fields[name]]
    if missing:
      raise SecretStoreError(f"the secret at {path} lacks the field(s) {', '.join(missing)}")
    return fields["username"], fields["password"]

  def writeLogin(self, path, userName, password, comment):
    self.write(path, {"username": userName, "password": password, "comment": comment})


defaultStoreLock = threading.Lock()
defaultStoreInstance = None


def requireSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SecretStoreError(f"the {name} environment variable is required (the OpenBao secret store setting)")
  return value


def defaultStore():
  global defaultStoreInstance
  with defaultStoreLock:
    if defaultStoreInstance is None:
      defaultStoreInstance = SecretStore(requireSetting(addressSetting), requireSetting(workstationSetting))
    return defaultStoreInstance


def readSecret(path):
  return defaultStore().read(path)


def hasSecret(path):
  return defaultStore().has(path)


def deleteSecret(path):
  defaultStore().delete(path)


def readLogin(path):
  return defaultStore().readLogin(path)


def writeLogin(path, userName, password, comment):
  defaultStore().writeLogin(path, userName, password, comment)
