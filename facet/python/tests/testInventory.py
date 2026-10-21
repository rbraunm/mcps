import unittest

from facetClient.inventory import Host, InventoryError, defaultInventoryPath, loadInventory, parseInventory

validInventory = """
peridot:
  address: peridot.lab.example.test
  os: linux
  shell: bash
  purpose: game server
olivine:
  address: olivine.lab.example.test
  os: windows
  domain: lab.example.test
sonicwall:
  address: 192.0.2.1
  os: sonicos
switch:
  address: 192.0.2.2
  os: comware
  purpose: managed switch
tourmaline:
  address: tourmaline.lab.example.test
  os: appliance
  purpose: Home Assistant OS
"""


class DefaultInventoryTests(unittest.TestCase):
  def testTheDefaultPathIsTheInventoryBesideThePythonFolderAndLoads(self):
    self.assertEqual(defaultInventoryPath.parts[-2:], ("facet", "inventory.yaml"))
    self.assertIn("claudeperidot", loadInventory(defaultInventoryPath))


class ParseInventoryTests(unittest.TestCase):
  def testValidInventoryParsesEveryHost(self):
    hosts = parseInventory(validInventory)
    self.assertEqual(hosts, {
      "peridot": Host(name="peridot", address="peridot.lab.example.test", operatingSystem="linux",
        shell="bash", domain=None, purpose="game server"),
      "olivine": Host(name="olivine", address="olivine.lab.example.test", operatingSystem="windows",
        shell=None, domain="lab.example.test", purpose=None),
      "sonicwall": Host(name="sonicwall", address="192.0.2.1", operatingSystem="sonicos", shell=None,
        domain=None, purpose=None),
      "switch": Host(name="switch", address="192.0.2.2", operatingSystem="comware", shell=None, domain=None,
        purpose="managed switch"),
      "tourmaline": Host(name="tourmaline", address="tourmaline.lab.example.test", operatingSystem="appliance",
        shell=None, domain=None, purpose="Home Assistant OS"),
    })

  def testCredentialPathIsTheDomainAccountForDomainMembersAndPerHostOtherwise(self):
    hosts = parseInventory(validInventory)
    self.assertEqual(hosts["olivine"].credentialPath, "hosts/lab.example.test/claude")
    self.assertEqual(hosts["peridot"].credentialPath, "hosts/peridot/claude")
    self.assertEqual(hosts["switch"].credentialPath, "hosts/switch/claude")
    self.assertEqual(hosts["switch"].transport, "ssh")
    self.assertEqual([hosts[name].credentialPath for name in ("sonicwall", "tourmaline")], [None, None])

  def testTransportFollowsTheOperatingSystem(self):
    hosts = parseInventory(validInventory)
    self.assertEqual([hosts[name].transport for name in ("peridot", "olivine", "sonicwall", "tourmaline")],
      ["ssh", "winrm", None, None])

  def assertRejected(self, text, message):
    with self.assertRaises(InventoryError) as raised:
      parseInventory(text)
    self.assertEqual(str(raised.exception), message)

  def testDuplicateHostIsRejected(self):
    self.assertRejected("a:\n  address: x\n  os: sonicos\na:\n  address: y\n  os: sonicos\n",
      "duplicate key 'a' on line 4")

  def testLinuxHostWithoutShellIsRejected(self):
    self.assertRejected("a:\n  address: x\n  os: linux\n", "host a: missing ['shell']")

  def testUnknownFieldIsRejected(self):
    self.assertRejected("a:\n  address: x\n  os: sonicos\n  shell: bash\n",
      "host a: unknown fields ['shell'] for os sonicos")

  def testUnknownOperatingSystemIsRejected(self):
    self.assertRejected("a:\n  address: x\n  os: bsd\n",
      "host a: os must be one of ['appliance', 'comware', 'linux', 'sonicos', 'windows'], got 'bsd'")

  def testUnsupportedShellIsRejected(self):
    self.assertRejected("a:\n  address: x\n  os: linux\n  shell: zsh\n",
      "host a: shell must be one of ['bash', 'sh'], got 'zsh'")

  def testNonStringValueIsRejected(self):
    self.assertRejected("a:\n  address: 10\n  os: sonicos\n", "host a: address must be a non-empty string")

  def testUppercaseHostNameIsRejected(self):
    self.assertRejected("Peridot:\n  address: x\n  os: sonicos\n",
      "host name 'Peridot' is not lowercase letters, digits, and hyphens")

  def testEmptyInventoryIsRejected(self):
    self.assertRejected("", "the inventory must be a non-empty mapping of host name to fields")


