"""One host's health: CPU, memory, disks, and its inventory services, measured by a probe run on the host."""
import base64
import datetime
import shlex

probeTimeoutSeconds = 60
gibibyte = 1024 ** 3
statusOrder = ("ok", "warning", "critical")
cpuWarningPercent = 90
memoryWarningPercent = 90
memoryCriticalPercent = 97
diskWarningPercent = 85
diskCriticalPercent = 95
swapWarningPercent = 80
checkKinds = {"http", "port", "container", "unit", "service", "unresolved"}
describedFields = ("identifier", "kind", "state", "health", "detail")

linuxProbe = r"""set -u
emit() {
  local IFS=$'\t'
  printf '%s\n' "$*"
}
clean() {
  printf '%s' "$1" | tr '\t\r\n' '   '
}
property() {
  printf '%s\n' "$1" | sed -n "s/^$2=//p" | head -n 1
}
read -r uptimeSeconds _ < /proc/uptime
emit uptime "${uptimeSeconds%.*}"
cpuTimes() {
  awk '$1 == "cpu" { printf "%.0f %.0f\n", $5 + $6, $2 + $3 + $4 + $5 + $6 + $7 + $8 + $9 }' /proc/stat
}
read -r idleBefore totalBefore <<< "$(cpuTimes)"
sleep 2
read -r idleAfter totalAfter <<< "$(cpuTimes)"
read -r load1 load5 load15 _ < /proc/loadavg
if systemd-detect-virt --container > /dev/null 2>&1; then
  load1=""
  load5=""
  load15=""
fi
busy=$(awk -v idle="$((idleAfter - idleBefore))" -v total="$((totalAfter - totalBefore))" \
  'BEGIN { if (total > 0) printf "%.1f", 100 * (1 - idle / total) }')
emit cpu "$busy" "$(nproc)" "$load1" "$load5" "$load15"
awk '/^MemTotal:/ { total = $2 } /^MemAvailable:/ { available = $2; hasAvailable = 1 }
  /^SwapTotal:/ { swapTotal = $2 } /^SwapFree:/ { swapFree = $2 }
  END { printf "memory\t%.0f\t%s\t%.0f\t%.0f\n", total * 1024, hasAvailable ? sprintf("%.0f", available * 1024) : "",
    swapTotal * 1024, swapFree * 1024 }' /proc/meminfo
df -l -B1 --output=fstype,size,used,avail,target -x tmpfs -x devtmpfs -x overlay -x squashfs -x efivarfs -x ramfs \
  -x fuse -x fuse.lxcfs 2> /dev/null |
  awk 'NR > 1 { mount = $5; for (i = 6; i <= NF; i++) mount = mount " " $i
    printf "disk\t%s\t%s\t%s\t%s\t%s\n", mount, $1, $2, $3, $4 }'
hasSystemd=""
command -v systemctl > /dev/null && hasSystemd=yes
if [ -n "$hasSystemd" ]; then
  timeout 10 systemctl list-units --failed --no-legend --plain 2> /dev/null | awk '{ printf "failed\t%s\n", $1 }'
fi
dockerState=absent
if command -v docker > /dev/null; then
  # docker.socket starts a stopped daemon on first use, so a check must not touch docker unless it already runs.
  dockerState=unknown
  [ -n "$hasSystemd" ] && dockerState=$(timeout 10 systemctl show -p ActiveState --value docker.service 2> /dev/null)
fi
checkUnit() {
  local identifier=$1 properties=$2 loadState activeState subState triggered triggeredProperties result where
  loadState=$(property "$properties" LoadState)
  activeState=$(property "$properties" ActiveState)
  subState=$(property "$properties" SubState)
  if [ "$loadState" != loaded ]; then
    emit check "$identifier" unit "$loadState" "" "$subState"
    return
  fi
  case $subState in
    auto-restart|auto-restart-queued)
      emit check "$identifier" unit crashLooping "" "$subState, last result $(property "$properties" Result)"
      return
      ;;
  esac
  case $identifier in
    *.timer)
      for triggered in $(property "$properties" Triggers); do
        if ! triggeredProperties=$(timeout 10 systemctl show -p ActiveState -p Result -- "$triggered" 2>&1); then
          emit check "$identifier" unresolved error "" "systemctl show $triggered failed: $(clean "$triggeredProperties")"
          return
        fi
        result=$(property "$triggeredProperties" Result)
        if [ "$result" != success ] || [ "$(property "$triggeredProperties" ActiveState)" = failed ]; then
          emit check "$identifier" unit triggerFailed "" "$triggered last result $result"
          return
        fi
      done
      ;;
    *.mount)
      where=$(property "$properties" Where)
      if [ "$activeState" = active ] && ! sudo -n timeout 5 stat -f -c %b -- "$where" > /dev/null 2>&1; then
        emit check "$identifier" unit unresponsive "" "$where did not answer statfs within 5s"
        return
      fi
      ;;
  esac
  emit check "$identifier" unit "$activeState" "" "$subState"
}
checkContainer() {
  local identifier=$1 inspected=$2 containerState containerHealth restarts startedAt startedSeconds
  IFS='|' read -r _ containerState containerHealth restarts startedAt <<< "$inspected"
  if [ "$containerState" = running ] && [ "$restarts" -gt 0 ] &&
    startedSeconds=$(date -d "$startedAt" +%s 2> /dev/null) && [ $(($(date +%s) - startedSeconds)) -lt 600 ]; then
    containerState=restartedRecently
  fi
  emit check "$identifier" container "$containerState" "$containerHealth" "restarts $restarts"
}
printf '%s' "$1" | base64 -d | while IFS= read -r identifier; do
  [ -n "$identifier" ] || continue
  case $identifier in
    http://*|https://*)
      if ! command -v curl > /dev/null; then
        emit check "$identifier" http error "" "curl is not installed"
        continue
      fi
      answer=$(curl -sk -g -o /dev/null -w '%{http_code}\t%{errormsg}' --max-time 10 "$identifier")
      emit check "$identifier" http "${answer%%$'\t'*}" "" "$(clean "${answer#*$'\t'}")"
      ;;
    tcp/*|udp/*)
      if ! command -v ss > /dev/null; then
        emit check "$identifier" port error "" "ss is not installed"
        continue
      fi
      protocolFlag=t
      [ "${identifier%%/*}" = udp ] && protocolFlag=u
      if [ -n "$(ss -H -${protocolFlag}ln "sport = :${identifier#*/}")" ]; then
        emit check "$identifier" port listening "" ""
      else
        emit check "$identifier" port closed "" ""
      fi
      ;;
    *)
      inspected=""
      failure=""
      if [ "$dockerState" = active ]; then
        inspected=$(sudo -n timeout 10 docker inspect --type container \
          -f '{{.Name}}|{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.RestartCount}}|{{.State.StartedAt}}' \
          -- "$identifier" 2>&1)
        inspectStatus=$?
        if [ $inspectStatus -eq 124 ]; then
          failure="docker inspect did not answer within 10s"
        elif [ $inspectStatus -ne 0 ]; then
          case $inspected in
            *"No such container"*|*"No such object"*) ;;
            *) failure="docker inspect failed: $(clean "$inspected")" ;;
          esac
        fi
        [ $inspectStatus -eq 0 ] && [ "${inspected%%|*}" = "/$identifier" ] || inspected=""
      fi
      properties=""
      if [ -n "$hasSystemd" ]; then
        if ! properties=$(timeout 10 systemctl show -p LoadState -p ActiveState -p SubState -p Result -p Triggers \
          -p Where -- "$identifier" 2>&1); then
          failure="${failure:+$failure; }systemctl show failed: $(clean "$properties")"
        fi
        loadState=$(property "$properties" LoadState)
        [ -n "$loadState" ] && [ "$loadState" != not-found ] || properties=""
      fi
      if [ -n "$failure" ]; then
        emit check "$identifier" unresolved error "" "$failure"
      elif [ -n "$inspected" ] && [ -n "$properties" ]; then
        emit check "$identifier" unresolved ambiguous "" "both a container and a systemd unit"
      elif [ -n "$inspected" ]; then
        checkContainer "$identifier" "$inspected"
      elif [ -n "$properties" ]; then
        checkUnit "$identifier" "$properties"
      else
        case $dockerState in
          absent) emit check "$identifier" unresolved notFound "" "no systemd unit by that name" ;;
          active) emit check "$identifier" unresolved notFound "" "no container or systemd unit by that name" ;;
          *) emit check "$identifier" unresolved notFound "" \
            "no systemd unit by that name; Docker is ${dockerState:-not reporting its state}, so containers were not checked" ;;
        esac
      fi
      ;;
  esac
done
"""

