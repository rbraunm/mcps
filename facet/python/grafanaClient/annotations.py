"""Annotations: marked moments or spans (a GPU installed, a host rebuilt) that Grafana draws on time series."""
import datetime

from facetClient.timeRange import moment, timeRange
from grafanaClient.api import GrafanaError

maximumAnnotations = 1000


def milliseconds(when):
  return int(when.timestamp() * 1000)


def isoMilliseconds(value):
  return datetime.datetime.fromtimestamp(value / 1000, datetime.UTC).isoformat(timespec="milliseconds")


def row(annotation):
  return {"id": annotation["id"], "time": isoMilliseconds(annotation["time"]),
    "timeEnd": isoMilliseconds(annotation["timeEnd"]) if annotation.get("timeEnd") not in (None, 0, annotation["time"]) else None,
    "text": annotation["text"], "tags": annotation.get("tags") or [], "dashboardUID": annotation.get("dashboardUID") or None,
    "panelID": annotation.get("panelId") or None, "by": annotation.get("login") or None}


def listAnnotations(session, start="30d", end=None, tags=None, dashboardUID=None, limit=100, now=None):
  if not 1 <= limit <= maximumAnnotations:
    raise ValueError(f"limit is 1 to {maximumAnnotations}, got {limit}")
  startTime, endTime = timeRange(start, end, now)
  query = {"from": milliseconds(startTime), "to": milliseconds(endTime), "limit": limit, "type": "annotation"}
  if tags:
    query["tags"] = list(tags)
    query["matchAny"] = "false"
  if dashboardUID:
    query["dashboardUID"] = dashboardUID
  return [row(annotation) for annotation in session.get("/api/annotations", query)]


def createAnnotation(session, text, tags=None, time=None, timeEnd=None, dashboardUID=None, panelID=None, now=None):
  """An annotation over every dashboard (no dashboardUID) or one dashboard or panel, read back after it is made."""
  if not text or not text.strip():
    raise ValueError("an annotation needs text")
  if panelID is not None and not dashboardUID:
    raise ValueError("panelID needs the dashboardUID it belongs to")
  now = now or datetime.datetime.now(datetime.UTC)
  start = moment("time", time, now) if time else now
  body = {"text": text, "tags": list(tags or []), "time": milliseconds(start)}
  if timeEnd:
    end = moment("timeEnd", timeEnd, now)
    if end <= start:
      raise ValueError(f"timeEnd {end.isoformat()} is not after time {start.isoformat()}")
    body["timeEnd"] = milliseconds(end)
  if dashboardUID:
    body["dashboardUID"] = dashboardUID
  if panelID is not None:
    body["panelId"] = panelID
  created = session.call("POST", "/api/annotations", body=body)
  found = [annotation for annotation in session.get("/api/annotations", {"from": body["time"],
    "to": body.get("timeEnd", body["time"]), "limit": maximumAnnotations, "type": "annotation"})
    if annotation["id"] == created["id"]]
  if not found:
    raise GrafanaError(f"annotation {created['id']} was created but does not read back")
  return row(found[0])


def deleteAnnotation(session, annotationID):
  session.call("DELETE", f"/api/annotations/{annotationID}")
  return {"deleted": annotationID}
