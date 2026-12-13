"""Reads the appliance's objects and policies and flattens SonicOS's nested JSON into one record per item."""
import ipaddress

# Service object keys that name a protocol with no ports; the value is True or an ICMP/IGMP type name.
portlessProtocols = ("icmp", "icmpv6", "igmp", "esp", "gre", "ipcomp", "6over4")


def describeReference(reference):
  """An address, service, or port reference: any, original, an object's name, or a group's name marked [group]."""
  if reference.get("any") is True:
    return "any"
  if reference.get("original") is True:
    return "original"
  if "name" in reference:
    return reference["name"]
  if "group" in reference:
    return f"{reference['group']} [group]"
  raise ValueError(f"unrecognized SonicOS reference: {reference}")


def describeAddress(addressObject):
  """The object's address as text, or None for an interface's IP or subnet object when the interface has no
  address (SonicOS returns an empty host or network)."""
  if "host" in addressObject:
    return addressObject["host"]["ip"] if addressObject["host"] else None
  if "range" in addressObject:
    return f"{addressObject['range']['begin']}-{addressObject['range']['end']}"
  if "network" in addressObject:
    network = addressObject["network"]
    if not network:
      return None
    return str(ipaddress.IPv4Network(f"{network['subnet']}/{network['mask']}"))
  raise ValueError(f"unrecognized SonicOS address object: {addressObject}")


def describeService(serviceObject):
  for protocol in ("tcp", "udp"):
    if protocol in serviceObject:
      ports = serviceObject[protocol]
      portText = str(ports["begin"]) if ports["begin"] == ports["end"] else f"{ports['begin']}-{ports['end']}"
      return f"{protocol.upper()} {portText}"
  for protocol in portlessProtocols:
    if protocol in serviceObject:
      detail = serviceObject[protocol]
      return protocol.upper() if detail is True else f"{protocol.upper()} {detail}"
  raise ValueError(f"unrecognized SonicOS service object: {serviceObject}")


def memberNames(container, key):
  """Names listed under container[key], which SonicOS nests one level deeper for address families."""
  members = container.get(key, [])
  if isinstance(members, dict):
    members = members.get("ipv4", [])
  return [member["name"] for member in members]


unsetDNSServer = "0.0.0.0"


def describeDNSServers(scope):
  """The DNS servers a reservation hands out, in order, or ["inherit"] when it uses the DHCP server's own."""
  server = scope["dns"]["server"]
  if server.get("inherit"):
    return ["inherit"]
  static = server["static"]
  return [static[role] for role in ("primary", "secondary", "tertiary") if static[role] != unsetDNSServer]


def describeOptionObject(scope):
  """The DHCP generic option object a reservation sends, or None. A reservation sending an option group is refused,
  since the tools do not handle groups."""
  option = scope["generic_option"]
  if not option:
    return None
  if set(option) != {"object"}:
    raise ValueError(f"reservation {scope['ip']} sends a DHCP option the tools do not handle: {option!r}")
  return option["object"]


def dhcpReservations(dhcpServer):
  return [{
    "name": scope["name"],
    "ip": scope["ip"],
    "mac": scope["mac"],
    "enabled": scope["enable"],
    "comment": scope["comment"],
    "dnsServers": describeDNSServers(scope),
    "optionObject": describeOptionObject(scope),
  } for scope in dhcpServer["dhcp_server"]["ipv4"]["scope"].get("static", [])]


def addressObjects(response):
  return [{
    "name": entry["ipv4"]["name"],
    "zone": entry["ipv4"].get("zone"),
    "address": describeAddress(entry["ipv4"]),
  } for entry in response.get("address_objects", [])]


def addressGroups(response):
  return [{
    "name": entry["ipv4"]["name"],
    "addressObjects": memberNames(entry["ipv4"], "address_object"),
    "addressGroups": memberNames(entry["ipv4"], "address_group"),
  } for entry in response.get("address_groups", [])]


def serviceObjects(response):
  return [{
    "name": entry["name"],
    "service": describeService(entry),
  } for entry in response.get("service_objects", [])]


def serviceGroups(response):
  return [{
    "name": entry["name"],
    "serviceObjects": memberNames(entry, "service_object"),
    "serviceGroups": memberNames(entry, "service_group"),
  } for entry in response.get("service_groups", [])]


def natPolicies(response):
  return [{
    "name": policy["name"],
    "enabled": policy["enable"],
    "comment": policy["comment"],
    "inboundInterface": policy["inbound"],
    "outboundInterface": policy["outbound"],
    "source": describeReference(policy["source"]),
    "translatedSource": describeReference(policy["translated_source"]),
    "destination": describeReference(policy["destination"]),
    "translatedDestination": describeReference(policy["translated_destination"]),
    "service": describeReference(policy["service"]),
    "translatedService": describeReference(policy["translated_service"]),
    "sourcePortRemap": policy.get("source_port_remap", False),
  } for policy in (entry["ipv4"] for entry in response.get("nat_policies", []))]


def accessRules(response):
  return [{
    "name": rule["name"],
    "enabled": rule["enable"],
    "fromZone": rule["from"],
    "toZone": rule["to"],
    "action": rule["action"],
    "source": describeReference(rule["source"]["address"]),
    "sourcePort": describeReference(rule["source"]["port"]),
    "destination": describeReference(rule["destination"]["address"]),
    "service": describeReference(rule["service"]),
    "comment": rule["comment"],
    "priority": rule["priority"].get("manual", "auto"),
    "logging": rule["logging"],
  } for rule in (entry["ipv4"] for entry in response.get("access_rules", []))]
