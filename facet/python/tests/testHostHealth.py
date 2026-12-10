"""The health report's rules on fixed readings, and the real probes: Linux under Git for Windows' bash, Windows under
this machine's Windows PowerShell 5.1; only the connection is replaced."""
import datetime
import http.server
import os
import shutil
import subprocess
import tempfile
import threading
import unittest

from facetClient import hostHealth
from facetClient.hostHealth import HealthError
from facetClient.inventory import Host
from testLinuxJobs import gitBashPath
from testWindowsJobs import LocalPowerShell


def hostWith(operatingSystem, services):
  return Host(name="testHost", address="localhost", operatingSystem=operatingSystem,
    shell="bash" if operatingSystem == "linux" else None, domain=None, purpose=None, services=services)


def readingsWith(cpu=None, memory=None, disks=(), checks=None):
  return {"uptime": ["93600"], "cpu": cpu or ["12.5", "8", "0.5", "0.4", "0.3"],
    "memory": memory or [str(16 * 2 ** 30), str(8 * 2 ** 30), str(4 * 2 ** 30), str(4 * 2 ** 30)],
    "disks": [list(disk) for disk in disks], "failedUnits": ["logrotate.service"], "checks": checks or {}}


def diskAt(mount, usedGiB, availableGiB):
  return (mount, "ext4", str((usedGiB + availableGiB) * 2 ** 30), str(usedGiB * 2 ** 30), str(availableGiB * 2 ** 30))


