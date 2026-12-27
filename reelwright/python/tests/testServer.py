"""The server as Claude Code runs it, a process of its own that is spoken to over the protocol."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from syntheticMedia import identitiesOfVideo, projectWith, standardSources, tools
from videoEdit.mediaTools import ffmpegFolderVariable

settingNames = (ffmpegFolderVariable, "mediaRootsFile", "LOCALAPPDATA")


class ServerTests(unittest.TestCase):
  def setUp(self):
    self.machine = tempfile.TemporaryDirectory()
    self.addCleanup(self.machine.cleanup)
    rootsFile = os.path.join(self.machine.name, "mediaRoots.json")
    with open(rootsFile, "w", encoding="utf-8") as held:
      json.dump({"standard": standardSources()}, held)
    # Windows upper-cases the names in os.environ, so the settings are dropped by any spelling before being set.
    inherited = {name: value for name, value in os.environ.items()
      if name.upper() not in [setting.upper() for setting in settingNames]}
    self.environment = {**inherited, ffmpegFolderVariable: os.path.dirname(tools.ffmpeg), "mediaRootsFile": rootsFile,
      "LOCALAPPDATA": self.machine.name}

  def withServer(self, work):
    async def run():
      parameters = StdioServerParameters(command=sys.executable, args=["-m", "reelwrightMcp"], env=self.environment)
      with tempfile.TemporaryFile("w+") as errors:
        async with stdio_client(parameters, errors) as streams, ClientSession(*streams) as session:
          await session.initialize()

          async def call(tool, **arguments):
            result = await session.call_tool(tool, arguments)
            text = result.content[0].text
            return text if result.is_error else json.loads(text)
          return await work(session, call)
    return anyio.run(run)

  def testAMissingSettingStopsTheServerWithItsName(self):
    del self.environment[ffmpegFolderVariable]
    ended = subprocess.run([sys.executable, "-m", "reelwrightMcp"], env=self.environment, stdin=subprocess.DEVNULL,
      capture_output=True, text=True)
    self.assertEqual((ended.returncode, ended.stdout, ended.stderr.strip().splitlines()[-1]), (1, "", "the reelwright MCP "
      "server cannot start: the ffmpegFolder environment variable must name the folder holding ffmpeg.exe and ffprobe.exe"))

  def testASmallCutIsMadeInOneEditTakenBackAndRendered(self):
    with projectWith("plain.mp4") as project:
      async def work(session, call):
        first = [tool.name for tool in (await session.list_tools()).tools if (tool.meta or {}).get("anthropic/alwaysLoad")]
        await call("logSource", projectFolder=project, name="walk", file=os.path.join(project, "media", "plain.mp4"))
        made = await call("edit", projectFolder=project, reason="the cut", operations=[
          {"op": "createTimeline", "name": "main", "frameRate": 30, "width": 192, "height": 108, "tracks": ["V1"]},
          {"op": "placeShot", "id": "one", "track": "V1", "source": "walk", "start": 0, "length": 8, "sourceIn": "1/3"},
          {"op": "splitShot", "id": "cut", "shot": {"ref": "one.shot"}, "frame": 4},
          {"op": "slipShot", "shot": {"ref": "cut.newShot"}, "by": 1}])
        refused = await call("edit", projectFolder=project, operations=[{"op": "slipShot", "shot": 1, "by": 0.1},
          {"op": "placeShot", "track": "V1", "source": "walk", "start": 6, "length": 8}])
        tried = await call("edit", projectFolder=project, keep=False, operations=[{"op": "removeShot", "shot": 1, "closeGap": True}])
        gone = await call("edit", projectFolder=project, operations=[{"op": "removeShot", "shot": 2}])
        back = await call("history", projectFolder=project, takeBack=[gone["edit"]])
        rendered = await call("renderCut", projectFolder=project)
        return first, made, refused, tried, gone, back, identitiesOfVideo(rendered["file"])
      first, made, refused, tried, gone, back, frames = self.withServer(work)
    self.assertEqual(first, ["discover", "inspect", "edit", "pictures", "checkTimeline", "renderCut"])
    self.assertEqual(made["made"], [{"op": "placeShot", "id": "one", "shot": 1}, {"op": "splitShot", "id": "cut", "newShot": 2}])
    self.assertIn("a track's entries are in order and do not overlap", refused)
    self.assertEqual((tried["kept"], tried["edit"], tried["timelines"][0]["frames"]), (False, made["edit"], [8, 4]))
    self.assertEqual((gone["edit"], back["edit"]), (made["edit"] + 1, made["edit"] + 2))
    self.assertEqual(frames, [(1, 10 + k) for k in range(4)] + [(1, 44 + k) for k in range(4)])


if __name__ == "__main__":
  unittest.main()
