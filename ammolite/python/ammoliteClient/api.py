"""The ammolite site's admin API, called with an API token kept in OpenBao."""
import hashlib
import os
from urllib.parse import quote, urlsplit

import requests

from facetClient.secretStore import readLogin, servicePath

hashChunkBytes = 1024 * 1024
jsonTimeoutSeconds = 30
# A client zip takes minutes to cross the WAN; the site's own upload limit is what bounds it.
uploadTimeoutSeconds = 3600


class AmmoliteError(Exception):
  pass


def credentialPath(siteURL):
  return servicePath(f"ammoliteAPI/{urlsplit(siteURL).hostname}")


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
    _, token = readLogin(credentialPath(siteURL))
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

  def createPackage(self, name, label, role, category, description):
    return self.call("POST", "/packages", json={"name": name, "label": label, "role": role, "category": category,
                                                "description": description})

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

  def listEditions(self):
    return self.call("GET", "/editions")["editions"]

  def attachPackage(self, package, game, variant):
    return self.call("PUT", f"/packages/{quote(package, safe='')}/editions/{quote(game, safe='')}/{quote(variant, safe='')}")

  def detachPackage(self, package, game, variant):
    return self.call("DELETE", f"/packages/{quote(package, safe='')}/editions/{quote(game, safe='')}/{quote(variant, safe='')}")

  def characterMoves(self, server, username):
    return self.call("GET", f"/servers/{quote(server, safe='')}/players/{quote(username, safe='')}/characterMoves")["moves"]

  def mergeCharacters(self, server, username):
    return self.call("POST", f"/servers/{quote(server, safe='')}/players/{quote(username, safe='')}/characterMoves")["moved"]

  def returnCharacters(self, server, username):
    return self.call("DELETE", f"/servers/{quote(server, safe='')}/players/{quote(username, safe='')}/characterMoves")["returned"]

  def listPluginPublishers(self):
    return self.call("GET", "/pluginPublishers")["publishers"]

  def addPluginPublisher(self, repositoryName, repositoryID, workflowPath, branch):
    return self.call("POST", "/pluginPublishers", json={
      "repositoryName": repositoryName, "repositoryID": repositoryID, "workflowPath": workflowPath, "branch": branch})

  def removePluginPublisher(self, pluginPublisherID):
    return self.call("DELETE", f"/pluginPublishers/{pluginPublisherID}")
