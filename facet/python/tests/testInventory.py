import unittest

from facetClient.inventory import Host, InventoryError, parseInventory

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
tourmaline:
  address: tourmaline.lab.example.test
  os: appliance
  purpose: Home Assistant OS
"""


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
      "tourmaline": Host(name="tourmaline", address="tourmaline.lab.example.test", operatingSystem="appliance",
        shell=None, domain=None, purpose="Home Assistant OS"),
    })

  def testCredentialIsTheDomainAccountForDomainMembersAndPerHostOtherwise(self):
    hosts = parseInventory(validInventory)
    self.assertEqual(hosts["olivine"].credentialTarget, "claude/lab.example.test")
    self.assertEqual(hosts["peridot"].credentialTarget, "claude/peridot.lab.example.test")
    self.assertEqual([hosts[name].credentialTarget for name in ("sonicwall", "tourmaline")], [None, None])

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
      "host a: os must be one of ['appliance', 'linux', 'sonicos', 'windows'], got 'bsd'")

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


if __name__ == "__main__":
  unittest.main()
