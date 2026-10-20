"""The sonicwall MCP server: reads and changes the SonicWall's configuration over the SonicOS API."""
import os

import requests
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from facetClient.secretStore import SecretStoreError, addressSetting, servicePath, workstationSetting
from sonicwallClient import changes, forwards, inventory
from sonicwallClient.api import SonicwallError, SonicwallSession
from sonicwallClient.changes import DivergenceError


def requiredSetting(name):
  value = os.environ.get(name)
  if not value:
    raise SystemExit(f"the sonicwall MCP server needs the {name} environment variable")
  return value


host = requiredSetting("sonicwallHost")
requiredSetting(addressSetting)
requiredSetting(workstationSetting)
server = MCPServer(name="sonicwall", instructions=(
  f"Reads the SonicWall at {host} (SonicOS 6.5) over its REST API, logged in as the administrator stored in "
  f"OpenBao under {servicePath(f'sonicwall/{host}')}. Each tool opens its own short API session. SonicOS allows "
  "one configuration session per administrator, so a call fails while that administrator is logged in to the "
  "web UI. References to objects are names; a group's name is marked [group], in results and in arguments. "
  "Every create, modify, and delete is one committed change that is read back; a read-back that differs from "
  "what was written is reported as a DIVERGENCE and stays committed. NAT policies and access rules are "
  "identified by name, so their names must be unique."))


def readFromAppliance(path, flatten):
  try:
    with SonicwallSession(host) as session:
      response = session.get(path)
  except (SonicwallError, SecretStoreError, requests.RequestException) as error:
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
  """DHCP static reservations: name, IP, MAC, enabled, comment, and the DNS servers each hands out."""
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
  priority, logging, enabled, comment."""
  return readFromAppliance("access-rules/ipv4", inventory.accessRules)



def readPortForwards():
  paths = ("nat-policies/ipv4", "service-objects", "service-groups", "address-objects/ipv4", "address-groups/ipv4", "access-rules/ipv4")
  try:
    with SonicwallSession(host) as session:
      responses = [session.get(path) for path in paths]
  except (SonicwallError, SecretStoreError, requests.RequestException) as error:
    raise ToolError(str(error)) from error
  try:
    return forwards.portForwards(*responses)
  except (KeyError, ValueError) as error:
    raise ToolError(f"cannot resolve the NAT policies: {error!r}") from error


@server.tool()
def listPortForwards() -> dict:
  """Every NAT policy that forwards to a host, resolved through service and address groups: forwards (policy,
  inbound or loopback, enabled, ports, host and its addresses, translated ports, and the WAN access rules that
  allow it), portsInUse (each TCP or UDP range an enabled inbound forward publishes on the WAN, sorted, with
  where it goes), and overlaps (published ranges that collide). Loopbacks repeat an inbound forward for LAN
  clients and take no port of their own."""
  return readPortForwards()


@server.tool()
def checkPorts(protocol: str, beginPort: int, endPort: int) -> dict:
  """Whether protocol (tcp or udp) ports beginPort-endPort are free on the WAN, and which forwards use them if
  not. Only NAT forwards are considered, not services the firewall itself listens on."""
  if protocol not in ("tcp", "udp") or not 1 <= beginPort <= endPort <= 65535:
    raise ToolError("protocol is tcp or udp and 1 <= beginPort <= endPort <= 65535")
  conflicts = forwards.portConflicts(readPortForwards()["portsInUse"], protocol, beginPort, endPort)
  return {"free": not conflicts, "conflicts": conflicts}

def changeOnAppliance(change, *arguments, **settings):
  try:
    with SonicwallSession(host) as session:
      return change(session, *arguments, **settings)
  except DivergenceError as error:
    raise ToolError(f"DIVERGENCE (the change is committed): {error}") from error
  except (SonicwallError, SecretStoreError, ValueError, requests.RequestException) as error:
    raise ToolError(str(error)) from error


@server.tool()
def createAddressObject(name: str, zone: str, address: str) -> dict:
  """Creates an IPv4 address object. address is a host (192.0.2.10), CIDR network (192.0.2.0/24), or range
  (192.0.2.10-192.0.2.20); zone is LAN, WAN, DMZ, and so on."""
  return changeOnAppliance(changes.createAddressObject, name, zone, address)


@server.tool()
def modifyAddressObject(name: str, zone: str, address: str, newName: str | None = None) -> dict:
  """Replaces an address object's zone and address, and renames it when newName is given."""
  return changeOnAppliance(changes.modifyAddressObject, name, zone, address, newName)


