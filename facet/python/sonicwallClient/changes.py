"""Creates, modifies, and deletes objects and policies. Every call is one committed change, read back afterwards:
a read-back that differs from what was written raises DivergenceError, and the change stays committed."""
import ipaddress
import re

from sonicwallClient import inventory
from sonicwallClient.api import NotFoundError, SonicwallError

macPattern = re.compile(r"^[0-9A-F]{12}$")
groupSuffix = " [group]"


class DivergenceError(SonicwallError):
  pass


def checkName(name):
  if not name or not name.strip() or '"' in name or "\n" in name or name != name.strip():
    raise ValueError(f"names must be non-empty, without quotes, newlines, or surrounding spaces: {name!r}")
  return name


def encodeReference(reference):
  """The inverse of inventory.describeReference: any, original, an object's name, or a group's name marked [group]."""
  if reference in ("any", "original"):
    return {reference: True}
  if reference.endswith(groupSuffix):
    return {"group": checkName(reference[:-len(groupSuffix)])}
  return {"name": checkName(reference)}


def encodeAddress(address):
  """A host (192.0.2.10), a CIDR network (192.0.2.0/24), or a range (192.0.2.10-192.0.2.20)."""
  if "/" in address:
    network = ipaddress.IPv4Network(address)
    return {"network": {"subnet": str(network.network_address), "mask": str(network.netmask)}}
  if "-" in address:
    begin, end = (ipaddress.IPv4Address(part) for part in address.split("-"))
    if end <= begin:
      raise ValueError(f"the range {address} must run from low to high")
    return {"range": {"begin": str(begin), "end": str(end)}}
  return {"host": {"ip": str(ipaddress.IPv4Address(address))}}


def normalizeMAC(mac):
  normalized = re.sub(r"[:\-.]", "", mac).upper()
  if not macPattern.match(normalized):
    raise ValueError(f"{mac!r} is not a MAC address")
  return normalized


def verify(actual, expected, what):
  """Compares the fields that were written with what the appliance reports back."""
  differences = {key: {"wrote": value, "appliance": actual.get(key)} for key, value in expected.items() if actual.get(key) != value}
  if differences:
    raise DivergenceError(f"{what} was committed but reads back differently: {differences}")
  return actual


def findOne(records, name, what):
  matches = [record for record in records if record["name"] == name]
  if len(matches) != 1:
    raise NotFoundError(f"{len(matches)} {what} named {name!r}; expected exactly one")
  return matches[0]


# ---------------------------------------------------------------------------
# Address objects

def readAddressObject(session, name):
  reply = session.get(f"address-objects/ipv4/name/{name}")
  return inventory.addressObjects({"address_objects": [reply["address_object"]]})[0]


def createAddressObject(session, name, zone, address):
  body = {"name": checkName(name), "zone": zone, **encodeAddress(address)}
  with session.changes():
    session.request("POST", "address-objects/ipv4", {"address_objects": [{"ipv4": body}]})
  return verify(readAddressObject(session, name), {"name": name, "zone": zone, "address": inventory.describeAddress(body)}, f"address object {name}")


def modifyAddressObject(session, name, zone, address, newName=None):
  finalName = checkName(newName or name)
  body = {"name": finalName, "zone": zone, **encodeAddress(address)}
  with session.changes():
    session.request("PUT", f"address-objects/ipv4/name/{name}", {"address_object": {"ipv4": body}})
  return verify(readAddressObject(session, finalName), {"name": finalName, "zone": zone, "address": inventory.describeAddress(body)}, f"address object {finalName}")


def deleteAddressObject(session, name):
  readAddressObject(session, name)
  with session.changes():
    session.request("DELETE", f"address-objects/ipv4/name/{name}")
  return confirmDeleted(lambda: readAddressObject(session, name), f"address object {name}")


def confirmDeleted(read, what):
  try:
    read()
  except NotFoundError:
    return {"deleted": what}
  raise DivergenceError(f"{what} still reads back after its deletion was committed")


# ---------------------------------------------------------------------------
# Address groups

