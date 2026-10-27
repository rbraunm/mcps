import datetime
import json
import unittest

from zabbixClient import alerts, problems
from zabbixClient.api import ZabbixError


class StandInZabbix:
  """Answers API methods from canned handlers and records every call."""

  def __init__(self, **handlers):
    self.handlers = handlers
    self.calls = []

  def call(self, method, parameters):
    self.calls.append((method, parameters))
    return self.handlers[method.replace(".", "_")](parameters)

  def methods(self):
    return [method for method, parameters in self.calls]


def problem(eventID, triggerID, severity, clock, name, acknowledges=(), suppressed="0", suppressionData=()):
  return {"eventid": eventID, "objectid": triggerID, "clock": str(clock), "name": name, "severity": str(severity),
    "acknowledged": "1" if any(int(entry["action"]) & 2 for entry in acknowledges) else "0", "suppressed": suppressed,
    "acknowledges": list(acknowledges), "suppression_data": list(suppressionData)}


def hostTrigger(triggerID, host, status="0", manualClose="0"):
  return {"triggerid": triggerID, "status": status, "manual_close": manualClose, "hosts": [{"host": host}]}


class ProblemListTests(unittest.TestCase):
  def standIn(self, problemRecords, triggerRecords):
    triggers = {trigger["triggerid"]: trigger for trigger in triggerRecords}
    return StandInZabbix(
      problem_get=lambda parameters: [record for record in problemRecords
        if "eventids" not in parameters or record["eventid"] in parameters["eventids"]],
      trigger_get=lambda parameters: [triggers[triggerID] for triggerID in parameters["triggerids"]],
      user_get=lambda parameters: [{"userid": "3", "username": "claude"}],
      host_get=lambda parameters: [{"hostid": "10806", "host": "onyx"}])

  def testProblemsOfDisabledAlertsAreLeftOut(self):
    session = self.standIn([problem("1", "100", 3, 1000, "on"), problem("2", "200", 4, 1000, "off")],
      [hostTrigger("100", "onyx"), hostTrigger("200", "geode", status="1")])
    self.assertEqual([row["eventID"] for row in problems.listProblems(session)], ["1"])

  def testSeveritySortIsHighestThenOldest(self):
    session = self.standIn([problem("1", "100", 2, 3000, "a"), problem("2", "100", 4, 2000, "b"),
      problem("3", "100", 4, 1000, "c")], [hostTrigger("100", "onyx")])
    self.assertEqual([row["eventID"] for row in problems.listProblems(session)], ["3", "2", "1"])

  def testMinimumSeverityAsksForThatLevelAndAbove(self):
    session = self.standIn([], [])
    problems.listProblems(session, minimumSeverity="high")
    self.assertEqual(session.calls[0][1]["severities"], [4, 5])

  def testUnknownSeverityIsRefused(self):
    with self.assertRaisesRegex(ValueError, "severity is one of"):
      problems.listProblems(self.standIn([], []), minimumSeverity="critical")

  def testUnknownHostIsRefused(self):
    with self.assertRaisesRegex(ZabbixError, "no Zabbix host named peridot"):
      problems.listProblems(self.standIn([], []), hosts=["onyx", "peridot"])

  def testRowCarriesHistorySuppressionAndManualClose(self):
    entry = {"clock": "1500", "userid": "3", "action": "6", "message": "looking"}
    session = self.standIn([problem("1", "100", 3, 1000, "svc", acknowledges=[entry], suppressed="1",
      suppressionData=[{"suppress_until": "0"}])], [hostTrigger("100", "onyx", manualClose="1")])
    row = problems.listProblems(session)[0]
    self.assertEqual(row, {"eventID": "1", "triggerID": "100", "hosts": ["onyx"], "severity": "average",
      "started": "1970-01-01T00:16:40+00:00", "name": "svc", "acknowledged": True, "suppressedUntil": "indefinitely",
      "manualCloseAllowed": True, "history": [{"time": "1970-01-01T00:25:00+00:00", "user": "claude",
      "actions": ["acknowledged", "message"], "message": "looking"}]})

  def testSuppressionWithAnEndShowsTheLatestEnd(self):
    session = self.standIn([problem("1", "100", 3, 1000, "svc", suppressed="1",
      suppressionData=[{"suppress_until": "2000"}, {"suppress_until": "3000"}])], [hostTrigger("100", "onyx")])
    self.assertEqual(problems.listProblems(session)[0]["suppressedUntil"], "1970-01-01T00:50:00+00:00")


