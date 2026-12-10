import unittest

from standInZabbix import StandInZabbix
from zabbixClient import items


def hostItem(itemID, host, name, flags="0", templateID="0", parentID=None, discoveryStatus="0", lastClock="0",
    error="unsupported"):
  discovery = {"parent_itemid": parentID, "status": discoveryStatus} if flags == "4" else []
  return {"itemid": itemID, "name": name, "key_": name.lower(), "error": error, "flags": flags,
    "templateid": templateID, "lastclock": lastClock, "hosts": [{"host": host}], "itemDiscovery": discovery}


def chainRecord(itemID, owner, templateID="0", flags="0"):
  return {"itemid": itemID, "templateid": templateID, "flags": flags, "hosts": [{"host": owner}]}


def standIn(hostItems, chains=(), prototypes=(), rules=(), ruleChains=(), triggers=()):
  itemChains = {record["itemid"]: record for record in chains}
  prototypeChains = {record["itemid"]: record for record in prototypes}
  ruleRecords = {record["itemid"]: record for record in ruleChains}

  def itemGet(parameters):
    if "filter" in parameters:
      return hostItems
    return [itemChains[itemID] for itemID in parameters["itemids"]]

  def ruleGet(parameters):
    if "filter" in parameters:
      return list(rules)
    return [ruleRecords[itemID] for itemID in parameters["itemids"]]
  return StandInZabbix(item_get=itemGet, discoveryrule_get=ruleGet,
    itemprototype_get=lambda parameters: [prototypeChains[itemID] for itemID in parameters["itemids"]],
    trigger_get=lambda parameters: list(triggers))


class UnsupportedItemTests(unittest.TestCase):
  def testAsksForEnabledUnsupportedItemsOnMonitoredHosts(self):
    session = standIn([])
    items.listUnsupportedItems(session)
    listing = [parameters for method, parameters in session.calls if method == "item.get"][0]
    self.assertEqual((listing["filter"], listing["monitored"], listing["templated"]),
      ({"state": 1, "status": 0}, True, False))

  def testItemsDiscoveryNoLongerFindsAreLeftOut(self):
    session = standIn([hostItem("1", "monitor", "kept", flags="4", parentID="10"),
      hostItem("2", "monitor", "lost", flags="4", parentID="10", discoveryStatus="1")],
      prototypes=[chainRecord("10", "Linux template")])
    self.assertEqual([row["itemID"] for row in items.listUnsupportedItems(session)], ["1"])

  def testOriginWalksTemplateChainsAndNamesTheTopTemplate(self):
    session = standIn([hostItem("1", "monitor", "inherited", templateID="20"), hostItem("2", "monitor", "own"),
      hostItem("3", "monitor", "discovered", flags="4", parentID="30")],
      chains=[chainRecord("1", "monitor", templateID="20"), chainRecord("20", "Lab Linux", templateID="21"),
        chainRecord("21", "Linux"), chainRecord("2", "monitor")],
      prototypes=[chainRecord("30", "monitor", templateID="31"), chainRecord("31", "Lab Linux")])
    rows = {row["name"]: (row["origin"], row["template"]) for row in items.listUnsupportedItems(session)}
    self.assertEqual(rows, {"inherited": ("template", "Linux"), "own": ("host", None),
      "discovered": ("template", "Lab Linux")})

  def testItemsFromNestedDiscoveryAreMarkedSo(self):
    session = standIn([hostItem("1", "geode", "filesystem", flags="4", parentID="40")],
      prototypes=[chainRecord("40", "geode", flags="6")])
    row = items.listUnsupportedItems(session)[0]
    self.assertEqual((row["origin"], row["template"]), ("nestedDiscovery", None))

  def testAlertsAreTheEnabledTriggersReadingEachItem(self):
    session = standIn([hostItem("1", "monitor", "speed"), hostItem("2", "monitor", "type")],
      chains=[chainRecord("1", "monitor"), chainRecord("2", "monitor")],
      triggers=[{"description": "Lower speed", "items": [{"itemid": "1"}, {"itemid": "9"}]},
        {"description": "Bandwidth", "items": [{"itemid": "1"}]}])
    rows = {row["itemID"]: row["alerts"] for row in items.listUnsupportedItems(session)}
    self.assertEqual(rows, {"1": ["Bandwidth", "Lower speed"], "2": []})
    triggerQuery = [parameters for method, parameters in session.calls if method == "trigger.get"][0]
    self.assertEqual(triggerQuery["filter"], {"status": 0})

  def testDiscoveryRulesAreListedAsSuch(self):
    rule = {"itemid": "50", "name": "Replication discovery", "key_": "mysql.replication.discovery", "error": "denied",
      "templateid": "51", "hosts": [{"host": "pyreal"}]}
    session = standIn([], rules=[rule], ruleChains=[chainRecord("50", "pyreal", templateID="51"),
      chainRecord("51", "Strata MySQL")])
    row = items.listUnsupportedItems(session)[0]
    self.assertEqual((row["kind"], row["origin"], row["template"], row["alerts"]),
      ("discoveryRule", "template", "Strata MySQL", []))

  def testLastValueTimeShowsWhetherItEverWorked(self):
    session = standIn([hostItem("1", "monitor", "never"), hostItem("2", "monitor", "once", lastClock="1000")],
      chains=[chainRecord("1", "monitor"), chainRecord("2", "monitor")])
    rows = {row["name"]: row["lastValueAt"] for row in items.listUnsupportedItems(session)}
    self.assertEqual(rows, {"never": None, "once": "1970-01-01T00:16:40+00:00"})

  def testTemplateSortGroupsByTemplateWithUntracedLast(self):
    session = standIn([hostItem("1", "zircon", "b"), hostItem("2", "agate", "a", templateID="20"),
      hostItem("3", "monitor", "c", templateID="21")],
      chains=[chainRecord("1", "zircon"), chainRecord("2", "agate", templateID="20"), chainRecord("20", "Windows"),
        chainRecord("3", "monitor", templateID="21"), chainRecord("21", "Linux")])
    self.assertEqual([row["itemID"] for row in items.listUnsupportedItems(session, sortBy="template")], ["3", "2", "1"])

  def testUnknownSortIsRefused(self):
    with self.assertRaisesRegex(ValueError, "sortBy is one of"):
      items.listUnsupportedItems(standIn([]), sortBy="error")


if __name__ == "__main__":
  unittest.main()
