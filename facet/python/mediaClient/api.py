"""HTTPS calls to the media stack's web APIs (qBittorrent, Radarr, Sonarr, Prowlarr, Plex), each through the address
services.yaml gives it and with the credential OpenBao holds for it."""
import datetime
import http.cookiejar
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

from facetClient import labSettings
from facetClient.secretStore import readSecret

requestTimeoutSeconds = 60


class MediaError(Exception):
  pass


class WebSession:
  def __init__(self, name, url, headers=None, sslContext=None):
    self.name = name
    self.url = url.rstrip("/")
    self.headers = dict(headers or {})
    self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=sslContext or ssl.create_default_context()),
      urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

  def send(self, method, path, query=None, body=None, form=None, headers=None, content=None):
    target = self.url + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    allHeaders = {"Accept": "application/json", **self.headers, **(headers or {})}
    data = None
    if body is not None:
      data = json.dumps(body).encode()
      allHeaders["Content-Type"] = "application/json"
    elif form is not None:
      data = urllib.parse.urlencode(form, doseq=True).encode()
      allHeaders["Content-Type"] = "application/x-www-form-urlencoded"
    elif content is not None:
      data = content
      allHeaders.setdefault("Content-Type", "application/octet-stream")
    request = urllib.request.Request(target, data, allHeaders, method=method)
    try:
      with self.opener.open(request, timeout=requestTimeoutSeconds) as response:
        return response.read()
    except urllib.error.HTTPError as error:
      raise MediaError(f"{self.name} {method} {path}: HTTP {error.code} {describe(error.read())}") from error
    except (urllib.error.URLError, OSError) as error:
      raise MediaError(f"{self.name} {method} {path}: {error}") from error

  def call(self, method, path, query=None, body=None, form=None, headers=None):
    content = self.send(method, path, query, body, form, headers)
    if not content:
      return None
    try:
      return json.loads(content)
    except ValueError as error:
      raise MediaError(f"{self.name} {method} {path}: the answer is not JSON: {content[:200]!r}") from error

  def text(self, method, path, query=None, form=None):
    return self.send(method, path, query, form=form).decode("utf-8", "replace").strip()

  def get(self, path, query=None):
    return self.call("GET", path, query)


def describe(content):
  try:
    answer = json.loads(content)
  except ValueError:
    return content[:300].decode("utf-8", "replace")
  if isinstance(answer, list):
    return "; ".join(str(entry.get("errorMessage") or entry.get("message") or entry) if isinstance(entry, dict) else str(entry)
      for entry in answer)[:300]
  if isinstance(answer, dict):
    return str(answer.get("message") or answer.get("error") or answer.get("title") or json.dumps(answer))[:300]
  return json.dumps(answer)[:300]


def serviceAddress(name):
  services = labSettings.services()
  return getattr(services, f"{name}URL"), getattr(services, f"{name}Secret")


def secretField(path, field):
  entry = readSecret(path)
  value = entry.get(field)
  if not isinstance(value, str) or not value:
    raise MediaError(f"OpenBao's {path} has no {field}")
  return value


def fromEpoch(seconds):
  if not seconds or seconds < 0:
    return None
  return datetime.datetime.fromtimestamp(seconds, datetime.UTC).isoformat(timespec="seconds")


def requireChoice(name, value, choices):
  if value not in choices:
    raise ValueError(f"{name} is one of {', '.join(map(str, choices))}, not {value!r}")
  return value


def requireIDs(name, values):
  if not isinstance(values, list) or not values or not all(isinstance(value, int) and not isinstance(value, bool) for value in values):
    raise ValueError(f"{name} is a list of one or more whole-number IDs")
  return values
