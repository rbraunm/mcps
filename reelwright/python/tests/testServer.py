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

from syntheticMedia import identitiesOfVideo, identityOfPicture, projectWith, standardSources, tools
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

  def testASmallCutIsMadeFromNothingOverTheProtocol(self):
    with projectWith("plain.mp4") as project:
      async def work(session, call):
        await call("logSource", projectFolder=project, name="walk", file=os.path.join(project, "media", "plain.mp4"))
        await call("createTimeline", projectFolder=project, frameRate="30", width=192, height=108)
        await call("addTrack", projectFolder=project, name="V1")
        await call("placeShot", projectFolder=project, track="V1", source="walk", start=0, length=8, sourceIn="1/3")
        refused = await call("placeShot", projectFolder=project, track="V1", source="walk", start=4, length=8, sourceIn="0")
        seen = await call("grabCutFrame", projectFolder=project, frame=3)
        rendered = await call("renderCut", projectFolder=project)
        return refused, identityOfPicture(seen["file"]), identitiesOfVideo(rendered["file"])
      refused, seen, rendered = self.withServer(work)
    self.assertIn("a track's entries are in order and do not overlap", refused)
    self.assertEqual((seen, rendered), ((1, 13), [(1, 10 + k) for k in range(8)]))


if __name__ == "__main__":
  unittest.main()