class ResolutionRuleTests(unittest.TestCase):
  def testFalsePositiveTakesNoReason(self):
    with self.assertRaisesRegex(ValueError, "keeps no reason"):
      problems.checkedResolution("falsePositive", "noise", None, False)

  def testOtherDispositionsNeedAReason(self):
    for disposition in ("acknowledged", "fixed"):
      with self.assertRaisesRegex(ValueError, "needs a reason"):
        problems.checkedResolution(disposition, "  ", None, False)

  def testSuppressUntilOnlyWithSuppressed(self):
    with self.assertRaisesRegex(ValueError, "suppressUntil goes with"):
      problems.checkedResolution("acknowledged", "why", "indefinitely", False)
    with self.assertRaisesRegex(ValueError, "suppressUntil goes with"):
      problems.checkedResolution("suppressed", "why", None, False)

  def testAllHostsOnlyWithFalsePositive(self):
    with self.assertRaisesRegex(ValueError, "allHosts goes with"):
      problems.checkedResolution("acknowledged", "why", None, True)

  def testUnknownDispositionIsRefused(self):
    with self.assertRaisesRegex(ValueError, "disposition is one of"):
      problems.checkedResolution("ignored", "why", None, False)

  def testSuppressionEnd(self):
    now = datetime.datetime(2026, 10, 27, tzinfo=datetime.UTC)
    self.assertEqual(problems.suppressionEnd("indefinitely", now), 0)
    self.assertEqual(problems.suppressionEnd("2026-10-28T00:00:00-05:00", now),
      int(datetime.datetime(2026, 10, 28, 5, tzinfo=datetime.UTC).timestamp()))
    with self.assertRaisesRegex(ValueError, "in the past"):
      problems.suppressionEnd("2026-10-26T00:00:00+00:00", now)
    with self.assertRaisesRegex(ValueError, "needs its UTC offset"):
      problems.suppressionEnd("2026-10-28T00:00:00", now)


class ResolveTests(unittest.TestCase):
  def standIn(self, triggerRecords, recordAcknowledgement=True):
    records = {"1": problem("1", "100", 3, 1000, "svc a"), "2": problem("2", "200", 3, 1000, "svc b")}
    triggers = {trigger["triggerid"]: trigger for trigger in triggerRecords}

    def acknowledge(parameters):
      if recordAcknowledgement:
        for eventID in parameters["eventids"]:
          records[eventID]["acknowledges"].append({"clock": "2000", "userid": "3", "action": str(parameters["action"]),
            "message": parameters["message"]})
      return {"eventids": parameters["eventids"]}
    return StandInZabbix(
      problem_get=lambda parameters: [records[eventID] for eventID in parameters["eventids"] if eventID in records],
      trigger_get=lambda parameters: [triggers[triggerID] for triggerID in parameters["triggerids"]],
      user_get=lambda parameters: [{"userid": "3", "username": "claude"}],
      event_acknowledge=acknowledge)

  def testAcknowledgeSendsTheReasonAndChecksItWasRecorded(self):
    session = self.standIn([hostTrigger("100", "onyx"), hostTrigger("200", "agate")])
    result = problems.resolveProblems(session, ["1", "2"], "acknowledged", "rebooting after the GPU install")
    sent = [parameters for method, parameters in session.calls if method == "event.acknowledge"]
    self.assertEqual(sent, [{"eventids": ["1", "2"], "action": 6, "message": "rebooting after the GPU install"}])
    self.assertEqual([row["eventID"] for row in result["acknowledged"]], ["1", "2"])

  def testUnrecordedAcknowledgementIsAnError(self):
    session = self.standIn([hostTrigger("100", "onyx"), hostTrigger("200", "agate")], recordAcknowledgement=False)
    with self.assertRaisesRegex(ZabbixError, "shows no acknowledged entry"):
      problems.resolveProblems(session, ["1"], "acknowledged", "why")

  def testSuppressSendsTheEnd(self):
    session = self.standIn([hostTrigger("100", "onyx"), hostTrigger("200", "agate")])
    problems.resolveProblems(session, ["1"], "suppressed", "VM stopped on purpose", suppressUntil="indefinitely")
    sent = [parameters for method, parameters in session.calls if method == "event.acknowledge"]
    self.assertEqual(sent, [{"eventids": ["1"], "action": 36, "message": "VM stopped on purpose", "suppress_until": 0}])

  def testFixedIsRefusedWholeWhenAnyAlertForbidsManualClose(self):
    session = self.standIn([hostTrigger("100", "onyx", manualClose="1"), hostTrigger("200", "agate")])
    with self.assertRaisesRegex(ZabbixError, "does not allow .* 2 \\(svc b\\)"):
      problems.resolveProblems(session, ["1", "2"], "fixed", "restarted")
    self.assertNotIn("event.acknowledge", session.methods())

  def testFixedClosesWhenAllowed(self):
    session = self.standIn([hostTrigger("100", "onyx", manualClose="1")])
    problems.resolveProblems(session, ["1"], "fixed", "restarted the service")
    sent = [parameters["action"] for method, parameters in session.calls if method == "event.acknowledge"]
    self.assertEqual(sent, [5])

  def testUnknownEventIsRefusedBeforeAnyChange(self):
    session = self.standIn([hostTrigger("100", "onyx")])
    with self.assertRaisesRegex(ZabbixError, "no open problem with event ID 9"):
      problems.resolveProblems(session, ["1", "9"], "acknowledged", "why")
    self.assertNotIn("event.acknowledge", session.methods())


