"""facet's Grafana tools: the lab's logs in Loki, queried through Grafana, and Grafana's data sources."""
from mcp.server.mcpserver.exceptions import ToolError

from facetClient.secretStore import SecretStoreError
from grafanaClient import logs
from grafanaClient.api import GrafanaError, GrafanaSession, grafanaURL, tokenPath

instructions = (
  f"The grafana tools work on Grafana ({grafanaURL}) as its service account facet (token at OpenBao {tokenPath}). "
  "Every host's logs are in Loki, labelled host, job and per source unit, filename, container, level and so on. To "
  "answer a question about a host's or service's logs, start with grafanaListLogSources to see which jobs and labels "
  "it has, then query them with LogQL through grafanaQueryLogs (lines) or grafanaQueryLogMetrics (counts and rates "
  "over time). Times are an ISO 8601 time with its offset or a duration back from now such as 6h.")


def withGrafana(work):
  try:
    return work(GrafanaSession())
  except (GrafanaError, SecretStoreError, ValueError) as error:
    raise ToolError(str(error)) from error


def register(server):
  @server.tool()
  def grafanaListLogSources(hosts: list[str] | None = None, jobs: list[str] | None = None, start: str = "24h",
      end: str | None = None) -> list[dict]:
    """What ships logs between start and end: per host and job, the number of streams and every value of the other
    labels (unit, filename, container, service_name, level, ...), optionally narrowed to some hosts or jobs."""
    return withGrafana(lambda session: logs.listLogSources(session, hosts, jobs, start, end))

  @server.tool()
  def grafanaLabelValues(label: str, selector: str | None = None, start: str = "24h", end: str | None = None) -> list[str]:
    """The values one Loki label takes between start and end, optionally within a stream selector such as
    {host="peridot"}."""
    return withGrafana(lambda session: logs.labelValues(session, label, selector, start, end))

  @server.tool()
  def grafanaQueryLogs(logQL: str, start: str = "1h", end: str | None = None, limit: int = 100,
      direction: str = "backward") -> dict:
    """Log lines for a LogQL log query (a stream selector with optional filters and parsers, such as
    {host="feldspar", job="plex"} |~ "(?i)unauthori[sz]ed"), grouped by stream with nanosecond UTC times. At most limit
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
