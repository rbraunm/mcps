"""The sonicwall MCP server: reads the SonicWall's configuration over the SonicOS API."""
import os

import requests
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from sonicwallClient import inventory
from sonicwallClient.api import SonicwallError, SonicwallSession
from sonicwallClient.credentials import CredentialError


def requiredSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SystemExit(f"the sonicwall MCP server needs the {name} environment variable")
  return value


host = requiredSetting("sonicwallHost")
server = MCPServer(name="sonicwall", instructions=(
  f"Reads the SonicWall at {host} (SonicOS 6.5) over its REST API, logged in as the administrator stored in "
  f"Windows Credential Manager under sonicwall/{host}. Each tool opens its own short API session. SonicOS allows "
  "one configuration session per administrator, so a call fails while that administrator is logged in to the "
  "web UI. References to objects are names; a group's name is marked [group]. Read-only for now."))


def readFromAppliance(path, flatten):
  try:
    with SonicwallSession(host) as session:
      response = session.get(path)
  except (SonicwallError, CredentialError, requests.RequestException) as error:
    raise ToolError(str(error)) from error
  try:
    return flatten(response)
  except (KeyError, ValueError) as error:
    raise ToolError(f"unexpected SonicOS response from {path}: {error!r}") from error


@server.tool()
def systemInfo() -> dict:
  """Model, serial number, firmware, uptime, and who last changed the configuration."""
  return readFromAppliance("version", lambda version: version)


@server.tool()
def listDHCPReservations() -> list[dict]:
  """DHCP static reservations: name, IP, MAC, enabled, comment."""
  return readFromAppliance("dhcp-server/ipv4", inventory.dhcpReservations)


@server.tool()
def listAddressObjects() -> list[dict]:
  """IPv4 address objects: name, zone, and address (host, CIDR network, or range; null for an interface
  subnet whose interface has no address)."""
  return readFromAppliance("address-objects/ipv4", inventory.addressObjects)


@server.tool()
def listAddressGroups() -> list[dict]:
  """IPv4 address groups and their member objects and member groups."""
  return readFromAppliance("address-groups/ipv4", inventory.addressGroups)


@server.tool()
def listServiceObjects() -> list[dict]:
  """Service objects: name and protocol with port range (TCP 80, UDP 9200-9201, ICMP echo-request)."""
  return readFromAppliance("service-objects", inventory.serviceObjects)


@server.tool()
def listServiceGroups() -> list[dict]:
  """Service groups and their member services and member groups."""
  return readFromAppliance("service-groups", inventory.serviceGroups)


@server.tool()
def listNATPolicies() -> list[dict]:
  """IPv4 NAT policies in appliance order: interfaces, original and translated source, destination, and
  service, enabled, comment."""
  return readFromAppliance("nat-policies/ipv4", inventory.natPolicies)


@server.tool()
def listAccessRules() -> list[dict]:
  """IPv4 access rules in appliance order: zone pair, action, source, source port, destination, service,
  priority, enabled, comment."""
  return readFromAppliance("access-rules/ipv4", inventory.accessRules)