servicesHost = "a:\n  address: x\n  os: linux\n  shell: bash\n  services:\n"


class ServicesTests(unittest.TestCase):
  def assertServiceRejected(self, entry, message):
    with self.assertRaises(InventoryError) as raised:
      parseInventory(servicesHost + entry)
    self.assertEqual(str(raised.exception), message)

  def testLabelsKeepTheirOrderAndOneIdentifierOrAListIsAccepted(self):
    hosts = parseInventory(servicesHost + "    pok: [eqemu_pok_web, http://localhost:8202/health]\n"
      "    EQBCS: tcp/22112\n    DNS: udp/53\n    Plex: plexmediaserver\n    Spooler: Print Spooler\n")
    self.assertEqual(hosts["a"].services, (("pok", ("eqemu_pok_web", "http://localhost:8202/health")),
      ("EQBCS", ("tcp/22112",)), ("DNS", ("udp/53",)), ("Plex", ("plexmediaserver",)),
      ("Spooler", ("Print Spooler",))))

  def testHostWithoutServicesHasNone(self):
    self.assertEqual(parseInventory("a:\n  address: x\n  os: windows\n")["a"].services, ())

  def testPortOutsideTheRangeIsRejected(self):
    self.assertServiceRejected("    S: tcp/0\n", "host a: service 'S' names port tcp/0, outside 1 to 65535")
    self.assertServiceRejected("    S: udp/65536\n", "host a: service 'S' names port udp/65536, outside 1 to 65535")

  def testOtherSchemesAndShellCharactersAreRejected(self):
    for identifier in ("ftp://x", "nginx;reboot", "$(id)x", "a'b"):
      with self.assertRaises(InventoryError):
        parseInventory(servicesHost + f"    S: \"{identifier}\"\n")

  def testURLWithoutAHostOrWithSpacesIsRejected(self):
    self.assertServiceRejected("    S: \"http://\"\n", "host a: service 'S' has a URL facet cannot check: 'http://'")
    self.assertServiceRejected("    S: \"http://a b/\"\n",
      "host a: service 'S' has a URL facet cannot check: 'http://a b/'")

  def testURLWithABadPortIsRejected(self):
    self.assertServiceRejected("    S: \"http://a:99999/\"\n",
      "host a: service 'S' has a URL facet cannot check: 'http://a:99999/' (Port out of range 0-65535)")

  def testEmptyOrRepeatedIdentifiersAreRejected(self):
    self.assertServiceRejected("    S: []\n", "host a: service 'S' must name what to check, each thing once")
    self.assertServiceRejected("    S: [nginx, nginx]\n", "host a: service 'S' must name what to check, each thing once")

  def testNonStringIdentifierIsRejected(self):
    self.assertServiceRejected("    S: [80]\n", "host a: service 'S' names 80, which is not a string")

  def testServicesMustBeAMapping(self):
    self.assertServiceRejected("    - nginx\n", "host a: services must be a mapping of label to what to check")

  def testFirewallCannotListServices(self):
    with self.assertRaises(InventoryError):
      parseInventory("a:\n  address: x\n  os: sonicos\n  services:\n    S: nginx\n")


if __name__ == "__main__":
  unittest.main()