@server.tool()
def deleteAddressObject(name: str) -> dict:
  """Deletes an address object."""
  return changeOnAppliance(changes.deleteAddressObject, name)


@server.tool()
def createAddressGroup(name: str, addressObjects: list[str], addressGroups: list[str]) -> dict:
  """Creates an IPv4 address group from existing address objects and groups."""
  return changeOnAppliance(changes.createAddressGroup, name, addressObjects, addressGroups)


@server.tool()
def modifyAddressGroup(name: str, addressObjects: list[str], addressGroups: list[str]) -> dict:
  """Sets an address group's members to exactly these objects and groups."""
  return changeOnAppliance(changes.modifyAddressGroup, name, addressObjects, addressGroups)


@server.tool()
def deleteAddressGroup(name: str) -> dict:
  """Deletes an address group; its member objects remain."""
  return changeOnAppliance(changes.deleteAddressGroup, name)


@server.tool()
def createServiceObject(name: str, protocol: str, beginPort: int, endPort: int) -> dict:
  """Creates a service object: protocol tcp or udp, ports beginPort-endPort (equal for one port)."""
  return changeOnAppliance(changes.createServiceObject, name, protocol, beginPort, endPort)


@server.tool()
def modifyServiceObject(name: str, protocol: str, beginPort: int, endPort: int, newName: str | None = None) -> dict:
  """Replaces a service object's protocol and ports, and renames it when newName is given."""
  return changeOnAppliance(changes.modifyServiceObject, name, protocol, beginPort, endPort, newName)


@server.tool()
def deleteServiceObject(name: str) -> dict:
  """Deletes a service object."""
  return changeOnAppliance(changes.deleteServiceObject, name)


@server.tool()
def createServiceGroup(name: str, serviceObjects: list[str], serviceGroups: list[str]) -> dict:
  """Creates a service group from existing service objects and groups."""
  return changeOnAppliance(changes.createServiceGroup, name, serviceObjects, serviceGroups)


@server.tool()
def modifyServiceGroup(name: str, serviceObjects: list[str], serviceGroups: list[str]) -> dict:
  """Sets a service group's members to exactly these objects and groups."""
  return changeOnAppliance(changes.modifyServiceGroup, name, serviceObjects, serviceGroups)


@server.tool()
def deleteServiceGroup(name: str) -> dict:
  """Deletes a service group; its member services remain."""
  return changeOnAppliance(changes.deleteServiceGroup, name)


@server.tool()
def createNATPolicy(name: str, inboundInterface: str, outboundInterface: str, source: str, translatedSource: str,
    destination: str, translatedDestination: str, service: str, translatedService: str, sourcePortRemap: bool,
    enabled: bool, comment: str) -> dict:
  """Creates an IPv4 NAT policy. Interfaces are names (X1) or any. Address and service references are any,
  original, an object's name, or a group's name followed by " [group]". Publishing a LAN host the way Ammolite
  is: an inbound policy (source any, destination "WAN Interface IP [group]", translatedDestination the host,
  translatedSource and translatedService original) plus a loopback policy (the same with source
  "LAN Subnets [group]", translatedSource "WAN Interface IP [group]", sourcePortRemap true)."""
  return changeOnAppliance(changes.createNATPolicy, name, inboundInterface=inboundInterface,
    outboundInterface=outboundInterface, source=source, translatedSource=translatedSource, destination=destination,
    translatedDestination=translatedDestination, service=service, translatedService=translatedService,
    sourcePortRemap=sourcePortRemap, enabled=enabled, comment=comment)


