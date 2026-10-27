import datetime
import unittest

from facetClient.timeRange import timeRange
from grafanaClient import logs
from grafanaClient.api import GrafanaError

now = datetime.datetime(2026, 10, 27, 6, 0, tzinfo=datetime.UTC)
lokiPrefix = "/api/datasources/proxy/uid/loki1/loki/api/v1"


class StandInGrafana:
  """Answers GET paths from canned handlers and records every call."""

  def __init__(self, handlers, dataSources=({"uid": "loki1", "type": "loki", "name": "Loki", "url": "https://loki"},)):
    self.handlers = dict(handlers, **{"/api/datasources": lambda query: list(dataSources)})
    self.calls = []

  def get(self, path, query=None):
    self.calls.append((path, query))
    return self.handlers[path](query)


class TimeRangeTests(unittest.TestCase):
  def testDurationsCountBackFromNow(self):
    self.assertEqual(timeRange("6h", None, now), (datetime.datetime(2026, 10, 27, 0, 0, tzinfo=datetime.UTC), now))
    self.assertEqual(timeRange("2d", "1d", now)[0], datetime.datetime(2026, 10, 25, 6, 0, tzinfo=datetime.UTC))

  def testISOTimesNeedAnOffsetAndAnOrder(self):
    with self.assertRaisesRegex(ValueError, "needs its UTC offset"):
      timeRange("2026-10-27T00:00:00", None, now)
    with self.assertRaisesRegex(ValueError, "is not before end"):
      timeRange("2026-10-27T07:00:00+00:00", None, now)
    with self.assertRaisesRegex(ValueError, "or a duration such as 6h"):
      timeRange("yesterday", None, now)


class LogTests(unittest.TestCase):
  def testSourcesGroupStreamsByHostAndJob(self):
    streams = [{"host": "feldspar", "job": "plex", "filename": "/a.log", "unit": "plex.service"},
      {"host": "feldspar", "job": "plex", "filename": "/b.log", "unit": "plex.service"},
      {"host": "pdu1", "job": "apcSyslog"}]
    session = StandInGrafana({lokiPrefix + "/series": lambda query: {"data": streams}})
    rows = logs.listLogSources(session, now=now)
    self.assertEqual(rows, [
      {"host": "feldspar", "job": "plex", "streams": 2, "labels": {"filename": ["/a.log", "/b.log"], "unit": ["plex.service"]}},
      {"host": "pdu1", "job": "apcSyslog", "streams": 1, "labels": {}}])
    self.assertEqual(session.calls[-1][1]["match[]"], ['{host=~".+"}', '{job=~".+"}'])
    self.assertEqual(session.calls[-1][1]["start"], int(datetime.datetime(2026, 10, 26, 6, tzinfo=datetime.UTC).timestamp()) * 10**9)

  def testSourcesNarrowToExactNames(self):
    session = StandInGrafana({lokiPrefix + "/series": lambda query: {"data": []}})
    logs.listLogSources(session, hosts=["labradorite-idrac", "a.b"], jobs=["plex"], now=now)
    self.assertEqual(session.calls[-1][1]["match[]"], ['{host=~"labradorite\\\\-idrac|a\\\\.b", job=~"plex"}'])

  def testQueryGroupsLinesWithNanosecondTimes(self):
    answer = {"data": {"resultType": "streams", "result": [{"stream": {"host": "feldspar"},
      "values": [["1793080000123456789", "Completed: 200 GET /"], ["1793080000000000001", "Started"]]}]}}
    session = StandInGrafana({lokiPrefix + "/query_range": lambda query: answer})
    result = logs.queryLogs(session, '{host="feldspar"}', limit=2, now=now)
    self.assertEqual(result, {"lineCount": 2, "limitReached": True, "streams": [{"labels": {"host": "feldspar"},
      "lines": [["2026-10-27T05:46:40.123456789Z", "Completed: 200 GET /"], ["2026-10-27T05:46:40.000000001Z", "Started"]]}]})
    self.assertEqual((session.calls[-1][1]["limit"], session.calls[-1][1]["direction"]), (2, "backward"))

  def testMetricQueriesAndLineQueriesAreKeptApart(self):
    matrix = {"data": {"resultType": "matrix", "result": []}}
    streams = {"data": {"resultType": "streams", "result": []}}
    with self.assertRaisesRegex(ValueError, "use grafanaQueryLogMetrics"):
      logs.queryLogs(StandInGrafana({lokiPrefix + "/query_range": lambda query: matrix}), "count_over_time({a=\"b\"}[5m])", now=now)
    with self.assertRaisesRegex(ValueError, "use grafanaQueryLogs"):
      logs.queryLogMetrics(StandInGrafana({lokiPrefix + "/query_range": lambda query: streams}), '{a="b"}', now=now)

  def testLimitAndDirectionAreChecked(self):
    session = StandInGrafana({})
    with self.assertRaisesRegex(ValueError, "limit is 1 to 5000"):
      logs.queryLogs(session, '{a="b"}', limit=0, now=now)
    with self.assertRaisesRegex(ValueError, "direction is one of"):
      logs.queryLogs(session, '{a="b"}', direction="up", now=now)

  def testMetricsBecomeTimeSeries(self):
    answer = {"data": {"resultType": "matrix", "result": [{"metric": {"host": "agate"},
      "values": [[1793059200, "265"], [1793062800, "308"]]}]}}
    session = StandInGrafana({lokiPrefix + "/query_range": lambda query: answer})
    self.assertEqual(logs.queryLogMetrics(session, 'sum by (host) (count_over_time({job=~".+"}[1h]))', now=now),
      [{"labels": {"host": "agate"}, "values": [["2026-10-27T00:00:00+00:00", 265.0], ["2026-10-27T01:00:00+00:00", 308.0]]}])

  def testTooManyPointsIsRefused(self):
    answer = {"data": {"resultType": "matrix", "result": [{"metric": {}, "values": [[1, "1"]] * 20001}]}}
    with self.assertRaisesRegex(ValueError, "20001 points"):
      logs.queryLogMetrics(StandInGrafana({lokiPrefix + "/query_range": lambda query: answer}), "rate({a=\"b\"}[1m])", now=now)

  def testExactlyOneLokiSourceIsRequired(self):
    session = StandInGrafana({}, dataSources=())
    with self.assertRaisesRegex(GrafanaError, "expected one Loki data source"):
      logs.labelValues(session, "job", now=now)

  def testFailedHealthCheckIsReportedForThatSource(self):
    def failing(query):
      raise GrafanaError("GET health: HTTP 400 connection refused")
    session = StandInGrafana({"/api/datasources/uid/loki1/health": failing})
    self.assertEqual(logs.listDataSources(session)[0]["health"],
      {"status": "ERROR", "message": "GET health: HTTP 400 connection refused"})


if __name__ == "__main__":
  unittest.main()