def node(triggerID, templateID="0", flags="0", parentID=None, host="h", description="d", status="0",
    disableSource="0"):
  discovery = {"parent_triggerid": parentID, "disable_source": disableSource} if flags == "4" else []
  return {"triggerid": triggerID, "templateid": templateID, "flags": flags, "triggerDiscovery": discovery,
    "hosts": [{"host": host}], "description": description, "status": status}


class TemplateRootTests(unittest.TestCase):
  def testInheritedTriggerWalksToTheTemplate(self):
    triggers = {"1": node("1"), "2": node("2", templateID="1"), "3": node("3", templateID="2")}
    self.assertEqual(alerts.templateRoot("3", triggers, {}), "1")

  def testDiscoveredTriggerWalksThroughItsPrototype(self):
    triggers = {"10": node("10", flags="4", parentID="21")}
    prototypes = {"20": node("20", flags="2"), "21": node("21", templateID="20", flags="2")}
    self.assertEqual(alerts.templateRoot("10", triggers, prototypes), "20")

  def testNestedDiscoveryIsUntraceable(self):
    triggers = {"10": node("10", flags="4", parentID="21")}
    prototypes = {"21": node("21", flags="6")}
    with self.assertRaisesRegex(alerts.UntraceableAlert, "nested discovery"):
      alerts.templateRoot("10", triggers, prototypes)


class CopiesTests(unittest.TestCase):
  def standIn(self, triggerRecords, prototypeRecords, hostTriggerIDs):
    updates = []
    statuses = {trigger["triggerid"]: trigger for trigger in triggerRecords}

    def triggerGet(parameters):
      if parameters.get("templated") is False:
        return [{"triggerid": triggerID} for triggerID in hostTriggerIDs]
      if "triggerids" in parameters:
        return [statuses[triggerID] for triggerID in parameters["triggerids"]]
      return triggerRecords

    def triggerUpdate(parameters):
      updates.append(parameters)
      for change in parameters:
        statuses[change["triggerid"]]["status"] = str(change["status"])
      return {"triggerids": [change["triggerid"] for change in parameters]}
    session = StandInZabbix(trigger_get=triggerGet, triggerprototype_get=lambda parameters: prototypeRecords,
      trigger_update=triggerUpdate)
    session.updates = updates
    return session

  def testDiscoveredCopiesMatchTheirNameAcrossHosts(self):
    prototypes = [node("20", flags="2"), node("21", templateID="20", flags="2"), node("22", templateID="20", flags="2")]
    triggers = [node("31", flags="4", parentID="21", host="agate", description="StateRepository not running"),
      node("32", flags="4", parentID="22", host="quartz", description="StateRepository not running"),
      node("33", flags="4", parentID="22", host="quartz", description="Spooler not running"),
      node("34", flags="4", parentID="22", host="zircon", description="StateRepository not running",
        status="1", disableSource="1")]
    session = self.standIn(triggers, prototypes, ["31", "32", "33", "34"])
    copies = alerts.copiesOnAllHosts(session, ["31"])
    self.assertEqual([copy["triggerid"] for copy in copies], ["31", "32"])

  def testTemplateCopiesMatchWhateverTheirNames(self):
    triggers = [node("1"), node("2", templateID="1", host="iolite", description="Load on iolite"),
      node("3", templateID="1", host="corundum", description="Load on corundum"), node("4", host="corundum")]
    session = self.standIn(triggers, [], ["2", "3", "4"])
    self.assertEqual([copy["triggerid"] for copy in alerts.copiesOnAllHosts(session, ["3"])], ["2", "3"])

  def testDisableAllHostsDisablesEnabledCopiesAndReportsTheRest(self):
    triggers = [node("1"), node("2", templateID="1", host="iolite"), node("3", templateID="1", host="corundum",
      status="1")]
    session = self.standIn(triggers, [], ["2", "3"])
    result = alerts.disableAlerts(session, ["2"], allHosts=True)
    self.assertEqual(session.updates, [[{"triggerid": "2", "status": 1}]])
    self.assertEqual(result, {"disabled": [{"triggerID": "2", "host": "iolite", "name": "d"}],
      "alreadyDisabled": [{"triggerID": "3", "host": "corundum", "name": "d"}]})