@server.tool()
def modifyNATPolicy(name: str, inboundInterface: str, outboundInterface: str, source: str, translatedSource: str,
    destination: str, translatedDestination: str, service: str, translatedService: str, sourcePortRemap: bool,
    enabled: bool, comment: str, newName: str | None = None) -> dict:
  """Replaces every setting of the named NAT policy (references as in createNATPolicy); newName renames it."""
  return changeOnAppliance(changes.modifyNATPolicy, name, inboundInterface=inboundInterface,
    outboundInterface=outboundInterface, source=source, translatedSource=translatedSource, destination=destination,
    translatedDestination=translatedDestination, service=service, translatedService=translatedService,
    sourcePortRemap=sourcePortRemap, enabled=enabled, comment=comment, newName=newName)


@server.tool()
def deleteNATPolicy(name: str) -> dict:
  """Deletes the NAT policy with this name."""
  return changeOnAppliance(changes.deleteNATPolicy, name)


@server.tool()
def createAccessRule(name: str, fromZone: str, toZone: str, action: str, source: str, sourcePort: str,
    destination: str, service: str, enabled: bool, comment: str, logging: bool) -> dict:
  """Creates an IPv4 access rule; action is allow, deny, or discard, references as in createNATPolicy. For a
  published host (the Ammolite pattern): WAN to LAN, allow, destination "WAN Interface IP [group]", logging on.
  SonicOS assigns the priority (auto)."""
  return changeOnAppliance(changes.createAccessRule, name, fromZone=fromZone, toZone=toZone, action=action,
    source=source, sourcePort=sourcePort, destination=destination, service=service, enabled=enabled,
    comment=comment, logging=logging)


@server.tool()
def modifyAccessRule(name: str, fromZone: str, toZone: str, action: str, source: str, sourcePort: str,
    destination: str, service: str, enabled: bool, comment: str, logging: bool, newName: str | None = None) -> dict:
  """Replaces every setting of the named access rule; newName renames it."""
  return changeOnAppliance(changes.modifyAccessRule, name, fromZone=fromZone, toZone=toZone, action=action,
    source=source, sourcePort=sourcePort, destination=destination, service=service, enabled=enabled,
    comment=comment, logging=logging, newName=newName)


@server.tool()
def deleteAccessRule(name: str) -> dict:
  """Deletes the access rule with this name."""
  return changeOnAppliance(changes.deleteAccessRule, name)


@server.tool()
def createDHCPReservation(name: str, ip: str, mac: str, domainName: str, leaseTime: int = 1440,
    enabled: bool = True, comment: str = "") -> dict:
  """Reserves ip for mac. The gateway, netmask, and DNS server come from the interface whose subnet holds ip
  (DNS is the firewall's own address, as most reservations here use). leaseTime is in minutes."""
  return changeOnAppliance(changes.createDHCPReservation, name, ip, mac, domainName=domainName,
    leaseTime=leaseTime, enabled=enabled, comment=comment)


@server.tool()
def modifyDHCPReservation(ip: str, name: str, domainName: str, leaseTime: int, enabled: bool, comment: str,
    dnsServers: list[str]) -> dict:
  """Replaces the settings of the reservation for ip. dnsServers is one to three IPv4 addresses (primary,
  secondary, tertiary: unlisted ones are cleared) or exactly ["inherit"]. The IP and MAC identify the
  reservation: delete and create it to change either."""
  return changeOnAppliance(changes.modifyDHCPReservation, ip, name=name, domainName=domainName,
    leaseTime=leaseTime, enabled=enabled, comment=comment, dnsServers=dnsServers)


@server.tool()
def deleteDHCPReservation(ip: str) -> dict:
  """Deletes the DHCP reservation for ip."""
  return changeOnAppliance(changes.deleteDHCPReservation, ip)
