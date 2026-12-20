import json
import tempfile
import unittest
from pathlib import Path

from facetClient.inventory import loadInventory
from facetClient.labSettings import (LabSettingsError, Services, inventoryName, parseServices, readLabFolder,
  servicesName)

validServices = """
openBao: https://vault.lab.example.test
zabbix:
  url: https://monitor.lab.example.test/api_jsonrpc.php
  login: services/zabbix/monitor
grafana:
  url: https://grafana.lab.example.test
  host: grafana
  dashboardFolder: /srv/dashboards
sonicwall: 192.0.2.1
ammolite: https://site.example.test:1996
qbittorrent:
  url: https://media.lab.example.test/qbittorrent
  secret: services/qbittorrent/media
radarr:
  url: https://media.lab.example.test/radarr
  secret: services/radarr/media
sonarr:
  url: https://media.lab.example.test/sonarr
  secret: services/sonarr/media
prowlarr:
  url: https://media.lab.example.test/prowlarr
  secret: services/prowlarr/media
plex:
  url: https://plex.lab.example.test:32400
  secret: services/plex/plex
"""


class ParseServicesTests(unittest.TestCase):
  def testEveryAddressIsRead(self):
    self.assertEqual(parseServices(validServices, "services.yaml"), Services(
      openBao="https://vault.lab.example.test", zabbixURL="https://monitor.lab.example.test/api_jsonrpc.php",
      zabbixLogin="services/zabbix/monitor", grafanaURL="https://grafana.lab.example.test", grafanaHost="grafana",
      grafanaDashboardFolder="/srv/dashboards", sonicwall="192.0.2.1", ammolite="https://site.example.test:1996",
      qbittorrentURL="https://media.lab.example.test/qbittorrent", qbittorrentSecret="services/qbittorrent/media",
      radarrURL="https://media.lab.example.test/radarr", radarrSecret="services/radarr/media",
      sonarrURL="https://media.lab.example.test/sonarr", sonarrSecret="services/sonarr/media",
      prowlarrURL="https://media.lab.example.test/prowlarr", prowlarrSecret="services/prowlarr/media",
      plexURL="https://plex.lab.example.test:32400", plexSecret="services/plex/plex"))

  def testAMissingServiceIsNamed(self):
    with self.assertRaisesRegex(LabSettingsError, r"missing \['sonicwall'\]"):
      parseServices(validServices.replace("sonicwall: 192.0.2.1\n", ""), "services.yaml")

  def testAnUnknownServiceIsNamed(self):
    with self.assertRaisesRegex(LabSettingsError, r"unknown \['printer'\]"):
      parseServices(validServices + "printer: 192.0.2.9\n", "services.yaml")

  def testASectionMissingAFieldIsRefused(self):
    with self.assertRaisesRegex(LabSettingsError, "grafana has exactly"):
      parseServices(validServices.replace("  dashboardFolder: /srv/dashboards\n", ""), "services.yaml")

  def testAnEmptyAddressIsRefused(self):
    with self.assertRaisesRegex(LabSettingsError, "openBao is text"):
      parseServices(validServices.replace("openBao: https://vault.lab.example.test", "openBao: ''"), "services.yaml")

  def testAListIsNotAServicesFile(self):
    with self.assertRaisesRegex(LabSettingsError, "is a mapping"):
      parseServices("- openBao\n", "services.yaml")


class ReadLabFolderTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory()
    self.addCleanup(self.folder.cleanup)
    self.settings = Path(self.folder.name) / "settings.json"

  def testTheNamedFolderIsReturned(self):
    self.settings.write_text(json.dumps({"labFolder": self.folder.name}), encoding="utf-8")
    self.assertEqual(readLabFolder(self.settings), Path(self.folder.name))

  def testAMissingSettingsFileSaysWhatItShouldHold(self):
    with self.assertRaisesRegex(LabSettingsError, "does not exist; it names the lab folder"):
      readLabFolder(self.settings)

  def testAFolderThatDoesNotExistIsRefused(self):
    self.settings.write_text(json.dumps({"labFolder": str(Path(self.folder.name) / "gone")}), encoding="utf-8")
    with self.assertRaisesRegex(LabSettingsError, "does not exist"):
      readLabFolder(self.settings)

  def testSettingsWithoutLabFolderAreRefused(self):
    self.settings.write_text(json.dumps({"folder": self.folder.name}), encoding="utf-8")
    with self.assertRaisesRegex(LabSettingsError, "has no labFolder"):
      readLabFolder(self.settings)

  def testSettingsThatAreNotJSONAreRefused(self):
    self.settings.write_text("labFolder = here", encoding="utf-8")
    with self.assertRaisesRegex(LabSettingsError, "is not JSON"):
      readLabFolder(self.settings)


class ExampleLabFolderTests(unittest.TestCase):
  def testTheExampleIsAWorkingLabFolder(self):
    example = Path(__file__).resolve().parents[2] / "labExample"
    services = parseServices((example / servicesName).read_text(encoding="utf-8"), example / servicesName)
    hosts = loadInventory(example / inventoryName)
    self.assertEqual(services.sonicwall, hosts["firewall"].address)
    self.assertEqual(sorted(hosts), ["alpha", "bravo", "firewall", "switch"])


if __name__ == "__main__":
  unittest.main()