class EvaluateTests(unittest.TestCase):
  def testHealthyHostReportsEveryReadingAndNoProblems(self):
    report = hostHealth.evaluate(hostWith("linux", ()), readingsWith(disks=[diskAt("/", 25, 75)]))
    self.assertEqual({key: report[key] for key in ("status", "uptime", "cpu", "memory", "disks", "failedUnits",
      "problems")}, {"status": "ok", "uptime": "1d 2h",
      "cpu": {"busyPercent": 12.5, "cores": 8, "load": [0.5, 0.4, 0.3], "status": "ok"},
      "memory": {"usedPercent": 50.0, "totalGiB": 16.0, "availableGiB": 8.0, "swapTotalGiB": 4.0,
        "swapUsedPercent": 0.0, "status": "ok"},
      "disks": [{"mount": "/", "fileSystem": "ext4", "usedPercent": 25.0, "totalGiB": 100.0, "availableGiB": 75.0,
        "status": "ok"}],
      "failedUnits": ["logrotate.service"], "problems": []})

  def testDiskLimitsAreWarningAt85AndCriticalAt95(self):
    disks = [diskAt("/a", 84, 16), diskAt("/b", 85, 15), diskAt("/c", 94, 6), diskAt("/d", 95, 5)]
    report = hostHealth.evaluate(hostWith("linux", ()), readingsWith(disks=disks))
    self.assertEqual([disk["status"] for disk in report["disks"]], ["ok", "warning", "warning", "critical"])
    self.assertEqual((report["status"], report["problems"]), ("critical",
      ["disk /b 85.0% used (warning)", "disk /c 94.0% used (warning)", "disk /d 95.0% used (critical)"]))

  def testDiskOfSizeZeroIsLeftOut(self):
    report = hostHealth.evaluate(hostWith("linux", ()), readingsWith(disks=[("/proc", "proc", "0", "0", "0")]))
    self.assertEqual(report["disks"], [])

  def testMemoryAndSwapLimits(self):
    gib = 2 ** 30
    cases = [((100, 11, 10, 10), "ok"), ((100, 10, 10, 10), "warning"), ((100, 3, 10, 10), "critical"),
      ((100, 50, 10, 2), "warning"), ((100, 50, 0, 0), "ok")]
    statuses = [hostHealth.evaluate(hostWith("linux", ()), readingsWith(memory=[str(value * gib) for value in case]))
      ["memory"]["status"] for case, _ in cases]
    self.assertEqual(statuses, [expected for _, expected in cases])

  def testBusyCPUIsAWarningAndLoadIsAbsentWhenNotReported(self):
    report = hostHealth.evaluate(hostWith("linux", ()), readingsWith(cpu=["90.0", "4", "", "", ""]))
    self.assertEqual((report["cpu"], report["status"], report["problems"]),
      ({"busyPercent": 90.0, "cores": 4, "load": None, "status": "warning"}, "warning", ["CPU 90.0% busy (warning)"]))

  def testMissingAvailableMemoryIsAnError(self):
    with self.assertRaises(HealthError):
      hostHealth.evaluate(hostWith("linux", ()), readingsWith(memory=["1024", "", "0", "0"]))

  def testEachCheckKindAndStateGetsItsStatus(self):
    cases = {
      "running": (("container", "running", "", "restarts 0"), "ok"),
      "healthy": (("container", "running", "healthy", "restarts 0"), "ok"),
      "starting": (("container", "running", "starting", "restarts 0"), "warning"),
      "unhealthy": (("container", "running", "unhealthy", "restarts 3"), "critical"),
      "exited": (("container", "exited", "", "restarts 0"), "critical"),
      "active": (("unit", "active", "", "exited"), "ok"),
      "activating": (("unit", "activating", "", "start"), "warning"),
      "failedUnit": (("unit", "failed", "", "failed"), "critical"),
      "crashLooping": (("unit", "crashLooping", "", "auto-restart, last result exit-code"), "critical"),
      "triggerFailed": (("unit", "triggerFailed", "", "certbot.service last result exit-code"), "warning"),
      "unresponsive": (("unit", "unresponsive", "", "/mnt/media did not answer statfs within 5s"), "critical"),
      "restartedRecently": (("container", "restartedRecently", "", "restarts 3"), "warning"),
      "restartedUnhealthy": (("container", "restartedRecently", "unhealthy", "restarts 3"), "critical"),
      "dockerHung": (("unresolved", "error", "", "docker inspect did not answer within 10s"), "critical"),
      "badURL": (("http", "error", "", "Invalid URI"), "critical"),
      "masked": (("unit", "masked", "", "dead"), "critical"),
      "redirect": (("http", "302", "", ""), "ok"),
      "notFound404": (("http", "404", "", ""), "critical"),
      "noAnswer": (("http", "000", "", "Connection refused"), "critical"),
      "listening": (("port", "listening", "", ""), "ok"),
      "closed": (("port", "closed", "", ""), "critical"),
      "noSS": (("port", "error", "", "ss is not installed"), "critical"),
      "serviceRunning": (("service", "Running", "", "start Auto"), "ok"),
      "servicePending": (("service", "Start Pending", "", "start Auto"), "warning"),
      "serviceStopped": (("service", "Stopped", "", "start Auto"), "critical"),
      "missing": (("unresolved", "notFound", "", "no container or systemd unit by that name"), "critical"),
    }
    services = tuple((name, (name,)) for name in cases)
    report = hostHealth.evaluate(hostWith("linux", services),
      readingsWith(checks={name: list(reading) for name, (reading, _) in cases.items()}))
    self.assertEqual({service["label"]: service["status"] for service in report["services"]},
      {name: expected for name, (_, expected) in cases.items()})

  def testServiceTakesItsWorstCheckAndProblemsNameTheFailingChecks(self):
    services = (("pok", ("eqemu_pok_web", "http://localhost:8202/health")), ("EQBCS", ("tcp/22112",)))
    report = hostHealth.evaluate(hostWith("linux", services), readingsWith(checks={
      "eqemu_pok_web": ["container", "running", "healthy", "restarts 0"],
      "http://localhost:8202/health": ["http", "502", "", ""],
      "tcp/22112": ["port", "closed", "", ""]}))
    self.assertEqual(([service["status"] for service in report["services"]], report["problems"]),
      (["critical", "critical"], ["pok: http://localhost:8202/health answered 502 (critical)",
        "EQBCS: nothing listens on tcp/22112 (critical)"]))


  def testFailedUnitsLeaveOutTheInventorysOwnUnits(self):
    services = (("Web", ("nginx",)), ("Renewal", ("certbot.timer",)))
    readings = readingsWith(checks={"nginx": ["unit", "failed", "", "failed"],
      "certbot.timer": ["unit", "active", "", "waiting"]})
    readings["failedUnits"] = ["nginx.service", "certbot.timer", "logrotate.service"]
    self.assertEqual(hostHealth.evaluate(hostWith("linux", services), readings)["failedUnits"], ["logrotate.service"])

  def testProblemsDescribeTheNewStatesInWords(self):
    services = (("App", ("app",)), ("Renewal", ("certbot.timer",)), ("Box", ("box",)), ("Odd", ("odd",)))
    report = hostHealth.evaluate(hostWith("linux", services), readingsWith(checks={
      "app": ["unit", "crashLooping", "", "auto-restart, last result exit-code"],
      "certbot.timer": ["unit", "triggerFailed", "", "certbot.service last result exit-code"],
      "box": ["container", "restartedRecently", "", "restarts 3"],
      "odd": ["unresolved", "error", "", "docker inspect did not answer within 10s"]}))
    self.assertEqual(report["problems"], [
      "App: app keeps restarting (auto-restart, last result exit-code) (critical)",
      "Renewal: certbot.timer: certbot.service last result exit-code (warning)",
      "Box: container box restarted within the last 10 minutes (restarts 3) (warning)",
      "Odd: odd could not be checked (docker inspect did not answer within 10s) (critical)"])


