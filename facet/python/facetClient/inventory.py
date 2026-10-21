"""The host inventory: a YAML mapping of host name to how facet reaches that host."""
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

import yaml

from facetClient.secretStore import hostSecretPath

defaultInventoryPath = Path(__file__).resolve().parents[2] / "inventory.yaml"
hostNamePattern = re.compile(r"^[a-z0-9][a-z0-9-]*$")
requiredFields = {
  "linux": {"address", "os", "shell"},
  "windows": {"address", "os"},
  "comware": {"address", "os"},
  "sonicos": {"address", "os"},
  "appliance": {"address", "os"},
}
optionalFields = {
  "linux": {"domain", "purpose", "services"},
  "windows": {"domain", "purpose", "services"},
  "comware": {"purpose"},
  "sonicos": {"purpose"},
  "appliance": {"purpose"},
}
linuxShells = {"bash", "sh"}
transports = {"linux": "ssh", "windows": "winrm", "comware": "ssh"}
serviceNamePattern = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@:$() -]*$")
portPattern = re.compile(r"^(tcp|udp)/([0-9]{1,5})$")
urlPattern = re.compile(r"^https?://[A-Za-z0-9._~:/?#\[\]@!$&()*+,;=%-]+$")


class InventoryError(Exception):
  pass


class uniqueKeyLoader(yaml.SafeLoader):
  pass


def constructUniqueMapping(loader, node, deep=False):
  seenKeys = set()
  for keyNode, _ in node.value:
    key = loader.construct_object(keyNode, deep=deep)
    if key in seenKeys:
      raise InventoryError(f"duplicate key {key!r} on line {keyNode.start_mark.line + 1}")
    seenKeys.add(key)
  return loader.construct_mapping(node, deep)


uniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, constructUniqueMapping)


@dataclass(frozen=True)
class Host:
  name: str
  address: str
  operatingSystem: str
  shell: str | None
  domain: str | None
  purpose: str | None
  services: tuple[tuple[str, tuple[str, ...]], ...] = ()

  @property
  def credentialPath(self):
    """The OpenBao path of Claude's login: the domain account for a domain member, a per-host login otherwise."""
    if self.operatingSystem in ("sonicos", "appliance"):
      return None
    return hostSecretPath(self.domain or self.name, "claude")

  @property
  def transport(self):
    return transports.get(self.operatingSystem)


def checkedIdentifier(hostName, label, identifier):
  if not isinstance(identifier, str):
    raise InventoryError(f"host {hostName}: service {label!r} names {identifier!r}, which is not a string")
  if identifier != identifier.strip() or not identifier:
    raise InventoryError(f"host {hostName}: service {label!r} has an empty or padded identifier {identifier!r}")
  port = portPattern.match(identifier)
  if port:
    if not 1 <= int(port.group(2)) <= 65535:
      raise InventoryError(f"host {hostName}: service {label!r} names port {identifier}, outside 1 to 65535")
    return identifier
  if identifier.startswith(("http://", "https://")):
    try:
      parts = urllib.parse.urlsplit(identifier)
      parts.port
    except ValueError as error:
      raise InventoryError(f"host {hostName}: service {label!r} has a URL facet cannot check: {identifier!r} "
        f"({error})") from error
    if not urlPattern.match(identifier) or not parts.hostname:
      raise InventoryError(f"host {hostName}: service {label!r} has a URL facet cannot check: {identifier!r}")
    return identifier
  if "://" in identifier or not serviceNamePattern.match(identifier):
    raise InventoryError(f"host {hostName}: service {label!r} has {identifier!r}, which is not a container, unit, or "
      "service name, an http(s) URL, or tcp/N or udp/N")
  return identifier


def parseServices(hostName, services):
  """((label, (identifier, ...)), ...) from the services mapping; each label names one identifier or a list."""
  if not isinstance(services, dict):
    raise InventoryError(f"host {hostName}: services must be a mapping of label to what to check")
  parsed = []
  for label, value in services.items():
    if not isinstance(label, str) or not label.strip() or any(character in label for character in "\t\r\n"):
      raise InventoryError(f"host {hostName}: service label {label!r} must be a one-line, non-empty string")
    identifiers = value if isinstance(value, list) else [value]
    if not identifiers or len(set(map(str, identifiers))) != len(identifiers):
      raise InventoryError(f"host {hostName}: service {label!r} must name what to check, each thing once")
    parsed.append((label, tuple(checkedIdentifier(hostName, label, identifier) for identifier in identifiers)))
  return tuple(parsed)


def parseHost(name, fields):
  if not isinstance(name, str) or not hostNamePattern.match(name):
    raise InventoryError(f"host name {name!r} is not lowercase letters, digits, and hyphens")
  if not isinstance(fields, dict):
    raise InventoryError(f"host {name}: expected a mapping of fields, got {type(fields).__name__}")
  operatingSystem = fields.get("os")
  if operatingSystem not in requiredFields:
    raise InventoryError(f"host {name}: os must be one of {sorted(requiredFields)}, got {operatingSystem!r}")
  missing = requiredFields[operatingSystem] - fields.keys()
  if missing:
    raise InventoryError(f"host {name}: missing {sorted(missing)}")
  unknown = fields.keys() - requiredFields[operatingSystem] - optionalFields[operatingSystem]
  if unknown:
    raise InventoryError(f"host {name}: unknown fields {sorted(unknown)} for os {operatingSystem}")
  for fieldName, value in fields.items():
    if fieldName != "services" and (not isinstance(value, str) or not value.strip()):
      raise InventoryError(f"host {name}: {fieldName} must be a non-empty string")
  shell = fields.get("shell")
  if shell is not None and shell not in linuxShells:
    raise InventoryError(f"host {name}: shell must be one of {sorted(linuxShells)}, got {shell!r}")
  return Host(name=name, address=fields["address"], operatingSystem=operatingSystem, shell=shell,
    domain=fields.get("domain"), purpose=fields.get("purpose"), services=parseServices(name, fields.get("services", {})))


def parseInventory(text):
  """Returns {name: Host} from the inventory's YAML text."""
  try:
    document = yaml.load(text, Loader=uniqueKeyLoader)
  except yaml.YAMLError as error:
    raise InventoryError(f"not valid YAML: {error}") from error
  if not isinstance(document, dict) or not document:
    raise InventoryError("the inventory must be a non-empty mapping of host name to fields")
  return {name: parseHost(name, fields) for name, fields in document.items()}


def loadInventory(path):
  with open(path, "rb") as inventoryFile:
    content = inventoryFile.read()
  try:
    return parseInventory(content.decode("utf-8"))
  except UnicodeDecodeError as error:
    raise InventoryError(f"not UTF-8: {error}") from error
