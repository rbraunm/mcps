import json
import unittest

from sonicwallClient import changes, inventory
from sonicwallClient.api import invalidEscape


class TestReferences(unittest.TestCase):
  def testEncodingInvertsDescribing(self):
    for reference in ({"any": True}, {"original": True}, {"name": "Web Host"}, {"group": "LAN Subnets"}):
      self.assertEqual(changes.encodeReference(inventory.describeReference(reference)), reference)

  def testQuotedNamesAreRefused(self):
    with self.assertRaises(ValueError):
      changes.encodeReference('Web "Host"')


class TestAddresses(unittest.TestCase):
  def testHostNetworkAndRange(self):
    self.assertEqual(changes.encodeAddress("192.0.2.10"), {"host": {"ip": "192.0.2.10"}})
    self.assertEqual(changes.encodeAddress("192.0.2.0/25"), {"network": {"subnet": "192.0.2.0", "mask": "255.255.255.128"}})
    self.assertEqual(changes.encodeAddress("192.0.2.20-192.0.2.30"), {"range": {"begin": "192.0.2.20", "end": "192.0.2.30"}})

  def testEncodingInvertsDescribing(self):
    for address in ("192.0.2.10", "192.0.2.0/25", "192.0.2.20-192.0.2.30"):
      self.assertEqual(inventory.describeAddress(changes.encodeAddress(address)), address)

  def testInvalidAddressesAreRefused(self):
    for address in ("192.0.2.300", "192.0.2.1/24", "192.0.2.30-192.0.2.20"):
      with self.subTest(address=address), self.assertRaises(ValueError):
        changes.encodeAddress(address)


class TestServices(unittest.TestCase):
  def testPortRangeIsChecked(self):
    self.assertEqual(changes.encodeService("udp", 9200, 9201), {"udp": {"begin": 9200, "end": 9201}})
    for protocol, begin, end in (("sctp", 1, 1), ("tcp", 0, 5), ("tcp", 10, 9), ("udp", 1, 65536)):
      with self.subTest(protocol=protocol, begin=begin, end=end), self.assertRaises(ValueError):
        changes.encodeService(protocol, begin, end)


class TestDHCP(unittest.TestCase):
  def testMACForms(self):
    for mac in ("02:00:5e:00:99:01", "02-00-5E-00-99-01", "0200.5e00.9901", "02005E009901"):
      self.assertEqual(changes.normalizeMAC(mac), "02005E009901")
    with self.assertRaises(ValueError):
      changes.normalizeMAC("02:00:5E:00:99")

  def testDNSCommands(self):
    self.assertEqual(changes.dnsCommand("192.0.2.9", "02005E009901", ["192.0.2.1"]),
      "dhcp-server\nscope static 192.0.2.9 02005E009901\n"
      "dns server static primary 192.0.2.1\ndns server static secondary 0.0.0.0\n"
      "dns server static tertiary 0.0.0.0\nexit\nexit")
    self.assertIn("\ndns server static primary 192.0.2.1\ndns server static secondary 198.51.100.11\n"
      "dns server static tertiary 198.51.100.12\n",
      changes.dnsCommand("192.0.2.9", "02005E009901", ["192.0.2.1", "198.51.100.11", "198.51.100.12"]))
    self.assertIn("\ndns server inherit\n", changes.dnsCommand("192.0.2.9", "02005E009901", ["inherit"]))

  def testAnOptionObjectIsNamedOrNone(self):
    self.assertEqual(changes.genericOption("APC Cookie"), {"object": "APC Cookie"})
    self.assertEqual(changes.genericOption(None), {})
    for name in ("", "  ", 43):
      with self.assertRaises(ValueError):
        changes.genericOption(name)

  def testDNSServerListsAreChecked(self):
    for servers in ("192.0.2.1", [], ["192.0.2.1", "192.0.2.1"], ["192.0.2.1", "0.0.0.0"], ["192.0.2.1", "inherit"],
        ["192.0.2.1", "192.0.2.2", "192.0.2.3", "192.0.2.4"], ["inherit", "192.0.2.1"]):
      with self.subTest(servers=servers), self.assertRaises(ValueError):
        changes.checkDNSServers(servers)
    with self.assertRaises(ValueError):
      changes.checkDNSServers(["192.0.2.300"])


class TestVerify(unittest.TestCase):
  def testMismatchNamesEachDifferingField(self):
    with self.assertRaises(changes.DivergenceError) as raised:
      changes.verify({"name": "A", "members": ["x", "y"]}, {"name": "A", "members": ["x"]}, "group A")
    self.assertIn("'members': {'wrote': ['x'], 'appliance': ['x', 'y']}", str(raised.exception))

  def testMatchReturnsTheReadBack(self):
    actual = {"name": "A", "extra": 1}
    self.assertIs(changes.verify(actual, {"name": "A"}, "object A"), actual)


class TestReplyRepair(unittest.TestCase):
  def testCLIEscapesInRepliesParse(self):
    reply = r'{"command": "show service-object Test\ Web", "quote": "a\"b", "newline": "c\nd"}'
    self.assertEqual(json.loads(invalidEscape.sub(r"\\\\", reply)),
      {"command": "show service-object Test\\ Web", "quote": 'a"b', "newline": "c\nd"})


if __name__ == "__main__":
  unittest.main()