def groupMembers(objectNames, groupNames, family):
  members = {}
  if objectNames:
    members["address_object" if family else "service_object"] = (
      {"ipv4": [{"name": checkName(name)} for name in objectNames]} if family else [{"name": checkName(name)} for name in objectNames])
  if groupNames:
    members["address_group" if family else "service_group"] = (
      {"ipv4": [{"name": checkName(name)} for name in groupNames]} if family else [{"name": checkName(name)} for name in groupNames])
  return members


def readAddressGroup(session, name):
  reply = session.get(f"address-groups/ipv4/name/{name}")
  return inventory.addressGroups({"address_groups": [reply["address_group"]]})[0]


def createAddressGroup(session, name, addressObjects, addressGroups):
  body = {"name": checkName(name), **groupMembers(addressObjects, addressGroups, family=True)}
  with session.changes():
    session.request("POST", "address-groups/ipv4", {"address_groups": [{"ipv4": body}]})
  return verifyGroup(readAddressGroup(session, name), name, addressObjects, addressGroups, "addressObjects", "addressGroups", f"address group {name}")


def modifyAddressGroup(session, name, addressObjects, addressGroups):
  """Replaces the group's members with exactly these. The API's PUT only adds members, so members that are
  no longer wanted are removed through the CLI in the same change."""
  current = readAddressGroup(session, name)
  body = {"name": checkName(name), **groupMembers(addressObjects, addressGroups, family=True)}
  removals = [f'no address-object ipv4 "{member}"' for member in current["addressObjects"] if member not in addressObjects]
  removals += [f'no address-group ipv4 "{member}"' for member in current["addressGroups"] if member not in addressGroups]
  with session.changes():
    session.request("PUT", f"address-groups/ipv4/name/{name}", {"address_group": {"ipv4": body}})
    if removals:
      session.runCLI("\n".join([f'address-group ipv4 "{name}"', *removals, "exit"]))
  return verifyGroup(readAddressGroup(session, name), name, addressObjects, addressGroups, "addressObjects", "addressGroups", f"address group {name}")


def deleteAddressGroup(session, name):
  readAddressGroup(session, name)
  with session.changes():
    session.request("DELETE", f"address-groups/ipv4/name/{name}")
  return confirmDeleted(lambda: readAddressGroup(session, name), f"address group {name}")


def verifyGroup(actual, name, objectNames, groupNames, objectKey, groupKey, what):
  expected = {"name": name, objectKey: sorted(objectNames), groupKey: sorted(groupNames)}
  return verify(dict(actual, **{objectKey: sorted(actual[objectKey]), groupKey: sorted(actual[groupKey])}), expected, what)


# ---------------------------------------------------------------------------
# Service objects and groups

def encodeService(protocol, beginPort, endPort):
  if protocol not in ("tcp", "udp"):
    raise ValueError(f"protocol is tcp or udp, not {protocol!r}")
  if not 1 <= beginPort <= endPort <= 65535:
    raise ValueError(f"ports must satisfy 1 <= beginPort <= endPort <= 65535: {beginPort}-{endPort}")
  return {protocol: {"begin": beginPort, "end": endPort}}


def readServiceObject(session, name):
  return inventory.serviceObjects({"service_objects": [session.get(f"service-objects/name/{name}")["service_object"]]})[0]


def createServiceObject(session, name, protocol, beginPort, endPort):
  body = {"name": checkName(name), **encodeService(protocol, beginPort, endPort)}
  with session.changes():
    session.request("POST", "service-objects", {"service_objects": [body]})
  return verify(readServiceObject(session, name), {"name": name, "service": inventory.describeService(body)}, f"service object {name}")


def modifyServiceObject(session, name, protocol, beginPort, endPort, newName=None):
  finalName = checkName(newName or name)
  body = {"name": finalName, **encodeService(protocol, beginPort, endPort)}
  with session.changes():
    session.request("PUT", f"service-objects/name/{name}", {"service_object": body})
  return verify(readServiceObject(session, finalName), {"name": finalName, "service": inventory.describeService(body)}, f"service object {finalName}")


def deleteServiceObject(session, name):
  readServiceObject(session, name)
  with session.changes():
    session.request("DELETE", f"service-objects/name/{name}")
  return confirmDeleted(lambda: readServiceObject(session, name), f"service object {name}")


def readServiceGroup(session, name):
  return inventory.serviceGroups({"service_groups": [session.get(f"service-groups/name/{name}")["service_group"]]})[0]


