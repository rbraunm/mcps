import json
import os
import subprocess
import sys
import tempfile
import unittest

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from syntheticMedia import (identityOfPicture, makeClickTrack, makeFaultyClip, newCache, projectWith, readPicture,
  runFFmpeg, standardSources, tools)
from videoEdit import songPictures
from videoEdit.mediaTools import MediaTools, SettingError, ffmpegFolderVariable, machineFolder, toolsFromEnvironment

ffmpegFolder = os.path.dirname(tools.ffmpeg)
settingNames = (ffmpegFolderVariable, "mediaRootsFile", "LOCALAPPDATA")


class SettingTests(unittest.TestCase):
  def testTheFFmpegFolderVariableIsRequired(self):
    with self.assertRaises(SettingError) as raised:
      toolsFromEnvironment({"WINDIR": os.environ["WINDIR"]}, newCache())
    self.assertEqual(str(raised.exception), "the ffmpegFolder environment variable must name the folder holding "
      "ffmpeg.exe and ffprobe.exe")

  def testAFolderWithoutTheProgramsIsRefused(self):
    with tempfile.TemporaryDirectory() as empty:
      with self.assertRaises(SettingError) as raised:
        toolsFromEnvironment({ffmpegFolderVariable: empty, "WINDIR": os.environ["WINDIR"]}, newCache())
      self.assertEqual(str(raised.exception), "ffmpegFolder must name the folder holding ffmpeg.exe and ffprobe.exe; "
        f"{os.path.join(empty, 'ffmpeg.exe')} does not exist")

  def testAMissingLabelFontIsRefused(self):
    with tempfile.TemporaryDirectory() as empty:
      with self.assertRaises(SettingError) as raised:
        MediaTools(ffmpegFolder, empty, newCache())
      self.assertEqual(str(raised.exception), f"the label font {os.path.join(empty, 'consola.ttf')} does not exist")

  def testTheMachinesOwnFolderLiesUnderItsLocalApplicationData(self):
    self.assertEqual(machineFolder({"LOCALAPPDATA": "C:\\Users\\editor\\AppData\\Local"}),
      "C:\\Users\\editor\\AppData\\Local\\reelwright")
    for environment in ({}, {"LOCALAPPDATA": ""}, {"LOCALAPPDATA": "AppData"}):
      with self.assertRaises(SettingError) as raised:
        machineFolder(environment)
      self.assertEqual(str(raised.exception), "LOCALAPPDATA is not set, so the folder for this machine's log and "
        "media cache cannot be found")


class ServerTestCase(unittest.TestCase):
  """The server as Claude Code runs it: its own process, with this machine's settings pointed at a temporary folder
  so that neither its log nor its roots file touches the real ones."""

  def setUp(self):
    self.machine = tempfile.TemporaryDirectory()
    self.rootsFile = os.path.join(self.machine.name, "mediaRoots.json")
    with open(self.rootsFile, "w", encoding="utf-8") as rootsFile:
      json.dump({"standard": standardSources()}, rootsFile)
    # Windows upper-cases the names in os.environ, so the settings are dropped by any spelling before being set.
    inherited = {name: value for name, value in os.environ.items()
      if name.upper() not in [setting.upper() for setting in settingNames]}
    self.environment = {**inherited, ffmpegFolderVariable: ffmpegFolder, "mediaRootsFile": self.rootsFile,
      "LOCALAPPDATA": self.machine.name}

  def tearDown(self):
    self.machine.cleanup()

  def withServer(self, work):
    async def run():
      parameters = StdioServerParameters(command=sys.executable, args=["-m", "reelwrightMcp"], env=self.environment)
      with tempfile.TemporaryFile("w+") as errors:
        async with stdio_client(parameters, errors) as (readStream, writeStream), \
            ClientSession(readStream, writeStream) as session:
          await session.initialize()
          return await work(session)
    return anyio.run(run)


