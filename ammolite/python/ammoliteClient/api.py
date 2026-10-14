"""The ammolite site's admin API, called with an API token kept in Windows Credential Manager."""
import hashlib
import os
from urllib.parse import quote, urlsplit

import requests

from facetClient.credentials import readGenericCredential

hashChunkBytes = 1024 * 1024
jsonTimeoutSeconds = 30
# A client zip takes minutes to cross the WAN; the site's own upload limit is what bounds it.
uploadTimeoutSeconds = 3600


class AmmoliteError(Exception):
  pass


def credentialTarget(siteURL):
  return f"ammoliteAPI/{urlsplit(siteURL).hostname}"


def fileSHA256(path):
  digest = hashlib.sha256()
  with open(path, "rb") as source:
    while chunk := source.read(hashChunkBytes):
      digest.update(chunk)
  return digest.hexdigest()


class AmmoliteSession:
  """One requests session carrying the token; the token never appears in an error or a result."""

  def __init__(self, siteURL, transport=None):
    self.siteURL = siteURL.rstrip("/")
    _, token = readGenericCredential(credentialTarget(siteURL))
    self.session = requests.Session()
    self.session.headers["Authorization"] = f"Bearer {token}"
    if transport is not None:
      self.session.mount(self.siteURL, transport)

  def call(self, method, path, timeout=jsonTimeoutSeconds, **arguments):
    response = self.session.request(method, f"{self.siteURL}/api/admin{path}", timeout=timeout, **arguments)
    try:
      body = response.json()
    except ValueError:
      raise AmmoliteError(f"{method} {path} answered {response.status_code} without JSON") from None
    if response.status_code >= 400:
      raise AmmoliteError(f"{method} {path} answered {response.status_code}: {body.get('error', body)}")
    return body

  def listPackages(self):
    return self.call("GET", "/packages")["packages"]

  def createPackage(self, name, label, category):
    return self.call("POST", "/packages", json={"name": name, "label": label, "category": category})

  def deletePackage(self, name):
    return self.call("DELETE", f"/packages/{quote(name, safe='')}")

  def uploadVersion(self, package, version, path, fileName):
    sha256 = fileSHA256(path)
    with open(path, "rb") as source:
      return self.call("POST", f"/packages/{quote(package, safe='')}/versions", timeout=uploadTimeoutSeconds,
        params={"version": version, "fileName": fileName}, data=source,
        headers={"Content-Type": "application/octet-stream", "X-Content-SHA256": sha256,
                 "Content-Length": str(os.path.getsize(path))})

  def deleteVersion(self, package, version):
    return self.call("DELETE", f"/packages/{quote(package, safe='')}/versions/{quote(version, safe='')}")

  def listServers(self):
    return self.call("GET", "/servers")["servers"]

  def renameServer(self, server, name):
    return self.call("PUT", f"/servers/{quote(server, safe='')}/name", json={"name": name})

  def instructions(self, server):
    return self.call("GET", f"/servers/{quote(server, safe='')}/instructions")["instructions"]

  def setInstructions(self, server, instructions):
    return self.call("PUT", f"/servers/{quote(server, safe='')}/instructions", json={"instructions": instructions})

  def attachPackage(self, server, package):
    return self.call("PUT", f"/servers/{quote(server, safe='')}/packages/{quote(package, safe='')}")

  def detachPackage(self, server, package):
    return self.call("DELETE", f"/servers/{quote(server, safe='')}/packages/{quote(package, safe='')}")