windowsProbe = r"""param([string[]]$identifiers)
$ErrorActionPreference = 'Stop'
function Write-ProbeLine([string[]]$fields) {
  Write-Output (($fields | ForEach-Object { "$_" -replace "[`t`r`n]", ' ' }) -join "`t")
}
$invariant = [Globalization.CultureInfo]::InvariantCulture
$system = Get-CimInstance Win32_OperatingSystem
Write-ProbeLine @('uptime', ([long]((Get-Date) - $system.LastBootUpTime).TotalSeconds).ToString($invariant))
$before = Get-CimInstance Win32_PerfRawData_PerfOS_Processor -Filter "Name='_Total'"
Start-Sleep -Seconds 2
$after = Get-CimInstance Win32_PerfRawData_PerfOS_Processor -Filter "Name='_Total'"
$idleFraction = ($after.PercentProcessorTime - $before.PercentProcessorTime) / ($after.Timestamp_Sys100NS - $before.Timestamp_Sys100NS)
# Idle time is counted in whole clock ticks, so on an idle processor it can run slightly past the elapsed time.
$busyPercent = [Math]::Max(0, 100 * (1 - $idleFraction))
$cores = (Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
Write-ProbeLine @('cpu', $busyPercent.ToString('0.0', $invariant), "$cores", '', '', '')
$memory = Get-CimInstance Win32_PerfRawData_PerfOS_Memory
$pageFiles = @(Get-CimInstance Win32_PageFileUsage)
$swapTotal = [long](($pageFiles | Measure-Object -Property AllocatedBaseSize -Sum).Sum) * 1MB
$swapUsed = [long](($pageFiles | Measure-Object -Property CurrentUsage -Sum).Sum) * 1MB
Write-ProbeLine @('memory', ([long]$system.TotalVisibleMemorySize * 1024).ToString($invariant), "$($memory.AvailableBytes)",
  "$swapTotal", "$($swapTotal - $swapUsed)")
foreach ($disk in @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3')) {
  Write-ProbeLine @('disk', $disk.DeviceID, $disk.FileSystem, "$($disk.Size)", "$($disk.Size - $disk.FreeSpace)", "$($disk.FreeSpace)")
}
if (-not ('FacetHealthCertificates' -as [type])) {
  Add-Type -TypeDefinition @'
using System.Net.Security;
using System.Security.Cryptography.X509Certificates;
public static class FacetHealthCertificates {
  public static bool AcceptAny(object sender, X509Certificate certificate, X509Chain chain, SslPolicyErrors errors) {
    return true;
  }
}
'@
}
$acceptAny = [Delegate]::CreateDelegate([System.Net.Security.RemoteCertificateValidationCallback],
  [FacetHealthCertificates].GetMethod('AcceptAny'))
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12
foreach ($identifier in @($identifiers)) {
  if ($identifier -match '^https?://') {
    try {
      $request = [System.Net.HttpWebRequest]::Create($identifier)
      $request.Timeout = 10000
      $request.AllowAutoRedirect = $false
      $request.ServerCertificateValidationCallback = $acceptAny
      $response = $request.GetResponse()
      Write-ProbeLine @('check', $identifier, 'http', ([int]$response.StatusCode).ToString($invariant), '', '')
      $response.Close()
    } catch [System.Net.WebException] {
      $failure = $_.Exception
      if ($failure.Response) {
        Write-ProbeLine @('check', $identifier, 'http', ([int]$failure.Response.StatusCode).ToString($invariant), '', '')
        $failure.Response.Close()
      } else {
        Write-ProbeLine @('check', $identifier, 'http', '000', '', $failure.Message)
      }
    } catch {
      Write-ProbeLine @('check', $identifier, 'http', 'error', '', $_.Exception.Message)
    }
  } elseif ($identifier -match '^(tcp|udp)/(\d+)$') {
    $port = [int]$Matches[2]
    if ($Matches[1] -eq 'tcp') {
      $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    } else {
      $listeners = @(Get-NetUDPEndpoint -LocalPort $port -ErrorAction SilentlyContinue)
    }
    $state = if ($listeners.Count -gt 0) { 'listening' } else { 'closed' }
    Write-ProbeLine @('check', $identifier, 'port', $state, '', '')
  } else {
    $found = @(Get-CimInstance Win32_Service -Filter "Name='$identifier' OR DisplayName='$identifier'")
    if ($found.Count -eq 0) {
      Write-ProbeLine @('check', $identifier, 'unresolved', 'notFound', '', 'no Windows service by that name')
    } elseif ($found.Count -gt 1) {
      Write-ProbeLine @('check', $identifier, 'unresolved', 'ambiguous', '', "matches $(($found | ForEach-Object Name) -join ', ')")
    } else {
      Write-ProbeLine @('check', $identifier, 'service', $found[0].State, '', "start $($found[0].StartMode)")
    }
  }
}
"""