def createServiceGroup(session, name, serviceObjects, serviceGroups):
  body = {"name": checkName(name), **groupMembers(serviceObjects, serviceGroups, family=False)}
  with session.changes():
    session.request("POST", "service-groups", {"service_groups": [body]})
  return verifyGroup(readServiceGroup(session, name), name, serviceObjects, serviceGroups, "serviceObjects", "serviceGroups", f"service group {name}")


def modifyServiceGroup(session, name, serviceObjects, serviceGroups):
  """Replaces the group's members with exactly these; as for address groups, removals go through the CLI."""
  current = readServiceGroup(session, name)
  body = {"name": checkName(name), **groupMembers(serviceObjects, serviceGroups, family=False)}
  removals = [f'no service-object "{member}"' for member in current["serviceObjects"] if member not in serviceObjects]
  removals += [f'no service-group "{member}"' for member in current["serviceGroups"] if member not in serviceGroups]
  with session.changes():
    session.request("PUT", f"service-groups/name/{name}", {"service_group": body})
    if removals:
      session.runCLI("\n".join([f'service-group "{name}"', *removals, "exit"]))
  return verifyGroup(readServiceGroup(session, name), name, serviceObjects, serviceGroups, "serviceObjects", "serviceGroups", f"service group {name}")


def deleteServiceGroup(session, name):
  readServiceGroup(session, name)
  with session.changes():
    session.request("DELETE", f"service-groups/name/{name}")
  return confirmDeleted(lambda: readServiceGroup(session, name), f"service group {name}")


# ---------------------------------------------------------------------------
# NAT policies and access rules: identified by name here, by uuid in the API

def natPolicyUUID(session, name):
  policies = [entry["ipv4"] for entry in session.get("nat-policies/ipv4").get("nat_policies", [])]
  return findOne(policies, name, "NAT policies")["uuid"]


def readNATPolicy(session, name):
  reply = session.get(f"nat-policies/ipv4/uuid/{natPolicyUUID(session, name)}")
  return inventory.natPolicies({"nat_policies": [reply["nat_policy"]]})[0]


def natPolicyBody(name, inboundInterface, outboundInterface, source, translatedSource, destination,
    translatedDestination, service, translatedService, sourcePortRemap, enabled, comment):
  body = {
    "name": checkName(name), "enable": enabled, "comment": comment,
    "inbound": inboundInterface, "outbound": outboundInterface,
    "source": encodeReference(source), "translated_source": encodeReference(translatedSource),
    "destination": encodeReference(destination), "translated_destination": encodeReference(translatedDestination),
    "service": encodeReference(service), "translated_service": encodeReference(translatedService),
  }
  if sourcePortRemap:
    body["source_port_remap"] = True
  expected = {
    "name": name, "enabled": enabled, "comment": comment, "inboundInterface": inboundInterface,
    "outboundInterface": outboundInterface, "source": source, "translatedSource": translatedSource,
    "destination": destination, "translatedDestination": translatedDestination, "service": service,
    "translatedService": translatedService, "sourcePortRemap": sourcePortRemap,
  }
  return body, expected


def createNATPolicy(session, name, **settings):
  findNone(lambda: natPolicyUUID(session, name), f"NAT policy {name}")
  body, expected = natPolicyBody(name, **settings)
  with session.changes():
    session.request("POST", "nat-policies/ipv4", {"nat_policies": [{"ipv4": body}]})
  return verify(readNATPolicy(session, name), expected, f"NAT policy {name}")


def modifyNATPolicy(session, name, **settings):
  """Replaces every setting of the named policy; newName renames it."""
  uuid = natPolicyUUID(session, name)
  finalName = settings.pop("newName", None) or name
  body, expected = natPolicyBody(finalName, **settings)
  with session.changes():
    session.request("PUT", f"nat-policies/ipv4/uuid/{uuid}", {"nat_policy": {"ipv4": body}})
  return verify(readNATPolicy(session, finalName), expected, f"NAT policy {finalName}")


def deleteNATPolicy(session, name):
  uuid = natPolicyUUID(session, name)
  with session.changes():
    session.request("DELETE", f"nat-policies/ipv4/uuid/{uuid}")
  return confirmDeleted(lambda: natPolicyUUID(session, name), f"NAT policy {name}")


