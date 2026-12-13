import unittest

from sonicwallClient import inventory


class TestReferences(unittest.TestCase):
  def testEachReferenceFormReadsAsText(self):
    self.assertEqual(inventory.describeReference({"any": True}), "any")
    self.assertEqual(inventory.describeReference({"original": True}), "original")
    self.assertEqual(inventory.describeReference({"name": "Web Host"}), "Web Host")
    self.assertEqual(inventory.describeReference({"group": "LAN Subnets"}), "LAN Subnets [group]")

  def testAnUnknownReferenceIsAnError(self):
    with self.assertRaises(ValueError):
      inventory.describeReference({"fqdn": "example.com"})


class TestAddressObjects(unittest.TestCase):
  def testHostNetworkRangeAndUnassignedInterfaceObjects(self):
    response = {"address_objects": [
      {"ipv4": {"name": "Web Host", "uuid": "1", "zone": "LAN", "host": {"ip": "192.0.2.10"}}},
      {"ipv4": {"name": "Lab Net", "uuid": "2", "zone": "LAN", "network": {"subnet": "192.0.2.0", "mask": "255.255.255.128"}}},
      {"ipv4": {"name": "Pool", "uuid": "3", "zone": "DMZ", "range": {"begin": "192.0.2.200", "end": "192.0.2.210"}}},
      {"ipv4": {"name": "X7 Subnet", "uuid": "4", "network": {}}},
      {"ipv4": {"name": "X7 IP", "uuid": "6", "host": {}}},
    ]}
    self.assertEqual(inventory.addressObjects(response), [
      {"name": "Web Host", "zone": "LAN", "address": "192.0.2.10"},
      {"name": "Lab Net", "zone": "LAN", "address": "192.0.2.0/25"},
      {"name": "Pool", "zone": "DMZ", "address": "192.0.2.200-192.0.2.210"},
      {"name": "X7 Subnet", "zone": None, "address": None},
      {"name": "X7 IP", "zone": None, "address": None},
    ])

  def testAnUnknownAddressFormIsAnError(self):
    with self.assertRaises(ValueError):
      inventory.addressObjects({"address_objects": [{"ipv4": {"name": "Odd", "uuid": "5", "fqdn": "example.com"}}]})

  def testNoObjectsReadsAsEmpty(self):
    self.assertEqual(inventory.addressObjects({}), [])


class TestGroups(unittest.TestCase):
  def testAddressGroupMembersAreSplitByKind(self):
    response = {"address_groups": [{"ipv4": {"name": "Servers", "uuid": "1",
      "address_object": {"ipv4": [{"name": "Web Host"}, {"name": "Mail Host"}]},
      "address_group": {"ipv4": [{"name": "Lab Hosts"}]}}}]}
    self.assertEqual(inventory.addressGroups(response), [
      {"name": "Servers", "addressObjects": ["Web Host", "Mail Host"], "addressGroups": ["Lab Hosts"]}])

  def testServiceGroupWithoutMembers(self):
    response = {"service_groups": [{"name": "Empty", "uuid": "1"},
      {"name": "Game", "uuid": "2", "service_object": [{"name": "Game UDP"}], "service_group": [{"name": "Ping"}]}]}
    self.assertEqual(inventory.serviceGroups(response), [
      {"name": "Empty", "serviceObjects": [], "serviceGroups": []},
      {"name": "Game", "serviceObjects": ["Game UDP"], "serviceGroups": ["Ping"]}])


class TestServiceObjects(unittest.TestCase):
  def testPortsAndPortlessProtocols(self):
    response = {"service_objects": [
      {"name": "HTTP", "uuid": "1", "tcp": {"begin": 80, "end": 80}},
      {"name": "Game", "uuid": "2", "udp": {"begin": 9200, "end": 9201}},
      {"name": "Echo", "uuid": "3", "icmp": "echo-request"},
      {"name": "IPsec ESP", "uuid": "4", "esp": True},
    ]}
    self.assertEqual([entry["service"] for entry in inventory.serviceObjects(response)],
      ["TCP 80", "UDP 9200-9201", "ICMP echo-request", "ESP"])

  def testAnUnknownProtocolIsAnError(self):
    with self.assertRaises(ValueError):
      inventory.serviceObjects({"service_objects": [{"name": "SCTP", "uuid": "5", "sctp": {"begin": 1, "end": 1}}]})