class HealthError(Exception):
  pass


def runProbe(host, connection, identifiers):
  """The probe's output lines; Linux gets the identifiers base64-encoded as one argument, Windows as a parameter."""
  if host.operatingSystem == "windows":
    return connection.runScript(windowsProbe, {"identifiers": list(identifiers)})
  encoded = base64.b64encode("".join(f"{identifier}\n" for identifier in identifiers).encode("utf-8")).decode("ascii")
  exitCode, output, errors = connection.execute(f"bash -c {shlex.quote(linuxProbe)} facetHealth {shlex.quote(encoded)}",
    timeoutSeconds=probeTimeoutSeconds)
  if exitCode != 0:
    raise HealthError(f"the health probe on {host.name} failed (exit {exitCode}): "
      + errors.decode("utf-8", errors="replace").strip())
  return output.decode("utf-8", errors="replace")


def parseNumber(text, what):
  try:
    return float(text)
  except ValueError as error:
    raise HealthError(f"the probe reported {what} as {text!r}") from error


def parseProbe(text, identifiers):
  """Readings from the probe's tab-separated lines; every expected line must be present exactly once."""
  readings = {"disks": [], "failedUnits": [], "checks": {}}
  for line in text.splitlines():
    if not line.strip():
      continue
    fields = line.split("\t")
    kind = fields[0]
    if kind in ("uptime", "cpu", "memory"):
      if kind in readings:
        raise HealthError(f"the probe reported {kind} twice")
      readings[kind] = fields[1:]
    elif kind == "disk" and len(fields) == 6:
      readings["disks"].append(fields[1:])
    elif kind == "failed" and len(fields) == 2:
      readings["failedUnits"].append(fields[1])
    elif kind == "check" and len(fields) == 6 and fields[2] in checkKinds:
      if fields[1] in readings["checks"]:
        raise HealthError(f"the probe reported {fields[1]} twice")
      readings["checks"][fields[1]] = fields[2:]
    else:
      raise HealthError(f"the probe wrote an unexpected line: {line!r}")
  for required in ("uptime", "cpu", "memory"):
    if required not in readings:
      raise HealthError(f"the probe did not report {required}")
  missing = set(identifiers) - readings["checks"].keys()
  if missing:
    raise HealthError(f"the probe did not report {sorted(missing)}")
  return readings


