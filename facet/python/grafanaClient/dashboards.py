"""Dashboards. The repo's dashboard files are the source: Grafana loads them from a folder on selenite every 30
seconds and refuses changes made through its UI or API, so a change is a file edited, copied there, and waited for."""
import json
import os
import shlex
import time

from facetClient import linuxFiles
from grafanaClient.api import GrafanaError

provisioningHost = "selenite"
provisioningFolder = "/var/lib/grafana/dashboards/strata"
grafanaFields = ("id", "version")
waitSeconds = 120
pollSeconds = 3


def content(dashboard):
  return {key: value for key, value in dashboard.items() if key not in grafanaFields}


def listDashboards(session, query=None, tag=None):
  parameters = {"type": "dash-db"}
  if query:
    parameters["query"] = query
  if tag:
    parameters["tag"] = tag
  return [{"uid": found["uid"], "title": found["title"], "folder": found.get("folderTitle"), "tags": found["tags"],
    "url": session.url + found["url"]} for found in session.get("/api/search", parameters)]


def stored(session, uid):
  try:
    return session.get(f"/api/dashboards/uid/{uid}")
  except GrafanaError as error:
    if "HTTP 404" in str(error):
      return None
    raise


def getDashboard(session, uid, outputPath, overwrite=False):
  """Writes a dashboard's JSON, as the repo keeps it (no id), to outputPath and describes it."""
  if not os.path.isabs(outputPath) or not outputPath.lower().endswith(".json"):
    raise ValueError(f"outputPath is an absolute path to a .json file, got {outputPath}")
  if os.path.exists(outputPath) and not overwrite:
    raise ValueError(f"{outputPath} exists; pass overwrite to replace it")
  answer = stored(session, uid)
  if answer is None:
    raise GrafanaError(f"no dashboard with UID {uid}")
  dashboard = {key: value for key, value in answer["dashboard"].items() if key != "id"}
  os.makedirs(os.path.dirname(outputPath), exist_ok=True)
  with open(outputPath, "w", encoding="utf-8", newline="\n") as output:
    output.write(json.dumps(dashboard, indent=2) + "\n")
  meta = answer["meta"]
  return {"uid": uid, "title": dashboard["title"], "version": answer["dashboard"].get("version"),
    "folder": meta.get("folderTitle"), "provisioned": meta.get("provisioned", False),
    "provisionedFile": meta.get("provisionedExternalId") or None, "panels": len(dashboard.get("panels", [])),
    "path": outputPath}


def loadedFile(path):
  if not os.path.isabs(path) or not path.lower().endswith(".json"):
    raise ValueError(f"a dashboard file is an absolute path to a .json file, got {path}")
  with open(path, encoding="utf-8") as source:
    try:
      dashboard = json.load(source)
    except ValueError as error:
      raise ValueError(f"{path} is not JSON: {error}") from error
  for field in ("uid", "title"):
    if not isinstance(dashboard.get(field), str) or not dashboard[field]:
      raise ValueError(f"{path} has no {field}")
  if "id" in dashboard:
    raise ValueError(f"{path} carries an id; Grafana assigns it, so the file must not")
  return dashboard


def serving(wanted):
  return lambda answer: answer is not None and content(answer["dashboard"]) == wanted


def released(answer):
  return answer is not None and not answer["meta"].get("provisioned")


def waitFor(session, checks, clock=time.monotonic, sleep=time.sleep):
  """Polls until each UID's check passes on what Grafana serves for it (None when nothing); returns what it serves."""
  deadline = clock() + waitSeconds
  pending = dict(checks)
  held = {}
  while pending:
    for uid, check in list(pending.items()):
      answer = stored(session, uid)
      if check(answer):
        held[uid] = answer
        del pending[uid]
    if pending:
      if clock() >= deadline:
        raise GrafanaError(f"Grafana did not pick up {', '.join(sorted(pending))} within {waitSeconds} seconds")
      sleep(pollSeconds)
  return held


class ProvisioningHost:
  """selenite as the dashboards need it: copy a file into place as root, and run a command."""

  def __init__(self, connection):
    self.connection = connection

  def copy(self, localPath, remotePath):
    linuxFiles.putFile(self.connection, localPath, remotePath, True, True)

  def run(self, command):
    exitCode, output, errors = self.connection.execute(command)
    if exitCode != 0:
      raise GrafanaError(f"{command} on {provisioningHost} failed ({exitCode}): {errors.decode('utf-8', 'replace').strip()}")
    return output


def deployDashboards(session, host, paths, clock=time.monotonic, sleep=time.sleep):
  """Copies dashboard files to the provisioning folder and waits until Grafana serves exactly their content."""
  if not paths:
    raise ValueError("no dashboard files given")
  dashboards = {}
  names = {}
  for path in paths:
    dashboard = loadedFile(path)
    uid = dashboard["uid"]
    if uid in dashboards:
      raise ValueError(f"UID {uid} is in two of the files given")
    name = os.path.basename(path)
    if name in names:
      raise ValueError(f"two files are named {name}")
    answer = stored(session, uid)
    if answer is not None and not answer["meta"].get("provisioned"):
      raise GrafanaError(f"UID {uid} belongs to a dashboard made in Grafana, not one loaded from a file")
    if answer is not None and answer["meta"].get("provisionedExternalId") != name:
      raise GrafanaError(f"UID {uid} is loaded from {answer['meta'].get('provisionedExternalId')}, not {name}")
    dashboards[uid] = dashboard
    names[name] = path
  for name, path in names.items():
    remotePath = f"{provisioningFolder}/{name}"
    host.copy(path, remotePath)
    host.run(f"sudo chown root:grafana {shlex.quote(remotePath)} && sudo chmod 0644 {shlex.quote(remotePath)}")
  held = waitFor(session, {uid: serving(content(dashboard)) for uid, dashboard in dashboards.items()}, clock, sleep)
  return [{"uid": uid, "title": answer["dashboard"]["title"], "version": answer["dashboard"]["version"],
    "file": answer["meta"]["provisionedExternalId"], "url": session.url + answer["meta"]["url"]}
    for uid, answer in held.items()]


def removeDashboards(session, host, uids, clock=time.monotonic, sleep=time.sleep):
  """Deletes the files of dashboards loaded from the provisioning folder, then the dashboards Grafana keeps of them."""
  if not uids:
    raise ValueError("no UIDs given")
  files = {}
  for uid in uids:
    answer = stored(session, uid)
    if answer is None:
      raise GrafanaError(f"no dashboard with UID {uid}")
    if not answer["meta"].get("provisioned"):
      raise GrafanaError(f"{uid} was made in Grafana, not loaded from a file")
    files[uid] = answer["meta"]["provisionedExternalId"]
  for name in files.values():
    host.run(f"sudo rm {shlex.quote(provisioningFolder + '/' + name)}")
  # The provider has disableDeletion: Grafana keeps a dashboard whose file is gone as an ordinary one, and refuses
  # to delete it through the API while it is still provisioned.
  waitFor(session, {uid: released for uid in files}, clock, sleep)
  for uid in files:
    session.call("DELETE", f"/api/dashboards/uid/{uid}")
    if stored(session, uid) is not None:
      raise GrafanaError(f"{uid} was deleted but Grafana still serves it")
  return [{"uid": uid, "removedFile": name} for uid, name in files.items()]
