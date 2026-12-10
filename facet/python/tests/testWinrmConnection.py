"""WinRMConnection against a stand-in for pypsrp's runspace pool: one long-lived Windows PowerShell 5.1 process that,
like a pool's runspace, keeps global state between scripts and dot-sources a script unless it asks for a local scope."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from pypsrp.complex_objects import PSInvocationState, RunspacePoolState
from pypsrp.exceptions import WinRMTransportError

from facetClient.inventory import Host
from facetClient import winrmConnection
from facetClient.windowsJobs import WindowsJobs
from facetClient.winrmConnection import WinRMConnection, qualifiedUserName

endMarker = "FACET-END-OF-SCRIPT"


class PersistentRunspace:
  def __init__(self, appData):
    self.appData = appData
    self.state = RunspacePoolState.OPENED
    self.runs = 0
    self.process = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "-"],
      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
      env={**os.environ, "LOCALAPPDATA": appData})

  def open(self):
    pass

  def close(self):
    self.process.stdin.close()
    self.process.wait(timeout=60)

  def run(self, script, parameters, useLocalScope):
    self.runs += 1
    scriptPath = os.path.join(self.appData, f"script{self.runs}.ps1")
    parametersPath = os.path.join(self.appData, f"parameters{self.runs}.json")
    with open(scriptPath, "w", encoding="utf-8-sig") as scriptFile:
      scriptFile.write(script)
    with open(parametersPath, "w", encoding="utf-8") as parametersFile:
      json.dump(parameters, parametersFile)
    invoke = "&" if useLocalScope else "."
    self.process.stdin.write(
      f"$facetValues = @{{}}; (Get-Content -Raw -LiteralPath '{parametersPath}' | ConvertFrom-Json).psobject.Properties |"
      f" ForEach-Object {{ $facetValues[$_.Name] = $_.Value }}; try {{ {invoke} '{scriptPath}' @facetValues }}"
      f" catch {{ 'ERROR: ' + $_.Exception.Message }}; '{endMarker}'\n")
    self.process.stdin.flush()
    lines = []
    for line in self.process.stdout:
      line = line.rstrip("\r\n")
      if line == endMarker:
        return lines
      lines.append(line)
    raise AssertionError("the PowerShell process ended: " + "\n".join(lines))


class FakePowerShell:
  def __init__(self, pool):
    self.pool = pool
    self.script = None
    self.useLocalScope = None
    self.parameters = {}
    self.state = PSInvocationState.NOT_STARTED
    self.had_errors = False
    self.streams = SimpleNamespace(error=[])

  def add_script(self, script, use_local_scope=None):
    self.script = script
    self.useLocalScope = bool(use_local_scope)
    return self

  def add_parameter(self, name, value):
    self.parameters[name] = value
    return self

  def invoke(self):
    lines = self.pool.run(self.script, self.parameters, self.useLocalScope)
    self.state = PSInvocationState.COMPLETED
    errors = [line for line in lines if line.startswith("ERROR: ")]
    self.had_errors = bool(errors)
    self.streams.error = errors
    return [line for line in lines if not line.startswith("ERROR: ")]

  def close(self):
    pass


class RunspaceReuseTests(unittest.TestCase):
  def setUp(self):
    self.appData = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, self.appData, ignore_errors=True)
    host = Host(name="local", address="localhost", operatingSystem="windows", shell=None, domain=None, purpose=None)
    self.connection = WinRMConnection(host, login=("user", "password"))
    patches = [mock.patch("facetClient.winrmConnection.WSMan"),
      mock.patch("facetClient.winrmConnection.RunspacePool", side_effect=lambda wsman: PersistentRunspace(self.appData)),
      mock.patch("facetClient.winrmConnection.PowerShell", FakePowerShell)]
    for patch in patches:
      patch.start()
      self.addCleanup(patch.stop)
    self.addCleanup(self.connection.close)

  def testVariablesOfOneScriptDoNotReachTheNext(self):
    self.connection.runScript("param([string]$size) $leftover = 1", {"size": "5"})
    self.assertEqual(self.connection.runScript("$size = 7; $size.GetType().Name; [string]$leftover"), "Int32\n")

  def testJobReadAfterAScriptWithATypedSizeParameterStillReturnsOutput(self):
    jobs = WindowsJobs(self.connection)
    jobName = jobs.start(["'short'"])
    self.connection.runScript("param([string]$size, [string]$overwrite) 0", {"size": "5", "overwrite": "keep"})
    result = jobs.read(jobName, 60, 16384)
    self.assertEqual([step["stdout"].strip() for step in result["steps"]], ["short"])


class DroppableConnectionPool:
  """A pool whose connection the host can drop while it idles: every request then fails like the host's HTTP 400."""
  def __init__(self):
    self.state = RunspacePoolState.OPENED
    self.dropped = False
    self.closed = False
    self.scripts = []

  def open(self):
    pass

  def is_alive(self, timeout=None):
    self.requireConnection()
    return True

  def close(self):
    self.closed = True
    self.requireConnection()

  def requireConnection(self):
    if self.dropped:
      raise WinRMTransportError("http", 400, "")

  def run(self, script, parameters, useLocalScope):
    self.requireConnection()
    self.scripts.append(script)
    return ["done"]


