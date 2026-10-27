"""What the Zabbix tools share: severities, times, and host names."""
import datetime

from zabbixClient.api import ZabbixError

severityNames = ("notClassified", "information", "warning", "average", "high", "disaster")


def severityName(priority):
  return severityNames[int(priority)]


def severityLevel(name):
  if name not in severityNames:
    raise ValueError(f"severity is one of {', '.join(severityNames)}, got {name!r}")
  return severityNames.index(name)


def isoTime(clock):
  return datetime.datetime.fromtimestamp(int(clock), datetime.UTC).isoformat()


def hostIDs(session, hostNames):
  found = session.call("host.get", {"output": ["hostid", "host"], "filter": {"host": list(hostNames)}})
  missing = sorted(set(hostNames) - {host["host"] for host in found})
  if missing:
    raise ZabbixError(f"no Zabbix host named {', '.join(missing)}")
  return [host["hostid"] for host in found]


def checkedChoice(label, value, choices):
  if value not in choices:
    raise ValueError(f"{label} is one of {', '.join(choices)}, got {value!r}")
  return value
