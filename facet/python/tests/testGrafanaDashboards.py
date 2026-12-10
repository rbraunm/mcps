import datetime
import json
import os
import tempfile
import unittest

from grafanaClient import annotations, dashboards
from grafanaClient.api import GrafanaError

now = datetime.datetime(2026, 10, 27, 6, 0, tzinfo=datetime.UTC)


dashboardFolder = "/srv/dashboards"

class StandInGrafana:
  """Holds dashboards by UID and annotations by ID; dashboards change only when the stand-in host provisions them."""

  url = "https://grafana"

  def __init__(self, provisioned=(), made=()):
    self.dashboards = {}
    for name, dashboard in provisioned:
      self.dashboards[dashboard["uid"]] = (dict(dashboard, id=1, version=1), {"provisioned": True,
        "provisionedExternalId": name, "url": "/d/" + dashboard["uid"], "folderTitle": "Strata logs"})
    for dashboard in made:
      self.dashboards[dashboard["uid"]] = (dict(dashboard, id=2, version=4), {"provisioned": False, "url": "/d/x"})
    self.annotations = {}
    self.calls = []

  def get(self, path, query=None):
    self.calls.append(("GET", path, query))
    if path.startswith("/api/dashboards/uid/"):
      uid = path.rsplit("/", 1)[1]
      if uid not in self.dashboards:
        raise GrafanaError(f"GET {path}: HTTP 404 Dashboard not found")
      dashboard, meta = self.dashboards[uid]
      return {"dashboard": dashboard, "meta": meta}
    if path == "/api/annotations":
      return [annotation for annotation in self.annotations.values() if query["from"] <= annotation["time"] <= query["to"]]
    raise AssertionError(path)

  def call(self, method, path, query=None, body=None):
    self.calls.append((method, path, body))
    if method == "POST" and path == "/api/annotations":
      annotationID = len(self.annotations) + 1
      self.annotations[annotationID] = dict(body, id=annotationID, login="sa-1-facet")
      return {"id": annotationID}
    if method == "DELETE" and path.startswith("/api/dashboards/uid/"):
      uid = path.rsplit("/", 1)[1]
      if self.dashboards[uid][1]["provisioned"]:
        raise GrafanaError(f"DELETE {path}: HTTP 400 provisioned dashboard cannot be deleted")
      del self.dashboards[uid]
      return {"uid": uid}
    if method == "DELETE":
      del self.annotations[int(path.rsplit("/", 1)[1])]
      return {}
    raise AssertionError(path)


class StandInProvisioningHost:
  """The provisioning folder under disableDeletion: a copied file becomes the served dashboard; a removed file's
  dashboard stays, no longer provisioned."""

  def __init__(self, grafana, serveAfterPolls=0):
    self.grafana = grafana
    self.serveAfterPolls = serveAfterPolls
    self.commands = []
    self.copies = []
    self.pending = []
    self.removed = []

  def copy(self, localPath, remotePath):
    self.copies.append((os.path.basename(localPath), remotePath))
    with open(localPath, encoding="utf-8") as source:
      self.pending.append((os.path.basename(remotePath), json.load(source)))

  def run(self, command):
    self.commands.append(command)
    if command.startswith("sudo rm "):
      self.removed.append(command.rsplit("/", 1)[1])
    return b""

  def tick(self):
    if self.serveAfterPolls > 0:
      self.serveAfterPolls -= 1
      return
    for name, dashboard in self.pending:
      self.grafana.dashboards[dashboard["uid"]] = (dict(dashboard, id=1, version=2), {"provisioned": True,
        "provisionedExternalId": name, "url": "/d/" + dashboard["uid"]})
    self.pending = []
    for uid, (dashboard, meta) in self.grafana.dashboards.items():
      if meta.get("provisionedExternalId") in self.removed:
        self.grafana.dashboards[uid] = (dashboard, dict(meta, provisioned=False, provisionedExternalId=""))
    self.removed = []


class FakeClock:
  def __init__(self, provisioning):
    self.now = 0.0
    self.provisioning = provisioning

  def clock(self):
    return self.now

  def sleep(self, seconds):
    self.now += seconds
    self.provisioning.tick()


