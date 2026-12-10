"""Alerts (Zabbix triggers) on hosts: disabling, enabling, and the list of disabled ones."""
import json

from zabbixClient.api import ZabbixError
from zabbixClient.common import checkedChoice, hostIDs, isoTime, severityLevel, severityName

discoveredTrigger = "4"
discoveredPrototype = "6"
lostByDiscovery = "1"
auditUpdate = 1
auditTrigger = 13
disabledSortings = ("disabledAt", "host", "severity")


class UntraceableAlert(ZabbixError):
  pass


def lostToDiscovery(trigger):
  """Disabled by discovery because what it watched is gone, not by anyone's decision."""
  return bool(trigger["triggerDiscovery"]) and trigger["triggerDiscovery"]["disable_source"] == lostByDiscovery


def describe(trigger):
  return {"triggerID": trigger["triggerid"], "host": trigger["hosts"][0]["host"], "name": trigger["description"]}


def templateRoot(triggerID, triggers, prototypes):
  """The template trigger or trigger prototype every copy of this alert comes from."""
  trigger = triggers[triggerID]
  nodes = triggers
  if trigger["flags"] == discoveredTrigger:
    parentID = trigger["triggerDiscovery"]["parent_triggerid"]
    nodes = prototypes
    if prototypes[parentID]["flags"] == discoveredPrototype:
      raise UntraceableAlert(f"{trigger['description']} ({triggerID}) comes from a nested discovery, which the API does "
        "not trace back to its template; disable it per host")
    triggerID = parentID
  while nodes[triggerID]["templateid"] != "0":
    triggerID = nodes[triggerID]["templateid"]
  return triggerID


def copyKey(triggerID, triggers, prototypes):
  """What every host's copy of an alert shares: its template's trigger, and for a discovered one also its name, since
  one prototype makes an alert per discovered thing (each service, each disk)."""
  trigger = triggers[triggerID]
  root = templateRoot(triggerID, triggers, prototypes)
  return (root, trigger["description"]) if trigger["flags"] == discoveredTrigger else (root, None)


def copiesOnAllHosts(session, triggerIDs):
  """Every host's copy of these alerts, found through the template each comes from."""
  triggers = {trigger["triggerid"]: trigger for trigger in session.call("trigger.get", {
    "output": ["triggerid", "description", "flags", "templateid", "status"], "selectHosts": ["host"],
    "selectTriggerDiscovery": ["parent_triggerid", "disable_source"], "expandDescription": True})}
  prototypes = {prototype["triggerid"]: prototype for prototype in session.call("triggerprototype.get", {
    "output": ["triggerid", "flags", "templateid"]})}
  hostTriggerIDs = set(trigger["triggerid"] for trigger in session.call("trigger.get", {
    "output": ["triggerid"], "templated": False}))
  keys = {copyKey(triggerID, triggers, prototypes) for triggerID in triggerIDs}
  copies = []
  for triggerID in sorted(hostTriggerIDs, key=int):
    try:
      key = copyKey(triggerID, triggers, prototypes)
    except UntraceableAlert:
      continue
    if key in keys and not lostToDiscovery(triggers[triggerID]):
      copies.append(triggers[triggerID])
  return copies


def disableAlerts(session, triggerIDs, allHosts):
  if allHosts:
    targets = copiesOnAllHosts(session, triggerIDs)
  else:
    targets = session.call("trigger.get", {"triggerids": list(triggerIDs), "output": ["triggerid", "description",
      "status"], "selectHosts": ["host"], "expandDescription": True})
  toDisable = [describe(trigger) for trigger in targets if trigger["status"] == "0"]
  alreadyDisabled = [describe(trigger) for trigger in targets if trigger["status"] != "0"]
  if toDisable:
    session.call("trigger.update", [{"triggerid": trigger["triggerID"], "status": 1} for trigger in toDisable])
    readBack = session.call("trigger.get", {"triggerids": [trigger["triggerID"] for trigger in toDisable],
      "output": ["triggerid", "status"]})
    stillEnabled = [trigger["triggerid"] for trigger in readBack if trigger["status"] != "1"]
    if stillEnabled:
      raise ZabbixError(f"triggers still enabled after the update: {', '.join(stillEnabled)}")
  return {"disabled": toDisable, "alreadyDisabled": alreadyDisabled}