def worst(statuses):
  return max(statuses, key=statusOrder.index, default="ok")


def usageStatus(percent, warningPercent, criticalPercent):
  if percent >= criticalPercent:
    return "critical"
  return "warning" if percent >= warningPercent else "ok"


def toGiB(byteCount):
  return round(byteCount / gibibyte, 1)


def checkStatus(kind, state, health):
  if kind == "http":
    return "ok" if state.isdigit() and 100 <= int(state) < 400 else "critical"
  if kind == "port":
    return "ok" if state == "listening" else "critical"
  if kind == "container":
    if state not in ("running", "restartedRecently"):
      return "critical"
    healthStatus = {"": "ok", "healthy": "ok", "starting": "warning"}.get(health, "critical")
    return worst([healthStatus, "warning" if state == "restartedRecently" else "ok"])
  if kind == "unit":
    return {"active": "ok", "activating": "warning", "reloading": "warning", "triggerFailed": "warning"}.get(state,
      "critical")
  if kind == "service":
    if state == "Running":
      return "ok"
    return "warning" if state.endswith("Pending") else "critical"
  return "critical"


def describeCheck(identifier, kind, state, health, detail):
  if kind == "http":
    return f"{identifier} gave no response ({detail})" if state in ("000", "error") else f"{identifier} answered {state}"
  if kind == "port":
    return f"{identifier}: {detail}" if state == "error" else f"nothing listens on {identifier}"
  if kind == "container" and state == "restartedRecently":
    return f"container {identifier} restarted within the last 10 minutes ({detail}" + (f", {health})" if health else ")")
  if kind == "container":
    return f"container {identifier} is {state}" + (f" ({health})" if health else "")
  if kind == "unit" and state == "crashLooping":
    return f"{identifier} keeps restarting ({detail})"
  if kind == "unit" and state in ("triggerFailed", "unresponsive"):
    return f"{identifier}: {detail}"
  if kind in ("unit", "service"):
    return f"{identifier} is {state}" + (f" ({detail})" if detail else "")
  outcome = {"ambiguous": "is ambiguous", "notFound": "was not found"}.get(state, "could not be checked")
  return f"{identifier} {outcome} ({detail})"


