"""Numeric item data: finding items, and their raw history or hourly trends written to a local CSV file."""
import csv
import datetime
import os
import re

from zabbixClient.api import ZabbixError
from zabbixClient.common import checkedChoice, hostIDs, isoTime

numericTypes = {"0": "float", "3": "unsigned"}
resolutions = ("auto", "raw", "hourly")
durationUnits = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def durationSeconds(text):
  match = re.fullmatch(r"(\d+)([smhdw]?)", text)
  if match is None:
    raise ZabbixError(f"cannot read the retention {text!r} (a macro or an unknown unit)")
  return int(match.group(1)) * durationUnits[match.group(2) or "s"]


def findItems(session, hosts=None, nameContains=None, keyContains=None, units=None):
  parameters = {"output": ["itemid", "name", "key_", "units", "value_type", "delay", "history", "trends", "lastvalue",
    "lastclock"], "selectHosts": ["host"], "templated": False, "monitored": True,
    "filter": {"value_type": list(numericTypes)}}
  if hosts:
    parameters["hostids"] = hostIDs(session, hosts)
  search = {}
  if nameContains:
    search["name"] = nameContains
  if keyContains:
    search["key_"] = keyContains
  if search:
    parameters["search"] = search
  if units is not None:
    parameters["filter"]["units"] = units
  items = session.call("item.get", parameters)
  return sorted(({"itemID": item["itemid"], "host": item["hosts"][0]["host"], "name": item["name"], "key": item["key_"],
    "units": item["units"], "interval": item["delay"], "history": item["history"], "trends": item["trends"],
    "lastValue": item["lastvalue"] if item["lastclock"] != "0" else None,
    "lastTime": isoTime(item["lastclock"]) if item["lastclock"] != "0" else None} for item in items),
    key=lambda row: (row["host"], row["name"]))


def parsedTime(label, text):
  try:
    moment = datetime.datetime.fromisoformat(text)
  except ValueError as error:
    raise ValueError(f"{label} is an ISO 8601 time with its offset: {error}") from error
  if moment.tzinfo is None:
    raise ValueError(f"{label} needs its UTC offset: {text}")
  return moment


def rawRetentionSeconds(session, item):
  housekeeping = session.call("housekeeping.get", {"output": ["hk_history_global", "hk_history"]})
  if housekeeping["hk_history_global"] == "1":
    return durationSeconds(housekeeping["hk_history"])
  return durationSeconds(item["history"])


def chosenResolution(session, items, resolution, start, now):
  if resolution != "auto":
    return resolution
  oldest = min(rawRetentionSeconds(session, item) for item in items)
  return "raw" if start >= now - datetime.timedelta(seconds=oldest) else "hourly"


def checkedOutputPath(outputPath, overwrite):
  if not os.path.isabs(outputPath) or not outputPath.lower().endswith(".csv"):
    raise ValueError(f"outputPath is an absolute path to a .csv file, got {outputPath}")
  if os.path.exists(outputPath) and not overwrite:
    raise ValueError(f"{outputPath} exists; pass overwrite to replace it")


def fetchRows(session, items, resolution, start, end):
  rows = []
  for valueType in sorted({item["value_type"] for item in items}):
    itemIDs = [item["itemid"] for item in items if item["value_type"] == valueType]
    window = {"itemids": itemIDs, "time_from": int(start.timestamp()), "time_till": int(end.timestamp())}
    if resolution == "raw":
      rows += [(record["itemid"], int(record["clock"]), record["value"]) for record in session.call("history.get",
        dict(window, history=int(valueType), output=["itemid", "clock", "value"], sortfield="clock", sortorder="ASC"))]
    else:
      rows += [(record["itemid"], int(record["clock"]), record["value_min"], record["value_avg"], record["value_max"])
        for record in session.call("trend.get", dict(window, output=["itemid", "clock", "value_min", "value_avg",
        "value_max"]))]
  return sorted(rows, key=lambda row: (row[1], row[0]))


def summary(item, rows, resolution):
  values = [float(row[2] if resolution == "raw" else row[3]) for row in rows]
  base = {"itemID": item["itemid"], "host": item["hosts"][0]["host"], "name": item["name"], "units": item["units"],
    "count": len(values)}
  if not values:
    return base
  return dict(base, minimum=min(float(row[2]) for row in rows), maximum=max(float(row[-1]) for row in rows),
    average=sum(values) / len(values), first=isoTime(rows[0][1]), last=isoTime(rows[-1][1]))


def writeHistory(session, itemIDs, start, end=None, resolution="auto", outputPath=None, overwrite=False, now=None):
  """Writes one row per value (raw) or per hour (hourly min, avg, max) of numeric items to a CSV file."""
  checkedChoice("resolution", resolution, resolutions)
  if not itemIDs:
    raise ValueError("no item IDs given")
  checkedOutputPath(outputPath, overwrite)
  now = now or datetime.datetime.now(datetime.UTC)
  startTime = parsedTime("start", start)
  endTime = parsedTime("end", end) if end else now
  if startTime >= endTime:
    raise ValueError(f"start {start} is not before end {endTime.isoformat()}")
  items = session.call("item.get", {"itemids": list(itemIDs), "output": ["itemid", "name", "units", "value_type",
    "history", "trends"], "selectHosts": ["host"], "templated": False})
  found = {item["itemid"]: item for item in items}
  missing = sorted(set(itemIDs) - set(found))
  if missing:
    raise ZabbixError(f"no host item with ID {', '.join(missing)}")
  textual = [itemID for itemID, item in found.items() if item["value_type"] not in numericTypes]
  if textual:
    raise ZabbixError(f"not numeric items: {', '.join(sorted(textual))}")
  chosen = chosenResolution(session, items, resolution, startTime, now)
  if chosen == "hourly":
    untrended = [itemID for itemID, item in found.items() if item["trends"] == "0"]
    if untrended:
      raise ZabbixError(f"items keep no hourly trends: {', '.join(sorted(untrended))}")
  rows = fetchRows(session, items, chosen, startTime, endTime)
  header = ["time", "itemID", "host", "name", "units"] + (["value"] if chosen == "raw" else ["min", "avg", "max"])
  os.makedirs(os.path.dirname(outputPath), exist_ok=True)
  temporaryPath = outputPath + ".partial"
  with open(temporaryPath, "w", newline="", encoding="utf-8") as output:
    writer = csv.writer(output)
    writer.writerow(header)
    for row in rows:
      item = found[row[0]]
      writer.writerow([isoTime(row[1]), row[0], item["hosts"][0]["host"], item["name"], item["units"], *row[2:]])
  os.replace(temporaryPath, outputPath)
  return {"path": outputPath, "resolution": chosen, "start": startTime.isoformat(), "end": endTime.isoformat(),
    "series": [summary(found[itemID], [row for row in rows if row[0] == itemID], chosen) for itemID in itemIDs]}