class DisabledListTests(unittest.TestCase):
  def testLastDisableIsTheNewestDisableRecord(self):
    records = [
      {"resourceid": "1", "username": "claude", "clock": "100", "details": json.dumps({"trigger.status": ["update", 1, "0"]})},
      {"resourceid": "1", "username": "rbraunm", "clock": "300", "details": json.dumps({"trigger.status": ["update", 1, "0"]})},
      {"resourceid": "1", "username": "claude", "clock": "200", "details": json.dumps({"trigger.status": ["update", 0, "1"]})},
      {"resourceid": "2", "username": "claude", "clock": "400", "details": json.dumps({"trigger.comments": ["update", "a", "b"]})}]
    self.assertEqual(alerts.lastDisable(records), {"1": {"disabledBy": "rbraunm", "disabledAt": "1970-01-01T00:05:00+00:00"}})

  def testListLeavesOutDiscoveryLossesAndSortsUnknownFirst(self):
    def trigger(triggerID, host, flags="0", disableSource="0"):
      record = node(triggerID, flags=flags, host=host, status="1", disableSource=disableSource)
      record["priority"] = "3"
      return record
    triggers = [trigger("1", "iolite"), trigger("2", "geode", flags="4"), trigger("3", "ruby", flags="4",
      disableSource="1")]
    audit = [{"resourceid": "1", "username": "claude", "clock": "100",
      "details": json.dumps({"trigger.status": ["update", 1, "0"]})}]
    session = StandInZabbix(trigger_get=lambda parameters: triggers, auditlog_get=lambda parameters: audit)
    rows = alerts.listDisabledAlerts(session)
    self.assertEqual([(row["triggerID"], row["disabledBy"], row["discovered"]) for row in rows],
      [("2", None, True), ("1", "claude", False)])


class EnableTests(unittest.TestCase):
  def standIn(self, triggerRecords):
    triggers = {trigger["triggerid"]: trigger for trigger in triggerRecords}

    def update(parameters):
      for change in parameters:
        triggers[change["triggerid"]]["status"] = str(change["status"])
      return {}
    return StandInZabbix(trigger_get=lambda parameters: [triggers[triggerID] for triggerID in parameters["triggerids"]
      if triggerID in triggers], trigger_update=update)

  def testEnableTurnsDisabledAlertsOn(self):
    session = self.standIn([node("1", status="1", host="geode")])
    self.assertEqual(alerts.enableAlerts(session, ["1"]), {"enabled": [{"triggerID": "1", "host": "geode",
      "name": "d"}]})
    self.assertIn(("trigger.update", [{"triggerid": "1", "status": 0}]), session.calls)

  def testEnableRefusesAnAlertThatIsOn(self):
    session = self.standIn([node("1", status="1"), node("2")])
    with self.assertRaisesRegex(ZabbixError, "not disabled: 2"):
      alerts.enableAlerts(session, ["1", "2"])
    self.assertNotIn("trigger.update", session.methods())

  def testEnableRefusesADiscoveryLoss(self):
    session = self.standIn([node("1", flags="4", status="1", disableSource="1")])
    with self.assertRaisesRegex(ZabbixError, "what it watched is gone"):
      alerts.enableAlerts(session, ["1"])

  def testEnableRefusesUnknownIDs(self):
    with self.assertRaisesRegex(ZabbixError, "no host trigger with ID 7"):
      alerts.enableAlerts(self.standIn([]), ["7"])


if __name__ == "__main__":
  unittest.main()
