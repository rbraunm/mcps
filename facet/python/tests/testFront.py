import json
import os
import tempfile
import unittest

import anyio
from mcp import Client
from mcp.shared.subscriptions import ToolsListChanged

from facetMcp.front import Front, WorkerError, buildServer


class FrontTests(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory()
    self.definitionPath = os.path.join(self.folder.name, "worker.json")
    self.notifications = 0

  def tearDown(self):
    self.folder.cleanup()

  def define(self, version, tools, instructions="first", failToStart=False):
    with open(self.definitionPath, "w", encoding="utf-8") as definitionFile:
      json.dump({"version": version, "tools": tools, "instructions": instructions, "failToStart": failToStart},
        definitionFile)

  async def notify(self):
    self.notifications += 1

  def withFront(self, work):
    async def run():
      async with anyio.create_task_group() as taskGroup:
        front = Front(taskGroup, ["-m", "tests.standInWorker", self.definitionPath])
        await front.start()
        try:
          return await work(front)
        finally:
          front.worker.stop.set()
    return anyio.run(run)

  async def text(self, front, name, arguments=None):
    result = await front.call(name, arguments or {}, self.notify)
    return result.is_error, result.content[0].text

  def testCallsReachTheWorkerAndReloadServesTheNewCode(self):
    self.define(1, ["alpha", "beta"])

    async def work(front):
      before = await self.text(front, "alpha", {"text": "hi"})
      self.define(2, ["alpha", "gamma"], instructions="second")
      reloaded = await front.call("reloadFacet", {}, self.notify)
      after = await self.text(front, "alpha")
      gone = await self.text(front, "beta")
      return before, reloaded.structured_content, after, gone, sorted(tool.name for tool in front.tools())

    before, changes, after, gone, names = self.withFront(work)
    self.assertEqual(before, (False, "alpha 1 hi"))
    self.assertEqual(changes, {"added": ["gamma"], "removed": ["beta"], "changed": ["alpha"],
      "instructionsChanged": True})
    self.assertEqual(after, (False, "alpha 2"))
    self.assertEqual(gone, (True, "facet has no tool beta"))
    self.assertEqual(names, ["alpha", "gamma", "reloadFacet", "slow"])
    self.assertEqual(self.notifications, 1)

  def testAListeningClientIsToldOfAReloadAndListsTheNewTools(self):
    self.define(1, ["alpha"])

    async def work(front):
      async with Client(buildServer(front)) as client:
        version = client.protocol_version
        advertised = client.server_capabilities.tools.list_changed
        async with client.listen(tools_list_changed=True) as subscription:
          self.define(2, ["alpha", "gamma"])
          reloaded = await client.call_tool("reloadFacet", {})
          with anyio.fail_after(10):
            event = await anext(subscription)
          names = sorted(tool.name for tool in (await client.list_tools()).tools)
        return version, advertised, reloaded.is_error, event, names

    version, advertised, failed, event, names = self.withFront(work)
    self.assertEqual(version, "2026-07-28")
    self.assertIs(advertised, True)
    self.assertIs(failed, False)
    self.assertEqual(event, ToolsListChanged())
    self.assertEqual(names, ["alpha", "gamma", "reloadFacet", "slow"])

  def testABuildThatFailsToStartLeavesTheRunningOne(self):
    self.define(1, ["alpha"])

    async def work(front):
      self.define(2, ["alpha"], failToStart=True)
      refused = await self.text(front, "reloadFacet")
      return refused, await self.text(front, "alpha")

    refused, still = self.withFront(work)
    self.assertTrue(refused[0])
    self.assertRegex(refused[1], "^facet did not start: .*; its stderr ends: this build does not start; the running "
      "facet stays$")
    self.assertEqual(still, (False, "alpha 1"))
    self.assertEqual(self.notifications, 0)

  def testReloadIsRefusedWhileACallRuns(self):
    self.define(1, ["alpha"])
    release = os.path.join(self.folder.name, "release")

    async def work(front):
      results = {}

      async def slowCall():
        results["slow"] = await self.text(front, "slow", {"release": release})

      async with anyio.create_task_group() as calls:
        calls.start_soon(slowCall)
        while front.running == 0:
          await anyio.sleep(0.01)
        results["reload"] = await self.text(front, "reloadFacet")
        open(release, "w").close()
      return results

    results = self.withFront(work)
    self.assertEqual(results["reload"], (True, "1 facet calls are running; reload when they finish"))
    self.assertEqual(results["slow"], (False, "released"))

  def testAWorkerThatFailsAtStartupStopsTheFront(self):
    self.define(1, ["alpha"], failToStart=True)
    with self.assertRaises(ExceptionGroup) as caught:
      self.withFront(lambda front: anyio.sleep(0))
    self.assertEqual([type(error) for error in caught.exception.exceptions], [WorkerError])
    self.assertRegex(str(caught.exception.exceptions[0]), "^facet did not start: .+")
    self.assertNotIn("unhandled errors in a TaskGroup", str(caught.exception.exceptions[0]))


if __name__ == "__main__":
  unittest.main()
