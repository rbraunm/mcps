"""Aggregates the NAT policies that forward to a host into the ports they publish and where those go."""
from sonicwallClient import inventory


class ResolutionError(ValueError):
  pass


def portRanges(serviceReference, serviceObjects, serviceGroups, seen=()):
  """The protocols and ports behind a service reference, following nested groups."""
  if serviceReference.get("any") is True:
    return [{"protocol": "any", "begin": 1, "end": 65535}]
  if "name" in serviceReference:
    name = serviceReference["name"]
    if name not in serviceObjects:
      raise ResolutionError(f"service object {name!r} does not exist")
    service = serviceObjects[name]
    for protocol in ("tcp", "udp"):
      if protocol in service:
        return [{"protocol": protocol, "begin": service[protocol]["begin"], "end": service[protocol]["end"]}]
    return [{"protocol": inventory.describeService(service), "begin": None, "end": None}]
  if "group" in serviceReference:
    name = serviceReference["group"]
    if name in seen:
      raise ResolutionError(f"service group {name!r} contains itself")
    if name not in serviceGroups:
      raise ResolutionError(f"service group {name!r} does not exist")
    group = serviceGroups[name]
    members = [{"name": member["name"]} for member in group.get("service_object", [])]
    members += [{"group": member["name"]} for member in group.get("service_group", [])]
    return [ports for member in members for ports in portRanges(member, serviceObjects, serviceGroups, seen + (name,))]
  raise ResolutionError(f"unrecognized service reference: {serviceReference}")


def hostAddresses(addressReference, addressObjects, addressGroups, seen=()):
  if "name" in addressReference:
    name = addressReference["name"]
    if name not in addressObjects:
      raise ResolutionError(f"address object {name!r} does not exist")
    return [inventory.describeAddress(addressObjects[name])]
  if "group" in addressReference:
    name = addressReference["group"]
    if name in seen:
      raise ResolutionError(f"address group {name!r} contains itself")
    if name not in addressGroups:
      raise ResolutionError(f"address group {name!r} does not exist")
    group = addressGroups[name]
    members = [{"name": member["name"]} for member in group.get("address_object", {}).get("ipv4", [])]
    members += [{"group": member["name"]} for member in group.get("address_group", {}).get("ipv4", [])]
    return [address for member in members for address in hostAddresses(member, addressObjects, addressGroups, seen + (name,))]
  raise ResolutionError(f"unrecognized address reference: {addressReference}")


def describePorts(ports):
  if ports["begin"] is None:
    return ports["protocol"]
  span = str(ports["begin"]) if ports["begin"] == ports["end"] else f"{ports['begin']}-{ports['end']}"
  return f"{ports['protocol'].upper()} {span}"


def portForwards(natResponse, serviceObjectsResponse, serviceGroupsResponse, addressObjectsResponse,
    addressGroupsResponse, accessRulesResponse):
  """Every NAT policy that remaps the destination, resolved to ports and hosts, plus the WAN-facing ports in
  use: each TCP or UDP range an enabled inbound forward publishes, with where it goes and the WAN access rules
  that allow it. A loopback (its translated source is not original) republishes an inbound forward to the
  LAN, so it is listed but does not take a port of its own."""
  serviceObjects = {entry["name"]: entry for entry in serviceObjectsResponse.get("service_objects", [])}
  serviceGroups = {entry["name"]: entry for entry in serviceGroupsResponse.get("service_groups", [])}
  addressObjects = {entry["ipv4"]["name"]: entry["ipv4"] for entry in addressObjectsResponse.get("address_objects", [])}
  addressGroups = {entry["ipv4"]["name"]: entry["ipv4"] for entry in addressGroupsResponse.get("address_groups", [])}
  wanRules = [entry["ipv4"] for entry in accessRulesResponse.get("access_rules", []) if entry["ipv4"]["from"] == "WAN"]

  forwards = []
  for policy in (entry["ipv4"] for entry in natResponse.get("nat_policies", [])):
    if policy["translated_destination"].get("original") is True:
      continue
    ports = portRanges(policy["service"], serviceObjects, serviceGroups)
    translatedPorts = (None if policy["translated_service"].get("original") is True
      else portRanges(policy["translated_service"], serviceObjects, serviceGroups))
    loopback = policy["translated_source"].get("original") is not True
    forwards.append({
      "policy": policy["name"],
      "kind": "loopback" if loopback else "inbound",
      "enabled": policy["enable"],
      "inboundInterface": policy["inbound"],
      "source": inventory.describeReference(policy["source"]),
      "publicAddress": inventory.describeReference(policy["destination"]),
      "service": inventory.describeReference(policy["service"]),
      "ports": [describePorts(range_) for range_ in ports],
      "host": inventory.describeReference(policy["translated_destination"]),
      "hostAddresses": hostAddresses(policy["translated_destination"], addressObjects, addressGroups),
      "translatedPorts": None if translatedPorts is None else [describePorts(range_) for range_ in translatedPorts],
      "allowedBy": [] if loopback else [rule["name"] or rule["uuid"] for rule in wanRules
        if rule["enable"] and rule["action"] == "allow" and rule["service"] == policy["service"]],
      "_ranges": ports,
    })

  portsInUse = []
  for forward in forwards:
    if forward["kind"] != "inbound" or not forward["enabled"]:
      continue
    for range_ in forward["_ranges"]:
      if range_["begin"] is None:
        continue
      portsInUse.append({"protocol": range_["protocol"], "begin": range_["begin"], "end": range_["end"],
        "ports": describePorts(range_), "host": forward["host"], "hostAddresses": forward["hostAddresses"],
        "policy": forward["policy"], "allowedBy": forward["allowedBy"]})
  portsInUse.sort(key=lambda entry: (entry["protocol"], entry["begin"], entry["end"]))
  for forward in forwards:
    del forward["_ranges"]

  overlaps = [f"{first['ports']} ({first['host']}) overlaps {second['ports']} ({second['host']})"
    for index, first in enumerate(portsInUse) for second in portsInUse[index + 1:]
    if first["protocol"] == second["protocol"] and second["begin"] <= first["end"]
    and (first["host"], first["begin"], first["end"]) != (second["host"], second["begin"], second["end"])]
  return {"forwards": forwards, "portsInUse": portsInUse, "overlaps": overlaps}


def portConflicts(portsInUse, protocol, begin, end):
  """The ports in use that overlap protocol begin-end."""
  return [entry for entry in portsInUse
    if entry["protocol"] in (protocol, "any") and entry["begin"] <= end and begin <= entry["end"]]