def usedPercent(usedBytes, availableBytes):
  """Like df: used against what non-root users can use, so reserved blocks count as unavailable."""
  return round(100 * usedBytes / (usedBytes + availableBytes), 1) if usedBytes + availableBytes else 0.0


def cpuReport(fields):
  busyPercent = parseNumber(fields[0], "CPU use")
  return {"busyPercent": busyPercent, "cores": int(parseNumber(fields[1], "cores")),
    "load": [parseNumber(value, "load") for value in fields[2:5]] if fields[2] else None,
    "status": "warning" if busyPercent >= cpuWarningPercent else "ok"}


def memoryReport(host, fields):
  totalText, availableText, swapTotalText, swapFreeText = fields
  if not availableText:
    raise HealthError(f"{host.name} does not report available memory")
  total, available = parseNumber(totalText, "total memory"), parseNumber(availableText, "available memory")
  swapTotal, swapFree = parseNumber(swapTotalText, "swap"), parseNumber(swapFreeText, "free swap")
  memoryUsed = usedPercent(total - available, available)
  swapUsed = usedPercent(swapTotal - swapFree, swapFree)
  return {"usedPercent": memoryUsed, "totalGiB": toGiB(total), "availableGiB": toGiB(available),
    "swapTotalGiB": toGiB(swapTotal), "swapUsedPercent": swapUsed,
    "status": worst([usageStatus(memoryUsed, memoryWarningPercent, memoryCriticalPercent),
      "warning" if swapUsed >= swapWarningPercent else "ok"])}


def diskReport(fields):
  mount, fileSystem, sizeText, usedText, availableText = fields
  used, available = parseNumber(usedText, f"use of {mount}"), parseNumber(availableText, f"free space on {mount}")
  diskUsed = usedPercent(used, available)
  return {"mount": mount, "fileSystem": fileSystem, "usedPercent": diskUsed,
    "totalGiB": toGiB(parseNumber(sizeText, f"the size of {mount}")), "availableGiB": toGiB(available),
    "status": usageStatus(diskUsed, diskWarningPercent, diskCriticalPercent)}


def serviceReport(label, identifiers, checkReadings):
  checks = []
  for identifier in identifiers:
    kind, state, health, detail = checkReadings[identifier]
    checks.append({"identifier": identifier, "kind": kind, "state": state, "health": health, "detail": detail,
      "status": checkStatus(kind, state, health)})
  return {"label": label, "status": worst(check["status"] for check in checks), "checks": checks}


def evaluate(host, readings):
  """The report for host from parsed probe readings, with a status for every item and the problems in words."""
  cpu = cpuReport(readings["cpu"])
  memory = memoryReport(host, readings["memory"])
  disks = [diskReport(fields) for fields in readings["disks"] if parseNumber(fields[2], f"the size of {fields[0]}")]
  services = [serviceReport(label, identifiers, readings["checks"]) for label, identifiers in host.services]
  problems = []
  if cpu["status"] != "ok":
    problems.append(f"CPU {cpu['busyPercent']}% busy ({cpu['status']})")
  if memory["status"] != "ok":
    problems.append(f"memory {memory['usedPercent']}% used, swap {memory['swapUsedPercent']}% used "
      f"({memory['status']})")
  problems += [f"disk {disk['mount']} {disk['usedPercent']}% used ({disk['status']})" for disk in disks
    if disk["status"] != "ok"]
  problems += [f"{service['label']}: {describeCheck(**{key: check[key] for key in describedFields})} ({check['status']})"
    for service in services for check in service["checks"] if check["status"] != "ok"]
  checkedUnits = {name for _, identifiers in host.services for identifier in identifiers
    for name in (identifier, f"{identifier}.service")}
  uptimeSeconds = int(parseNumber(readings["uptime"][0], "uptime"))
  return {"host": host.name, "status": worst(item["status"] for item in [cpu, memory, *disks, *services]),
    "checked": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
    "uptime": f"{uptimeSeconds // 86400}d {uptimeSeconds % 86400 // 3600}h", "cpu": cpu, "memory": memory,
    "disks": disks, "services": services,
    "failedUnits": [unit for unit in readings["failedUnits"] if unit not in checkedUnits], "problems": problems}


def checkHost(host, connection):
  identifiers = list(dict.fromkeys(identifier for _, group in host.services for identifier in group))
  return evaluate(host, parseProbe(runProbe(host, connection, identifiers), identifiers))
