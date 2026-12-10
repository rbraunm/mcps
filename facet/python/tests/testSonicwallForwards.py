import unittest

from sonicwallClient import forwards


def natPolicy(name, translatedDestination, service, loopback=False, enabled=True):
  return {"ipv4": {"uuid": name, "name": name, "enable": enabled, "inbound": "any", "outbound": "any",
    "source": {"group": "LAN Subnets"} if loopback else {"any": True},
    "translated_source": {"group": "WAN Interface IP"} if loopback else {"original": True},
    "destination": {"group": "WAN Interface IP"}, "translated_destination": translatedDestination,
    "service": service, "translated_service": {"original": True}}}


serviceObjects = {"service_objects": [
  {"name": "Game TCP", "uuid": "1", "tcp": {"begin": 9200, "end": 9201}},
  {"name": "Game UDP", "uuid": "2", "udp": {"begin": 9200, "end": 9201}},
  {"name": "Web", "uuid": "3", "tcp": {"begin": 443, "end": 443}},
  {"name": "Wide UDP", "uuid": "4", "udp": {"begin": 9000, "end": 9200}},
  {"name": "Echo", "uuid": "5", "icmp": "echo-request"},
]}
serviceGroups = {"service_groups": [
  {"name": "Game", "uuid": "6", "service_object": [{"name": "Game UDP"}], "service_group": [{"name": "Game Extras"}]},
  {"name": "Game Extras", "uuid": "7", "service_object": [{"name": "Game TCP"}, {"name": "Echo"}]},
  {"name": "Loop", "uuid": "8", "service_group": [{"name": "Loop"}]},
]}
addressObjects = {"address_objects": [
  {"ipv4": {"name": "Game Host", "uuid": "9", "zone": "LAN", "host": {"ip": "192.0.2.10"}}},
  {"ipv4": {"name": "Web Host", "uuid": "10", "zone": "LAN", "host": {"ip": "192.0.2.20"}}},
]}
addressGroups = {"address_groups": []}
accessRules = {"access_rules": [
  {"ipv4": {"uuid": "r1", "name": "Game Inbound", "enable": True, "from": "WAN", "to": "LAN", "action": "allow", "service": {"group": "Game"}}},
  {"ipv4": {"uuid": "r2", "name": "Web Off", "enable": False, "from": "WAN", "to": "LAN", "action": "allow", "service": {"name": "Web"}}},
]}


def aggregate(*policies):
  return forwards.portForwards({"nat_policies": list(policies)}, serviceObjects, serviceGroups, addressObjects,
    addressGroups, accessRules)


class TestPortForwards(unittest.TestCase):
  def testNestedGroupsResolveToEveryRange(self):
    result = aggregate(natPolicy("Game Inbound", {"name": "Game Host"}, {"group": "Game"}))
    self.assertEqual(result["forwards"][0]["ports"], ["UDP 9200-9201", "TCP 9200-9201", "ICMP echo-request"])
    self.assertEqual([entry["ports"] for entry in result["portsInUse"]], ["TCP 9200-9201", "UDP 9200-9201"])
    self.assertEqual(result["portsInUse"][0]["hostAddresses"], ["192.0.2.10"])

  def testOnlyEnabledAllowRulesWithTheSameServiceCount(self):
    result = aggregate(natPolicy("Game Inbound", {"name": "Game Host"}, {"group": "Game"}),
      natPolicy("Web Inbound", {"name": "Web Host"}, {"name": "Web"}))
    self.assertEqual([forward["allowedBy"] for forward in result["forwards"]], [["Game Inbound"], []])

  def testLoopbacksAndDisabledForwardsTakeNoPort(self):
    result = aggregate(natPolicy("Game Loopback", {"name": "Game Host"}, {"group": "Game"}, loopback=True),
      natPolicy("Web Inbound", {"name": "Web Host"}, {"name": "Web"}, enabled=False),
      natPolicy("Outbound", {"original": True}, {"any": True}))
    self.assertEqual([(forward["policy"], forward["kind"]) for forward in result["forwards"]],
      [("Game Loopback", "loopback"), ("Web Inbound", "inbound")])
    self.assertEqual(result["portsInUse"], [])

  def testOverlappingRangesToDifferentHostsAreReported(self):
    result = aggregate(natPolicy("Game Inbound", {"name": "Game Host"}, {"name": "Game UDP"}),
      natPolicy("Wide Inbound", {"name": "Web Host"}, {"name": "Wide UDP"}))
    self.assertEqual(result["overlaps"], ["UDP 9000-9200 (Web Host) overlaps UDP 9200-9201 (Game Host)"])

  def testMissingAndSelfContainingReferencesAreErrors(self):
    with self.assertRaises(forwards.ResolutionError):
      aggregate(natPolicy("Bad", {"name": "No Such Host"}, {"name": "Web"}))
    with self.assertRaises(forwards.ResolutionError):
      aggregate(natPolicy("Loop", {"name": "Web Host"}, {"group": "Loop"}))

  def testConflictsAreOverlapsOnTheSameProtocol(self):
    portsInUse = aggregate(natPolicy("Game Inbound", {"name": "Game Host"}, {"group": "Game"}))["portsInUse"]
    self.assertEqual([entry["ports"] for entry in forwards.portConflicts(portsInUse, "udp", 9201, 9300)], ["UDP 9200-9201"])
    self.assertEqual(forwards.portConflicts(portsInUse, "udp", 9202, 9203), [])


if __name__ == "__main__":
  unittest.main()
