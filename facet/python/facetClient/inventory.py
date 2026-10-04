"""The host inventory: a YAML mapping of host name to how facet reaches that host."""
import re
from dataclasses import dataclass

import yaml

hostNamePattern = re.compile(r"^[a-z0-9][a-z0-9-]*$")
requiredFields = {
  "linux": {"address", "os", "shell"},
  "windows": {"address", "os"},
  "sonicos": {"address", "os"},
  "appliance": {"address", "os"},
}
optionalFields = {
  "linux": {"domain", "purpose"},
  "windows": {"domain", "purpose"},
  "sonicos": {"purpose"},
  "appliance": {"purpose"},
}
linuxShells = {"bash", "sh"}
transports = {"linux": "ssh", "windows": "winrm"}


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

  @property
  def credentialTarget(self):
    """Claude's credential: the domain account for a domain member, a per-host login otherwise."""
    if self.operatingSystem in ("sonicos", "appliance"):
      return None
    return f"claude/{self.domain or self.address}"

  @property
  def transport(self):
    return transports.get(self.operatingSystem)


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
    if not isinstance(value, str) or not value.strip():
      raise InventoryError(f"host {name}: {fieldName} must be a non-empty string")
  shell = fields.get("shell")
  if shell is not None and shell not in linuxShells:
    raise InventoryError(f"host {name}: shell must be one of {sorted(linuxShells)}, got {shell!r}")
  return Host(name=name, address=fields["address"], operatingSystem=operatingSystem, shell=shell,
    domain=fields.get("domain"), purpose=fields.get("purpose"))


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