class ParseProbeTests(unittest.TestCase):
  probeText = ("uptime\t100\ncpu\t1.0\t2\t\t\t\nmemory\t100\t50\t0\t0\ndisk\t/\text4\t100\t10\t90\n"
    "failed\tlogrotate.service\ncheck\tnginx\tunit\tactive\t\trunning\n")

  def testLinesBecomeReadings(self):
    readings = hostHealth.parseProbe(self.probeText, ["nginx"])
    self.assertEqual(readings, {"uptime": ["100"], "cpu": ["1.0", "2", "", "", ""], "memory": ["100", "50", "0", "0"],
      "disks": [["/", "ext4", "100", "10", "90"]], "failedUnits": ["logrotate.service"],
      "checks": {"nginx": ["unit", "active", "", "running"]}})

  def testUnexpectedLineIsRefused(self):
    with self.assertRaises(HealthError):
      hostHealth.parseProbe(self.probeText + "sudo: a password is required\n", ["nginx"])

  def testUnreportedIdentifierIsRefused(self):
    with self.assertRaises(HealthError):
      hostHealth.parseProbe(self.probeText, ["nginx", "docker"])

  def testRepeatedReadingIsRefused(self):
    with self.assertRaises(HealthError):
      hostHealth.parseProbe(self.probeText + "cpu\t1.0\t2\t\t\t\n", ["nginx"])

  def testMissingCPUIsRefused(self):
    with self.assertRaises(HealthError):
      hostHealth.parseProbe(self.probeText.replace("cpu\t1.0\t2\t\t\t\n", ""), ["nginx"])


class LocalWebServer:
  """Answers 200 on /ok and 404 elsewhere, on a free loopback port."""

  def __enter__(self):
    class handler(http.server.BaseHTTPRequestHandler):
      def do_GET(self):
        self.send_response(200 if self.path == "/ok" else 404)
        self.end_headers()

      def log_message(self, *arguments):
        pass

    self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=self.server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{self.server.server_address[1]}"

  def __exit__(self, *arguments):
    self.server.shutdown()
    self.server.server_close()


class LocalBash:
  def __init__(self, environment=None):
    self.bash = gitBashPath()
    self.environment = environment

  def execute(self, command, standardInput=b"", timeoutSeconds=60):
    completed = subprocess.run([self.bash, "-c", command], input=standardInput, capture_output=True,
      timeout=timeoutSeconds, env=self.environment)
    return completed.returncode, completed.stdout, completed.stderr


stubPrograms = {
  "sudo": '[ "$1" = -n ] && shift\nexec "$@"\n',
  "docker": ('touch "$facetTestData/docker.called"\nname="${@: -1}"\n'
    'if [ -f "$facetTestData/docker.error" ]; then cat "$facetTestData/docker.error" >&2; exit 1; fi\n'
    'if [ -f "$facetTestData/containers/$name" ]; then cat "$facetTestData/containers/$name"; exit 0; fi\n'
    'echo "Error: No such container: $name" >&2\nexit 1\n'),
  "systemctl": ('if [ "$1" = list-units ]; then cat "$facetTestData/failed"; exit 0; fi\n'
    'value=""\nproperties=()\nname=""\nwhile [ $# -gt 0 ]; do\n  case $1 in\n    show|--) ;;\n'
    '    -p) properties+=("$2"); shift ;;\n    --value) value=yes ;;\n    *) name=$1 ;;\n  esac\n  shift\ndone\n'
    'file="$facetTestData/units/$name"\nfor property in "${properties[@]}"; do\n'
    '  line=$(grep "^$property=" "$file" 2> /dev/null)\n'
    '  [ -f "$file" ] || { [ "$property" = LoadState ] && line=LoadState=not-found; }\n'
    '  [ -n "$line" ] || line="$property="\n'
    '  if [ -n "$value" ]; then echo "${line#*=}"; else echo "$line"; fi\ndone\n'),
  "ss": '[ -f "$facetTestData/ports/${2#-}${3##*:}" ] && echo "LISTEN 0 4096 0.0.0.0:${3##*:} 0.0.0.0:*"\nexit 0\n',
  "systemd-detect-virt": '[ -f "$facetTestData/container" ] && { echo lxc; exit 0; }\necho none\nexit 1\n',
}


