"""A Zabbix JSON-RPC API session, logged in as Claude's Zabbix user."""
import json
import ssl
import urllib.error
import urllib.request

from facetClient.secretStore import readLogin

apiURL = "https://iolite.lab.example.test/api_jsonrpc.php"
loginPath = "services/zabbix/iolite"
requestTimeoutSeconds = 60


class ZabbixError(Exception):
  pass


class ZabbixSession:
  """Logs in on entry and out on exit."""

  def __init__(self, url=apiURL, readCredentials=lambda: readLogin(loginPath), sslContext=None):
    self.url = url
    self.readCredentials = readCredentials
    self.sslContext = sslContext or ssl.create_default_context()
    self.token = None

  def __enter__(self):
    userName, password = self.readCredentials()
    self.token = self.call("user.login", {"username": userName, "password": password})
    return self

  def __exit__(self, *exception):
    try:
      self.call("user.logout", [])
    finally:
      self.token = None

  def call(self, method, parameters):
    headers = {"Content-Type": "application/json-rpc"}
    if self.token:
      headers["Authorization"] = "Bearer " + self.token
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": parameters, "id": 1}).encode()
    request = urllib.request.Request(self.url, body, headers)
    try:
      with urllib.request.urlopen(request, context=self.sslContext, timeout=requestTimeoutSeconds) as response:
        answer = json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as error:
      raise ZabbixError(f"{method}: {error}") from error
    if "error" in answer:
      problem = answer["error"]
      raise ZabbixError(f"{method}: {problem.get('message')} {problem.get('data')}")
    return answer["result"]
