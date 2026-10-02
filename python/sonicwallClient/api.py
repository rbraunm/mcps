"""A SonicOS REST API session (SonicOS 6.5, /api/sonicos)."""
import requests
import urllib3
from requests.auth import HTTPDigestAuth

from sonicwallClient.credentials import readGenericCredential

requestTimeoutSeconds = 30


class SonicwallError(Exception):
  pass


def statusMessages(response):
  try:
    information = response.json()["status"]["info"]
  except (ValueError, KeyError, TypeError):
    return response.text.strip() or response.reason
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
      raise SonicwallError(f"login as {userName} to {self.host} failed ({response.status_code}): {statusMessages(response)}")
    return self

  def __exit__(self, *exceptionDetails):
    self.http.delete(f"{self.baseURL}/auth", timeout=requestTimeoutSeconds)
    self.http.close()

  def get(self, path):
    response = self.http.get(f"{self.baseURL}/{path}", timeout=requestTimeoutSeconds)
    if not response.ok:
      raise SonicwallError(f"GET {path} failed ({response.status_code}): {statusMessages(response)}")
    return response.json()
