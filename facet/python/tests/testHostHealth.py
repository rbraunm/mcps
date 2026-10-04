"""The health report's rules on fixed readings, and the real probes: Linux under Git for Windows' bash, Windows under
this machine's Windows PowerShell 5.1; only the connection is replaced."""
import http.server
import os
import shutil
import subprocess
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
  def __init__(self):
    self.bash = gitBashPath()

  def execute(self, command, standardInput=b"", timeoutSeconds=60):
    completed = subprocess.run([self.bash, "-c", command], input=standardInput, capture_output=True,
      timeout=timeoutSeconds)
    return completed.returncode, completed.stdout, completed.stderr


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
