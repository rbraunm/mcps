"""A SonicOS REST API session (SonicOS 6.5, /api/sonicos)."""
import contextlib
import json
import re

import requests
import urllib3
from requests.auth import HTTPDigestAuth

from sonicwallClient.credentials import readGenericCredential

requestTimeoutSeconds = 30
commitTimeoutSeconds = 120
# SonicOS echoes CLI commands into its JSON with the CLI's own escapes (a name's spaces become "\ "), which
# are not JSON escapes. Doubling a backslash that starts no JSON escape keeps it literal.
invalidEscape = re.compile(r'\\(?!["\\/bfnrtu])')


class SonicwallError(Exception):
  pass


class NotFoundError(SonicwallError):
  pass


def statusMessages(body):
  information = body.get("status", {}).get("info", [])
  return "; ".join(f"{entry.get('code')}: {entry.get('message')}" for entry in information)


class SonicwallSession:
  """Logs in on entry and out on exit. SonicOS allows one configuration session per administrator, so
  sessions are short: one per operation."""

  def __init__(self, host):
    self.host = host
    self.baseURL = f"https://{host}/api/sonicos"
    self.http = requests.Session()
    # The appliance serves its own self-signed management certificate on the LAN.
    self.http.verify = False
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    # SonicOS reads the first header line starting with "Accept", so Accept must precede Accept-Encoding;
    # requests' default order puts Accept-Encoding first and every call fails with 406.
    self.http.headers.clear()
    self.http.headers.update({
      "Accept": "application/json",
      "Content-Type": "application/json",
      "Accept-Encoding": "identity",
      "User-Agent": "sonicwallClient",
    })

  def __enter__(self):
    userName, password = readGenericCredential(f"sonicwall/{self.host}")
    response = self.http.post(f"{self.baseURL}/auth", auth=HTTPDigestAuth(userName, password),
      json={"override": False}, timeout=requestTimeoutSeconds)
    if not response.ok:
      raise SonicwallError(f"login as {userName} to {self.host} failed ({response.status_code}): {self.describeFailure(response)}")
    return self

  def __exit__(self, *exceptionDetails):
    self.http.delete(f"{self.baseURL}/auth", timeout=requestTimeoutSeconds)
    self.http.close()

  @staticmethod
  def describeFailure(response):
    try:
      return statusMessages(response.json()) or response.reason
    except ValueError:
      return response.text.strip() or response.reason

  def request(self, method, path, body=None, text=None, timeout=requestTimeoutSeconds):
    arguments = {"timeout": timeout}
    if text is not None:
      arguments["data"] = text
      arguments["headers"] = {"Content-Type": "text/plain"}
    elif body is not None:
      arguments["json"] = body
    response = self.http.request(method, f"{self.baseURL}/{path}", **arguments)
    try:
      reply = json.loads(invalidEscape.sub(r"\\\\", response.text))
    except ValueError:
      raise SonicwallError(f"{method} {path} answered {response.status_code} without JSON: {response.text[:200]!r}") from None
    if not response.ok or reply.get("status", {}).get("success") is False:
      # Reading a name that does not exist fails as the CLI's E_NO_MATCH.
      if method == "GET" and any(entry.get("code") == "E_NO_MATCH" for entry in reply.get("status", {}).get("info", [])):
        raise NotFoundError(f"GET {path}: {statusMessages(reply)}")
      raise SonicwallError(f"{method} {path} failed ({response.status_code}): {statusMessages(reply) or response.reason}")
    return reply

  def get(self, path):
    reply = self.request("GET", path)
    # A missing item comes back as 200 with only a status block (E_NO_CHANGE "... not found").
    if set(reply) == {"status"}:
      raise NotFoundError(f"GET {path}: {statusMessages(reply)}")
    return reply

  def runCLI(self, script):
    """Runs SonicOS CLI lines through /direct/cli; changes are staged like any other API write."""
    return self.request("POST", "direct/cli", text=script)

  def pending(self):
    return self.request("GET", "config/pending")

  @contextlib.contextmanager
  def changes(self):
    """Stages the writes made inside the block and commits them; any error discards everything staged."""
    if self.pending():
      raise SonicwallError("the session already has uncommitted changes; refusing to mix them with new ones")
    try:
      yield
      self.request("POST", "config/pending", timeout=commitTimeoutSeconds)
    except BaseException:
      self.request("DELETE", "config/pending")
      raise
