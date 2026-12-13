"""The ad MCP server: reads the home lab's certificate authority and Active Directory over WinRM."""
import datetime
import logging
import logging.handlers
import os

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from adClient import certificateReport, certificateSource
from facetClient import labSettings
from facetClient.credentials import CredentialError
from facetClient.inventory import InventoryError, loadInventory
from facetClient.sshConnection import ConnectionFailure
from facetClient.winrmConnection import WinRMConnection, WindowsCommandError

expiringDaysRange = (1, 3650)
hostFailures = (InventoryError, ConnectionFailure, CredentialError, WindowsCommandError, OSError)


def requiredSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SystemExit(f"the ad MCP server needs the {name} environment variable")
  return value


def configureLogging(logDirectory):
  os.makedirs(logDirectory, exist_ok=True)
  handler = logging.handlers.TimedRotatingFileHandler(os.path.join(logDirectory, "ad.log"), when="midnight",
    backupCount=90, encoding="utf-8")
  handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
  rootLogger = logging.getLogger()
  rootLogger.handlers.clear()
  rootLogger.addHandler(handler)
  rootLogger.setLevel(logging.INFO)
  for noisyLogger in ("pypsrp", "spnego", "urllib3"):
    logging.getLogger(noisyLogger).setLevel(logging.WARNING)


try:
  inventoryPath = labSettings.inventoryPath()
except labSettings.LabSettingsError as error:
  raise SystemExit(f"the ad MCP server cannot read the lab's details: {error}") from error
configureLogging(os.path.join(requiredSetting("LOCALAPPDATA"), "ad", "logs"))
authorityHost = requiredSetting("adCertificateAuthority")
server = MCPServer(name="ad", instructions=(
  f"Reads the home lab's certificate authority on {authorityHost}, from the inventory at {inventoryPath}, over WinRM "
  "as Claude's own account (an administrator on the host, whose login OpenBao holds for facet). "
  "certificateStatus lists every certificate the authority has issued and whether it is expired, due for rotation, "
  "or in good standing, with the authority's own certificates, its CRLs, and requests waiting for approval. It only "
  "reads: approving a request or enrolling a certificate runs on the host (see the facet MCP)."))


def authorityConnection():
  inventory = loadInventory(inventoryPath)
  if authorityHost not in inventory:
    raise ToolError(f"{authorityHost} is not in the inventory at {inventoryPath}")
  host = inventory[authorityHost]
  if host.operatingSystem != "windows":
    raise ToolError(f"{authorityHost} is not a Windows host in the inventory")
  return WinRMConnection(host)


@server.tool()
def certificateStatus(expiringDays: int = certificateReport.defaultExpiringDays) -> dict:
  """The status of every certificate the certificate authority has issued, read from its database when called.

  A certificate is current when no other issued certificate for the same identity (subject name, else the first DNS
  or account name in the alternative names) and template outlives it. Each current certificate is expired (past its
  end date), expiring (ends within expiringDays, so it needs rotating), or ok. Older certificates for an identity
  that has a newer one are superseded and need nothing; revoked certificates are listed apart.

  Returns authority (the authority's configuration string), checked, expiringDays, status (ok, warning when
  anything is expiring or a request waits for approval, critical when a current certificate, an authority
  certificate or a CRL has expired), counts, problems (each in words), certificates (requestID, identity, dnsNames,
  accountNames, template, requester, serialNumber, thumbprint, notBefore, notAfter, daysRemaining, status; worst
  first), authorityCertificates, crls (name, isDelta, issuer, thisUpdate, nextUpdate, hoursRemaining, status),
  pending requests, superseded, and revoked. Times are UTC. A template that shows as a dotted number is a template
  the authority cannot name without Active Directory."""
  if not expiringDaysRange[0] <= expiringDays <= expiringDaysRange[1]:
    raise ToolError(f"expiringDays is between {expiringDaysRange[0]} and {expiringDaysRange[1]}")
  connection = authorityConnection()
  try:
    snapshot = certificateSource.readSnapshot(connection)
    return certificateReport.assess(snapshot, datetime.datetime.now(datetime.timezone.utc), expiringDays)
  except hostFailures as error:
    raise ToolError(str(error)) from error
  except (ValueError, KeyError) as error:
    raise ToolError(f"unexpected reply from the certificate authority: {error!r}") from error
  finally:
    connection.close()
