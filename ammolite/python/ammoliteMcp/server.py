"""The ammolite MCP server: manages the ammolite site's packages and servers through its admin API."""
import os

import requests
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ammoliteClient.api import AmmoliteError, AmmoliteSession, credentialPath
from facetClient.secretStore import SecretStoreError, addressSetting, workstationSetting


def requiredSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SystemExit(f"the ammolite MCP server needs the {name} environment variable")
  return value


siteURL = requiredSetting("ammoliteURL")
requiredSetting(addressSetting)
requiredSetting(workstationSetting)
server = MCPServer(name="ammolite", instructions=(
  f"Manages the ammolite site at {siteURL} through its admin API, as the admin whose API token OpenBao "
  f"holds under {credentialPath(siteURL)}; every change is audited on the site as that admin. Packages "
  "(downloads such as client files and tool releases) keep every version; a server's page offers the newest version "
  "of each package attached to it, beside its connection instructions (Markdown). Packages are named by their name "
  "(clearcoat, motorcityonline-fordite), servers by their name (Fordite, Pyreal). A tool release published by "
  "GitHub Actions arrives on its own; uploadPackageVersion is for files built by hand, such as a game client."))


def callSite(action):
  try:
    return action(AmmoliteSession(siteURL))
  except (AmmoliteError, SecretStoreError, OSError, requests.RequestException) as error:
    raise ToolError(str(error)) from error


@server.tool()
def listPackages() -> list[dict]:
  """Every package: name, label, category, its versions (version, file name, size, SHA-256, published time, source
  commit for a release built by GitHub Actions, download URL) oldest first, and the servers it is attached to."""
  return callSite(lambda session: session.listPackages())


@server.tool()
def createPackage(name: str, label: str, category: str) -> dict:
  """Creates an empty package. name: lowercase letters and digits joined by single dots or hyphens, such as
  everquest-peridot. label: what players see. category: an existing category, such as Client Files."""
  return callSite(lambda session: session.createPackage(name, label, category))


@server.tool()
def deletePackage(name: str) -> dict:
  """Deletes a package with all its versions and their files. The site refuses while any server offers it; detach it
  from those servers first."""
  return callSite(lambda session: session.deletePackage(name))


@server.tool()
def uploadPackageVersion(package: str, version: str, filePath: str, fileName: str) -> dict:
  """Uploads a file on this workstation as a new version of a package; it becomes the newest version servers offer.
  version: letters and digits joined by dots, hyphens or underscores, such as 2026.10.11. fileName: the name players
  download it as. The file's SHA-256 is sent with it and checked by the site."""
  return callSite(lambda session: session.uploadVersion(package, version, filePath, fileName))


@server.tool()
def deletePackageVersion(package: str, version: str) -> dict:
  """Deletes one version of a package and its file from the site."""
  return callSite(lambda session: session.deleteVersion(package, version))


@server.tool()
def listServers() -> list[dict]:
  """Every server: name, variant, and the packages attached to it."""
  return callSite(lambda session: session.listServers())


@server.tool()
def renameServer(server: str, name: str) -> dict:
  """Renames a server on the site (its world page, its listing, and what the API calls it)."""
  return callSite(lambda session: session.renameServer(server, name))


@server.tool()
def getServerInstructions(server: str) -> str:
  """A server's connection instructions, the Markdown its page shows players beside its downloads."""
  return callSite(lambda session: session.instructions(server))


@server.tool()
def setServerInstructions(server: str, instructions: str) -> dict:
  """Replaces a server's connection instructions (Markdown, at most 32 KB)."""
  return callSite(lambda session: session.setInstructions(server, instructions))


@server.tool()
def attachPackage(server: str, package: str) -> dict:
  """Offers a package's newest version on a server's page."""
  return callSite(lambda session: session.attachPackage(server, package))


@server.tool()
def detachPackage(server: str, package: str) -> dict:
  """Stops offering a package on a server's page; the package and its versions stay."""
  return callSite(lambda session: session.detachPackage(server, package))
