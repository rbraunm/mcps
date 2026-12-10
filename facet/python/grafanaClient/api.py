"""Grafana HTTP API calls as the service account facet, whose token OpenBao holds."""
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

from facetClient import labSettings
from facetClient.secretStore import readLogin

tokenPath = "services/grafana/facetToken"
requestTimeoutSeconds = 60


class GrafanaError(Exception):
  pass


class GrafanaSession:
  def __init__(self, url=None, readToken=lambda: readLogin(tokenPath)[1], sslContext=None):
    self.url = url or labSettings.services().grafanaURL
    self.token = readToken()
    self.sslContext = sslContext or ssl.create_default_context()

  def call(self, method, path, query=None, body=None):
    target = self.url + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
    if data is not None:
      headers["Content-Type"] = "application/json"
    request = urllib.request.Request(target, data, headers, method=method)
    try:
      with urllib.request.urlopen(request, context=self.sslContext, timeout=requestTimeoutSeconds) as response:
        content = response.read()
    except urllib.error.HTTPError as error:
      raise GrafanaError(f"{method} {path}: HTTP {error.code} {describe(error.read())}") from error
    except (urllib.error.URLError, OSError) as error:
      raise GrafanaError(f"{method} {path}: {error}") from error
    try:
      return json.loads(content) if content else None
    except ValueError as error:
      raise GrafanaError(f"{method} {path}: the answer is not JSON: {content[:200]!r}") from error

  def get(self, path, query=None):
    return self.call("GET", path, query)


def describe(content):
  try:
    answer = json.loads(content)
  except ValueError:
    return content[:300].decode("utf-8", "replace")
  if isinstance(answer, dict):
    return answer.get("message") or answer.get("error") or json.dumps(answer)[:300]
  return json.dumps(answer)[:300]
