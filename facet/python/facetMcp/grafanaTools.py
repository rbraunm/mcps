"""facet's Grafana tools: the lab's logs in Loki queried through Grafana, data sources, dashboards and annotations."""
from mcp.server.mcpserver.exceptions import ToolError

from facetClient import labSettings
from facetClient.secretStore import SecretStoreError
from grafanaClient import annotations, dashboards, logs
from grafanaClient.api import GrafanaError, GrafanaSession, tokenPath

instructions = (
  f"The grafana tools work on Grafana ({labSettings.services().grafanaURL}) as its service account facet (token at OpenBao {tokenPath}). "
  "Every host's logs are in Loki, labelled host, job and per source unit, filename, container, level and so on. To "
  "answer a question about a host's or service's logs, start with grafanaListLogSources to see which jobs and labels "
  "it has, then query them with LogQL through grafanaQueryLogs (lines) or grafanaQueryLogMetrics (counts and rates "
  "over time). Times are an ISO 8601 time with its offset or a duration back from now such as 6h. Dashboards are "
  "files in the operations repo (monitoring/grafana/dashboards): edit the file, then grafanaDeployDashboards copies "
  "it to Grafana and waits until Grafana serves it; Grafana refuses changes made any other way.")


def withGrafana(work, failures=()):
  try:
    return work(GrafanaSession())
  except (GrafanaError, SecretStoreError, ValueError, OSError, *failures) as error:
    raise ToolError(str(error)) from error


def register(server, hostConnection, hostFailures):
  """hostConnection(name) is facet's connection to an inventory host; hostFailures are the errors it raises."""
  def provisioning():
    name = labSettings.services().grafanaHost
    return dashboards.ProvisioningHost(name, hostConnection(name))

  @server.tool()
  def grafanaListLogSources(hosts: list[str] | None = None, jobs: list[str] | None = None, start: str = "24h",
      end: str | None = None) -> list[dict]:
    """What ships logs between start and end: per host and job, the number of streams and every value of the other
    labels (unit, filename, container, service_name, level, ...), optionally narrowed to some hosts or jobs."""
    return withGrafana(lambda session: logs.listLogSources(session, hosts, jobs, start, end))

  @server.tool()
  def grafanaLabelValues(label: str, selector: str | None = None, start: str = "24h", end: str | None = None) -> list[str]:
    """The values one Loki label takes between start and end, optionally within a stream selector such as
    {host="gameserver"}."""
    return withGrafana(lambda session: logs.labelValues(session, label, selector, start, end))

  @server.tool()
  def grafanaQueryLogs(logQL: str, start: str = "1h", end: str | None = None, limit: int = 100,
      direction: str = "backward") -> dict:
    """Log lines for a LogQL log query (a stream selector with optional filters and parsers, such as
    {host="mediaserver", job="plex"} |~ "(?i)unauthori[sz]ed"), grouped by stream with nanosecond UTC times. At most limit
    lines (1 to 5000), newest first (backward) or oldest first (forward); limitReached says the limit cut it short."""
    return withGrafana(lambda session: logs.queryLogs(session, logQL, start, end, limit, direction))

  @server.tool()
  def grafanaQueryLogMetrics(logQL: str, start: str = "6h", end: str | None = None, step: str = "5m") -> list[dict]:
    """Time series for a LogQL metric query (count_over_time, rate, bytes_over_time, sum by (label) ...), one point
    per step: each series has its labels and [time, value] pairs. Refused above 20000 points."""
    return withGrafana(lambda session: logs.queryLogMetrics(session, logQL, start, end, step))

  @server.tool()
  def grafanaListDataSources() -> list[dict]:
    """Grafana's data sources with name, UID, type, URL, and the result of each one's health check."""
    return withGrafana(logs.listDataSources)

  @server.tool()
  def grafanaListDashboards(query: str | None = None, tag: str | None = None) -> list[dict]:
    """Dashboards with UID, title, folder, tags and URL, optionally matching a title search or a tag."""
    return withGrafana(lambda session: dashboards.listDashboards(session, query, tag))

  @server.tool()
  def grafanaGetDashboard(uid: str, outputPath: str, overwrite: bool = False) -> dict:
    """Writes a dashboard's JSON as Grafana serves it (without its id, as the repo keeps it) to outputPath (absolute
    .json; refused if it exists unless overwrite) and returns its title, version, folder, whether it is loaded from a
    file and which, and its panel count."""
    return withGrafana(lambda session: dashboards.getDashboard(session, uid, outputPath, overwrite))

  @server.tool()
  def grafanaDeployDashboards(paths: list[str]) -> list[dict]:
    """Copies dashboard JSON files (absolute paths, normally the repo's monitoring/grafana/dashboards/strata files) to
    Grafana's provisioning folder on its host and waits, up to 2 minutes, until Grafana serves exactly each file's
    content; returns each dashboard's UID, title, version and URL. A file needs a uid and title and no id; a UID that
    belongs to a dashboard made in Grafana, or loaded from a differently named file, is refused."""
    return withGrafana(lambda session: dashboards.deployDashboards(session, provisioning(),
      labSettings.services().grafanaDashboardFolder, paths),
      hostFailures)

  @server.tool()
  def grafanaRemoveDashboards(uids: list[str]) -> list[dict]:
    """Deletes the provisioning files of these dashboards on Grafana's provisioning host, waits (up to 2 minutes) until Grafana lets go
    of them, then deletes the dashboards themselves. Remove the repo file as well, or a later deploy brings it back."""
    return withGrafana(lambda session: dashboards.removeDashboards(session, provisioning(),
      labSettings.services().grafanaDashboardFolder, uids),
      hostFailures)

  @server.tool()
  def grafanaListAnnotations(start: str = "30d", end: str | None = None, tags: list[str] | None = None,
      dashboardUID: str | None = None, limit: int = 100) -> list[dict]:
    """Annotations between start and end: ID, time and end time, text, tags, dashboard and panel, and who made them.
    tags must all match."""
    return withGrafana(lambda session: annotations.listAnnotations(session, start, end, tags, dashboardUID, limit))

  @server.tool()
  def grafanaCreateAnnotation(text: str, tags: list[str] | None = None, time: str | None = None,
      timeEnd: str | None = None, dashboardUID: str | None = None, panelID: int | None = None) -> dict:
    """Marks a moment (time, default now) or a span (time to timeEnd) with text and tags. Without dashboardUID it
    belongs to the organisation, shown by any dashboard that queries annotations by tag; with it, on that dashboard
    (and panelID, one panel). Returns the annotation as read back."""
    return withGrafana(lambda session: annotations.createAnnotation(session, text, tags, time, timeEnd, dashboardUID,
      panelID))

  @server.tool()
  def grafanaDeleteAnnotation(annotationID: int) -> dict:
    """Deletes one annotation by ID."""
    return withGrafana(lambda session: annotations.deleteAnnotation(session, annotationID))