class LinuxProbeResolutionTests(unittest.TestCase):
  """The real Linux probe against stand-in docker, systemctl, ss, sudo, and systemd-detect-virt under Git Bash."""

  def setUp(self):
    self.folder = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, self.folder, True)
    self.data = os.path.join(self.folder, "data")
    stubs = os.path.join(self.folder, "stubs")
    os.makedirs(stubs)
    for folder in ("containers", "units", "ports"):
      os.makedirs(os.path.join(self.data, folder))
    for name, body in stubPrograms.items():
      with open(os.path.join(stubs, name), "w", newline="\n") as stub:
        stub.write("#!/bin/bash\n" + body)
    self.write("failed", "certbot.service loaded failed failed Certbot\n")
    self.environment = {**os.environ, "facetTestData": self.data.replace("\\", "/"),
      "PATH": stubs + os.pathsep + os.environ["PATH"]}

  def write(self, relativePath, content):
    with open(os.path.join(self.data, relativePath), "w", newline="\n") as dataFile:
      dataFile.write(content)

  def unit(self, name, **properties):
    self.write(os.path.join("units", name), "".join(f"{key}={value}\n" for key, value in properties.items()))

  def container(self, identifier, name, state, health, restarts, started):
    self.write(os.path.join("containers", identifier), f"/{name}|{state}|{health}|{restarts}|{started}\n")

  def probe(self, identifiers):
    text = hostHealth.runProbe(hostWith("linux", ()), LocalBash(self.environment), identifiers)
    return hostHealth.parseProbe(text, identifiers)

  def testNamesResolveToContainersAndUnitsWithTheirStates(self):
    longAgo = "2026-01-01T00:00:00.123456789Z"
    aMinuteAgo = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=60)).strftime(
      "%Y-%m-%dT%H:%M:%S.%fZ")
    self.unit("docker.service", ActiveState="active")
    self.container("web", "web", "running", "healthy", 0, longAgo)
    self.container("dead", "dead", "exited", "", 0, longAgo)
    self.container("flappy", "flappy", "running", "", 3, aMinuteAgo)
    self.container("prefix", "prefixedOther", "running", "", 0, longAgo)
    self.container("both", "both", "running", "", 0, longAgo)
    self.unit("both", LoadState="loaded", ActiveState="active", SubState="running")
    self.unit("nginx", LoadState="loaded", ActiveState="active", SubState="running")
    self.unit("hidden", LoadState="masked", ActiveState="inactive", SubState="dead")
    self.unit("flapping", LoadState="loaded", ActiveState="activating", SubState="auto-restart", Result="exit-code")
    self.unit("certbot.timer", LoadState="loaded", ActiveState="active", SubState="waiting", Triggers="certbot.service")
    self.unit("certbot.service", ActiveState="failed", Result="exit-code")
    self.unit("backup.timer", LoadState="loaded", ActiveState="active", SubState="waiting", Triggers="backup.service")
    self.unit("backup.service", ActiveState="inactive", Result="success")
    self.unit("mnt-good.mount", LoadState="loaded", ActiveState="active", SubState="mounted",
      Where=self.folder.replace("\\", "/"))
    self.unit("mnt-gone.mount", LoadState="loaded", ActiveState="active", SubState="mounted", Where="/facetNoSuchMount")
    self.write(os.path.join("ports", "tln22112"), "")
    self.write("container", "")
    identifiers = ["web", "dead", "flappy", "prefix", "both", "nginx", "hidden", "flapping", "certbot.timer",
      "backup.timer", "mnt-good.mount", "mnt-gone.mount", "tcp/22112", "tcp/22113", "nothing"]
    readings = self.probe(identifiers)
    self.assertEqual({identifier: tuple(readings["checks"][identifier][:3]) for identifier in identifiers}, {
      "web": ("container", "running", "healthy"), "dead": ("container", "exited", ""),
      "flappy": ("container", "restartedRecently", ""), "prefix": ("unresolved", "notFound", ""),
      "both": ("unresolved", "ambiguous", ""), "nginx": ("unit", "active", ""), "hidden": ("unit", "masked", ""),
      "flapping": ("unit", "crashLooping", ""), "certbot.timer": ("unit", "triggerFailed", ""),
      "backup.timer": ("unit", "active", ""), "mnt-good.mount": ("unit", "active", ""),
      "mnt-gone.mount": ("unit", "unresponsive", ""), "tcp/22112": ("port", "listening", ""),
      "tcp/22113": ("port", "closed", ""), "nothing": ("unresolved", "notFound", "")})
    self.assertEqual((readings["cpu"][2:], readings["failedUnits"], readings["checks"]["nothing"][3]),
      (["", "", ""], ["certbot.service"], "no container or systemd unit by that name"))

  def testStoppedDockerIsNeverTouched(self):
    self.unit("docker.service", ActiveState="inactive")
    self.container("web", "web", "running", "", 0, "2026-01-01T00:00:00Z")
    readings = self.probe(["web"])
    self.assertEqual((readings["checks"]["web"], os.path.exists(os.path.join(self.data, "docker.called"))), (
      ["unresolved", "notFound", "", "no systemd unit by that name; Docker is inactive, so containers were not checked"],
      False))

  def testDockerFailureIsReportedNotTakenForAbsence(self):
    self.unit("docker.service", ActiveState="active")
    self.write("docker.error", "Cannot connect to the Docker daemon at unix:///var/run/docker.sock\n")
    readings = self.probe(["web"])
    self.assertEqual(readings["checks"]["web"], ["unresolved", "error", "",
      "docker inspect failed: Cannot connect to the Docker daemon at unix:///var/run/docker.sock"])


