"""Open problems: listing them and resolving them with a disposition."""
import datetime

from zabbixClient import alerts
from zabbixClient.api import ZabbixError
from zabbixClient.common import checkedChoice, hostIDs, isoTime, severityLevel, severityName, severityNames

problemSortings = ("severity", "started", "host")
dispositions = ("acknowledged", "suppressed", "fixed", "falsePositive")
closeProblem = 1
acknowledgeProblem = 2
addMessage = 4
suppressProblem = 32
dispositionActions = {"acknowledged": acknowledgeProblem | addMessage, "suppressed": suppressProblem | addMessage,
  "fixed": closeProblem | addMessage}
actionNames = ((1, "closed"), (2, "acknowledged"), (4, "message"), (8, "severityChanged"), (16, "unacknowledged"),
  (32, "suppressed"), (64, "unsuppressed"), (128, "rankedCause"), (256, "rankedSymptom"))


def actionWords(action):
  return [name for bit, name in actionNames if int(action) & bit]


def suppressedUntil(problem):
  if problem["suppressed"] != "1":
    return None
  ends = [int(entry["suppress_until"]) for entry in problem["suppression_data"]]
  if not ends or 0 in ends:
    return "indefinitely"
  return isoTime(max(ends))


def problemRow(problem, trigger, userNames):
  return {"eventID": problem["eventid"], "triggerID": problem["objectid"],
    "hosts": [host["host"] for host in trigger["hosts"]], "severity": severityName(problem["severity"]),
    "started": isoTime(problem["clock"]), "name": problem["name"], "acknowledged": problem["acknowledged"] == "1",
    "suppressedUntil": suppressedUntil(problem), "manualCloseAllowed": trigger["manual_close"] == "1",
    "history": [{"time": isoTime(entry["clock"]), "user": userNames[entry["userid"]], "actions": actionWords(entry["action"]),
      "message": entry["message"]} for entry in sorted(problem["acknowledges"], key=lambda entry: int(entry["clock"]))]}


def openProblems(session, parameters):
  """Problems whose alert exists and is enabled: a disabled or deleted alert's problem stays open in Zabbix (until its
  housekeeper removes a deleted one) but is hidden, as in its UI."""
  problems = session.call("problem.get", dict({"output": ["eventid", "objectid", "clock", "name", "severity",
    "acknowledged", "suppressed"], "source": 0, "object": 0, "selectAcknowledges": ["clock", "userid", "action",
    "message"], "selectSuppressionData": ["suppress_until"]}, **parameters))
  triggers = {trigger["triggerid"]: trigger for trigger in session.call("trigger.get", {
    "triggerids": sorted({problem["objectid"] for problem in problems}), "output": ["triggerid", "manual_close", "status"],
    "selectHosts": ["host"]})} if problems else {}
  problems = [problem for problem in problems
    if problem["objectid"] in triggers and triggers[problem["objectid"]]["status"] == "0"]
  userIDs = sorted({entry["userid"] for problem in problems for entry in problem["acknowledges"]} - {"0"})
  userNames = {user["userid"]: user["username"] for user in session.call("user.get", {"userids": userIDs,
    "output": ["userid", "username"]})} if userIDs else {}
  userNames["0"] = "System"
  return [problemRow(problem, triggers[problem["objectid"]], userNames) for problem in problems]


def listProblems(session, hosts=None, minimumSeverity="notClassified", nameContains=None, acknowledged=None,
    suppressed=None, sortBy="severity"):
  checkedChoice("sortBy", sortBy, problemSortings)
  parameters = {"severities": list(range(severityLevel(minimumSeverity), len(severityNames)))}
  if hosts:
    parameters["hostids"] = hostIDs(session, hosts)
  if nameContains:
    parameters["search"] = {"name": nameContains}
  if acknowledged is not None:
    parameters["acknowledged"] = acknowledged
  if suppressed is not None:
    parameters["suppressed"] = suppressed
  rows = openProblems(session, parameters)
  if sortBy == "severity":
    rows.sort(key=lambda row: (-severityLevel(row["severity"]), row["started"]))
  elif sortBy == "started":
    rows.sort(key=lambda row: row["started"])
  else:
    rows.sort(key=lambda row: (row["hosts"], -severityLevel(row["severity"]), row["started"]))
  return rows


def suppressionEnd(suppressUntil, now):
  """0 (indefinitely) or the Unix time an ISO 8601 suppressUntil names, which must be in the future."""
  if suppressUntil == "indefinitely":
    return 0
  try:
    end = datetime.datetime.fromisoformat(suppressUntil)
  except ValueError as error:
    raise ValueError(f"suppressUntil is an ISO 8601 time with its offset, or indefinitely: {error}") from error
  if end.tzinfo is None:
    raise ValueError(f"suppressUntil needs its UTC offset: {suppressUntil}")
  if end <= now:
    raise ValueError(f"suppressUntil is in the past: {suppressUntil}")
  return int(end.timestamp())


def checkedResolution(disposition, reason, suppressUntil, allHosts):
  checkedChoice("disposition", disposition, dispositions)
  if disposition == "falsePositive":
    if reason is not None:
      raise ValueError("falsePositive disables the alert and keeps no reason; leave reason out")
  elif not reason or not reason.strip():
    raise ValueError(f"{disposition} needs a reason")
  if (suppressUntil is not None) != (disposition == "suppressed"):
    raise ValueError("suppressUntil goes with the suppressed disposition, and only with it")
  if allHosts and disposition != "falsePositive":
    raise ValueError("allHosts goes with the falsePositive disposition, and only with it")


def resolveProblems(session, eventIDs, disposition, reason=None, suppressUntil=None, allHosts=False, now=None):
  checkedResolution(disposition, reason, suppressUntil, allHosts)
  if not eventIDs:
    raise ValueError("no event IDs given")
  suppressEnd = suppressionEnd(suppressUntil, now or datetime.datetime.now(datetime.UTC)) if suppressUntil else None
  problems = {row["eventID"]: row for row in openProblems(session, {"eventids": list(eventIDs)})}
  missing = sorted(set(eventIDs) - set(problems))
  if missing:
    raise ZabbixError(f"no open problem with event ID {', '.join(missing)}")
  if disposition == "falsePositive":
    return alerts.disableAlerts(session, sorted({row["triggerID"] for row in problems.values()}), allHosts)
  if disposition == "fixed":
    locked = [f"{row['eventID']} ({row['name']})" for row in problems.values() if not row["manualCloseAllowed"]]
    if locked:
      raise ZabbixError("Zabbix does not allow these problems to be closed by hand; their alerts close them when the "
        f"condition clears: {'; '.join(locked)}")
  action = dispositionActions[disposition]
  parameters = {"eventids": list(problems), "action": action, "message": reason}
  if suppressEnd is not None:
    parameters["suppress_until"] = suppressEnd
  session.call("event.acknowledge", parameters)
  history = {row["eventID"]: row["history"] for row in openProblems(session, {"eventids": list(problems), "recent": True})}
  unrecorded = [eventID for eventID in problems if not any(entry["message"] == reason
    and set(actionWords(action)) <= set(entry["actions"]) for entry in history.get(eventID, []))]
  if unrecorded:
    raise ZabbixError(f"Zabbix shows no {disposition} entry with this reason on {', '.join(unrecorded)}")
  return {disposition: [{"eventID": row["eventID"], "hosts": row["hosts"], "name": row["name"]}
    for row in problems.values()]}