def dashboardFile(folder, name, **fields):
  path = os.path.join(folder, name)
  with open(path, "w", encoding="utf-8") as output:
    json.dump(fields, output, indent=2)
  return path


class DeployTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory()

  def tearDown(self):
    self.folder.cleanup()

  def deploy(self, grafana, paths, serveAfterPolls=0):
    provisioning = StandInProvisioningHost(grafana, serveAfterPolls)
    timer = FakeClock(provisioning)
    return dashboards.deployDashboards(grafana, provisioning, dashboardFolder, paths, timer.clock, timer.sleep), provisioning, timer

  def testDeployCopiesSetsOwnershipAndWaitsForTheNewContent(self):
    grafana = StandInGrafana(provisioned=[("labLogs.json", {"uid": "strataLabLogs", "title": "Lab logs", "panels": []})])
    path = dashboardFile(self.folder.name, "labLogs.json", uid="strataLabLogs", title="Lab logs", panels=[{"id": 1}])
    result, provisioning, timer = self.deploy(grafana, [path], serveAfterPolls=2)
    self.assertEqual(provisioning.copies, [("labLogs.json", "/srv/dashboards/labLogs.json")])
    self.assertEqual(provisioning.commands, ["sudo chown root:grafana /srv/dashboards/labLogs.json && "
      "sudo chmod 0644 /srv/dashboards/labLogs.json"])
    self.assertEqual(result, [{"uid": "strataLabLogs", "title": "Lab logs", "version": 2, "file": "labLogs.json",
      "url": "https://grafana/d/strataLabLogs"}])
    self.assertEqual(timer.now, 9.0)

  def testDeployTimesOutWhenGrafanaNeverServesTheFile(self):
    grafana = StandInGrafana()
    path = dashboardFile(self.folder.name, "new.json", uid="newBoard", title="New")
    with self.assertRaisesRegex(GrafanaError, "did not pick up newBoard within 120 seconds"):
      self.deploy(grafana, [path], serveAfterPolls=1000)

  def testDashboardMadeInGrafanaIsNotOverwritten(self):
    grafana = StandInGrafana(made=[{"uid": "handMade", "title": "Hand made"}])
    path = dashboardFile(self.folder.name, "handMade.json", uid="handMade", title="Hand made")
    with self.assertRaisesRegex(GrafanaError, "made in Grafana"):
      self.deploy(grafana, [path])

  def testUIDLoadedFromAnotherFileIsRefused(self):
    grafana = StandInGrafana(provisioned=[("labLogs.json", {"uid": "strataLabLogs", "title": "Lab logs"})])
    path = dashboardFile(self.folder.name, "labLogsCopy.json", uid="strataLabLogs", title="Lab logs")
    with self.assertRaisesRegex(GrafanaError, "loaded from labLogs.json, not labLogsCopy.json"):
      self.deploy(grafana, [path])

  def testFilesAreCheckedBeforeAnythingIsCopied(self):
    grafana = StandInGrafana()
    good = dashboardFile(self.folder.name, "good.json", uid="good", title="Good")
    withID = dashboardFile(self.folder.name, "withID.json", uid="withID", title="With id", id=7)
    noTitle = dashboardFile(self.folder.name, "noTitle.json", uid="noTitle")
    for bad, message in ((withID, "carries an id"), (noTitle, "has no title")):
      provisioning = StandInProvisioningHost(grafana)
      with self.assertRaisesRegex(ValueError, message):
        dashboards.deployDashboards(grafana, provisioning, dashboardFolder, [good, bad])
      self.assertEqual(provisioning.copies, [])

  def testRemoveDeletesTheFileThenTheDashboardGrafanaKeeps(self):
    grafana = StandInGrafana(provisioned=[("old.json", {"uid": "oldBoard", "title": "Old"})])
    provisioning = StandInProvisioningHost(grafana, serveAfterPolls=2)
    timer = FakeClock(provisioning)
    self.assertEqual(dashboards.removeDashboards(grafana, provisioning, dashboardFolder, ["oldBoard"], timer.clock, timer.sleep),
      [{"uid": "oldBoard", "removedFile": "old.json"}])
    self.assertEqual(provisioning.commands, ["sudo rm /srv/dashboards/old.json"])
    self.assertEqual([call[:2] for call in grafana.calls if call[0] == "DELETE"], [("DELETE", "/api/dashboards/uid/oldBoard")])
    self.assertNotIn("oldBoard", grafana.dashboards)
    self.assertEqual(timer.now, 9.0)

  def testRemoveDeletesNothingWhileGrafanaStillProvisionsIt(self):
    grafana = StandInGrafana(provisioned=[("old.json", {"uid": "oldBoard", "title": "Old"})])
    provisioning = StandInProvisioningHost(grafana, serveAfterPolls=1000)
    timer = FakeClock(provisioning)
    with self.assertRaisesRegex(GrafanaError, "did not pick up oldBoard within 120 seconds"):
      dashboards.removeDashboards(grafana, provisioning, dashboardFolder, ["oldBoard"], timer.clock, timer.sleep)
    self.assertEqual([call for call in grafana.calls if call[0] == "DELETE"], [])
    self.assertIn("oldBoard", grafana.dashboards)

  def testRemoveRefusesADashboardMadeInGrafana(self):
    grafana = StandInGrafana(made=[{"uid": "handMade", "title": "Hand made"}])
    provisioning = StandInProvisioningHost(grafana)
    with self.assertRaisesRegex(GrafanaError, "made in Grafana"):
      dashboards.removeDashboards(grafana, provisioning, dashboardFolder, ["handMade"])
    self.assertEqual(provisioning.commands, [])

  def testGetWritesTheDashboardWithoutItsID(self):
    grafana = StandInGrafana(provisioned=[("labLogs.json", {"uid": "strataLabLogs", "title": "Lab logs", "panels": [{}, {}]})])
    path = os.path.join(self.folder.name, "out", "labLogs.json")
    result = dashboards.getDashboard(grafana, "strataLabLogs", path)
    with open(path, encoding="utf-8") as written:
      self.assertEqual(json.load(written), {"uid": "strataLabLogs", "title": "Lab logs", "panels": [{}, {}], "version": 1})
    self.assertEqual((result["provisioned"], result["provisionedFile"], result["panels"]), (True, "labLogs.json", 2))
    with self.assertRaisesRegex(ValueError, "exists"):
      dashboards.getDashboard(grafana, "strataLabLogs", path)