def lastDisable(auditRecords):
  """The newest audit record per trigger that set its status to disabled."""
  found = {}
  for record in sorted(auditRecords, key=lambda record: int(record["clock"]), reverse=True):
    if record["resourceid"] in found:
      continue
    change = json.loads(record["details"]).get("trigger.status")
    if change is not None and change[0] == "update" and int(change[1]) == 1:
      found[record["resourceid"]] = {"disabledBy": record["username"], "disabledAt": isoTime(record["clock"])}
  return found


def listDisabledAlerts(session, hosts=None, nameContains=None, sortBy="disabledAt"):
  checkedChoice("sortBy", sortBy, disabledSortings)
  parameters = {"output": ["triggerid", "description", "priority", "flags"], "filter": {"status": 1},
    "templated": False, "expandDescription": True, "selectHosts": ["host"],
    "selectTriggerDiscovery": ["disable_source"]}
  if hosts:
    parameters["hostids"] = hostIDs(session, hosts)
  if nameContains:
    parameters["search"] = {"description": nameContains}
  triggers = [trigger for trigger in session.call("trigger.get", parameters) if not lostToDiscovery(trigger)]
  audit = lastDisable(session.call("auditlog.get", {"output": ["resourceid", "username", "clock", "details"],
    "filter": {"resourcetype": auditTrigger, "action": auditUpdate,
    "resourceid": [trigger["triggerid"] for trigger in triggers]}})) if triggers else {}
  rows = [dict(describe(trigger), severity=severityName(trigger["priority"]),
    discovered=trigger["flags"] == discoveredTrigger,
    **audit.get(trigger["triggerid"], {"disabledBy": None, "disabledAt": None})) for trigger in triggers]
  if sortBy == "disabledAt":
    rows.sort(key=lambda row: (row["disabledAt"] is not None, row["disabledAt"] or "", row["host"]))
  elif sortBy == "host":
    rows.sort(key=lambda row: (row["host"], row["name"]))
  else:
    rows.sort(key=lambda row: (-severityLevel(row["severity"]), row["host"], row["name"]))
  return rows


def enableAlerts(session, triggerIDs):
  found = {trigger["triggerid"]: trigger for trigger in session.call("trigger.get", {"triggerids": list(triggerIDs),
    "output": ["triggerid", "description", "status"], "selectHosts": ["host"], "expandDescription": True,
    "templated": False, "selectTriggerDiscovery": ["disable_source"]})}
  missing = sorted(set(triggerIDs) - set(found))
  if missing:
    raise ZabbixError(f"no host trigger with ID {', '.join(missing)}")
  enabled = [triggerID for triggerID, trigger in found.items() if trigger["status"] != "1"]
  if enabled:
    raise ZabbixError(f"not disabled: {', '.join(sorted(enabled))}")
  lost = [triggerID for triggerID, trigger in found.items() if lostToDiscovery(trigger)]
  if lost:
    raise ZabbixError(f"disabled by discovery because what it watched is gone: {', '.join(sorted(lost))}")
  session.call("trigger.update", [{"triggerid": triggerID, "status": 0} for triggerID in found])
  readBack = session.call("trigger.get", {"triggerids": list(found), "output": ["triggerid", "status"]})
  stillDisabled = [trigger["triggerid"] for trigger in readBack if trigger["status"] != "0"]
  if stillDisabled:
    raise ZabbixError(f"triggers still disabled after the update: {', '.join(stillDisabled)}")
  return {"enabled": [describe(trigger) for trigger in found.values()]}
