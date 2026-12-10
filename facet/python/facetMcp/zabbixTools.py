"""facet's Zabbix tools: the problems and disabled alerts on the lab's Zabbix server, and what is done about them."""
import logging

from mcp.server.mcpserver.exceptions import ToolError

from facetClient.secretStore import SecretStoreError
from zabbixClient import alerts, history, items, problems
from facetClient import labSettings
from zabbixClient.api import ZabbixError, ZabbixSession

log = logging.getLogger("facetMcp.zabbix")
instructions = (
  f"The zabbix tools work on the lab's Zabbix server ({labSettings.services().zabbixURL}) as Claude's Zabbix user "
  f"(OpenBao {labSettings.services().zabbixLogin}). Open "
  "problems, disabled alerts and unsupported items are worklists: zabbixListProblems, zabbixListDisabledAlerts and "
  "zabbixListUnsupportedItems show them, zabbixResolveProblems settles problems with a disposition, and "
  "zabbixEnableAlerts turns disabled alerts back on. A disabled alert should be a temporary condition, and an "
  "unsupported item is monitoring that does not work. zabbixFindItems and zabbixGetHistory pull numeric data (power, "
  "temperatures, load) into a local CSV file for charting.")


def withZabbix(work):
  try:
    with ZabbixSession() as session:
      return work(session)
  except (ZabbixError, SecretStoreError, ValueError, OSError) as error:
    raise ToolError(str(error)) from error


def register(server):
  @server.tool()
  def zabbixListProblems(hosts: list[str] | None = None, minimumSeverity: str = "notClassified",
      nameContains: str | None = None, acknowledged: bool | None = None, suppressed: bool | None = None,
      sortBy: str = "severity") -> list[dict]:
    """Open problems: event ID, trigger ID, hosts, severity, start time, name, acknowledged, suppressedUntil (a time,
    indefinitely, or null), whether Zabbix lets it be closed by hand, and its history of actions and messages.
    Filters: Zabbix host names, minimumSeverity (notClassified, information, warning, average, high, disaster), a
    case-insensitive name match, acknowledged, suppressed. sortBy is severity (highest first, then oldest),
    started (oldest first), or host."""
    return withZabbix(lambda session: problems.listProblems(session, hosts, minimumSeverity, nameContains,
      acknowledged, suppressed, sortBy))

  @server.tool()
  def zabbixResolveProblems(eventIDs: list[str], disposition: str, reason: str | None = None,
      suppressUntil: str | None = None, allHosts: bool = False) -> dict:
    """Settles open problems. disposition:
    acknowledged - known and being worked; the problem stays open. Needs reason.
    suppressed - hidden until suppressUntil (ISO 8601 with its offset) or "indefinitely". Needs reason.
    fixed - closes the problem. Needs reason. Refused, with nothing done, when any problem's alert does not allow
    closing by hand (most template alerts); those close when their condition clears.
    falsePositive - disables the problem's alert on its host, or with allHosts every host's copy of it from the
    same template (copies made by nested discovery cannot be traced to their template and are refused). Takes no
    reason: Zabbix keeps none, and the disabled alert shows in zabbixListDisabledAlerts.
    The reason is written to each problem's history in Zabbix and read back."""
    def resolve(session):
      result = problems.resolveProblems(session, eventIDs, disposition, reason, suppressUntil, allHosts)
      log.info("zabbix problems %s: %s%s", disposition, ",".join(eventIDs), " (all hosts)" if allHosts else "")
      return result
    return withZabbix(resolve)

  @server.tool()
  def zabbixListDisabledAlerts(hosts: list[str] | None = None, nameContains: str | None = None,
      sortBy: str = "disabledAt") -> list[dict]:
    """Alerts (triggers) disabled on hosts, a worklist: each should be a temporary condition. Trigger ID, host,
    name, severity, whether discovery made it, and who disabled it and when from Zabbix's audit log (null when the
    audit log no longer holds it). Alerts that discovery disabled because what they watched is gone are left out.
    sortBy is disabledAt (oldest first, unknown first), host, or severity (highest first)."""
    return withZabbix(lambda session: alerts.listDisabledAlerts(session, hosts, nameContains, sortBy))

  @server.tool()
  def zabbixEnableAlerts(triggerIDs: list[str]) -> dict:
    """Turns disabled alerts (trigger IDs from zabbixListDisabledAlerts) back on, all or none: refused when any ID
    is not a disabled host alert."""
    def enable(session):
      result = alerts.enableAlerts(session, triggerIDs)
      log.info("zabbix alerts enabled: %s", ",".join(triggerIDs))
      return result
    return withZabbix(enable)

  @server.tool()
  def zabbixListUnsupportedItems(hosts: list[str] | None = None, nameContains: str | None = None,
      sortBy: str = "host") -> list[dict]:
    """Items and discovery rules on monitored hosts that are enabled but unsupported (Zabbix cannot collect them), a
    worklist: item ID, host, kind (item or discoveryRule), name, key, Zabbix's error, origin (template, host when made
    on the host itself, or nestedDiscovery, which the API does not trace to its template) and the template's name,
    whether discovery made it, when it last had a value (null if never), and the enabled alerts that read it and so
    cannot fire. Items discovery no longer finds are left out. Filters: Zabbix host names, a case-insensitive name
    match. sortBy is host or template."""
    return withZabbix(lambda session: items.listUnsupportedItems(session, hosts, nameContains, sortBy))

  @server.tool()
  def zabbixFindItems(hosts: list[str] | None = None, nameContains: str | None = None, keyContains: str | None = None,
      units: str | None = None) -> list[dict]:
    """Numeric items on monitored hosts: item ID, host, name, key, units, interval, history and trend retention, and
    the last value and its time. Filters: Zabbix host names, case-insensitive name and key matches, exact units (W,
    A, V; temperatures are in the units the template gives)."""
    return withZabbix(lambda session: history.findItems(session, hosts, nameContains, keyContains, units))

  @server.tool()
  def zabbixGetHistory(itemIDs: list[str], start: str, outputPath: str, end: str | None = None,
      resolution: str = "auto", overwrite: bool = False) -> dict:
    """Writes numeric items' values between start and end (ISO 8601 with offset, or a duration back from now such as
    24h or 7d; end defaults to now) to the CSV
    file outputPath (absolute, on this workstation; refused if it exists unless overwrite). resolution: raw (every
    value: time, itemID, host, name, units, value), hourly (trends: min, avg, max per hour instead of value), or auto
    (raw when the whole range is still within raw history, else hourly). Returns the path, the resolution used, and
    per item its count, minimum, maximum, average, and first and last times."""
    return withZabbix(lambda session: history.writeHistory(session, itemIDs, start, end, resolution, outputPath,
      overwrite))