class LinuxProbeTests(unittest.TestCase):
  """Git for Windows' bash emulates /proc and has df and curl, but no MemAvailable, systemctl, docker, or ss."""

  def testProbeReportsDisksAndChecksWhatItCan(self):
    with LocalWebServer() as baseURL:
      identifiers = [f"{baseURL}/ok", f"{baseURL}/missing", "tcp/1", "facetNoSuchThing"]
      text = hostHealth.runProbe(hostWith("linux", ()), LocalBash(), identifiers)
    readings = hostHealth.parseProbe(text, identifiers)
    disks = {disk[0]: disk for disk in readings["disks"]}
    self.assertEqual(int(disks["/"][2]), shutil.disk_usage("C:\\").total)
    self.assertEqual({identifier: readings["checks"][identifier][:2] for identifier in identifiers},
      {f"{baseURL}/ok": ["http", "200"], f"{baseURL}/missing": ["http", "404"], "tcp/1": ["port", "error"],
        "facetNoSuchThing": ["unresolved", "notFound"]})
    self.assertEqual((int(readings["cpu"][1]), readings["memory"][1]), (os.cpu_count(), ""))


class WindowsProbeTests(unittest.TestCase):
  def setUp(self):
    self.folder = os.path.join(os.environ["TEMP"], f"facetHealth{os.getpid()}")
    os.makedirs(self.folder, exist_ok=True)
    self.addCleanup(shutil.rmtree, self.folder, True)

  def testProbeReportsResourcesAndEveryCheckKind(self):
    with LocalWebServer() as baseURL:
      services = (("WMI", ("Winmgmt",)), ("RPC", ("tcp/135",)), ("Closed", ("tcp/1",)),
        ("Web", (f"{baseURL}/ok", f"{baseURL}/missing")), ("Nothing", ("facetNoSuchService",)))
      report = hostHealth.checkHost(hostWith("windows", services), LocalPowerShell(self.folder))
    checks = {check["identifier"]: (check["kind"], check["state"], check["status"]) for service in report["services"]
      for check in service["checks"]}
    self.assertEqual(checks, {"Winmgmt": ("service", "Running", "ok"), "tcp/135": ("port", "listening", "ok"),
      "tcp/1": ("port", "closed", "critical"), f"{baseURL}/ok": ("http", "200", "ok"),
      f"{baseURL}/missing": ("http", "404", "critical"),
      "facetNoSuchService": ("unresolved", "notFound", "critical")})
    disks = {disk["mount"]: disk for disk in report["disks"]}
    self.assertEqual((disks["C:"]["totalGiB"], report["cpu"]["cores"], report["status"]),
      (hostHealth.toGiB(shutil.disk_usage("C:\\").total), os.cpu_count(), "critical"))


if __name__ == "__main__":
  unittest.main()
