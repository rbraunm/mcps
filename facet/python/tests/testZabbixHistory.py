import csv
import datetime
import os
import tempfile
import unittest

from standInZabbix import StandInZabbix
from zabbixClient import history
from zabbixClient.api import ZabbixError

now = datetime.datetime(2026, 10, 27, tzinfo=datetime.UTC)


def item(itemID, valueType="0", trends="365d", name="Probe [CPU1 Temp]: Value", units="C"):
  return {"itemid": itemID, "name": name, "units": units, "value_type": valueType, "history": "31d", "trends": trends,
    "hosts": [{"host": "labradorite-idrac"}]}


def standIn(items, historyRecords=(), trendRecords=(), globalHistory="90d"):
  return StandInZabbix(
    item_get=lambda parameters: [record for record in items if record["itemid"] in parameters["itemids"]],
    housekeeping_get=lambda parameters: {"hk_history_global": "1" if globalHistory else "0",
      "hk_history": globalHistory or "90d"},
    history_get=lambda parameters: [record for record in historyRecords if record["itemid"] in parameters["itemids"]],
    trend_get=lambda parameters: [record for record in trendRecords if record["itemid"] in parameters["itemids"]])


class HistoryTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory()
    self.path = os.path.join(self.folder.name, "out", "temperatures.csv")

  def tearDown(self):
    self.folder.cleanup()

  def readCSV(self):
    with open(self.path, newline="", encoding="utf-8") as source:
      return list(csv.reader(source))

  def testDurations(self):
    self.assertEqual([history.durationSeconds(text) for text in ("90d", "31d", "1w", "3600", "2h")],
      [7776000, 2678400, 604800, 3600, 7200])
    with self.assertRaisesRegex(ZabbixError, "cannot read the retention"):
      history.durationSeconds("{$HISTORY}")

  def testRawRowsAreWrittenInTimeOrderWithASummary(self):
    session = standIn([item("1"), item("2", valueType="3", name="Inlet", units="C")],
      historyRecords=[{"itemid": "1", "clock": "1000", "value": "40"}, {"itemid": "1", "clock": "3000", "value": "50"},
        {"itemid": "2", "clock": "2000", "value": "30"}])
    result = history.writeHistory(session, ["1", "2"], "2026-10-26T00:00:00+00:00", outputPath=self.path, now=now)
    self.assertEqual(result["resolution"], "raw")
    self.assertEqual(self.readCSV(), [["time", "itemID", "host", "name", "units", "value"],
      ["1970-01-01T00:16:40+00:00", "1", "labradorite-idrac", "Probe [CPU1 Temp]: Value", "C", "40"],
      ["1970-01-01T00:33:20+00:00", "2", "labradorite-idrac", "Inlet", "C", "30"],
      ["1970-01-01T00:50:00+00:00", "1", "labradorite-idrac", "Probe [CPU1 Temp]: Value", "C", "50"]])
    self.assertEqual(result["series"][0], {"itemID": "1", "host": "labradorite-idrac",
      "name": "Probe [CPU1 Temp]: Value", "units": "C", "count": 2, "minimum": 40.0, "maximum": 50.0, "average": 45.0,
      "first": "1970-01-01T00:16:40+00:00", "last": "1970-01-01T00:50:00+00:00"})
    historyCalls = [parameters["history"] for method, parameters in session.calls if method == "history.get"]
    self.assertEqual(historyCalls, [0, 3])

  def testAutoUsesTrendsBeyondRawRetention(self):
    session = standIn([item("1")], trendRecords=[{"itemid": "1", "clock": "3600", "value_min": "38",
      "value_avg": "41.5", "value_max": "47"}], globalHistory="90d")
    result = history.writeHistory(session, ["1"], "2026-01-01T00:00:00+00:00", outputPath=self.path, now=now)
    self.assertEqual(result["resolution"], "hourly")
    self.assertEqual(self.readCSV()[1], ["1970-01-01T01:00:00+00:00", "1", "labradorite-idrac",
      "Probe [CPU1 Temp]: Value", "C", "38", "41.5", "47"])
    self.assertEqual((result["series"][0]["minimum"], result["series"][0]["average"], result["series"][0]["maximum"]),
      (38.0, 41.5, 47.0))

  def testAutoUsesTheItemRetentionWithoutAGlobalOverride(self):
    session = standIn([item("1")], globalHistory=None)
    result = history.writeHistory(session, ["1"], "2026-09-20T00:00:00+00:00", outputPath=self.path, now=now)
    self.assertEqual(result["resolution"], "hourly")

  def testExistingFileIsKeptWithoutOverwrite(self):
    os.makedirs(os.path.dirname(self.path))
    with open(self.path, "w") as existing:
      existing.write("keep")
    with self.assertRaisesRegex(ValueError, "exists"):
      history.writeHistory(standIn([item("1")]), ["1"], "2026-10-26T00:00:00+00:00", outputPath=self.path, now=now)
    with open(self.path) as existing:
      self.assertEqual(existing.read(), "keep")

  def testRelativeOrNonCSVPathIsRefused(self):
    for path in ("out.csv", os.path.join(self.folder.name, "out.json")):
      with self.assertRaisesRegex(ValueError, "absolute path to a .csv"):
        history.writeHistory(standIn([item("1")]), ["1"], "2026-10-26T00:00:00+00:00", outputPath=path, now=now)

  def testHourlyRefusesItemsWithoutTrends(self):
    with self.assertRaisesRegex(ZabbixError, "keep no hourly trends: 1"):
      history.writeHistory(standIn([item("1", trends="0")]), ["1"], "2026-10-26T00:00:00+00:00", resolution="hourly",
        outputPath=self.path, now=now)

  def testTextItemsAndUnknownIDsAreRefused(self):
    with self.assertRaisesRegex(ZabbixError, "not numeric items: 1"):
      history.writeHistory(standIn([item("1", valueType="4")]), ["1"], "2026-10-26T00:00:00+00:00",
        outputPath=self.path, now=now)
    with self.assertRaisesRegex(ZabbixError, "no host item with ID 9"):
      history.writeHistory(standIn([item("1")]), ["1", "9"], "2026-10-26T00:00:00+00:00", outputPath=self.path,
        now=now)

  def testStartMustPrecedeEndAndCarryAnOffset(self):
    with self.assertRaisesRegex(ValueError, "is not before end"):
      history.writeHistory(standIn([item("1")]), ["1"], "2026-10-28T00:00:00+00:00", outputPath=self.path, now=now)
    with self.assertRaisesRegex(ValueError, "needs its UTC offset"):
      history.writeHistory(standIn([item("1")]), ["1"], "2026-10-26T00:00:00", outputPath=self.path, now=now)
    self.assertFalse(os.path.exists(self.path))


if __name__ == "__main__":
  unittest.main()