class ServerProcessTests(ServerTestCase):
  def startupFailure(self):
    result = subprocess.run([sys.executable, "-m", "reelwrightMcp"], env=self.environment, stdin=subprocess.DEVNULL,
      capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr.strip().splitlines()[-1]

  def testTheServerStopsAtStartupNamingAMissingFFmpegFolder(self):
    del self.environment[ffmpegFolderVariable]
    self.assertEqual(self.startupFailure(), (1, "", "the reelwright MCP server cannot start: the ffmpegFolder "
      "environment variable must name the folder holding ffmpeg.exe and ffprobe.exe"))

  def testTheServerStopsAtStartupNamingAMissingRootsFileVariable(self):
    del self.environment["mediaRootsFile"]
    self.assertEqual(self.startupFailure(), (1, "", "the reelwright MCP server cannot start: the mediaRootsFile "
      "environment variable must name, by its full path, the file that maps this machine's media roots to folders"))
    self.assertEqual(os.listdir(self.machine.name), ["mediaRoots.json"])

  def testTheServerStopsAtStartupWithoutLocalApplicationData(self):
    del self.environment["LOCALAPPDATA"]
    self.assertEqual(self.startupFailure(), (1, "", "the reelwright MCP server cannot start: LOCALAPPDATA is not "
      "set, so the folder for this machine's log and media cache cannot be found"))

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
      self.assertEqual(names, ["addTake", "addTrack", "analyseSource", "animateFraming", "annotateSource",
        "checkTimeline", "colourPicture", "compareSourceFrames", "copyTimeline", "correctDrift", "createProject", "createTimeline",
        "cutContactSheet", "cutFrameStrip", "cutLayerSheet", "cutPointSheet", "cutPointStrip", "exportOTIO", "followMotion",
        "freezeFrame",
        "grabCutFrame", "grabSourceFrame", "listMediaRoots", "listShots", "listSources", "listTimelines", "logSource",
        "lookPicture", "mapSong", "markTake", "maskPicture", "matchColour", "matchCutPicture", "measureSourceSync", "mendJoin", "mixPicture", "moveShot", "moveTrack", "nestedStrip", "outputPicture", "patchShot", "placeLyrics", "placeShot",
        "previewCut", "pruneCache", "readShotTime", "readValueCurve", "removeKeyframe", "removeShot", "removeTake",
        "removeTrack", "renderCut", "reverseShot", "segmentSource", "setActiveTake", "setBlendMode", "setColour", "setColourRange", "setGrade", "setInBetweens", "setKeyframe", "setLight", "setLook", "setMask",
        "setMediaRoot", "setMix", "setOutput", "setShotSpeed", "setSong", "setSongBars", "setSongLyrics", "setSongSections", "setSongStart", "setSound",
        "setSourceSync", "setTextStyle", "setTitle", "setTransition", "shakeShot", "shiftShotsAfter", "shotMotionStrip", "shotTimeStrip", "slideShot", "slipShot",
        "songStrip", "sourceContactSheet", "sourceFrameStrip", "splitShot", "stabilizeShot", "titleStrip", "trackMotion",
        "trackSongRange",
        "transitionStrip",
        "trimShot"])
      self.assertEqual(found.structured_content, {"result": [{"name": "run", "kind": "video",
        "file": {"root": "project", "path": "media/ntsc.mp4"}, "duration": "3.003", "hasAudio": False,
        "isAnalysed": False, "description": "Running by the River", "tags": ["exterior"],
        "usableRanges": [{"start": "1", "end": "2.5", "note": "clean"}], "width": 192, "height": 108,
        "frameRate": "30000/1001", "frameCount": 90}]})
      self.assertEqual([(source["name"], source["kind"]) for source in everything.structured_content["result"]],
        [("run", "video"), ("tone", "audio"), ("walk", "video")])
      picture = json.loads(grabbed.content[0].text)
      self.assertEqual((grabbed.is_error, picture["frame"], picture["time"]), (False, 15, "0.5"))
      self.assertEqual(identityOfPicture(picture["file"]), (1, 15))
      self.assertEqual((refused.is_error, refused.content[0].text), (True, "Error executing tool grabSourceFrame: a time "
        "is text holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got '0:05'"))
      self.assertEqual(sorted(os.listdir(os.path.join(self.machine.name, "reelwright"))), ["logs", "mediaCache.sqlite3"])
      logged = os.listdir(os.path.join(self.machine.name, "reelwright", "logs"))
      self.assertEqual(len(logged), 1)
      with open(os.path.join(self.machine.name, "reelwright", "logs", logged[0]), encoding="utf-8") as log:
        lines = [line.split(" ", 2)[2].strip() for line in log]
      self.assertEqual([line for line in lines if line.startswith(("INFO reelwrightMcp", "WARNING reelwrightMcp"))][-2:],
        [f"INFO reelwrightMcp grabSourceFrame in {project}", f"WARNING reelwrightMcp grabSourceFrame in {project} "
        "failed: a time is text holding seconds as a decimal or a fraction, such as \"12.5\" or \"1001/30000\", got "
        "'0:05'"])

  def testMediaRootsAnalysisAndComparisonWorkThroughTheProtocol(self):
    with projectWith() as project, tempfile.TemporaryDirectory() as footage:
      makeFaultyClip(os.path.join(footage, "faulty.mp4"))

      async def work(session):
        unmapped = await session.call_tool("logSource", {"projectFolder": project, "name": "faulty",
          "file": os.path.join(footage, "faulty.mp4")})
        mapped = await session.call_tool("setMediaRoot", {"name": "footage", "folder": footage})
        listed = await session.call_tool("listMediaRoots", {})
        logged = []
        for name, file in (("faulty", os.path.join(footage, "faulty.mp4")),
            ("walk", os.path.join(standardSources(), "plain.mp4")), ("run", os.path.join(standardSources(), "ntsc.mp4"))):
          logged.append(await session.call_tool("logSource", {"projectFolder": project, "name": name, "file": file}))
        analysed = await session.call_tool("analyseSource", {"projectFolder": project, "source": "faulty"})
        compared = await session.call_tool("compareSourceFrames", {"projectFolder": project, "sources": ["walk", "run"],
          "frame": 12, "tileWidth": 192})
        strip = await session.call_tool("sourceFrameStrip", {"projectFolder": project, "source": "walk", "frame": 12,
          "before": 1, "after": 1})
        return unmapped, mapped, listed, logged, analysed, compared, strip
      unmapped, mapped, listed, logged, analysed, compared, strip = self.withServer(work)
      self.assertEqual((unmapped.is_error, unmapped.content[0].text), (True, "Error executing tool logSource: "
        f"{os.path.join(footage, 'faulty.mp4')} lies neither in the project nor under a media root of this machine; "
        f"{self.rootsFile} maps ['standard']"))
      roots = {"footage": footage, "standard": standardSources()}
      self.assertEqual((json.loads(mapped.content[0].text), json.loads(listed.content[0].text)),
        ({"file": self.rootsFile, "roots": roots}, {"file": self.rootsFile, "roots": roots}))
      self.assertEqual([json.loads(result.content[0].text)["file"] for result in logged],
        [{"root": "footage", "path": "faulty.mp4"}, {"root": "standard", "path": "plain.mp4"},
        {"root": "standard", "path": "ntsc.mp4"}])
      found = json.loads(analysed.content[0].text)
      self.assertEqual((found["frameCount"], found["blackRuns"], found["frozenRuns"]), (120,
        [{"first": 20, "last": 27, "frames": 8, "start": "2/3", "end": "14/15"}],
        [{"first": 20, "last": 27, "frames": 8, "start": "2/3", "end": "14/15"},
        {"first": 40, "last": 47, "frames": 8, "start": "4/3", "end": "1.6"}]))
      self.assertEqual(([(change["frame"], change["time"]) for change in found["shotChanges"]],
        [(spike["frame"], spike["time"], spike["returns"]) for spike in found["spikes"]]),
        ([(20, "2/3"), (28, "14/15"), (80, "8/3")], [(60, "2", True), (100, "10/3", False)]))
      self.assertEqual([(tile["source"], tile["frame"]) for tile in json.loads(compared.content[0].text)["tiles"]],
        [("walk", 12), ("run", 12)])
      self.assertEqual([tile["frame"] for tile in json.loads(strip.content[0].text)["tiles"]], [11, 12, 13])

  def testTheSongToolsWorkThroughTheProtocol(self):
    with projectWith() as project:
      beats = [0.5 + 0.5 * beat for beat in range(39)]
      song = makeClickTrack(os.path.join(project, "song.wav"), 48000, 20, beats, set(range(2, 39, 4)))

      async def work(session):
        unset = await session.call_tool("mapSong", {"projectFolder": project, "beatsPerBar": 4})
        named = await session.call_tool("setSong", {"projectFolder": project, "file": song})
        unmapped = await session.call_tool("setSongBars", {"projectFolder": project, "bars": [
          {"start": "1", "beatsPerBar": 3}]})
        bare = await session.call_tool("songStrip", {"projectFolder": project, "end": "10", "width": 1000})
        mapped = await session.call_tool("mapSong", {"projectFolder": project, "beatsPerBar": 4,
          "note": "counted by the editor"})
        bars = await session.call_tool("setSongBars", {"projectFolder": project, "bars": [
          {"start": "1", "beatsPerBar": 3}, {"start": "7", "beatsPerBar": 4}], "confirmed": True})
        offBeat = await session.call_tool("setSongBars", {"projectFolder": project, "bars": [
          {"start": "1.2", "beatsPerBar": 3}]})
        await session.call_tool("setSongSections", {"projectFolder": project, "sections": [
          {"name": "intro", "start": "0", "end": "8"}]})
        strip = await session.call_tool("songStrip", {"projectFolder": project, "end": "10", "width": 1000})
        return unset, named, unmapped, bare, mapped, bars, offBeat, strip
      unset, named, unmapped, bare, mapped, bars, offBeat, strip = self.withServer(work)
      # A song is set in one step that tracks no beat; what is of the beats says so until they are mapped.
      self.assertEqual([(refused.is_error, refused.content[0].text) for refused in (unset, unmapped)],
        [(True, "Error executing tool mapSong: the project has no song; setSong names its file"),
        (True, "Error executing tool setSongBars: the song has no beat map; mapSong tracks its beats")])
      self.assertEqual(json.loads(named.content[0].text), {"file": {"root": "project", "path": "song.wav"},
        "duration": "20", "audioStream": 0, "beatMap": None, "sectionCount": 0, "lyricLineCount": 0})
      withoutBeats = json.loads(bare.content[0].text)
      self.assertEqual((withoutBeats["beatMap"], withoutBeats["rows"][0]["markers"]), (None, []))
      summary = json.loads(mapped.content[0].text)
      self.assertEqual((summary["file"], summary["beatMap"], summary["tempoCandidates"][0]["beatsPerMinute"]),
        ({"root": "project", "path": "song.wav"}, {"tempos": [{"start": "0", "beatsPerMinute": "120"}],
        "bars": [{"start": "1.5", "beatsPerBar": 4}], "note": "counted by the editor", "confirmed": False,
        "beatCount": 39, "firstBeat": "0.5", "lastBeat": "19.5", "barCount": 10, "firstDownbeat": "1.5"}, 120.0))
      changed = json.loads(bars.content[0].text)["beatMap"]
      self.assertEqual((changed["bars"], changed["barCount"]), ([{"start": "1", "beatsPerBar": 3},
        {"start": "7", "beatsPerBar": 4}], 11))
      self.assertEqual((offBeat.is_error, offBeat.content[0].text), (True, "Error executing tool setSongBars: value: "
        "Value error, a bar stretch starts on a beat; there is no beat at 1.2"))
      drawn = json.loads(strip.content[0].text)
      self.assertEqual(drawn["beatMap"], {"tempos": [{"start": "0", "beatsPerMinute": "120"}], "bars": [
        {"start": "1", "beatsPerBar": 3}, {"start": "7", "beatsPerBar": 4}], "note": "counted by the editor",
        "confirmed": True})
      self.assertEqual([marker for marker in drawn["rows"][0]["markers"] if marker["kind"] != "beat"], [
        {"kind": "bar", "time": "1", "x": 100}, {"kind": "bar", "time": "2.5", "x": 250},
        {"kind": "bar", "time": "4", "x": 400}, {"kind": "bar", "time": "5.5", "x": 550},
        {"kind": "bar", "time": "7", "x": 700}, {"kind": "bar", "time": "9", "x": 900},
        {"kind": "section", "time": "0", "x": 0}])
      picture = readPicture(drawn["file"])
      self.assertEqual((picture[0], picture[1]), (1000, drawn["rowHeight"] + 20))
      # The labels are compared with the same texts drawn here from their literals: the section's name at its
      # line, and the time labels the strip's own step of one second gives.
      font = tools.labelFont.replace("\\", "/").replace(":", "\\:")
      lane, size = songPictures.labelLaneHeight, songPictures.labelFontSize
      texts = [(3, 2, "intro", "0xffd000")] + [(100 * second + 2, lane - size - 3, f"{second}s", "0x909090")
        for second in range(10)]
      expected = runFFmpeg(["-f", "lavfi", "-i", f"color=black:s=1000x{lane}", "-vf", "format=rgb24,"
        + f"drawbox=x=0:y=0:w=1:h={lane}:color=0xffd000:t=fill," + ",".join(f"drawtext=fontfile='{font}':text='{text}':"
        f"x={x}:y={y}:fontsize={size}:fontcolor={colour}" for x, y, text, colour in texts), "-frames:v", "1", "-f",
        "rawvideo", "-pix_fmt", "rgb24", "-"])
      self.assertEqual(picture[2][:1000 * lane * 3], expected)
      self.assertGreater(sum(expected), 100000)

  def testTwoChangesOfOneFileSentTogetherAreBothKeptEveryTime(self):
    with projectWith() as project:
      song = makeClickTrack(os.path.join(project, "song.wav"), 48000, 20, [0.5 + 0.5 * beat for beat in range(39)],
        set(range(2, 39, 4)))

      async def work(session):
        await session.call_tool("setSong", {"projectFolder": project, "file": song})
        outcomes = []
        for attempt in range(25):
          results = {}

          async def call(tool, arguments):
            results[tool] = await session.call_tool(tool, {"projectFolder": project, **arguments})
          async with anyio.create_task_group() as group:
            group.start_soon(call, "setSongSections", {"sections": [{"name": f"part{attempt}", "start": "0",
              "end": "4"}]})
            group.start_soon(call, "setSongLyrics", {"lyrics": [{"start": "5", "end": "6", "text": f"line {attempt}"}]})
          with open(os.path.join(project, "song.json"), encoding="utf-8") as songFile:
            written = json.load(songFile)
          outcomes.append((sorted(tool for tool, result in results.items() if result.is_error),
            written["sections"][0]["name"], written["lyrics"][0]["text"]))
        return outcomes
      self.assertEqual(self.withServer(work), [([], f"part{attempt}", f"line {attempt}") for attempt in range(25)])
      self.assertEqual(sorted(os.listdir(project)), ["locks", "media", "reelwright.json", "song.json", "song.wav"])

  def testAFolderIsAProjectOnlyOnceCreateProjectHasMarkedIt(self):
    with tempfile.TemporaryDirectory() as holder:
      folder = os.path.join(holder, "video")

      async def work(session):
        unmarked = await session.call_tool("listSources", {"projectFolder": holder})
        created = await session.call_tool("createProject", {"projectFolder": folder})
        listed = await session.call_tool("listSources", {"projectFolder": folder})
        again = await session.call_tool("createProject", {"projectFolder": folder})
        return unmarked, created, listed, again
      unmarked, created, listed, again = self.withServer(work)
      self.assertEqual((unmarked.is_error, unmarked.content[0].text), (True, f"Error executing tool listSources: {holder} "
        "is not a reelwright project: it holds no reelwright.json; createProject makes a folder a project"))
      self.assertEqual(os.listdir(holder), ["video"])
      self.assertEqual((json.loads(created.content[0].text), listed.structured_content),
        ({"projectFolder": folder, "marker": "reelwright.json"}, {"result": []}))
      with open(os.path.join(folder, "reelwright.json"), encoding="utf-8") as marker:
        self.assertEqual(json.load(marker), {"format": 9, "light": "linear"})
      self.assertEqual((again.is_error, again.content[0].text), (True, "Error executing tool createProject: "
        f"{folder} is already a reelwright project"))

  def testAProjectFolderThatDoesNotExistIsRefused(self):
    missing = os.path.join(self.machine.name, "absent")
    refused = self.withServer(lambda session: session.call_tool("listSources", {"projectFolder": missing}))
    self.assertEqual((refused.is_error, refused.content[0].text), (True, "Error executing tool listSources: the "
      f"project folder must be an existing folder given by its full path, got {missing!r}"))


if __name__ == "__main__":
  unittest.main()