def findNone(lookup, what):
  """Names identify policies here, so a second one with the same name is refused."""
  try:
    lookup()
  except NotFoundError:
    return
  raise SonicwallError(f"{what} already exists")


def accessRuleUUID(session, name):
  rules = [entry["ipv4"] for entry in session.get("access-rules/ipv4").get("access_rules", [])]
  return findOne(rules, name, "access rules")["uuid"]


def readAccessRule(session, name):
  reply = session.get(f"access-rules/ipv4/uuid/{accessRuleUUID(session, name)}")
  return inventory.accessRules({"access_rules": [reply["access_rule"]]})[0]


def accessRuleBody(name, fromZone, toZone, action, source, sourcePort, destination, service, enabled, comment, logging):
  if action not in ("allow", "deny", "discard"):
    raise ValueError(f"action is allow, deny, or discard, not {action!r}")
  body = {
    "name": checkName(name), "enable": enabled, "comment": comment, "from": fromZone, "to": toZone, "action": action,
    "logging": logging, "source": {"address": encodeReference(source), "port": encodeReference(sourcePort)},
    "destination": {"address": encodeReference(destination)}, "service": encodeReference(service),
  }
  expected = {
    "name": name, "enabled": enabled, "comment": comment, "fromZone": fromZone, "toZone": toZone, "action": action,
    "source": source, "sourcePort": sourcePort, "destination": destination, "service": service, "logging": logging,
  }
  return body, expected


def createAccessRule(session, name, **settings):
  findNone(lambda: accessRuleUUID(session, name), f"access rule {name}")
  body, expected = accessRuleBody(name, **settings)
  with session.changes():
    session.request("POST", "access-rules/ipv4", {"access_rules": [{"ipv4": body}]})
  return verify(readAccessRule(session, name), expected, f"access rule {name}")


def modifyAccessRule(session, name, **settings):
  """Replaces every setting of the named rule; newName renames it."""
  uuid = accessRuleUUID(session, name)
  finalName = settings.pop("newName", None) or name
  body, expected = accessRuleBody(finalName, **settings)
  with session.changes():
    session.request("PUT", f"access-rules/ipv4/uuid/{uuid}", {"access_rule": {"ipv4": body}})
  return verify(readAccessRule(session, finalName), expected, f"access rule {finalName}")


def deleteAccessRule(session, name):
  uuid = accessRuleUUID(session, name)
  with session.changes():
    session.request("DELETE", f"access-rules/ipv4/uuid/{uuid}")
  return confirmDeleted(lambda: accessRuleUUID(session, name), f"access rule {name}")


# ---------------------------------------------------------------------------
# DHCP reservations. SonicOS 6.5.4 has no per-reservation endpoint: the JSON API creates and edits through
# dhcp-server/ipv4, but its static-DNS mapping emits a CLI command that does not exist and its delete demands
# a full record, so DNS and deletion go through the CLI.

def staticScopes(session):
  return session.get("dhcp-server/ipv4")["dhcp_server"]["ipv4"]["scope"].get("static", [])


def readDHCPReservation(session, ip):
  matches = [scope for scope in staticScopes(session) if scope["ip"] == ip]
  if len(matches) != 1:
    raise NotFoundError(f"{len(matches)} DHCP reservations for {ip}; expected exactly one")
  return matches[0]


def describeReservation(scope):
  return dict(inventory.dhcpReservations({"dhcp_server": {"ipv4": {"scope": {"static": [scope]}}}})[0],
    domainName=scope["domain_name"], leaseTime=scope["lease_time"], gateway=scope["default_gateway"],
    netmask=scope["netmask"])


def interfaceFor(session, ip):
  """The statically addressed interface whose subnet holds ip: its address is the gateway and DNS server."""
  address = ipaddress.IPv4Address(ip)
  for entry in session.get("interfaces/ipv4")["interfaces"]:
    static = entry["ipv4"].get("ip_assignment", {}).get("mode", {}).get("static")
    if static and address in ipaddress.IPv4Network(f"{static['ip']}/{static['netmask']}", strict=False):
      return static
  raise ValueError(f"no statically addressed interface has a subnet holding {ip}")