class TestPolicies(unittest.TestCase):
  def testNATPolicyIsFlattened(self):
    response = {"nat_policies": [{"ipv4": {"uuid": "1", "name": "", "enable": True, "comment": "Game forward",
      "inbound": "X1", "outbound": "Any", "source": {"any": True}, "translated_source": {"original": True},
      "destination": {"group": "WAN Interface IP"}, "translated_destination": {"name": "Game Host"},
      "service": {"group": "Game Services"}, "translated_service": {"original": True},
      "source_port_remap": False, "priority": {"auto": True}}}]}
    self.assertEqual(inventory.natPolicies(response), [{"name": "", "enabled": True, "comment": "Game forward",
      "inboundInterface": "X1", "outboundInterface": "Any", "source": "any", "translatedSource": "original",
      "destination": "WAN Interface IP [group]", "translatedDestination": "Game Host",
      "service": "Game Services [group]", "translatedService": "original", "sourcePortRemap": False}])

  def testAccessRulePriorityIsManualNumberOrAuto(self):
    rule = {"uuid": "1", "name": "", "enable": False, "from": "WAN", "to": "LAN", "action": "allow",
      "source": {"address": {"any": True}, "port": {"any": True}}, "destination": {"address": {"name": "Game Host"}},
      "service": {"name": "Game UDP"}, "comment": "", "priority": {"manual": 7}, "logging": True}
    automatic = dict(rule, priority={"auto": True})
    records = inventory.accessRules({"access_rules": [{"ipv4": rule}, {"ipv4": automatic}]})
    self.assertEqual(records[0], {"name": "", "enabled": False, "fromZone": "WAN", "toZone": "LAN", "action": "allow",
      "source": "any", "sourcePort": "any", "destination": "Game Host", "service": "Game UDP", "comment": "",
      "priority": 7, "logging": True})
    self.assertEqual(records[1]["priority"], "auto")


class TestDHCPReservations(unittest.TestCase):
  def testStaticScopesBecomeReservations(self):
    response = {"dhcp_server": {"ipv4": {"enable": True, "scope": {
      "static": [{"ip": "192.0.2.50", "mac": "BC2411AC0142", "enable": True, "name": "Game Host",
        "lease_time": 1440, "comment": "reserved", "netmask": "255.255.255.0", "generic_option": {},
        "dns": {"server": {"static": {"primary": "192.0.2.1", "secondary": "0.0.0.0", "tertiary": "0.0.0.0"}}}},
        {"ip": "192.0.2.60", "mac": "00C0B7000001", "enable": True, "name": "PDU", "lease_time": 1440, "comment": "",
        "netmask": "255.255.255.0", "generic_option": {"object": "APC Cookie"}, "dns": {"server": {"inherit": True}}}],
      "dynamic": [{"from": "192.0.2.100", "to": "192.0.2.199"}]}}}}
    self.assertEqual(inventory.dhcpReservations(response), [
      {"name": "Game Host", "ip": "192.0.2.50", "mac": "BC2411AC0142", "enabled": True, "comment": "reserved",
        "dnsServers": ["192.0.2.1"], "optionObject": None},
      {"name": "PDU", "ip": "192.0.2.60", "mac": "00C0B7000001", "enabled": True, "comment": "",
        "dnsServers": ["inherit"], "optionObject": "APC Cookie"}])

  def testAReservationSendingAnOptionGroupIsRefused(self):
    with self.assertRaisesRegex(ValueError, "does not handle|do not handle"):
      inventory.describeOptionObject({"ip": "192.0.2.60", "generic_option": {"group": "Phones"}})

  def testDNSServersAreListedInOrderWithoutUnsetOnes(self):
    static = {"primary": "192.0.2.1", "secondary": "198.51.100.11", "tertiary": "198.51.100.12"}
    self.assertEqual(inventory.describeDNSServers({"dns": {"server": {"static": static}}}),
      ["192.0.2.1", "198.51.100.11", "198.51.100.12"])
    self.assertEqual(inventory.describeDNSServers({"dns": {"server": {"static": dict(static, tertiary="0.0.0.0")}}}),
      ["192.0.2.1", "198.51.100.11"])
    self.assertEqual(inventory.describeDNSServers({"dns": {"server": {"inherit": True}}}), ["inherit"])


if __name__ == "__main__":
  unittest.main()
