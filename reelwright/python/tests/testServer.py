import json
import os
import subprocess
import sys
import tempfile
import unittest

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from syntheticMedia import identityOfPicture, projectWith, tools
from videoEdit.mediaTools import MediaTools, SettingError, ffmpegFolderVariable, toolsFromEnvironment

ffmpegFolder = os.path.dirname(tools.ffmpeg)


class SettingTests(unittest.TestCase):
  def testTheFFmpegFolderVariableIsRequired(self):
    with self.assertRaises(SettingError) as raised:
      toolsFromEnvironment({"WINDIR": os.environ["WINDIR"]})
    self.assertEqual(str(raised.exception), "the ffmpegFolder environment variable must name the folder holding "
      "ffmpeg.exe and ffprobe.exe")

  def testAFolderWithoutTheProgramsIsRefused(self):
    with tempfile.TemporaryDirectory() as empty:
      with self.assertRaises(SettingError) as raised:
        toolsFromEnvironment({ffmpegFolderVariable: empty, "WINDIR": os.environ["WINDIR"]})
      self.assertEqual(str(raised.exception), "ffmpegFolder must name the folder holding ffmpeg.exe and ffprobe.exe; "
        f"{os.path.join(empty, 'ffmpeg.exe')} does not exist")

  def testAMissingLabelFontIsRefused(self):
    with tempfile.TemporaryDirectory() as empty:
      with self.assertRaises(SettingError) as raised:
        MediaTools(ffmpegFolder, empty)
      self.assertEqual(str(raised.exception), f"the label font {os.path.join(empty, 'consola.ttf')} does not exist")


class ServerProcessTests(unittest.TestCase):
  def setUp(self):
    self.appData = tempfile.TemporaryDirectory()
    # Windows upper-cases the names in os.environ, so the settings are dropped by any spelling before being set.
    inherited = {name: value for name, value in os.environ.items()
      if name.upper() not in (ffmpegFolderVariable.upper(), "LOCALAPPDATA")}
    self.environment = {**inherited, ffmpegFolderVariable: ffmpegFolder, "LOCALAPPDATA": self.appData.name}

  def tearDown(self):
    self.appData.cleanup()

  def withServer(self, work):
    async def run():
      parameters = StdioServerParameters(command=sys.executable, args=["-m", "reelwrightMcp"], env=self.environment)
      with tempfile.TemporaryFile("w+") as errors:
        async with stdio_client(parameters, errors) as (readStream, writeStream), \
            ClientSession(readStream, writeStream) as session:
          await session.initialize()
          return await work(session)
    return anyio.run(run)

  def testTheServerStopsAtStartupNamingTheMissingVariable(self):
    del self.environment[ffmpegFolderVariable]
    result = subprocess.run([sys.executable, "-m", "reelwrightMcp"], env=self.environment, stdin=subprocess.DEVNULL,
      capture_output=True, text=True)
    self.assertEqual((result.returncode, result.stdout, result.stderr.strip().splitlines()[-1]), (1, "",
      "the reelwright MCP server cannot start: the ffmpegFolder environment variable must name the folder holding "
      "ffmpeg.exe and ffprobe.exe"))

  def testTheToolsAreServedAndWorkThroughTheProtocol(self):
    with projectWith("plain.mp4", "ntsc.mp4", "tone.wav") as project:
      async def work(session):
        names = sorted(tool.name for tool in (await session.list_tools()).tools)
        for fileName, name in (("plain.mp4", "walk"), ("ntsc.mp4", "run"), ("tone.wav", "tone")):
          await session.call_tool("logSource", {"projectFolder": project, "name": name,
            "file": os.path.join(project, "media", fileName)})
        await session.call_tool("annotateSource", {"projectFolder": project, "name": "run", "description":
          "Running by the River", "tags": ["exterior"], "usableRanges": [{"start": "1", "end": "2.5", "note": "clean"}]})
        found = await session.call_tool("listSources", {"projectFolder": project, "search": "river"})
        everything = await session.call_tool("listSources", {"projectFolder": project})
        grabbed = await session.call_tool("grabSourceFrame", {"projectFolder": project, "source": "walk",
          "time": "0.5"})
        refused = await session.call_tool("grabSourceFrame", {"projectFolder": project, "source": "walk",
          "time": "0:05"})
        return names, found, everything, grabbed, refused
      names, found, everything, grabbed, refused = self.withServer(work)
      self.assertEqual(names, ["annotateSource", "grabSourceFrame", "listSources", "logSource", "mapSong",
        "setSongBars", "setSongLyrics", "setSongSections", "sourceContactSheet"])
      self.assertEqual(found.structured_content, {"result": [{"name": "run", "kind": "video", "file": "media/ntsc.mp4",
        "duration": "3.003", "hasAudio": False, "description": "Running by the River", "tags": ["exterior"],
        "usableRanges": [{"start": "1", "end": "2.5", "note": "clean"}], "width": 192, "height": 108,
        "frameRate": "30000/1001", "frameCount": 90}]})
      self.assertEqual([(source["name"], source["kind"]) for source in everything.structured_content["result"]],
        [("run", "video"), ("tone", "audio"), ("walk", "video")])
      picture = json.loads(grabbed.content[0].text)
      self.assertEqual((grabbed.is_error, picture["frame"], picture["time"]), (False, 15, "0.5"))
      self.assertEqual(identityOfPicture(picture["file"]), (1, 15))
      self.assertEqual((refused.is_error, refused.content[0].text), (True, "Error executing tool grabSourceFrame: a time "
        "is text holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got '0:05'"))
      logged = os.listdir(os.path.join(self.appData.name, "reelwright", "logs"))
      self.assertEqual(len(logged), 1)
      with open(os.path.join(self.appData.name, "reelwright", "logs", logged[0]), encoding="utf-8") as log:
        lines = [line.split(" ", 2)[2].strip() for line in log]
      self.assertEqual([line for line in lines if line.startswith(("INFO reelwrightMcp", "WARNING reelwrightMcp"))][-2:],
        [f"INFO reelwrightMcp grabSourceFrame in {project}", f"WARNING reelwrightMcp grabSourceFrame in {project} "
        "failed: a time is text holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got "
        "'0:05'"])

  def testAProjectFolderThatDoesNotExistIsRefused(self):
    missing = os.path.join(self.appData.name, "absent")
    refused = self.withServer(lambda session: session.call_tool("listSources", {"projectFolder": missing}))
    self.assertEqual((refused.is_error, refused.content[0].text), (True, "Error executing tool listSources: the "
      f"project folder must be an existing folder given by its full path, got {missing!r}"))


if __name__ == "__main__":
  unittest.main()
