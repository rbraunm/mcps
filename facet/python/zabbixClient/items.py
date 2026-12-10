"""Items and discovery rules on hosts that Zabbix cannot collect (unsupported), and what they leave unable to fire."""
from zabbixClient.common import checkedChoice, hostIDs, isoTime

discoveredItem = "4"
nestedDiscoveryFlags = {"5", "6"}
notDiscoveredAnymore = "1"
unsupportedSortings = ("host", "template")


def origins(session, method, startIDs):
  """Where each of these host items, item prototypes or discovery rules comes from: (template, its name), (host,
  None) when made on the host itself, or (nestedDiscovery, None) when a discovery rule made it, which the API does not
  trace back to its template."""
  pointers = {startID: startID for startID in startIDs}
  found = {}
  steps = {startID: 0 for startID in startIDs}
  while pointers:
    records = {record["itemid"]: record for record in session.call(method, {"itemids": sorted(set(pointers.values())),
      "output": ["itemid", "templateid", "flags"], "selectHosts": ["host"], "templated": None})}
    advancing = {}
    for startID, currentID in pointers.items():
      record = records[currentID]
      if not steps[startID] and record["flags"] in nestedDiscoveryFlags:
        found[startID] = ("nestedDiscovery", None)
      elif record["templateid"] == "0":
        found[startID] = ("template", record["hosts"][0]["host"]) if steps[startID] else ("host", None)
      else:
        advancing[startID] = record["templateid"]
        steps[startID] += 1
    pointers = advancing
  return found


def alertsReading(session, itemIDs):
  readers = {itemID: [] for itemID in itemIDs}
  if itemIDs:
    for trigger in session.call("trigger.get", {"itemids": list(itemIDs), "output": ["description"],
        "selectItems": ["itemid"], "filter": {"status": 0}, "templated": False, "expandDescription": True}):
      for item in trigger["items"]:
        if item["itemid"] in readers:
          readers[item["itemid"]].append(trigger["description"])
  return {itemID: sorted(names) for itemID, names in readers.items()}


def listUnsupportedItems(session, hosts=None, nameContains=None, sortBy="host"):
  checkedChoice("sortBy", sortBy, unsupportedSortings)
  parameters = {"output": ["itemid", "name", "key_", "error", "flags", "templateid", "lastclock"],
    "selectHosts": ["host"], "filter": {"state": 1, "status": 0}, "templated": False, "monitored": True}
  if hosts:
    parameters["hostids"] = hostIDs(session, hosts)
  if nameContains:
    parameters["search"] = {"name": nameContains}
  items = [item for item in session.call("item.get", dict(parameters,
    selectItemDiscovery=["parent_itemid", "status"])) if not (item["itemDiscovery"]
    and item["itemDiscovery"]["status"] == notDiscoveredAnymore)]
  rules = session.call("discoveryrule.get", dict(parameters, output=["itemid", "name", "key_", "error", "templateid"]))

  discovered = {item["itemid"]: item["itemDiscovery"]["parent_itemid"] for item in items
    if item["flags"] == discoveredItem}
  fromPrototypes = origins(session, "itemprototype.get", sorted(set(discovered.values())))
  fromItems = origins(session, "item.get", [item["itemid"] for item in items if item["itemid"] not in discovered])
  fromRules = origins(session, "discoveryrule.get", [rule["itemid"] for rule in rules])
  readers = alertsReading(session, [item["itemid"] for item in items])

  rows = []
  for item in items:
    origin, template = (fromPrototypes[discovered[item["itemid"]]] if item["itemid"] in discovered
      else fromItems[item["itemid"]])
    rows.append({"itemID": item["itemid"], "host": item["hosts"][0]["host"], "kind": "item", "name": item["name"],
      "key": item["key_"], "error": item["error"], "origin": origin, "template": template,
      "discovered": item["itemid"] in discovered,
      "lastValueAt": isoTime(item["lastclock"]) if item["lastclock"] != "0" else None,
      "alerts": readers[item["itemid"]]})
  for rule in rules:
    origin, template = fromRules[rule["itemid"]]
    rows.append({"itemID": rule["itemid"], "host": rule["hosts"][0]["host"], "kind": "discoveryRule",
      "name": rule["name"], "key": rule["key_"], "error": rule["error"], "origin": origin, "template": template,
      "discovered": False, "lastValueAt": None, "alerts": []})
  if sortBy == "host":
    rows.sort(key=lambda row: (row["host"], row["name"]))
  else:
    rows.sort(key=lambda row: (row["template"] is None, row["template"] or "", row["name"], row["host"]))
  return rows
