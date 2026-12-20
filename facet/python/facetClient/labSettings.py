"""The lab's own details, which this repository does not carry: its hosts and the addresses of the services facet uses.

%LOCALAPPDATA%\\facet\\settings.json names the lab folder ({"labFolder": "..."}). That folder holds inventory.yaml (the
hosts) and services.yaml (the service addresses); labExample/ beside facet's README is one with invented hosts."""
import functools
import json
import os
from dataclasses import dataclass
from pathlib import Path

import yaml

settingsName = "settings.json"
inventoryName = "inventory.yaml"
servicesName = "services.yaml"
mediaServices = ("qbittorrent", "radarr", "sonarr", "prowlarr", "plex")
serviceSections = {
  "openBao": None,
  "zabbix": ("url", "login"),
  "grafana": ("url", "host", "dashboardFolder"),
  "sonicwall": None,
  "ammolite": None,
  "qbittorrent": ("url", "secret"),
  "radarr": ("url", "secret"),
  "sonarr": ("url", "secret"),
  "prowlarr": ("url", "secret"),
  "plex": ("url", "secret"),
}


class LabSettingsError(Exception):
  pass


@dataclass(frozen=True)
class Services:
  openBao: str
  zabbixURL: str
  zabbixLogin: str
  grafanaURL: str
  grafanaHost: str
  grafanaDashboardFolder: str
  sonicwall: str
  ammolite: str
  qbittorrentURL: str
  qbittorrentSecret: str
  radarrURL: str
  radarrSecret: str
  sonarrURL: str
  sonarrSecret: str
  prowlarrURL: str
  prowlarrSecret: str
  plexURL: str
  plexSecret: str


def settingsPath():
  appData = os.environ.get("LOCALAPPDATA")
  if not appData:
    raise LabSettingsError("LOCALAPPDATA is not set, so facet cannot find its settings")
  return Path(appData) / "facet" / settingsName


def readLabFolder(path):
  try:
    settings = json.loads(Path(path).read_text(encoding="utf-8"))
  except FileNotFoundError:
    raise LabSettingsError(f"{path} does not exist; it names the lab folder: {{\"labFolder\": \"...\"}}") from None
  except ValueError as error:
    raise LabSettingsError(f"{path} is not JSON: {error}") from error
  folder = settings.get("labFolder") if isinstance(settings, dict) else None
  if not isinstance(folder, str) or not folder:
    raise LabSettingsError(f"{path} has no labFolder")
  folder = Path(folder)
  if not folder.is_dir():
    raise LabSettingsError(f"the lab folder {folder}, named in {path}, does not exist")
  return folder


def text(section, field, value, source):
  name = f"{section}.{field}" if field else section
  if not isinstance(value, str) or not value.strip():
    raise LabSettingsError(f"{source}: {name} is text, got {value!r}")
  return value.strip()


def parseServices(document, source):
  try:
    sections = yaml.safe_load(document)
  except yaml.YAMLError as error:
    raise LabSettingsError(f"{source} is not YAML: {error}") from error
  if not isinstance(sections, dict):
    raise LabSettingsError(f"{source} is a mapping of service to its address")
  unknown = sorted(set(sections) - set(serviceSections))
  missing = sorted(set(serviceSections) - set(sections))
  if unknown or missing:
    raise LabSettingsError(f"{source}: unknown {unknown}, missing {missing}")
  values = {}
  for section, fields in serviceSections.items():
    if fields is None:
      values[section] = text(section, None, sections[section], source)
      continue
    entry = sections[section]
    if not isinstance(entry, dict) or set(entry) != set(fields):
      raise LabSettingsError(f"{source}: {section} has exactly {list(fields)}, got {entry!r}")
    values[section] = {field: text(section, field, entry[field], source) for field in fields}
  return Services(openBao=values["openBao"], zabbixURL=values["zabbix"]["url"], zabbixLogin=values["zabbix"]["login"],
    grafanaURL=values["grafana"]["url"], grafanaHost=values["grafana"]["host"],
    grafanaDashboardFolder=values["grafana"]["dashboardFolder"], sonicwall=values["sonicwall"],
    ammolite=values["ammolite"],
    **{f"{name}{field.capitalize() if field == 'secret' else 'URL'}": values[name][field]
      for name in mediaServices for field in ("url", "secret")})


@functools.cache
def labFolder():
  return readLabFolder(settingsPath())


def inventoryPath():
  return labFolder() / inventoryName


@functools.cache
def services():
  path = labFolder() / servicesName
  try:
    document = path.read_text(encoding="utf-8")
  except FileNotFoundError:
    raise LabSettingsError(f"{path} does not exist") from None
  return parseServices(document, path)
