"""The lab's logs: Loki queried through Grafana's data source proxy."""
import datetime
import re

from facetClient.timeRange import timeRange
from grafanaClient.api import GrafanaError

directions = ("backward", "forward")
maximumLines = 5000
maximumPoints = 20000
nanoseconds = 1_000_000_000


def lokiPath(session):
  sources = [source for source in session.get("/api/datasources") if source["type"] == "loki"]
  if len(sources) != 1:
    raise GrafanaError(f"expected one Loki data source, found {[source['name'] for source in sources]}")
  return f"/api/datasources/proxy/uid/{sources[0]['uid']}/loki/api/v1"


def window(start, end, now):
  startTime, endTime = timeRange(start, end, now)
  return {"start": int(startTime.timestamp() * nanoseconds), "end": int(endTime.timestamp() * nanoseconds)}


def isoNanoseconds(text):
  whole, fraction = divmod(int(text), nanoseconds)
  return datetime.datetime.fromtimestamp(whole, datetime.UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{fraction:09d}Z"


def regexAlternatives(values):
  """Exact names as one LogQL regex alternation, escaped for the regex and then for the string literal."""
  return "|".join(re.escape(value).replace("\\", "\\\\").replace('"', '\\"') for value in values)


def listLogSources(session, hosts=None, jobs=None, start="24h", end=None, now=None):
  """What ships logs: per host and job, the stream count and the values of every other label."""
  narrowing = []
  if hosts:
    narrowing.append(f'host=~"{regexAlternatives(hosts)}"')
  if jobs:
    narrowing.append(f'job=~"{regexAlternatives(jobs)}"')
  matches = ["{" + ", ".join(narrowing) + "}"] if narrowing else ['{host=~".+"}', '{job=~".+"}']
  streams = session.get(lokiPath(session) + "/series", dict(window(start, end, now), **{"match[]": matches}))["data"]
  sources = {}
  for labels in streams:
    key = (labels.get("host"), labels.get("job"))
    source = sources.setdefault(key, {"host": key[0], "job": key[1], "streams": 0, "labels": {}})
    source["streams"] += 1
    for name, value in labels.items():
      if name not in ("host", "job"):
        source["labels"].setdefault(name, set()).add(value)
  rows = sorted(sources.values(), key=lambda row: (row["host"] or "", row["job"] or ""))
  for row in rows:
    row["labels"] = {name: sorted(values) for name, values in sorted(row["labels"].items())}
  return rows


def labelValues(session, label, selector=None, start="24h", end=None, now=None):
  query = window(start, end, now)
  if selector:
    query["query"] = selector
  return session.get(lokiPath(session) + f"/label/{label}/values", query).get("data", [])


def queryLogs(session, logQL, start="1h", end=None, limit=100, direction="backward", now=None):
  """Log lines grouped by stream, newest first unless direction is forward."""
  if direction not in directions:
    raise ValueError(f"direction is one of {', '.join(directions)}, got {direction!r}")
  if not 1 <= limit <= maximumLines:
    raise ValueError(f"limit is 1 to {maximumLines}, got {limit}")
  answer = session.get(lokiPath(session) + "/query_range", dict(window(start, end, now), query=logQL, limit=limit,
    direction=direction))["data"]
  if answer["resultType"] != "streams":
    raise ValueError(f"{logQL} is a metric query ({answer['resultType']}); use grafanaQueryLogMetrics")
  streams = [{"labels": stream["stream"], "lines": [[isoNanoseconds(stamp), line] for stamp, line in stream["values"]]}
    for stream in answer["result"]]
  total = sum(len(stream["lines"]) for stream in streams)
  return {"lineCount": total, "limitReached": total >= limit, "streams": streams}


def queryLogMetrics(session, logQL, start="6h", end=None, step="5m", now=None):
  """A LogQL metric query (count_over_time, rate, sum by ...) as time series."""
  answer = session.get(lokiPath(session) + "/query_range", dict(window(start, end, now), query=logQL, step=step))["data"]
  if answer["resultType"] != "matrix":
    raise ValueError(f"{logQL} is not a metric query ({answer['resultType']}); use grafanaQueryLogs")
  points = sum(len(series["values"]) for series in answer["result"])
  if points > maximumPoints:
    raise ValueError(f"{points} points is more than {maximumPoints}; use a longer step or a shorter range")
  return [{"labels": series["metric"], "values": [[datetime.datetime.fromtimestamp(float(stamp), datetime.UTC).isoformat(),
    float(value)] for stamp, value in series["values"]]} for series in answer["result"]]


def health(session, uid):
  try:
    return session.get(f"/api/datasources/uid/{uid}/health")
  except GrafanaError as error:
    return {"status": "ERROR", "message": str(error)}


def listDataSources(session):
  return [{"name": source["name"], "uid": source["uid"], "type": source["type"], "url": source["url"],
    "health": health(session, source["uid"])} for source in session.get("/api/datasources")]