def checkDNSServers(dnsServers):
  """One to three distinct IPv4 addresses, or exactly ["inherit"]."""
  if isinstance(dnsServers, str):
    raise ValueError(f"DNS servers are a list of addresses, not one string: {dnsServers!r}")
  if list(dnsServers) == ["inherit"]:
    return ["inherit"]
  addresses = [str(ipaddress.IPv4Address(address)) for address in dnsServers]
  if not 1 <= len(addresses) <= 3 or len(set(addresses)) != len(addresses) or inventory.unsetDNSServer in addresses:
    raise ValueError(f"a reservation takes one to three distinct DNS servers, or inherit: {list(dnsServers)!r}")
  return addresses


def dnsCommand(ip, mac, dnsServers):
  servers = checkDNSServers(dnsServers)
  if servers == ["inherit"]:
    settings = "dns server inherit"
  else:
    padded = servers + [inventory.unsetDNSServer] * (3 - len(servers))
    settings = "\n".join(f"dns server static {role} {address}" for role, address in zip(("primary", "secondary", "tertiary"), padded))
  return f"dhcp-server\nscope static {ip} {mac}\n{settings}\nexit\nexit"


def genericOption(optionObject):
  if optionObject is None:
    return {}
  if not isinstance(optionObject, str) or not optionObject.strip():
    raise ValueError(f"a DHCP option object is named by a non-empty string, not {optionObject!r}")
  return {"object": optionObject}


def createDHCPReservation(session, name, ip, mac, domainName, leaseTime, enabled, comment, optionObject=None):
  ip, mac = str(ipaddress.IPv4Address(ip)), normalizeMAC(mac)
  if any(scope["ip"] == ip or scope["mac"] == mac for scope in staticScopes(session)):
    raise SonicwallError(f"a DHCP reservation already uses {ip} or {mac}")
  interface = interfaceFor(session, ip)
  scope = {"ip": ip, "mac": mac, "enable": enabled, "name": checkName(name), "lease_time": leaseTime,
    "default_gateway": interface["ip"], "netmask": interface["netmask"], "comment": comment,
    "domain_name": domainName, "generic_option": genericOption(optionObject), "always_send_option": True}
  with session.changes():
    session.request("POST", "dhcp-server/ipv4", {"dhcp_server": {"ipv4": {"scope": {"static": [scope]}}}})
  # The CLI only reaches a reservation once it is committed.
  with session.changes():
    session.runCLI(dnsCommand(ip, mac, [interface["ip"]]))
  expected = {"name": name, "ip": ip, "mac": mac, "enabled": enabled, "comment": comment, "domainName": domainName,
    "leaseTime": leaseTime, "gateway": interface["ip"], "netmask": interface["netmask"], "dnsServers": [interface["ip"]],
    "optionObject": optionObject}
  return verify(describeReservation(readDHCPReservation(session, ip)), expected, f"DHCP reservation {ip}")


def modifyDHCPReservation(session, ip, name, domainName, leaseTime, enabled, comment, dnsServers, optionObject):
  """Changes everything but the IP and MAC, which identify the reservation (delete and create to move it)."""
  dnsServers = checkDNSServers(dnsServers)
  current = readDHCPReservation(session, ip)
  scope = {key: current[key] for key in ("ip", "mac", "default_gateway", "netmask", "always_send_option")}
  scope.update({"name": checkName(name), "enable": enabled, "lease_time": leaseTime, "comment": comment, "domain_name": domainName,
    "generic_option": genericOption(optionObject)})
  with session.changes():
    session.request("PUT", "dhcp-server/ipv4", {"dhcp_server": {"ipv4": {"scope": {"static": [scope]}}}})
    session.runCLI(dnsCommand(ip, current["mac"], dnsServers))
  expected = {"name": name, "enabled": enabled, "comment": comment, "domainName": domainName, "leaseTime": leaseTime, "dnsServers": dnsServers,
    "optionObject": optionObject}
  return verify(describeReservation(readDHCPReservation(session, ip)), expected, f"DHCP reservation {ip}")


def deleteDHCPReservation(session, ip):
  current = readDHCPReservation(session, ip)
  with session.changes():
    session.runCLI(f"dhcp-server\nno scope static {current['ip']} {current['mac']}\nexit")
  return confirmDeleted(lambda: readDHCPReservation(session, ip), f"DHCP reservation {ip}")