class AnnotationTests(unittest.TestCase):
  def testSpanIsCreatedAndReadBack(self):
    grafana = StandInGrafana()
    row = annotations.createAnnotation(grafana, "GPU installed in labradorite", tags=["labradorite", "hardware"],
      time="2026-10-27T00:32:00+00:00", timeEnd="2026-10-27T00:58:00+00:00", now=now)
    self.assertEqual(row, {"id": 1, "time": "2026-10-27T00:32:00.000+00:00", "timeEnd": "2026-10-27T00:58:00.000+00:00",
      "text": "GPU installed in labradorite", "tags": ["labradorite", "hardware"], "dashboardUID": None, "panelID": None,
      "by": "sa-1-facet"})

  def testMomentDefaultsToNow(self):
    grafana = StandInGrafana()
    row = annotations.createAnnotation(grafana, "deploy", now=now)
    self.assertEqual((row["time"], row["timeEnd"]), ("2026-10-27T06:00:00.000+00:00", None))

  def testBadAnnotationsAreRefusedBeforeAnyCall(self):
    grafana = StandInGrafana()
    for arguments, message in (({"text": " "}, "needs text"), ({"text": "x", "panelID": 2}, "panelID needs"),
        ({"text": "x", "time": "1h", "timeEnd": "2h"}, "is not after time")):
      with self.assertRaisesRegex(ValueError, message):
        annotations.createAnnotation(grafana, now=now, **arguments)
    self.assertEqual(grafana.calls, [])

  def testDeleteRemovesIt(self):
    grafana = StandInGrafana()
    row = annotations.createAnnotation(grafana, "temporary", now=now)
    annotations.deleteAnnotation(grafana, row["id"])
    self.assertEqual(annotations.listAnnotations(grafana, start="1h", now=now), [])


if __name__ == "__main__":
  unittest.main()
