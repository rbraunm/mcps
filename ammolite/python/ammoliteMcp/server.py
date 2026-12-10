"""The ammolite MCP server: manages the ammolite site's packages and servers through its admin API."""
import requests
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ammoliteClient.api import AmmoliteError, AmmoliteSession, credentialPath
from facetClient import labSettings
from facetClient.secretStore import SecretStoreError


siteURL = labSettings.services().ammolite
server = MCPServer(name="ammolite", instructions=(
  f"Manages the ammolite site at {siteURL} through its admin API, as the admin whose API token OpenBao "
  f"holds under {credentialPath(siteURL)}; every change is audited on the site as that admin. Packages "
  "(downloads such as client files and plugin releases) have a role (client, requiredPlugin or optionalPlugin), a "
  "plugin also the category Ankh lists it under (Stability, Display, Login, Portability, Automation or Research), "
  "and keep every version; they attach to editions (a game and variant, such as World of Warcraft classic), and every server "
  "of an edition offers the newest version of each package attached to it, beside its connection instructions "
  "(Markdown). Packages are named by their name (wow-login, motorcityonline-fordite), servers by their name (Fordite, "
  "Pyreal), editions by game and variant as listEditions shows them. The plugin packages of every edition are kept by the "
  "GitHub workflow the site trusts (listPluginPublishers): it creates, changes, removes and publishes them when its "
  "repository's main changes, so nobody uploads a plugin by hand; uploadPackageVersion is for a game client; every "
  "version is a zip."))


def callSite(action):
  try:
    return action(AmmoliteSession(siteURL))
  except (AmmoliteError, SecretStoreError, OSError, requests.RequestException) as error:
    raise ToolError(str(error)) from error


@server.tool()
def listPackages() -> list[dict]:
  """Every package: name, label, role (client, requiredPlugin or optionalPlugin), category (a plugin's; empty for a
  client), description, the editions (game and variant) it is attached to, and its versions (version, file name, size, SHA-256, files inside and their extracted size, published
  time, source commit for a release built by GitHub Actions, download URL) oldest first."""
  return callSite(lambda session: session.listPackages())


@server.tool()
def createPackage(name: str, label: str, role: str, category: str, description: str) -> dict:
  """Creates an empty package. name: lowercase letters and digits joined by single dots or hyphens, such as
  everquest-peridot. label: what players see. role: client (the game itself), requiredPlugin (installs with the
  client) or optionalPlugin (installs when a player asks). category: what Ankh lists a plugin under (Stability,
  Display, Login, Portability, Automation or Research); empty for a client. description: what it does, in a few plain
  sentences, shown beside it in Ankh; may be empty."""
  return callSite(lambda session: session.createPackage(name, label, role, category, description))


@server.tool()
def deletePackage(name: str) -> dict:
  """Deletes a package with all its versions and their files. The site refuses while any edition offers it; detach it
  from those editions first."""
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
  """Every server: name, game, variant, and the packages its edition offers."""
  return callSite(lambda session: session.listServers())


@server.tool()
def listEditions() -> list[dict]:
  """Every edition (a game and one of its variants, such as World of Warcraft classic) any handler serves, with its
  label, the servers running it and the packages attached to it. Packages attach to editions, not servers: every
  server of an edition offers the same packages, and one client package may serve several editions."""
  return callSite(lambda session: session.listEditions())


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
def attachPackage(package: str, game: str, variant: str) -> dict:
  """Offers a package's newest version on every server of an edition (game and variant as listEditions names them).
  The site refuses a second client on an edition, and a package whose files clash with another package's there."""
  return callSite(lambda session: session.attachPackage(package, game, variant))


@server.tool()
def detachPackage(package: str, game: str, variant: str) -> dict:
  """Stops offering a package on an edition's servers; the package and its versions stay."""
  return callSite(lambda session: session.detachPackage(package, game, variant))


@server.tool()
def listCharacterMoves(server: str, username: str) -> list[dict]:
  """A player's character moves on a world, oldest first: characterName, from, to, movedAt, and returnedAt once the
  character went back."""
  return callSite(lambda session: session.characterMoves(server, username))


@server.tool()
def mergeCharacters(server: str, username: str) -> list[dict]:
  """Moves every character of the game accounts a player claimed on a world into the account the site made for them
  there (made at their first Play), one claimed account at a time; a character in the world stops its account's move.
  Returns the moved characters and where each came from."""
  return callSite(lambda session: session.mergeCharacters(server, username))


@server.tool()
def returnCharacters(server: str, username: str) -> list[dict]:
  """Sends every character a merge moved, and that has not returned, back to the account it came from."""
  return callSite(lambda session: session.returnCharacters(server, username))


@server.tool()
def listPluginPublishers() -> list[dict]:
  """The GitHub workflows the site trusts to keep plugin packages: each may create, change, remove and publish the
  plugin packages of any edition the site has from its repository's branch, with no key (the site checks GitHub's
  identity token for the run). What a workflow lists for an edition becomes that edition's plugin packages."""
  return callSite(lambda session: session.listPluginPublishers())


@server.tool()
def addPluginPublisher(repositoryName: str, repositoryID: str, workflowPath: str, branch: str) -> dict:
  """Trusts a workflow to keep the plugin packages of every edition. repositoryName: owner/name. repositoryID:
  GitHub's number for the repository (gh api repos/<owner>/<name> --jq .id), which a rename does not change.
  workflowPath: a file directly in .github/workflows/. branch: a branch name such as main."""
  return callSite(lambda session: session.addPluginPublisher(repositoryName, repositoryID, workflowPath, branch))


@server.tool()
def removePluginPublisher(pluginPublisherID: int) -> dict:
  """Takes the trust back; pluginPublisherID is from listPluginPublishers."""
  return callSite(lambda session: session.removePluginPublisher(pluginPublisherID))