class UserNameQualificationTests(unittest.TestCase):
  def testBareLocalAccountIsQualifiedWithTheLocalMachine(self):
    self.assertEqual(qualifiedUserName("claude"), ".\claude")

  def testDomainAndUPNAccountsAreLeftAlone(self):
    self.assertEqual(qualifiedUserName("claude@lab.example.test"), "claude@lab.example.test")
    self.assertEqual(qualifiedUserName("STRATA\claude"), "STRATA\claude")
    self.assertEqual(qualifiedUserName(".\claude"), ".\claude")

  def testConnectionOpensTheShellWithTheQualifiedName(self):
    host = Host(name="local", address="localhost", operatingSystem="windows", shell=None, domain=None, purpose=None)
    connection = WinRMConnection(host, login=("claude", "password"))
    with mock.patch("facetClient.winrmConnection.WSMan") as wsman,         mock.patch("facetClient.winrmConnection.RunspacePool", side_effect=lambda manager: DroppableConnectionPool()):
      connection.openPool()
    self.assertEqual(wsman.call_args.kwargs["username"], ".\claude")


class IdleCheckTimingTests(unittest.TestCase):
  def testTheShellIsCheckedBeforeWindowsDropsAnIdleConnection(self):
    hostDropsIdleConnectionsAfterSeconds = 120
    self.assertLess(winrmConnection.idleCheckSeconds, hostDropsIdleConnectionsAfterSeconds)


class IdleConnectionTests(unittest.TestCase):
  def setUp(self):
    self.pools = []
    host = Host(name="local", address="localhost", operatingSystem="windows", shell=None, domain=None, purpose=None)
    self.connection = WinRMConnection(host, login=("user", "password"))
    patches = [mock.patch("facetClient.winrmConnection.WSMan"),
      mock.patch("facetClient.winrmConnection.RunspacePool", side_effect=lambda wsman: self.newPool()),
      mock.patch("facetClient.winrmConnection.PowerShell", FakePowerShell),
      mock.patch("facetClient.winrmConnection.idleCheckSeconds", 0)]
    for patch in patches:
      patch.start()
      self.addCleanup(patch.stop)

  def newPool(self):
    pool = DroppableConnectionPool()
    self.pools.append(pool)
    return pool

  def testCommandAfterTheHostDroppedTheIdleConnectionRunsOnANewShell(self):
    self.assertEqual(self.connection.runScript("first"), "done")
    self.pools[0].dropped = True
    self.assertEqual(self.connection.runScript("second"), "done")
    self.assertEqual(len(self.pools), 2)
    self.assertEqual(self.pools[1].scripts, ["second"])
    self.assertTrue(self.pools[0].closed)

  def testCommandOverAConnectionTheHostStillHoldsKeepsTheShell(self):
    self.connection.runScript("first")
    self.connection.runScript("second")
    self.assertEqual(len(self.pools), 1)
    self.assertEqual(self.pools[0].scripts, ["first", "second"])


if __name__ == "__main__":
  unittest.main()
