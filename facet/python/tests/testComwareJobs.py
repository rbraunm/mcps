"""Comware jobs against a scripted switch: only the SSH session and the secret store are replaced."""
import unittest
from unittest import mock

from facetClient import comwareJobs
from facetClient.comwareJobs import ComwareConnection, ComwareJobs
from facetClient.inventory import Host
from facetClient.linuxJobs import JobError

unlockPassword = "unlock-secret"
host = Host(name="switch", address="10.0.0.2", operatingSystem="comware", shell=None, domain=None, purpose=None)


class FakeSwitch:
  def __init__(self, commands, unlockAccepted=True):
    self.commands = commands
    self.unlockAccepted = unlockAccepted
    self.pending = b"\r\n<HPE>"
    self.stage = "user"
    self.sent = []
    self.closed = False

  def send(self, text):
    line = text.rstrip("\r")
    self.sent.append(line)
    if self.stage == "user" and line == "_cmdline-mode on":
      self.stage = "confirm"
      reply = "All commands can be displayed and executed. Continue? [Y/N]"
    elif self.stage == "confirm":
      self.stage = "password"
      reply = "Please input password:"
    elif self.stage == "password":
      self.stage = "user"
      reply = ("******\r\nWarning: Now you enter an all-command mode for developer's testing\r\n<HPE>"
        if self.unlockAccepted and line == unlockPassword else "******\r\nError: Invalid password.\r\n<HPE>")
    else:
      reply = f"{line}\r\n{self.commands.get(line, '')}\r\n<HPE>"
    self.pending = reply.encode("ascii")

  def receive(self):
    data, self.pending = self.pending, None
    return data

  def close(self):
    self.closed = True


class ComwareJobTests(unittest.TestCase):
  def runJob(self, entries, commands, unlockAccepted=True):
    self.switch = FakeSwitch({"screen-length disable": "% Screen-length configuration is disabled for current user.",
      **commands}, unlockAccepted)
    logins = {"hosts/switch/claude": ("claude", "pw"), "hosts/switch/developerMode": ("developerMode", unlockPassword)}
    with mock.patch.object(comwareJobs.legacySSH, "connect", return_value=self.switch), \
        mock.patch.object(comwareJobs, "readLogin", side_effect=lambda path: logins[path]):
      jobs = ComwareJobs(ComwareConnection(host))
      name = jobs.start(entries)
      return jobs, name, jobs.read(name, 10, 1000)

  def testEntriesRunInOrderAndReturnTheirOutput(self):
    _, _, result = self.runJob(["display clock", "display version"], {"display clock": "12:00:00", "display version": "Comware 5.20"})
    self.assertEqual(result["state"], "completed")
    self.assertEqual([(step["exitCode"], step["stdout"]) for step in result["steps"]],
      [(0, "12:00:00"), (0, "Comware 5.20")])
    self.assertEqual(self.switch.sent[-3:], ["screen-length disable", "display clock", "display version"])
    self.assertTrue(self.switch.closed)

  def testAnErrorLineFailsTheEntryAndSkipsTheRest(self):
    _, _, result = self.runJob(["bogus", "display clock"], {"bogus": " % Unrecognized command found at '^' position."})
    self.assertEqual(result["state"], "failed")
    self.assertEqual([step["exitCode"] for step in result["steps"]], [1])
    self.assertEqual(result["skipped"], 1)

  def testAMultiLineEntryStopsAtItsFirstFailingLine(self):
    _, _, result = self.runJob(["system-view\nbogus\nquit"], {"bogus": "% Wrong parameter found at '^' position."})
    self.assertEqual(result["steps"][0]["exitCode"], 1)
    self.assertNotIn("quit", self.switch.sent)

  def testAWrongUnlockPasswordFailsTheJobBeforeAnyEntry(self):
    _, _, result = self.runJob(["display clock"], {}, unlockAccepted=False)
    self.assertEqual(result["state"], "failed")
    self.assertIn("did not enter the all-command mode", result["error"])
    self.assertEqual(result["steps"], [])
    self.assertTrue(self.switch.closed)

  def testLongOutputIsBoundedAndSaysSo(self):
    jobs, name, _ = self.runJob(["display current-configuration"], {"display current-configuration": "line\n" * 2000})
    result = jobs.read(name, 0, 256)
    self.assertIn("bytes omitted", result["steps"][0]["stdout"])
    self.assertEqual(result["steps"][0]["stdoutTruncated"]["totalBytes"], len(("line\n" * 2000).rstrip("\n")))

  def testListAndCancelOfAFinishedJob(self):
    jobs, name, _ = self.runJob(["display clock"], {})
    self.assertEqual([job["jobID"] for job in jobs.list() if job["jobID"] == f"switch/{name}"], [f"switch/{name}"])
    with self.assertRaisesRegex(JobError, "already finished"):
      jobs.cancel(name)

  def testAnUnknownJobIsRefused(self):
    with self.assertRaisesRegex(JobError, "no job"):
      ComwareJobs(ComwareConnection(host)).read("20260101T000000Z-aaaaaa", 0, 100)

  def testEmptyEntriesAreRefusedBeforeAnythingRuns(self):
    for entries in ([""], ["display clock\n\nquit"]):
      with self.assertRaisesRegex(JobError, "empty"):
        ComwareJobs(ComwareConnection(host)).start(entries)


if __name__ == "__main__":
  unittest.main()
